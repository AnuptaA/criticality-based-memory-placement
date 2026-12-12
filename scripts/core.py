#!/usr/bin/env python3
"""Core-counter placement metric C_core for one configuration of one repetition.

A1 = offcore_requests_outstanding.cycles_with_demand_data_rd per query (count / nq), mean over the
CORE_B rounds of a placement; misses(a) = remote-DRAM misses per query on array a (PEBS, from the
calibration section of the signals manifest).
  w_core(a)   = (A1[all remote] - A1[only a local]) / misses(a)    (mirrors the timing w(a))
  w_core'(a)  = (A1[only a remote] - A1[all local]) / misses(a)    (cross-check)
  AOL_core(a) = A1 / A3 in the only-a-remote runs (ratio of round sums)
  additivity  = sum_a (A1[all remote] - A1[only a local]) / (A1[all remote] - A1[all local])
  C_core(p)   = M(p) * w_core(a(p))   (core cycles per query)

Usage (step ctor of scripts/steps.sh):
  core.py --config CID --counters C/counters.csv --signals RAW/signals.csv --wcore-out C/w_core.csv
          [--tor C/tor_arrays.json]
Writes the w_core table and adds the C_core column to --signals in place (and to its manifest).
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402
import analysis as an  # noqa: E402

A1, A3 = an.A1, an.A3
ARR = al.RANKED_ARRAYS

def item_of(placement):
    """counters.csv placement -> item name (local, remote, only_codes, only_codes_remote, ...)."""
    if placement in ("local", "remote"):
        return placement
    return os.path.basename(str(placement)).removesuffix(".txt")


def per_query(df):
    """CORE_B rows -> per item: A1/query (mean over rounds), its SE, AOL (sum A1 / sum A3), cycles per µs."""
    d = df[df["group"] == "CORE_B"].copy()
    d["item"] = d.placement.map(item_of)
    d["a1q"] = d[A1] / d.nq
    d["cyc_per_us"] = d.cycles / (d.timed_s * 1e6)
    g = d.groupby("item")
    return pd.DataFrame({"a1q": g.a1q.mean(), "a1q_se": g.a1q.sem(), "rounds": g.size(),
                         "aol": g[A1].sum() / g[A3].sum(), "cyc_per_us": g.cyc_per_us.mean()})


def w_core_table(local_only, camp, man, tor):
    """local_only: per_query rows of the only-a-local runs; camp: per_query rows of the other placements."""
    rows = []
    rem, loc = camp.loc["remote", "a1q"], camp.loc["local", "a1q"]
    cyc_us = camp.cyc_per_us.mean()
    sav = {a: rem - local_only.loc[f"only_{a}", "a1q"] for a in ARR}
    add = sum(sav.values()) / (rem - loc)
    for a in ARR:
        mis = man["calibration"]["w"][a]["misses_per_query"]
        wt = man["calibration"]["w"][a]["w_us_per_miss"]
        t = tor["arrays"][a] if tor else {}
        rows.append({"array": a, "misses_per_query": mis,
                     "w_core": sav[a] / mis,
                     "w_core_se": np.hypot(camp.loc["remote", "a1q_se"], local_only.loc[f"only_{a}", "a1q_se"]) / mis,
                     "w_core_check": (camp.loc[f"only_{a}_remote", "a1q"] - loc) / mis,
                     "aol_core": camp.loc[f"only_{a}_remote", "aol"],
                     "w_us": wt, "w_cycles": wt * cyc_us, "core_cycles_per_us": cyc_us,
                     "lat_rem_uncore_cycles": t.get("lat_rem", np.nan),
                     "a1_saving_per_query": sav[a], "a1_remote_per_query": rem, "a1_local_per_query": loc,
                     "a1_only_local_per_query": local_only.loc[f"only_{a}", "a1q"],
                     "a1_only_remote_per_query": camp.loc[f"only_{a}_remote", "a1q"],
                     "additivity": add})
    return pd.DataFrame(rows)


def add(a):
    """Every CORE_B run, including the only-a-local ones, is in the configuration's counters.csv.
    Adds the C_core column to --signals in place (keeping every other column) and to its manifest."""
    cnt = per_query(pd.read_csv(a.counters))
    need = {f"only_{x}" for x in ARR} | {f"only_{x}_remote" for x in ARR} | {"local", "remote"}
    if not need <= set(cnt.index):
        raise al.AnalysisError(f"{a.counters} lacks CORE_B runs for {sorted(need - set(cnt.index))}")
    man = al.load_json(a.signals + ".manifest.json")
    tor = al.load_json(a.tor) if a.tor and os.path.exists(a.tor) else None
    w = w_core_table(cnt, cnt, man, tor)
    w.insert(0, "config", a.config)
    w.to_csv(a.wcore_out, index=False, float_format="%.6g")
    wc = w.set_index("array").w_core.to_dict()   # full precision (the csv is rounded)
    s = pd.read_csv(a.signals)
    s["C_core"] = s.M * s.array.map(wc)
    s.to_csv(a.signals, index=False, float_format="%.8g")
    man["signals"] = [x for x in man.get("signals", []) if x != "C_core"] + ["C_core"]
    man["w_core_cycles_per_miss"] = wc
    man["definition_C_core"] = ("C_core = M * w_core(a); w_core(a) = (A1[all remote] - A1[only a local]) / misses(a), "
                                "A1 per query (offcore_requests_outstanding.cycles_with_demand_data_rd)")
    al.write_json(a.signals + ".manifest.json", man)
    print(f"C_core {a.config}: w_core = " + ", ".join(f"{k} {v:.2f}" for k, v in wc.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--counters", required=True, help="the configuration's counters.csv (all CORE_B runs)")
    ap.add_argument("--signals", required=True, help="signals.csv to extend with C_core (manifest next to it)")
    ap.add_argument("--tor", help="tor_arrays.json (optional, for the Latency_rem column)")
    ap.add_argument("--wcore-out", required=True, help="where to write the w_core table")
    a = ap.parse_args(argv)
    try:
        add(a)
    except al.AnalysisError as e:
        print(f"core: FATAL {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
