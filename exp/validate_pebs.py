#!/usr/bin/env python3
"""Analysis-only validation of the per-page PEBS metrics (A, 2026-12-02 morning).

No new experiments; reads the existing E3 perf.data files, E1a counters, A2
baseline, page metrics and traces. Changes no Definition and no existing result.

  extract   perf script -F time,pid,event,addr,weight,data_src on each main E3
            run -> compact per-sample .npz under $PERF_DIR/validation (outside
            the repo), plus a self-check that the samples reproduce the run's
            pages.csv exactly.
  check     writes results/csv/validation_*.csv:
    1 pebs_vs_count  PEBS estimate per query (N x samples / nq) vs the E1a
                     perf-stat count per query of the same event
    2 split_half     half-vs-half Spearman / top-1/5/10% overlap of M, W, C_hw
                     (alternating training passes, and even/odd samples), next
                     to H-vs-X from rank_compare.csv; Spearman-Brown full-run
                     estimate 2r/(1+r)
    3 stall          E1a stalled / non-stalled cycles per query, local vs remote,
                     vs the A2/A3 latency ratio and the A2 latency ratio
    4 cache_filter   remote-DRAM misses per visit ((M/nq_pebs) / (H/nq_trace))
                     and load-latency served-from by within-array H-rank bucket
    5 lfb_lines      load-latency source split by cache line and by 32 B load
                     within the vector (codes), by line within the node's
                     neighbor block (neighbors), and overall (offsets)

Usage: validate_pebs.py extract [--jobs 9]
       validate_pebs.py check
"""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CSV = os.path.join(REPO, "results", "csv")
EFS = (16, 64, 256)
RUNS = ("remote_miss", "ldlat_remote", "ldlat_local")
PASS_Q = 100_000  # one training pass = the first 100k learn vectors
LINE = 64
BUCKETS = ((0.0, 0.001, "top 0.1%"), (0.001, 0.01, "0.1-1%"), (0.01, 0.05, "1-5%"), (0.05, 0.10, "5-10%"),
           (0.10, 0.25, "10-25%"), (0.25, 1.0, "rest"))
SRC = list(al.SOURCES)


def vdir():
    return os.path.join(os.environ.get("PERF_DIR", os.path.expanduser("~/perfdata")), "validation")


def prefix(ef, run):
    d = os.path.join(REPO, "results", "derived", "pebs")
    return os.path.join(d if ef == 64 else os.path.join(d, f"ef{ef}"), run)


def npz_path(ef, run):
    return os.path.join(vdir(), f"{run}_ef{ef}.npz")


# ------------------------------------------------------------------ extract
def parse_lines(lines):
    """perf 5.15 `perf script -F time,pid,event,addr,weight,data_src` lines ->
    (pid, time, addr, data_src, weight) arrays. Line shape:
      PID  TIME: EVENT: ADDR  DATA_SRC  DECODED|...|...  WEIGHT"""
    pid, t, addr, ds, w = [], [], [], [], []
    bad = 0
    for line in lines:
        tok = line.split()
        if len(tok) < 6 or not tok[1].endswith(":") or tok[0].startswith("#"):
            bad += 1
            continue
        try:
            pid.append(int(tok[0]))
            t.append(float(tok[1][:-1]))
            addr.append(int(tok[3], 16))
            ds.append(int(tok[4], 16))
            w.append(int(tok[-1]))
        except ValueError:
            bad += 1
            for lst in (pid, t, addr, ds, w):
                del lst[len(w):]
    return (np.array(pid, np.int64), np.array(t, np.float64), np.array(addr, np.uint64),
            np.array(ds, np.uint64), np.array(w, np.int64), bad)


