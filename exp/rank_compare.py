#!/usr/bin/env python3
"""Rank comparisons between per-page metrics, for every ef with page metrics.

For each results/csv/page_metrics_ef{ef}.csv and each pair of metrics with
data (H, C_proxy, B, M, W, C_hw): Spearman rho over all pages, and top-N
overlap (|top_X ∩ top_Y| / N) at the top 1%, 5% and 10% of pages, ties by
(array, page_index) as everywhere else (analysis_lib.top_n). Capture curves
are figure F5. Writes results/csv/rank_compare.csv:
    ef, x, y, n_pages, spearman, overlap_top1, overlap_top5, overlap_top10

Usage: rank_compare.py [--csv-dir results/csv]
"""
import argparse
import glob
import os
import re
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

METRICS = ("H", "C_proxy", "B", "M", "W", "C_hw")
TOPS = (1, 5, 10)


def compare(pm, ef):
    ms = [m for m in METRICS if m in pm and pm[m].notna().any()]
    arrays, pages = pm["array"].to_numpy(), pm["page_index"].to_numpy()
    rows = []
    for i, x in enumerate(ms):
        for y in ms[i + 1:]:
            r = {"ef": ef, "x": x, "y": y, "n_pages": len(pm),
                 "spearman": al.spearman(pm[x].fillna(0), pm[y].fillna(0))}
            for t in TOPS:
                r[f"overlap_top{t}"] = al.top_overlap(pm[x].fillna(0).to_numpy(), pm[y].fillna(0).to_numpy(),
                                                      arrays, pages, t / 100)
            rows.append(r)
    return rows


def write_all(csv_dir):
    rows = []
    for p in sorted(glob.glob(os.path.join(csv_dir, "page_metrics_ef*.csv"))):
        m = re.search(r"page_metrics_ef(\d+)\.csv$", p)
        if m:
            rows += compare(pd.read_csv(p), int(m.group(1)))
    if not rows:
        print("rank_compare: no page metrics")
        return None
    out = os.path.join(csv_dir, "rank_compare.csv")
    pd.DataFrame(rows).sort_values(["ef", "x", "y"]).to_csv(out, index=False, float_format="%.6g")
    print(f"rank_compare: {len(rows)} metric pairs -> {out}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv-dir", default=os.path.join(os.path.dirname(__file__), "..", "results", "csv"))
    a = ap.parse_args(argv)
    write_all(a.csv_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
