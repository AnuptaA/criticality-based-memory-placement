#!/usr/bin/env python3
"""Collect hnsw_run JSONL lines into a CSV.

  collect_runs.py a2 --runs-dir DIR --out results/csv/a2_baseline.csv
  collect_runs.py e4 --runs-dir DIR --out placement_runs.csv

File names encode the configuration:
  a2: r{round}_{placement}_ef{ef}.jsonl
  e4: r{round}_{policy}[_{budget}]_ef{ef}.jsonl, where policy is local |
      remote | H | C_proxy | M | C_cal | C_TOR (placement) or only_<array> |
      only_<array>_remote (calibration)
headroom_frac = (T_remote - T_P) / (T_remote - T_local) using the local and
remote bound runs of the same round (T = mean latency over evaluation queries).
"""
import argparse
import glob
import json
import os
import re
import sys

import pandas as pd

E4_RE = re.compile(r"r(?P<round>\d+)_(?P<policy>only_(?:codes|neighbors|offsets)_remote|only_(?:codes|neighbors|offsets)"
                   r"|local|remote|C_proxy|C_cal_pool|C_cal|C_core|C_TOR|H|M_pool|M)"
                   r"(?:_(?P<budget>\d+))?(?:_seed(?P<seed>\d+))?_ef(?P<ef>\d+)\.jsonl$")
A2_RE = re.compile(r"r(?P<round>\d+)_(?P<placement>local|remote)_ef(?P<ef>\d+)\.jsonl$")


def lines(path):
    return [json.loads(l) for l in open(path) if l.strip()]


def base_fields(j):
    m = j["manifest"]
    pi = j.get("placement_info", {})
    rep = pi.get("report", {})
    on0 = sum(v.get("on_node0", 0) for k, v in rep.get("arrays", {}).items() if k != "levels")
    return {"mean_us": j["mean_us"], "p50_us": j.get("p50_us"), "p99_us": j.get("p99_us"), "qps": j.get("qps"),
            "recall10": j.get("recall10"), "nq": j["nq"], "search_mode": m.get("search_mode"),
            "simd_level": m.get("simd_level"), "faiss_lib": m.get("faiss_lib"), "pages_on_node0": on0,
            "pages_failed": rep.get("pages_failed", 0), "pages_requested_node0": rep.get("pages_requested_node0"),
            "bytes_requested": rep.get("bytes_requested"), "pagelist_offset_match": pi.get("pagelist_offset_match"),
            "verify_status": pi.get("status"), "placement_seconds": rep.get("seconds"), "timestamp": m.get("timestamp")}


def collect(kind, runs_dir):
    rows = []
    rx = A2_RE if kind == "a2" else E4_RE
    for p in sorted(glob.glob(os.path.join(runs_dir, "*.jsonl"))):
        mm = rx.search(os.path.basename(p))
        if not mm:
            continue
        for k, j in enumerate(x for x in lines(p) if x.get("kind") == "repeat"):
            r = {key: (int(v) if v is not None and v.isdigit() else v) for key, v in mm.groupdict().items()}
            r["repeat"] = r["round"] if kind == "e4" else r["round"]
            r["run_file"] = os.path.basename(p)
            r.update(base_fields(j))
            rows.append(r)
    return pd.DataFrame(rows)


def e4_headroom(df):
    out = []
    for rnd, g in df.groupby("round"):
        tl = g.loc[g.policy == "local", "mean_us"].mean()
        tr = g.loc[g.policy == "remote", "mean_us"].mean()
        g = g.copy()
        g["T_local_round"], g["T_remote_round"] = tl, tr
        g["headroom_frac"] = (tr - g["mean_us"]) / (tr - tl) if tr != tl else float("nan")
        out.append(g)
    df = pd.concat(out, ignore_index=True)
    df["budget_pct"] = df["budget"]
    first = ["round", "policy", "budget_pct", "seed", "ef", "repeat", "mean_us", "p50_us", "p99_us", "recall10",
             "pages_on_node0", "pages_failed", "headroom_frac"]
    return df[first + [c for c in df.columns if c not in first and c != "budget"]]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["a2", "e4"])
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    df = collect(a.kind, a.runs_dir)
    if df.empty:
        print(f"collect_runs: no runs in {a.runs_dir}", file=sys.stderr)
        return 1
    if a.kind == "e4":
        df = e4_headroom(df)
    else:
        df.insert(0, "run_id", df["run_file"].str.replace(".jsonl", "", regex=False))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    df.sort_values([c for c in ("round", "placement", "policy", "ef") if c in df.columns]).to_csv(a.out, index=False)
    print(f"collect_runs: {len(df)} rows -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
