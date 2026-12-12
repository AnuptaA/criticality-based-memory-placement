#!/usr/bin/env python3
"""Figures from the analysis CSVs only (PDF + PNG, <out>/<topic>/<name>.{pdf,png}; default <campaign dir>/figures).

Reads <campaign dir>/csv/*.csv (default; results/final/reps/rep<k>/ or results/campaigns/<id>/) or, with --aggregate,
results/final/csv/*.csv (mean over repetitions). A missing input skips that figure.

  placement/headroom_<config>      headroom vs budget per policy (± standard error)
  placement/headroom_all           one panel per main configuration
  value/value_per_access           (M/H) x w(a) by array and H bucket: SIFT, GIST, SIFT-Zipf-0.99
  value/misses_per_access_<config> M/H by array and H bucket
  ranking/rank_agreement_<config>  Spearman matrix of the signals
  captured/captured_share_<config> share of total C_cal captured vs budget (log)
  captured/headroom_vs_captured    measured headroom vs captured C_cal share (1/5/10%) with fit
  counters/counters                all-local vs all-remote stall share, latency, MLP, AOL
  ablation/ablation_skew           difference vs H across Zipf s (1/5/10%)
  ablation/ablation_recall         difference vs H across recall targets (1/5/10%)
  setup/chase                      pointer-chase latency local vs remote
"""
import argparse
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workloads as wl  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
# Fixed categorical order (validated palette); bounds and other references in neutral gray.
COLORS = {"H": "#257de0", "C_proxy": "#f47230", "M": "#00b894", "C_cal": "#f2a600", "C_TOR": "#ee7fac", "C_core": "#6a4ce2"}
POLICIES = list(COLORS)
GRAY, INK, GRID = "#8a8f98", "#2b2f36", "#e3e5e8"
ARRAY_STYLE = {"codes": ("o", "-"), "neighbors": ("s", "--"), "offsets": ("^", ":")}
BUCKETS = ["top 0.1%", "top 1%", "top 10%", "rest"]
LABEL = {"sift_r90": "SIFT", "gist_r90": "GIST", "zipf099_r90": "SIFT-Zipf 0.99", "zipf08_r90": "SIFT-Zipf 0.8",
         "zipf06_r90": "SIFT-Zipf 0.6", "sift_r80": "SIFT, recall 0.80", "sift_r95": "SIFT, recall 0.95"}


def style():
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": GRAY, "axes.labelcolor": INK, "xtick.color": INK,
                         "ytick.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
                         "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
                         "lines.linewidth": 2, "lines.markersize": 6, "figure.dpi": 100, "savefig.bbox": "tight"})


class Out:
    def __init__(self, root):
        self.root, self.made = root, []

    def save(self, fig, topic, name):
        d = os.path.join(self.root, topic)
        os.makedirs(d, exist_ok=True)
        for ext in ("pdf", "png"):
            fig.savefig(os.path.join(d, f"{name}.{ext}"), dpi=200 if ext == "png" else None)
        plt.close(fig)
        self.made.append(f"{topic}/{name}")


def load(src, name):
    p = os.path.join(src, name)
    return pd.read_csv(p) if os.path.exists(p) else None


def headroom(out, hd):
    if hd is None:
        return
    for cfg, g in hd.groupby("config"):
        fig, ax = plt.subplots(figsize=(4.2, 3))
        headroom_panel(ax, g)
        ax.set_title(LABEL.get(cfg, cfg), color=INK)
        ax.legend(loc="upper left", fontsize=8)
        out.save(fig, "placement", f"headroom_{cfg}")
    main = [c for c in ("sift_r90", "gist_r90") if c in set(hd.config)]
    if main:
        fig, axs = plt.subplots(1, len(main), figsize=(4.2 * len(main), 3), squeeze=False)
        for ax, c in zip(axs[0], main):
            headroom_panel(ax, hd[hd.config == c])
            ax.set_title(LABEL.get(c, c), color=INK)
        axs[0][0].legend(loc="upper left", fontsize=8)
        out.save(fig, "placement", "headroom_all")


def headroom_panel(ax, g):
    for p in POLICIES:
        x = g[g.policy == p].sort_values("budget_pct")
        if x.empty:
            continue
        ax.errorbar(x.budget_pct, 100 * x.headroom, yerr=100 * x.headroom_se.fillna(0), color=COLORS[p], marker="o",
                    capsize=3, label=p)
    ax.set_xlabel("fast-memory budget (% of index pages)")
    ax.set_ylabel("headroom recovered (%)")
    ax.set_xticks([1, 5, 10])


