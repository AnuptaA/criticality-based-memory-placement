#!/usr/bin/env python3
"""Run hnsw_run under `perf stat` with one counter group; append CSV rows.

Modes (R3; NOTES.md gate G1):
  fifo        (default) perf stat -D -1 --control fifo:CTL,ACK; hnsw_run enables
              counters right before the timed loop and disables them right after.
              Requires a passing exp/perf_probe.sh (marker file); otherwise this
              script stops with the G1 exit code. Never falls back on its own.
  amortized   (only when PERF_MODE=amortized is set explicitly, after A approves)
              whole-run counting with the query set repeated so that setup is
              < 2% of counted cycles; setup_frac = cycles of a --load-only run /
              counted cycles, measured per run; rows above 2% are flagged.
  subtracted  (only when PERF_MODE=subtracted is set explicitly) whole-run
              counting minus a --load-only run's counts; raw values kept.

Every row records perf_mode and setup_frac.

Usage: perf_run.py --group G1 --csv OUT.csv --run-id ID --placement local --ef 64
                   [--threads 1] [--search-mode perquery] [--queries query] [--nq N]
                   [--repeat 0] [--tag STR] [--dry-run]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXIT_G1, EXIT_SKIP = 11, 77

A1 = "offcore_requests_outstanding.cycles_with_demand_data_rd"
A2 = "offcore_requests_outstanding.demand_data_rd"
A3 = "offcore_requests.demand_data_rd"
GROUPS = {
    "G1": [[A1], [A2], [A3]],
    "G2": [["cycle_activity.stalls_l3_miss"], ["mem_load_l3_miss_retired.local_dram"],
           ["mem_load_l3_miss_retired.remote_dram"]],
    "G3": [["mem_load_retired.l3_hit"], ["mem_load_retired.l3_miss"],
           ["dtlb_load_misses.walk_active", "dtlb_load_misses.miss_causes_a_walk"]],
    # uncore, system-wide; UPI data flits and DRAM CAS reads
    "G4": [["unc_upi_txl_flits.all_data"], ["unc_upi_rxl_flits.all_data"], ["unc_m_cas_count.rd"]],
    # optional step 7 (A, 2026-12-02 morning): load-latency event counted (not sampled) next to retired loads,
    # to test X1 (PEBS ldlat samples x N ~ 1.1% of counted loads)
    "G5": [["cpu/mem-loads,ldlat=30/"], ["mem_inst_retired.all_loads"], ["mem_load_retired.l1_miss"],
           ["mem_load_retired.l3_miss"]],
}
OPTIONAL = {"G5"}  # not required by perf_events_check (G1 gate); run only on request
FIXED = ["cycles", "instructions"]


def env(name, default):
    return os.environ.get(name, default)


def perf_list(perf):
    cache = os.path.join(env("PERF_DIR", "/tmp"), ".perf_list.txt")
    if not os.path.exists(cache):
        out = subprocess.run([perf, "list", "--no-desc"], capture_output=True, text=True).stdout
        if not out.strip():
            out = subprocess.run([perf, "list"], capture_output=True, text=True).stdout
        with open(cache, "w") as f:
            f.write(out)
    return open(cache).read().lower()


def resolve_events(group, perf):
    """Pick available events (first available alternative); report missing ones.

    An event counts as listed only as a whole whitespace-separated token of the
    listing: a substring test wrongly accepted unc_m_cas_count.rd on perf 5.15,
    which lists only unc_m_cas_count.rd_reg and "Derived from unc_m_cas_count.rd."."""
    listing = set(perf_list(perf).split())
    chosen, missing = [], []
    for alts in GROUPS[group]:
        # raw PMU syntax (cpu/...) is not in `perf list`; perf itself rejects it if unsupported
        ok = next((e for e in alts if e.lower() in listing or e.startswith("cpu/")), None)
        (chosen.append(ok) if ok else missing.append("|".join(alts)))
    return chosen, missing


def parse_perf_csv(path):
    vals = {}
    for line in open(path):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(",")
        if len(parts) < 3:
            continue
        v, ev = parts[0], parts[2]
        if ev.startswith("cpu/") and not ev.endswith("/"):  # raw name with commas: cpu/mem-loads,ldlat=30/
            k = 3
            while k < len(parts) and not ev.endswith("/"):
                ev += "," + parts[k]
                k += 1
        ev = ev.split(":")[0].strip()
        try:
            vals[ev] = float(v)
        except ValueError:
            vals[ev] = float("nan")  # <not counted> / <not supported>
    # perf reports "cpu/event/" style names sometimes; normalize
    return {k.replace("cpu/", "").rstrip("/"): v for k, v in vals.items()}


def derive(row):
    g = lambda k: row.get(k, float("nan"))  # noqa: E731
    nan = float("nan")
    d = {}
    d["mlp"] = g(A2) / g(A1) if g(A1) else nan
    d["latency_cycles"] = g(A2) / g(A3) if g(A3) else nan
    d["aol_cycles"] = g(A1) / g(A3) if g(A3) else nan
    d["stall_frac"] = g("cycle_activity.stalls_l3_miss") / g("cycles") if g("cycles") else nan
    loc, rem = g("mem_load_l3_miss_retired.local_dram"), g("mem_load_l3_miss_retired.remote_dram")
    d["remote_miss_frac"] = rem / (loc + rem) if (loc + rem) else nan
    return d


def hnsw_cmd(a, out_jsonl, extra):
    return (["numactl", "--cpunodebind=0", "--membind=0", os.path.join(env("BIN", REPO + "/build"), "hnsw_run"),
             "--index", env("INDEX", ""), "--data", env("SIFT_DIR", ""), "--ef", str(a.ef), "--threads",
             str(a.threads), "--search-mode", a.search_mode, "--queries", a.queries, "--placement", a.placement,
             "--repeats", "1", "--out", out_jsonl, "--tag", a.tag or a.run_id]
            + (["--nq", str(a.nq)] if a.nq else []) + extra)


def perf_stat(perf, events, group, cmd, outfile, fifo=None):
    pc = [perf, "stat", "-x", ",", "-o", outfile, "-e", ",".join(FIXED + events)]
    if group == "G4":
        pc.append("-a")
    if fifo:
        pc += ["-D", "-1", "--control", f"fifo:{fifo[0]},{fifo[1]}"]
    return pc + ["--"] + cmd


def append_row(csv_path, row):
    import pandas as pd
    new = pd.DataFrame([row])
    if os.path.exists(csv_path) and os.path.getsize(csv_path) > 0:
        old = pd.read_csv(csv_path)
        new = pd.concat([old, new], ignore_index=True, sort=False)
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    new.to_csv(csv_path, index=False)


def run(cmd, log):
    with open(log, "a") as f:
        f.write("$ " + " ".join(cmd) + "\n")
        f.flush()
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--group", required=True, choices=sorted(GROUPS))
    ap.add_argument("--csv", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--placement", required=True)
    ap.add_argument("--ef", type=int, required=True)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--search-mode", default="perquery", choices=["perquery", "batched"])
    ap.add_argument("--queries", default="query", choices=["query", "learn"])
    ap.add_argument("--nq", type=int, default=0)
    ap.add_argument("--repeat", type=int, default=0)
    ap.add_argument("--tag", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    mode = env("PERF_MODE", "fifo")
    if mode not in ("fifo", "amortized", "subtracted"):
        al.die(f"unknown PERF_MODE={mode}", 2)
    perf = env("PERF", "perf")
    work = os.path.join(env("RUN_DIR", "/tmp"), "perf_stat", a.run_id)
    os.makedirs(work, exist_ok=True)
    log = os.path.join(work, "log.txt")
    if a.dry_run:
        print(f"[dry-run] perf_stat {a.group} mode={mode} placement={a.placement} ef={a.ef} threads={a.threads} "
              f"mode={a.search_mode} -> {a.csv}")
        return 0
    if mode == "fifo":
        marker = os.path.join(env("PERF_DIR", "/tmp"), ".perf_probe_ok")
        if not os.path.exists(marker):
            print("perf_run: FIFO control not verified (no perf_probe marker); run exp/perf_probe.sh. "
                  "Stopping at G1 (no silent fallback).", file=sys.stderr)
            return EXIT_G1
    events, missing = resolve_events(a.group, perf)
    if missing:
        print(f"perf_run: WARN events not available, skipped: {missing}", file=sys.stderr)
    stat_out = os.path.join(work, f"perf_{a.repeat}.csv")
    jsonl = os.path.join(work, f"run_{a.repeat}.jsonl")
    for p in (stat_out, jsonl):
        if os.path.exists(p):
            os.remove(p)
    raw = {}
    setup_frac = 0.0
    if mode == "fifo":
        tmp = tempfile.mkdtemp(prefix="perfctl_")
        ctl, ack = os.path.join(tmp, "ctl"), os.path.join(tmp, "ack")
        os.mkfifo(ctl)
        os.mkfifo(ack)
        cmd = hnsw_cmd(a, jsonl, ["--perf-ctl", f"{ctl},{ack}"])
        rc = run(perf_stat(perf, events, a.group, cmd, stat_out, (ctl, ack)), log)
        if rc != 0:
            print(f"perf_run: perf stat/hnsw_run failed rc={rc}; see {log}", file=sys.stderr)
            return 1
        vals = parse_perf_csv(stat_out)
    else:
        # whole-run counting; a load-only run of the same binary/placement gives setup cost
        lo_out, lo_json = os.path.join(work, f"perf_load_{a.repeat}.csv"), os.path.join(work, f"load_{a.repeat}.jsonl")
        rc = run(perf_stat(perf, events, a.group, hnsw_cmd(a, lo_json, ["--load-only"]), lo_out), log)
        if rc != 0:
            return 1
        load = parse_perf_csv(lo_out)
        nq_all = 100000 if a.queries == "learn" else 10000
        if not a.nq:
            a.nq = nq_all
        while True:
            if os.path.exists(jsonl):
                os.remove(jsonl)
            rc = run(perf_stat(perf, events, a.group, hnsw_cmd(a, jsonl, []), stat_out), log)
            if rc != 0:
                return 1
            vals = parse_perf_csv(stat_out)
            setup_frac = load.get("cycles", float("nan")) / vals.get("cycles", float("nan"))
            # amortized: lengthen the timed search (query set repeated) until setup < 2%
            if mode != "amortized" or not (setup_frac > 0.02) or a.nq >= 64 * nq_all:
                break
            a.nq = min(64 * nq_all, int(a.nq * max(2.0, 1.25 * setup_frac / 0.02)))
            print(f"perf_run: setup_frac={setup_frac:.3f} > 2%; retrying with nq={a.nq}", file=sys.stderr)
        if mode == "subtracted":
            raw = {f"raw_{k}": v for k, v in vals.items()}
            raw.update({f"load_{k}": v for k, v in load.items()})
            vals = {k: v - load.get(k, 0.0) for k, v in vals.items()}
    run_line = json.loads(open(jsonl).read().splitlines()[-1])
    man = run_line["manifest"]
    row = {"run_id": a.run_id, "placement": a.placement, "ef": a.ef, "threads": a.threads, "group": a.group,
           "repeat": a.repeat, "nq": run_line["nq"], "search_mode": a.search_mode, "queries": a.queries,
           "perf_mode": mode, "setup_frac": setup_frac, "setup_flag": bool(mode == "amortized" and setup_frac > 0.02),
           "mean_us": run_line["mean_us"], "timed_s": run_line["timed_s"], "missing_events": ";".join(missing),
           "simd_level": man.get("simd_level"), "faiss_lib": man.get("faiss_lib"),
           "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")}
    row["cycles"] = vals.get("cycles", float("nan"))
    row["instructions"] = vals.get("instructions", float("nan"))
    for e in events:
        row[e] = vals.get(e.replace("cpu/", "").rstrip("/"), vals.get(e, float("nan")))
    row.update(derive(row))
    row.update(raw)
    append_row(a.csv, row)
    print(f"perf_run: {a.run_id} {a.group} {a.placement} ef={a.ef} t={a.threads} mode={mode} "
          f"cycles={row['cycles']:.3g} mlp={row['mlp']:.3g} stall={row['stall_frac']:.3g}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
