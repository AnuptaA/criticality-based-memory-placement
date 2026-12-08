#!/usr/bin/env python3
"""Workloads and configurations.

A workload is a base set + index + training queries + evaluation queries
(always disjoint). A configuration is a workload at a target recall@10; its
efSearch is chosen on training queries by scripts/select_ef.py.

Data layout: the C++ tools read {data}/sift_{base,learn,query}.fvecs and
{data}/sift_groundtruth.ivecs, so every workload directory uses those names
(GIST and Zipf directories hold symlinks or generated files).

  sift      SIFT1M; train = first 100k of sift_learn, eval = 10k sift_query
  gist      GIST1M; train = first 100k of gist_learn (written to
            gist_learn_100k.fvecs), eval = 1k gist_query
  zipf<s>   SIFT1M base; skewed requests over groups built from sift_query
            (tools/make_zipf.py): 100k training requests (seed A), 10k
            evaluation requests (seed B); s in {0.6, 0.8, 0.99}

Usage:
  workloads.py list                       configurations (id workload target role)
  workloads.py env W                      shell assignments: DATA=... INDEX=... N_EVAL=...
  workloads.py prepare W                  create the data directory (gist, zipf*)
  workloads.py gt W                       exact ground truth: first 10k training queries
                                          (gt/train10k.npy); Zipf: also the evaluation
                                          sequence (sift_groundtruth.ivecs)
"""
import json
import os
import re
import subprocess
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_ROOT = os.environ.get("DATA_ROOT", os.path.expanduser("~"))
INDEX_DIR = os.environ.get("INDEX_DIR", os.path.join(DATA_ROOT, "indexes"))
BIN = os.environ.get("BIN", os.path.join(REPO, "build"))
RESULTS = os.path.join(REPO, "results")
N_TRAIN = 100_000
N_TRAIN_GT = 10_000  # training queries used for ef selection

# Results layout. A campaign named rep<k> is one repetition of the final run:
#   results/final/<config>/rep<k>/        that repetition's outputs for one configuration
#   results/final/reps/rep<k>/            campaign-level files (G5.json, csv/, SUMMARY.md, markers)
# Any other campaign id (c1..c4, smoke, ...) keeps the layout results/campaigns/<id>/<config>/.
def is_rep(campaign):
    return re.fullmatch(r"rep[0-9]+", str(campaign)) is not None


def campaign_dir(campaign, res=None):
    res = res or RESULTS
    return os.path.join(res, "final", "reps", campaign) if is_rep(campaign) else os.path.join(res, "campaigns", campaign)


def config_dir(campaign, cid, res=None):
    res = res or RESULTS
    return os.path.join(res, "final", cid, campaign) if is_rep(campaign) else os.path.join(res, "campaigns", campaign, cid)


WORKLOADS = {
    "sift": {"kind": "sift", "data": "data/sift", "index": "sift_hnsw_M16.index", "n_eval": 10_000, "d": 128},
    "gist": {"kind": "gist", "data": "data/gist", "index": "gist_hnsw_M16.index", "n_eval": 1_000, "d": 960},
    "zipf06": {"kind": "zipf", "s": 0.6, "data": "data/zipf06", "index": "sift_hnsw_M16.index", "n_eval": 10_000,
               "d": 128},
    "zipf08": {"kind": "zipf", "s": 0.8, "data": "data/zipf08", "index": "sift_hnsw_M16.index", "n_eval": 10_000,
               "d": 128},
    "zipf099": {"kind": "zipf", "s": 0.99, "data": "data/zipf099", "index": "sift_hnsw_M16.index",
                "n_eval": 10_000, "d": 128},
}

# (workload, target recall, role). Order = measurement priority after the main pair.
CONFIGS = [
    ("sift", 0.90, "main"),
    ("gist", 0.90, "main"),
    ("zipf099", 0.90, "ablation_skew"),
    ("zipf08", 0.90, "ablation_skew"),
    ("zipf06", 0.90, "ablation_skew"),
    ("sift", 0.80, "ablation_recall"),
    ("sift", 0.95, "ablation_recall"),
]


def config_id(workload, target):
    return f"{workload}_r{int(round(target * 100))}"


def configs(scope="all"):
    """scope: all | main (SIFT and GIST main) | smoke (SIFT main only, for the smoke run)."""
    out = []
    for w, t, role in CONFIGS:
        if scope == "main" and role != "main":
            continue
        if scope == "smoke" and (w, t) != ("sift", 0.90):
            continue
        out.append({"id": config_id(w, t), "workload": w, "target": t, "role": role})
    return out


def data_dir(w):
    return os.path.join(DATA_ROOT, WORKLOADS[w]["data"])


