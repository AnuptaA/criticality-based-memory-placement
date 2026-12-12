#!/usr/bin/env python3
"""RQ1, per access: per-access view. Pages of each array grouped by H rank (top 0.1%, 0.1-1%, 1-10%, rest; each group
excludes the ones above it). Top row: remote misses per access = sum of M over the group's pages / sum of H
per query over the same pages (a ratio of sums, per repetition, then the mean over repetitions). Bottom row:
time saved per access = misses per access x w(a), in ns (each repetition's own w(a)).
Inputs: results/final/csv/value_per_access_by_campaign.csv (written by scripts/analysis.py; same rows as
misses_per_access_by_campaign.csv plus the value columns).

Writes rq1_per_access (SIFT and GIST, recall 0.90, rep1-rep4; 3.33 x 2.4 in, single column) and
rq1_per_access_zipf099 (SIFT, s = 0.99, rep1-rep3; same size, not exported)."""
import numpy as np
import pandas as pd

import style as st


def table(cfgs):
    v = st.by("value_per_access")
    rows = []
    for cfg in cfgs:
        for a in st.ARRAYS:
            for b in st.BUCKETS:
                g = st.sel(v, cfg, array=a, bucket=b)
                if len(g) != len(st.camps(cfg)):
                    st.missing(f"value_per_access rows for {cfg} {a} {b}")
                r, r_se = st.mean_se(g.misses_per_access)
                ns, ns_se = st.mean_se(1000 * g.value_per_access_us)
                rows.append(dict(config=cfg, array=a, bucket=b, pages=int(g.pages.iloc[0]), mpa=r, mpa_se=r_se,
                                 ns=ns, ns_se=ns_se))
    return pd.DataFrame(rows)


def check(name, tab):
    chk = st.Checker(name)
    for cfg, g in tab.groupby("config", sort=False):
        title = st.REPORT_NAME[cfg]
        for section, col, scale in ((7, "mpa", 1), (8, "ns", 1)):
            try:
                header, rows = st.report_table(section, title)
            except SystemExit:
                print(f"  (report_numbers.md section {section} has no table for {title}; not checked)")
                continue
            for r in rows:
                for b in st.BUCKETS:
                    x = g[(g.array == r[0]) & (g.bucket == b)].iloc[0]
                    chk(f"{cfg} {r[0]} {b} {col}", x[col] * scale, r[header.index(st.BUCKET_LABEL[b].replace("–", "-"))])
    chk.finish()


def show(tab):
    print(f"{'config':11} {'array':9} {'H group':9} {'pages':>7} {'misses/access':>14} {'saved (ns)':>11}")
    for r in tab.itertuples():
        print(f"{r.config:11} {r.array:9} {st.BUCKET_LABEL[r.bucket]:9} {r.pages:7d} "
              f"{r.mpa:8.3f} ± {r.mpa_se:.3f} {r.ns:8.2f} ± {r.ns_se:.2f}")


TICK = {"top 0.1%": "top\n0.1%", "top 1%": "0.1–\n1%", "top 10%": "1–\n10%", "rest": "rest"}


def panel(ax, t, col, s):
    x = np.arange(len(st.BUCKETS))
    w = 0.26
    for i, a in enumerate(st.ARRAYS):
        d = t[t.array == a].set_index("bucket").loc[list(st.BUCKETS)]
        ax.bar(x + (i - 1) * w, d[col], w * 0.92, color=st.ARRAY_COLOR[a], zorder=2)
    ax.set_xticks(x, [TICK[b] for b in st.BUCKETS])
    ax.tick_params(axis="x", length=0, pad=1.5 * s)
    ax.set_ylim(bottom=0)


def draw_grid(tab, cfgs, titles):
    def draw(fig, s):
        axes = np.asarray(fig.subplots(2, len(cfgs), squeeze=False, sharex=True))
        for j, cfg in enumerate(cfgs):
            t = tab[tab.config == cfg]
            panel(axes[0, j], t, "mpa", s)
            panel(axes[1, j], t, "ns", s)
            axes[0, j].set_title(titles[j], loc="left")
        axes[0, 0].set_ylabel("Remote misses\nper access")
        axes[1, 0].set_ylabel("Time saved per\naccess (ns)")
        fig.supxlabel("Pages by hotness (H) rank within array", fontsize=st.PRINT_PT * s)
        st.bar_legend(fig, st.ARRAYS, st.ARRAY_COLOR, {a: a for a in st.ARRAYS}, s, ncol=3)
    return draw


def main():
    tab = table(("sift_r90", "gist_r90"))
    show(tab)
    check("rq1_per_access", tab)
    st.save("rq1_per_access", draw_grid(tab, ("sift_r90", "gist_r90"), ("SIFT", "GIST")),
            st.SINGLE, 2.4)

    z = table(("zipf099_r90",))
    show(z)
    check("rq1_per_access_zipf099", z)
    st.save("rq1_per_access_zipf099", draw_grid(z, ("zipf099_r90",), ("SIFT, Zipf s = 0.99",)), st.SINGLE, 2.4)


if __name__ == "__main__":
    main()
