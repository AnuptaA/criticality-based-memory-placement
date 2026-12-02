#!/usr/bin/env python3
"""Build every figure from results/csv (and results/derived) into figures/.

Each figure F1..F10 is drawn by one function and rendered twice (R4):
  figures/paper/F*.pdf  column width, small serif fonts, full axis labels
  figures/talk/F*.png   1920x1080 (16:9), >= 24 pt, thick lines, short title,
                        direct labels, minimal text
A figure whose inputs are missing is skipped (both versions) with a message.

Usage: plots.py [--csv-dir results/csv] [--derived-dir results/derived]
                [--out-dir figures] [--ef 64] [--only F2,F5]
"""
import argparse
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

# Reference palette (dataviz skill, light surface), fixed order per entity.
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = (
    "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
INK, INK2, GRID, NEUTRAL = "#191919", "#666666", "#e7e7e7", "#9c9c9c"
POLICY_COLOR = {"H": BLUE, "C_proxy": ORANGE, "M": AQUA, "W": YELLOW, "C_hw": MAGENTA, "B": GREEN,
                "random": NEUTRAL}
POLICY_LABEL = {"H": "Hotness H", "C_proxy": "Proxy C_proxy", "M": "Miss count M", "W": "Latency-weighted W",
                "C_hw": "HW criticality C_hw", "B": "Bytes moved B", "random": "Random"}
PLACEMENT_COLOR = {"local": BLUE, "remote": ORANGE}
METRICS = ["H", "C_proxy", "B", "M", "W", "C_hw"]
EFS = (16, 64, 256)  # ef 64 figures keep their original names; other ef get a _ef{ef} suffix
PER_EF = ("F4", "F5", "F6", "F7")

STYLES = {
    "paper": {
        "rc": {"font.family": "serif", "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8,
               "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7, "lines.linewidth": 1.2,
               "lines.markersize": 4, "axes.linewidth": 0.6, "pdf.fonttype": 42},
        "figsize": (3.4, 2.4), "wide": (7.0, 2.6), "dpi": 300, "ext": "pdf", "lw": 1.2, "ms": 4,
    },
    "talk": {
        "rc": {"font.family": "sans-serif", "font.size": 26, "axes.titlesize": 32, "axes.labelsize": 28,
               "xtick.labelsize": 24, "ytick.labelsize": 24, "legend.fontsize": 24, "lines.linewidth": 4,
               "lines.markersize": 12, "axes.linewidth": 1.5},
        "figsize": (16, 9), "wide": (16, 9), "dpi": 120, "ext": "png", "lw": 4, "ms": 12,
    },
}
COMMON_RC = {"axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
             "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
             "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
             "figure.facecolor": "white", "axes.facecolor": "white"}


class Skip(Exception):
    pass


def need(path):
    if not os.path.exists(path):
        raise Skip(f"missing {path}")
    return path


def title(ax, st, talk, paper=None):
    """Short title in the talk version; paper figures rely on captions."""
    if st == "talk":
        ax.set_title(talk, loc="left", fontweight="bold")
    elif paper:
        ax.set_title(paper, loc="left")


def legend(ax, st, loc="best"):
    """Legend always present for >= 2 series; outside right in the talk version."""
    if st == "talk":
        ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    else:
        ax.legend(loc=loc)


def direct_label(ax, x, y, text, color, st):
    ax.annotate(text, (x, y), xytext=(6, 0), textcoords="offset points", va="center", color=INK,
                fontsize=None if st == "paper" else 24)
    ax.plot([x], [y], "o", color=color, ms=STYLES[st]["ms"])


# ---------------------------------------------------------------- figures
def F1(ctx, st):
    d = pd.read_csv(need(os.path.join(ctx.csv, "chase.csv")))
    fig, axes = plt.subplots(1, 3, figsize=STYLES[st]["wide"], constrained_layout=True)
    names = ["local (node 0)", "remote (node 1)"] if st == "paper" else ["local", "remote"]
    cols = [BLUE, ORANGE]
    for ax, (c, lab) in zip(axes, [("latency_ns", "Load latency (ns)"), ("aol_cycles", "AOL (cycles)"),
                                   ("stall_frac", "L3-miss stall fraction")]):
        ax.bar(names, d[c], color=cols, width=0.6)
        ax.set_ylabel(lab)
        for i, v in enumerate(d[c]):
            ax.annotate(f"{v:.2f}" if v < 10 else f"{v:.0f}", (i, v), ha="center", va="bottom",
                        xytext=(0, 2), textcoords="offset points")
        ax.grid(axis="x", visible=False)
    title(axes[0], st, "Remote memory: ~1.6x latency")
    return fig


def F2(ctx, st):
    d = pd.read_csv(need(os.path.join(ctx.csv, "a2_baseline.csv")))
    g = d.groupby(["placement", "ef"])["mean_us"].agg(["mean", "std"]).reset_index()
    fig, ax = plt.subplots(figsize=STYLES[st]["figsize"], constrained_layout=True)
    for pl in ("local", "remote"):
        s = g[g.placement == pl].sort_values("ef")
        if s.empty:
            continue
        ax.errorbar(s["ef"], s["mean"], yerr=s["std"], color=PLACEMENT_COLOR[pl], marker="o", capsize=3,
                    label=f"index on {pl} node")
        ax.annotate(pl, (s["ef"].iloc[-1], s["mean"].iloc[-1]), xytext=(8, 0), textcoords="offset points",
                    va="center")
    ax.set_xscale("log", base=2)
    ax.set_xlabel("efSearch")
    ax.set_ylabel("Mean latency per query (µs)")
    legend(ax, st, "upper left")
    title(ax, st, "Remote index arrays slow every ef")
    return fig


def _nodes(ctx):
    p = need(os.path.join(ctx.derived, f"nodes_ef{ctx.ef}.npz"))
    return np.load(p)


def F3(ctx, st):
    z = _nodes(ctx)
    visits = z["vec_reads"].astype(float)
    keys = [("indegree0", "Level-0 in-degree"), ("n10", "N10 (training queries)")]
    if st == "talk":
        keys = keys[:1]
    keys = [k for k in keys if k[0] in z]
    fig, axes = plt.subplots(1, len(keys) + 1, figsize=STYLES[st]["wide"], constrained_layout=True)
    for ax, (key, lab) in zip(axes, keys):
        x = z[key].astype(float)
        ax.hexbin(x + 1, visits + 1, gridsize=40 if st == "paper" else 30, bins="log", xscale="log",
                  yscale="log", cmap="Blues", mincnt=1)
        ax.set_xlabel(lab + " + 1" if st == "paper" else lab)
        ax.set_ylabel("Vector reads + 1" if st == "paper" else "Visits")
        ax.grid(False)
    ax = axes[-1]
    v = np.sort(visits)[::-1]
    cum = np.cumsum(v) / max(v.sum(), 1)
    x = np.arange(1, len(v) + 1) / len(v) * 100
    ax.plot(x, cum * 100, color=BLUE)
    for q, dy in ((1, -14), (5, 10)):
        i = int(len(v) * q / 100) - 1
        if i >= 0:
            ax.plot([q], [cum[i] * 100], "o", color=BLUE, ms=STYLES[st]["ms"])
            ax.annotate(f"top {q}%: {cum[i] * 100:.0f}%", (q, cum[i] * 100), xytext=(8, dy),
                        textcoords="offset points", va="center", ha="left")
    ax.set_xscale("log")
    ax.set_xlim(0.01, 100)
    ax.set_xlabel("Top % of nodes by visits")
    ax.set_ylabel("% of vector reads")
    title(axes[0], st, "Visits concentrate on hubs")
    return fig


def _pm(ctx, ef=None):
    return pd.read_csv(need(os.path.join(ctx.csv, f"page_metrics_ef{ctx.ef if ef is None else ef}.csv")))


def e4_csv_name(ef):
    return "e4_placement.csv" if ef == 64 else f"e4_placement_ef{ef}.csv"


def l3_mostly_frac(pm, frac=0.10):
    """Fraction of the top-10%-by-H pages (with >= 1 load-latency sample under
    remote) whose sampled loads come mostly (> 50%) from L3."""
    if "frac_l3" not in pm or pm["frac_l3"].isna().all():
        return np.nan, 0, 0
    n = al.budget_count(len(pm), frac * 100)
    top = al.top_n(pm["H"].fillna(0).to_numpy(np.float64), pm["array"].to_numpy(), pm["page_index"].to_numpy(), n)
    t = pm.iloc[top]
    has = t["samples_ldlat"].fillna(0) > 0
    return float((t.loc[has, "frac_l3"] > 0.5).mean()) if has.any() else np.nan, int(has.sum()), len(t)


def F11(ctx, st):
    """Spearman(H, X) over pages vs efSearch, one line per other metric X."""
    pms = {ef: _pm(ctx, ef) for ef in EFS if os.path.exists(os.path.join(ctx.csv, f"page_metrics_ef{ef}.csv"))}
    if len(pms) < 2:
        raise Skip("page metrics for fewer than two ef values")
    fig, ax = plt.subplots(figsize=STYLES[st]["figsize"], constrained_layout=True)
    efs = sorted(pms)
    for m in METRICS[1:]:
        ys = [al.spearman(pms[e]["H"].fillna(0), pms[e][m].fillna(0)) if m in pms[e] and pms[e][m].notna().any()
              else np.nan for e in efs]
        if np.all(np.isnan(ys)):
            continue
        ax.plot(efs, ys, color=POLICY_COLOR[m], marker="o", label=POLICY_LABEL[m])
    ax.set_xscale("log", base=2)
    ax.set_xticks(efs, [str(e) for e in efs])
    ax.minorticks_off()
    ax.set_xlabel("efSearch")
    ax.set_ylabel("Spearman ρ with hotness H")
    legend(ax, st, "lower left")
    title(ax, st, "Hotness vs criticality across efSearch")
    return fig


def F12(ctx, st):
    """Small multiples vs efSearch: visit concentration, approach-phase share,
    and top-10%-by-H pages served mostly from L3 (under remote)."""
    efs = [e for e in EFS if os.path.exists(os.path.join(ctx.derived, f"nodes_ef{e}.npz"))]
    if len(efs) < 2:
        raise Skip("trace summaries for fewer than two ef values")
    conc = {1: [], 10: []}
    for e in efs:
        v = np.sort(np.load(os.path.join(ctx.derived, f"nodes_ef{e}.npz"))["vec_reads"].astype(float))[::-1]
        for q in conc:
            conc[q].append(v[: max(1, int(len(v) * q / 100))].sum() / max(v.sum(), 1) * 100)
    fs = (10, 20, 30) if st == "paper" else (20,)
    app = {f: [] for f in fs}
    for e in efs:
        p = os.path.join(ctx.csv, f"phase_hist_ef{e}.csv")
        d = pd.read_csv(p) if os.path.exists(p) else None
        for f in fs:
            if d is None or f not in set(d.f):
                app[f].append(np.nan)
                continue
            s = d[d.f == f]
            app[f].append(s.loc[s.phase == "approach", "count"].sum() / max(s["count"].sum(), 1) * 100)
    l3 = []
    for e in efs:
        p = os.path.join(ctx.csv, f"page_metrics_ef{e}.csv")
        l3.append(l3_mostly_frac(pd.read_csv(p))[0] * 100 if os.path.exists(p) else np.nan)
    fig, axes = plt.subplots(1, 3, figsize=STYLES[st]["wide"], constrained_layout=True)
    ax = axes[0]
    for q, col in ((1, BLUE), (10, ORANGE)):
        ax.plot(efs, conc[q], color=col, marker="o", label=f"top {q}%")
    ax.set_ylabel("% of vector reads\nto the top nodes")
    top = np.nanmax(conc[1] + conc[10])
    ax.set_ylim(0, top * 1.4)  # clear band above the data for the legend (talk-style legend is panel-wide)
    ax.legend(loc="upper right", handlelength=1.2)  # inside the panel: small multiples
    ax = axes[1]
    fcols = {10: AQUA, 20: BLUE, 30: VIOLET}
    for f in fs:
        ax.plot(efs, app[f], color=fcols[f], marker="o", label=f"f = {f}%")
    ax.set_ylabel("Approach-phase share of\nvector reads (%)" + ("" if len(fs) > 1 else f", f = {fs[0]}%"))
    if len(fs) > 1:
        ax.legend(loc="best")
    ax = axes[2]
    ax.plot(efs, l3, color=YELLOW, marker="o")
    ax.set_ylabel("Top-10%-by-H pages\nmostly served by L3 (%)")
    for ax in axes:
        ax.set_xscale("log", base=2)
        ax.set_xticks(efs, [str(e) for e in efs])
        ax.minorticks_off()
        ax.set_xlabel("efSearch")
    title(axes[0], st, "Search behaviour across efSearch")
    return fig


def F4(ctx, st):
    pm = _pm(ctx)
    ms = [m for m in METRICS if m in pm and pm[m].notna().any()]
    if len(ms) < 2:
        raise Skip("fewer than two metrics with data")
    n = len(ms)
    mat = np.array([[al.spearman(pm[a].fillna(0), pm[b].fillna(0)) for b in ms] for a in ms])
    fig, ax = plt.subplots(figsize=STYLES[st]["figsize"] if st == "talk" else (3.4, 3.0), constrained_layout=True)
    vmin = min(0.5, np.floor(np.nanmin(mat) * 10) / 10)
    im = ax.imshow(mat, cmap="Blues", vmin=vmin, vmax=1)
    ax.set_xticks(range(n), ms)
    ax.set_yticks(range(n), ms)
    ax.grid(False)
    for i in range(n):
        for j in range(n):
            ax.text(j, i, f"{mat[i, j]:.2f}", ha="center", va="center", color="white" if mat[i, j] > vmin + 0.6 * (1 - vmin) else INK)
    fig.colorbar(im, ax=ax, label="Spearman ρ over pages")
    title(ax, st, "Do the rankings agree?" + ("" if ctx.ef == 64 else f" (ef {ctx.ef})"))
    return fig


def F5(ctx, st):
    pm = _pm(ctx)
    ms = [m for m in METRICS if m in pm and pm[m].notna().any()]
    targets = [m for m in ("H", "C_hw", "M", "W") if m in ms][: 2 if st == "talk" else 3]
    if not targets:
        raise Skip("no metrics")
    fig, axes = plt.subplots(1, len(targets), figsize=STYLES[st]["wide"], constrained_layout=True, squeeze=False)
    fr = np.array([0.5, 1, 2, 5, 10, 25, 50, 100]) / 100
    arrays, pages = pm["array"].to_numpy(), pm["page_index"].to_numpy()
    for ax, tgt in zip(axes[0], targets):
        for r in ms:
            y = [al.capture(pm[tgt].fillna(0), pm[r].fillna(0), arrays, pages, f) * 100 for f in fr]
            ax.plot(fr * 100, y, color=POLICY_COLOR[r], marker="o", label=f"rank by {r}")
        ax.set_xscale("log")
        ax.set_xlabel("Top % of pages")
        ax.set_ylabel(f"% of {tgt} captured")
    legend(axes[0][-1], st, "lower right")
    title(axes[0][0], st, "Top pages: rankings compared")
    return fig


def F6(ctx, st):
    """Served-from profile: L3, line-fill buffer (LFB), local DRAM, remote DRAM.
    Load-latency sampling uses ldlat = 30 cycles. On the c6420 most sampled
    index loads hit the LFB (line already in flight, e.g. prefetched), so LFB
    has its own segment (Dec 1 23:50 ET); the rest (L1, L2, remote cache) is
    shown in neutral gray as Other."""
    pm = _pm(ctx)
    if "frac_l3" not in pm or pm["frac_l3"].isna().all():
        raise Skip("no served-from data")
    order = al.rank_order(pm["H"].fillna(0).to_numpy(), pm["array"].to_numpy(), pm["page_index"].to_numpy())
    rank_pct = np.empty(len(pm))
    rank_pct[order] = np.arange(len(pm)) / len(pm) * 100
    edges = [(0, 1, "≤1"), (1, 5, "1–5"), (5, 10, "5–10"), (10, 25, "10–25"), (25, 100.01, ">25")]
    runs = [("", "remote")] + ([("_local", "local")] if "frac_l3_local" in pm and pm["frac_l3_local"].notna().any()
                               else [])
    srcs = [("l3", "L3", YELLOW), ("lfb", "Line-fill buffer", VIOLET), ("local_dram", "Local DRAM", ORANGE),
            ("remote_dram", "Remote DRAM", RED)]
    fig, axes = plt.subplots(1, len(runs), figsize=STYLES[st]["wide"], constrained_layout=True, squeeze=False,
                             sharey=True)
    for ax, (suf, name) in zip(axes[0], runs):
        sc = "samples_ldlat" + suf
        bottom = np.zeros(len(edges))
        other = "Other (L1, L2, remote cache)" if st == "paper" else "Other"
        for src, lab, col_ in srcs + [("other", other, NEUTRAL)]:
            vals = []
            for lo, hi, _ in edges:
                m = (rank_pct >= lo) & (rank_pct < hi)
                w = pm.loc[m, sc].fillna(0)
                if src == "other":
                    f = 1 - sum(pm.loc[m, f"frac_{s_}{suf}"].fillna(0) for s_, _, _ in srcs)
                    f = f.where(w > 0, 0)
                else:
                    f = pm.loc[m, f"frac_{src}{suf}"].fillna(0)
                vals.append((f * w).sum() / max(w.sum(), 1))
            vals = np.clip(np.array(vals), 0, None)
            ax.bar([e[2] for e in edges], vals * 100, bottom=bottom * 100, color=col_, label=lab,
                   edgecolor="white", linewidth=1)
            bottom += vals
        if ax is axes[0][0]:
            ax.set_ylabel("% of sampled loads ≥ 30 cycles")
        ax.grid(axis="x", visible=False)
        ax.set_title(f"index {name}", loc="left")
        if st == "talk":
            ax.tick_params(axis="x", labelsize=20)
    fig.supxlabel("Visit-rank bucket (% of pages)")
    axes[0][-1].legend(loc="center left", bbox_to_anchor=(1.0, 0.5))
    if st == "talk":
        fig.suptitle("Where hot pages are served from", x=0.02, ha="left", fontweight="bold", fontsize=32)
    return fig


def F7(ctx, st):
    d = pd.read_csv(need(os.path.join(ctx.csv, e4_csv_name(ctx.ef))))
    d = d[~d.policy.isin(["local", "remote"])]
    if d.empty:
        raise Skip("no policy rows")
    fig, ax = plt.subplots(figsize=STYLES[st]["figsize"], constrained_layout=True)
    for pol in ["random"] + METRICS:
        s = d[d.policy == pol]
        if s.empty:
            continue
        g = s.groupby("budget_pct")["headroom_frac"].agg(["mean", "std"]).reset_index()
        ax.errorbar(g["budget_pct"], g["mean"] * 100, yerr=g["std"] * 100, color=POLICY_COLOR[pol], marker="o",
                    capsize=3, label=POLICY_LABEL[pol], linestyle="--" if pol == "random" else "-")
    ax.set_xticks(sorted(d["budget_pct"].unique()))
    ax.set_xlabel("Fast-memory budget (% of index pages)")
    ax.set_ylabel("Headroom recovered (%)")
    legend(ax, st, "upper left")
    title(ax, st, "Latency recovered at equal budget")
    return fig


def F8(ctx, st):
    d = pd.read_csv(need(os.path.join(ctx.csv, "e1_counters.csv")))
    one = d[d.threads == 1]
    panels = [("mlp", "MLP"), ("aol_cycles", "AOL (cycles)"), ("stall_frac", "L3-miss stall fraction")]
    upi_cols = [c for c in d.columns if c.startswith("unc_upi")]
    multi = d[(d.threads > 1) | d.group.eq("G4")]
    n = len(panels) + (1 if upi_cols and not multi.empty else 0)
    fig, axes = plt.subplots(1, n, figsize=STYLES[st]["wide"], constrained_layout=True)
    efs = sorted(one.ef.dropna().unique())
    w = 0.38
    for ax, (c, lab) in zip(axes, panels):
        for k, pl in enumerate(("local", "remote")):
            g = one[one.placement == pl].groupby("ef")[c].mean().reindex(efs)
            ax.bar(np.arange(len(efs)) + (k - 0.5) * w, g.values, width=w * 0.95, color=PLACEMENT_COLOR[pl],
                   label=pl)
        ax.set_xticks(range(len(efs)), [str(int(e)) for e in efs])
        ax.set_xlabel("efSearch")
        ax.set_ylabel(lab)
        ax.grid(axis="x", visible=False)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="outside upper right", ncol=2)
    if n > len(panels):
        ax = axes[-1]
        g4 = d[d.group == "G4"].copy()
        g4["upi"] = g4[upi_cols].sum(axis=1) / g4.get("nq", 1)
        for pl in ("local", "remote"):
            s = g4[g4.placement == pl].groupby("threads")["upi"].mean()
            ax.plot(s.index, s.values, color=PLACEMENT_COLOR[pl], marker="o", label=pl)
        ax.set_xlabel("Threads")
        ax.set_ylabel("UPI flits per query")
    title(axes[0], st, "MLP, latency and stalls")
    return fig


