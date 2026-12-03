#!/usr/bin/env python3
"""Per-workload analysis for the morning plan v2 (A, 2026-12-02 morning).

Reads results/csv/v2/<W>/{metrics_v2.csv(+manifest), e4_v2.csv, e4c_v2.csv,
calib_runs.csv} and the workload's E4 page lists; writes to results/csv/v2/<W>/:
  e4v2_summary.csv   per (policy, budget): headroom (mean, per-round; from that
                     round's own local/remote), p99 headroom, mean/p99 latency,
                     recall, rounds
  a1_composition.csv per list: pages by array, overlap with H's list at the same
                     budget, number of top-1%-by-H pages included
  a2_captured.csv    per list: captured share of M_long and of C_cal (+ headroom);
  a2_fits.csv        linear fits headroom ~ captured share (slope, R^2) per budget set
  a3_cache.csv       misses per visit by within-array H bucket (from the M_long run)
                     plus revisit interval (queries) and bytes touched between
                     revisits vs the 22 MB L3
  predictions.csv    (a)-(e) per workload: paired per-round headroom differences
                     (mean, se, verdict: confirmed if > 2 se in the predicted
                     direction, refuted if < -2 se, else inconclusive)
  e4c_summary.csv    contention subset (qps, headroom on qps-derived time); e4c2_* for the evening subset

Usage: analysis_v2.py --workload W [--trace-summary CSV]
"""
import argparse
import glob
import os
import re
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402

REPO = os.environ.get("VPA_REPO") or os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
L3_BYTES = 22 * 2**20  # Xeon Gold 6142: 22 MB L3 per socket
LINE = 64
POLICIES = ["H", "H_thin_s1", "H_thin_s2", "H_cache", "B", "C_proxy", "M_long", "C_hw_long", "C_cal", "random"]


def per_round_headroom(e4, value="mean_us"):
    """Rows per (round, policy, budget, seed) with headroom from that round's bounds."""
    x = e4[~e4.policy.isin(["local", "remote"])].copy()
    if e4[value].isna().all():  # e.g. p99 in batched (contention) runs: not measured
        return x.assign(h=np.nan)
    b = e4[e4.policy.isin(["local", "remote"])].pivot_table(index="round", columns="policy", values=value)
    x = x.merge(b, left_on="round", right_index=True)
    x["h"] = (x["remote"] - x[value]) / (x["remote"] - x["local"])
    return x.drop(columns=["local", "remote"])


def summarize_e4(e4):
    m = per_round_headroom(e4, "mean_us").rename(columns={"h": "headroom"})
    p = per_round_headroom(e4, "p99_us")[["round", "policy", "budget_pct", "seed", "h"]].rename(columns={"h": "headroom_p99"})
    m = m.merge(p, on=["round", "policy", "budget_pct", "seed"], how="left")
    m["pol"] = np.where(m.policy == "random", "random", m.policy)
    g = m.groupby(["pol", "budget_pct"])
    s = g.agg(headroom=("headroom", "mean"), headroom_sd=("headroom", "std"), headroom_p99=("headroom_p99", "mean"),
              headroom_p99_sd=("headroom_p99", "std"), mean_us=("mean_us", "mean"), p99_us=("p99_us", "mean"),
              recall=("recall10", "mean"), runs=("headroom", "size")).reset_index().rename(columns={"pol": "policy"})
    bounds = e4[e4.policy.isin(["local", "remote"])].groupby("policy").agg(mean_us=("mean_us", "mean"),
                                                                          p99_us=("p99_us", "mean"),
                                                                          recall=("recall10", "mean")).reset_index()
    return s, m, bounds


def read_list(path):
    rows = [ln.split() for ln in open(path) if not ln.startswith("#") and not ln.startswith("array")]
    return pd.DataFrame({"array": [r[0] for r in rows], "page_index": [int(r[3]) for r in rows]})


def list_meta(name):
    m = re.match(r"(?P<policy>.+?)_(?P<budget>\d+)(?:_seed(?P<seed>\d+))?\.txt$", name)
    return m["policy"], int(m["budget"]), (int(m["seed"]) if m["seed"] else None)


