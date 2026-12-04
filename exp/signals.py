#!/usr/bin/env python3
"""Per-page signals for one configuration (training queries only).

Page universe: every 4 KB page of codes, neighbors, offsets (from the trace
run's layout), including pages with no read. `levels` is not ranked.

Read attribution: a vector read of node v -> page holding codes[v*s]; a
neighbor-list read of v at level L -> page holding the start of the list
(offsets[v] + cum_nneighbor[L]) * 4; its offsets read -> page holding
offsets[v] (byte 8v).

  H(p)       = number of traced reads attributed to p
  C_proxy(p) = sum over reads r on p of 1/b(r) (b = distance batch size; 1 for
               neighbor-list and offsets reads)
  M(p)       = N * |S(p)| / n: PEBS remote-DRAM-miss samples on p (whole index
               remote, search phase), N = sampling period, n = queries sampled
  C_cal(p)   = M(p) * w(a(p)), w(a) = (T_remote - T_only_a_local) / (remote
               misses per query on a); T from the calibration placements
  C_TOR(p)   = M(p) * AOL_rem(a(p)) (or lat_rem(a(p)) when G5 is "latency
               only"); AOL_rem / lat_rem from the uncore TOR counter runs of the
               "only a remote" placements. Absent when G5 failed or TOR data is
               missing.
Ties are broken by global page index (codes, then neighbors, then offsets,
each by page index), ascending.

Also writes misses_per_query per array, the calibration (w(a), additivity
check: sum_a (T_remote - T_only_a_local) vs T_remote - T_local) and the
C_TOR variant into <out>.manifest.json.

Usage:
  signals.py --trace-dir T --out signals.csv [--pebs PREFIX] [--calib calib_runs.csv]
             [--tor tor_arrays.json]
  signals.py --trace-dir T --out trace_pages.csv          (trace-only: H, C_proxy)
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

SIGNALS = ("H", "C_proxy", "M", "C_cal", "C_TOR")


def bincount(idx, w, n):
    return np.bincount(np.asarray(idx, dtype=np.int64), weights=np.asarray(w, dtype=np.float64), minlength=n)[:n]


def load_trace(d):
    t = {"manifest": al.load_json(os.path.join(d, "manifest.json")),
         "layout": al.load_layout(os.path.join(d, "layout.json"))}
    for name in ("vec_batch", "nbr0", "nbrU", "offsets"):
        t[name] = np.load(os.path.join(d, name + ".npy"))
    up = os.path.join(d, "upper_lists.csv")
    t["upper"] = (pd.read_csv(up) if os.path.exists(up) and os.path.getsize(up) > 0
                  else pd.DataFrame(columns=["node", "level", "count"]))
    return t


def node_pages(lay, n):
    """Page of each node's codes vector (array-relative page index)."""
    mod = int(lay["arrays"]["codes"]["base_mod_page"])
    return al.page_of(np.arange(n, dtype=np.int64) * al.code_size(lay), mod)


def trace_signals(tr):
    """H, C_proxy, n_nodes per page from a trace (dict from load_trace)."""
    lay = tr["layout"]
    A = lay["arrays"]
    mods = {a: int(A[a]["base_mod_page"]) for a in al.RANKED_ARRAYS}
    npg = {a: al.n_pages(int(A[a]["bytes"]), mods[a]) for a in al.RANKED_ARRAYS}
    cum = np.asarray(tr["manifest"]["cum_nneighbor_per_level"], dtype=np.int64)
    vb = tr["vec_batch"].astype(np.float64)
    n = vb.shape[0]
    nodes = np.arange(n, dtype=np.int64)
    offs = tr["offsets"].astype(np.int64)
    nbr0, nbrU = tr["nbr0"].astype(np.float64), tr["nbrU"].astype(np.float64)
    pg_codes = al.page_of(nodes * al.code_size(lay), mods["codes"])
    pg_nb0 = al.page_of((offs[:n] + cum[0]) * 4, mods["neighbors"])
    pg_off = al.page_of(nodes * 8, mods["offsets"])
    up = tr["upper"]
    un = up["node"].to_numpy(np.int64)
    up_pg = al.page_of((offs[un] + cum[up["level"].to_numpy(np.int64)]) * 4, mods["neighbors"])
    up_cnt = up["count"].to_numpy(np.float64)
    vec_total = vb.sum(1)
    vec_proxy = vb[:, 0] + vb[:, 1] / 2 + vb[:, 2] / 3 + vb[:, 3] / 4
    H = {"codes": bincount(pg_codes, vec_total, npg["codes"]),
         "neighbors": bincount(pg_nb0, nbr0, npg["neighbors"]) + bincount(up_pg, up_cnt, npg["neighbors"]),
         "offsets": bincount(pg_off, nbr0 + nbrU, npg["offsets"])}
    C = {"codes": bincount(pg_codes, vec_proxy, npg["codes"]), "neighbors": H["neighbors"].copy(),
         "offsets": H["offsets"].copy()}
    nn = {"codes": bincount(pg_codes, np.ones(n), npg["codes"]),
          "neighbors": bincount(pg_nb0, np.ones(n), npg["neighbors"]),
          "offsets": bincount(pg_off, np.ones(n), npg["offsets"])}
    parts = []
    for a in al.RANKED_ARRAYS:
        parts.append(pd.DataFrame({"array": a, "page_index": np.arange(npg[a]), "n_nodes": nn[a], "H": H[a],
                                   "C_proxy": C[a]}))
    df = pd.concat(parts, ignore_index=True)
    meta = {"ref_base_mod_page": mods, "ref_bytes": {a: int(A[a]["bytes"]) for a in al.RANKED_ARRAYS},
            "n_pages": npg, "universe": int(len(df)), "ef": tr["manifest"].get("ef"),
            "nq_trace": tr["manifest"].get("nq"), "index_sha256": tr["manifest"].get("index_sha256")}
    return df, meta