def value_per_access(out, v, col="value_per_access_us", name="value_per_access", ylabel="value per access (µs)"):
    if v is None or col not in v:
        return
    cfgs = [c for c in ("sift_r90", "gist_r90", "zipf099_r90") if c in set(v.config)]
    if not cfgs:
        return
    fig, axs = plt.subplots(1, len(cfgs), figsize=(3.6 * len(cfgs), 3), squeeze=False, sharey=False)
    for ax, c in zip(axs[0], cfgs):
        g = v[v.config == c]
        for a, (m, ls) in ARRAY_STYLE.items():
            x = g[g.array == a].set_index("bucket").reindex(BUCKETS)
            ax.plot(range(len(BUCKETS)), x[col], marker=m, linestyle=ls, color=INK, label=a)
        ax.set_xticks(range(len(BUCKETS)), BUCKETS, rotation=20)
        ax.set_title(LABEL.get(c, c), color=INK)
        ax.set_xlabel("pages by H rank (within array)")
    axs[0][0].set_ylabel(ylabel)
    axs[0][0].legend(fontsize=8)
    out.save(fig, "value", name)


def misses(out, m):
    if m is None:
        return
    for cfg, g in m.groupby("config"):
        fig, ax = plt.subplots(figsize=(4, 3))
        for a, (mk, ls) in ARRAY_STYLE.items():
            x = g[g.array == a].set_index("bucket").reindex(BUCKETS)
            ax.plot(range(len(BUCKETS)), x.misses_per_access, marker=mk, linestyle=ls, color=INK, label=a)
        ax.set_xticks(range(len(BUCKETS)), BUCKETS, rotation=20)
        ax.set_ylabel("remote misses per access")
        ax.set_title(LABEL.get(cfg, cfg), color=INK)
        ax.legend(fontsize=8)
        out.save(fig, "value", f"misses_per_access_{cfg}")


def ranking(out, ra):
    if ra is None:
        return
    for cfg, g in ra.groupby("config"):
        # placed policies, then the rank-only C_TOR_aol (M x AOL_rem) when present
        sig = [p for p in list(POLICIES) + ["C_TOR_aol"] if p in set(g.signal_a) | set(g.signal_b)]
        mat = np.eye(len(sig))
        for r in g.itertuples():
            i, j = sig.index(r.signal_a), sig.index(r.signal_b)
            mat[i, j] = mat[j, i] = r.spearman
        fig, ax = plt.subplots(figsize=(3.4 + 0.4 * max(0, len(sig) - 5), 3 + 0.4 * max(0, len(sig) - 5)))
        im = ax.imshow(mat, vmin=0, vmax=1, cmap="Blues")
        ax.set_xticks(range(len(sig)), sig, rotation=30)
        ax.set_yticks(range(len(sig)), sig)
        ax.grid(False)
        for i in range(len(sig)):
            for j in range(len(sig)):
                ax.text(j, i, f"{mat[i, j]:.2f}", ha="center", va="center", fontsize=7,
                        color="white" if mat[i, j] > 0.6 else INK)
        fig.colorbar(im, ax=ax, shrink=0.8, label="Spearman")
        ax.set_title(LABEL.get(cfg, cfg), color=INK)
        out.save(fig, "ranking", f"rank_agreement_{cfg}")


def captured(out, cs, hv):
    if cs is not None:
        for cfg, g in cs[cs.metric == "C_cal"].groupby("config"):
            fig, ax = plt.subplots(figsize=(4, 3))
            for p in POLICIES:
                x = g[g.policy == p].sort_values("budget_pct")
                if not x.empty:
                    ax.plot(x.budget_pct, 100 * x.captured, color=COLORS[p], label=p)
            ax.set_xscale("log")
            ax.set_xlabel("budget (% of index pages, log)")
            ax.set_ylabel("share of total C_cal captured (%)")
            ax.set_title(LABEL.get(cfg, cfg), color=INK)
            ax.legend(fontsize=8)
            out.save(fig, "captured", f"captured_share_{cfg}")
    if hv is not None and not hv.empty:
        cfgs = list(dict.fromkeys(hv.config))
        fig, axs = plt.subplots(1, len(cfgs), figsize=(3.4 * len(cfgs), 3), squeeze=False)
        for ax, c in zip(axs[0], cfgs):
            g = hv[hv.config == c]
            for p in POLICIES:
                x = g[g.policy == p]
                if not x.empty:
                    ax.scatter(100 * x.captured, 100 * x.headroom, color=COLORS[p], label=p, s=30, zorder=3)
            xs = np.linspace(0, g.captured.max(), 10)
            ax.plot(100 * xs, 100 * (g.fit_slope.iloc[0] * xs + g.fit_intercept.iloc[0]), color=GRAY, linewidth=1)
            ax.set_title(f"{LABEL.get(c, c)} (R² {g.fit_r2.iloc[0]:.3f})", color=INK)
            ax.set_xlabel("captured C_cal share (%)")
        axs[0][0].set_ylabel("headroom recovered (%)")
        axs[0][0].legend(fontsize=8)
        out.save(fig, "captured", "headroom_vs_captured")


