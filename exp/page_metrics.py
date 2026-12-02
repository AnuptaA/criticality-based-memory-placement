#!/usr/bin/env python3
"""Join traces, PEBS tables, hubness and layouts into per-page metrics.

Page universe: every page of codes, neighbors and offsets (from the trace
run's layout), including pages with zero reads.

Metrics (NOTES.md "Definitions"):
  H        = number of reads attributed to the page
  C_proxy  = sum over reads of 1/b(r)
  B        = sum over reads of bytes(r) (A, 2026-12-02): 512 per vector read,
             4 x nvalid[v, L] per level-L neighbor-list read of v (valid
             entries before the first -1; tools/nbr_counts.py), 8 per offsets
             read. Same training traces as H and C_proxy.
  M        = N  x remote-DRAM-miss samples on the page        (under remote)
  W        = N_l x summed sampled load latency on the page    (under remote)
  C_hw     = N  x sum over remote-miss samples on p of 1/b̄(node(i)); 1 for
             neighbors/offsets samples
  frac_*   = served-from fractions of load-latency samples (under remote;
             *_local columns under local)
Attribution: vector read of v -> page of codes byte v*512; level-L list read
of v -> page of neighbors byte (offsets[v]+cum_nb[L])*4; its offsets read ->
page of offsets byte v*8.

Load-latency runs use ldlat = 30 cycles (perf mem's default): L3 hits (~50-70
cycles on Skylake-SP) are kept; L1/L2 hits fall below the threshold, so
frac_l1/frac_l2 are ~0 by construction. The served-from profile to report is
L3 vs local DRAM vs remote DRAM. W uses the same 30-cycle runs. Every ldlat
run's manifest must carry ldlat_threshold == 30 (else fatal, G4).
H4 evidence: manifest["h4"] = number/fraction of top-10%-by-H pages with zero
and < 5 remote-miss samples (a result, not a gate).

R1: every run joined here must have the same base % 4096 per array as the
trace run; any mismatch is fatal (exit 3, decision gate G4).
T9: the trace and every PEBS run must be training-query (learn) runs.

Usage:
  page_metrics.py --trace-dir DIR --out results/csv/page_metrics_ef64.csv
      [--hubness hubness.npz]
      [--remote-miss PREFIX --period-remote-miss N]
      [--ldlat-remote PREFIX --period-ldlat N_l] [--ldlat-local PREFIX]
PREFIX is a parse_perf.py output prefix; PREFIX.run.jsonl must hold the
hnsw_run JSON line(s) of that PEBS run (for its manifest and layout path).
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

LDLAT = 30  # must match exp/pebs.py
SCHEMA = ["array", "page_index", "n_nodes", "H", "C_proxy", "M", "W", "C_hw", "samples_remote_miss",
          "samples_ldlat", "frac_l1", "frac_l2", "frac_l3", "frac_local_dram", "frac_remote_dram",
          "approach_share_f10", "approach_share_f20", "approach_share_f30", "contains_hub_top1",
          "contains_hub_top5", "indegree_max", "n10_max", "B"]
EXTRA = ["frac_lfb", "frac_remote_cache", "frac_other", "samples_ldlat_local", "frac_l1_local", "frac_l2_local",
         "frac_l3_local", "frac_local_dram_local", "frac_remote_dram_local", "frac_lfb_local", "H_vec", "H_nbr",
         "H_off"]


def load_trace(d):
    man = al.load_json(os.path.join(d, "manifest.json"))
    t = {"manifest": man, "layout": al.load_layout(os.path.join(d, "layout.json"))}
    for name in ("vec_batch", "entry", "nbr0", "nbrU", "offsets"):
        t[name] = np.load(os.path.join(d, name + ".npy"))
    t["f_values"] = list(man["f_values"])
    for f in t["f_values"]:
        for name in ("vec_app", "vec_conv", "nbr0_app", "nbr0_conv"):
            t[f"{name}_f{f}"] = np.load(os.path.join(d, f"{name}_f{f}.npy"))
    up = os.path.join(d, "upper_lists.csv")
    t["upper"] = pd.read_csv(up) if os.path.getsize(up) > 0 else pd.DataFrame(columns=["node", "level", "count"])
    return t


def load_pebs(prefix):
    run_lines = [l for l in open(prefix + ".run.jsonl").read().splitlines() if l.strip()]
    import json
    run = json.loads(run_lines[-1])
    man = run["manifest"]
    summ = al.load_json(prefix + ".summary.json")
    return {
        "pages": pd.read_csv(prefix + ".pages.csv"),
        "nodes": pd.read_csv(prefix + ".nodes.csv"),
        "summary": summ,
        "manifest": man,
        "layout": al.load_layout(summ["layout"]),
    }


def bincount(idx, w, n):
    return np.bincount(np.asarray(idx, dtype=np.int64), weights=np.asarray(w, dtype=np.float64), minlength=n)[:n]


def build(args):
    tr = load_trace(args.trace_dir)
    if tr["manifest"].get("query_set") != "learn":
        raise al.AnalysisError(f"trace query_set={tr['manifest'].get('query_set')!r}; rankings must use learn (T9)")
    lay = tr["layout"]
    runs = {"trace": lay}
    pebs = {}
    for key in ("remote_miss", "ldlat_remote", "ldlat_local"):
        prefix = getattr(args, key)
        if prefix:
            pebs[key] = load_pebs(prefix)
            if pebs[key]["manifest"].get("query_set") != "learn":
                raise al.AnalysisError(f"PEBS run {prefix}: query_set={pebs[key]['manifest'].get('query_set')!r} (T9)")
            runs[key] = pebs[key]["layout"]
    al.check_base_mod_consistent(runs)  # R1, fatal on mismatch
    for key in ("ldlat_remote", "ldlat_local"):
        if key in pebs:
            thr = pebs[key]["manifest"].get("ldlat_threshold")
            if thr != LDLAT:
                raise al.AnalysisError(f"load-latency run {key} has ldlat_threshold={thr!r}; expected {LDLAT}")

    A = lay["arrays"]
    mods = {a: int(A[a]["base_mod_page"]) for a in al.RANKED_ARRAYS}
    npg = {a: al.n_pages(int(A[a]["bytes"]), mods[a]) for a in al.RANKED_ARRAYS}
    cum = tr["manifest"]["cum_nneighbor_per_level"]
    vb = tr["vec_batch"].astype(np.float64)
    n = vb.shape[0]
    nodes = np.arange(n, dtype=np.int64)
    vec_total = vb.sum(1)
    vec_proxy = vb[:, 0] / 1 + vb[:, 1] / 2 + vb[:, 2] / 3 + vb[:, 3] / 4
    with np.errstate(invalid="ignore", divide="ignore"):
        bbar = (vb * np.array([1, 2, 3, 4])).sum(1) / vec_total
    offs = tr["offsets"].astype(np.int64)
    nbr0 = tr["nbr0"].astype(np.float64)
    nbrU = tr["nbrU"].astype(np.float64)

    csize = al.code_size(lay)  # 512 B (SIFT) or 3840 B (GIST)
    pg_codes = al.page_of(nodes * csize, mods["codes"])
    pg_nb0 = al.page_of((offs[:n] + cum[0]) * 4, mods["neighbors"])
    pg_off = al.page_of(nodes * 8, mods["offsets"])

    up = tr["upper"]
    up_nodes = up["node"].to_numpy(np.int64)
    up_pg = al.page_of((offs[up_nodes] + np.asarray(cum)[up["level"].to_numpy(np.int64)]) * 4, mods["neighbors"])
    up_cnt = up["count"].to_numpy(np.float64)

    out = {}
    H_vec = bincount(pg_codes, vec_total, npg["codes"])
    H_nb = bincount(pg_nb0, nbr0, npg["neighbors"]) + bincount(up_pg, up_cnt, npg["neighbors"])
    H_off = bincount(pg_off, nbr0 + nbrU, npg["offsets"])
    out["H"] = {"codes": H_vec, "neighbors": H_nb, "offsets": H_off}
    out["C_proxy"] = {"codes": bincount(pg_codes, vec_proxy, npg["codes"]), "neighbors": H_nb.copy(),
                      "offsets": H_off.copy()}
    if args.nvalid:
        nv = np.load(args.nvalid)
        if nv.ndim != 2 or nv.shape[0] != n:
            raise al.AnalysisError(f"nvalid {args.nvalid}: shape {nv.shape}, expected ({n}, levels)")
        up_lvl = up["level"].to_numpy(np.int64)
        if len(up_lvl) and up_lvl.max() >= nv.shape[1]:
            raise al.AnalysisError(f"nvalid has {nv.shape[1]} levels; trace reads level {up_lvl.max()}")
        nb0_bytes = nbr0 * 4.0 * nv[:n, 0]
        up_bytes = up_cnt * 4.0 * (nv[up_nodes, up_lvl].astype(np.float64) if len(up_lvl) else np.zeros(0))
        out["B"] = {"codes": float(csize) * H_vec,
                    "neighbors": bincount(pg_nb0, nb0_bytes, npg["neighbors"]) + bincount(up_pg, up_bytes,
                                                                                         npg["neighbors"]),
                    "offsets": 8.0 * H_off}
    out["n_nodes"] = {"codes": bincount(pg_codes, np.ones(n), npg["codes"]),
                      "neighbors": bincount(pg_nb0, np.ones(n), npg["neighbors"]),
                      "offsets": bincount(pg_off, np.ones(n), npg["offsets"])}
    up_total = bincount(up_pg, up_cnt, npg["neighbors"])
    for f in tr["f_values"]:
        app = {"codes": bincount(pg_codes, tr[f"vec_app_f{f}"], npg["codes"]),
               "neighbors": bincount(pg_nb0, tr[f"nbr0_app_f{f}"], npg["neighbors"]) + up_total,
               "offsets": bincount(pg_off, tr[f"nbr0_app_f{f}"].astype(np.float64) + nbrU, npg["offsets"])}
        with np.errstate(invalid="ignore", divide="ignore"):
            out[f"approach_share_f{f}"] = {a: np.where(out["H"][a] > 0, app[a] / out["H"][a], np.nan)
                                           for a in al.RANKED_ARRAYS}

    # hubs: top 1% / 5% of nodes by vector-read count (ties by node id)
    order = np.lexsort((nodes, -vec_total))
    page_maps = {"codes": pg_codes, "neighbors": pg_nb0, "offsets": pg_off}
    for pct, col in ((1, "contains_hub_top1"), (5, "contains_hub_top5")):
        hubs = order[: int(round(n * pct / 100.0))]
        out[col] = {a: (bincount(page_maps[a][hubs], np.ones(len(hubs)), npg[a]) > 0).astype(int)
                    for a in al.RANKED_ARRAYS}
    if args.hubness:
        hb = np.load(args.hubness)
        for src, col in (("indegree0", "indegree_max"), ("n10", "n10_max")):
            vals = hb[src].astype(np.int64)
            res = {}
            for a in al.RANKED_ARRAYS:
                m = np.full(npg[a], -1, dtype=np.int64)
                np.maximum.at(m, page_maps[a], vals)
                res[a] = np.where(m < 0, 0, m)
            out[col] = res

    df = []
    for a in al.RANKED_ARRAYS:
        d = pd.DataFrame({"array": a, "page_index": np.arange(npg[a])})
        for k, v in out.items():
            d[k] = v[a]
        d["H_vec"] = H_vec if a == "codes" else 0.0
        d["H_nbr"] = H_nb if a == "neighbors" else 0.0
        d["H_off"] = H_off if a == "offsets" else 0.0
        df.append(d)
    df = pd.concat(df, ignore_index=True)
    key = ["array", "page_index"]

    def join_pages(p, prefix_cols):
        return df[key].merge(p, on=key, how="left").fillna(0)

    extras = {}
    if "remote_miss" in pebs:
        N = float(args.period_remote_miss)
        pm = join_pages(pebs["remote_miss"]["pages"], None)
        df["samples_remote_miss"] = pm["samples"].to_numpy()
        df["M"] = N * df["samples_remote_miss"]
        # C_hw: codes samples weighted by 1/b̄(node); others weight 1.
        nd = pebs["remote_miss"]["nodes"]
        b = bbar[nd["node"].to_numpy(np.int64)]
        undefined = ~np.isfinite(b)
        w = np.where(undefined, 1.0, 1.0 / np.where(undefined, 1.0, b))
        codes_chw = bincount(nd["page_index"].to_numpy(np.int64), nd["samples"].to_numpy() * w, npg["codes"])
        chw = df["samples_remote_miss"].to_numpy(np.float64).copy()
        chw[df["array"].to_numpy() == "codes"] = codes_chw
        df["C_hw"] = N * chw
        extras["chw_samples_with_unread_node"] = int(nd["samples"].to_numpy()[undefined].sum())
        extras["levels_samples_remote_miss"] = int(pebs["remote_miss"]["summary"]["per_array"].get("levels", 0))
        extras["h4"] = al.h4_counts(df["H"].to_numpy(), df["samples_remote_miss"].to_numpy(),
                                    df["array"].to_numpy(), df["page_index"].to_numpy())
    else:
        for c in ("samples_remote_miss", "M", "C_hw"):
            df[c] = np.nan
    for key_run, suffix in (("ldlat_remote", ""), ("ldlat_local", "_local")):
        if key_run in pebs:
            pl = join_pages(pebs[key_run]["pages"], None)
            s = pl["samples"].to_numpy(np.float64)
            df["samples_ldlat" + suffix] = s
            with np.errstate(invalid="ignore", divide="ignore"):
                for src in ("l1", "l2", "l3", "local_dram", "remote_dram", "lfb", "remote_cache", "other"):
                    col = f"frac_{src}{suffix}"
                    if suffix == "" or col in EXTRA:
                        df[col] = np.where(s > 0, pl[src].to_numpy(np.float64) / s, np.nan)
            if suffix == "":
                df["W"] = float(args.period_ldlat) * pl["lat_sum"].to_numpy(np.float64)
                extras["levels_samples_ldlat"] = int(pebs[key_run]["summary"]["per_array"].get("levels", 0))
    for c in SCHEMA + EXTRA:
        if c not in df.columns:
            df[c] = np.nan
    df = df[SCHEMA + EXTRA]
    meta = {
        "query_set": "learn",
        "trace_dir": os.path.abspath(args.trace_dir),
        "ef": tr["manifest"]["ef"], "nq_trace": tr["manifest"]["nq"],
        "index_sha256": tr["manifest"].get("index_sha256"),
        "ref_base_mod_page": mods,
        "ref_bytes": {a: int(A[a]["bytes"]) for a in al.RANKED_ARRAYS},
        "n_pages": npg, "universe": int(sum(npg.values())),
        "pebs_runs": {k: v["manifest"].get("tag", "") for k, v in pebs.items()},
        "period_remote_miss": args.period_remote_miss, "period_ldlat": args.period_ldlat,
        "has_pebs": bool(pebs),
        "ldlat_threshold": LDLAT if any(k.startswith("ldlat") for k in pebs) else None,
        "served_from_note": "L1/L2 fractions ~0 by construction (ldlat 30 cycles); report L3 vs local vs remote DRAM", "hubness": bool(args.hubness),
        "trace_totals": {"H": float(df["H"].sum()), "C_proxy": float(df["C_proxy"].sum()),
                         "B": float(df["B"].sum()) if df["B"].notna().any() else None},
        "nvalid": os.path.abspath(args.nvalid) if args.nvalid else None,
        "nvalid_sha256": al.sha256_file(args.nvalid) if args.nvalid else None,
        "B_definition": "512 B per vector read; 4 x valid neighbors (before first -1) per list read; 8 B per offsets read",
    }
    meta.update(extras)
    return df, meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trace-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--hubness")
    ap.add_argument("--nvalid", help="tools/nbr_counts.py output (valid neighbors per node and level); enables B")
    ap.add_argument("--remote-miss", dest="remote_miss")
    ap.add_argument("--period-remote-miss", type=float, default=None)
    ap.add_argument("--ldlat-remote", dest="ldlat_remote")
    ap.add_argument("--period-ldlat", type=float, default=None)
    ap.add_argument("--ldlat-local", dest="ldlat_local")
    args = ap.parse_args(argv)
    if args.remote_miss and args.period_remote_miss is None:
        al.die("--period-remote-miss is required with --remote-miss")
    if args.ldlat_remote and args.period_ldlat is None:
        al.die("--period-ldlat is required with --ldlat-remote")
    try:
        df, meta = build(args)
    except al.AnalysisError as e:
        print(f"FATAL: {e}", file=sys.stderr)
        return 3
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    df.to_csv(args.out, index=False, float_format="%.6g")
    meta["sha256"] = al.sha256_file(args.out)
    al.write_json(args.out + ".manifest.json", meta)
    print(f"page_metrics: {len(df)} pages -> {args.out} (H total {meta['trace_totals']['H']:.0f})")
    if meta.get("h4"):
        h = meta["h4"]
        print(f"page_metrics: H4: {h['zero_samples']}/{h['top10_by_H_pages']} top-10%-by-H pages with 0 remote-miss "
              f"samples ({h['frac_zero']:.1%}), {h['lt5_samples']} with < 5 ({h['frac_lt5']:.1%})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