def F9(ctx, st):
    d = pd.read_csv(need(os.path.join(ctx.csv, f"phase_hist_ef{ctx.ef}.csv")))
    fs = sorted(d.f.unique()) if st == "paper" else [20 if 20 in d.f.unique() else sorted(d.f.unique())[0]]
    fig, axes = plt.subplots(1, len(fs), figsize=STYLES[st]["wide"] if len(fs) > 1 else STYLES[st]["figsize"],
                             constrained_layout=True, squeeze=False)
    for ax, f in zip(axes[0], fs):
        s = d[d.f == f]
        for k, (ph, col) in enumerate((("approach", BLUE), ("converge", ORANGE))):
            p = s[s.phase == ph].sort_values("batch")
            share = p["count"] / max(p["count"].sum(), 1) * 100
            ax.bar(p["batch"] + (k - 0.5) * 0.38, share, width=0.36, color=col, label=ph)
        ax.set_xticks([1, 2, 3, 4])
        ax.set_xlabel("Batch size b")
        ax.set_ylabel("% of vector reads")
        ax.set_title(f"f = {f}%", loc="left")
        ax.grid(axis="x", visible=False)
    legend(axes[0][-1], st, "upper left")
    title(axes[0][0], st, "Batch size by phase")
    return fig


def F10(ctx, st):
    pm = _pm(ctx)
    c = pm[pm.array == "codes"].copy()
    order = al.rank_order(c["H"].to_numpy(), c["array"].to_numpy(), c["page_index"].to_numpy())
    rank = np.empty(len(c))
    rank[order] = np.arange(len(c))
    c["rank_pct"] = (rank + 1) / len(c) * 100
    bins = np.array([0, 0.1, 0.5, 1, 2, 5, 10, 25, 50, 100.001])
    c["bin"] = pd.cut(c["rank_pct"], bins, include_lowest=True)
    fig, ax = plt.subplots(figsize=STYLES[st]["figsize"], constrained_layout=True)
    fcols = {10: AQUA, 20: BLUE, 30: VIOLET}
    for f in (10, 20, 30):
        col = f"approach_share_f{f}"
        if col not in c or c[col].isna().all():
            continue
        g = c.groupby("bin", observed=True)[col].mean()
        x = bins[1:][: len(g)]
        ax.plot(x, g.values * 100, color=fcols[f], marker="o", label=f"f = {f}%")
    ax.set_xscale("log")
    ax.set_xlabel("Codes pages: visit-rank percentile (upper edge)")
    ax.set_ylabel("Approach-phase share of reads (%)")
    legend(ax, st)
    title(ax, st, "Hot pages are read early")
    return fig