def extract_one(ef, run, perf="perf"):
    summ = al.load_json(prefix(ef, run) + ".summary.json")
    p = subprocess.Popen([perf, "script", "-F", "time,pid,event,addr,weight,data_src", "-i", summ["perf_data"]],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1 << 20)
    pid, t, addr, ds, w, bad = parse_lines(p.stdout)
    p.wait()
    keep = pid == int(summ["pid"])
    os.makedirs(vdir(), exist_ok=True)
    np.savez(npz_path(ef, run), t=t[keep], addr=addr[keep], ds=ds[keep], w=w[keep])
    # self-check: the samples must reproduce this run's pages.csv exactly
    s = load_samples(ef, run)
    got = s[s.array != ""].groupby(["array", "page"]).agg(samples=("w", "size"), lat_sum=("w", "sum")).reset_index()
    ref = pd.read_csv(prefix(ef, run) + ".pages.csv").rename(columns={"page_index": "page"})
    m = ref.merge(got, on=["array", "page"], how="outer", suffixes=("", "_v")).fillna(0)
    ok = bool((m.samples == m.samples_v).all() and (m.lat_sum == m.lat_sum_v).all())
    res = {"ef": ef, "run": run, "lines_bad": bad, "samples_pid": int(keep.sum()),
           "summary_samples_pid": int(summ["samples_pid"]), "pages_match": ok,
           "t_span_s": float(t[keep].max() - t[keep].min()) if keep.any() else 0.0}
    print(f"validate_pebs extract: {res}", flush=True)
    return res


# ------------------------------------------------------------------ samples
_LAYOUT = {}


def layout(ef, run):
    k = (ef, run)
    if k not in _LAYOUT:
        _LAYOUT[k] = al.load_layout(prefix(ef, run) + ".layout.json")
    return _LAYOUT[k]


