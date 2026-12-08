#!/usr/bin/env python3
"""Analysis outputs (CSV) for one campaign. Figures: scripts/figures.py (reads CSVs only).

  analysis.py config  --campaign ID --config CID
      per-configuration outputs into results/campaigns/ID/CID/out/:
        counters.csv            core and TOR counters, all local vs all remote (+ checks)
        cost_per_miss.csv       per array: w(a), AOL_rem(a), lat_rem(a), MLP_rem(a), misses/query, additivity
        rank_agreement.csv      Spearman of every signal pair; top-k Jaccard at 1/5/10%
                                (with the rank-only C_TOR_aol = M x AOL_rem(a) when TOR data exists)
        ranking_noise.csv       C_cal and M at 1/5/10%: PEBS samples of the marginal top-k pages and the
                                split-half Jaccard of the top-k set
        misses_per_access.csv   M/H by array and H bucket
        value_per_access.csv    (M/H) x w(a) (and x AOL_rem(a)) by array and H bucket
        hub_check.csv           layer-0 in-degree of nodes on the top-1% codes pages by H and by M vs all nodes
        latency.csv             mean / median / p99 µs per policy x budget and the bounds
        headroom.csv            headroom, slowdown, paired difference vs H (mean ± se over rounds); CV of bounds
        captured_share.csv      share of total C_cal and M captured by each policy's top pages (0.1-10%)
        headroom_vs_captured.csv measured headroom vs captured C_cal share at 1/5/10% and the linear fit
        pebs_validation.csv     N x samples / query vs counted remote_dram / query; throttling; split-half
        trace_validation.csv    traced vector reads vs ndis + nq; traced expansions vs nhops
  analysis.py summary --campaign ID
      concatenates every configuration's outputs into results/campaigns/ID/csv/<name>.csv
      (column `config`), adds configs.csv, chase.csv (pointer chase), ablation_skew.csv and
      ablation_recall.csv, and writes results/SUMMARY.md.
  analysis.py noise --campaign ID --config CID
      writes only out/ranking_noise.csv (backfill for configurations analysed before it existed);
      run `analysis.py summary` afterwards to refresh csv/ranking_noise.csv.
"""
import argparse
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402
import workloads as wl  # noqa: E402

REPO = wl.REPO
RES = os.path.join(REPO, "results")
SIGNALS = ("H", "C_proxy", "M", "C_cal", "C_TOR", "C_core")
BUDGETS = (1, 5, 10)
BUCKETS = ((0.0, 0.001, "top 0.1%"), (0.001, 0.01, "top 1%"), (0.01, 0.10, "top 10%"), (0.10, 1.0, "rest"))
A1 = "offcore_requests_outstanding.cycles_with_demand_data_rd"
A2 = "offcore_requests_outstanding.demand_data_rd"
A3 = "offcore_requests.demand_data_rd"


# --------------------------------------------------------------- pure functions (tested in T10)
def h_bucket(df):
    """Bucket per row by within-array H rank (desc; ties by page index): top 0.1%, top 1%, top 10%, rest
    (each bucket excludes the ones above it)."""
    out = np.empty(len(df), dtype=object)
    for a in al.RANKED_ARRAYS:
        sel = np.nonzero(df.array.to_numpy() == a)[0]
        if len(sel) == 0:
            continue
        order = sel[np.lexsort((df.page_index.to_numpy()[sel], -df.H.to_numpy(float)[sel]))]
        n = len(order)
        for lo, hi, name in BUCKETS:
            out[order[int(round(lo * n)):int(round(hi * n))]] = name
    return out


def misses_per_access(df, nq_trace, w=None, aol=None):
    """Per (array, bucket): M per query / H per query; value = that x w(a) (and x AOL_rem(a))."""
    d = df.assign(bucket=h_bucket(df))
    rows = []
    for (a, b), g in d.groupby(["array", "bucket"], sort=False):
        h = g.H.sum() / nq_trace
        m = g.M.sum()
        r = m / h if h > 0 else float("nan")
        row = {"array": a, "bucket": b, "pages": len(g), "H_per_query": h, "M_per_query": m, "misses_per_access": r}
        if w is not None:
            row["value_per_access_us"] = r * w[a]
        if aol is not None:
            row["value_per_access_aol"] = r * aol[a]
        rows.append(row)
    order = {n: i for i, (_, _, n) in enumerate(BUCKETS)}
    out = pd.DataFrame(rows)
    return out.sort_values(["array", "bucket"], key=lambda s: s.map(order) if s.name == "bucket" else s.map(
        al.ARRAY_ORDER)).reset_index(drop=True)


