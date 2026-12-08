#!/usr/bin/env python3
"""Build fast-memory page lists from per-page metrics.

Budgets: {1, 5, 10}% of the page universe (codes + neighbors + offsets pages).
Policies: the signal columns H, C_proxy, M, C_cal, C_TOR of scripts/signals.py and C_core (scripts/core.py)
(descending; ties by global page index: codes, neighbors, offsets, each by
page index). Policies whose column is empty (e.g. C_TOR when G5 failed) are
skipped with a message, unless named in --require (then fatal).

Output format: one line per page,
    array byte_start byte_end page_index_ref
where [byte_start, byte_end) is the page's array-relative byte range under the
reference layout (that of the signals run) and page_index_ref is for
humans only. hnsw_run converts the byte ranges to its own pages at runtime.
Each list has <list>.manifest.json with ref_base_mod_page, query_set (must be
learn) and source checksums.

Also: --vectors ID[,ID...] writes a list covering the given vectors' codes
bytes and their level-0 neighbor lists (T11 server half; query_set
"synthetic").

Calibration placements: --whole-array A writes only_A.txt with every page of
array A ("only A local"); --all-but-array A writes only_A_remote.txt with
every page of the other two arrays ("only A remote").

Usage:
  make_pagelists.py --metrics signals.csv --out-dir D [--policies H,M] [--budgets 1,5]
  make_pagelists.py --metrics signals.csv --out-dir D --whole-array codes
  make_pagelists.py --metrics signals.csv --out-dir D --all-but-array codes
  make_pagelists.py --vectors 5,77,1234 --layout L.json --offsets offsets.npy --cum 0,32,48 --out FILE
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

BUDGETS = (1, 5, 10)
METRIC_POLICIES = ("H", "C_proxy", "M", "C_cal", "C_TOR", "C_core")
SEEDS = (0, 1, 2)


def select(df, policy, count, seed=None):
    arrays = df["array"].to_numpy()
    pages = df["page_index"].to_numpy()
    if policy == "random":
        rng = np.random.default_rng(seed)
        idx = rng.choice(len(df), size=count, replace=False)
    else:
        idx = al.top_n(df[policy].to_numpy(np.float64), arrays, pages, count)
    sel = df.iloc[np.sort(idx)]
    order = np.lexsort((sel["page_index"].to_numpy(), [al.ARRAY_ORDER[a] for a in sel["array"]]))
    return sel.iloc[order]


def write_list(path, rows, ref_mod, ref_bytes, header, manifest):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        for h in header:
            f.write(f"# {h}\n")
        f.write("array byte_start byte_end page_index_ref\n")
        for a, p in rows:
            s, e = al.page_byte_range(p, ref_mod[a], ref_bytes[a])
            f.write(f"{a} {int(s)} {int(e)} {int(p)}\n")
    manifest = dict(manifest)
    manifest["sha256"] = al.sha256_file(path)
    manifest["n_pages"] = len(rows)
    al.write_json(path + ".manifest.json", manifest)


def from_metrics(args):
    man_path = args.metrics + ".manifest.json"
    if not os.path.exists(man_path):
        al.die(f"missing {man_path}")
    pm = al.load_json(man_path)
    if pm.get("query_set") != "learn":  # T9
        al.die(f"{args.metrics}: query_set={pm.get('query_set')!r}; page lists must come from training queries",
               code=4)
    df = pd.read_csv(args.metrics)
    universe = len(df)
    if universe != pm["universe"]:
        al.die(f"universe mismatch: csv has {universe} rows, manifest says {pm['universe']}")
    ref_mod, ref_bytes = pm["ref_base_mod_page"], pm["ref_bytes"]
    base_manifest = {"query_set": "learn", "source_metrics": os.path.abspath(args.metrics),
                     "source_metrics_sha256": al.sha256_file(args.metrics), "ref_base_mod_page": ref_mod,
                     "ref_bytes": ref_bytes, "universe": universe, "ef": pm.get("ef"),
                     "index_sha256": pm.get("index_sha256"), "period": pm.get("period"), "nq_pebs": pm.get("nq_pebs")}
    policies = [x for x in args.policies.split(",") if x] if args.policies else list(METRIC_POLICIES)
    budgets = [int(x) for x in args.budgets.split(",")] if args.budgets else list(BUDGETS)
    seeds = [int(x) for x in args.seeds.split(",") if x != ""] if args.seeds is not None else []
    if args.whole_array or args.all_but_array:
        a = args.whole_array or args.all_but_array
        if a not in al.RANKED_ARRAYS:
            al.die(f"unknown array {a}")
        keep = (df.array == a) if args.whole_array else (df.array != a)
        sel = df[keep]
        order = np.lexsort((sel["page_index"].to_numpy(), [al.ARRAY_ORDER[x] for x in sel["array"]]))
        sel = sel.iloc[order]
        name = f"only_{a}.txt" if args.whole_array else f"only_{a}_remote.txt"
        rows = list(zip(sel["array"], sel["page_index"].astype(int)))
        desc = f"only {a} local" if args.whole_array else f"only {a} remote (all other arrays local)"
        write_list(os.path.join(args.out_dir, name), rows, ref_mod, ref_bytes,
                   [f"calibration placement: {desc}; {len(rows)} pages"],
                   dict(base_manifest, policy=name[:-4], budget_pct=None, seed=None, budget_pages=len(rows)))
        print(f"make_pagelists: wrote {name} ({len(rows)} pages)")
        return
    required = [x for x in (args.require or "").split(",") if x]
    for r in required:
        if r not in policies:
            al.die(f"--require: unknown policy {r}")
        if r not in df or df[r].isna().all():
            al.die(f"required policy {r} has no data in {args.metrics}")
    written = []
    for b in budgets:
        count = al.budget_count(universe, b)
        jobs = [("random", s) for s in seeds] + [(p, None) for p in policies]
        for policy, seed in jobs:
            if policy != "random" and (policy not in df or df[policy].isna().all()):
                print(f"make_pagelists: skip {policy} (no data)")
                continue
            sel = select(df, policy, count, seed)
            name = f"{policy}_{b}" + (f"_seed{seed}" if seed is not None else "") + ".txt"
            path = os.path.join(args.out_dir, name)
            rows = list(zip(sel["array"], sel["page_index"].astype(int)))
            write_list(path, rows, ref_mod, ref_bytes,
                       [f"policy={policy} budget_pct={b} seed={seed} pages={count} universe={universe}"],
                       dict(base_manifest, policy=policy, budget_pct=b, seed=seed, budget_pages=count))
            written.append(name)
    print(f"make_pagelists: wrote {len(written)} lists to {args.out_dir}")


def from_vectors(args):
    lay = al.load_layout(args.layout)
    A = lay["arrays"]
    ids = [int(x) for x in args.vectors.split(",")]
    offs = np.load(args.offsets)
    cum = [int(x) for x in args.cum.split(",")]
    with open(args.out, "w") as f:
        f.write("# T11: codes bytes and level-0 neighbor lists of vectors " + args.vectors + "\n")
        f.write("array byte_start byte_end page_index_ref\n")
        for v in ids:
            s, e = v * al.CODE_SIZE, (v + 1) * al.CODE_SIZE
            f.write(f"codes {s} {e} {int(al.page_of(s, A['codes']['base_mod_page']))}\n")
            s, e = int(offs[v] + cum[0]) * 4, int(offs[v] + cum[1]) * 4
            f.write(f"neighbors {s} {e} {int(al.page_of(s, A['neighbors']['base_mod_page']))}\n")
    al.write_json(args.out + ".manifest.json", {
        "query_set": "synthetic", "purpose": "T11", "vectors": ids,
        "ref_base_mod_page": {a: int(A[a]["base_mod_page"]) for a in al.RANKED_ARRAYS},
        "ref_bytes": {a: int(A[a]["bytes"]) for a in al.RANKED_ARRAYS}, "sha256": al.sha256_file(args.out)})
    print(f"make_pagelists: wrote T11 list for {len(ids)} vectors to {args.out}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--metrics")
    ap.add_argument("--out-dir")
    ap.add_argument("--vectors")
    ap.add_argument("--layout")
    ap.add_argument("--offsets")
    ap.add_argument("--cum")
    ap.add_argument("--out")
    ap.add_argument("--require", help="comma-separated metric policies that must have data (else fatal)")
    ap.add_argument("--policies", help="comma-separated signal columns (default H,C_proxy,M,C_cal,C_TOR)")
    ap.add_argument("--budgets", help="comma-separated budget percents (default 1,5,10)")
    ap.add_argument("--seeds", help="comma-separated seeds for random lists (default none)")
    ap.add_argument("--whole-array", help="write only_<array>.txt with every page of that array")
    ap.add_argument("--all-but-array", help="write only_<array>_remote.txt with every page of the other arrays")
    a = ap.parse_args(argv)
    if a.vectors:
        from_vectors(a)
    elif a.metrics and a.out_dir:
        from_metrics(a)
    else:
        ap.error("need --metrics and --out-dir, or --vectors with --layout/--offsets/--cum/--out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
