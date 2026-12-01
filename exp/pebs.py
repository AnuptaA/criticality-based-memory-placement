#!/usr/bin/env python3
"""PEBS sampling for E3: record + parse, and sampling-period auto-tuning.

  pebs.py record --event remote_miss|ldlat --period N --placement remote|local
                 --nq NQ --out PREFIX [--ef 64]
      perf record (started disabled, toggled by hnsw_run via the control FIFO)
      of hnsw_run on training queries, then parse_perf.py -> PREFIX.pages.csv,
      PREFIX.nodes.csv, PREFIX.summary.json; hnsw_run's line -> PREFIX.run.jsonl.

  pebs.py tune --metrics TRACE_PAGE_METRICS.csv --pilot-dir DIR --out tune.json
      Pilot run per event, then choose the period N (and query count, repeating
      the training set if needed) so that pages in the top 10% by H receive
      >= TARGET samples each in the main run (TARGET=50; quantile PEBS_QUANTILE,
      default 0 = every page), with each main run capped at ~45 min. If no
      choice works, write the G2 report and exit 12.

Events:
  remote_miss : mem_load_l3_miss_retired.remote_dram:pp   (-d -W)
  ldlat       : cpu/mem-loads,ldlat=64/P                  (-d -W), threshold 64 cycles
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EVENTS = {"remote_miss": "mem_load_l3_miss_retired.remote_dram:pp", "ldlat": "cpu/mem-loads,ldlat=64/P"}
EXIT_G2, EXIT_G1 = 12, 11
NQ_LEARN = 100000


def env(k, d):
    return os.environ.get(k, d)


def record(event, period, placement, nq, out, ef=64, dry=False):
    perf = env("PERF", "perf")
    pdir = os.path.join(env("PERF_DIR", "/tmp"), "pebs")
    os.makedirs(pdir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    data = os.path.join(pdir, os.path.basename(out) + ".perf.data")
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
    cmd = [perf, "record", "-e", EVENTS[event], "-c", str(int(period)), "-d", "-W", "-o", data,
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
    rc = subprocess.run([sys.executable, os.path.join(REPO, "exp", "parse_perf.py"), "--perf-data", data,
                         "--perf", perf, "--layout", layout, "--out", out]).returncode
    if rc != 0:
        al.die("parse_perf failed")
    summ = al.load_json(out + ".summary.json")
    run = json.loads(open(jsonl).read().splitlines()[-1])
    summ.update({"event": event, "period": period, "placement": placement, "nq": nq,
                 "timed_s": run["timed_s"], "throttle_or_lost_in_log": throttled, "perf_data": data})
    al.write_json(out + ".summary.json", summ)
    if env("KEEP_PERF_DATA", "1") != "1":
        os.remove(data)
    return summ


def top10_pages(metrics_csv):
    pm = pd.read_csv(metrics_csv)
    n = int(round(0.10 * len(pm)))
    idx = al.top_n(pm["H"].to_numpy(np.float64), pm["array"].to_numpy(), pm["page_index"].to_numpy(), n)
    return pm.iloc[idx][["array", "page_index"]]


def choose(samples_top, nq_p, period_p, tq_p, target=50, quantile=0.0, cap_s=45 * 60, min_period=20):
    """Pick (period, nq) for the main run, or None. samples_top: pilot samples per top-10% page."""
    q = float(np.quantile(samples_top, quantile)) if len(samples_top) else 0.0
    if q <= 0:
        return None, q
    best = None
    for k in range(-6, 7):
        N = max(min_period, int(round(period_p * 2.0 ** k)))
        rate = q * (period_p / N) / nq_p          # expected samples per query at the quantile page
        nq = max(NQ_LEARN, int(math.ceil(target / rate / NQ_LEARN)) * NQ_LEARN)
        tq = tq_p * max(1.0, period_p / N)        # conservative sampling-overhead model
        if nq * tq <= cap_s and (best is None or N > best["period"]):
            best = {"period": N, "nq": nq, "est_seconds": nq * tq, "est_quantile_samples": rate * nq}
    return best, q


def tune(a):
    top = top10_pages(a.metrics)
    os.makedirs(a.pilot_dir, exist_ok=True)
    target = float(env("PEBS_TARGET", "50"))
    quant = float(env("PEBS_QUANTILE", "0"))
    res, report = {}, []
    for event, period_p in (("remote_miss", a.pilot_period_remote), ("ldlat", a.pilot_period_ldlat)):
        pre = os.path.join(a.pilot_dir, f"pilot_{event}")
        summ = record(event, period_p, "remote", a.pilot_nq, pre, dry=a.dry_run)
        if a.dry_run:
            continue
        pages = pd.read_csv(pre + ".pages.csv")
        m = top.merge(pages, on=["array", "page_index"], how="left").fillna({"samples": 0})
        s = m["samples"].to_numpy(np.float64)
        tq = summ["timed_s"] / a.pilot_nq
        best, q = choose(s, a.pilot_nq, period_p, tq, target, quant)
        pct = {p: float(np.percentile(s, p)) for p in (0, 1, 5, 10, 25, 50)}
        report.append(f"- {event}: pilot N={period_p}, nq={a.pilot_nq}: samples on top-10% pages "
                      f"percentiles {pct}; zero-sample pages {int((s == 0).sum())}/{len(s)}; "
                      f"pilot time/query {tq * 1e6:.0f} us; choice: {best}")
        res[event] = {"pilot": {"period": period_p, "nq": a.pilot_nq, "percentiles": pct,
                                "zero_pages": int((s == 0).sum()), "top_pages": int(len(s))}, "main": best}
    if a.dry_run:
        return 0
    al.write_json(a.out, {"target": target, "quantile": quant, "events": res})
    if any(v["main"] is None for v in res.values()):
        msg = ("PEBS sample target unreachable within ~45 min per configuration "
               f"(target {target} samples per top-10% page at quantile {quant}).\n\n" + "\n".join(report) +
               "\n\nOptions for A: coarser regions (e.g. 64 KB), top-pages-only analysis, or a quantile "
               "criterion (PEBS_QUANTILE=0.1). Pages served from L3 may legitimately get ~0 remote-miss "
               "samples (H4).")
        os.makedirs(os.path.join(REPO, "results", "gates"), exist_ok=True)
        with open(os.path.join(REPO, "results", "gates", "G2.md"), "w") as f:
            f.write("# Decision gate G2\n\n" + msg + "\n")
        print(msg, file=sys.stderr)
        return EXIT_G2
    print("\n".join(report))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--event", required=True, choices=sorted(EVENTS))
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
    t.add_argument("--pilot-period-remote", type=int, default=200)
    t.add_argument("--pilot-period-ldlat", type=int, default=500)
    t.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "record":
        record(a.event, a.period, a.placement, a.nq, a.out, a.ef, a.dry_run)
        return 0
    return tune(a)


if __name__ == "__main__":
    sys.exit(main())