def rank_agreement(df, signals, fracs=(0.01, 0.05, 0.10)):
    rows = []
    arr, pg = df.array.to_numpy(), df.page_index.to_numpy()
    for i, x in enumerate(signals):
        for y in signals[i + 1:]:
            row = {"signal_a": x, "signal_b": y, "spearman": al.spearman(df[x], df[y])}
            for f in fracs:
                n = max(1, int(round(f * len(df))))
                ta, tb = set(al.top_n(df[x], arr, pg, n).tolist()), set(al.top_n(df[y], arr, pg, n).tolist())
                row[f"jaccard_top{int(round(f * 100))}"] = len(ta & tb) / len(ta | tb)
            rows.append(row)
    return pd.DataFrame(rows)


def captured_share(df, signals, metrics=("C_cal", "M"), fracs=None):
    fracs = np.geomspace(0.001, 0.10, 20) if fracs is None else fracs
    arr, pg = df.array.to_numpy(), df.page_index.to_numpy()
    rows = []
    for s in signals:
        order = al.rank_order(df[s].to_numpy(float), arr, pg)
        for m in metrics:
            if m not in df or df[m].isna().all():
                continue
            v = df[m].to_numpy(float)
            cs = np.cumsum(v[order]) / v.sum()
            for f in fracs:
                n = max(1, int(round(f * len(df))))
                rows.append({"policy": s, "metric": m, "budget_pct": 100 * f, "captured": float(cs[n - 1])})
    return pd.DataFrame(rows)


def headroom_stats(runs):
    """runs: rows (round, policy, budget_pct, mean_us, p50_us, p99_us) incl. local/remote bounds.
    Returns (latency table, headroom table, bounds CV)."""
    runs = runs.copy()
    runs["budget_pct"] = runs["budget_pct"].fillna(-1).astype(int)
    lat = (runs.groupby(["policy", "budget_pct"])
           .agg(rounds=("mean_us", "size"), mean_us=("mean_us", "mean"), mean_se_us=("mean_us", "sem"),
                median_us=("p50_us", "mean"), p99_us=("p99_us", "mean")).reset_index())
    b = runs[runs.policy.isin(["local", "remote"])].pivot_table(index="round", columns="policy", values="mean_us")
    cv = {p: float(b[p].std(ddof=1) / b[p].mean()) if len(b) > 1 else float("nan") for p in ("local", "remote")}
    pol = runs[~runs.policy.isin(["local", "remote"])].merge(b.reset_index(), on="round")
    gap = pol.remote - pol.local
    pol["headroom"] = (pol.remote - pol.mean_us) / gap
    pol["slowdown"] = pol.mean_us / pol.local - 1
    h = pol[pol.policy == "H"][["round", "budget_pct", "headroom"]].rename(columns={"headroom": "headroom_H"})
    pol = pol.merge(h, on=["round", "budget_pct"], how="left")
    pol["diff_vs_H"] = pol.headroom - pol.headroom_H
    hd = (pol.groupby(["policy", "budget_pct"])
          .agg(rounds=("headroom", "size"), headroom=("headroom", "mean"), headroom_se=("headroom", "sem"),
               slowdown=("slowdown", "mean"), slowdown_se=("slowdown", "sem"),
               diff_vs_H=("diff_vs_H", "mean"), diff_vs_H_se=("diff_vs_H", "sem")).reset_index())
    return lat, hd, cv


