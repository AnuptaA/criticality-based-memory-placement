#!/usr/bin/env python3
"""Operating points: smallest efSearch reaching a target recall@10 on training queries.

For configuration (workload, target): scan the grid in ascending order with
search_ids on the first 10,000 training queries (exact ground truth from
`workloads.py gt`), pick the smallest ef with recall@10 >= target, then
report the evaluation-query recall at that ef. Evaluation queries are never
used for the choice.

Per-workload sweeps are cached in results/ef/<workload>_sweep.csv (ef,
train_recall), so several targets reuse them. Each configuration writes
results/ef/<config>.json; `configs` rebuilds results/configs.csv
(workload, role, target, ef, train_recall, eval_recall, config).

Usage:
  select_ef.py run CONFIG_ID          e.g. sift_r90
  select_ef.py configs                rebuild results/configs.csv
"""
import json
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import workloads as wl  # noqa: E402

GRID = (8, 10, 12, 16, 20, 24, 32, 40, 48, 64, 80, 96, 128, 160, 192, 256, 320, 384, 512)
REPO = wl.REPO
EF_DIR = os.path.join(os.environ.get("RESULTS", os.path.join(REPO, "results")), "ef")


def recall_at_10(I, gt):
    """Mean |top-10 result ∩ exact top-10| / 10."""
    I = np.asarray(I)[:, :10]
    gt = np.asarray(gt)[:, :10]
    hits = sum(len(np.intersect1d(a, b)) for a, b in zip(I, gt))
    return hits / (10.0 * len(I))


def choose_ef(target, recall_of, grid=GRID):
    """Scan the grid ascending; return (ef, recall, scanned [(ef, recall)]).

    ef is None if no grid value reaches the target."""
    scanned = []
    for ef in grid:
        r = recall_of(ef)
        scanned.append((ef, r))
        if r >= target:
            return ef, r, scanned
    return None, None, scanned


def search(w, ef, queries, nq, tmp):
    info = tmp + ".json"
    cmd = [os.path.join(wl.BIN, "search_ids_clean"), "--index", wl.index_path(w), "--data", wl.data_dir(w),
           "--queries", queries, "--ef", str(ef), "--k", "10", "--search-mode", "batched",
           "--threads", os.environ.get("EF_THREADS", str(os.cpu_count())), "--ids-out", tmp, "--info-out", info]
    if nq:
        cmd += ["--nq", str(nq)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    return np.load(tmp), json.load(open(info))


def sweep_cache(w):
    path = os.path.join(EF_DIR, f"{w}_sweep.csv")
    cache = {}
    if os.path.exists(path):
        for line in open(path).read().split("\n")[1:]:
            if line:
                ef, r = line.split(",")
                cache[int(ef)] = float(r)
    return path, cache


def run(cid):
    c = next((c for c in wl.configs() if c["id"] == cid), None)
    if c is None:
        sys.exit(f"unknown configuration {cid}")
    w = c["workload"]
    os.makedirs(EF_DIR, exist_ok=True)
    n_gt = int(os.environ.get("EF_NQ", wl.N_TRAIN_GT))  # smoke run: 2,000
    gt = np.load(os.path.join(wl.data_dir(w), "gt", "train10k.npy"))[:n_gt]
    path, cache = sweep_cache(w)
    tmp = os.path.join(EF_DIR, f".{cid}_ids.npy")

    def recall_of(ef):
        if ef not in cache:
            I, _ = search(w, ef, "learn", n_gt, tmp)
            cache[ef] = recall_at_10(I, gt)
            with open(path, "w") as f:
                f.write("ef,train_recall\n" + "".join(f"{e},{cache[e]:.6f}\n" for e in sorted(cache)))
        return cache[ef]

    ef, r, scanned = choose_ef(c["target"], recall_of)
    if ef is None:
        sys.exit(f"{cid}: no ef in the grid reaches recall {c['target']} (max {scanned[-1]})")
    _, info = search(w, ef, "query", int(os.environ.get("EVAL_NQ", 0) or 0), tmp)
    for p in (tmp, tmp + ".json"):
        if os.path.exists(p):
            os.remove(p)
    man = json.load(open(wl.index_path(w) + ".manifest.json"))
    out = dict(c, config=cid, ef=ef, train_recall=r, eval_recall=info["recall10"], scanned=scanned,
               n_train_gt=n_gt, n_eval=info["nq"], index_sha256=man.get("index_sha256"))
    with open(os.path.join(EF_DIR, f"{cid}.json"), "w") as f:
        json.dump(out, f, indent=1)
    print(f"{cid}: ef={ef} train_recall={r:.4f} eval_recall={info['recall10']:.4f}")
    write_configs()
    return 0


def write_configs():
    rows = []
    for c in wl.configs():
        p = os.path.join(EF_DIR, f"{c['id']}.json")
        if os.path.exists(p):
            j = json.load(open(p))
            rows.append(f"{j['workload']},{j['role']},{j['target']},{j['ef']},{j['train_recall']:.6f},"
                        f"{j['eval_recall']:.6f},{j['config']}")
    out = os.path.join(os.path.dirname(EF_DIR), "configs.csv")
    with open(out, "w") as f:
        f.write("workload,role,target,ef,train_recall,eval_recall,config\n" + "".join(r + "\n" for r in rows))


def ef_of(cid):
    return json.load(open(os.path.join(EF_DIR, f"{cid}.json")))["ef"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) >= 2 and argv[0] == "run":
        return run(argv[1])
    if argv and argv[0] == "configs":
        write_configs()
        return 0
    if len(argv) >= 2 and argv[0] == "ef":
        print(ef_of(argv[1]))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
