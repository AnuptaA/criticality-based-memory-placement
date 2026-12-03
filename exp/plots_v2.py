#!/usr/bin/env python3
"""Figures for the morning plan v2 (A, 2026-12-02 morning); paper (PDF) and talk (PNG).

  V1_budget_sweep_<W>   headroom recovered vs budget (1-25%), one line per policy
  V2_calibration        w(a) (us saved per remote miss) per array and workload, +-1 se
  V3_workloads          headroom difference vs H at 1% and 5% per policy, across workloads
  V4_captured_<W>       headroom vs captured share of M_long remote misses, per list
  V5_cache_filter       codes misses per visit by H bucket, across workloads
  V6_contention         16-thread batched: headroom (time per query from qps) at 1/5/25%
  V8_contention_vs_H    16 threads (evening subset e4c2): headroom difference vs H per policy, +-1 se (item 2-3)
  V7_value_per_access   value per access v = r x w by H-rank bucket and array, relative to the mean (item 1)

Inputs: results/csv/v2/<W>/{e4v2_summary,a1_a2_lists,metrics_v2.csv(.manifest.json),a3_cache,e4c_summary}.csv
Usage: plots_v2.py [--workloads sift,zipf099,...] [--out-dir figures]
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
import plots as P  # noqa: E402

REPO = os.environ.get("VPA_REPO") or os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WL_LABEL = {"sift": "SIFT uniform", "zipf099": "SIFT Zipf 0.99", "zipf06": "SIFT Zipf 0.6", "gist": "GIST uniform",
            "gist_zipf099": "GIST Zipf 0.99", "zipf08": "SIFT Zipf 0.8"}
PCOL = {"H": P.BLUE, "C_proxy": P.ORANGE, "M_long": P.AQUA, "H_cache": P.YELLOW, "C_hw_long": P.MAGENTA, "B": P.GREEN,
        "C_cal": P.VIOLET, "H_thin_s1": P.RED, "random": P.NEUTRAL, "C_cal16": P.MAGENTA}
PLAB = {"H": "Hotness H", "C_proxy": "Proxy C_proxy", "M_long": "Miss count M_long", "H_cache": "Cache-aware H_cache",
        "C_hw_long": "HW criticality C_hw_long", "B": "Bytes moved B", "C_cal": "Calibrated C_cal",
        "H_thin_s1": "Thinned hotness H_thin", "random": "Random",
        "C_cal16": "Load-aware C_cal16"}
ORDER = ["random", "H", "H_thin_s1", "H_cache", "B", "C_proxy", "M_long", "C_hw_long", "C_cal"]
WCOL = [P.BLUE, P.ORANGE, P.AQUA, P.YELLOW, P.MAGENTA]


def cw(w):
    return os.path.join(REPO, "results", "csv", "v2", w)


def have(w, f):
    return os.path.exists(os.path.join(cw(w), f))


def V1(w, st):
    s = pd.read_csv(P.need(os.path.join(cw(w), "e4v2_summary.csv")))
    fig, ax = plt.subplots(figsize=P.STYLES[st]["figsize"], constrained_layout=True)
    for p in ORDER:
        d = s[s.policy == p].sort_values("budget_pct")
        if d.empty:
            continue
        ax.errorbar(d.budget_pct, 100 * d.headroom, yerr=100 * d.headroom_sd, color=PCOL[p], marker="o",
                    ls="--" if p in ("random", "H_thin_s1") else "-", label=PLAB[p], capsize=2)
    ax.set_xscale("log")
    ax.set_xticks([1, 2, 5, 10, 25], ["1", "2", "5", "10", "25"])
    ax.minorticks_off()
    ax.set_xlabel("Fast-memory budget (% of index pages)")
    ax.set_ylabel("Headroom recovered (%)")
    P.legend(ax, st, "upper left")
    P.title(ax, st, f"{WL_LABEL.get(w, w)}: latency recovered vs budget")
    return fig


def V2(ws, st):
    rows = []
    for w in ws:
        if not have(w, "metrics_v2.csv"):
            continue
        cal = al.load_json(os.path.join(cw(w), "metrics_v2.csv.manifest.json")).get("calibration")
        if cal:
            for a in al.RANKED_ARRAYS:
                rows.append({"w": w, "array": a, "v": cal["w"][a]["w_us_per_miss"] * 1e3,
                             "se": cal["w"][a]["w_se_us_per_miss"] * 1e3})
    if not rows:
        raise P.Skip("no calibration")
    d = pd.DataFrame(rows)
    fig, ax = plt.subplots(figsize=P.STYLES[st]["figsize"], constrained_layout=True)
    W = list(dict.fromkeys(d.w))
    x = np.arange(3)
    bw = 0.8 / len(W)
    for i, w in enumerate(W):
        e = d[d.w == w].set_index("array").loc[list(al.RANKED_ARRAYS)]
        ax.bar(x + (i - (len(W) - 1) / 2) * bw, e.v, bw * 0.92, yerr=e.se, color=WCOL[i % 5], capsize=2,
               label=WL_LABEL.get(w, w))
    ax.set_xticks(x, list(al.RANKED_ARRAYS))
    ax.set_ylabel("Latency saved per remote miss (ns)")
    ax.grid(axis="x", visible=False)
    P.legend(ax, st, "upper right")
    P.title(ax, st, "Calibration: what one remote miss costs, by array")
    return fig


def V3(ws, st):
    rows = []
    for w in ws:
        if not have(w, "e4v2_summary.csv"):
            continue
        s = pd.read_csv(os.path.join(cw(w), "e4v2_summary.csv"))
        for b in (1, 5):
            h = s[(s.policy == "H") & (s.budget_pct == b)].headroom
            for p in ORDER:
                if p == "H":
                    continue
                v = s[(s.policy == p) & (s.budget_pct == b)].headroom
                if len(v) and len(h):
                    rows.append({"w": w, "b": b, "p": p, "d": 100 * (float(v.iloc[0]) - float(h.iloc[0]))})
    if not rows:
        raise P.Skip("no e4v2 summaries")
    d = pd.DataFrame(rows)
    fig, axes = plt.subplots(1, 2, figsize=P.STYLES[st]["wide"], constrained_layout=True, sharey=True)
    W = list(dict.fromkeys(d.w))
    pols = [p for p in ORDER if p != "H" and p in set(d.p)]
    for ax, b in zip(axes, (1, 5)):
        x = np.arange(len(pols))
        bw = 0.8 / len(W)
        for i, w in enumerate(W):
            e = d[(d.w == w) & (d.b == b)].set_index("p").reindex(pols)
            ax.bar(x + (i - (len(W) - 1) / 2) * bw, e.d, bw * 0.92, color=WCOL[i % 5], label=WL_LABEL.get(w, w))
        ax.axhline(0, color=P.INK2, lw=0.8)
        ax.set_xticks(x, [p.replace("_s1", "") for p in pols], rotation=45, ha="right")
        ax.set_title(f"budget {b}%", loc="left")
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("Headroom minus H's (points)")
    P.legend(axes[1], st, "lower right")
    if st == "talk":
        fig.suptitle("Policies vs hotness, by workload", x=0.02, ha="left", fontweight="bold")
    return fig


def V4(w, st):
    d = pd.read_csv(P.need(os.path.join(cw(w), "a1_a2_lists.csv")))
    s = pd.read_csv(P.need(os.path.join(cw(w), "e4v2_summary.csv")))
    d = d[(d.policy != "random") | (d.seed == 0)].merge(s[["policy", "budget_pct", "headroom"]],
                                                        on=["policy", "budget_pct"])
    fig, ax = plt.subplots(figsize=P.STYLES[st]["figsize"], constrained_layout=True)
    for p in ORDER:
        e = d[d.policy == p]
        if len(e):
            ax.plot(100 * e.captured_M_long, 100 * e.headroom, "o", color=PCOL[p], label=PLAB[p])
    ok = d[["captured_M_long", "headroom"]].dropna()
    if len(ok) >= 3:
        k, c = np.polyfit(ok.captured_M_long, ok.headroom, 1)
        xs = np.linspace(0, ok.captured_M_long.max(), 10)
        ax.plot(100 * xs, 100 * (k * xs + c), color=P.INK2, lw=1, ls=":")
    ax.set_xlabel("Remote misses captured (% of M_long)")
    ax.set_ylabel("Headroom recovered (%)")
    P.legend(ax, st, "upper left")
    P.title(ax, st, f"{WL_LABEL.get(w, w)}: headroom tracks captured misses")
    return fig


def V5(ws, st):
    rows = []
    for w in ws:
        if have(w, "a3_cache.csv"):
            a = pd.read_csv(os.path.join(cw(w), "a3_cache.csv"))
            a = a[a.array == "codes"]
            for _, r in a.iterrows():
                rows.append({"w": w, "bucket": r.bucket, "m": r.misses_per_visit})
    if not rows:
        raise P.Skip("no a3")
    d = pd.DataFrame(rows)
    fig, ax = plt.subplots(figsize=P.STYLES[st]["figsize"], constrained_layout=True)
    B = ["top 0.1%", "0.1-1%", "1-5%", "5-10%", "10-25%", "rest"]
    for i, w in enumerate(dict.fromkeys(d.w)):
        e = d[d.w == w].set_index("bucket").reindex(B)
        ax.plot(range(len(B)), e.m, marker="o", color=WCOL[i % 5], label=WL_LABEL.get(w, w))
    ax.set_xticks(range(len(B)), B, rotation=30, ha="right")
    ax.set_xlabel("H-rank bucket (codes pages)")
    ax.set_ylabel("Remote misses per vector read")
    P.legend(ax, st, "lower right")
    P.title(ax, st, "Cache filtering is confined to the hottest pages")
    return fig


def V6(ws, st):
    rows = []
    for w in ws:
        if have(w, "e4c_summary.csv"):
            s = pd.read_csv(os.path.join(cw(w), "e4c_summary.csv"))
            s["w"] = w
            rows.append(s)
    if not rows:
        raise P.Skip("no contention data")
    d = pd.concat(rows)
    W = list(dict.fromkeys(d.w))
    fig, axes = plt.subplots(1, len(W), figsize=P.STYLES[st]["wide"], constrained_layout=True, sharey=True,
                             squeeze=False)
    for ax, w in zip(axes[0], W):
        for p in ORDER:
            e = d[(d.w == w) & (d.policy == p)].sort_values("budget_pct")
            if len(e):
                ax.plot(e.budget_pct, 100 * e.headroom, marker="o", color=PCOL[p], label=PLAB[p],
                        ls="--" if p in ("random", "H_thin_s1") else "-")
        ax.set_xscale("log")
        ax.set_xticks([1, 5, 25], ["1", "5", "25"])
        ax.minorticks_off()
        ax.set_xlabel("Budget (%)")
        ax.set_title(WL_LABEL.get(w, w), loc="left")
    axes[0][0].set_ylabel("Headroom recovered, 16 threads (%)")
    P.legend(axes[0][-1], st, "upper left")
    return fig


def V8(ws, st):
    rows = []
    for w in ws:
        if have(w, "e4c2_predictions.csv"):
            q = pd.read_csv(os.path.join(cw(w), "e4c2_predictions.csv"))
            q["w"] = w
            rows.append(q[q.b == "H"])
    if not rows:
        raise P.Skip("no e4c2 data")
    d = pd.concat(rows)
    W = list(dict.fromkeys(d.w))
    fig, axes = plt.subplots(1, len(W), figsize=P.STYLES[st]["wide"], constrained_layout=True, sharey=True,
                             squeeze=False)
    seen = set()
    for ax, w in zip(axes[0], W):
        pols = [p for p in ("M_long", "C_cal", "C_cal16") if p in set(d[d.w == w].a)]
        for i, p in enumerate(pols):
            e = d[(d.w == w) & (d.a == p)].sort_values("budget_pct")
            x = np.arange(len(e)) + (i - (len(pols) - 1) / 2) * 0.22
            ax.errorbar(x, 100 * e.diff_headroom, yerr=100 * e.se, color=PCOL[p], marker="o", ls="none", capsize=3,
                        label=None if p in seen else PLAB[p])
            seen.add(p)
            ax.set_xticks(np.arange(len(e)), [f"{b:g}" for b in e.budget_pct])
        ax.axhline(0, color=P.NEUTRAL, lw=1)
        ax.set_xlabel("Budget (%)")
        ax.set_title(WL_LABEL.get(w, w), loc="left")
    axes[0][0].set_ylabel("Headroom minus H, 16 threads (pts)")
    fig.legend(loc="outside upper center", ncol=3, frameon=False)
    return fig


def V7(ws, st):
    f = os.path.join(REPO, "results", "csv", "v2", "value_per_access.csv")
    c = pd.read_csv(P.need(f))
    sp = pd.read_csv(P.need(os.path.join(REPO, "results", "csv", "v2", "value_spread.csv")))
    sp = sp[sp.workload.isin(ws)]
    if sp.empty:
        raise P.Skip("no value_per_access rows")
    n = len(sp)
    nc = min(n, 3)
    nr = -(-n // nc)
    fs = P.STYLES[st]["figsize"]
    fig, axes = plt.subplots(nr, nc, figsize=(fs[0] * 1.6, fs[1] * 0.9 * nr), sharey=True, sharex=True,
                             constrained_layout=True, squeeze=False)
    for ax in axes.flat[n:]:
        ax.set_visible(False)
    B = ["top 0.1%", "0.1-1%", "1-5%", "5-10%", "10-25%", "rest"]
    acol = {"codes": P.BLUE, "neighbors": P.ORANGE, "offsets": P.AQUA}
    for ax, (_, r) in zip(axes.flat, sp.iterrows()):
        g = c[(c.workload == r.workload) & (c.weights == r.weights)]
        for a in al.RANKED_ARRAYS:
            e = g[g.array == a].set_index("bucket").reindex(B)
            ax.plot(range(len(B)), e.v / r.mean_v, marker="o", color=acol[a], label=a if ax is axes.flat[0] else None)
        ax.set_yscale("log")
        ax.axhline(1, color=P.NEUTRAL, lw=1, ls=":")
        ax.set_xticks(range(len(B)), ["0.1", "1", "5", "10", "25", "rest"])
        th = "1 thread" if r.weights == "w1" else "16 threads"
        ax.set_title(f"{WL_LABEL.get(r.workload, r.workload)}, {th}\narrays {r.array_ratio:.1f}x, codes tail {r.codes_tail_ratio:.1f}x",
                     loc="left", fontsize="small")
    fig.supylabel("Value per access / workload mean (log)")
    fig.supxlabel("H-rank bucket within array (bucket upper edge, top %)")
    fig.legend(loc="outside upper center", ncol=3, frameon=False)
    return fig


def save(fig, st, name, out):
    cfg = P.STYLES[st]
    if st == "talk":
        fig.set_size_inches(16, 9)
    d = os.path.join(out, st)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{name}.{cfg['ext']}")
    fig.savefig(path, dpi=cfg["dpi"])
    plt.close(fig)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workloads", default="sift,zipf099,zipf06,gist,gist_zipf099")
    ap.add_argument("--out-dir", default=os.path.join(REPO, "figures"))
    a = ap.parse_args(argv)
    ws = [w for w in a.workloads.split(",") if os.path.isdir(cw(w))]
    jobs = [(f"V1_budget_sweep_{w}", V1, w) for w in ws] + [(f"V4_captured_{w}", V4, w) for w in ws]
    jobs += [("V2_calibration", V2, ws), ("V3_workloads", V3, ws), ("V5_cache_filter", V5, ws), ("V6_contention", V6, ws),
             ("V7_value_per_access", V7, ws), ("V8_contention_vs_H", V8, ws)]
    made, skipped = [], []
    for name, fn, arg in jobs:
        for st in ("paper", "talk"):
            with plt.rc_context({**P.COMMON_RC, **P.STYLES[st]["rc"]}):
                try:
                    made.append(save(fn(arg, st), st, name, a.out_dir))
                except P.Skip as e:
                    if st == "paper":
                        skipped.append(f"{name}: {e}")
                    break
    print(f"plots_v2: wrote {len(made)} files; skipped {skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
