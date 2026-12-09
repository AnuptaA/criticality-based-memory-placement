#!/usr/bin/env python3
"""RQ1, cost per miss: cost per remote miss by array, SIFT and GIST at recall 0.90 (mean over rep1-rep4).
Four estimates per array, each normalized to its largest value over the three arrays of that index
(costliest array = 1.0): timing w(a) from the calibration placements; core-cycle w_core(a) from the CORE_B
runs on the "only a local" placements, with error bars = SD across repetitions (same normalization); and the
uncore TOR remote latency Latency_rem(a) and average outstanding latency AOL_rem(a) from the "only a remote"
placements. The timing bars carry w(a) in ns.
Inputs: results/final/csv/cost_per_miss_by_campaign.csv and w_core_by_campaign.csv; checked against
results/final/report_numbers.md sections 4 and 5."""
import numpy as np
import pandas as pd

import style as st

NAME = "rq1_cost_per_miss"
CFGS = ("sift_r90", "gist_r90")
SERIES = (("w_us_per_miss", "Timing (w)"), ("w_core", r"Core cycles ($w_{\mathrm{core}}$)"),
          ("lat_rem_cycles", "Uncore latency"), ("aol_rem_cycles", "Uncore AOL"))
COLOR = {"w_us_per_miss": st.METRIC_COLOR["C_cal"], "w_core": st.METRIC_COLOR["C_core"],
         "lat_rem_cycles": st.METRIC_COLOR["C_TOR"], "aol_rem_cycles": st.METRIC_COLOR["C_TOR"]}
HATCH = {"aol_rem_cycles": "//"}


def table():
    cp, wc = st.by("cost_per_miss"), st.by("w_core")
    rows = []
    for cfg in CFGS:
        for a in st.ARRAYS:
            g = st.sel(cp, cfg, array=a).set_index("campaign")
            gc = st.sel(wc, cfg, array=a).set_index("campaign")
            if len(g) != len(st.camps(cfg)) or len(gc) != len(st.camps(cfg)):
                st.missing(f"cost_per_miss / w_core rows for {cfg} {a}")
            g = g.join(gc[["w_core"]])
            row = dict(config=cfg, array=a, w_core_sd=g.w_core.std(ddof=1), w_core_min=g.w_core.min())
            for col, _ in SERIES:
                row[col], row[col + "_se"] = st.mean_se(g[col])
            rows.append(row)
    t = pd.DataFrame(rows)
    for col, _ in SERIES:
        t[col + "_rel"] = t[col] / t.groupby("config")[col].transform("max")
    t["w_core_sd_rel"] = t.w_core_sd / t.groupby("config").w_core.transform("max")
    return t


def check(t):
    chk = st.Checker(NAME)
    names = {"sift_r90": "SIFT main", "gist_r90": "GIST main"}
    h4 = next(x for x in st.report_tables(4) if "lat_rem" in x[1])
    h5 = st.report_table(5)
    for r in t.itertuples():
        row4 = next(x for x in h4[2] if x[0] == names[r.config] and x[1] == r.array)
        chk(f"{r.config} {r.array} Latency_rem", r.lat_rem_cycles, row4[h4[1].index("lat_rem")])
        chk(f"{r.config} {r.array} AOL_rem", r.aol_rem_cycles, row4[h4[1].index("AOL_rem")])
        row5 = next(x for x in h5[1] if x[0] == st.REPORT_NAME[r.config] and x[2] == r.array)
        chk(f"{r.config} {r.array} w", r.w_us_per_miss, row5[h5[0].index("w(a) (µs/miss)")])
    hc = next(x for x in st.report_tables(5) if "w_core range" in x[1])
    for r in t.itertuples():
        row = next(x for x in hc[2] if x[0] == st.REPORT_NAME[r.config] and x[2] == r.array)
        cell = row[hc[1].index("w_core (cycles/miss), mean ± SD")]
        chk(f"{r.config} {r.array} w_core", r.w_core, cell)
        chk(f"{r.config} {r.array} w_core SD", r.w_core_sd, cell.split("±")[1])
    chk.finish()


