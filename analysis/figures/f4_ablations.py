#!/usr/bin/env python3
"""F4: ablations. Gap closed minus H's (points), +-2 SE of the paired difference (SE as in
report_numbers.md section 10), at budgets 1/5/10% (columns).
Row 1, query skew: standard SIFT queries (s = 0, c1-c4) and SIFT-Zipf s = 0.6/0.8/0.99 (c1-c3), recall 0.90.
Row 2, search accuracy: SIFT at recall targets 0.80 / 0.90 / 0.95 (0.90 is c1-c4, the others c1-c3).
Inputs: results/csv/headroom_by_campaign.csv."""
import numpy as np

import style as st

NAME = "f4_ablations"
LINES = ("C_cal", "M", "C_TOR", "C_proxy")
ROWS = [
    ("Query skew (Zipf s)", [("sift_r90", "0\n(standard)"), ("zipf06_r90", "0.6"), ("zipf08_r90", "0.8"),
                             ("zipf099_r90", "0.99")]),
    ("Recall target", [("sift_r80", "0.80"), ("sift_r90", "0.90"), ("sift_r95", "0.95")]),
]


def main():
    cfgs = list(dict.fromkeys(c for _, xs in ROWS for c, _ in xs))
    tab = st.gap_table(cfgs)
    for title, xs in ROWS:
        print(f"\n{title}: difference vs H (points) ± 2 SE")
        print(f"{'x':>12} {'budget':>6} " + " ".join(f"{m:>16}" for m in LINES) + f" {'H gap %':>8}")
        for c, lab in xs:
            for b in st.BUDGETS:
                t = tab[(tab.config == c) & (tab.budget == b)].set_index("metric")
                print(f"{lab.splitlines()[0]:>12} {b:>5}% " +
                      " ".join(f"{t['diff'][m]:+7.2f} ± {2 * t.se[m]:5.2f}" for m in LINES) + f" {t.gap['H']:8.2f}")
    chk = st.Checker(NAME)
    st.check_gaps(chk, tab)
    chk.finish()

    def draw(fig, s):
        axes = fig.subplots(2, 3, sharey="row")
        dodge = np.linspace(-0.09, 0.09, len(LINES))
        for r, (title, xs) in enumerate(ROWS):
            x = np.arange(len(xs))
            for j, b in enumerate(st.BUDGETS):
                ax = axes[r, j]
                for k, m in enumerate(LINES):
                    t = tab[(tab.metric == m) & (tab.budget == b)].set_index("config").loc[[c for c, _ in xs]]
                    ax.errorbar(x + dodge[k], t["diff"], yerr=2 * t.se, color=st.METRIC_COLOR[m], marker="o",
                                ms=3.6 * s, lw=1.3 * s, elinewidth=0.8 * s, capsize=1.5 * s, capthick=0.8 * s,
                                zorder=3, label=st.METRIC_LABEL[m])
                st.zero_line(ax, s, dashed=True)
                ax.set_xticks(x, [lab for _, lab in xs])
                ax.set_xlim(-0.4, len(xs) - 0.6)
                ax.set_xlabel(title)
                if r == 0:
                    ax.set_title(f"{b}% budget", loc="left")
                ax.tick_params(axis="y", labelleft=True)
            axes[r, 0].set_ylabel("Gap closed vs. hotness\n(points)")
        h, lab = axes[0, 0].get_legend_handles_labels()
        fig.legend(h, lab, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=4, columnspacing=1.2,
                   handlelength=1.6, borderaxespad=0)
        fig.tight_layout(rect=(0, 0, 1, 0.99), h_pad=1.0 * s, w_pad=0.8 * s)

    st.save(NAME, draw, st.DOUBLE, 4.6)


if __name__ == "__main__":
    main()