def counters(out, cn):
    if cn is None:
        return
    cn = cn[cn.placement.isin(["local", "remote"])]
    cols = [("stall_share", "stall share"), ("latency_cycles", "latency (cycles)"), ("mlp", "MLP"),
            ("aol_cycles", "AOL (cycles)")]
    cols = [c for c in cols if c[0] in cn]
    if cn.empty or not cols:
        return
    cfgs = list(dict.fromkeys(cn.config))
    fig, axs = plt.subplots(1, len(cols), figsize=(2.6 * len(cols), 2.8))
    w = 0.38
    for ax, (c, lab) in zip(np.atleast_1d(axs), cols):
        for k, (pl, col) in enumerate((("local", "#c9cdd3"), ("remote", INK))):
            v = [cn[(cn.config == x) & (cn.placement == pl)][c].mean() for x in cfgs]
            ax.bar(np.arange(len(cfgs)) + (k - 0.5) * w, v, w * 0.92, color=col, label=f"all {pl}")
        ax.set_xticks(range(len(cfgs)), [LABEL.get(x, x) for x in cfgs], rotation=20)
        ax.set_title(lab, color=INK)
    np.atleast_1d(axs)[0].legend(fontsize=8)
    out.save(fig, "counters", "counters")


def ablation(out, df, key, name, xlabel):
    if df is None or df.empty:
        return
    fig, axs = plt.subplots(1, 3, figsize=(9.5, 2.8), sharey=True)
    for ax, b in zip(axs, (1, 5, 10)):
        g = df[(df.budget_pct == b) & (df.policy != "H")]
        for p in POLICIES[1:]:
            x = g[g.policy == p].sort_values(key)
            if not x.empty:
                ax.errorbar(x[key], 100 * x.diff_vs_H, yerr=100 * x.diff_vs_H_se.fillna(0), color=COLORS[p],
                            marker="o", capsize=3, label=p)
        ax.axhline(0, color=GRAY, linewidth=1)
        xs = sorted(df[key].dropna().unique())
        ax.set_xticks(xs, [f"{x:g}" for x in xs])
        if len(xs) == 1:
            ax.set_xlim(xs[0] - 0.5, xs[0] + 0.5)
        ax.set_title(f"budget {b}%", color=INK)
        ax.set_xlabel(xlabel)
    axs[0].set_ylabel("headroom − H (points)")
    axs[0].legend(fontsize=8)
    out.save(fig, "ablation", name)


def chase(out, ch):
    if ch is None or ch.empty:
        return
    r = ch.iloc[0]
    fig, ax = plt.subplots(figsize=(3, 2.6))
    ax.bar(["local", "remote"], [r.local_ns, r.remote_ns], color=["#c9cdd3", INK], width=0.6)
    for i, v in enumerate((r.local_ns, r.remote_ns)):
        ax.text(i, v, f"{v:.0f} ns", ha="center", va="bottom", color=INK)
    ax.set_ylabel("load latency (ns)")
    ax.set_title(f"pointer chase (ratio {r.ratio:.2f})", color=INK)
    out.save(fig, "setup", "chase")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", default="rep1")
    ap.add_argument("--aggregate", action="store_true", help="read results/final/csv (all repetitions)")
    ap.add_argument("--src", help="CSV directory (overrides --campaign/--aggregate)")
    ap.add_argument("--out", help="default: <campaign dir>/figures, or results/final/figures with --aggregate")
    a = ap.parse_args(argv)
    src = a.src or (os.path.join(REPO, "results", "final", "csv") if a.aggregate
                    else os.path.join(wl.campaign_dir(a.campaign), "csv"))
    a.out = a.out or (os.path.join(REPO, "results", "final", "figures") if a.aggregate
                      else os.path.join(wl.campaign_dir(a.campaign), "figures"))
    style()
    out = Out(a.out)
    headroom(out, load(src, "headroom.csv"))
    value_per_access(out, load(src, "value_per_access.csv"))
    v = load(src, "value_per_access.csv")
    if v is not None and "value_per_access_aol" in v and v.value_per_access_aol.notna().any():
        value_per_access(out, v, "value_per_access_aol", "value_per_access_aol", "value per access (AOL_rem cycles)")
    misses(out, load(src, "misses_per_access.csv"))
    ranking(out, load(src, "rank_agreement.csv"))
    captured(out, load(src, "captured_share.csv"), load(src, "headroom_vs_captured.csv"))
    counters(out, load(src, "counters.csv"))
    ablation(out, load(src, "ablation_skew.csv"), "zipf_s", "ablation_skew", "Zipf s (0 = uniform)")
    ablation(out, load(src, "ablation_recall.csv"), "target", "ablation_recall", "target recall@10")
    chase(out, load(src, "chase.csv"))
    print(f"figures: {len(out.made)} written to {a.out} ({', '.join(out.made)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
