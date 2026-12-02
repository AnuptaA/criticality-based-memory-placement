#!/usr/bin/env python3
"""Per-(node, level) count of valid neighbors in a FAISS IndexHNSWFlat file.

Needed for the bytes-moved metric B (A, 2026-12-02): a neighbor-list read of
node v at level L moves 4 x nvalid[v, L] bytes, where nvalid counts the list's
entries before the first -1 (FAISS fills lists from the front and stops the
scan at the first -1).

Parses the index file directly (faiss/impl/index_write.cpp at the pinned
commit): fourcc "IHNf", index header (d:int32, ntotal:int64, 2 x int64 dummy,
is_trained:bool, metric_type:int32 [, metric_arg:float if metric_type > 1]),
then write_HNSW: assign_probas (double), cum_nneighbor_per_level (int32),
levels (int32), offsets (uint64), neighbors (int32), each as uint64 length +
data. With --graph-dir, offsets/levels must equal graph_dump's offsets.npy /
levels.npy and the level-0 in-degree recomputed from the parsed lists must
equal indegree0.npy (exit 3 on any mismatch).

Output: OUT (.npy, uint8, shape (ntotal, max_levels); 0 where the node has no
such level) and OUT.manifest.json.

Usage: nbr_counts.py --index INDEX --out nvalid.npy [--graph-dir DIR]
"""
import argparse
import hashlib
import json
import os
import struct
import sys

import numpy as np

CHUNK = 1 << 17


def _vec(buf, pos, dtype):
    (size,) = struct.unpack_from("<Q", buf, pos)
    pos += 8
    dt = np.dtype(dtype)
    arr = np.frombuffer(buf, dtype=dt, count=size, offset=pos)
    return arr, pos + size * dt.itemsize


def parse_hnsw(path):
    buf = np.memmap(path, dtype=np.uint8, mode="r")
    if bytes(buf[:4]) != b"IHNf":
        raise ValueError(f"{path}: fourcc {bytes(buf[:4])!r}, expected b'IHNf' (IndexHNSWFlat)")
    d, ntotal = struct.unpack_from("<iq", buf, 4)
    pos = 4 + 4 + 8 + 8 + 8
    pos += 1  # is_trained (bool)
    (metric,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if metric > 1:
        pos += 4
    _, pos = _vec(buf, pos, "<f8")  # assign_probas
    cum, pos = _vec(buf, pos, "<i4")
    levels, pos = _vec(buf, pos, "<i4")
    offsets, pos = _vec(buf, pos, "<u8")
    neighbors, pos = _vec(buf, pos, "<i4")
    if len(levels) != ntotal or len(offsets) != ntotal + 1 or int(offsets[-1]) != len(neighbors):
        raise ValueError(f"{path}: inconsistent HNSW arrays (ntotal={ntotal}, levels={len(levels)}, "
                         f"offsets={len(offsets)}, offsets[-1]={int(offsets[-1])}, neighbors={len(neighbors)})")
    return {"d": d, "ntotal": ntotal, "metric": metric, "cum": np.asarray(cum, np.int64),
            "levels": np.asarray(levels), "offsets": np.asarray(offsets), "neighbors": neighbors}


def count_valid(h):
    """nvalid[v, l] = entries of node v's level-l list before the first -1."""
    cum, levels, offs, nb = h["cum"], h["levels"], h["offsets"].astype(np.int64), h["neighbors"]
    n = len(levels)
    L = int(levels.max())
    out = np.zeros((n, L), dtype=np.uint8)
    for lvl in range(L):
        w = int(cum[lvl + 1] - cum[lvl])
        if w > 255:
            raise ValueError(f"level {lvl} has {w} slots; uint8 output too small")
        nodes = np.nonzero(levels > lvl)[0]
        for s in range(0, len(nodes), CHUNK):
            v = nodes[s:s + CHUNK]
            m = nb[(offs[v] + cum[lvl])[:, None] + np.arange(w)[None, :]]
            neg = m < 0
            out[v, lvl] = np.where(neg.any(1), neg.argmax(1), w)
    return out


def indegree0(h, nvalid):
    cum, levels, offs, nb = h["cum"], h["levels"], h["offsets"].astype(np.int64), h["neighbors"]
    n = len(levels)
    w = int(cum[1] - cum[0])
    deg = np.zeros(n, dtype=np.int64)
    for s in range(0, n, CHUNK):
        v = np.arange(s, min(n, s + CHUNK))
        m = nb[(offs[v] + cum[0])[:, None] + np.arange(w)[None, :]]
        valid = np.arange(w)[None, :] < nvalid[v, 0][:, None]
        deg += np.bincount(m[valid].astype(np.int64), minlength=n)[:n]
    return deg


def sha256(path):
    hs = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            hs.update(b)
    return hs.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--graph-dir")
    a = ap.parse_args(argv)
    h = parse_hnsw(a.index)
    nv = count_valid(h)
    checks = {}
    if a.graph_dir:
        g_off = np.load(os.path.join(a.graph_dir, "offsets.npy"))
        g_lev = np.load(os.path.join(a.graph_dir, "levels.npy"))
        g_in = np.load(os.path.join(a.graph_dir, "indegree0.npy"))
        checks = {"offsets_match": bool(np.array_equal(g_off.astype(np.uint64), h["offsets"][:len(g_off)])
                                        and len(g_off) in (h["ntotal"], h["ntotal"] + 1)),
                  "levels_match": bool(np.array_equal(g_lev.astype(np.int64), h["levels"].astype(np.int64))),
                  "indegree0_match": bool(np.array_equal(g_in.astype(np.int64), indegree0(h, nv)))}
        if not all(checks.values()):
            print(f"nbr_counts: FATAL graph_dump cross-check failed: {checks}", file=sys.stderr)
            return 3
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    np.save(a.out, nv)
    slots = [int(h["cum"][i + 1] - h["cum"][i]) for i in range(nv.shape[1])]
    per_level = []
    for lvl in range(nv.shape[1]):
        has = h["levels"] > lvl
        per_level.append({"level": lvl, "nodes": int(has.sum()), "slots": slots[lvl],
                          "mean_valid": float(nv[has, lvl].mean()) if has.any() else None,
                          "full_frac": float((nv[has, lvl] == slots[lvl]).mean()) if has.any() else None})
    man = {"index": os.path.abspath(a.index), "index_sha256": sha256(a.index), "ntotal": int(h["ntotal"]),
           "cum_nneighbor_per_level": h["cum"].tolist(), "shape": list(nv.shape), "per_level": per_level,
           "graph_dump_checks": checks or None,
           "definition": "nvalid[v, L] = entries of node v's level-L neighbor list before the first -1"}
    with open(os.path.splitext(a.out)[0] + ".manifest.json", "w") as f:
        json.dump(man, f, indent=1)
    print(f"nbr_counts: {nv.shape} level-0 mean valid {per_level[0]['mean_valid']:.2f}/{slots[0]} "
          f"(full {per_level[0]['full_frac']:.3f}); checks {checks or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
