#!/usr/bin/env python3
"""RQ3, cost model: measured gap closed (%) against the share of total C_cal held by the placed pages (%),
for every metric (6) x budget (1/5/10%) x configuration (7): 126 points, each the mean over that configuration's
repetitions (rep1-rep4 for SIFT and GIST at recall 0.90, rep1-rep3 otherwise). Same computation as
report_numbers.md section 11: captured share from each repetition's signals.csv.gz (scripts/analysis.py
captured_share), gap closed from results/final/csv/headroom_by_campaign.csv. The line is the least-squares fit on
the C_cal share; the box gives R² of the same fit on the C_cal, M and H shares."""
import numpy as np
import pandas as pd

import style as st  # noqa: I001  (sets sys.path for scripts/)
import analysis as an  # noqa: E402

NAME = "rq3_cost_model"
SHARES = ("C_cal", "M", "H")
MARKERS = {"sift_r90": "o", "gist_r90": "s", "sift_r80": "v", "sift_r95": "^", "zipf06_r90": "D",
           "zipf08_r90": "P", "zipf099_r90": "X"}


def points():
    hd = st.by("headroom")
    pts = []
    for cfg in st.CONFIGS:
        for c in st.camps(cfg):
            sg = st.signals(cfg, c)
            sig = [p for p in st.METRICS if p in sg and sg[p].notna().any()]
            if len(sig) != len(st.METRICS):
                st.missing(f"signals for {cfg} {c}: has {sig}")
            cap = an.captured_share(sg, sig, SHARES, [0.01, 0.05, 0.10])
            cap["budget_pct"] = cap.budget_pct.round().astype(int)
            cap = cap.pivot_table(index=["policy", "budget_pct"], columns="metric", values="captured").reset_index()
            h = st.sel(hd, cfg)[lambda d: d.campaign == c][["policy", "budget_pct", "headroom"]]
            pts.append(cap.merge(h, on=["policy", "budget_pct"]).assign(config=cfg, campaign=c))
    pts = pd.concat(pts, ignore_index=True)
    mean = pts.groupby(["config", "policy", "budget_pct"])[list(SHARES) + ["headroom"]].mean().reset_index()
    return mean, pts


def main():
    mean, pts = points()
    n_exp = len(st.METRICS) * len(st.BUDGETS) * len(st.CONFIGS)
    if len(mean) != n_exp:
        raise SystemExit(f"expected {n_exp} points, got {len(mean)}")
    fits = {m: an.linear_fit(mean[m], mean.headroom) for m in SHARES}
    print(f"{len(mean)} points ({len(pts)} per-repetition points)")
    print(f"{'share of':9} {'slope':>7} {'intercept':>10} {'R2':>6}")
    for m in SHARES:
        sl, ic, r2 = fits[m][:3]
        print(f"{m:9} {sl:7.3f} {ic:10.4f} {r2:6.3f}")
    print(f"\n{'config':12} {'metric':8} {'budget':>6} {'C_cal share %':>14} {'M share %':>10} {'H share %':>10} "
          f"{'gap closed %':>13}")
    for r in mean.itertuples():
        print(f"{r.config:12} {r.policy:8} {r.budget_pct:>5}% {100 * r.C_cal:14.2f} {100 * r.M:10.2f} "
              f"{100 * r.H:10.2f} {100 * r.headroom:13.2f}")

    chk = st.Checker(NAME)
    header, rows = st.report_table(11)
    for row in rows:
        m = row[0]
        chk(f"R2 {m} share", fits[m][2], row[header.index("R² (all configurations)")])
        chk(f"slope {m} share", fits[m][0], row[header.index("Slope")])
        chk(f"R2 {m} share, per-repetition points", an.linear_fit(pts[m], pts.headroom)[2],
            row[header.index("R² (per-repetition points)")])
    chk.finish()

    def draw(fig, s):
        ax, lg = fig.subplots(2, 1, gridspec_kw=dict(height_ratios=(2.3, 1.6)))
        # C_TOR lands almost on M, so it is drawn last as hollow, slightly larger markers over the M ones
        for m in [x for x in st.METRICS if x != "C_TOR"] + ["C_TOR"]:
            for cfg in st.CONFIGS:
                d = mean[(mean.config == cfg) & (mean.policy == m)]
                size = (16 if MARKERS[cfg] != "X" else 20) * s * s
                if m == "C_TOR":
                    ax.scatter(100 * d.C_cal, 100 * d.headroom, s=size * 1.6, marker=MARKERS[cfg],
                               facecolors="none", edgecolors=st.METRIC_COLOR[m], linewidths=0.9 * s, zorder=4)
                else:
                    ax.scatter(100 * d.C_cal, 100 * d.headroom, s=size, marker=MARKERS[cfg],
                               color=st.METRIC_COLOR[m], edgecolors="white", linewidths=0.4 * s, zorder=3)
        sl, ic = fits["C_cal"][:2]
        xs = np.array([0, 100 * mean.C_cal.max() * 1.03])
        ax.plot(xs, sl * xs + 100 * ic, color=st.INK, lw=0.9 * s, ls="--", zorder=2)
        ax.text(0.03, 0.97, "R² of a linear fit\n" + "\n".join(
            f"{lab} share: {fits[m][2]:.3f}" for m, lab in
            (("C_cal", r"$C_{\mathrm{cal}}$"), ("M", r"$M$"), ("H", r"$H$"))),
            transform=ax.transAxes, va="top", ha="left",
            bbox=dict(boxstyle="round,pad=0.35", fc="white", ec=st.GRID, lw=0.6 * s))
        ax.set_xlim(0, None)
        ax.set_ylim(0, None)
        ax.set_xlabel(r"Share of total $C_{\mathrm{cal}}$ on placed pages (%)")
        ax.set_ylabel("Gap closed (%)")
        ax.grid(axis="x", color=st.GRID, lw=0.6 * s)
        mh = [plt_handle(st.METRIC_COLOR[m], "o", s, hollow=(m == "C_TOR")) for m in st.METRICS]
        ch = [plt_handle(st.INK2, MARKERS[c], s) for c in st.CONFIGS]
        lg.axis("off")
        lg.grid(False)
        l1 = lg.legend(mh, [st.METRIC_SHORT[m] for m in st.METRICS], title="Metric (color)", loc="upper left",
                       bbox_to_anchor=(-0.02, 1.0), ncol=6, columnspacing=0.5, handletextpad=0.05,
                       alignment="left", borderaxespad=0)
        lg.add_artist(l1)
        lg.legend(ch, [st.CONFIG_LABEL[c] for c in st.CONFIGS], title="Configuration (shape)", loc="upper left",
                  bbox_to_anchor=(-0.02, 0.62), ncol=2, columnspacing=0.6, handletextpad=0.05,
                  alignment="left", borderaxespad=0)
        fig.tight_layout(h_pad=0.4 * s)

    st.save(NAME, draw, st.SINGLE, 4.3)


def plt_handle(color, marker, s, hollow=False):
    from matplotlib.lines import Line2D
    if hollow:
        return Line2D([], [], ls="", marker=marker, mfc="none", mec=color, ms=6 * s, mew=0.9 * s)
    return Line2D([], [], ls="", marker=marker, color=color, ms=5 * s, mec="white", mew=0.4 * s)


if __name__ == "__main__":
    main()