def main():
    t = table()
    print(f"{'config':9} {'array':9} {'w (ns)':>13} {'rel':>5} {'w_core (SD)':>15} {'rel':>5} {'Latency_rem':>15} "
          f"{'rel':>5} {'AOL_rem':>15} {'rel':>5}")
    for r in t.itertuples():
        print(f"{r.config:9} {r.array:9} {1000 * r.w_us_per_miss:6.2f} ± {1000 * r.w_us_per_miss_se:4.2f} "
              f"{r.w_us_per_miss_rel:5.3f} {r.w_core:7.2f} ({r.w_core_sd:5.1f}) {r.w_core_rel:5.3f} "
              f"{r.lat_rem_cycles:7.2f} ± {r.lat_rem_cycles_se:4.2f} {r.lat_rem_cycles_rel:5.3f} "
              f"{r.aol_rem_cycles:7.2f} ± {r.aol_rem_cycles_se:4.2f} {r.aol_rem_cycles_rel:5.3f}")
    print("(w_core in core cycles, SD across repetitions; Latency_rem and AOL_rem in uncore cycles)")
    check(t)

    def draw(fig, s):
        axes = fig.subplots(1, 2)
        x = np.arange(len(st.ARRAYS))
        w = 0.21
        for ax, cfg in zip(axes, CFGS):
            d = t[t.config == cfg].set_index("array").loc[list(st.ARRAYS)]
            for i, (col, lab) in enumerate(SERIES):
                xs = x + (i - 1.5) * w
                ax.bar(xs, d[col + "_rel"], w * 0.92, color=COLOR[col], hatch=HATCH.get(col),
                       edgecolor="white", linewidth=0, zorder=2, label=lab)
                if col == "w_core":
                    ax.errorbar(xs, d.w_core_rel, yerr=d.w_core_sd_rel, fmt="none", ecolor=st.INK,
                                elinewidth=0.7 * s, capsize=1.4 * s, capthick=0.7 * s, zorder=3)
            for xi, (v, rel) in enumerate(zip(d.w_us_per_miss, d.w_us_per_miss_rel)):
                ax.text(xi - 1.5 * w, rel + 0.02, f"{1000 * v:.0f} ns", ha="center", va="bottom", rotation=90,
                        color=st.INK)
            ax.set_xticks(x, st.ARRAYS, rotation=30, ha="right", rotation_mode="anchor")
            ax.tick_params(axis="x", length=0)
            ax.set_title(f"{st.CONFIG_LABEL[cfg]}", loc="left")
            lo = min(0.0, float((d.w_core_rel - d.w_core_sd_rel).min()) - 0.05)
            hi = max(1.32, float((d.w_core_rel + d.w_core_sd_rel).max()) + 0.05)
            ax.set_ylim(lo, hi)
            ax.set_yticks([v for v in np.arange(-2, 4, 0.5) if lo <= v <= hi])
            st.zero_line(ax, s)
            if (d.w_core_min <= 0).any():
                ax.text(0.03, 0.98, "one repetition:\n" + r"$w_{\mathrm{core}} \leq 0$ for" + "\n" +
                        " and\n".join(d.index[d.w_core_min <= 0]), transform=ax.transAxes, ha="left", va="top",
                        color=st.INK2, fontsize=st.PRINT_PT * s * 0.85)
        axes[0].set_ylabel("Cost per miss\n(relative to costliest array)")
        h, lab = axes[0].get_legend_handles_labels()
        fig.legend(h, lab, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, columnspacing=0.8,
                   handlelength=1.2, handletextpad=0.4, borderaxespad=0)
        fig.tight_layout(rect=(0, 0, 1, 0.99), w_pad=0.6 * s)

    st.save(NAME, draw, st.SINGLE, 2.5)


if __name__ == "__main__":
    main()