def linear_fit(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 2 or np.all(x == x[0]):
        return float("nan"), float("nan"), float("nan")
    k, c = np.polyfit(x, y, 1)
    ss = ((y - (k * x + c)) ** 2).sum()
    st = ((y - y.mean()) ** 2).sum()
    return float(k), float(c), float(1 - ss / st) if st > 0 else float("nan")


def halves(samples, seed=0):
    """Split each page's samples into two random halves (binomial thinning, p = 0.5)."""
    s = np.asarray(samples, dtype=np.int64)
    a = np.random.default_rng(seed).binomial(s, 0.5)
    return a, s - a


def split_half(samples, seed=0):
    """Spearman of the two halves (halves()) and the Spearman-Brown corrected reliability 2r / (1 + r)."""
    a, b = halves(samples, seed)
    r = al.spearman(a, b)
    return r, 2 * r / (1 + r) if r == r else float("nan")


MARGIN = 0.10  # marginal pages: the last max(1, round(MARGIN * k)) pages of a top-k set


def ranking_noise(df, signals=("C_cal", "M"), fracs=(0.01, 0.05, 0.10), seed=0):
    """Ranking-noise diagnostic for sample-based signals, per signal and cutoff k = round(frac x pages):
    PEBS samples of the marginal pages (the last pages of the signal's top-k, and the k-th page), and the
    split-half Jaccard of the top-k when the signal is recomputed from each half of the samples (the
    halves of split_half). Each signal must be a per-array multiple of the samples (M, C_cal, C_TOR)."""
    s = df.samples.fillna(0).to_numpy(np.int64)
    a, b = halves(s, seed)
    arr, pg = df.array.to_numpy(), df.page_index.to_numpy()
    rows = []
    for sig in signals:
        if sig not in df or df[sig].isna().all():
            continue
        v = df[sig].fillna(0).to_numpy(float)
        tot = pd.DataFrame({"a": arr, "v": v, "s": s}).groupby("a")[["v", "s"]].sum()
        fac = pd.Series(arr).map((tot.v / tot.s.where(tot.s > 0)).fillna(0)).to_numpy(float)
        dev = np.abs(v - s * fac) / np.maximum(np.abs(v), 1e-300)
        if np.any(dev[s > 0] > 1e-4) or np.any(v[s == 0] != 0):
            raise al.AnalysisError(f"ranking_noise: {sig} is not a per-array multiple of the PEBS samples")
        order, oa, ob = (al.rank_order(x, arr, pg) for x in (v, a * fac, b * fac))
        for fr in fracs:
            n = max(1, int(round(fr * len(df))))
            m = max(1, int(round(MARGIN * n)))
            marg = s[order[n - m:n]]
            ta, tb = set(oa[:n].tolist()), set(ob[:n].tolist())
            rows.append({"signal": sig, "budget_pct": int(round(100 * fr)), "k": n,
                         "topk_samples_median": float(np.median(s[order[:n]])), "kth_samples": int(s[order[n - 1]]),
                         "marginal_pages": m, "marginal_samples_min": int(marg.min()),
                         "marginal_samples_median": float(np.median(marg)), "marginal_samples_mean": float(marg.mean()),
                         "split_half_jaccard": len(ta & tb) / len(ta | tb)})
    return pd.DataFrame(rows)


def hub_check(df, indeg, lay):
    """Mean / median layer-0 in-degree of nodes whose codes vector starts on the top-1% codes pages
    by H and by M, vs all nodes."""
    codes = df[df.array == "codes"]
    npg = al.page_of(np.arange(len(indeg), dtype=np.int64) * al.code_size(lay),
                     int(lay["arrays"]["codes"]["base_mod_page"]))
    rows = [{"set": "all nodes", "nodes": len(indeg), "indeg_mean": float(indeg.mean()),
             "indeg_median": float(np.median(indeg))}]
    for s in ("H", "M"):
        if s not in codes or codes[s].isna().all():
            continue
        n = max(1, int(round(0.01 * len(codes))))
        top = codes.page_index.to_numpy()[al.top_n(codes[s].to_numpy(float), codes.array.to_numpy(),
                                                   codes.page_index.to_numpy(), n)]
        sel = indeg[np.isin(npg, top)]
        rows.append({"set": f"top 1% codes pages by {s}", "nodes": int(len(sel)),
                     "indeg_mean": float(sel.mean()) if len(sel) else float("nan"),
                     "indeg_median": float(np.median(sel)) if len(sel) else float("nan")})
    return pd.DataFrame(rows)


def counter_table(cnt, tor=None):
    """All-local vs all-remote: stall share, latency (A2/A3), MLP (A2/A1), AOL (A1/A3) from the core
    groups, non-stalled cycles, and the remote/local ratios; TOR lat/MLP/AOL per tier when present."""
    cnt = cnt.copy()
    cnt["label"] = cnt.run_id.str.extract(r"_r\d+_(only_[a-z]+_remote|local|remote)_CORE_[AB]$")[0]
    rows = []
    for lab in ("local", "remote", "only_codes_remote", "only_neighbors_remote", "only_offsets_remote"):
        a = cnt[(cnt.label == lab) & (cnt.group == "CORE_A")]
        b = cnt[(cnt.label == lab) & (cnt.group == "CORE_B")]
        if a.empty and b.empty:
            continue
        nq = a.nq.mean() if not a.empty else b.nq.mean()
        r = {"placement": lab, "rounds": int(max(len(a), len(b))), "cycles_per_query": a.cycles.mean() / nq}
        if not a.empty:
            st = a["cycle_activity.stalls_l3_miss"].mean()
            r.update({"stall_share": st / a.cycles.mean(), "stall_cycles_per_query": st / nq,
                      "nonstall_cycles_per_query": (a.cycles.mean() - st) / nq,
                      "remote_dram_per_query": a["mem_load_l3_miss_retired.remote_dram"].mean() / nq,
                      "local_dram_per_query": a["mem_load_l3_miss_retired.local_dram"].mean() / nq})
        if not b.empty:
            r.update({"latency_cycles": b[A2].mean() / b[A3].mean(), "mlp": b[A2].mean() / b[A1].mean(),
                      "aol_cycles": b[A1].mean() / b[A3].mean()})
        if tor is not None and not tor.empty:
            for t in ("rem", "loc"):
                x = tor[(tor.label == lab) & (tor["filter"] == t)]
                if not x.empty:
                    r.update({f"tor_{t}_lat": x.lat.mean(), f"tor_{t}_mlp": x.mlp.mean(),
                              f"tor_{t}_aol": x.aol.mean(), f"tor_{t}_lat_ns": x.lat_ns.mean()})
        rows.append(r)
    out = pd.DataFrame(rows)
    if {"local", "remote"} <= set(out.placement):
        L, R = out.set_index("placement").loc["local"], out.set_index("placement").loc["remote"]
        ratio = {"placement": "remote/local"}
        for c in ("stall_cycles_per_query", "nonstall_cycles_per_query", "latency_cycles", "mlp", "aol_cycles",
                  "cycles_per_query"):
            if c in out:
                ratio[c] = R[c] / L[c]
        out = pd.concat([out, pd.DataFrame([ratio])], ignore_index=True)
    return out


# --------------------------------------------------------------- per configuration
def load_signals(C):
    p = os.path.join(C, "signals.csv.gz")
    return pd.read_csv(p), al.load_json(os.path.join(C, "signals.manifest.json"))


def config_outputs(campaign, cid):
    C = wl.config_dir(campaign, cid, RES)
    O = os.path.join(C, "out")
    os.makedirs(O, exist_ok=True)
    w = wl.configs()
    c = next(x for x in w if x["id"] == cid)
    lay_dir = os.path.join(os.environ.get("TRACE_DIR", os.path.join(wl.DATA_ROOT, "traces")), cid)
    df, man = load_signals(C)
    sig = [s for s in SIGNALS if s in df and df[s].notna().any()]
    nq_trace = float(man["nq_trace"])
    cal = man.get("calibration") or {}
    w_a = {a: cal["w"][a]["w_us_per_miss"] for a in al.RANKED_ARRAYS} if cal else None
    tor_a = al.load_json(os.path.join(C, "tor_arrays.json")) if os.path.exists(os.path.join(C, "tor_arrays.json")) else None
    aol = ({a: tor_a["arrays"][a]["aol_rem"] for a in al.RANKED_ARRAYS}
           if tor_a and tor_a.get("variant") != "none" and tor_a.get("arrays") else None)
    written = []

    def put(name, d):
        d.insert(0, "config", cid)
        d.to_csv(os.path.join(O, name), index=False, float_format="%.6g")
        written.append(name)

    # 3 counters
    if os.path.exists(os.path.join(C, "counters.csv")):
        tor = pd.read_csv(os.path.join(C, "tor.csv")) if os.path.exists(os.path.join(C, "tor.csv")) else None
        put("counters.csv", counter_table(pd.read_csv(os.path.join(C, "counters.csv")), tor))
    # 4 cost per miss
    if cal:
        rows = []
        for a in al.RANKED_ARRAYS:
            r = {"array": a, "w_us_per_miss": cal["w"][a]["w_us_per_miss"], "w_se": cal["w"][a]["w_se_us_per_miss"],
                 "remote_misses_per_query": man["misses_per_query"][a], "saving_us": cal["w"][a]["saving_us"],
                 "additivity_ratio": cal["additivity_ratio"], "T_remote_us": cal["T_remote_us"],
                 "T_local_us": cal["T_local_us"]}
            if tor_a and a in tor_a.get("arrays", {}):
                r.update({"aol_rem_cycles": tor_a["arrays"][a]["aol_rem"], "lat_rem_cycles": tor_a["arrays"][a]["lat_rem"],
                          "mlp_rem": tor_a["arrays"][a]["mlp_rem"], "c_tor_variant": tor_a["variant"]})
            rows.append(r)
        put("cost_per_miss.csv", pd.DataFrame(rows))
    # 4b core-cycle cost per miss w_core(a) (scripts/core.py add; final run only)
    if os.path.exists(os.path.join(C, "w_core.csv")):
        put("w_core.csv", pd.read_csv(os.path.join(C, "w_core.csv")).drop(columns="config", errors="ignore"))
    # 5 rank agreement. C_TOR_aol = M x AOL_rem(a) is a rank-only variant (never placed), next to the
    # placed C_TOR (latency only: M x lat_rem(a)), whenever the per-array TOR values exist.
    sig_rank = list(sig)
    if tor_a and all(a in tor_a.get("arrays", {}) for a in al.RANKED_ARRAYS) and "M" in df:
        aol_a = {a: tor_a["arrays"][a]["aol_rem"] for a in al.RANKED_ARRAYS}
        df = df.assign(C_TOR_aol=df["M"] * df["array"].map(aol_a))
        sig_rank.append("C_TOR_aol")
    put("rank_agreement.csv", rank_agreement(df, sig_rank))
    # 5b ranking noise: marginal-page samples and split-half top-k Jaccard for C_cal and M
    if "samples" in df and any(s in sig for s in ("C_cal", "M")):
        put("ranking_noise.csv", ranking_noise(df, [s for s in ("C_cal", "M") if s in sig]))
    # 6, 7 misses / value per access
    if "M" in sig:
        mpa = misses_per_access(df, nq_trace, w_a, aol)
        put("misses_per_access.csv", mpa[[x for x in mpa.columns if not x.startswith("value")]].copy())
        if w_a:
            put("value_per_access.csv", mpa.copy())
    # 8 hub check
    gd = os.path.join(wl.DATA_ROOT, "prep", f"graph_{c['workload']}", "indegree0.npy")
    if os.path.exists(gd) and os.path.exists(os.path.join(lay_dir, "layout.json")):
        put("hub_check.csv", hub_check(df, np.load(gd), al.load_layout(os.path.join(lay_dir, "layout.json"))))
    # 9, 10 latency and headroom
    pr = os.path.join(C, "placement_runs.csv")
    hd = None
    if os.path.exists(pr):
        runs = pd.read_csv(pr)
        lat, hd, cv = headroom_stats(runs)
        put("latency.csv", lat)
        hd["cv_local"], hd["cv_remote"] = cv["local"], cv["remote"]
        hd["cv_ok"] = max(cv.values()) < 0.03
        put("headroom.csv", hd.copy())
    # 11 captured share; headroom vs captured C_cal share
    cs = captured_share(df, sig)
    put("captured_share.csv", cs.copy())
    if hd is not None and "C_cal" in sig:
        at = captured_share(df, sig, ("C_cal",), [b / 100 for b in BUDGETS])
        at["budget_pct"] = at.budget_pct.round().astype(int)
        j = hd.merge(at[["policy", "budget_pct", "captured"]], on=["policy", "budget_pct"])
        k, c0, r2 = linear_fit(j.captured, j.headroom)
        j["fit_slope"], j["fit_intercept"], j["fit_r2"] = k, c0, r2
        put("headroom_vs_captured.csv", j[["policy", "budget_pct", "captured", "headroom", "headroom_se", "fit_slope",
                                           "fit_intercept", "fit_r2"]].copy())
    # 13 PEBS validation
    ps = os.path.join(C, "pebs_summary.json")
    if os.path.exists(ps):
        s = al.load_json(ps)
        r, sb = split_half(df.samples.fillna(0).to_numpy())
        row = {"period": s.get("period"), "nq": s.get("nq"), "samples_ranked": float(df.samples.sum()),
               "sampled_misses_per_query": float(df.M.sum()), "throttle_events": s.get("throttle_events"),
               "lost_events": s.get("lost_events"), "lost_samples": s.get("lost_samples"),
               "split_half_spearman": r, "spearman_brown": sb}
        cpath = os.path.join(C, "counters.csv")
        if os.path.exists(cpath):
            cn = pd.read_csv(cpath)
            rem = cn[cn.run_id.str.contains(r"_remote_CORE_A$") & ~cn.run_id.str.contains("only_")]
            if not rem.empty:
                row["counted_remote_dram_per_query"] = float((rem["mem_load_l3_miss_retired.remote_dram"] / rem.nq).mean())
                row["sampled_over_counted"] = row["sampled_misses_per_query"] / row["counted_remote_dram_per_query"]
        put("pebs_validation.csv", pd.DataFrame([row]))
    # 14 trace validation
    tm = os.path.join(lay_dir, "manifest.json")
    if os.path.exists(tm):
        t = al.load_json(tm)
        st, nq = t.get("stats", {}), t.get("nq")
        put("trace_validation.csv", pd.DataFrame([{
            "nq": nq, "traced_vec_reads": st.get("traced_vec_reads"), "ndis_plus_nq": st.get("hnsw_ndis", 0) + (nq or 0),
            "vec_ok": st.get("traced_vec_reads") == st.get("hnsw_ndis", 0) + (nq or 0),
            "traced_expansions": st.get("traced_expansions"), "nhops": st.get("hnsw_nhops"),
            "exp_ok": st.get("traced_expansions") == st.get("hnsw_nhops")}]))
    print(f"analysis {campaign}/{cid}: {', '.join(written)}")
    return written


def noise_outputs(campaign, cid):
    """Backfill: write only out/ranking_noise.csv for a configuration whose analysis already ran
    (same signals and halves as config_outputs; no other output is touched)."""
    C = wl.config_dir(campaign, cid, RES)
    df, _ = load_signals(C)
    sig = [s for s in ("C_cal", "M") if s in df and df[s].notna().any()]
    d = ranking_noise(df, sig)
    d.insert(0, "config", cid)
    os.makedirs(os.path.join(C, "out"), exist_ok=True)
    d.to_csv(os.path.join(C, "out", "ranking_noise.csv"), index=False, float_format="%.6g")
    print(f"analysis noise {campaign}/{cid}: ranking_noise.csv")


# --------------------------------------------------------------- campaign summary
def summary(campaign):
    base = wl.campaign_dir(campaign, RES)
    out = os.path.join(base, "csv")
    os.makedirs(out, exist_ok=True)
    cfg_out = os.path.join(wl.config_dir(campaign, "*", RES), "out")  # every configuration's out/
    names = sorted({os.path.basename(p) for p in glob.glob(os.path.join(cfg_out, "*.csv"))})
    tables = {}
    for n in names:
        parts = [pd.read_csv(p) for p in sorted(glob.glob(os.path.join(cfg_out, n)))]
        tables[n] = pd.concat(parts, ignore_index=True)
        tables[n].to_csv(os.path.join(out, n), index=False, float_format="%.6g")
    cfg_csv = next((p for p in (os.path.join(base, "configs.csv"), os.path.join(RES, "configs.csv"))
                    if os.path.exists(p)), None)
    if cfg_csv:
        tables["configs.csv"] = pd.read_csv(cfg_csv)
        tables["configs.csv"].to_csv(os.path.join(out, "configs.csv"), index=False)
    g5p = os.path.join(base, "G5.json")
    if os.path.exists(g5p):
        g = al.load_json(g5p)
        if "chase_remote" in g:
            ch = pd.DataFrame([{"local_ns": g["chase_local"]["chase_ns"], "remote_ns": g["chase_remote"]["chase_ns"],
                                "ratio": g["chase_remote"]["chase_ns"] / g["chase_local"]["chase_ns"],
                                "g5_outcome": g["outcome"]}])
            ch.to_csv(os.path.join(out, "chase.csv"), index=False)
            tables["chase.csv"] = ch
    if "headroom.csv" in tables:
        hd = tables["headroom.csv"]
        cfg = {c["id"]: c for c in wl.configs()}
        hd = hd.assign(workload=hd.config.map(lambda x: cfg[x]["workload"]), target=hd.config.map(lambda x: cfg[x]["target"]))
        sk = hd[hd.target == 0.9][hd.workload.isin(["sift", "zipf06", "zipf08", "zipf099"])].copy()
        sk["zipf_s"] = sk.workload.map({"sift": 0.0, "zipf06": 0.6, "zipf08": 0.8, "zipf099": 0.99})
        sk[["zipf_s", "config", "policy", "budget_pct", "headroom", "headroom_se", "diff_vs_H", "diff_vs_H_se"]].to_csv(
            os.path.join(out, "ablation_skew.csv"), index=False, float_format="%.6g")
        rc = hd[hd.workload == "sift"]
        rc[["target", "config", "policy", "budget_pct", "headroom", "headroom_se", "diff_vs_H", "diff_vs_H_se"]].to_csv(
            os.path.join(out, "ablation_recall.csv"), index=False, float_format="%.6g")
    write_summary(campaign, out)
    return 0


def fmt(x, p=3):
    return "n/a" if x is None or (isinstance(x, float) and x != x) else f"{x:.{p}g}"


def write_summary(campaign, out):
    def t(n):
        p = os.path.join(out, n)
        return pd.read_csv(p) if os.path.exists(p) else None
    L = [f"# Summary (campaign {campaign})", "",
         "Generated by `scripts/analysis.py summary` after each workload; CSVs in "
         f"`{os.path.relpath(out, REPO)}/`, documented in docs/OUTPUTS.md.", ""]
    cf = t("configs.csv")
    if cf is not None:
        L += ["**1. Operating points.** " + "; ".join(
            f"{r.config}: ef {r.ef} (train recall {r.train_recall:.3f}, eval {r.eval_recall:.3f})" for r in cf.itertuples()), ""]
    ch = t("chase.csv")
    if ch is not None:
        r = ch.iloc[0]
        L += [f"**2. Pointer chase.** local {r.local_ns:.1f} ns, remote {r.remote_ns:.1f} ns, ratio {r.ratio:.2f}; "
              f"G5 outcome: {r.g5_outcome}.", ""]
    cn = t("counters.csv")
    if cn is not None:
        rr = cn[cn.placement == "remote/local"]
        L += ["**3. Counters (remote/local ratios).** " + "; ".join(
            f"{r.config}: stall cycles x{fmt(r.stall_cycles_per_query)}, non-stalled cycles x{fmt(r.nonstall_cycles_per_query)}, "
            f"latency x{fmt(r.latency_cycles)}, MLP x{fmt(r.mlp)}" for r in rr.itertuples()), ""]
    cm = t("cost_per_miss.csv")
    if cm is not None:
        L += ["**4. Cost per miss.** " + "; ".join(
            f"{c}: " + ", ".join(f"{r.array} {fmt(r.w_us_per_miss)} µs" for r in g.itertuples())
            + f" (additivity {fmt(g.additivity_ratio.iloc[0])})" for c, g in cm.groupby("config")), ""]
    wc = t("w_core.csv")
    if wc is not None:
        L += ["**4b. Cost per miss by array: timing w and core-cycle w_core.** " + "; ".join(
            f"{c}: " + ", ".join(f"{r.array} w {1000 * r.w_us:.1f} ns = {r.w_cycles:.0f} cyc, w_core {r.w_core:.0f} cyc"
                                 for r in g.itertuples()) for c, g in wc.groupby("config")), ""]
    ra = t("rank_agreement.csv")
    if ra is not None:
        L += ["**5. Rank agreement (Spearman).** " + "; ".join(
            f"{c}: " + ", ".join(f"{r.signal_a}-{r.signal_b} {fmt(r.spearman, 2)}" for r in g.itertuples())
            for c, g in ra.groupby("config")), ""]
    for n, label, col in (("misses_per_access.csv", "6. Misses per access", "misses_per_access"),
                          ("value_per_access.csv", "7. Value per access (µs)", "value_per_access_us")):
        x = t(n)
        if x is not None:
            L += [f"**{label}, codes by H bucket.** " + "; ".join(
                f"{c}: " + ", ".join(f"{r.bucket} {fmt(getattr(r, col))}" for r in g[g.array == 'codes'].itertuples())
                for c, g in x.groupby("config")), ""]
    hb = t("hub_check.csv")
    if hb is not None:
        L += ["**8. Hub check (mean layer-0 in-degree).** " + "; ".join(
            f"{c}: " + ", ".join(f"{r.set} {fmt(r.indeg_mean)}" for r in g.itertuples()) for c, g in hb.groupby("config")), ""]
    lt = t("latency.csv")
    if lt is not None:
        L += ["**9. Bounds (mean µs).** " + "; ".join(
            f"{c}: local {fmt(g[g.policy == 'local'].mean_us.mean(), 4)}, remote {fmt(g[g.policy == 'remote'].mean_us.mean(), 4)}"
            for c, g in lt.groupby("config")), ""]
    hd = t("headroom.csv")
    if hd is not None:
        L += ["**10. Headroom (%) at 1/5/10% budget.** " + "; ".join(
            f"{c}: " + ", ".join(
                f"{p} " + "/".join(fmt(100 * v, 3) for v in gp.sort_values('budget_pct').headroom)
                for p, gp in g.groupby("policy")) + ("" if g.cv_ok.all() else " (bounds CV ≥ 3%)")
            for c, g in hd.groupby("config")), ""]
    hv = t("headroom_vs_captured.csv")
    if hv is not None:
        L += ["**11. Headroom vs captured C_cal share (R²).** " + "; ".join(
            f"{c}: {fmt(g.fit_r2.iloc[0])}" for c, g in hv.groupby("config")), ""]
    for n, label in (("ablation_skew.csv", "12a. Skew ablation"), ("ablation_recall.csv", "12b. Recall ablation")):
        x = t(n)
        if x is not None and not x.empty:
            key = "zipf_s" if "zipf_s" in x else "target"
            L += [f"**{label} (difference vs H at 1%, points).** " + "; ".join(
                f"{key} {k}: " + ", ".join(f"{r.policy} {fmt(100 * r.diff_vs_H, 2)}"
                                          for r in g[(g.budget_pct == 1) & (g.policy != 'H')].itertuples())
                for k, g in x.groupby(key)), ""]
    pv = t("pebs_validation.csv")
    if pv is not None:
        L += ["**13. PEBS validation.** " + "; ".join(
            f"{r.config}: sampled/counted {fmt(getattr(r, 'sampled_over_counted', float('nan')))}, throttle "
            f"{r.throttle_events}, split-half {fmt(r.split_half_spearman)} (Spearman-Brown {fmt(r.spearman_brown)})"
            for r in pv.itertuples()), ""]
    tv = t("trace_validation.csv")
    if tv is not None:
        L += ["**14. Trace validation.** " + "; ".join(
            f"{r.config}: vector reads = ndis + nq {bool(r.vec_ok)}, expansions = nhops {bool(r.exp_ok)}"
            for r in tv.itertuples()), ""]
    text = "\n".join(L) + "\n"
    with open(os.path.join(os.path.dirname(out), "SUMMARY.md"), "w") as f:
        f.write(text)
    if campaign != "smoke":  # smoke outputs are not results
        with open(os.path.join(RES, "SUMMARY.md"), "w") as f:
            f.write(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["config", "summary", "noise"])
    ap.add_argument("--campaign", default="c1")
    ap.add_argument("--config")
    a = ap.parse_args(argv)
    if a.cmd == "noise":
        noise_outputs(a.campaign, a.config)
        return 0
    if a.cmd == "config":
        config_outputs(a.campaign, a.config)
        summary(a.campaign)
        return 0
    return summary(a.campaign)


if __name__ == "__main__":
    sys.exit(main())
