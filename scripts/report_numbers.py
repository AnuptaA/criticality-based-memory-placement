#!/usr/bin/env python3
"""Compile key numbers from existing outputs only (no measurement).

Default: the final run, results/final/csv/*_by_campaign.csv (written by scripts/aggregate.py; the
`campaign` column is the repetition) and each repetition's signals.csv.gz -> results/final/report_numbers.md.
Repetitions: SIFT main and GIST main rep1-rep4, every other configuration rep1-rep3. All six metrics
(H, C_proxy, M, C_cal, C_TOR, C_core) are treated the same way.
--legacy: the earlier campaigns, results/csv/ and results/campaigns/ -> results/report_numbers.md
(SIFT main and GIST main c1-c4, every other configuration c1-c3; five metrics, plus results/campaigns/pooled/).

Sections that need raw data under $DATA_ROOT (FAISS build stamps, traces, Zipf parameters) say so and are
left out when it is not there.

Usage: report_numbers.py [--legacy] [--out PATH]
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis as an  # noqa: E402
import analysis_lib as al  # noqa: E402
import workloads as wl  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RES = os.path.join(REPO, "results")
LEGACY = False  # set by main(); False = the final run under results/final/
CSV = os.path.join(RES, "final", "csv")
DATA_ROOT = os.environ.get("DATA_ROOT", "/mydata")
MAIN = ("sift_r90", "gist_r90")
CONFIGS = ("sift_r90", "gist_r90", "sift_r80", "sift_r95", "zipf06_r90", "zipf08_r90", "zipf099_r90")
NAMES = {"sift_r90": "SIFT main (recall 0.90)", "gist_r90": "GIST main (recall 0.90)",
         "sift_r80": "SIFT recall 0.80", "sift_r95": "SIFT recall 0.95", "zipf06_r90": "SIFT-Zipf s=0.6",
         "zipf08_r90": "SIFT-Zipf s=0.8", "zipf099_r90": "SIFT-Zipf s=0.99"}
POLICIES = ("H", "C_proxy", "M", "C_cal", "C_TOR", "C_core")
ARRAYS = al.RANKED_ARRAYS
BUCKETS = [b[2] for b in an.BUCKETS]
BUCKET_LABEL = {"top 0.1%": "top 0.1%", "top 1%": "0.1-1%", "top 10%": "1-10%", "rest": "rest"}
PAGE = 4096
MB = 1e6


def camps(cfg):
    if LEGACY:
        return ["c1", "c2", "c3", "c4"] if cfg in MAIN else ["c1", "c2", "c3"]
    return ["rep1", "rep2", "rep3", "rep4"] if cfg in MAIN else ["rep1", "rep2", "rep3"]


def cs(cfg):
    if LEGACY:
        return "c1-c4" if cfg in MAIN else "c1-c3"
    return "rep1-rep4" if cfg in MAIN else "rep1-rep3"


def signals_path(campaign, cfg):
    return os.path.join(wl.config_dir(campaign, cfg, RES), "signals.csv.gz")


def to_final(line):
    """Campaign wording of the legacy report -> repetition wording of the final run."""
    for a_, b_ in (("c1-c4", "rep1-rep4"), ("c1-c3", "rep1-rep3"), ("Campaigns", "Repetitions"),
                   ("campaigns", "repetitions"), ("campaign", "repetition"),
                   ("Period c1 / c2 / c3 / c4", "Period rep1 / rep2 / rep3 / rep4")):
        line = line.replace(a_, b_)
    return line


def by(name):
    return pd.read_csv(os.path.join(CSV, f"{name}_by_campaign.csv"))


def sel(df, cfg, **kw):
    d = df[(df.config == cfg) & df.campaign.isin(camps(cfg))]
    for k, v in kw.items():
        d = d[d[k] == v]
    return d


def ms(x):
    """mean and SE across campaigns."""
    x = pd.Series(x, dtype=float).dropna()
    se = x.std(ddof=1) / np.sqrt(len(x)) if len(x) > 1 else float("nan")
    return float(x.mean()), float(se), len(x)


def f(x, p=3):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "n/a"
    return f"{x:.{p}f}"


def pm(x, p=3):
    m, s, _ = ms(x)
    return f"{f(m, p)} ± {f(s, p)}"


def table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out + [""]


def headroom_cell(g):
    """g: one policy/budget's per-campaign headroom rows. Mean headroom (%), paired difference vs H with
    SE = max(across-campaign SE, pooled within-round SE sqrt(sum se_c^2)/n), flag |d| > 2 SE."""
    n = len(g)
    h = 100 * g.headroom.mean()
    d = 100 * g.diff_vs_H.mean()
    se_across = 100 * g.diff_vs_H.std(ddof=1) / np.sqrt(n) if n > 1 else 0.0
    se_within = 100 * np.sqrt((g.diff_vs_H_se ** 2).sum()) / n
    se = max(se_across, se_within)
    return h, d, se, abs(d) > 2 * se


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--legacy", action="store_true", help="earlier campaigns (results/csv, results/campaigns)")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    global LEGACY, CSV, POLICIES
    LEGACY = a.legacy
    if LEGACY:
        CSV = os.path.join(RES, "csv")
        POLICIES = tuple(p for p in POLICIES if p != "C_core")
    out = a.out or os.path.join(RES, "report_numbers.md" if LEGACY else os.path.join("final", "report_numbers.md"))
    L = ["# Key numbers", "",
         "Compiled by `scripts/report_numbers.py` from existing outputs; no new measurements. Campaign sets: "
         "SIFT main and GIST main use c1-c4 (4 campaigns), every other configuration c1-c3 (3 campaigns); "
         "each section names its source. \"mean ± SE\" is the mean over campaigns and the standard error "
         "across campaigns (SD / sqrt(n)) unless stated otherwise. Times and latencies are means of the "
         "per-campaign values." if LEGACY else
         "Compiled by `scripts/report_numbers.py` from the final run (results/final/); no new measurements. "
         "Repetitions (full repeats of the campaign): SIFT main and GIST main rep1-rep4 (4), every other configuration "
         "rep1-rep3 (3). \"mean ± SE\" is the mean over repetitions and the standard error across repetitions "
         "(SD / sqrt(n)) unless stated otherwise. Times and latencies are means of the per-repetition values.", ""]

    # 1 setup ------------------------------------------------------------------------------------
    L += ["## 1. Setup", ""]
    commit = open(os.path.join(REPO, "tools", "FAISS_COMMIT.txt")).read().strip()
    stamp_paths = {fl: os.path.join(DATA_ROOT, "faiss", f"install-{fl}", "stamp.json") for fl in ("clean", "trace")}
    if LEGACY or all(os.path.exists(p_) for p_ in stamp_paths.values()):
        stamps = {fl: json.load(open(p_)) for fl, p_ in stamp_paths.items()}
        assert all(s["commit"] == commit for s in stamps.values()), "FAISS build stamps disagree with FAISS_COMMIT.txt"
        L += [f"- FAISS commit: `{commit}` (tools/FAISS_COMMIT.txt; both builds, clean and trace, are stamped with it; "
              f"opt level {stamps['clean']['opt_level']}).", ""]
    else:
        L += [f"- FAISS commit: `{commit}` (tools/FAISS_COMMIT.txt; the build stamps under $DATA_ROOT/faiss are not "
              "available here, so the stamp check was not repeated).", ""]
    rows = []
    for cfg in MAIN:
        man = json.load(open(os.path.join(wl.config_dir(camps(cfg)[-1], cfg, RES), "signals.manifest.json")))
        npg = man["n_pages"]
        rows.append([NAMES[cfg].split(" (")[0]] + [f"{npg[x]:,}" for x in ARRAYS] + [f"{sum(npg.values()):,}"] +
                    [f"{man['ref_bytes'][x] / MB:,.1f}" for x in ARRAYS])
    L += ["Index pages (4 KB) per ranked array, from the signals manifests (same in every campaign):", ""]
    L += table(["Index", "codes pages", "neighbors pages", "offsets pages", "total pages", "codes MB",
                "neighbors MB", "offsets MB"], rows)
    ch = by("chase")
    ch = ch[ch.campaign.isin(camps(MAIN[0]))]
    L += [f"Pointer chase (G5 step, one run per campaign, c1-c4, n={len(ch)}): local {pm(ch.local_ns, 1)} ns, "
          f"remote {pm(ch.remote_ns, 1)} ns, remote/local {pm(ch.ratio, 3)}. G5 outcome in every campaign: "
          f"{', '.join(sorted(ch.g5_outcome.unique()))}.", ""]

    # 2 bounds -----------------------------------------------------------------------------------
    lat = by("latency")
    rows = []
    for cfg in CONFIGS:
        lo, re_ = sel(lat, cfg, policy="local"), sel(lat, cfg, policy="remote")
        rows.append([NAMES[cfg], cs(cfg), pm(lo.mean_us, 1), pm(re_.mean_us, 1),
                     f(re_.mean_us.mean() / lo.mean_us.mean(), 3)])
    L += ["## 2. Bounds", "", "Mean evaluation latency per query (µs), all-local and all-remote placement, "
          "mean ± SE across campaigns of each campaign's 10-round mean.", ""]
    L += table(["Configuration", "Campaigns", "All-local (µs)", "All-remote (µs)", "Remote/local"], rows)

    # 3 core counters -----------------------------------------------------------------------------
    cnt = by("counters")
    rows = []
    for cfg in MAIN:
        lo, re_ = sel(cnt, cfg, placement="local").set_index("campaign"), sel(cnt, cfg, placement="remote").set_index("campaign")
        ns_change = 100 * (re_.nonstall_cycles_per_query / lo.nonstall_cycles_per_query - 1)
        for name, d in (("all-local", lo), ("all-remote", re_)):
            rows.append([NAMES[cfg].split(" (")[0], name, pm(d.stall_share, 4), pm(d.latency_cycles, 2), pm(d.mlp, 3),
                         pm(d.aol_cycles, 2), f"{d.cycles_per_query.mean():,.0f}",
                         f"{d.nonstall_cycles_per_query.mean():,.0f}", pm(ns_change, 2) + " %" if name == "all-remote" else ""])
    L += ["## 3. Core counters, all-local vs all-remote", "",
          "c1-c4, 3 rounds per campaign on the first 10k training queries. Stall share = "
          "cycle_activity.stalls_l3_miss / cycles. With A1 = offcore_requests_outstanding.cycles_with_demand_data_rd, "
          "A2 = offcore_requests_outstanding.demand_data_rd, A3 = offcore_requests.demand_data_rd: latency = A2/A3 "
          "(cycles a demand data read is outstanding), MLP = A2/A1, AOL = A1/A3 (= latency / MLP, cycles). Non-stalled cycles = cycles - stalls_l3_miss; the change is "
          "all-remote vs all-local, per campaign, then mean ± SE.", ""]
    L += table(["Index", "Placement", "Stall share", "Latency (cycles)", "MLP", "AOL (cycles)", "Cycles/query",
                "Non-stalled cycles/query", "Non-stalled change"], rows)

    # 4 TOR -----------------------------------------------------------------------------------------
    cpm = by("cost_per_miss")
    L += ["## 4. TOR (uncore) counters", "",
          "c1-c4. Remote TOR latency and MLP_TOR under the all-remote search, next to the core MLP (A2/A1) of "
          "the same placement (core counter runs). MLP_TOR sums occupancy over the CHAs of socket 0, so it counts "
          "per-CHA overlap (docs/OUTPUTS.md).", ""]
    rows = []
    for cfg in MAIN:
        re_ = sel(cnt, cfg, placement="remote")
        rows.append([NAMES[cfg].split(" (")[0], pm(re_.tor_rem_lat_ns, 2), pm(re_.tor_rem_lat, 2), pm(re_.tor_rem_mlp, 4),
                     pm(re_.mlp, 3), pm(re_.tor_rem_aol, 2)])
    L += table(["Index", "Remote TOR latency (ns)", "Remote TOR latency (uncore cycles)", "MLP_TOR", "Core MLP",
                "AOL_TOR (uncore cycles)"], rows)
    rows = []
    for cfg in MAIN:
        for x in ARRAYS:
            d = sel(cpm, cfg, array=x)
            rows.append([NAMES[cfg].split(" (")[0], x, pm(d.lat_rem_cycles, 2), pm(d.aol_rem_cycles, 2), pm(d.mlp_rem, 4)])
    L += ["Per array, from the \"only a remote\" placements (uncore cycles):", ""]
    L += table(["Index", "Array", "lat_rem", "AOL_rem", "MLP_rem"], rows)

    # 5 calibration -----------------------------------------------------------------------------------
    rows = []
    for cfg in CONFIGS:
        for x in ARRAYS:
            d = sel(cpm, cfg, array=x)
            rows.append([NAMES[cfg], cs(cfg), x, pm(d.w_us_per_miss, 4), f"{d.w_us_per_miss.min():.4f}-{d.w_us_per_miss.max():.4f}",
                         f"{100 * d.w_us_per_miss.std(ddof=1) / d.w_us_per_miss.mean():.1f} %",
                         pm(d.remote_misses_per_query, 1),
                         pm(d.drop_duplicates("campaign").additivity_ratio, 3) if x == "codes" else ""])
    L += ["## 5. Calibration", "",
          "w(a) = (T_remote - T_only_a_local) / remote misses per query on a (µs per miss), mean ± SE across "
          "campaigns, the min-max over campaigns and the coefficient of variation across campaigns. Additivity "
          "ratio = sum of the three array savings / (T_remote - T_local) (one value per configuration, on the "
          "codes row). Remote misses per query per array from PEBS (M summed over the array's pages).", ""]
    L += table(["Configuration", "Campaigns", "Array", "w(a) (µs/miss)", "w range", "w CV", "Remote misses/query",
                "Additivity ratio"], rows)
    if not LEGACY:
        wc = by("w_core")
        rows = []
        for cfg in CONFIGS:
            for x in ARRAYS:
                d = sel(wc, cfg, array=x)
                m_, se_, _ = ms(d.w_core)
                rows.append([NAMES[cfg], cs(cfg), x, f"{m_:.1f} ± {d.w_core.std(ddof=1):.1f}",
                             f"{d.w_core.min():.1f} to {d.w_core.max():.1f}", f(se_, 1), pm(d.w_cycles, 1),
                             pm(d.drop_duplicates("campaign").additivity, 3) if x == "codes" else ""])
        L += ["w_core(a) = (A1[all remote] - A1[only a local]) / remote misses per query on a, in core cycles per miss "
              "(A1 = offcore_requests_outstanding.cycles_with_demand_data_rd per query; 3 CORE_B rounds per repetition). "
              "Mean ± SD across repetitions, the range, the SE, and the timing w(a) in core cycles for comparison. "
              "Additivity = sum of the three A1 savings / the whole-index A1 saving (codes row). Each repetition's "
              "C_core uses its own w_core; a repetition whose w_core(a) is not positive ranks that array's pages last.", ""]
        L += table(["Configuration", "Campaigns", "Array", "w_core (cycles/miss), mean ± SD", "w_core range",
                    "w_core SE", "w(a) (cycles/miss)", "w_core additivity"], rows)

    # 6 rank agreement --------------------------------------------------------------------------------
    ra = by("rank_agreement")
    rows = []
    for cfg in CONFIGS:
        def sp(a_, b_, col="spearman", p=3):
            d = sel(ra, cfg, signal_a=a_, signal_b=b_)
            return pm(d[col], p) if len(d) else "n/a"
        rows.append([NAMES[cfg], cs(cfg), sp("H", "M"), sp("H", "C_cal"), sp("H", "C_proxy"), sp("H", "C_TOR")] +
                    ([] if LEGACY else [sp("H", "C_core")]) +
                    [sp("M", "C_TOR"), sp("H", "M", "jaccard_top1"), sp("H", "C_cal", "jaccard_top1")])
    L += ["## 6. Rank agreement", "", "Spearman over all ranked pages; Jaccard of the top-1% page sets.", ""]
    L += table(["Configuration", "Campaigns", "H vs M", "H vs C_cal", "H vs C_proxy", "H vs C_TOR"] +
               ([] if LEGACY else ["H vs C_core"]) + ["C_TOR vs M",
                "Top-1% Jaccard H, M", "Top-1% Jaccard H, C_cal"], rows)

    # 7 misses per access -------------------------------------------------------------------------------
    mpa = by("misses_per_access")
    L += ["## 7. Misses per access by hotness bucket", "",
          "M/H = remote-DRAM misses per query (PEBS) / traced reads per query, per array and H bucket. Buckets "
          "rank each array's pages by H: top 0.1%, next 0.1-1%, next 1-10%, rest. c1-c4.", ""]
    for cfg in MAIN:
        rows = []
        for x in ARRAYS:
            rows.append([x] + [pm(sel(mpa, cfg, array=x, bucket=b).misses_per_access, 3) for b in BUCKETS])
        L += [f"**{NAMES[cfg]}**", ""]
        L += table(["Array"] + [BUCKET_LABEL[b] for b in BUCKETS], rows)
    rows = []
    for cfg in MAIN if (LEGACY or os.path.isdir(os.path.join(DATA_ROOT, "traces"))) else ():
        tr = os.path.join(DATA_ROOT, "traces", cfg)
        man = json.load(open(os.path.join(tr, "manifest.json")))
        lay = al.load_layout(os.path.join(tr, "layout.json"))
        nq = float(man["nq"])
        cum = man["cum_nneighbor_per_level"]
        cs_ = al.code_size(lay)
        vec = float(np.load(os.path.join(tr, "vec_batch.npy")).sum()) / nq
        n0 = float(np.load(os.path.join(tr, "nbr0.npy")).sum()) / nq
        up = pd.read_csv(os.path.join(tr, "upper_lists.csv"))
        nU = float(up["count"].sum()) / nq
        b_codes = vec * cs_
        b_nb = n0 * (cum[1] - cum[0]) * 4 + nU * (cum[2] - cum[1]) * 4
        b_off = (n0 + nU) * 8
        d0 = sel(mpa, cfg, bucket="top 0.1%").drop_duplicates(["campaign", "array"])
        d0 = d0[d0.campaign == camps(cfg)[0]]
        hot = {r.array: r.pages for r in d0.itertuples()}
        rows.append([NAMES[cfg].split(" (")[0], f"{vec:,.0f}", f"{n0 + nU:,.0f}", f"{(b_codes + b_nb + b_off) / MB:.3f}",
                     f"{b_codes / MB:.3f} / {b_nb / MB:.4f} / {b_off / MB:.4f}",
                     f"{(vec + 2 * (n0 + nU)) * PAGE / MB:.2f}",
                     " / ".join(f"{hot[x]} ({hot[x] * PAGE / MB:.2f})" for x in ARRAYS),
                     f"{sum(hot.values()) * PAGE / MB:.2f}"])
    L += [] if rows else ["Per-query data read: the traces under $DATA_ROOT/traces are not available here (see "
                          "trace_validation for traced reads per query).", ""]
    L += [] if not rows else ["Per query (100k training queries of the trace run). \"Data read\" sums each traced read's size: codes "
          "vector (code size), neighbor list (level-0 32 x 4 B, upper 16 x 4 B), offsets entry (8 B). Distinct pages "
          "per query are not recorded; \"pages touched, upper bound\" counts one 4 KB page per traced read (a "
          "vector, a list and its offsets entry per expansion), which over-counts pages shared within a query. "
          "Hottest bucket = the top-0.1% H pages of each array (pages and MB).", ""]
    L += table(["Index", "Vector reads/query", "List reads/query", "Data read/query (MB)",
                "codes / neighbors / offsets (MB)", "Pages touched, upper bound (MB)",
                "Top-0.1% bucket: codes / neighbors / offsets pages (MB)", "Top-0.1% bucket total (MB)"], rows) if rows else []

    # 8 value per access ------------------------------------------------------------------------------------
    vpa = by("value_per_access")
    L += ["## 8. Value per access", "", "(M/H) x w(a), µs saved per traced read if the page were local, per array "
          "and H bucket; each campaign's own w(a).", ""]
    for cfg in ("sift_r90", "gist_r90", "zipf099_r90"):
        rows = [[x] + [pm(1e3 * sel(vpa, cfg, array=x, bucket=b).value_per_access_us, 3) for b in BUCKETS] for x in ARRAYS]
        L += [f"**{NAMES[cfg]}** ({cs(cfg)}; ns per access)", ""]
        L += table(["Array"] + [BUCKET_LABEL[b] for b in BUCKETS], rows)

    # 9 hub check -------------------------------------------------------------------------------------------
    hub = by("hub_check")
    rows = []
    for cfg in MAIN:
        for s_ in ("top 1% codes pages by H", "top 1% codes pages by M", "all nodes"):
            d = sel(hub, cfg, set=s_)
            rows.append([NAMES[cfg].split(" (")[0], s_, f"{d.nodes.mean():,.0f}", pm(d.indeg_mean, 2), pm(d.indeg_median, 1)])
    L += ["## 9. Hub check", "", "Layer-0 in-degree of the nodes whose codes lie on the top-1% codes pages (c1-c4; "
          "\"all nodes\" is the same in every campaign).", ""]
    L += table(["Index", "Node set", "Nodes", "Mean in-degree", "Median in-degree"], rows)

    # 10 headroom ---------------------------------------------------------------------------------------------
    hd = by("headroom")
    L += ["## 10. Headroom per configuration", "",
          "Headroom = (T_remote - T_policy) / (T_remote - T_local) per round, in %. Difference vs H is paired within "
          "rounds, in percentage points; SE = the larger of the across-campaign SE and the pooled within-round SE "
          "(sqrt(sum of per-campaign SE^2) / n). ✓ = |difference| > 2 SE. Latency = mean evaluation latency (µs).", ""]
    for cfg in CONFIGS:
        rows = []
        for p in POLICIES:
            row = [p]
            for b in (1, 5, 10):
                g = sel(hd, cfg, policy=p, budget_pct=b)
                lt = sel(lat, cfg, policy=p, budget_pct=b)
                if not len(g):
                    row += ["n/a", "n/a"]
                    continue
                h, d, se, sig = headroom_cell(g)
                row.append(f"{h:.2f}" if p == "H" else f"{h:.2f} ({d:+.2f} ± {se:.2f}{' ✓' if sig else ''})")
                row.append(f"{lt.mean_us.mean():.1f}")
            rows.append(row)
        L += [f"**{NAMES[cfg]}** ({cs(cfg)}; headroom % (difference vs H ± SE), and mean latency µs)", ""]
        L += table(["Policy", "1% headroom", "1% µs", "5% headroom", "5% µs", "10% headroom", "10% µs"], rows)

    # 11 captured share -----------------------------------------------------------------------------------------
    pts = []
    for cfg in CONFIGS:
        for c in camps(cfg):
            sg = pd.read_csv(signals_path(c, cfg))
            sig = [p for p in POLICIES if p in sg and sg[p].notna().any()]
            cap = an.captured_share(sg, sig, ("C_cal", "M", "H"), [0.01, 0.05, 0.10])
            cap["budget_pct"] = cap.budget_pct.round().astype(int)
            cap = cap.pivot_table(index=["policy", "budget_pct"], columns="metric", values="captured").reset_index()
            h_ = sel(hd, cfg)[lambda d: d.campaign == c][["policy", "budget_pct", "headroom"]]
            pts.append(cap.merge(h_, on=["policy", "budget_pct"]).assign(config=cfg, campaign=c))
    pts = pd.concat(pts, ignore_index=True)
    mean_pts = pts.groupby(["config", "policy", "budget_pct"])[["C_cal", "M", "H", "headroom"]].mean().reset_index()
    rows = []
    for m in ("C_cal", "M", "H"):
        r_all = an.linear_fit(mean_pts[m], mean_pts.headroom)
        r_per = [an.linear_fit(g[m], g.headroom)[2] for _, g in mean_pts.groupby("config")]
        r_c = an.linear_fit(pts[m], pts.headroom)
        rows.append([m, f"{r_all[2]:.3f}", f"{r_all[0]:.3f}", f"{r_c[2]:.3f}",
                     f"{np.mean(r_per):.3f} ({min(r_per):.3f}-{max(r_per):.3f})"])
    L += ["## 11. Captured share vs headroom", "",
          "Captured share of a metric = the metric summed over a policy's top-k pages / its total, from each "
          "campaign's signals (C_cal and M are that campaign's own; H is the trace). Linear fit of measured headroom "
          f"on captured share over every placed policy ({', '.join(POLICIES)}) x budget (1/5/10%) x "
          f"configuration ({len(mean_pts)} points, each the mean over that configuration's campaigns: c1-c4 main, "
          f"c1-c3 others). Also: the fit over all {len(pts)} per-campaign points, and the per-configuration fits "
          f"({3 * len(POLICIES)} points each).", ""]
    L += table(["Captured share of", "R² (all configurations)", "Slope", "R² (per-campaign points)",
                "R² per configuration: mean (min-max)"], rows)

    # 12 ranking noise -------------------------------------------------------------------------------------------
    rn = by("ranking_noise")
    rows = []
    for cfg in MAIN:
        for s_ in ("C_cal", "M"):
            for b in (1, 5, 10):
                d = sel(rn, cfg, signal=s_, budget_pct=b)
                rows.append([NAMES[cfg].split(" (")[0], s_, f"{b}%", pm(d.split_half_jaccard, 3), pm(d.marginal_samples_mean, 1),
                             f"{d.marginal_samples_mean.min():.1f}-{d.marginal_samples_mean.max():.1f}"])
    L += ["## 12. Ranking noise", "", "Split-half Jaccard of the top-k (binomial halves of each page's samples, seed 0) "
          "and the mean PEBS samples on the marginal pages (last 10% of the top-k), c1-c4." + (
              " c1 sampled at a coarser period (SIFT 400 vs ~218 in c2-c4), so its counts are lower; the range shows it."
              if LEGACY else ""), ""]
    L += table(["Index", "Signal", "Cutoff", "Split-half Jaccard", "Marginal samples (mean)", "Range over campaigns"], rows)

    # 13 PEBS validation ------------------------------------------------------------------------------------------
    pv = by("pebs_validation")
    rows = []
    for cfg in MAIN:
        d = sel(pv, cfg)
        rows.append([NAMES[cfg].split(" (")[0], pm(d.sampled_over_counted, 3), pm(d.split_half_spearman, 4),
                     pm(d.spearman_brown, 4), " / ".join(f"{int(x)}" for x in d.period)])
    L += ["## 13. PEBS validation", "", "c1-c4. Sampled/counted = N x samples / n vs the remote-DRAM load count; "
          "split-half Spearman of M (binomial halves) and its Spearman-Brown correction.", ""]
    L += table(["Index", "Sampled / counted", "Split-half Spearman", "Spearman-Brown", "Period c1 / c2 / c3 / c4"], rows)

    # 14 Zipf repeats ---------------------------------------------------------------------------------------------
    rows = []
    zipf_ok = LEGACY or all(os.path.exists(os.path.join(DATA_ROOT, "data", w, "zipf_params.npz"))
                            for w in ("zipf06", "zipf08", "zipf099"))
    for w, s_ in (("zipf06", 0.6), ("zipf08", 0.8), ("zipf099", 0.99)) if zipf_ok else ():
        d = os.path.join(DATA_ROOT, "data", w)
        man = json.load(open(os.path.join(d, "manifest.json")))
        z = np.load(os.path.join(d, "zipf_params.npz"))
        tr = set(zip(z["train_group"].tolist(), z["train_member"].tolist()))
        ev = list(zip(z["eval_group"].tolist(), z["eval_member"].tolist()))
        frac = sum(e in tr for e in ev) / len(ev)
        assert abs(frac - man["eval_requests_also_in_train_frac"]) < 1e-12, (w, frac)
        rows.append([f"{s_}", f"{100 * frac:.2f} %", f"{100 * man['eval']['repeat_frac']:.2f} %",
                     f"{100 * man['train']['repeat_frac']:.2f} %", f"{man['eval']['distinct']:,}"])
    L += ["## 14. Zipf request repeats", "", "Share of the 10k evaluation requests that exactly repeat a training "
          "request (same group and member, hence the same vector), from the workload parameters (recomputed; "
          "matches the workload manifest). Also the share of requests that repeat an earlier request within the "
          "same sequence.", ""]
    L += table(["s", "Eval requests also in training", "Repeats within eval", "Repeats within training",
                "Distinct eval requests"], rows) if rows else ["Not available here: the Zipf parameters under "
                                                              "$DATA_ROOT/data are needed.", ""]

    # 15 pooled -----------------------------------------------------------------------------------------------------
    if not LEGACY:  # the pooled follow-up belongs to the earlier campaigns
        return write(L, out, final=True)
    P = os.path.join(RES, "campaigns", "pooled", "sift_r90")
    runs = pd.read_csv(os.path.join(P, "placement_runs.csv"))
    out_mask = (((runs["round"] == 6) & (runs.policy == "C_cal_pool") & (runs.budget_pct == 10)) |
                ((runs["round"] == 17) & (runs.policy == "H") & (runs.budget_pct == 5)))
    assert out_mask.sum() == 2
    _, all_hd, _ = an.headroom_stats(runs)
    lat_all = runs.groupby(["policy", "budget_pct"]).mean_us.mean()
    _, ex_hd, _ = an.headroom_stats(runs[~out_mask])
    rows = []
    for p in ("H", "C_cal", "C_cal_pool", "M", "M_pool"):
        row = [p + (" (c4)" if p in ("C_cal", "M", "H") else "")]
        for b in (1, 5, 10):
            cells = []
            for t in (all_hd, ex_hd):
                g = t[(t.policy == p) & (t.budget_pct == b)].iloc[0]
                if p == "H":
                    cells.append(f"{100 * g.headroom:.2f}")
                else:
                    d, se = 100 * g.diff_vs_H, 100 * g.diff_vs_H_se
                    cells.append(f"{100 * g.headroom:.2f} ({d:+.2f} ± {se:.2f}{' ✓' if abs(d) > 2 * se else ''})")
            row += [cells[0], f"{lat_all[(p, b)]:.1f}", cells[1]]
        rows.append(row)
    L += ["## 15. Pooled SIFT main (follow-up, outside the aggregate)", "",
          "results/campaigns/pooled/sift_r90: M_pool and C_cal_pool from the c1-c4 PEBS samples summed per page "
          "(no new PEBS runs; C_cal_pool uses the c1-c4 mean w(a)); H, M and C_cal are c4's lists. 20 interleaved "
          "rounds in two batches of 10 (round seeds 3000-3009 and 3010-3019). Difference vs H paired within rounds, "
          "SE across rounds, ✓ = |difference| > 2 SE. \"All runs\" keeps every run (µs = its mean latency); \"excl. 2 outliers\" drops round 6 C_cal_pool 10% (175.3 µs; its other rounds "
          "170.9-171.2) and round 17 H 5% (177.6 µs; its other batch-2 rounds 174.3-174.7). Without the H run, "
          "round 17 has no H reference at 5%, so the 5% differences use 19 rounds; C_cal_pool 10% uses 19.", ""]
    L += table(["Policy", "1% all runs", "1% µs", "1% excl. 2 outliers", "5% all runs", "5% µs", "5% excl. 2 outliers",
                "10% all runs", "10% µs", "10% excl. 2 outliers"], rows)
    pj = pd.read_csv(os.path.join(P, "out", "ranking_noise_pooled.csv"))
    L += ["Pooled split-half Jaccard (c1+c2 vs c3+c4): " + "; ".join(
        f"{s_} " + " / ".join(f"{r.split_half_jaccard:.2f}" for r in g.itertuples()) for s_, g in pj.groupby("signal", sort=False))
        + " at 1 / 5 / 10%.", ""]

    return write(L, out, final=False)


def write(L, out, final):
    if final:
        L = L[:3] + [to_final(x) for x in L[3:]]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w").write("\n".join(L))
    print(f"report_numbers: wrote {out} ({len(L)} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
