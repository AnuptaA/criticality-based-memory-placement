#!/usr/bin/env python3
"""Write results/final/paper_numbers.md: the numbers quoted in the write-up, from the final run only.

Inputs: results/final/csv/*_by_campaign.csv (scripts/aggregate.py; the `campaign` column is the repetition),
each repetition's csv/configs.csv, and results/final/<config>/rep<k>/{signals.csv.gz,signals.manifest.json}.
No raw data under $DATA_ROOT is needed. Repetitions: SIFT and GIST at recall 0.90 rep1-rep4, every other
configuration rep1-rep3. Unless stated otherwise a value is the mean over repetitions, "± SE" the standard
error across repetitions (SD / sqrt(n)) and "SD" the standard deviation across repetitions.

Usage: analysis/paper_numbers.py [--out results/final/paper_numbers.md]
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import analysis as an  # noqa: E402
import analysis_lib as al  # noqa: E402
import report_numbers as rn  # noqa: E402
import workloads as wl  # noqa: E402

RES = os.path.join(REPO, "results")
FINAL = os.path.join(RES, "final")
CSV = os.path.join(FINAL, "csv")
MAIN = rn.MAIN
CONFIGS = rn.CONFIGS
NAMES = rn.NAMES
METRICS = ("H", "C_proxy", "M", "C_cal", "C_core", "C_TOR")
NON_H = METRICS[1:]
ARRAYS = rn.ARRAYS
BUDGETS = (1, 5, 10)
MB = 1e6


def camps(cfg):
    return ["rep1", "rep2", "rep3", "rep4"] if cfg in MAIN else ["rep1", "rep2", "rep3"]


def cs(cfg):
    return "rep1-rep4" if cfg in MAIN else "rep1-rep3"


def by(name):
    return pd.read_csv(os.path.join(CSV, f"{name}_by_campaign.csv"))


def sel(df, cfg, **kw):
    d = df[(df.config == cfg) & df.campaign.isin(camps(cfg))]
    for k, v in kw.items():
        d = d[d[k] == v]
    return d


def ms(x):
    x = pd.Series(x, dtype=float).dropna()
    return float(x.mean()), (float(x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else float("nan")), len(x)


def pm(x, p=2):
    m, s, _ = ms(x)
    return f"{m:.{p}f} ± {s:.{p}f}"


def msd(x, p=2):
    x = pd.Series(x, dtype=float).dropna()
    return f"{x.mean():.{p}f} (SD {x.std(ddof=1):.{p}f})"


def short(cfg):
    return NAMES[cfg].split(" (")[0]


def table(header, rows):
    return rn.table(header, rows)


def per_rep(cfg, fn):
    """fn(rep) -> value, for each repetition of cfg."""
    return pd.Series([fn(c) for c in camps(cfg)], index=camps(cfg), dtype=float)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(FINAL, "paper_numbers.md"))
    a = ap.parse_args(argv)
    L = ["# Numbers for the write-up (final run)", "",
         "Compiled by `analysis/paper_numbers.py` from results/final only; no new measurements. Repetitions are full "
         "repeats of the campaign: SIFT r90 and GIST r90 rep1-rep4 (n = 4), the other five configurations rep1-rep3 "
         "(n = 3). Unless stated otherwise: mean over repetitions, ± SE = standard error across repetitions "
         "(SD / sqrt(n)), SD = standard deviation across repetitions. r90 = recall target 0.90.", ""]

    lat, cnt, cpm, wc = by("latency"), by("counters"), by("cost_per_miss"), by("w_core")

    # a ------------------------------------------------------------------------------------------------
    rows = []
    for cfg in MAIN:
        lo, re_ = sel(lat, cfg, policy="local").set_index("campaign"), sel(lat, cfg, policy="remote").set_index("campaign")
        ratio = re_.mean_us / lo.mean_us
        c_lo = sel(cnt, cfg, placement="local").set_index("campaign")
        c_re = sel(cnt, cfg, placement="remote").set_index("campaign")
        share = (c_re.stall_cycles_per_query - c_lo.stall_cycles_per_query) / (c_re.cycles_per_query - c_lo.cycles_per_query)
        rows.append([short(cfg), pm(lo.mean_us, 1), pm(re_.mean_us, 1), pm(ratio, 3),
                     f"{pm(100 * share, 1)} %"])
    L += ["## a. Floor and ceiling", "",
          "Ceiling = all index pages local, floor = all remote; mean evaluation latency per query (µs; each "
          "repetition's 10-round mean). Slowdown = floor / ceiling per repetition. L3-miss stall share of the added "
          "cycles = (stall cycles remote - stall cycles local) / (cycles remote - cycles local) per query, with "
          "stall cycles = cycle_activity.stalls_l3_miss (core counter runs, 3 rounds per repetition, first 10k "
          "training queries).", ""]
    L += table(["Index", "Ceiling, all local (µs)", "Floor, all remote (µs)", "Slowdown (floor / ceiling)",
                "L3-miss stall share of added cycles"], rows)

    # b ------------------------------------------------------------------------------------------------
    ch = by("chase")
    ch = ch[ch.campaign.isin(camps(MAIN[0]))]
    L += ["## b. Pointer chase (G5)", "",
          f"One run per repetition (n = {len(ch)}): local {pm(ch.local_ns, 1)} ns, remote {pm(ch.remote_ns, 1)} ns, "
          f"remote / local {pm(ch.ratio, 3)}. G5 outcome in every repetition: {', '.join(sorted(ch.g5_outcome.unique()))}.", ""]

    # c ------------------------------------------------------------------------------------------------
    rows, notes = [], []
    cfgs_by_rep = {c: pd.read_csv(os.path.join(FINAL, "reps", c, "csv", "configs.csv")).set_index("config")
                   for c in ("rep1", "rep2", "rep3", "rep4")}
    for cfg in CONFIGS:
        efs = {c: json.load(open(os.path.join(wl.config_dir(c, cfg, RES), "signals.manifest.json")))["ef"] for c in camps(cfg)}
        r1 = cfgs_by_rep["rep1"].loc[cfg]
        if len(set(efs.values())) != 1 or any(cfgs_by_rep[c].loc[cfg, "ef"] != r1.ef for c in camps(cfg)):
            notes.append(f"{cfg}: efSearch differs across repetitions {efs}")
        rows.append([NAMES[cfg], f"{r1.target:.2f}", f"{int(r1.ef)}", f"{r1.train_recall:.4f}", f"{r1.eval_recall:.4f}",
                     " / ".join(str(efs[c]) for c in camps(cfg))])
    L += ["## c. Chosen efSearch", "",
          "Smallest efSearch whose recall@10 on the training queries reaches the target (selected once, in rep1's "
          "preparation, on the index every repetition uses); recall@10 on the training and evaluation queries. The "
          "last column is efSearch as recorded in each repetition's signals manifest.", ""]
    L += table(["Configuration", "Target", "efSearch", "Training recall@10", "Evaluation recall@10",
                "efSearch per repetition"], rows)
    L += notes + ([""] if notes else [])

    # d ------------------------------------------------------------------------------------------------
    hd = by("headroom")
    L += ["## d. Gap closed", "",
          "Gap closed (headroom) = (T_floor - T_policy) / (T_floor - T_ceiling) per round, in %. For H: mean ± SE. "
          "For the other metrics: difference from H in percentage points, paired within rounds, mean ± SE with "
          "SE = the larger of the across-repetition SE and the pooled within-round SE (sqrt(sum of per-repetition "
          "SE²) / n), as in report_numbers.md. * = |difference| > 2 SE.", ""]
    rows = []
    for cfg in CONFIGS:
        row = [NAMES[cfg], cs(cfg)]
        for b in BUDGETS:
            g = sel(hd, cfg, policy="H", budget_pct=b)
            row.append(pm(100 * g.headroom, 2))
        rows.append(row)
    L += ["**Gap closed by H (%)**", ""]
    L += table(["Configuration", "Repetitions", "1%", "5%", "10%"], rows)
    rows = []
    for cfg in CONFIGS:
        for m in NON_H:
            row = [NAMES[cfg], m]
            for b in BUDGETS:
                g = sel(hd, cfg, policy=m, budget_pct=b)
                h, d, se, sig = rn.headroom_cell(g)
                row.append(f"{d:+.2f} ± {se:.2f}{' *' if sig else ''}")
            for b in BUDGETS:
                row.append(f"{100 * sel(hd, cfg, policy=m, budget_pct=b).headroom.mean():.2f}")
            rows.append(row)
    L += ["**Difference from H (percentage points) and the metric's own gap closed (%)**", ""]
    L += table(["Configuration", "Metric", "1% vs H", "5% vs H", "10% vs H", "1% gap", "5% gap", "10% gap"], rows)

    # e ------------------------------------------------------------------------------------------------
    ra = by("rank_agreement")

    def pair(cfg, x, y):
        d = sel(ra, cfg)
        return d[((d.signal_a == x) & (d.signal_b == y)) | ((d.signal_a == y) & (d.signal_b == x))]
    rows = []
    for cfg in CONFIGS:
        for m in NON_H:
            d = pair(cfg, "H", m)
            rows.append([NAMES[cfg], m, pm(d.spearman, 4), pm(d.jaccard_top1, 3), len(d)])
    L += ["## e. Rank agreement with H", "",
          "Spearman correlation of the page ranking over all ranked pages (codes, neighbors, offsets together), and "
          "Jaccard similarity of the top-1% page sets, each metric against H, per repetition.", ""]
    L += table(["Configuration", "Metric", "Spearman with H", "Top-1% Jaccard with H", "n"], rows)

    # f ------------------------------------------------------------------------------------------------
    rows = []
    for cfg in MAIN:
        for p, lab in (("local", "all local"), ("remote", "all remote")):
            d = sel(cnt, cfg, placement=p)
            rows.append([short(cfg), lab, pm(d.stall_share, 4), pm(d.latency_cycles, 1), pm(d.mlp, 3),
                         pm(d.aol_cycles, 2),
                         pm(d.tor_rem_lat_ns, 2) if p == "remote" else "", pm(d.tor_rem_mlp, 4) if p == "remote" else ""])
    L += ["## f. Counters, whole index local vs remote", "",
          "Core counters (3 rounds per repetition, first 10k training queries): stall share = "
          "cycle_activity.stalls_l3_miss / cycles; with A1 = offcore_requests_outstanding.cycles_with_demand_data_rd, "
          "A2 = offcore_requests_outstanding.demand_data_rd, A3 = offcore_requests.demand_data_rd: latency = A2 / A3 "
          "(core cycles a demand data read is outstanding), MLP = A2 / A1, AOL = A1 / A3 (core cycles). Uncore (TOR, "
          "CHAs of socket 0) under the all-remote placement: remote TOR latency (ns) and MLP_TOR (occupancy summed "
          "over CHAs, so it counts per-CHA overlap).", ""]
    L += table(["Index", "Placement", "Stall share", "Latency (core cycles)", "MLP (core)", "AOL (core cycles)",
                "TOR latency, remote (ns)", "MLP_TOR, remote"], rows)

    # g ------------------------------------------------------------------------------------------------
    rows = []
    cfg = "sift_r90"
    for x in ARRAYS:
        d = sel(cnt, cfg, placement=f"only_{x}_remote")
        w = sel(cpm, cfg, array=x)
        wcc = sel(wc, cfg, array=x)
        rows.append([x, pm(d.aol_cycles, 2), pm(d.latency_cycles, 1), pm(d.mlp, 3), pm(1e3 * w.w_us_per_miss, 1),
                     pm(wcc.w_cycles, 1), pm(wcc.w_core, 1)])
    for p in ("local", "remote"):
        d = sel(cnt, cfg, placement=p)
        rows.append([f"(all {p})", pm(d.aol_cycles, 2), pm(d.latency_cycles, 1), pm(d.mlp, 3), "", "", ""])
    ord_aol = " > ".join(r[0] for r in sorted(rows[:3], key=lambda r: -float(r[1].split(" ±")[0])))
    ord_w = " > ".join(r[0] for r in sorted(rows[:3], key=lambda r: -float(r[4].split(" ±")[0])))
    L += ["## g. Core AOL with one array remote (SIFT r90)", "",
          "Core counters on the placements where only array a is remote and the other two are local (3 rounds per "
          "repetition). AOL = A1 / A3 in core cycles, with latency (A2 / A3) and MLP (A2 / A1). Next to the timing "
          "cost per miss w(a) (ns and core cycles) and w_core(a). The all-local and all-remote rows are for "
          "reference.", ""]
    L += table(["Array remote", "AOL (core cycles)", "Latency (core cycles)", "MLP (core)", "w(a) (ns/miss)",
                "w(a) (core cycles/miss)", "w_core(a) (core cycles/miss)"], rows)
    L += [f"Order by core AOL: {ord_aol}. Order by w: {ord_w}.", ""]

    # h ------------------------------------------------------------------------------------------------
    rows = []
    for cfg in CONFIGS:
        aw = sel(cpm, cfg, array="codes").additivity_ratio
        ac = sel(wc, cfg, array="codes").additivity
        rows.append([NAMES[cfg], cs(cfg), pm(aw, 3), pm(ac, 3)])
    L += ["## h. Additivity", "",
          "Sum of the three single-array savings / the whole-index saving. Timing: savings T_floor - T_only_a_local "
          "over T_floor - T_ceiling (calibration placements, 5 rounds). Core cycles: the same with A1 per query in "
          "place of T (CORE_B on the same placements, 3 rounds).", ""]
    L += table(["Configuration", "Repetitions", "Additivity, w (timing)", "Additivity, w_core (core cycles)"], rows)

    # i ------------------------------------------------------------------------------------------------
    mpa, vpa = by("misses_per_access"), by("value_per_access")
    BL = rn.BUCKET_LABEL
    L += ["## i. Per-access facts", "",
          "Pages of each array grouped by H rank within the array: top 0.1%, next 0.1-1%, next 1-10%, rest. Misses "
          "per access = remote misses per query (PEBS, M summed over the group) / traced reads per query (H summed "
          "over the group). Value per access = misses per access x w(a), in ns (each repetition's own w(a)).", ""]
    rows = []
    for cfg in MAIN:
        for x in ARRAYS:
            rows.append([short(cfg), x] + [pm(sel(mpa, cfg, array=x, bucket=b).misses_per_access, 3) for b in rn.BUCKETS])
    L += ["**Misses per access**", ""]
    L += table(["Index", "Array"] + [BL[b] for b in rn.BUCKETS], rows)
    rows = []
    for cfg in MAIN:
        for x in ARRAYS:
            rows.append([short(cfg), x] + [pm(1e3 * sel(vpa, cfg, array=x, bucket=b).value_per_access_us, 2)
                                           for b in rn.BUCKETS])
    L += ["**Value per access (ns)**", ""]
    L += table(["Index", "Array"] + [BL[b] for b in rn.BUCKETS], rows)

    def mpa_v(cfg, x, b):
        return sel(mpa, cfg, array=x, bucket=b).misses_per_access

    def vpa_v(cfg, x, b):
        return 1e3 * sel(vpa, cfg, array=x, bucket=b).value_per_access_us
    s_top = {x: ms(mpa_v("sift_r90", x, "top 0.1%"))[0] for x in ARRAYS}
    s_codes = {b: ms(mpa_v("sift_r90", "codes", b))[0] for b in rn.BUCKETS[1:]}
    g_top, g_rest = ms(mpa_v("gist_r90", "codes", "top 0.1%"))[0], ms(mpa_v("gist_r90", "codes", "rest"))[0]
    gv_top, gv_rest = ms(vpa_v("gist_r90", "codes", "top 0.1%"))[0], ms(vpa_v("gist_r90", "codes", "rest"))[0]
    sv = {x: [ms(vpa_v("sift_r90", x, b))[0] for b in rn.BUCKETS[1:]] for x in ARRAYS}
    def codes_share(c):
        d = sel(cpm, "gist_r90")
        m = d[d.campaign == c].set_index("array").remote_misses_per_query
        return m["codes"] / m.sum()
    share = per_rep("gist_r90", codes_share)
    L += ["Summary:", "",
          f"- SIFT r90, hottest 0.1% of pages: misses per access codes {s_top['codes']:.3f}, neighbors "
          f"{s_top['neighbors']:.3f}, offsets {s_top['offsets']:.3f}; typical codes pages (outside the top 0.1%): "
          + ", ".join(f"{BL[b]} {v:.2f}" for b, v in s_codes.items()) + ".",
          f"- GIST r90 codes, misses per access: hottest bucket (top 0.1%) {g_top:.2f}, coldest bucket (rest) {g_rest:.2f} "
          f"(ratio {g_rest / g_top:.1f}x).",
          "- SIFT r90, value per access outside the top 0.1% (ns; 0.1-1% / 1-10% / rest): "
          + "; ".join(f"{x} {' / '.join(f'{v:.1f}' for v in sv[x])}" for x in ARRAYS) + ".",
          f"- GIST r90 codes, value per access: hottest bucket {gv_top:.1f} ns, coldest bucket {gv_rest:.1f} ns.",
          f"- Share of GIST r90 remote misses (all-remote, PEBS M per query) that fall in codes: {pm(100 * share, 2)} %.", ""]

    # j ------------------------------------------------------------------------------------------------
    hub = by("hub_check")
    rows = []
    for cfg in MAIN:
        for s_ in ("top 1% codes pages by H", "all nodes"):
            d = sel(hub, cfg, set=s_)
            rows.append([short(cfg), s_, f"{d.nodes.mean():,.0f}", pm(d.indeg_mean, 2), f"{d.indeg_median.mean():.1f}"])
    L += ["## j. In-degree of nodes on the hottest pages", "",
          "Layer-0 in-degree (number of layer-0 neighbor lists a node appears in) of the nodes whose vectors lie on "
          "the hottest 1% of codes pages by H, vs all nodes. The graph is the same in every repetition (SE 0 when H "
          "is identical).", ""]
    L += table(["Index", "Node set", "Nodes", "Mean in-degree", "Median in-degree"], rows)

    # k ------------------------------------------------------------------------------------------------
    pts = []
    for cfg in CONFIGS:
        for c in camps(cfg):
            sg = pd.read_csv(os.path.join(wl.config_dir(c, cfg, RES), "signals.csv.gz"))
            sig = [p for p in METRICS if p in sg and sg[p].notna().any()]
            cap = an.captured_share(sg, sig, ("C_cal", "M", "H"), [0.01, 0.05, 0.10])
            cap["budget_pct"] = cap.budget_pct.round().astype(int)
            cap = cap.pivot_table(index=["policy", "budget_pct"], columns="metric", values="captured").reset_index()
            h_ = sel(hd, cfg)[lambda d: d.campaign == c][["policy", "budget_pct", "headroom"]]
            pts.append(cap.merge(h_, on=["policy", "budget_pct"]).assign(config=cfg, campaign=c))
    pts = pd.concat(pts, ignore_index=True)
    mean_pts = pts.groupby(["config", "policy", "budget_pct"])[["C_cal", "M", "H", "headroom"]].mean().reset_index()
    rows = []
    for m in ("C_cal", "M", "H"):
        sl, ic, r2 = an.linear_fit(mean_pts[m], mean_pts.headroom)[:3]
        r2c = an.linear_fit(pts[m], pts.headroom)[2]
        rows.append([m, f"{r2:.3f}", f"{sl:.3f}", f"{r2c:.3f}"])
    L += ["## k. Cost model", "",
          "Linear fit of measured gap closed on the share of the total of C_cal, M or H held by the placed pages "
          f"(each repetition's own signals), over every metric ({', '.join(METRICS)}) x budget (1/5/10%) x "
          f"configuration (7): {len(mean_pts)} points, each the mean over that configuration's repetitions. Also the "
          f"fit over all {len(pts)} per-repetition points.", ""]
    L += table(["Share of", "R² (n = %d)" % len(mean_pts), "Slope", "R² (per-repetition points, n = %d)" % len(pts)], rows)

    # l ------------------------------------------------------------------------------------------------
    mix = []
    for cfg in MAIN:
        for c in camps(cfg):
            df = pd.read_csv(os.path.join(wl.config_dir(c, cfg, RES), "signals.csv.gz"))
            arr, pg = df.array.to_numpy(), df.page_index.to_numpy()
            for m in METRICS:
                for b in (1, 10):
                    n = al.budget_count(len(df), b)
                    top = arr[al.top_n(df[m].to_numpy(np.float64), arr, pg, n)]
                    for x in ARRAYS:
                        mix.append(dict(config=cfg, rep=c, metric=m, budget=b, array=x, share=100 * float(np.mean(top == x))))
    mix = pd.DataFrame(mix)
    rows = []
    for cfg in MAIN:
        for m in METRICS:
            for b in (1, 10):
                d = mix[(mix.config == cfg) & (mix.metric == m) & (mix.budget == b)]
                g = d.groupby("array").share
                cells = []
                for x in ARRAYS:
                    cell = f"{g.mean()[x]:.1f}"
                    if m in ("C_cal", "C_core"):
                        cell += f" ({g.min()[x]:.1f}-{g.max()[x]:.1f})"
                    cells.append(cell)
                rows.append([short(cfg), m, f"{b}%"] + cells)
    L += ["## l. Budget split", "",
          "Share of each metric's top-k pages (the set placement uses: rank over all ranked pages, ties by array then "
          "page index, k = round(budget x pages)) that are codes / neighbors / offsets pages, in %, mean over "
          "repetitions; for C_cal and C_core also the range across repetitions. H and C_proxy do not depend on the "
          "repetition's samples.", ""]
    L += table(["Index", "Metric", "Budget", "codes %", "neighbors %", "offsets %"], rows)

    # m ------------------------------------------------------------------------------------------------
    tv = by("trace_validation")
    cfg = "gist_r90"
    d = sel(tv, cfg)
    man = json.load(open(os.path.join(wl.config_dir("rep1", cfg, RES), "signals.manifest.json")))
    n_vec = 1_000_000
    code_size = man["ref_bytes"]["codes"] / n_vec
    reads = d.traced_vec_reads / d.nq
    L += ["## m. Vector data a GIST query reads", "",
          f"Traced vector reads per query (trace run, {int(d.nq.iloc[0]):,} training queries): {reads.mean():,.1f}"
          f"{' (identical in every repetition)' if reads.nunique() == 1 else f' (SD {reads.std(ddof=1):.1f})'}. "
          f"Vector size {code_size:,.0f} B ({code_size / 4:.0f} float32 dimensions; codes array {man['ref_bytes']['codes'] / MB:,.0f} MB "
          f"for {n_vec:,} vectors). Vector data read per query: {reads.mean() * code_size / MB:.2f} MB "
          f"({reads.mean() * code_size / 2**20:.2f} MiB), counting a vector once per read.", ""]

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    open(a.out, "w").write("\n".join(L))
    print(f"paper_numbers: wrote {a.out} ({len(L)} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
