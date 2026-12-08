#!/usr/bin/env python3
"""Pooled-PEBS follow-up for one configuration (campaign "pooled", kept out of the main aggregate).

Signals pooled over finished campaigns' PEBS samples (no new PEBS runs):
  M_pool(p)     = sum_c samples_c(p) / sum_c (n_c / N_c)
                  (samples summed per page over campaigns, divided by the total number of queries
                  sampled, each campaign's queries counted in units of its period N_c; for one
                  campaign this is M(p) = N * samples(p) / n of scripts/signals.py)
  C_cal_pool(p) = M_pool(p) * mean_c w_c(a(p))   (w_c from each campaign's calibration)
Page universe, H and the reference policies (H, M, C_cal of --ref) are those of --ref; every campaign
must share the universe and H (same trace).

Split-half by campaign: the same estimator on two disjoint campaign groups (--halves c1+c2:c3+c4),
top-k Jaccard at 1/5/10% of the universe.

Usage:
  pooled.py build  --config CID --campaigns c1,c2,c3,c4 --ref c4 --halves c1+c2:c3+c4 --raw DIR
      writes DIR/signals.csv (+ .manifest.json), results/campaigns/pooled/CID/signals.csv.gz,
      signals.manifest.json and out/ranking_noise_pooled.csv
  pooled.py report --config CID [--rounds LO-HI --tag T]
      reads results/campaigns/pooled/CID/placement_runs.csv, writes out/latency[_T].csv, out/headroom[_T].csv
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402
import analysis as an  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RES = os.path.join(REPO, "results")
FRACS = (0.01, 0.05, 0.10)
POOLED = ("M_pool", "C_cal_pool")


def pool_m(samples, periods, nqs):
    """samples: list of per-page sample arrays; periods, nqs: per campaign -> M_pool per page."""
    q = sum(float(n) / float(p) for p, n in zip(periods, nqs))
    return np.sum(np.asarray(samples, dtype=np.float64), axis=0) / q


def topk_jaccard(va, vb, arr, pg, frac):
    n = al.budget_count(len(va), int(round(100 * frac)))
    ta = set(al.top_n(va, arr, pg, n).tolist())
    tb = set(al.top_n(vb, arr, pg, n).tolist())
    return n, len(ta & tb) / len(ta | tb)


def load_campaign(campaign, cid):
    C = os.path.join(RES, "campaigns", campaign, cid)
    df = pd.read_csv(os.path.join(C, "signals.csv.gz"))
    man = al.load_json(os.path.join(C, "signals.manifest.json"))
    s = df["samples"].fillna(0).to_numpy(np.float64)
    m = float(man["period"]) * s / float(man["nq_pebs"])
    if not np.allclose(m, df["M"].fillna(0).to_numpy(np.float64), rtol=1e-6, atol=1e-12):
        raise al.AnalysisError(f"{campaign}/{cid}: M is not period * samples / nq")
    return df, man


def build(a):
    camps = a.campaigns.split(",")
    halves = [h.split("+") for h in a.halves.split(":")]
    if len(halves) != 2 or set(halves[0]) & set(halves[1]) or not set(sum(halves, [])) <= set(camps):
        raise al.AnalysisError(f"--halves {a.halves}: need two disjoint groups of --campaigns")
    data = {c: load_campaign(c, a.config) for c in camps}
    ref, ref_man = data[a.ref]
    key = ref[["array", "page_index"]]
    for c, (df, man) in data.items():
        if not (df[["array", "page_index"]].equals(key) and np.array_equal(df.H.to_numpy(), ref.H.to_numpy())):
            raise al.AnalysisError(f"{c}: page universe or H differs from {a.ref} (not the same trace)")
        if man["ref_base_mod_page"] != ref_man["ref_base_mod_page"] or man["universe"] != ref_man["universe"]:
            raise al.AnalysisError(f"{c}: layout differs from {a.ref}")
    arr, pg = ref.array.to_numpy(), ref.page_index.to_numpy()
    smp = {c: d[0]["samples"].fillna(0).to_numpy(np.float64) for c, d in data.items()}
    per = {c: float(d[1]["period"]) for c, d in data.items()}
    nq = {c: float(d[1]["nq_pebs"]) for c, d in data.items()}
    w = {c: {x: d[1]["calibration"]["w"][x]["w_us_per_miss"] for x in al.RANKED_ARRAYS} for c, d in data.items()}
    w_mean = {x: float(np.mean([w[c][x] for c in camps])) for x in al.RANKED_ARRAYS}
    wv = pd.Series(arr).map(w_mean).to_numpy(np.float64)

    def sig(group):
        m = pool_m([smp[c] for c in group], [per[c] for c in group], [nq[c] for c in group])
        return {"M_pool": m, "C_cal_pool": m * wv}

    full = sig(camps)
    out = ref[["array", "page_index", "n_nodes", "H", "C_proxy"]].copy()
    out["samples"] = np.sum([smp[c] for c in camps], axis=0)
    out["M"], out["C_cal"] = ref.M, ref.C_cal  # --ref campaign's own, for the reference lists
    for s in POOLED:
        out[s] = full[s]
    os.makedirs(a.raw, exist_ok=True)
    path = os.path.join(a.raw, "signals.csv")
    out.to_csv(path, index=False, float_format="%.8g")
    sp = {f"spearman_H_{s}": al.spearman(out.H, out[s]) for s in ("M", "C_cal") + POOLED}
    man = {k: ref_man[k] for k in ("ref_base_mod_page", "ref_bytes", "n_pages", "universe", "ef", "nq_trace",
                                   "index_sha256", "query_set", "trace_dir")}
    man.update({"pooled_from": camps, "reference_campaign": a.ref, "halves": halves, "period": None,
                "nq_pebs": None, "periods": per, "nq_per_campaign": nq,
                "sampled_query_units": sum(nq[c] / per[c] for c in camps),
                "samples_total": float(out.samples.sum()), "w_per_campaign": w, "w_mean": w_mean,
                "signals": ["H", "C_proxy", "M", "C_cal"] + list(POOLED), **sp,
                "definition": "M_pool = sum_c samples_c / sum_c (nq_c / period_c); C_cal_pool = M_pool * mean_c w_c(a)"})
    al.write_json(path + ".manifest.json", man)
    # split-half by campaign group, plus single-campaign references for scale
    ha, hb = sig(halves[0]), sig(halves[1])
    rows = []
    for s in POOLED:
        order = al.rank_order(out[s].to_numpy(np.float64), arr, pg)
        base = s.replace("_pool", "")
        for fr in FRACS:
            n, jac = topk_jaccard(ha[s], hb[s], arr, pg, fr)
            m = max(1, int(round(an.MARGIN * n)))
            marg = out.samples.to_numpy()[order[n - m:n]]
            rows.append({"signal": s, "budget_pct": int(round(100 * fr)), "k": n,
                         "split": "+".join(halves[0]) + " vs " + "+".join(halves[1]), "split_half_jaccard": jac,
                         "kth_samples": int(out.samples.to_numpy()[order[n - 1]]),
                         "marginal_samples_min": int(marg.min()), "marginal_samples_median": float(np.median(marg)),
                         "ref_signal": f"{base} ({a.ref})",
                         "jaccard_vs_ref": topk_jaccard(out[s].to_numpy(), out[base].to_numpy(), arr, pg, fr)[1],
                         "jaccard_vs_H": topk_jaccard(out[s].to_numpy(), out.H.to_numpy(np.float64), arr, pg, fr)[1]})
    R = os.path.join(RES, "campaigns", "pooled", a.config)
    os.makedirs(os.path.join(R, "out"), exist_ok=True)
    rn = pd.DataFrame(rows)
    rn.insert(0, "config", a.config)
    rn.to_csv(os.path.join(R, "out", "ranking_noise_pooled.csv"), index=False, float_format="%.6g")
    os.system(f"gzip -c {path} > {os.path.join(R, 'signals.csv.gz')}")
    al.write_json(os.path.join(R, "signals.manifest.json"), man)
    print(f"pooled: {len(out)} pages, {out.samples.sum():.0f} samples from {','.join(camps)}; "
          + ", ".join(f"{k}={v:.3f}" for k, v in sp.items()))
    print(rn.to_string(index=False))


def report(a):
    """Headroom from placement_runs.csv, over every round or only rounds LO-HI (--rounds); --tag adds a
    file-name suffix (headroom_<tag>.csv)."""
    R = os.path.join(RES, "campaigns", "pooled", a.config)
    runs = pd.read_csv(os.path.join(R, "placement_runs.csv"))
    if a.rounds:
        lo, hi = (int(x) for x in a.rounds.split("-"))
        runs = runs[runs["round"].between(lo, hi)]
    lat, hd, cv = an.headroom_stats(runs)
    sfx = f"_{a.tag}" if a.tag else ""
    for name, d in ((f"latency{sfx}.csv", lat), (f"headroom{sfx}.csv", hd)):
        d = d.copy()
        d.insert(0, "config", a.config)
        d.to_csv(os.path.join(R, "out", name), index=False, float_format="%.6g")
    hd = hd.assign(sig_2se=(hd.diff_vs_H.abs() > 2 * hd.diff_vs_H_se))
    print(f"rounds {sorted(runs['round'].unique().tolist())}; bounds CV: local {cv['local']:.4f}, remote {cv['remote']:.4f}")
    print(hd.to_string(index=False))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("build", "report"))
    ap.add_argument("--config", required=True)
    ap.add_argument("--campaigns", default="c1,c2,c3,c4")
    ap.add_argument("--ref", default="c4")
    ap.add_argument("--halves", default="c1+c2:c3+c4")
    ap.add_argument("--raw")
    ap.add_argument("--rounds", help="report: only rounds LO-HI, e.g. 10-19")
    ap.add_argument("--tag", help="report: output file suffix")
    a = ap.parse_args(argv)
    try:
        build(a) if a.cmd == "build" else report(a)
    except al.AnalysisError as e:
        print(f"pooled: FATAL {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
