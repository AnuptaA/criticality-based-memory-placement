#!/usr/bin/env python3
"""Uncore CHA TOR counters (Skylake-SP) for demand data reads that missed the LLC.

Per CHA of socket 0, with the TOR filter set to opcode DRd (0x202) and a
target filter (remote or local), one run counts:
  T1  TOR_OCCUPANCY.IA_MISS        event 0x36 umask 0x21 (counter 0 only; the
                                   kernel's CHA constraint puts it there)
  T2  COUNTER0_OCCUPANCY, thresh=1 event 0x1F: cycles in which counter 0's
                                   occupancy is >= 1, i.e. >= 1 such TOR entry
  I   TOR_INSERTS.IA_MISS          event 0x35 umask 0x21
  CLK CLOCKTICKS                   event 0x00 (CHA 0 only; uncore clock)
The CHA filter registers are per box, so T1 and I share the filter; the
remote and local filters need separate runs.
Derived per tier (sums over the socket's CHAs): lat = sum T1 / sum I (uncore
cycles per miss; ns = lat / uncore GHz from CLK), MLP_tor = sum T1 / sum T2,
AOL_tor = sum T2 / sum I.

Encodings are built from /sys/bus/event_source/devices/uncore_cha_*/format/*
(bit positions of event, umask, thresh and the filter fields) and passed as
raw config/config1 values, not perf's named aliases (whose SKX CHA filter
encodings were wrong before a 2024 fix). Sources: docs/DESIGN.md.

Commands:
  tor.py events [--filter rem|loc] [--sysfs ROOT]          print the event list
  tor.py run --placement P --label L --round R --ef EF --nq NQ --csv OUT [--raw-dir D]
         search run(s) on training queries, counted in the search window via the
         perf control FIFO; remote filter (and local filter when L == local)
  tor.py g5 --out G5.json --ef EF [--raw-dir D]            gate G5 (non-blocking)
  tor.py arrays --g5 G5.json --csv tor.csv --out tor_arrays.json
         AOL_rem(a), lat_rem(a), MLP_rem(a) from the "only a remote" runs and the
         C_TOR variant (aol | lat | none) from the G5 outcome
"""
import argparse
import csv
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SYSFS = "/sys/bus/event_source/devices"
EV_TOR_INSERTS, EV_TOR_OCCUPANCY, EV_COUNTER0_OCC, EV_CLOCKTICKS = 0x35, 0x36, 0x1F, 0x00
UMASK_IA_MISS = 0x21
OPC_DRD = 0x202
FIELD_NAMES = {  # logical field -> sysfs format names seen across kernels
    "event": ["event"], "umask": ["umask"], "thresh": ["thresh8", "thresh"],
    "rem": ["filter_rem"], "loc": ["filter_loc"], "nm": ["filter_nm"], "not_nm": ["filter_not_nm"],
    "opc0": ["filter_opc0", "filter_opc_0", "filter_opc"], "all_op": ["filter_all_op", "filter_allopc"],
}
# G5 thresholds
INS_MIN, OTHER_MAX, LAT_TOL, MLP_MIN = 0.90, 0.05, 0.30, 1.5


# --------------------------------------------------------------- encodings
def parse_format(text):
    """'config1:32' or 'config:0-7,21' -> (config_name, [(lo, hi), ...])."""
    name, spec = text.strip().split(":")
    ranges = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        ranges.append((int(lo), int(hi or lo)))
    return name, ranges


def read_pmus(sysfs=SYSFS):
    """{pmu_name: {field: (config_name, ranges)}} for uncore_cha_* PMUs, sorted by index."""
    pmus = {}
    for d in sorted(glob.glob(os.path.join(sysfs, "uncore_cha_*")), key=lambda p: int(p.rsplit("_", 1)[1])):
        fmt = {}
        for f in glob.glob(os.path.join(d, "format", "*")):
            fmt[os.path.basename(f)] = parse_format(open(f).read())
        pmus[os.path.basename(d)] = fmt
    return pmus


def field(fmt, logical):
    for n in FIELD_NAMES[logical]:
        if n in fmt:
            return fmt[n]
    raise KeyError(f"CHA format has no field for {logical} (tried {FIELD_NAMES[logical]})")