def composition_and_capture(mv, lists_dir):
    key = mv.set_index(["array", "page_index"])
    arrays, pages = mv.array.to_numpy(), mv.page_index.to_numpy()
    n1 = max(1, int(round(0.01 * len(mv))))
    top1 = set(map(tuple, mv.iloc[al.top_n(mv.H.to_numpy(float), arrays, pages, n1)][["array", "page_index"]]
                   .itertuples(index=False, name=None)))
    totM, totC = mv.M_long.sum(), mv.C_cal.sum() if mv.C_cal.notna().any() else np.nan
    lists = {}
    for p in sorted(glob.glob(os.path.join(lists_dir, "*.txt"))):
        pol, bud, seed = list_meta(os.path.basename(p))
        lists[(pol, bud, seed)] = read_list(p)
    rows = []
    for (pol, bud, seed), df in lists.items():
        s = set(map(tuple, df[["array", "page_index"]].itertuples(index=False, name=None)))
        h = lists.get(("H", bud, None))
        hs = set(map(tuple, h[["array", "page_index"]].itertuples(index=False, name=None))) if h is not None else set()
        sub = key.loc[list(s)]
        r = {"policy": pol, "budget_pct": bud, "seed": seed, "pages": len(df),
             "overlap_with_H": len(s & hs) / len(s) if s else np.nan, "top1pct_by_H_included": len(s & top1),
             "captured_M_long": sub.M_long.sum() / totM if totM else np.nan,
             "captured_C_cal": sub.C_cal.sum() / totC if totC == totC and totC else np.nan,
             "captured_H": sub.H.sum() / mv.H.sum()}
        for a in al.RANKED_ARRAYS:
            r[f"pages_{a}"] = int((df.array == a).sum())
        rows.append(r)
    return pd.DataFrame(rows)


def fits(cap, summ_rounds):
    """Linear fits of headroom (per list, mean over rounds) on captured shares."""
    h = summ_rounds.groupby(["policy", "budget_pct", "seed"], dropna=False).headroom.mean().reset_index()
    h["seed"] = h.seed.where(h.policy == "random")
    cap = cap.copy()
    d = cap.merge(h, on=["policy", "budget_pct"], how="inner", suffixes=("", "_e4"))
    d = d[(d.policy != "random") | (d.seed == d.seed_e4)]
    out = []
    for x in ("captured_M_long", "captured_C_cal", "captured_H"):
        for scope, sel in (("all budgets", d), ("budget <= 2%", d[d.budget_pct <= 2])):
            ok = sel[[x, "headroom"]].dropna()
            if len(ok) < 3:
                continue
            slope, icpt = np.polyfit(ok[x], ok.headroom, 1)
            pred = slope * ok[x] + icpt
            r2 = 1 - ((ok.headroom - pred) ** 2).sum() / ((ok.headroom - ok.headroom.mean()) ** 2).sum()
            out.append({"x": x, "scope": scope, "n": len(ok), "slope": slope, "intercept": icpt, "r2": r2})
    return pd.DataFrame(out), d


def cache_table(man, ts, code_size):
    rt = pd.DataFrame(man["miss_rates"])
    nq_t = man["nq_trace"]
    # bytes touched per query (cache-line footprint): vector reads x lines per vector, list and offsets reads
    vec, nbr = float(ts.mean_vec_reads), float(ts.mean_nbr_reads)
    lines_vec = (code_size + LINE - 1) // LINE + 1  # unaligned vectors span one extra line (base % 64 = 16)
    fp = vec * lines_vec * LINE + nbr * (3 * LINE) + nbr * LINE  # level-0 list ~3 lines, offsets 1 line
    rt["visits_per_page_per_query"] = rt.H_per_query / rt.pages
    rt["revisit_interval_queries"] = 1.0 / rt.visits_per_page_per_query.replace(0, np.nan)
    rt["bytes_between_revisits"] = rt.revisit_interval_queries * fp
    rt["fits_L3"] = rt.bytes_between_revisits < L3_BYTES
    rt["footprint_bytes_per_query"] = fp
    rt["misses_per_visit"] = rt.r
    order = {b: i for i, b in enumerate(["top 0.1%", "0.1-1%", "1-5%", "5-10%", "10-25%", "rest"])}
    rt["o"] = rt.bucket.map(order)
    return rt.sort_values(["array", "o"]).drop(columns=["o", "r"]), fp


def paired(m, a, b, budgets):
    """Per-round headroom(a) - headroom(b) at each budget: mean, se, verdict (prediction a > b)."""
    out = []
    for bud in budgets:
        x = m[(m.policy == a) & (m.budget_pct == bud)].groupby("round").headroom.mean()
        y = m[(m.policy == b) & (m.budget_pct == bud)].groupby("round").headroom.mean()
        d = (x - y).dropna()
        if len(d) < 2:
            continue
        mu, se = d.mean(), d.std(ddof=1) / np.sqrt(len(d))
        v = "confirmed" if mu > 2 * se else ("refuted" if mu < -2 * se else "inconclusive")
        out.append({"a": a, "b": b, "budget_pct": bud, "diff_headroom": mu, "se": se, "rounds": len(d), "verdict": v})
    return out


