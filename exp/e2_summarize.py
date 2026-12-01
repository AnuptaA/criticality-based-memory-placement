#!/usr/bin/env python3
"""Reduce E2 outputs (trace_run2 dir, hubness) to compact committed files:
  results/derived/nodes_ef{ef}.npz   vec_reads, vec_batch, nbr0, nbrU, entry,
                                      vec_app_f*, indegree0, n10 (if hubness)
  results/csv/phase_hist_ef{ef}.csv  copy of trace phase histogram
  results/csv/trace_summary_ef{ef}.csv  per-query means and batch shares
Usage: e2_summarize.py --trace-dir DIR --ef 64 [--hubness hubness.npz]
"""
import argparse
import os
import shutil
import sys

import numpy as np
import pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--trace-dir", required=True)
    ap.add_argument("--ef", type=int, required=True)
    ap.add_argument("--hubness")
    ap.add_argument("--out-root", default=os.path.join(REPO, "results"))
    a = ap.parse_args(argv)
    d = a.trace_dir
    z = {k: np.load(os.path.join(d, k + ".npy")) for k in ("vec_batch", "nbr0", "nbrU", "entry")}
    z["vec_reads"] = z["vec_batch"].sum(1).astype(np.uint32)
    for f in (10, 20, 30):
        p = os.path.join(d, f"vec_app_f{f}.npy")
        if os.path.exists(p):
            z[f"vec_app_f{f}"] = np.load(p)
    if a.hubness:
        h = np.load(a.hubness)
        z["indegree0"], z["n10"] = h["indegree0"], h["n10"]
    os.makedirs(os.path.join(a.out_root, "derived"), exist_ok=True)
    os.makedirs(os.path.join(a.out_root, "csv"), exist_ok=True)
    np.savez_compressed(os.path.join(a.out_root, "derived", f"nodes_ef{a.ef}.npz"), **z)
    shutil.copy(os.path.join(d, "phase_hist.csv"), os.path.join(a.out_root, "csv", f"phase_hist_ef{a.ef}.csv"))
    pq = pd.read_csv(os.path.join(d, "per_query.csv.gz"))
    vb = z["vec_batch"].sum(0).astype(float)
    s = {"ef": a.ef, "nq": len(pq)}
    for c in ("upper_steps", "l0_steps", "vec_reads", "vec_reads_upper", "nbr_reads"):
        s[f"mean_{c}"] = pq[c].mean()
    for b in range(4):
        s[f"vec_share_b{b + 1}"] = vb[b] / vb.sum()
    v = np.sort(z["vec_reads"])[::-1].astype(float)
    for q in (1, 5, 10, 25):
        s[f"top{q}pct_nodes_share"] = v[: int(len(v) * q / 100)].sum() / v.sum()
    pd.DataFrame([s]).to_csv(os.path.join(a.out_root, "csv", f"trace_summary_ef{a.ef}.csv"), index=False)
    print(pd.DataFrame([s]).T.to_string(header=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
