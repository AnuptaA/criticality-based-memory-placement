#!/usr/bin/env python3
"""Skewed SIFT workload "simZipf" (A, 2026-12-02 morning; after Aker, PVLDB 2026, Sec. 5.1).

Groups: for each of the nq_base (10k) sift_query vectors q_i, 50 members
q' = (1 - lam) q_i + lam p, p = a random other query (index != i),
lam ~ U(0, 0.5); drawn with --group-seed and stored (partner index, lam).
Popularity: Zipf over groups, P(g) proportional to 1 / rank(g)^s, ranks from a
seeded random permutation (--rank-seed). Each request picks a group by Zipf,
then a member uniformly.
Training sequence: --n-train requests (--train-seed, "seed A"); evaluation
sequence: --n-eval requests (--eval-seed, "seed B"); same groups and
popularity (persistent popularity, by design; both may repeat requests).

Output dir: sift_learn.fvecs (training sequence), sift_query.fvecs (evaluation
sequence), sift_base.fvecs -> base symlink, zipf_params.npz (partner, lam,
rank, train/eval (group, member)), manifest.json (seeds, s, sha256, repeat
statistics). Ground truth for the evaluation sequence: knn_exact (run_v2.sh).

Usage: make_zipf.py --sift-dir ~/data/sift --s 0.99 --out-dir ~/data/zipf099
"""
import argparse
import hashlib
import json
import os
import sys

import numpy as np

GROUP = 50


def read_fvecs(path):
    a = np.fromfile(path, dtype=np.int32)
    d = int(a[0])
    return a.reshape(-1, d + 1)[:, 1:].view(np.float32).copy()


def write_fvecs(path, x):
    x = np.ascontiguousarray(x, dtype=np.float32)
    n, d = x.shape
    out = np.empty((n, d + 1), dtype=np.int32)
    out[:, 0] = d
    out[:, 1:] = x.view(np.int32)
    out.tofile(path)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def groups(nq, group_seed):
    rng = np.random.default_rng(group_seed)
    partner = rng.integers(0, nq - 1, size=(nq, GROUP))
    partner = partner + (partner >= np.arange(nq)[:, None])  # any other query, never i itself
    lam = rng.uniform(0.0, 0.5, size=(nq, GROUP))
    return partner, lam


def zipf_probs(nq, s, rank_seed):
    rank = np.random.default_rng(rank_seed).permutation(nq) + 1  # rank of group g (1 = most popular)
    p = 1.0 / rank.astype(np.float64) ** s
    return p / p.sum(), rank


def requests(n, probs, seed):
    rng = np.random.default_rng(seed)
    g = rng.choice(len(probs), size=n, p=probs)
    m = rng.integers(0, GROUP, size=n)
    return g, m


def materialize(xq, partner, lam, g, m):
    lm = lam[g, m][:, None].astype(np.float32)
    return (1.0 - lm) * xq[g] + lm * xq[partner[g, m]]


def stats(g, m, gt=None):
    key = g.astype(np.int64) * GROUP + m
    u, c = np.unique(key, return_counts=True)
    out = {"requests": int(len(key)), "distinct": int(len(u)), "repeat_frac": float(1 - len(u) / len(key)),
           "top1pct_groups_share": None}
    gu, gc = np.unique(g, return_counts=True)
    top = np.sort(gc)[::-1][: max(1, len(gc) // 100)]
    out["distinct_groups"] = int(len(gu))
    out["top1pct_groups_share"] = float(top.sum() / len(g))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sift-dir", required=True)
    ap.add_argument("--s", type=float, required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--n-train", type=int, default=100_000)
    ap.add_argument("--n-eval", type=int, default=10_000)
    ap.add_argument("--group-seed", type=int, default=20261202)
    ap.add_argument("--rank-seed", type=int, default=20261203)
    ap.add_argument("--train-seed", type=int, default=1)
    ap.add_argument("--eval-seed", type=int, default=2)
    a = ap.parse_args(argv)
    xq = read_fvecs(os.path.join(a.sift_dir, "sift_query.fvecs"))
    nq = len(xq)
    partner, lam = groups(nq, a.group_seed)
    probs, rank = zipf_probs(nq, a.s, a.rank_seed)
    gt_, mt = requests(a.n_train, probs, a.train_seed)
    ge, me = requests(a.n_eval, probs, a.eval_seed)
    os.makedirs(a.out_dir, exist_ok=True)
    write_fvecs(os.path.join(a.out_dir, "sift_learn.fvecs"), materialize(xq, partner, lam, gt_, mt))
    write_fvecs(os.path.join(a.out_dir, "sift_query.fvecs"), materialize(xq, partner, lam, ge, me))
    base = os.path.join(a.out_dir, "sift_base.fvecs")
    if not os.path.lexists(base):
        os.symlink(os.path.abspath(os.path.join(a.sift_dir, "sift_base.fvecs")), base)
    np.savez(os.path.join(a.out_dir, "zipf_params.npz"), partner=partner, lam=lam, rank=rank,
             train_group=gt_, train_member=mt, eval_group=ge, eval_member=me)
    ktr = set((gt_.astype(np.int64) * GROUP + mt).tolist())
    kev = ge.astype(np.int64) * GROUP + me
    man = {"workload": "simZipf (A, 2026-12-02 morning; Aker, PVLDB 2026, Sec. 5.1)", "s": a.s, "group_size": GROUP,
           "lam": "U(0, 0.5)", "n_groups": nq, "seeds": {"group": a.group_seed, "rank": a.rank_seed,
                                                       "train (A)": a.train_seed, "eval (B)": a.eval_seed},
           "train": stats(gt_, mt), "eval": stats(ge, me),
           "eval_requests_also_in_train_frac": float(np.isin(kev, list(ktr)).mean()),
           "persistent_popularity": "train and eval share groups and popularity by design; both may contain repeats",
           "sha256": {f: sha256(os.path.join(a.out_dir, f)) for f in ("sift_learn.fvecs", "sift_query.fvecs",
                                                                       "zipf_params.npz")}}
    with open(os.path.join(a.out_dir, "manifest.json"), "w") as f:
        json.dump(man, f, indent=1)
    print(json.dumps({k: man[k] for k in ("s", "train", "eval", "eval_requests_also_in_train_frac")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