def encode(fmt, values):
    """{logical field: value} -> {'config': int, 'config1': int, ...} using the PMU's format."""
    out = {}
    for logical, v in values.items():
        cfg, ranges = field(fmt, logical)
        width_total = sum(hi - lo + 1 for lo, hi in ranges)
        if v >= (1 << width_total):
            raise ValueError(f"value {v:#x} does not fit field {logical} ({width_total} bits)")
        shift = 0
        for lo, hi in ranges:
            w = hi - lo + 1
            out[cfg] = out.get(cfg, 0) | (((v >> shift) & ((1 << w) - 1)) << lo)
            shift += w
    return out


def tor_filter(tier):
    """FILTER1 settings: opcode DRd, near and far memory, target remote or local."""
    return {"rem": 1 if tier == "rem" else 0, "loc": 1 if tier == "loc" else 0, "nm": 1, "not_nm": 1,
            "opc0": OPC_DRD}


def event_list(pmus, tier):
    """[(name, perf event string)] for every CHA PMU: t1/t2/ins per CHA and clk on the first."""
    evs = []
    filt = tor_filter(tier)
    for k, (pmu, fmt) in enumerate(pmus.items()):
        i = pmu.rsplit("_", 1)[1]
        specs = [(f"t1_cha{i}", dict(event=EV_TOR_OCCUPANCY, umask=UMASK_IA_MISS, **filt)),
                 (f"t2_cha{i}", dict(event=EV_COUNTER0_OCC, thresh=1)),
                 (f"ins_cha{i}", dict(event=EV_TOR_INSERTS, umask=UMASK_IA_MISS, **filt))]
        if k == 0:
            specs.append((f"clk_cha{i}", dict(event=EV_CLOCKTICKS, umask=0)))
        for name, vals in specs:
            cfg = encode(fmt, vals)
            terms = ",".join(f"{c}={v:#x}" for c, v in sorted(cfg.items()))
            evs.append((name, f"{pmu}/{terms},name={name}/"))
    return evs


# --------------------------------------------------------------- parsing and derived values
def parse_stat(text):
    """perf stat -x, output -> {event name: value}; '<not counted>' -> None."""
    vals = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(",")
        if len(parts) < 3:
            continue
        name = parts[2].strip()
        try:
            vals[name] = float(parts[0])
        except ValueError:
            vals[name] = None
    return vals


def derive(vals, seconds=None):
    """Sum per-CHA T1, T2, I; lat (uncore cycles), MLP_tor, AOL_tor, uncore GHz, lat_ns."""
    s = {"T1": 0.0, "T2": 0.0, "I": 0.0}
    n = 0
    missing = []
    for k, v in vals.items():
        m = re.match(r"(t1|t2|ins)_cha(\d+)$", k)
        if not m:
            continue
        if v is None:
            missing.append(k)
            continue
        s[{"t1": "T1", "t2": "T2", "ins": "I"}[m.group(1)]] += v
        n = max(n, int(m.group(2)) + 1)
    clk = next((v for k, v in vals.items() if k.startswith("clk_cha") and v is not None), None)
    out = dict(s, n_cha=n, missing=missing, clk=clk)
    out["lat"] = s["T1"] / s["I"] if s["I"] else float("nan")
    out["mlp"] = s["T1"] / s["T2"] if s["T2"] else float("nan")
    out["aol"] = s["T2"] / s["I"] if s["I"] else float("nan")
    out["unc_ghz"] = clk / seconds / 1e9 if clk and seconds else float("nan")
    out["lat_ns"] = out["lat"] / out["unc_ghz"] if out["unc_ghz"] == out["unc_ghz"] and out["unc_ghz"] else float("nan")
    return out


