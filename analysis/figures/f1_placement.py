#!/usr/bin/env python3
"""F1: placement vs hotness. SIFT and GIST at recall 0.90, budgets 1/5/10%: gap closed by C_cal, M, C_TOR
and C_proxy minus gap closed by H (points), +-2 SE of the paired difference (SE as in report_numbers.md
section 10). Inputs: results/csv/headroom_by_campaign.csv (c1-c4)."""
import numpy as np

import style as st

NAME = "f1_placement"
CFGS = ("sift_r90", "gist_r90")
BARS = ("C_cal", "M", "C_TOR", "C_proxy")


def main():
    tab = st.gap_table(CFGS)
    print(f"{'config':9} {'metric':8} {'budget':>6} {'gap %':>7} {'vs H':>7} {'2 SE':>6} campaigns")
    for r in tab.itertuples():
        print(f"{r.config:9} {r.metric:8} {r.budget:>5}% {r.gap:7.2f} {r.diff:+7.2f} {2 * r.se:6.2f} {r.campaigns}")
    chk = st.Checker(NAME)
    st.check_gaps(chk, tab)
    chk.finish()

    def draw(fig, s):
        axes = fig.subplots(1, 2)
        w = 0.19
        for ax, cfg in zip(axes, CFGS):
            t = tab[tab.config == cfg]
            x = np.arange(len(st.BUDGETS))
            for i, m in enumerate(BARS):
                d = t[t.metric == m].set_index("budget").loc[list(st.BUDGETS)]
                ax.bar(x + (i - 1.5) * w, d["diff"], w * 0.92, color=st.METRIC_COLOR[m], zorder=2)
                ax.errorbar(x + (i - 1.5) * w, d["diff"], yerr=2 * d.se, fmt="none", ecolor=st.INK,
                            elinewidth=0.7 * s, capsize=1.6 * s, capthick=0.7 * s, zorder=3)
            hgap = t[t.metric == "H"].set_index("budget").gap
            ax.set_xticks(x, [f"{b}%\nH closes {hgap[b]:.0f}%" for b in st.BUDGETS])
            ax.tick_params(axis="x", length=0)
            st.zero_line(ax, s)
            ax.set_title(f"{st.CONFIG_LABEL[cfg]} (recall 0.90)", loc="left")
            ax.set_xlabel("Fast-tier budget (share of index pages)")
        axes[0].set_ylabel("Gap closed vs. hotness (points)")
        st.bar_legend(fig, BARS, st.METRIC_COLOR, st.METRIC_LABEL, s, ncol=4)
        fig.tight_layout(rect=(0, 0, 1, 0.99))

    st.save(NAME, draw, st.DOUBLE, 2.7)


if __name__ == "__main__":
    main()