def load_samples(ef, run):
    """DataFrame of one run's samples: t, addr, w, src, array ('' = outside the
    index arrays), page, off (array-relative byte offset)."""
    z = np.load(npz_path(ef, run))
    lay = layout(ef, run)
    addr = z["addr"]
    arr = np.full(len(addr), "", dtype=object)
    page = np.full(len(addr), -1, np.int64)
    off = np.full(len(addr), -1, np.int64)
    for name, a in lay["arrays"].items():
        base, nb = np.uint64(a["base"]), np.uint64(a["bytes"])
        m = (addr >= base) & (addr < base + nb)
        arr[m] = name
        page[m] = (addr[m] // np.uint64(al.PAGE)).astype(np.int64) - int(a["base"]) // al.PAGE
        off[m] = (addr[m] - base).astype(np.int64)
    uniq, inv = np.unique(z["ds"], return_inverse=True)
    cls = np.array([al.classify_data_src(int(u)) for u in uniq], dtype=object)
    return pd.DataFrame({"t": z["t"], "addr": addr, "w": z["w"], "src": cls[inv], "array": arr, "page": page,
                         "off": off})


def universe(ef):
    return pd.read_csv(os.path.join(CSV, f"page_metrics_ef{ef}.csv"))


def bbar_for(ef):
    man = al.load_json(os.path.join(CSV, f"page_metrics_ef{ef}.csv.manifest.json"))
    vb = np.load(os.path.join(man["trace_dir"], "vec_batch.npy")).astype(np.float64)
    tot = vb.sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (vb * np.array([1, 2, 3, 4])).sum(1) / tot, man


def page_vector(pm, s, weight=None):
    """Per-page sums over samples s aligned to pm's (array, page_index) rows."""
    key = s.groupby(["array", "page"]).size() if weight is None else s.groupby(["array", "page"])[weight].sum()
    key = key.rename("v").reset_index().rename(columns={"page": "page_index"})
    return pm[["array", "page_index"]].merge(key, on=["array", "page_index"], how="left")["v"].fillna(0).to_numpy(float)


def metrics_from(pm, rm, ll, bbar, n_rm, n_ll):
    """M, C_hw from remote-miss samples rm and W from load-latency samples ll
    (same definitions as page_metrics.py)."""
    rm = rm[rm.array.isin(al.RANKED_ARRAYS)].copy()
    rm["chw"] = 1.0
    c = rm.array == "codes"
    b = bbar[rm.loc[c, "off"].to_numpy() // al.CODE_SIZE]
    rm.loc[c, "chw"] = np.where(np.isfinite(b), 1.0 / np.where(np.isfinite(b), b, 1.0), 1.0)
    ll = ll[ll.array.isin(al.RANKED_ARRAYS)]
    return {"M": n_rm * page_vector(pm, rm), "C_hw": n_rm * page_vector(pm, rm, "chw"),
            "W": n_ll * page_vector(pm, ll, "w")}


def pass_index(t, nq):
    """Training pass of each sample, from equal time slices of the run's sampled
    span (passes repeat the same 100k queries, so they take ~equal time)."""
    P = max(1, int(round(nq / PASS_Q)))
    if len(t) == 0:
        return np.zeros(0, np.int64), P
    t0, t1 = t.min(), t.max()
    return np.minimum((P * (t - t0) / max(t1 - t0, 1e-12)).astype(np.int64), P - 1), P


def split_masks(s, nq, how):
    """Boolean mask of half A (half B = ~A). 'pass': alternating training passes
    (first vs second half of the run by time if there is only one pass);
    'sample': alternating samples in time order (pure sampling noise)."""
    order = np.argsort(s.t.to_numpy(), kind="stable")
    if how == "sample":
        a = np.zeros(len(s), bool)
        a[order[::2]] = True
        return a, "even/odd samples"
    pi, P = pass_index(s.t.to_numpy(), nq)
    if P >= 2:
        return pi % 2 == 0, f"alternating passes ({P} passes)"
    t = s.t.to_numpy()
    return t < (t.min() + t.max()) / 2, "first vs second half by time (1 pass: different queries)"


def sb(r):
    return 2 * r / (1 + r) if np.isfinite(r) else np.nan


def cmp_row(pm, x, y):
    a, p = pm.array.to_numpy(), pm.page_index.to_numpy()
    r = {"spearman": al.spearman(x, y)}
    for t in (1, 5, 10):
        r[f"overlap_top{t}"] = al.top_overlap(x, y, a, p, t / 100)
    return r


# ------------------------------------------------------------------ checks
def check_reproduce(ef, pm, S, bbar):
    sm = {k: al.load_json(prefix(ef, k) + ".summary.json") for k in RUNS}
    full = metrics_from(pm, S["remote_miss"], S["ldlat_remote"], bbar, sm["remote_miss"]["period"],
                        sm["ldlat_remote"]["period"])
    return {k: float(np.nanmax(np.abs(full[k] - pm[k].fillna(0).to_numpy()))) for k in full}


def check1(ef, S, e1):
    """PEBS estimate per query vs E1a counted per query."""
    rows = []
    sm = {k: al.load_json(prefix(ef, k) + ".summary.json") for k in RUNS}
    run_mean = {k: json.loads(open(prefix(ef, k) + ".run.jsonl").read().splitlines()[-1])["mean_us"] for k in RUNS}
    a = e1[(e1.run_id.str.startswith("e1a_")) & (e1.ef == ef)]

    def cnt(group, placement, col):
        g = a[(a.group == group) & (a.placement == placement)]
        v = g[col] / g.nq
        return float(v.mean()), float(v.std()), float((g.mean_us).mean())

    specs = [("remote_miss", "remote", None, "G2", "mem_load_l3_miss_retired.remote_dram",
              "remote-miss PEBS (all samples) vs counted remote_dram"),
             ("ldlat_remote", "remote", "remote_dram", "G2", "mem_load_l3_miss_retired.remote_dram",
              "load-latency samples served from remote DRAM vs counted remote_dram"),
             ("ldlat_local", "local", "local_dram", "G2", "mem_load_l3_miss_retired.local_dram",
              "load-latency samples served from local DRAM vs counted local_dram"),
             ("ldlat_remote", "remote", "l3", "G3", "mem_load_retired.l3_hit",
              "load-latency samples served from L3 (>= 30 cycles only) vs counted l3_hit"),
             ("ldlat_local", "local", "l3", "G3", "mem_load_retired.l3_hit",
              "load-latency samples served from L3 (>= 30 cycles only) vs counted l3_hit")]
    for run, pl, src, grp, col, desc in specs:
        s = S[run]
        n, nq = float(sm[run]["period"]), float(sm[run]["nq"])
        sel = s if src is None else s[s.src == src]
        idx = sel[sel.array.isin(al.RANKED_ARRAYS)]
        c_mean, c_std, e1_us = cnt(grp, pl, col)
        est = n * len(sel) / nq
        rows.append({"ef": ef, "comparison": desc, "pebs_run": run, "placement": pl, "pebs_source": src or "all",
                     "pebs_period": n, "pebs_nq": int(nq), "pebs_samples": len(sel),
                     "pebs_per_query": est, "pebs_per_query_index_only": n * len(idx) / nq,
                     "counted_event": col, "e1a_group": grp, "counted_per_query": c_mean,
                     "counted_per_query_std": c_std, "ratio_pebs_over_counted": est / c_mean if c_mean else np.nan,
                     "pebs_throttle_events": sm[run].get("throttle_events"),
                     "pebs_lost_events": sm[run].get("lost_events"),
                     "pebs_run_mean_us": run_mean[run], "e1a_mean_us": e1_us,
                     "query_sets": "PEBS: learn (training); E1a: query (evaluation)"})
    return rows


def check2(ef, pm, S, bbar, rc):
    sm = {k: al.load_json(prefix(ef, k) + ".summary.json") for k in RUNS}
    rows = []
    for how in ("pass", "sample"):
        ma, da = split_masks(S["remote_miss"], sm["remote_miss"]["nq"], how)
        mb, db = split_masks(S["ldlat_remote"], sm["ldlat_remote"]["nq"], how)
        h = [metrics_from(pm, S["remote_miss"][m1], S["ldlat_remote"][m2], bbar, sm["remote_miss"]["period"],
                          sm["ldlat_remote"]["period"]) for m1, m2 in ((ma, mb), (~ma, ~mb))]
        for k in ("M", "C_hw", "W"):
            src_run = "ldlat_remote" if k == "W" else "remote_miss"
            msk = mb if k == "W" else ma
            r = {"ef": ef, "x": f"{k} half A", "y": f"{k} half B", "kind": f"split-half ({how})",
                 "split": db if k == "W" else da, "samples_half_a": int(msk.sum()),
                 "samples_half_b": int((~msk).sum()), "pebs_run": src_run}
            r.update(cmp_row(pm, h[0][k], h[1][k]))
            r["spearman_brown_full"] = sb(r["spearman"])
            rows.append(r)
    for k in ("M", "C_hw", "W"):
        q = rc[(rc.ef == ef) & (rc.x == "H") & (rc.y == k)]
        if len(q):
            q = q.iloc[0]
            rel = [r["spearman_brown_full"] for r in rows if r["x"] == f"{k} half A" and "sample" in r["kind"]][0]
            # H comes from a deterministic trace (no sampling noise), so only X's reliability attenuates
            # rho(H, X); rho / sqrt(rel_X) estimates the rank correlation without sampling noise.
            rows.append({"ef": ef, "x": "H", "y": k, "kind": "H vs metric (rank_compare.csv, full run)",
                         "spearman": q.spearman, "overlap_top1": q.overlap_top1, "overlap_top5": q.overlap_top5,
                         "overlap_top10": q.overlap_top10, "reliability_y_full": rel,
                         "spearman_disattenuated": q.spearman / np.sqrt(rel)})
    return rows


def check3(e1, a2):
    rows = []
    a = e1[e1.run_id.str.startswith("e1a_")]
    for ef in EFS:
        r = {"ef": ef}
        for pl in ("local", "remote"):
            g2 = a[(a.ef == ef) & (a.placement == pl) & (a.group == "G2")]
            cyc = g2.cycles / g2.nq
            st = g2["cycle_activity.stalls_l3_miss"] / g2.nq
            r[f"cycles_per_q_{pl}"] = cyc.mean()
            r[f"stalled_per_q_{pl}"] = st.mean()
            r[f"nonstalled_per_q_{pl}"] = (cyc - st).mean()
            r[f"nonstalled_per_q_{pl}_std"] = (cyc - st).std()
            r[f"stall_frac_{pl}"] = (st / cyc).mean()
            g1 = a[(a.ef == ef) & (a.placement == pl) & (a.group == "G1")]
            r[f"latency_A2_over_A3_{pl}"] = g1.latency_cycles.mean()
            r[f"e1a_mean_us_{pl}"] = g2.mean_us.mean()
            b = a2[(a2.ef == ef) & (a2.placement == pl)]
            r[f"a2_mean_us_{pl}"] = b.mean_us.mean()
        r["ratio_cycles"] = r["cycles_per_q_remote"] / r["cycles_per_q_local"]
        r["ratio_stalled"] = r["stalled_per_q_remote"] / r["stalled_per_q_local"]
        r["ratio_nonstalled"] = r["nonstalled_per_q_remote"] / r["nonstalled_per_q_local"]
        r["ratio_latency_A2_over_A3"] = r["latency_A2_over_A3_remote"] / r["latency_A2_over_A3_local"]
        r["ratio_a2_mean_us"] = r["a2_mean_us_remote"] / r["a2_mean_us_local"]
        d_cyc = r["cycles_per_q_remote"] - r["cycles_per_q_local"]
        r["extra_cycles_explained_by_stalls"] = (r["stalled_per_q_remote"] - r["stalled_per_q_local"]) / d_cyc
        rows.append(r)
    return rows


def check4(ef, pm, S, man):
    sm = {k: al.load_json(prefix(ef, k) + ".summary.json") for k in RUNS}
    nq_t = float(man.get("nq_trace", PASS_Q))
    nq_p = float(sm["remote_miss"]["nq"])
    lr = pd.read_csv(prefix(ef, "ldlat_remote") + ".pages.csv")
    lr = pm[["array", "page_index"]].merge(lr, on=["array", "page_index"], how="left").fillna(0)
    rows = []
    for arr in al.RANKED_ARRAYS:
        sel = np.nonzero(pm.array.to_numpy() == arr)[0]
        H = pm.H.to_numpy(float)[sel]
        order = sel[np.lexsort((pm.page_index.to_numpy()[sel], -H))]
        n = len(order)
        cum = 0.0
        for lo, hi, name in BUCKETS:
            idx = order[int(round(lo * n)):int(round(hi * n))]
            if len(idx) == 0:
                continue
            Hs = pm.H.to_numpy(float)[idx].sum() / nq_t
            Ms = pm.M.fillna(0).to_numpy(float)[idx].sum() / nq_p
            ls = lr.iloc[idx]
            tot = ls.samples.sum()
            mb = len(idx) * al.PAGE / 2**20
            cum += mb
            r = {"ef": ef, "array": arr, "h_rank_bucket": name, "pages": len(idx), "MB": mb, "cum_MB": cum,
                 "H_per_query": Hs, "M_per_query": Ms, "misses_per_visit": Ms / Hs if Hs else np.nan,
                 "ldlat_samples": int(tot)}
            for src in ("l3", "lfb", "remote_dram", "l1", "l2"):
                r[f"ldlat_frac_{src}"] = ls[src].sum() / tot if tot else np.nan
            rows.append(r)
    return rows


def check5(ef, S, man):
    offs = np.load(os.path.join(man["trace_dir"], "offsets.npy")).astype(np.int64)
    rows = []
    for run, pl in (("ldlat_remote", "remote"), ("ldlat_local", "local")):
        s = S[run]
        lay = layout(ef, run)["arrays"]
        parts = []
        c = s[s.array == "codes"]
        base = int(lay["codes"]["base"])
        vstart = base + (c.off.to_numpy() // al.CODE_SIZE) * al.CODE_SIZE
        a = c.addr.to_numpy().astype(np.int64)
        parts.append(("codes", "hw line within vector (0-8; vector starts at base%64="
                      f"{base % LINE})", a // LINE - vstart // LINE, c))
        parts.append(("codes", "64 B chunk of vector ((addr-vector_start)//64, 0-7)",
                      (a - vstart) // LINE, c))
        # AVX2 fvec_L2sqr issues 32 B loads at vector offsets 0, 32, ..., 480; with base % 64 = 16 every
        # odd load (offset 32 + 64m) is a line split whose start address lies in line m.
        parts.append(("codes", "32 B load index within vector ((addr-vector_start)//32, 0-15)",
                      (a - vstart) // 32, c))
        nb = s[s.array == "neighbors"]
        nbase = int(lay["neighbors"]["base"])
        e = nb.off.to_numpy() // 4
        v = np.searchsorted(offs, e, side="right") - 1
        bstart = nbase + offs[v] * 4
        li = nb.addr.to_numpy().astype(np.int64) // LINE - bstart // LINE
        parts.append(("neighbors", f"hw line within node's neighbor block (level 0 = first 128 B; "
                      f"block starts at base%64={nbase % LINE})", np.minimum(li, 4), nb))
        of = s[s.array == "offsets"]
        parts.append(("offsets", "all", np.zeros(len(of), np.int64), of))
        for arr, how, idx, d in parts:
            d = d.assign(idx=idx)
            g = d.groupby("idx")
            for i, grp in g:
                tot = len(grp)
                r = {"ef": ef, "placement": pl, "array": arr, "indexing": how,
                     "index": (f">={i}" if arr == "neighbors" and i == 4 else str(i)), "samples": tot,
                     "mean_latency_cycles": grp.w.mean()}
                vc = grp.src.value_counts()
                for src in SRC:
                    r[f"frac_{src}"] = vc.get(src, 0) / tot
                rows.append(r)
    return rows


def run_checks(out=CSV):
    e1 = pd.read_csv(os.path.join(CSV, "e1_counters.csv"))
    a2 = pd.read_csv(os.path.join(CSV, "a2_baseline.csv"))
    rc = pd.read_csv(os.path.join(CSV, "rank_compare.csv"))
    r1, r2, r4, r5, repro = [], [], [], [], {}
    for ef in EFS:
        pm = universe(ef)
        pm = pm[pm.array.isin(al.RANKED_ARRAYS)].reset_index(drop=True)
        bbar, man = bbar_for(ef)
        S = {k: load_samples(ef, k) for k in RUNS}
        repro[ef] = check_reproduce(ef, pm, S, bbar)
        r1 += check1(ef, S, e1)
        r2 += check2(ef, pm, S, bbar, rc)
        r4 += check4(ef, pm, S, man)
        r5 += check5(ef, S, man)
        print(f"validate_pebs: ef {ef} done; reproduce max|diff| {repro[ef]}", flush=True)
    outs = {"pebs_vs_count": r1, "split_half": r2, "stall": check3(e1, a2), "cache_filter": r4, "lfb_lines": r5}
    for k, rows in outs.items():
        pd.DataFrame(rows).to_csv(os.path.join(out, f"validation_{k}.csv"), index=False, float_format="%.6g")
    al.write_json(os.path.join(out, "validation_reproduce.json"),
                  {str(k): v for k, v in repro.items()} | {"note": "max |recomputed - page_metrics| per metric; "
                                                           "must be 0 (or float rounding)"})
    print("validate_pebs: wrote " + ", ".join(f"validation_{k}.csv" for k in outs))
    return repro


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["extract", "check"])
    ap.add_argument("--jobs", type=int, default=9)
    a = ap.parse_args(argv)
    if a.cmd == "extract":
        jobs = [(ef, r) for ef in EFS for r in RUNS]
        with ProcessPoolExecutor(a.jobs) as ex:
            res = list(ex.map(extract_one, *zip(*jobs)))
        al.write_json(os.path.join(vdir(), "extract.json"), {"runs": res})
        bad = [r for r in res if not r["pages_match"] or r["samples_pid"] != r["summary_samples_pid"]]
        if bad:
            print(f"validate_pebs: FATAL extracted samples do not reproduce: {bad}", file=sys.stderr)
            return 3
        return 0
    run_checks()
    return 0


if __name__ == "__main__":
    sys.exit(main())
