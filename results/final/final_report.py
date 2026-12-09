#!/usr/bin/env python3
"""Final-run summary across repetitions (results/final/<config>/rep<k>/), no pooling of costs:
1. pooled per-metric difference from H (pts) with SE, per config and budget, using the project's
   estimator report_numbers.headroom_cell (SE = max(across-repetition SE, pooled within-round SE));
2. per-array w (ns, cycles) and w_core (cycles): mean and SD across repetitions, SIFT and GIST main;
3. budget split: share of top-k pages per array for each metric (each repetition's own signals),
   mean over repetitions, plus per-repetition values where they differ (GIST C_core).
Writes ~/final_report.md and CSVs under ~/final_report/.
"""
import glob, json, os, sys
import numpy as np, pandas as pd

REPO = os.path.expanduser("~/repo")
sys.path.insert(0, os.path.join(REPO, "scripts"))
import analysis_lib as al  # noqa: E402
import report_numbers as rn  # noqa: E402

FIN = os.path.join(REPO, "results", "final")
OUT = os.path.expanduser("~/final_report"); os.makedirs(OUT, exist_ok=True)
CFGS = ["sift_r90", "gist_r90", "zipf099_r90", "zipf08_r90", "zipf06_r90", "sift_r80", "sift_r95"]
METRICS = ["C_proxy", "M", "C_cal", "C_TOR", "C_core"]
ARR = ("codes", "neighbors", "offsets")
L = []

def reps(cfg):
    return sorted(os.path.basename(os.path.dirname(f)) for f in glob.glob(f"{FIN}/{cfg}/rep*/placement_runs.csv"))

# 1. difference from H ---------------------------------------------------------------------------
rows = []
for cfg in CFGS:
    frames = []
    for r in reps(cfg):
        f = f"{FIN}/{cfg}/{r}/out/headroom.csv"
        if os.path.exists(f):
            frames.append(pd.read_csv(f).assign(campaign=r))
    hd = pd.concat(frames)
    for b in (1, 5, 10):
        hH = 100 * hd[(hd.policy == "H") & (hd.budget_pct == b)].headroom.mean()
        for m in METRICS:
            g = hd[(hd.policy == m) & (hd.budget_pct == b)]
            h, d, se, sig = rn.headroom_cell(g)
            rows.append(dict(config=cfg, reps="+".join(sorted(g.campaign)), n=len(g), metric=m, budget_pct=b,
                             gap_pct=h, gap_H_pct=hH, diff_vs_H=d, se=se, sig_2se=sig))
D = pd.DataFrame(rows); D.to_csv(f"{OUT}/diff_vs_H.csv", index=False, float_format="%.4g")
L += ["## 1. Gap closed: difference from H (percentage points), mean over repetitions ± SE", "",
      "SE = max(across-repetition SE, pooled within-round SE), the project's estimator (report_numbers.headroom_cell). "
      "* = |diff| > 2 SE. Each repetition uses its own per-array costs (rep3 GIST C_core included as measured).", ""]
for cfg in CFGS:
    d = D[D.config == cfg]
    L += [f"**{cfg}** ({d.reps.iloc[0]}): H gap closed " + " / ".join(f"{d[d.budget_pct == b].gap_H_pct.iloc[0]:.2f}" for b in (1, 5, 10)) + " % at 1/5/10%", "",
          "| metric | 1% | 5% | 10% |", "|---|---|---|---|"]
    for m in METRICS:
        c = []
        for b in (1, 5, 10):
            x = d[(d.metric == m) & (d.budget_pct == b)].iloc[0]
            c.append(f"{x.diff_vs_H:+.2f} ± {x.se:.2f}{'*' if x.sig_2se else ''}")
        L.append(f"| {m} | " + " | ".join(c) + " |")
    L.append("")

# 2. w and w_core --------------------------------------------------------------------------------
wr = []
for cfg in ("sift_r90", "gist_r90"):
    for r in reps(cfg):
        w = pd.read_csv(f"{FIN}/{cfg}/{r}/w_core.csv")
        for x in w.itertuples():
            wr.append(dict(config=cfg, rep=r, array=x.array, w_ns=1000 * x.w_us, w_cycles=x.w_cycles, w_core=x.w_core,
                           w_core_se=x.w_core_se, misses_per_query=x.misses_per_query))
W = pd.DataFrame(wr); W.to_csv(f"{OUT}/w_by_rep.csv", index=False, float_format="%.5g")
L += ["## 2. Per-array cost per remote miss: mean ± SD across repetitions (descriptive only; not pooled into any metric)", "",
      "| config | array | reps | w (ns) | w (cycles) | w_core (cycles) | w_core per rep |", "|---|---|---|---|---|---|---|"]
for (cfg, a), g in W.groupby(["config", "array"], sort=False):
    L.append(f"| {cfg} | {a} | {len(g)} | {g.w_ns.mean():.2f} ± {g.w_ns.std(ddof=1):.2f} | {g.w_cycles.mean():.1f} ± {g.w_cycles.std(ddof=1):.1f} | "
             f"{g.w_core.mean():.1f} ± {g.w_core.std(ddof=1):.1f} | " + ", ".join(f"{v:.1f}" for v in g.w_core) + " |")
L.append("")

# 3. budget split --------------------------------------------------------------------------------
br = []
for cfg in CFGS:
    for r in reps(cfg):
        s = pd.read_csv(f"{FIN}/{cfg}/{r}/signals.csv.gz")
        arr, pg = s.array.to_numpy(), s.page_index.to_numpy()
        for pol in ["H"] + METRICS:
            for b in (1, 5, 10):
                n = al.budget_count(len(s), b)
                top = al.top_n(s[pol].to_numpy(np.float64), arr, pg, n)
                cnt = pd.Series(arr[top]).value_counts()
                br.append(dict(config=cfg, rep=r, policy=pol, budget_pct=b, pages=n,
                               **{f"{x}_pages": int(cnt.get(x, 0)) for x in ARR}, **{f"{x}_share": cnt.get(x, 0) / n for x in ARR}))
B = pd.DataFrame(br); B.to_csv(f"{OUT}/budget_split_by_rep.csv", index=False, float_format="%.5g")
L += ["## 3. Budget split: % of top-k pages in codes / neighbors / offsets, mean over repetitions", "",
      "From each repetition's own signals (the placed lists). Per-repetition values are listed where they differ by > 2 points.", ""]
for cfg in CFGS:
    b_ = B[B.config == cfg]
    L += [f"**{cfg}**", "", "| metric | 1% | 5% | 10% |", "|---|---|---|---|"]
    notes = []
    for pol in ["H"] + METRICS:
        c = []
        for b in (1, 5, 10):
            g = b_[(b_.policy == pol) & (b_.budget_pct == b)]
            c.append(" / ".join(f"{100 * g[f'{x}_share'].mean():.1f}" for x in ARR))
            for x in ARR:
                v = 100 * g[f"{x}_share"]
                if v.max() - v.min() > 2:
                    notes.append(f"{pol} {b}% {x}: " + ", ".join(f"{r_} {vv:.1f}" for r_, vv in zip(g.rep, v)))
        L.append(f"| {pol} | " + " | ".join(c) + " |")
    L.append("")
    if notes:
        L += ["Per repetition (differs > 2 pts): " + "; ".join(notes), ""]

open(os.path.expanduser("~/final_report.md"), "w").write("\n".join(L))
print("\n".join(L))
