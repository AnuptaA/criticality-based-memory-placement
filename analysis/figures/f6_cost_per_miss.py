#!/usr/bin/env python3
"""F6: cost per remote miss by array, SIFT and GIST at recall 0.90 (mean over c1-c4). Three estimates per
array, each normalized to its largest value over the three arrays of that index (costliest array = 1.0):
timing w(a) from the calibration placements, and the uncore TOR remote latency Latency_rem(a) and average
outstanding latency AOL_rem(a) from the "only a remote" placements. The timing bars carry w(a) in ns.
Inputs: results/csv/cost_per_miss_by_campaign.csv; checked against report_numbers.md sections 4 and 5."""
import numpy as np
import pandas as pd

import style as st

NAME = "f6_cost_per_miss"
CFGS = ("sift_r90", "gist_r90")
SERIES = (("w_us_per_miss", "Timing (w)"), ("lat_rem_cycles", "Uncore latency"), ("aol_rem_cycles", "Uncore AOL"))
COLOR = {"w_us_per_miss": st.METRIC_COLOR["C_cal"], "lat_rem_cycles": st.METRIC_COLOR["C_TOR"],
         "aol_rem_cycles": st.METRIC_COLOR["C_TOR"]}
HATCH = {"aol_rem_cycles": "//"}


def table():
    cp = st.by("cost_per_miss")
    rows = []
    for cfg in CFGS:
        for a in st.ARRAYS:
            g = st.sel(cp, cfg, array=a)
            if len(g) != len(st.camps(cfg)):
                st.missing(f"cost_per_miss rows for {cfg} {a}")
            row = dict(config=cfg, array=a)
            for col, _ in SERIES:
                row[col], row[col + "_se"] = st.mean_se(g[col])
            rows.append(row)
    t = pd.DataFrame(rows)
    for col, _ in SERIES:
        t[col + "_rel"] = t[col] / t.groupby("config")[col].transform("max")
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
    # Values quoted when F6 was specified. The one-decimal uncore values were rounded from the report's two
    # decimals, so allow that double rounding (e.g. AOL_rem 352.545 -> report 352.55 -> quoted 352.6).
    quoted = {"sift_r90": ((0.0203, 0.0388, 0.0512), (377.7, 353.4, 359.7), (311.3, 352.6, 356.7)),
              "gist_r90": ((0.0234, 0.0381, 0.0611), (389.4, 373.1, 380.7), (247.7, 367.9, 379.3))}
    for cfg, (w, lat, aol) in quoted.items():
        for i, a in enumerate(st.ARRAYS):
            r = t[(t.config == cfg) & (t.array == a)].iloc[0]
            chk(f"{cfg} {a} w (quoted)", r.w_us_per_miss, f"{w[i]:.4f}")
            chk(f"{cfg} {a} Latency_rem (quoted)", r.lat_rem_cycles, f"{lat[i]:.1f}", tol=0.06)
            chk(f"{cfg} {a} AOL_rem (quoted)", r.aol_rem_cycles, f"{aol[i]:.1f}", tol=0.06)
    chk.finish()


def main():
    t = table()
    print(f"{'config':9} {'array':9} {'w (ns)':>13} {'rel':>5} {'Latency_rem':>15} {'rel':>5} {'AOL_rem':>15} {'rel':>5}")
    for r in t.itertuples():
        print(f"{r.config:9} {r.array:9} {1000 * r.w_us_per_miss:6.2f} ± {1000 * r.w_us_per_miss_se:4.2f} "
              f"{r.w_us_per_miss_rel:5.3f} {r.lat_rem_cycles:7.2f} ± {r.lat_rem_cycles_se:4.2f} {r.lat_rem_cycles_rel:5.3f} "
              f"{r.aol_rem_cycles:7.2f} ± {r.aol_rem_cycles_se:4.2f} {r.aol_rem_cycles_rel:5.3f}")
    print("(Latency_rem and AOL_rem in uncore cycles)")
    check(t)

    def draw(fig, s):
        axes = fig.subplots(1, 2, sharey=True)
        x = np.arange(len(st.ARRAYS))
        w = 0.27
        for ax, cfg in zip(axes, CFGS):
            d = t[t.config == cfg].set_index("array").loc[list(st.ARRAYS)]
            for i, (col, lab) in enumerate(SERIES):
                ax.bar(x + (i - 1) * w, d[col + "_rel"], w * 0.92, color=COLOR[col], hatch=HATCH.get(col),
                       edgecolor="white", linewidth=0, zorder=2, label=lab)
            for xi, (v, rel) in enumerate(zip(d.w_us_per_miss, d.w_us_per_miss_rel)):
                ax.text(xi - w, rel + 0.02, f"{1000 * v:.0f} ns", ha="center", va="bottom", rotation=90,
                        color=st.INK)
            ax.set_xticks(x, st.ARRAYS, rotation=30, ha="right", rotation_mode="anchor")
            ax.tick_params(axis="x", length=0)
            ax.set_title(f"{st.CONFIG_LABEL[cfg]}", loc="left")
            ax.set_ylim(0, 1.32)
            ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
            ax.tick_params(axis="y", labelleft=ax is axes[0])
        axes[0].set_ylabel("Cost per miss\n(relative to costliest array)")
        h, lab = axes[0].get_legend_handles_labels()
        fig.legend(h, lab, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, columnspacing=0.8,
                   handlelength=1.2, handletextpad=0.4, borderaxespad=0)
        fig.tight_layout(rect=(0, 0, 1, 0.99), w_pad=0.6 * s)

    st.save(NAME, draw, st.SINGLE, 2.5)


if __name__ == "__main__":
    main()
