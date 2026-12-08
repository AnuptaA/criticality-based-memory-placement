#!/usr/bin/env python3
"""Completeness check for one repetition of the final run (results/final/<config>/rep<k>/).

Run after each repetition; exits 1 with a list of problems ("CHECK FAILED") when any expected
configuration lacks:
  - placement runs for every metric (H, C_proxy, M, C_cal, C_TOR, C_core) at 1/5/10% in as many rounds as
    the local/remote bounds, and a place_policies.txt without a "placed without" note;
  - the six metric columns in signals.csv.gz and signals.manifest.json;
  - timing w(a) (calibration), w_core(a) (w_core.csv and the manifest) and the uncore per-array values
    Latency_rem(a), AOL_rem(a) (tor_arrays.json, variant not "none").
Prints per-array w and w_core for every configuration, next to the values of the earlier campaigns.

Usage: check_rep.py rep<k> [--scope all|main] [--configs CID,...] [--results DIR]
       check_rep.py smoke        the smoke run (results/campaigns/smoke/sift_r90/)
"""
import argparse
import json
import math
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import workloads as wl  # noqa: E402

METRICS = ("H", "C_proxy", "M", "C_cal", "C_TOR", "C_core")
ARRAYS = ("codes", "neighbors", "offsets")
BUDGETS = (1, 5, 10)
# w_core (core cycles per remote miss) of the earlier campaigns, for comparison only
EARLIER_W_CORE = {"sift_r90": (59, 97, 109), "gist_r90": (64, 83, 121)}


def ok_num(x):
    return isinstance(x, (int, float)) and math.isfinite(x) and x > 0