def predictions(m):
    B = sorted(m.budget_pct.unique())
    rows = []
    for a in ("M_long", "C_hw_long"):
        rows += [dict(r, prediction="(a) M_long / C_hw_long close the gap to H (a >= H)") for r in paired(m, a, "H", B)]
    rows += [dict(r, prediction="(b) M_long >= H_thin") for r in paired(m, "M_long", "H_thin_s1", B)]
    rows += [dict(r, prediction="(c) C_cal >= M_long") for r in paired(m, "C_cal", "M_long", B)]
    rows += [dict(r, prediction="(c) M_long >= H") for r in paired(m, "M_long", "H", B)]
    rows += [dict(r, prediction="(d) H_cache > H mainly at 1-2%") for r in paired(m, "H_cache", "H", B)]
    for a in ("C_cal", "M_long", "C_hw_long"):
        rows += [dict(r, prediction="(e) criticality beats H at 1-2%") for r in paired(m, a, "H", [b for b in B if b <= 2])]
    return pd.DataFrame(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workload", required=True)
    ap.add_argument("--trace-summary", help="trace_summary_ef64.csv of the workload (default: by workload)")
    a = ap.parse_args(argv)
    cw = os.path.join(REPO, "results", "csv", "v2", a.workload)
    mvp = os.path.join(cw, "metrics_v2.csv")
    mv = pd.read_csv(mvp)
    man = al.load_json(mvp + ".manifest.json")
    ts_path = a.trace_summary or (os.path.join(REPO, "results", "csv", "trace_summary_ef64.csv") if a.workload == "sift"
                                  else os.path.join(cw, "trace_summary_ef64.csv"))
    ts = pd.read_csv(ts_path).iloc[0]
    lay = al.load_json(os.path.join(REPO, "results", "derived", "v2", a.workload, "remote_miss_long.layout.json"))
    a3, fp = cache_table(man, ts, al.code_size(lay))
    a3.to_csv(os.path.join(cw, "a3_cache.csv"), index=False, float_format="%.6g")
    e4p = os.path.join(cw, "e4_v2.csv")
    if os.path.exists(e4p):
        e4 = pd.read_csv(e4p)
        s, m, bounds = summarize_e4(e4)
        s.to_csv(os.path.join(cw, "e4v2_summary.csv"), index=False, float_format="%.6g")
        bounds.to_csv(os.path.join(cw, "e4v2_bounds.csv"), index=False, float_format="%.6g")
        cap = composition_and_capture(mv, os.path.join(REPO, "exp", "pagelists", "v2", a.workload, "e4"))
        cap.to_csv(os.path.join(cw, "a1_a2_lists.csv"), index=False, float_format="%.6g")
        f, _ = fits(cap, m)
        f.to_csv(os.path.join(cw, "a2_fits.csv"), index=False, float_format="%.6g")
        predictions(m).to_csv(os.path.join(cw, "predictions.csv"), index=False, float_format="%.6g")
        print(f"analysis_v2 {a.workload}: {len(s)} policy x budget cells; fits:\n{f.round(3).to_string(index=False)}")
    for tag in ("e4c", "e4c2"):  # e4c2: evening contention subset (A, 2026-12-02 evening; random, H, M_long, C_cal[, C_cal16])
        e4c = os.path.join(cw, f"{tag}_v2.csv")
        if not os.path.exists(e4c):
            continue
        c = pd.read_csv(e4c)
        c["time_per_q_us"] = 1e6 / c.qps
        cs, cm, cb = summarize_e4(c.assign(mean_us=c.time_per_q_us, p99_us=np.nan))
        cs = cs.merge(c[~c.policy.isin(["local", "remote"])].groupby(["policy", "budget_pct"]).qps.mean().reset_index(),
                      on=["policy", "budget_pct"], how="left")
        cs.to_csv(os.path.join(cw, f"{tag}_summary.csv"), index=False, float_format="%.6g")
        B = sorted(cm.budget_pct.unique())
        pairs = [("M_long", "H"), ("C_cal", "H")]
        if "C_cal16" in set(cm.policy):
            pairs += [("C_cal16", "M_long"), ("C_cal16", "H"), ("C_cal16", "C_cal")]
        pc = pd.DataFrame(sum((paired(cm, x, y, B) for x, y in pairs), []))
        pc.to_csv(os.path.join(cw, f"{tag}_predictions.csv"), index=False, float_format="%.6g")
    print(f"analysis_v2 {a.workload}: footprint {fp / 2**20:.2f} MB/query; a3 written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