def g5_decide(chase_rem, chase_loc, mlp_tor, core_mlp=None):
    """Gate G5 outcome from the pointer-chase checks and the search-run MLP_tor.

    chase_*: dict with ins_rem, ins_loc (TOR inserts with remote / local filter),
    core_rem, core_loc (mem_load_l3_miss_retired.{remote,local}_dram), lat_ns
    (TOR latency in ns with the filter matching the chase's tier), chase_ns."""
    reasons = []
    ok1 = True
    for name, c, own, other, core in (("remote chase", chase_rem, "ins_rem", "ins_loc", "core_rem"),
                                      ("local chase", chase_loc, "ins_loc", "ins_rem", "core_loc")):
        ref = c[core]
        if not ref or c[own] < INS_MIN * ref or c[other] >= OTHER_MAX * ref:
            ok1 = False
            reasons.append(f"{name}: inserts {c[own]:.4g} (own filter) and {c[other]:.4g} (other) vs "
                           f"{ref:.4g} core L3 misses (need >= {INS_MIN:.0%} and < {OTHER_MAX:.0%})")
    ok2 = True
    lr, cn = chase_rem["lat_ns"], chase_rem["chase_ns"]
    if not (lr == lr and cn and abs(lr - cn) <= LAT_TOL * cn):
        ok2 = False
        reasons.append(f"remote TOR latency {lr:.1f} ns vs chase {cn:.1f} ns (tolerance {LAT_TOL:.0%})")
    if not (ok1 and ok2):
        return {"outcome": "fail", "check1": ok1, "check2": ok2, "mlp_tor": mlp_tor, "core_mlp": core_mlp,
                "reason": "; ".join(reasons)}
    if not (mlp_tor == mlp_tor) or mlp_tor < MLP_MIN:
        return {"outcome": "latency_only", "check1": True, "check2": True, "mlp_tor": mlp_tor, "core_mlp": core_mlp,
                "reason": f"MLP_tor {mlp_tor:.3f} < {MLP_MIN} (per-CHA counting hides overlap); C_TOR uses lat_rem"}
    return {"outcome": "pass", "check1": True, "check2": True, "mlp_tor": mlp_tor, "core_mlp": core_mlp,
            "reason": f"checks 1-2 hold, MLP_tor {mlp_tor:.3f} >= {MLP_MIN}; C_TOR uses AOL_rem"}


def arrays_summary(rows, g5):
    """Per-array AOL_rem / lat_rem / MLP_rem (mean over rounds) and the C_TOR variant."""
    outcome = (g5 or {}).get("outcome")
    variant = {"pass": "aol", "latency_only": "lat"}.get(outcome, "none")
    reason = (g5 or {}).get("reason") if g5 else "G5 not run"
    arrays = {}
    for a in ("codes", "neighbors", "offsets"):
        sel = [r for r in rows if r["label"] == f"only_{a}_remote" and r["filter"] == "rem"]
        if not sel:
            variant, reason = "none", f"no TOR rows for only_{a}_remote"
            continue
        f = lambda k: sum(float(r[k]) for r in sel) / len(sel)  # noqa: E731
        arrays[a] = {"aol_rem": f("aol"), "lat_rem": f("lat"), "mlp_rem": f("mlp"), "rounds": len(sel)}
    return {"variant": variant, "g5_outcome": outcome, "reason": reason, "arrays": arrays}


# --------------------------------------------------------------- runs (server)
def socket0_cpu():
    try:
        return open("/sys/devices/system/node/node0/cpulist").read().strip().split(",")[0].split("-")[0]
    except OSError:
        return "0"


def perf_stat_tor(events, cmd, out, fifo=None):
    perf = os.environ.get("PERF", "perf")
    pc = [perf, "stat", "-a", "-C", socket0_cpu(), "-x", ",", "-o", out, "-e", ",".join(e for _, e in events)]
    if fifo:
        pc += ["-D", "-1", "--control", f"fifo:{fifo[0]},{fifo[1]}"]
    return pc + ["--"] + cmd


def search_cmd(placement, ef, nq, jsonl, fifo):
    return ["numactl", "--cpunodebind=0", "--membind=0", os.path.join(os.environ.get("BIN", REPO + "/build"), "hnsw_run"),
            "--index", os.environ["INDEX"], "--data", os.environ["SIFT_DIR"], "--ef", str(ef), "--threads", "1",
            "--search-mode", "perquery", "--queries", "learn", "--nq", str(nq), "--placement", placement,
            "--repeats", "1", "--out", jsonl, "--perf-ctl", f"{fifo[0]},{fifo[1]}", "--tag", "tor"]


