#!/usr/bin/env python3
"""Value per access per array and H-rank bucket (A, 2026-12-02 evening, item 1). Analysis only.

  v(a, b) = r(a, b) x w(a)      [us saved per query, per access per query]

r(a, b) = remote misses per access of array a's within-array H-rank bucket b (metrics_v2 manifest
"miss_rates": (sum M_long / nq_long) / (sum H / nq_trace)); w(a) = 1-thread calibration weight (manifest
"calibration"), and for workloads with results/csv/v2/<W>/calib16_w.json also the 16-thread weight w16(a).

H ranks pages by accesses, so H is value-optimal exactly when v is constant across the pages it orders.
Spread of v (access-weighted, across all (array, bucket) cells):
  cv        access-weighted coefficient of variation of v
  log_sd    access-weighted standard deviation of log10 v (cells with v > 0)
  max_min   max v / min v over cells with >= 1% of accesses
  array_ratio       max / min over arrays of the access-weighted mean v (spread across arrays)
  codes_tail_ratio  v(codes, rest) / v(codes, 1-5%) (does value per access keep rising below the top 5%)
  top_rel   v of the top-1% H pages (top 0.1% + 0.1-1% buckets, all arrays) / access-weighted mean v
Each spread row also carries the measured gap: headroom(best of C_cal, M_long) - headroom(H), in points,
at 1/5/25% (1 thread: e4v2_summary; 16 threads: e4c2_summary, else e4c_summary).

Writes results/csv/v2/value_per_access.csv (cells) and results/csv/v2/value_spread.csv.
Usage: value_per_access.py [--workloads sift,zipf099,zipf06,gist,zipf08]
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

REPO = os.environ.get("VPA_REPO") or os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BUCKETS = ["top 0.1%", "0.1-1%", "1-5%", "5-10%", "10-25%", "rest"]


def cells(w, weights):
    m = json.load(open(os.path.join(REPO, "results", "csv", "v2", w, "metrics_v2.csv.manifest.json")))
    r = pd.DataFrame(m["miss_rates"])
    if weights == "w1":
        wa = {a: v["w_us_per_miss"] for a, v in m["calibration"]["w"].items()}
    else:
        j = json.load(open(os.path.join(REPO, "results", "csv", "v2", w, "calib16_w.json")))
        wa = {a: v["w16"] for a, v in j["w"].items()}
    r["w"] = r.array.map(wa)
    r["v"] = r.r * r.w
    r["access_share"] = r.H_per_query / r.H_per_query.sum()
    r.insert(0, "weights", weights)
    r.insert(0, "workload", w)
    r["bucket_i"] = r.bucket.map({b: i for i, b in enumerate(BUCKETS)})
    return r.sort_values(["array", "bucket_i"]).reset_index(drop=True)


def spread(c):
    s, v = c.access_share.to_numpy(), c.v.to_numpy()
    mean = float((s * v).sum())
    cv = float(np.sqrt((s * (v - mean) ** 2).sum())) / mean
    pos = v > 0
    lv = np.log10(v[pos])
    lm = float((s[pos] * lv).sum() / s[pos].sum())
    log_sd = float(np.sqrt((s[pos] * (lv - lm) ** 2).sum() / s[pos].sum()))
    big = c[c.access_share >= 0.01]
    top = c[c.bucket.isin(["top 0.1%", "0.1-1%"])]
    top_v = float((top.access_share * top.v).sum() / top.access_share.sum())
    am = (c.access_share * c.v).groupby(c.array).sum() / c.access_share.groupby(c.array).sum()
    cd = c[c.array == "codes"].set_index("bucket").v
    return {"mean_v": mean, "cv": cv, "array_ratio": float(am.max() / am.min()),
            "codes_tail_ratio": float(cd["rest"] / cd["1-5%"]), "log_sd": log_sd, "max_min": float(big.v.max() / big.v.min()),
            "top_rel": top_v / mean}


def gaps(w, weights):
    d = os.path.join(REPO, "results", "csv", "v2", w)
    if weights == "w1":
        f = os.path.join(d, "e4v2_summary.csv")
    else:
        f = next((os.path.join(d, x) for x in ("e4c2_summary.csv", "e4c_summary.csv") if os.path.exists(os.path.join(d, x))), "")
    out = {}
    if not os.path.exists(f):
        return out
    s = pd.read_csv(f)
    for b in (1, 5, 25):
        x = s[s.budget_pct == b].set_index("policy").headroom
        if "H" in x and ({"C_cal", "M_long"} & set(x.index)):
            best = max(x.get(p, -np.inf) for p in ("C_cal", "M_long"))
            out[f"gap_{b}"] = 100 * (best - x["H"])
    out["gap_source"] = os.path.basename(f)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workloads", default="sift,zipf099,zipf06,gist,zipf08")
    a = ap.parse_args(argv)
    allc, rows = [], []
    for w in a.workloads.split(","):
        if not os.path.exists(os.path.join(REPO, "results", "csv", "v2", w, "metrics_v2.csv.manifest.json")):
            continue
        for weights in ("w1", "w16"):
            if weights == "w16" and not os.path.exists(os.path.join(REPO, "results", "csv", "v2", w, "calib16_w.json")):
                continue
            c = cells(w, weights)
            allc.append(c)
            rows.append({"workload": w, "weights": weights, **spread(c), **gaps(w, weights)})
    out = os.path.join(REPO, "results", "csv", "v2")
    pd.concat(allc).drop(columns="bucket_i").to_csv(os.path.join(out, "value_per_access.csv"), index=False,
                                                    float_format="%.6g")
    sp = pd.DataFrame(rows)
    sp.to_csv(os.path.join(out, "value_spread.csv"), index=False, float_format="%.4g")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(sp.round(3).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