def index_path(w):
    return os.path.join(INDEX_DIR, WORKLOADS[w]["index"])


def read_fvecs(path, n=None):
    with open(path, "rb") as f:
        d = int(np.frombuffer(f.read(4), dtype=np.int32)[0])
    rec = 4 * (d + 1)
    count = os.path.getsize(path) // rec if n is None else n
    a = np.fromfile(path, dtype=np.int32, count=count * (d + 1)).reshape(-1, d + 1)
    return a[:, 1:].view(np.float32)


def write_fvecs(path, x):
    x = np.ascontiguousarray(x, dtype=np.float32)
    n, d = x.shape
    out = np.empty((n, d + 1), dtype=np.int32)
    out[:, 0] = d
    out[:, 1:] = x.view(np.int32)
    out.tofile(path)


def write_ivecs(path, I):
    I = np.ascontiguousarray(I, dtype=np.int32)
    n, k = I.shape
    out = np.empty((n, k + 1), np.int32)
    out[:, 0] = k
    out[:, 1:] = I
    out.tofile(path)


def link(src, dst):
    if os.path.lexists(dst):
        os.remove(dst)
    os.symlink(src, dst)


def prepare(w):
    spec = WORKLOADS[w]
    d = data_dir(w)
    os.makedirs(d, exist_ok=True)
    if spec["kind"] == "sift":
        return
    if spec["kind"] == "gist":
        src = os.path.join(DATA_ROOT, "data", "gist_dl", "gist")
        for k in ("base", "query"):
            link(os.path.join(src, f"gist_{k}.fvecs"), os.path.join(d, f"sift_{k}.fvecs"))
        link(os.path.join(src, "gist_groundtruth.ivecs"), os.path.join(d, "sift_groundtruth.ivecs"))
        learn = os.path.join(d, "gist_learn_100k.fvecs")
        if not os.path.exists(learn) or os.path.getsize(learn) != N_TRAIN * 4 * (spec["d"] + 1):
            write_fvecs(learn, read_fvecs(os.path.join(src, "gist_learn.fvecs"), N_TRAIN))
        link(learn, os.path.join(d, "sift_learn.fvecs"))
        return
    # zipf: same groups and popularity permutation for every s (fixed seeds in make_zipf.py)
    if os.path.exists(os.path.join(d, "manifest.json")):
        return
    subprocess.run([sys.executable, os.path.join(REPO, "tools", "make_zipf.py"), "--sift-dir", data_dir("sift"),
                    "--s", str(spec["s"]), "--out-dir", d, "--n-train", str(N_TRAIN),
                    "--n-eval", str(spec["n_eval"])], check=True)


def knn_env():
    """Environment for knn_exact: OpenBLAS single-threaded, parallelism from OpenMP only. With OpenBLAS's
    own thread pool on top of one OpenMP thread per core the cores are oversubscribed (2,048 SIFT queries:
    68 s vs 9.5 s with 64 threads on the server)."""
    return dict(os.environ, OPENBLAS_NUM_THREADS="1")


def run_knn(w, queries, nq, k, out):
    threads = os.environ.get("GT_THREADS", str(os.cpu_count()))
    subprocess.run([os.path.join(BIN, "knn_exact"), "--data", data_dir(w), "--queries", queries, "--nq", str(nq),
                    "--k", str(k), "--threads", threads, "--out", out], check=True, env=knn_env())


def gt(w):
    d = data_dir(w)
    g = os.path.join(d, "gt")
    os.makedirs(g, exist_ok=True)
    train = os.path.join(g, "train10k.npy")
    if not os.path.exists(train):
        run_knn(w, "learn", N_TRAIN_GT, 10, train)
    if WORKLOADS[w]["kind"] == "zipf":
        ev = os.path.join(d, "sift_groundtruth.ivecs")
        if not os.path.exists(ev):
            npy = os.path.join(g, "eval.npy")
            run_knn(w, "query", WORKLOADS[w]["n_eval"], 100, npy)
            write_ivecs(ev, np.load(npy))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "list":
        scope = argv[1] if len(argv) > 1 else "all"
        for c in configs(scope):
            print(c["id"], c["workload"], c["target"], c["role"])
    elif cmd == "env":
        w = argv[1]
        print(f"DATA={data_dir(w)} INDEX={index_path(w)} N_EVAL={WORKLOADS[w]['n_eval']} D={WORKLOADS[w]['d']}")
    elif cmd == "prepare":
        prepare(argv[1])
    elif cmd == "gt":
        gt(argv[1])
    elif cmd == "json":
        print(json.dumps({"workloads": WORKLOADS, "configs": configs()}, indent=1))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