def run_search(placement, tier, ef, nq, raw):
    os.makedirs(raw, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="torctl_")
    ctl, ack = os.path.join(tmp, "ctl"), os.path.join(tmp, "ack")
    os.mkfifo(ctl)
    os.mkfifo(ack)
    evs = event_list(read_pmus(), tier)
    tag = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(placement))
    out, jsonl = os.path.join(raw, f"{tag}_{tier}.perf.csv"), os.path.join(raw, f"{tag}_{tier}.jsonl")
    if os.path.exists(jsonl):
        os.remove(jsonl)
    r = subprocess.run(perf_stat_tor(evs, search_cmd(placement, ef, nq, jsonl, (ctl, ack)), out, (ctl, ack)),
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"perf stat (TOR) failed: {r.stderr[-500:]}")
    run = json.loads(open(jsonl).read().splitlines()[-1])
    vals = parse_stat(open(out).read())
    d = derive(vals, run["timed_s"])
    d.update({"timed_s": run["timed_s"], "nq": run["nq"], "per_cha": vals})
    return d


def chase_perf_cmd(node, steps, tier, core, out, fifo):
    """perf stat command for one pointer-chase run, counted only in the timed chase loop (control FIFO):
    the chase's buffer setup (a 512 MB index shuffle on node 0) and warm-up are outside the window."""
    chase = [os.path.join(os.environ.get("BIN", REPO + "/build"), "chase"), str(node), str(steps), f"{fifo[0]},{fifo[1]}"]
    cmd = ["numactl", "--cpunodebind=0"] + chase
    perf = os.environ.get("PERF", "perf")
    if core:
        return [perf, "stat", "-x", ",", "-o", out, "-e",
                "mem_load_l3_miss_retired.remote_dram,mem_load_l3_miss_retired.local_dram",
                "-D", "-1", "--control", f"fifo:{fifo[0]},{fifo[1]}", "--"] + cmd
    return perf_stat_tor(event_list(read_pmus(), tier), cmd, out, fifo)


def run_chase(node, steps, tier=None, core=False, raw=None):
    """Counts of the pointer chase's timed loop (buffer on `node`, CPU on node 0)."""
    out = os.path.join(raw, f"chase{node}_{tier or 'core'}.perf.csv")
    tmp = tempfile.mkdtemp(prefix="chasectl_")
    ctl, ack = os.path.join(tmp, "ctl"), os.path.join(tmp, "ack")
    os.mkfifo(ctl)
    os.mkfifo(ack)
    r = subprocess.run(chase_perf_cmd(node, steps, tier, core, out, (ctl, ack)), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"chase perf failed: {r.stderr[-400:]}")
    ns = float(re.search(r"([0-9.]+) ns", r.stdout).group(1))
    vals = parse_stat(open(out).read())
    # seconds of the counted window (the timed loop), for the uncore clock rate
    return {"vals": vals, "seconds": ns * steps / 1e9, "chase_ns": ns}


