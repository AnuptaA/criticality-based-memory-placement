#!/usr/bin/env python3
"""RQ3, budget mix: where the budget goes. For each of the six metrics, the share of its top-1% and top-10%
pages that are codes, neighbors and offsets pages. The top-k set is the one placement uses
(scripts/make_pagelists.py: rank over all ranked pages, ties by array then page index, k = round(budget x
pages)). Shares are computed per repetition from results/final/<config>/rep<k>/signals.csv.gz and averaged
over repetitions (rep1-rep4); H and C_proxy do not depend on the repetition's samples. report_numbers.md has no composition table, so nothing is checked
against it; the page counts are checked against its index-page table (section 1)."""
import numpy as np
import pandas as pd

import style as st  # noqa: I001  (sets sys.path for scripts/)
import analysis_lib as al  # noqa: E402

NAME = "rq3_budget_mix"
CFGS = ("sift_r90", "gist_r90")
FIG_BUDGETS = (1, 10)
ORDER = ("H", "C_proxy", "M", "C_cal", "C_core", "C_TOR")


def table():
    rows = []
    chk = st.Checker(NAME)
    header, rep = st.report_table(1)
    for cfg in CFGS:
        for c in st.camps(cfg):
            df = st.signals(cfg, c)
            if c == st.camps(cfg)[0]:
                r = next(x for x in rep if st.REPORT_NAME[cfg].startswith(x[0]))
                for a in st.ARRAYS:
                    chk(f"{cfg} {a} pages", (df.array == a).sum(), r[header.index(f"{a} pages")])
            arr, pg = df.array.to_numpy(), df.page_index.to_numpy()
            for m in ORDER:
                if m not in df or df[m].isna().all():
                    st.missing(f"{m} in {cfg} {c} signals")
                for b in FIG_BUDGETS:
                    n = al.budget_count(len(df), b)
                    top = arr[al.top_n(df[m].to_numpy(np.float64), arr, pg, n)]
                    for a in st.ARRAYS:
                        rows.append(dict(config=cfg, rep=c, metric=m, budget=b, array=a,
                                         share=100 * float(np.mean(top == a)), pages=n))
    chk.finish()
    t = pd.DataFrame(rows)
    g = t.groupby(["config", "metric", "budget", "array"], sort=False).share
    out = g.mean().rename("share").to_frame().join(g.std(ddof=1).rename("sd")).join(g.min().rename("min")) \
        .join(g.max().rename("max")).reset_index()
    return out, t


def main():
    tab, _ = table()
    print("\nShare of each metric's top-k pages by array (%; mean over repetitions, [min-max])")
    print(f"{'config':9} {'metric':8} {'budget':>6} " + " ".join(f"{a:>22}" for a in st.ARRAYS))
    for (cfg, m, b), g in tab.groupby(["config", "metric", "budget"], sort=False):
        g = g.set_index("array")
        cells = [f"{g.share[a]:6.2f} [{g['min'][a]:6.2f}-{g['max'][a]:6.2f}]" for a in st.ARRAYS]
        print(f"{cfg:9} {m:8} {b:>5}% " + " ".join(f"{x:>22}" for x in cells))

    def draw(fig, s):
        axes = fig.subplots(2, 1)
        w = 0.36
        for ax, cfg in zip(axes, CFGS):
            t = tab[tab.config == cfg]
            ticks, labels = [], []
            for i, m in enumerate(ORDER):
                for j, b in enumerate(FIG_BUDGETS):
                    x = i + (j - 0.5) * (w + 0.04)
                    d = t[(t.metric == m) & (t.budget == b)].set_index("array").share
                    bottom = 0.0
                    for a in st.ARRAYS:
                        ax.bar(x, d[a], w, bottom=bottom, color=st.ARRAY_COLOR[a], zorder=2,
                               edgecolor="white", linewidth=0.5 * s)
                        bottom += d[a]
                    ticks.append(x)
                    labels.append(f"{b}")
            ax.set_xticks(ticks, labels)
            ax.tick_params(axis="x", length=0, pad=1.5 * s)
            for i, m in enumerate(ORDER):
                ax.annotate(st.METRIC_SHORT[m], (i, 0), xycoords=("data", "axes fraction"),
                            xytext=(0, -13 * s), textcoords="offset points", ha="center", va="top")
            ax.set_ylim(0, 100)
            ax.set_yticks([0, 25, 50, 75, 100])
            ax.set_ylabel("Share of placed pages (%)")
            ax.set_title(f"{st.CONFIG_LABEL[cfg]} (recall 0.90)", loc="left")
            ax.set_xlabel("Budget (% of index pages), per metric", labelpad=14 * s)
        st.bar_legend(fig, st.ARRAYS, st.ARRAY_COLOR, {a: a for a in st.ARRAYS}, s, ncol=3)
        fig.tight_layout(rect=(0, 0, 1, 0.99), h_pad=1.5 * s)

    st.save(NAME, draw, st.SINGLE, 4.4)


if __name__ == "__main__":
    main()
