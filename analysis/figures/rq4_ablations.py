#!/usr/bin/env python3
"""RQ4, ablations: gap closed minus H's (points) for the five non-H metrics, +-2 SE of the paired difference
(SE as in report_numbers.md section 10), at budgets 1/5/10% (columns).
Row 1, query skew: standard SIFT queries (s = 0, rep1-rep4) and SIFT-Zipf s = 0.6/0.8/0.99 (rep1-rep3), recall 0.90.
Row 2, search accuracy: SIFT at recall targets 0.80 / 0.90 / 0.95 (0.90 is rep1-rep4, the others rep1-rep3).
Inputs: results/final/csv/headroom_by_campaign.csv."""
import numpy as np

import style as st

NAME = "rq4_ablations"
LINES = st.NON_H
# (row title, x-axis label, [(config, tick label)])
ROWS = [
    ("Query skew (SIFT, recall target 0.90)", "Query skew (Zipf s)",
     [("sift_r90", "0 (none)"), ("zipf06_r90", "0.6"), ("zipf08_r90", "0.8"), ("zipf099_r90", "0.99")]),
    ("Search accuracy (SIFT, standard queries, no skew)", "Recall target",
     [("sift_r80", "0.80"), ("sift_r90", "0.90"), ("sift_r95", "0.95")]),
]


def main():
    cfgs = list(dict.fromkeys(c for _, _, xs in ROWS for c, _ in xs))
    tab = st.gap_table(cfgs)
    for title, _, xs in ROWS:
        print(f"\n{title}: difference vs H (points) ± 2 SE")
        print(f"{'x':>12} {'budget':>6} " + " ".join(f"{m:>16}" for m in LINES) + f" {'H gap %':>8}")
        for c, lab in xs:
            for b in st.BUDGETS:
                t = tab[(tab.config == c) & (tab.budget == b)].set_index("metric")
                print(f"{lab:>12} {b:>5}% " +
                      " ".join(f"{t['diff'][m]:+7.2f} ± {2 * t.se[m]:5.2f}" for m in LINES) + f" {t.gap['H']:8.2f}")
    chk = st.Checker(NAME)
    st.check_gaps(chk, tab)
    chk.finish()

    def draw(fig, s):
        fig.set_layout_engine("constrained", h_pad=0.04 * s, w_pad=0.04 * s, hspace=0.06, wspace=0.04)
        rows = fig.subfigures(2, 1, hspace=0.04)
        dodge = np.linspace(-0.12, 0.12, len(LINES))
        handles = None
        for r, (sub, (title, xlabel, xs)) in enumerate(zip(rows, ROWS)):
            sub.suptitle(title, x=0.0, ha="left", fontweight="bold", fontsize=st.PRINT_PT * s)
            axes = sub.subplots(1, 3, sharey=True)
            x = np.arange(len(xs))
            for j, b in enumerate(st.BUDGETS):
                ax = axes[j]
                for k, m in enumerate(LINES):
                    t = tab[(tab.metric == m) & (tab.budget == b)].set_index("config").loc[[c for c, _ in xs]]
                    ax.errorbar(x + dodge[k], t["diff"], yerr=2 * t.se, color=st.METRIC_COLOR[m], marker="o",
                                ms=3.6 * s, lw=1.3 * s, elinewidth=0.8 * s, capsize=1.5 * s, capthick=0.8 * s,
                                zorder=3, label=st.METRIC_LABEL[m])
                st.zero_line(ax, s, dashed=True)
                ax.set_xticks(x, [lab for _, lab in xs])
                ax.set_xlim(-0.4, len(xs) - 0.6)
                ax.set_xlabel(xlabel)
                ax.set_title(f"{b}% budget", loc="left", fontweight="normal")
                ax.tick_params(axis="y", labelleft=True)
            axes[0].set_ylabel("Gap closed vs. hotness\n(points)")
            if handles is None:
                handles = axes[0].get_legend_handles_labels()
        fig.legend(*handles, loc="outside upper center", ncol=5, columnspacing=1.2, handlelength=1.6)

    st.save(NAME, draw, st.DOUBLE, 4.6)


if __name__ == "__main__":
    main()