FIGURES = {"F1": F1, "F2": F2, "F3": F3, "F4": F4, "F5": F5, "F6": F6, "F7": F7, "F8": F8, "F9": F9, "F10": F10,
           "F11": F11, "F12": F12}
NAMES = {"F1": "F1_chase", "F2": "F2_latency_vs_ef", "F3": "F3_hubness", "F4": "F4_spearman",
         "F5": "F5_capture", "F6": "F6_served_from", "F7": "F7_headroom", "F8": "F8_counters",
         "F9": "F9_batch_by_phase", "F10": "F10_approach_vs_rank", "F11": "F11_spearman_vs_ef",
         "F12": "F12_behaviour_vs_ef"}


class Ctx:
    def __init__(self, a):
        self.csv, self.derived, self.ef = a.csv_dir, a.derived_dir, a.ef


def render(ctx, out_dir, only=None, keys=None, suffix=""):
    made, skipped = [], []
    for key, fn in FIGURES.items():
        if only and key not in only:
            continue
        if keys is not None and key not in keys:
            continue
        for st in ("paper", "talk"):
            cfg = STYLES[st]
            with plt.rc_context({**COMMON_RC, **cfg["rc"]}):
                try:
                    fig = fn(ctx, st)
                except Skip as e:
                    if st == "paper":
                        print(f"plots: skip {key}{suffix}: {e}")
                        skipped.append(key + suffix)
                    break
                if st == "talk":
                    fig.set_size_inches(16, 9)
                d = os.path.join(out_dir, st)
                os.makedirs(d, exist_ok=True)
                path = os.path.join(d, f"{NAMES[key]}{suffix}.{cfg['ext']}")
                fig.savefig(path, dpi=cfg["dpi"])
                plt.close(fig)
                made.append(path)
    print(f"plots: wrote {len(made)} files; skipped {sorted(set(skipped))}")
    return made, skipped


def main(argv=None):
    root = os.path.join(os.path.dirname(__file__), "..")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv-dir", default=os.path.join(root, "results", "csv"))
    ap.add_argument("--derived-dir", default=os.path.join(root, "results", "derived"))
    ap.add_argument("--out-dir", default=os.path.join(root, "figures"))
    ap.add_argument("--ef", type=int, default=64)
    ap.add_argument("--only")
    a = ap.parse_args(argv)
    only = set(a.only.split(",")) if a.only else None
    ctx = Ctx(a)
    made, skipped = render(ctx, a.out_dir, only)
    if a.ef == 64:  # per-ef versions of F4-F7 where that ef's data exists
        for ef in EFS:
            if ef == 64:
                continue
            ctx_e = Ctx(a)
            ctx_e.ef = ef
            m, _ = render(ctx_e, a.out_dir, only, keys=PER_EF, suffix=f"_ef{ef}")
            made += m
    import rank_compare
    rank_compare.write_all(a.csv_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