def cmd_g5(a):
    raw = a.raw_dir
    os.makedirs(raw, exist_ok=True)
    res = {"steps": a.steps}
    try:
        chases = {}
        for node, tier_own in ((1, "rem"), (0, "loc")):
            core = run_chase(node, a.steps, core=True, raw=raw)
            rem = run_chase(node, a.steps, tier="rem", raw=raw)
            loc = run_chase(node, a.steps, tier="loc", raw=raw)
            drem, dloc = derive(rem["vals"], rem["seconds"]), derive(loc["vals"], loc["seconds"])
            own = drem if tier_own == "rem" else dloc
            chases[node] = {"ins_rem": drem["I"], "ins_loc": dloc["I"],
                            "core_rem": core["vals"].get("mem_load_l3_miss_retired.remote_dram") or 0.0,
                            "core_loc": core["vals"].get("mem_load_l3_miss_retired.local_dram") or 0.0,
                            "lat_ns": own["lat_ns"], "lat_cycles": own["lat"], "unc_ghz": own["unc_ghz"],
                            "chase_ns": core["chase_ns"], "n_cha": drem["n_cha"]}
        s = run_search("remote", "rem", a.ef, a.nq, os.path.join(raw, "search"))
        core_csv = os.path.join(raw, "search_core.csv")
        if os.path.exists(core_csv):
            os.remove(core_csv)
        subprocess.run([sys.executable, os.path.join(REPO, "scripts", "perf_run.py"), "--group", "CORE_B", "--csv", core_csv,
                        "--run-id", "g5_core", "--placement", "remote", "--ef", str(a.ef), "--queries", "learn",
                        "--nq", str(a.nq)], check=True)
        a.core_mlp = float(list(csv.DictReader(open(core_csv)))[-1]["mlp"])
        res.update({"chase_remote": chases[1], "chase_local": chases[0],
                    "search_all_remote": {k: s[k] for k in ("lat", "mlp", "aol", "unc_ghz", "lat_ns", "n_cha")}})
        res.update(g5_decide(chases[1], chases[0], s["mlp"], a.core_mlp))
    except Exception as e:  # any failure -> fail outcome, never stop the campaign
        res.update({"outcome": "fail", "reason": f"G5 measurement error: {e}"})
    with open(a.out, "w") as f:
        json.dump(res, f, indent=1)
    gates = os.environ.get("GATES", os.path.join(REPO, "results", "gates"))
    os.makedirs(gates, exist_ok=True)
    with open(os.path.join(gates, "G5.md"), "w") as f:
        f.write(f"# Gate G5: TOR counters\n\nOutcome: **{res['outcome']}**. {res.get('reason', '')}\n\n"
                f"```\n{json.dumps(res, indent=1)}\n```\n")
    print(f"G5: {res['outcome']} ({res.get('reason', '')})")
    return 0


def cmd_run(a):
    tiers = ["rem"] + (["loc"] if a.label == "local" else [])
    new = not os.path.exists(a.csv)
    os.makedirs(os.path.dirname(os.path.abspath(a.csv)), exist_ok=True)
    with open(a.csv, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["label", "round", "filter", "n_cha", "T1", "T2", "I", "lat", "mlp", "aol", "unc_ghz",
                        "lat_ns", "timed_s", "nq"])
        for t in tiers:
            d = run_search(a.placement, t, a.ef, a.nq, os.path.join(a.raw_dir, f"r{a.round}_{a.label}"))
            w.writerow([a.label, a.round, t, d["n_cha"], d["T1"], d["T2"], d["I"], d["lat"], d["mlp"], d["aol"],
                        d["unc_ghz"], d["lat_ns"], d["timed_s"], d["nq"]])
    return 0


def cmd_arrays(a):
    rows = list(csv.DictReader(open(a.csv))) if os.path.exists(a.csv) else []
    g5 = json.load(open(a.g5)) if a.g5 and os.path.exists(a.g5) else None
    out = arrays_summary(rows, g5)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps(out))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("events")
    e.add_argument("--filter", default="rem", choices=["rem", "loc"])
    e.add_argument("--sysfs", default=SYSFS)
    r = sub.add_parser("run")
    for k in ("placement", "label", "csv"):
        r.add_argument(f"--{k}", required=True)
    r.add_argument("--round", type=int, default=0)
    r.add_argument("--ef", type=int, required=True)
    r.add_argument("--nq", type=int, default=10000)
    r.add_argument("--raw-dir", default="/tmp/tor")
    g = sub.add_parser("g5")
    g.add_argument("--out", required=True)
    g.add_argument("--ef", type=int, required=True)
    g.add_argument("--nq", type=int, default=10000)
    g.add_argument("--steps", type=int, default=100_000_000)
    g.add_argument("--core-mlp", type=float, default=None)
    g.add_argument("--raw-dir", default="/tmp/g5")
    y = sub.add_parser("arrays")
    y.add_argument("--g5")
    y.add_argument("--csv", required=True)
    y.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "events":
        for name, ev in event_list(read_pmus(a.sysfs), a.filter):
            print(name, ev)
        return 0
    return {"run": cmd_run, "g5": cmd_g5, "arrays": cmd_arrays}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