def check_config(rep, cid, res, problems):
    C = wl.config_dir(rep, cid, res)
    bad = lambda msg: problems.append(f"{cid}: {msg}")  # noqa: E731
    if not os.path.isdir(C):
        bad(f"no directory {os.path.relpath(C, wl.REPO)}")
        return None
    # placement
    pp = os.path.join(C, "place_policies.txt")
    if not os.path.exists(pp):
        bad("place_policies.txt missing (placement did not start)")
    else:
        lines = open(pp).read().splitlines()
        lists = {x for x in lines if x and not x.startswith("#")}
        want = {f"{m}_{b}" for m in METRICS for b in BUDGETS}
        if want - lists:
            bad(f"page lists not placed: {', '.join(sorted(want - lists))}")
        for x in lines:
            if x.startswith("#"):
                bad(f"place_policies.txt: {x.lstrip('# ')}")
    pr = os.path.join(C, "placement_runs.csv")
    rounds = None
    if not os.path.exists(pr):
        bad("placement_runs.csv missing")
    else:
        runs = pd.read_csv(pr)
        bounds = runs[runs.policy.isin(["local", "remote"])].groupby("policy")["round"].nunique()
        rounds = int(bounds.min()) if len(bounds) == 2 else 0
        if rounds == 0:
            bad("placement_runs.csv has no local/remote bound runs")
        for m in METRICS:
            for b in BUDGETS:
                n = runs[(runs.policy == m) & (runs.budget_pct.round() == b)]["round"].nunique()
                if n < rounds:
                    bad(f"{m} at {b}%: {n} placement rounds, bounds have {rounds}")
    # signals
    sp = os.path.join(C, "signals.csv.gz")
    man = {}
    if not os.path.exists(sp):
        bad("signals.csv.gz missing")
    else:
        cols = pd.read_csv(sp, nrows=5).columns
        miss = [m for m in METRICS if m not in cols]
        if miss:
            bad(f"signals.csv.gz lacks columns {', '.join(miss)}")
        else:
            s = pd.read_csv(sp, usecols=list(METRICS))
            empty = [m for m in METRICS if s[m].isna().all()]
            if empty:
                bad(f"signals.csv.gz columns all empty: {', '.join(empty)}")
    mp = os.path.join(C, "signals.manifest.json")
    if os.path.exists(mp):
        man = json.load(open(mp))
        miss = [m for m in METRICS if m not in man.get("signals", [])]
        if miss:
            bad(f"signals.manifest.json 'signals' lacks {', '.join(miss)}")
    else:
        bad("signals.manifest.json missing")
    # cost per miss: timing w, w_core, uncore per-array values
    rows = {a: {} for a in ARRAYS}
    cal = (man.get("calibration") or {}).get("w") or {}
    for a in ARRAYS:
        w = (cal.get(a) or {}).get("w_us_per_miss")
        if not ok_num(w):
            bad(f"timing w({a}) missing or not positive")
        rows[a]["w_ns"] = 1000 * w if ok_num(w) else float("nan")
    wc_man = man.get("w_core_cycles_per_miss") or {}
    wp = os.path.join(C, "w_core.csv")
    if not os.path.exists(wp):
        bad("w_core.csv missing (C_core was not computed)")
    else:
        wt = pd.read_csv(wp).set_index("array")
        for a in ARRAYS:
            v = float(wt.w_core.get(a, float("nan")))
            if not ok_num(v):
                bad(f"w_core({a}) missing or not positive in w_core.csv")
            rows[a]["w_core"] = v
            rows[a]["w_cycles"] = float(wt.w_cycles.get(a, float("nan")))
    for a in ARRAYS:
        if not ok_num(wc_man.get(a)):
            bad(f"w_core({a}) missing from signals.manifest.json")
    tp = os.path.join(C, "tor_arrays.json")
    if not os.path.exists(tp):
        bad("tor_arrays.json missing (no uncore per-array values)")
    else:
        t = json.load(open(tp))
        if t.get("variant") == "none":
            bad(f"tor_arrays.json variant none: {t.get('reason', '')}")
        for a in ARRAYS:
            ta = (t.get("arrays") or {}).get(a) or {}
            for k in ("lat_rem", "aol_rem"):
                if not ok_num(ta.get(k)):
                    bad(f"uncore {k}({a}) missing or not positive")
                rows[a][k] = ta.get(k, float("nan"))
    return rounds, rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rep", help="rep<k>, or smoke")
    ap.add_argument("--scope", choices=("all", "main"), default="all",
                    help="configurations the repetition ran (rep1-rep3: all, rep4: main)")
    ap.add_argument("--configs", help="check only these configurations")
    ap.add_argument("--results", default=wl.RESULTS)
    a = ap.parse_args(argv)
    if not wl.is_rep(a.rep) and a.rep != "smoke":
        sys.exit(f"check_rep: '{a.rep}' is not a repetition id (rep<k>) or smoke")
    if a.rep == "smoke" and not a.configs:
        a.configs = "sift_r90"  # the smoke run covers SIFT main only
    cids = a.configs.split(",") if a.configs else [c["id"] for c in wl.configs(a.scope)]
    problems = []
    print(f"# {a.rep}: {len(cids)} configurations ({', '.join(cids)})\n")
    print(f"{'config':12} {'array':9} {'w (ns)':>8} {'w (cyc)':>8} {'w_core (cyc)':>12} {'earlier':>8} "
          f"{'Lat_rem':>8} {'AOL_rem':>8}   rounds")
    for cid in cids:
        r = check_config(a.rep, cid, a.results, problems)
        if r is None:
            continue
        rounds, rows = r
        for i, ar in enumerate(ARRAYS):
            x = rows[ar]
            ref = EARLIER_W_CORE.get(cid)
            print(f"{cid:12} {ar:9} {x.get('w_ns', float('nan')):8.2f} {x.get('w_cycles', float('nan')):8.1f} "
                  f"{x.get('w_core', float('nan')):12.1f} {(str(ref[i]) if ref else '-'):>8} "
                  f"{x.get('lat_rem', float('nan')):8.1f} {x.get('aol_rem', float('nan')):8.1f}   "
                  f"{rounds if i == 0 else ''}")
    print("\n(w in ns per remote miss and in core cycles; w_core in core cycles; Lat_rem and AOL_rem in uncore cycles)")
    if problems:
        print("\n" + "!" * 72)
        print(f"CHECK FAILED for {a.rep}: {len(problems)} problem(s)")
        for p in problems:
            print("  - " + p)
        print("!" * 72)
        return 1
    print(f"\nCHECK OK for {a.rep}: every configuration has all six metrics placed, w, w_core and the uncore values")
    return 0


if __name__ == "__main__":
    sys.exit(main())
