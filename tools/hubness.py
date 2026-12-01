#!/usr/bin/env python3
"""Data-side hubness per node.

  * indegree0: level-0 in-degree (from graph_dump's indegree0.npy)
  * n10: number of training queries whose exact 10 nearest neighbors include
    the node (from knn_exact's (nq x 10) int32 .npy)

Writes hubness.npz (indegree0, n10, nq) plus hubness.manifest.json. The knn
input must come from the training (learn) query set (checked via its
manifest). Locally the knn may cover a 10k-query subset (R5); `nq` records
the scale used.

Usage: hubness.py --graph-dir DIR --knn KNN.npy --out OUT.npz
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "exp"))
import analysis_lib as al  # noqa: E402


def compute(indegree0, knn, n):
    n10 = np.bincount(np.asarray(knn, dtype=np.int64).ravel(), minlength=n).astype(np.uint32)
    if len(n10) != n:
        raise al.AnalysisError("knn contains ids >= n")
    return np.asarray(indegree0, dtype=np.uint32), n10


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--graph-dir", required=True)
    ap.add_argument("--knn", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    indeg = np.load(os.path.join(a.graph_dir, "indegree0.npy"))
    knn = np.load(a.knn)
    man_path = a.knn + ".manifest.json"
    man = al.load_json(man_path) if os.path.exists(man_path) else {}
    if man.get("query_set") != "learn":
        al.die(f"{a.knn}: manifest query_set={man.get('query_set')!r}; hubness must use training queries")
    indeg, n10 = compute(indeg, knn, len(indeg))
    np.savez_compressed(a.out, indegree0=indeg, n10=n10, nq=np.int64(knn.shape[0]))
    al.write_json(os.path.splitext(a.out)[0] + ".manifest.json", {
        "query_set": "learn", "nq": int(knn.shape[0]), "k": int(knn.shape[1]), "n": int(len(indeg)),
        "knn_sha256": al.sha256_file(a.knn),
        "graph": al.load_json(os.path.join(a.graph_dir, "graph.json")).get("index_sha256"),
    })
    top = np.sort(n10)[::-1]
    print(f"hubness: n={len(indeg)} nq={knn.shape[0]} indegree0 mean={indeg.mean():.2f} max={indeg.max()} "
          f"n10 max={top[0]} nodes with n10>0: {(n10 > 0).sum()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
