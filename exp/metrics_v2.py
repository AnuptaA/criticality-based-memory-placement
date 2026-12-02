#!/usr/bin/env python3
"""Per-page metrics for the morning plan v2 (A, 2026-12-02 morning).

Inputs: trace page metrics (H, C_proxy, B; training queries), the trace dir
(vec_batch for b̄), the 4x remote-miss PEBS run (prefix of .pages.csv,
.nodes.csv, .summary.json) and, optionally, the calibration runs CSV.

Columns written (one row per (array, page_index) of the universe):
  H, C_proxy, B           copied from the trace page metrics
  M_long                  N x remote-miss samples on p (4x run)
  C_hw_long               N x sum over samples on p of 1/b̄(node) (codes; 1 elsewhere)
  H_thin_s1, H_thin_s2    Binomial(H(p), q) with q = thin_target / sum(H), seeds 1, 2
                          (sampled hotness at the remote-miss run's sample count)
  H_cache                 H(p) x r(bucket(p), array(p)); r = mean remote misses per
                          visit of p's within-array H-rank bucket (top 0.1%, 0.1-1%,
                          1-5%, 5-10%, 10-25%, rest) = (sum M_long / nq_long) / (sum H / nq_trace)
  C_cal                   M_long(p) x w(array(p)); w(a) = latency saved per query by
                          placing array a locally (calibration, paired by round) /
                          remote misses on a per query (M_long)
The manifest records w(a) with standard errors, the additivity check, the r
table and the thinning target.

Usage: metrics_v2.py --page-metrics PM.csv --trace-dir T --mlong PREFIX [--calib calib_runs.csv]
                     [--thin-target N] --out metrics_v2.csv
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

BUCKETS = ((0.0, 0.001, "top 0.1%"), (0.001, 0.01, "0.1-1%"), (0.01, 0.05, "1-5%"), (0.05, 0.10, "5-10%"),
           (0.10, 0.25, "10-25%"), (0.25, 1.0, "rest"))
THIN_SEEDS = (1, 2)


def h_buckets(df):
    """Bucket label per row: within-array rank by H (desc, ties by page_index)."""
    out = np.empty(len(df), dtype=object)
    for a in al.RANKED_ARRAYS:
        sel = np.nonzero(df.array.to_numpy() == a)[0]
        if len(sel) == 0:
            continue
        order = sel[np.lexsort((df.page_index.to_numpy()[sel], -df.H.to_numpy(float)[sel]))]
        n = len(order)
        for lo, hi, name in BUCKETS:
            out[order[int(round(lo * n)):int(round(hi * n))]] = name
    return out


def miss_rates(df, nq_long, nq_trace):
    """r(bucket, array) = (sum M_long / nq_long) / (sum H / nq_trace)."""
    rows = []
    for (a, b), g in df.groupby(["array", "bucket"]):
        h = g.H.sum() / nq_trace
        m = g.M_long.sum() / nq_long
        rows.append({"array": a, "bucket": b, "pages": len(g), "H_per_query": h, "M_per_query": m,
                     "r": m / h if h > 0 else 0.0})
    return pd.DataFrame(rows)


def thin(H, target, seed):
    H = np.asarray(H, dtype=np.int64)
    q = min(1.0, float(target) / max(H.sum(), 1))
    return np.random.default_rng(seed).binomial(H, q).astype(np.float64), q


def calibrate(calib, miss_per_query):
    """w(a) in us per remote miss, from paired per-round savings T_remote - T_only_a."""
    c = calib.pivot_table(index="round", columns="policy", values="mean_us", aggfunc="mean")
    out = {"rounds": int(len(c)), "T_remote_us": float(c["remote"].mean()), "T_local_us": float(c["local"].mean())}
    total_saving = c["remote"] - c["local"]
    out["saving_all_us"] = float(total_saving.mean())
    out["saving_all_se_us"] = float(total_saving.std(ddof=1) / np.sqrt(len(c))) if len(c) > 1 else float("nan")
    s_sum = 0.0
    w = {}
    for a in al.RANKED_ARRAYS:
        col = f"only_{a}"
        sav = c["remote"] - c[col]
        m = float(miss_per_query[a])
        se = float(sav.std(ddof=1) / np.sqrt(len(c))) if len(c) > 1 else float("nan")
        w[a] = {"saving_us": float(sav.mean()), "saving_se_us": se, "misses_per_query": m,
                "w_us_per_miss": float(sav.mean()) / m if m > 0 else 0.0,
                "w_se_us_per_miss": se / m if m > 0 else float("nan"),
                "T_only_us": float(c[col].mean())}
        s_sum += float(sav.mean())
    out["w"] = w
    out["sum_of_array_savings_us"] = s_sum
    out["additivity_ratio"] = s_sum / out["saving_all_us"] if out["saving_all_us"] else float("nan")
    tot_m = float(sum(miss_per_query.values()))
    out["w_all_us_per_miss"] = out["saving_all_us"] / tot_m if tot_m else float("nan")
    return out


def build(a):
    pm = pd.read_csv(a.page_metrics)
    pmm = al.load_json(a.page_metrics + ".manifest.json")
    df = pm[["array", "page_index", "H", "C_proxy", "B"]].copy()
    df = df[df.array.isin(al.RANKED_ARRAYS)].reset_index(drop=True)
    summ = al.load_json(a.mlong + ".summary.json")
    N, nq_long = float(summ["period"]), float(summ["nq"])
    nq_trace = float(pmm.get("nq_trace") or al.load_json(os.path.join(a.trace_dir, "manifest.json"))["nq"])
    pages = pd.read_csv(a.mlong + ".pages.csv")
    j = df[["array", "page_index"]].merge(pages, on=["array", "page_index"], how="left").fillna(0)
    samples = j["samples"].to_numpy(np.float64)
    df["samples_long"] = samples
    df["M_long"] = N * samples
    # C_hw_long, as C_hw in page_metrics.py
    vb = np.load(os.path.join(a.trace_dir, "vec_batch.npy")).astype(np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        bbar = (vb * np.array([1, 2, 3, 4])).sum(1) / vb.sum(1)
    nd = pd.read_csv(a.mlong + ".nodes.csv")
    b = bbar[nd["node"].to_numpy(np.int64)]
    w = np.where(np.isfinite(b), 1.0 / np.where(np.isfinite(b), b, 1.0), 1.0)
    codes = df.array.to_numpy() == "codes"
    ncodes = int(codes.sum())
    cw = np.bincount(nd["page_index"].to_numpy(np.int64), weights=nd["samples"].to_numpy() * w, minlength=ncodes)
    chw = samples.copy()
    cidx = df.loc[codes, "page_index"].to_numpy(np.int64)
    chw[codes] = cw[cidx]
    df["C_hw_long"] = N * chw
    # H_thin
    ranked_samples = int(samples.sum())
    target = int(a.thin_target) if a.thin_target else int(round(ranked_samples / 4))
    qs = {}
    for s in THIN_SEEDS:
        df[f"H_thin_s{s}"], qs[s] = thin(df.H.to_numpy(), target, s)
    # H_cache
    df["bucket"] = h_buckets(df)
    rt = miss_rates(df, nq_long, nq_trace)
    df = df.merge(rt[["array", "bucket", "r"]], on=["array", "bucket"], how="left")
    df["H_cache"] = df.H * df.r
    # C_cal
    mpq = {x: float(df.loc[df.array == x, "M_long"].sum() / nq_long) for x in al.RANKED_ARRAYS}
    cal = None
    if a.calib and os.path.exists(a.calib):
        cal = calibrate(pd.read_csv(a.calib), mpq)
        df["C_cal"] = df.M_long * df.array.map({x: cal["w"][x]["w_us_per_miss"] for x in al.RANKED_ARRAYS})
    else:
        df["C_cal"] = np.nan
    cols = ["array", "page_index", "H", "C_proxy", "B", "H_thin_s1", "H_thin_s2", "H_cache", "M_long", "C_hw_long",
            "C_cal", "samples_long", "bucket", "r"]
    df = df[cols]
    df.to_csv(a.out, index=False, float_format="%.6g")
    man = {k: pmm[k] for k in ("query_set", "ref_base_mod_page", "ref_bytes", "ef", "index_sha256") if k in pmm}
    man.update({"universe": len(df), "source_page_metrics": os.path.abspath(a.page_metrics),
                "mlong": os.path.abspath(a.mlong), "period_remote_miss": N, "nq_long": nq_long, "nq_trace": nq_trace,
                "mlong_ranked_samples": ranked_samples, "thin_target": target,
                "thin_target_rule": "explicit (--thin-target)" if a.thin_target else "M_long ranked samples / 4",
                "thin_q": qs, "miss_rates": rt.to_dict(orient="records"), "misses_per_query": mpq,
                "calibration": cal, "definitions": "A, 2026-12-02 morning (see NOTES Design decisions)"})
    al.write_json(a.out + ".manifest.json", man)
    msg = f"metrics_v2: {len(df)} pages; M_long samples {ranked_samples}; thin target {target}"
    if cal:
        msg += "; w(us/miss) " + ", ".join(f"{x} {cal['w'][x]['w_us_per_miss']:.4f}±{cal['w'][x]['w_se_us_per_miss']:.4f}"
                                          for x in al.RANKED_ARRAYS) + f"; additivity {cal['additivity_ratio']:.3f}"
    print(msg)
    return df, man


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--page-metrics", required=True)
    ap.add_argument("--trace-dir", required=True)
    ap.add_argument("--mlong", required=True)
    ap.add_argument("--calib")
    ap.add_argument("--thin-target", type=int)
    ap.add_argument("--out", required=True)
    build(ap.parse_args(argv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