def m_signal(df, pages, period, nq):
    """M(p) = N * samples(p) / n, joined on (array, page_index)."""
    j = df[["array", "page_index"]].merge(pages[["array", "page_index", "samples"]], on=["array", "page_index"],
                                          how="left").fillna(0)
    s = j["samples"].to_numpy(np.float64)
    return s, float(period) * s / float(nq)


def misses_per_query(df):
    return {a: float(df.loc[df.array == a, "M"].sum()) for a in al.RANKED_ARRAYS}


def calibrate(calib, mpq):
    """w(a) in µs per remote miss from paired per-round savings.

    calib: rows (round, policy, mean_us) with policy in local, remote,
    only_<a> (only a local) and only_<a>_remote."""
    c = calib.pivot_table(index="round", columns="policy", values="mean_us", aggfunc="mean")
    k = len(c)

    def se(x):
        return float(x.std(ddof=1) / np.sqrt(k)) if k > 1 else float("nan")

    out = {"rounds": int(k), "T_remote_us": float(c["remote"].mean()), "T_local_us": float(c["local"].mean())}
    gap = c["remote"] - c["local"]
    out["saving_all_us"], out["saving_all_se_us"] = float(gap.mean()), se(gap)
    w, s_sum = {}, 0.0
    for a in al.RANKED_ARRAYS:
        sav = c["remote"] - c[f"only_{a}"]
        m = float(mpq[a])
        w[a] = {"saving_us": float(sav.mean()), "saving_se_us": se(sav), "misses_per_query": m,
                "w_us_per_miss": float(sav.mean()) / m if m > 0 else 0.0,
                "w_se_us_per_miss": se(sav) / m if m > 0 else float("nan"), "T_only_local_us": float(c[f"only_{a}"].mean())}
        if f"only_{a}_remote" in c:
            w[a]["T_only_remote_us"] = float(c[f"only_{a}_remote"].mean())
            w[a]["cost_when_only_remote_us"] = float((c[f"only_{a}_remote"] - c["local"]).mean())
        s_sum += float(sav.mean())
    out["w"] = w
    out["sum_of_array_savings_us"] = s_sum
    out["additivity_ratio"] = s_sum / out["saving_all_us"] if out["saving_all_us"] else float("nan")
    return out


def build(a):
    tr = load_trace(a.trace_dir)
    if tr["manifest"].get("query_set") != "learn":
        raise al.AnalysisError(f"trace query_set={tr['manifest'].get('query_set')!r}; signals must use training queries")
    df, meta = trace_signals(tr)
    runs = {"trace": tr["layout"]}
    meta.update({"query_set": "learn", "trace_dir": os.path.abspath(a.trace_dir), "signals": ["H", "C_proxy"]})
    for c in ("samples", "M", "C_cal", "C_TOR"):
        df[c] = np.nan
    if a.pebs:
        summ = al.load_json(a.pebs + ".summary.json")
        run = json.loads([l for l in open(a.pebs + ".run.jsonl").read().splitlines() if l.strip()][-1])
        if run["manifest"].get("query_set") != "learn":
            raise al.AnalysisError(f"PEBS run {a.pebs}: query_set {run['manifest'].get('query_set')!r}")
        runs["pebs"] = al.load_layout(summ["layout"])
        al.check_base_mod_consistent(runs)  # same base % 4096 per array as the trace (fatal otherwise)
        df["samples"], df["M"] = m_signal(df, pd.read_csv(a.pebs + ".pages.csv"), summ["period"], summ["nq"])
        mpq = misses_per_query(df)
        meta.update({"pebs": os.path.abspath(a.pebs), "period": summ["period"], "nq_pebs": summ["nq"],
                     "misses_per_query": mpq, "signals": meta["signals"] + ["M"]})
        if a.calib and os.path.exists(a.calib):
            cal = calibrate(pd.read_csv(a.calib), mpq)
            df["C_cal"] = df.M * df.array.map({x: cal["w"][x]["w_us_per_miss"] for x in al.RANKED_ARRAYS})
            meta["calibration"] = cal
            meta["signals"].append("C_cal")
        if a.tor and os.path.exists(a.tor):
            tor = al.load_json(a.tor)
            if tor.get("variant") in ("aol", "lat"):
                key = "aol_rem" if tor["variant"] == "aol" else "lat_rem"
                df["C_TOR"] = df.M * df.array.map({x: tor["arrays"][x][key] for x in al.RANKED_ARRAYS})
                meta["signals"].append("C_TOR")
            meta["c_tor"] = {"variant": tor.get("variant"), "reason": tor.get("reason"),
                             "per_array": tor.get("arrays")}
    df.to_csv(a.out, index=False, float_format="%.8g")
    al.write_json(a.out + ".manifest.json", meta)
    print(f"signals: {len(df)} pages -> {a.out}; signals {', '.join(meta['signals'])}")
    return df, meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trace-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pebs", help="PEBS remote-miss run prefix (.pages.csv, .summary.json, .run.jsonl)")
    ap.add_argument("--calib", help="calibration runs CSV (collect_runs.py e4)")
    ap.add_argument("--tor", help="TOR per-array summary (tor.py arrays)")
    a = ap.parse_args(argv)
    try:
        build(a)
    except al.AnalysisError as e:
        print(f"signals: FATAL {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
