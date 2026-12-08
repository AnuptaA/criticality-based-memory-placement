#!/usr/bin/env python3
"""PEBS sampling of remote-DRAM misses (signal M): pilot, tuning, main run.

  pebs.py record --period N --placement remote --nq NQ --out PREFIX --ef EF
      perf record (started disabled, toggled by hnsw_run via the control FIFO,
      so only the search phase is sampled) of hnsw_run on training queries,
      then parse_perf.py -> PREFIX.pages.csv, PREFIX.nodes.csv,
      PREFIX.summary.json; hnsw_run's line -> PREFIX.run.jsonl.

  pebs.py tune --metrics TRACE_PAGES.csv --pilot-dir DIR --out tune.json --ef EF
      Pilot run under `remote`, then choose the period N and the query count
      so that the pages in the top 10% of the universe by the pilot's own
      sample count each receive >= 50 samples, without throttling. A pilot
      whose 10%-boundary page got no sample is repeated at a 4x smaller period
      (at most twice). G2 (exit 12, results/gates/G2.md) fires only if even
      these pages cannot reach the target within the cap.

  pebs.py main --tune tune.json --out PREFIX --ef EF [--factor 4] [--cap-min 50]
      The main run: the tuned period with `factor` x the pilot-derived query
      count (capped at --cap-min minutes from the pilot's time per query), then
      `verify`. A run already recorded and parsed with the same period and
      query count is verified, not recorded again (resume after a stop).

  pebs.py verify --prefix PREFIX --metrics TRACE_PAGES.csv [--cap-min 50]
      Boundary page >= 50 samples, no throttling, lost samples (LOST chunks)
      <= 0.01% of the recorded samples; otherwise one corrective run within the
      main-run cap, else G2. Writes results/gates/G2_<config>.md on every path.

Event: mem_load_l3_miss_retired.remote_dram:pp (-d -W).
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EVENTS = {"remote_miss": "mem_load_l3_miss_retired.remote_dram:pp"}
TARGET = 50          # samples per page in the main run
TOP_FRAC = 0.10      # top 10% of the page universe
CAP_S = 45 * 60      # per-configuration cap on the main run
EXIT_G2, EXIT_G1 = 12, 11
NQ_LEARN = 100000
# Keep the expected sample rate at or below this fraction of the kernel's
# perf_event_max_sample_rate: above it the kernel throttles the event every
# tick, the run silently delivers fewer samples than planned, and M = N x
# samples no longer estimates the miss count (seen in earlier runs).
RATE_FRAC = 0.5
RERUN_MARGIN = 1.25
# Lost samples (ring-buffer overruns, PERF_RECORD_LOST) are tolerated up to this fraction of the
# recorded samples; throttling is never tolerated.
LOST_TOL = 1e-4
MAIN_CAP_MIN = 50    # main run and its corrective run (pebs.py main --cap-min)
MMAP = "256M"        # perf record ring buffer (-m); larger than the default to avoid LOST chunks
SETUP_MAX_SAMPLE_RATE = 100000  # tools/machine_settings.sh


def max_sample_rate():
    try:
        return int(open("/proc/sys/kernel/perf_event_max_sample_rate").read().strip())
    except (OSError, ValueError):
        return 100000


def perf_stats(perf, data):
    """THROTTLE and LOST record counts from `perf report --stats` (0 if absent)."""
    out = {"throttle_events": 0, "lost_events": 0, "lost_samples": 0}
    p = subprocess.run([perf, "report", "--stats", "-i", data], capture_output=True, text=True)
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "events:" and parts[2].isdigit():
            key = {"THROTTLE": "throttle_events", "LOST": "lost_events", "LOST_SAMPLES": "lost_samples"}.get(parts[0])
            if key:
                out[key] = int(parts[2])
    out["stats_ok"] = p.returncode == 0
    return out


def lost_in_records(perf, data):
    """Samples dropped in PERF_RECORD_LOST chunks (sum of their `lost` counts)."""
    p = subprocess.run([perf, "script", "--show-lost-events", "-F", "event", "-i", data],
                       capture_output=True, text=True)
    return sum(int(m.group(1)) for m in re.finditer(r"PERF_RECORD_LOST lost (\d+)", p.stdout))


def lost_total(summary):
    """Lost samples: LOST_SAMPLES records plus the samples of the LOST chunks."""
    return int(summary.get("lost_samples", 0)) + int(summary.get("lost_in_chunks", 0))


def boundary_samples(pages, universe, frac=TOP_FRAC):
    """Samples of the boundary page of the top `frac` of the universe by sample count."""
    n_top = max(1, int(round(frac * universe)))
    s = np.sort(np.asarray(pages, dtype=np.float64))[::-1]
    s = np.r_[s, np.zeros(max(0, n_top - len(s)))][:n_top]
    return float(s[-1])


def verify_main(summary, pages, universe, target=TARGET, cap_s=MAIN_CAP_MIN * 60, max_rate=None):
    """Check a main PEBS run: the top 10% of pages by its own sample count each got
    >= target samples, perf throttled nothing, and lost samples are at most LOST_TOL of the
    recorded samples. Returns (status, info): "ok"; "rerun" with info["period"]/info["nq"] for one
    corrective run (more queries, and a larger period if throttled or over the lost tolerance;
    within cap_s, the main-run cap); or "unreachable" (G2)."""
    b = boundary_samples(pages, universe)
    thr = int(summary.get("throttle_events", 0))
    lost = lost_total(summary)
    recorded = float(summary.get("samples_pid", 0))
    lost_frac = lost / recorded if recorded else (1.0 if lost else 0.0)
    lost_ok = lost_frac <= LOST_TOL
    info = {"boundary_samples": b, "target": target, "throttle_events": thr, "lost_samples": lost,
            "lost_events": int(summary.get("lost_events", 0)), "lost_frac": lost_frac, "lost_tol": LOST_TOL,
            "throttle_or_lost": thr + (0 if lost_ok else lost), "cap_s": cap_s,
            "period": int(summary["period"]), "nq": int(summary["nq"])}
    if b >= target and thr == 0 and lost_ok:
        return "ok", info
    period, nq = int(summary["period"]), int(summary["nq"])
    tq = float(summary["timed_s"]) / nq
    if thr > 0 or not lost_ok:
        # throttled or losing samples: observed rate is the cap, true rate unknown -> at least double the period
        rate = recorded / float(summary["timed_s"])
        lim = RATE_FRAC * (max_rate or max_sample_rate())
        period = int(math.ceil(period * max(2.0, rate / lim)))
        b_eff = b * int(summary["period"]) / period
    else:
        b_eff = b
    scale = target / max(b_eff, 1e-9) * RERUN_MARGIN
    new_nq = max(nq, int(math.ceil(nq * scale / NQ_LEARN)) * NQ_LEARN)
    info.update({"period": period, "nq": new_nq, "est_seconds": new_nq * tq})
    if b_eff <= 0 or new_nq * tq > cap_s:
        return "unreachable", info
    return "rerun", info


def env(k, d):
    return os.environ.get(k, d)


def record(event, period, placement, nq, out, ef=64, dry=False):
    perf = env("PERF", "perf")
    pdir = os.path.join(env("PERF_DIR", "/tmp"), "pebs")
    os.makedirs(pdir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    data = out + ".perf.data" if env("PERF_DATA_NEXT_TO_OUT", "1") == "1" else \
        os.path.join(pdir, os.path.basename(out) + ".perf.data")
    jsonl = out + ".run.jsonl"
    layout = out + ".layout.json"
    for p in (jsonl,):
        if os.path.exists(p):
            os.remove(p)
    tmp = tempfile.mkdtemp(prefix="pebsctl_")
    ctl, ack = os.path.join(tmp, "ctl"), os.path.join(tmp, "ack")
    os.mkfifo(ctl)
    os.mkfifo(ack)
    hn = ["numactl", "--cpunodebind=0", "--membind=0", os.path.join(env("BIN", REPO + "/build"), "hnsw_run"),
          "--index", env("INDEX", ""), "--data", env("SIFT_DIR", ""), "--ef", str(ef), "--threads", "1",
          "--search-mode", "perquery", "--queries", "learn", "--nq", str(nq), "--placement", placement,
          "--repeats", "1", "--out", jsonl, "--layout", layout, "--perf-ctl", f"{ctl},{ack}",
          "--tag", f"pebs:{event}:{placement}:N={period}"]
    cmd = [perf, "record", "-e", EVENTS[event], "-c", str(int(period)), "-d", "-W", "-m", env("PEBS_MMAP", MMAP), "-o", data,
           "-D", "-1", "--control", f"fifo:{ctl},{ack}", "--"] + hn
    if dry:
        print("[dry-run]", " ".join(cmd))
        return None
    log = out + ".record.log"
    with open(log, "w") as f:
        rc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
    if rc != 0:
        al.die(f"perf record failed (rc={rc}); see {log}")
    rlog = open(log).read()
    throttled = "throttl" in rlog.lower() or "lost" in rlog.lower()
    rc = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "parse_perf.py"), "--perf-data", data,
                         "--perf", perf, "--layout", layout, "--out", out]).returncode
    if rc != 0:
        al.die("parse_perf failed")
    summ = al.load_json(out + ".summary.json")
    run = json.loads(open(jsonl).read().splitlines()[-1])
    summ.update(perf_stats(perf, data))
    summ["lost_in_chunks"] = lost_in_records(perf, data) if summ.get("lost_events", 0) else 0
    summ["mmap"] = env("PEBS_MMAP", MMAP)
    summ.update({"event": event, "period": period, "placement": placement, "nq": nq, "ef": int(ef),
                 "timed_s": run["timed_s"], "throttle_or_lost_in_log": throttled, "perf_data": data})
    al.write_json(out + ".summary.json", summ)
    if env("KEEP_PERF_DATA", "1") != "1":
        os.remove(data)
    return summ


def trace_metrics(metrics_csv):
    pm = pd.read_csv(metrics_csv)
    return pm[["array", "page_index", "H"]], len(pm)


def decide(pilot_samples, universe, nq_p, period_p, tq_p, target=TARGET, cap_s=CAP_S, min_period=20,
           frac=TOP_FRAC):
    """Choose (period, nq) from one pilot run.

    pilot_samples: samples per page in the pilot (pages with no sample may be
    absent). The criterion pages are the top `frac` of the universe by these
    counts; their minimum (the boundary page) must reach `target` in the main
    run. Returns (status, best, boundary): status is "ok", "sparse_pilot"
    (boundary page has 0 pilot samples: rerun the pilot denser) or
    "unreachable" (G2)."""
    n_top = max(1, int(round(frac * universe)))
    s = np.sort(np.asarray(pilot_samples, dtype=np.float64))[::-1]
    s = np.r_[s, np.zeros(max(0, n_top - len(s)))][:n_top]
    boundary = float(s[-1])
    if boundary <= 0:
        return "sparse_pilot", None, boundary
    best = None
    for k in range(-8, 11):
        N = max(min_period, int(round(period_p * 2.0 ** k)))
        rate = boundary * (period_p / N) / nq_p        # expected samples per query at the boundary page
        nq = max(NQ_LEARN, int(math.ceil(target / rate / NQ_LEARN)) * NQ_LEARN)
        tq = tq_p * max(1.0, period_p / N)             # conservative sampling-overhead model
        # Prefer the fewest queries (one training pass if possible; repeat the
        # set only when needed), then the largest period (least intrusive).
        if nq * tq <= cap_s and (best is None or (nq, -N) < (best["nq"], -best["period"])):
            best = {"period": N, "nq": nq, "est_seconds": nq * tq, "est_boundary_samples": rate * nq}
    return ("ok" if best else "unreachable"), best, boundary


def h4_from_pages(trace_pm, pages):
    m = trace_pm.merge(pages[["array", "page_index", "samples"]], on=["array", "page_index"], how="left")
    return al.h4_counts(m["H"], m["samples"].fillna(0), m["array"].to_numpy(), m["page_index"].to_numpy())


def tune(a):
    trace_pm, universe = trace_metrics(a.metrics)
    pm_ef = al.load_json(a.metrics + ".manifest.json").get("ef") if os.path.exists(a.metrics + ".manifest.json") else None
    if pm_ef is not None and int(pm_ef) != int(a.ef):
        al.die(f"tune --ef {a.ef} but {a.metrics} is for ef {pm_ef}")
    os.makedirs(a.pilot_dir, exist_ok=True)
    res, report, failed = {}, [], False
    for event, period_p in (("remote_miss", a.pilot_period_remote),):
        attempts = []
        for attempt in range(3):
            pre = os.path.join(a.pilot_dir, f"pilot_{event}_{attempt}")
            summ = record(event, period_p, "remote", a.pilot_nq, pre, ef=a.ef, dry=a.dry_run)
            if a.dry_run:
                break
            pages = pd.read_csv(pre + ".pages.csv")
            pages = pages[pages["array"].isin(al.RANKED_ARRAYS)]
            tq = summ["timed_s"] / a.pilot_nq
            pilot_thr = summ.get("throttle_events", 0) + summ.get("lost_events", 0)
            # true event rate from the pilot (valid when it was not throttled) -> period floor
            ev_rate = summ["samples_pid"] * period_p / summ["timed_s"]
            msr = max_sample_rate()
            floor = max(20, int(math.ceil(ev_rate / (RATE_FRAC * msr))))
            status, best, boundary = decide(pages["samples"].to_numpy(), universe, a.pilot_nq, period_p, tq,
                                            min_period=floor)
            if pilot_thr > 0:
                status, best = "throttled_pilot", None
            attempts.append({"period": period_p, "nq": a.pilot_nq, "status": status, "boundary_samples": boundary,
                             "pages_with_samples": int((pages["samples"] > 0).sum()),
                             "time_per_query_us": tq * 1e6, "pilot_throttle_or_lost": int(pilot_thr),
                             "event_rate_per_s": ev_rate, "max_sample_rate": msr, "min_period_rate": floor})
            if status == "throttled_pilot":
                period_p = period_p * 4  # pilot itself throttled: sample sparser (counts as an attempt)
                continue
            if status != "sparse_pilot":
                break
            period_p = max(1, period_p // 4)
        if a.dry_run:
            continue
        entry = {"pilot_attempts": attempts, "main": best, "status": status}
        if event == "remote_miss":
            entry["h4_pilot"] = h4_from_pages(trace_pm, pages)
        res[event] = entry
        report.append(f"- {event}: attempts {attempts}; choice: {best}" +
                      (f"; H4 (pilot): {entry['h4_pilot']}" if event == "remote_miss" else ""))
        failed |= status != "ok"
    if a.dry_run:
        return 0
    al.write_json(a.out, {"ef": int(a.ef), "target": TARGET, "top_frac": TOP_FRAC, "cap_s": CAP_S,
                          "criterion": "top 10% of pages by the pilot's own sample count for the event",
                          "events": res})
    if failed:
        msg = (f"ef {a.ef}: PEBS sample target unreachable: even the top 10% of pages by pilot sample count cannot reach "
               f"{TARGET} samples each within ~{CAP_S // 60} min per configuration.\n\n" + "\n".join(report) +
               "\n\nOptions: coarser regions (e.g. 64 KB) or top-pages-only analysis.")
        os.makedirs(os.path.join(REPO, "results", "gates"), exist_ok=True)
        gname = f"G2_{os.environ.get('CONFIG', 'ef' + str(int(a.ef)))}.md"
        with open(os.path.join(REPO, "results", "gates", gname), "w") as f:
            f.write("# Decision gate G2\n\n" + msg + "\n")
        print(msg, file=sys.stderr)
        return EXIT_G2
    print("\n".join(report))
    return 0


def main_plan(choice, tq, factor=4, cap_s=50 * 60):
    """Main-run query count: factor x the pilot-derived count, capped by time."""
    nq = int(choice["nq"]) * factor
    capped = False
    if nq * tq > cap_s:
        nq = max(int(choice["nq"]), int(cap_s / tq) // 1000 * 1000)
        capped = True
    return {"period": int(choice["period"]), "nq": int(nq), "factor": factor, "capped": capped,
            "est_seconds": nq * tq}


def recorded(out, period, nq):
    """A completed (recorded and parsed) run with this period and query count is already at `out`."""
    p = out + ".summary.json"
    if not (os.path.exists(p) and os.path.exists(out + ".pages.csv")):
        return False
    s = al.load_json(p)
    return int(s.get("period", -1)) == int(period) and int(s.get("nq", -1)) == int(nq) and "parsed" in s


def main_run(a):
    t = al.load_json(a.tune)
    ev = t["events"]["remote_miss"]
    att = [x for x in ev["pilot_attempts"] if x.get("status") == "ok"][-1]
    plan = main_plan(ev["main"], att["time_per_query_us"] / 1e6, a.factor, a.cap_min * 60)
    planned_rate = att["event_rate_per_s"] / plan["period"]  # expected samples/s
    msr0 = max_sample_rate()
    print(f"pebs main: {plan}; perf_event_max_sample_rate {msr0}, planned sample rate {planned_rate:.0f}/s")
    if recorded(a.out, plan["period"], plan["nq"]):
        print("pebs main: run already recorded and parsed; verifying it")
        summ = al.load_json(a.out + ".summary.json")
    else:
        summ = record("remote_miss", plan["period"], "remote", plan["nq"], a.out, ef=a.ef)
    summ["plan"] = dict(summ.get("plan") or {}, **plan)
    summ.update({"max_sample_rate_start": msr0, "max_sample_rate_end": max_sample_rate(),
                 "planned_sample_rate": planned_rate})
    al.write_json(a.out + ".summary.json", summ)
    vargs = argparse.Namespace(prefix=a.out, metrics=a.metrics, cap_min=a.cap_min)
    rc = verify(vargs)
    if rc == 3:  # one corrective run (more queries; larger period if throttled or losing samples)
        info = al.load_json(a.out + ".verify.json")
        print(f"pebs main: corrective run {info}")
        if not recorded(a.out, info["period"], info["nq"]):
            summ = record("remote_miss", info["period"], "remote", info["nq"], a.out, ef=a.ef)
        else:
            summ = al.load_json(a.out + ".summary.json")
        summ["plan"] = dict(plan, corrective=info)
        summ.update({"max_sample_rate_start": msr0, "max_sample_rate_end": max_sample_rate(),
                     "planned_sample_rate": att["event_rate_per_s"] / info["period"]})
        al.write_json(a.out + ".summary.json", summ)
        rc = verify(vargs, corrective=True)
        rc = EXIT_G2 if rc == 3 else rc
    return rc


def gate_report(summ, info, corrective=False):
    """G2 report for the main run, on every path (ok, corrective run, unreachable)."""
    gates = os.environ.get("GATES", os.path.join(REPO, "results", "gates"))
    os.makedirs(gates, exist_ok=True)
    name = os.environ.get("CONFIG", "ef" + str(int(summ.get("ef", 0))))
    m0, m1 = summ.get("max_sample_rate_start"), summ.get("max_sample_rate_end")
    pr = summ.get("planned_sample_rate")
    lowered = m0 is not None and m1 is not None and m1 < m0
    below = lowered and pr is not None and m1 < pr
    lines = [f"# Gate G2: PEBS main run ({name})", "",
             f"Status: **{info['status']}**" + (" (after the corrective run)" if corrective else ""), "",
             f"- run: period {summ.get('period')}, {summ.get('nq')} training queries, {summ.get('timed_s', 0):.1f} s timed, "
             f"{int(summ.get('samples_pid', 0))} samples",
             f"- boundary page (top 10%): {info['boundary_samples']:g} samples (target {info['target']})",
             f"- throttle events: {info['throttle_events']} (none tolerated)",
             f"- lost samples: {info['lost_samples']} in {info['lost_events']} LOST record(s), "
             f"{100 * info['lost_frac']:.4f}% of recorded samples (tolerance {100 * info['lost_tol']:.2f}%)",
             f"- perf_event_max_sample_rate: {m0} at start, {m1} at end; planned sample rate {pr:.0f}/s"
             if pr is not None else f"- perf_event_max_sample_rate: {m0} at start, {m1} at end",
             f"- ring buffer: -m {summ.get('mmap', 'default')}; cap {info['cap_s'] / 60:g} min"]
    if lowered:
        lines.append(f"- the kernel lowered perf_event_max_sample_rate during the step ({m0} -> {m1})" +
                     ("; **below the planned sample rate**" if below else "; still above the planned sample rate"))
    if info["status"] == "rerun":
        lines.append(f"- corrective run: period {info['period']}, {info['nq']} queries, est {info['est_seconds']:.0f} s")
    if info["status"] == "unreachable":
        lines.append(f"- corrective run needed (period {info['period']}, {info['nq']} queries, "
                     f"est {info.get('est_seconds', 0):.0f} s) does not fit the cap: G2")
    with open(os.path.join(gates, f"G2_{name}.md"), "w") as f:
        f.write("\n".join(lines) + "\n")


def verify(a, corrective=False):
    trace_pm, universe = trace_metrics(a.metrics)
    summ = al.load_json(a.prefix + ".summary.json")
    if summ.get("lost_events", 0) and "lost_in_chunks" not in summ and os.path.exists(summ.get("perf_data", "")):
        summ["lost_in_chunks"] = lost_in_records(env("PERF", "perf"), summ["perf_data"])
        al.write_json(a.prefix + ".summary.json", summ)
    pages = pd.read_csv(a.prefix + ".pages.csv")
    pages = pages[pages["array"].isin(al.RANKED_ARRAYS)]
    status, info = verify_main(summ, pages["samples"].to_numpy(), universe,
                               cap_s=getattr(a, "cap_min", MAIN_CAP_MIN) * 60)
    info["status"] = status
    al.write_json(a.prefix + ".verify.json", info)
    gate_report(summ, info, corrective)
    print(json.dumps(info))
    return {"ok": 0, "rerun": 3}.get(status, EXIT_G2)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--event", default="remote_miss", choices=sorted(EVENTS))
    r.add_argument("--period", type=int, required=True)
    r.add_argument("--placement", required=True, choices=["local", "remote"])
    r.add_argument("--nq", type=int, default=NQ_LEARN)
    r.add_argument("--ef", type=int, default=64)
    r.add_argument("--out", required=True)
    r.add_argument("--dry-run", action="store_true")
    t = sub.add_parser("tune")
    t.add_argument("--metrics", required=True)
    t.add_argument("--pilot-dir", required=True)
    t.add_argument("--out", required=True)
    t.add_argument("--pilot-nq", type=int, default=20000)
    t.add_argument("--ef", type=int, default=64)
    t.add_argument("--pilot-period-remote", type=int, default=200)
    t.add_argument("--dry-run", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--prefix", required=True)
    v.add_argument("--metrics", required=True)
    v.add_argument("--cap-min", type=float, default=MAIN_CAP_MIN)
    u = sub.add_parser("main")
    u.add_argument("--tune", required=True)
    u.add_argument("--metrics", required=True)
    u.add_argument("--out", required=True)
    u.add_argument("--ef", type=int, required=True)
    u.add_argument("--factor", type=int, default=4)
    u.add_argument("--cap-min", type=float, default=50)
    a = ap.parse_args(argv)
    if a.cmd == "main":
        return main_run(a)
    if a.cmd == "verify":
        return verify(a)
    if a.cmd == "record":
        record(a.event, a.period, a.placement, a.nq, a.out, a.ef, a.dry_run)
        return 0
    return tune(a)


if __name__ == "__main__":
    sys.exit(main())
