#!/usr/bin/env python3
"""Aggregate the repetitions of the final run (results/final/reps/rep<k>/csv/*.csv) into results/final/csv/,
or, with --legacy, the earlier campaigns (results/campaigns/<id>/csv/*.csv) into results/csv/.

For every analysis table:
  <name>_by_campaign.csv   all campaigns' rows with a `campaign` column
  <name>.csv               per key (non-numeric columns + budget_pct/target/zipf_s): mean of every
                           numeric column over campaigns, plus <col>_sd, <col>_min, <col>_max and
                           `campaigns`; for headroom-type tables `<col>_se` becomes the standard
                           error across campaigns (campaign-to-campaign variation)
ranking_stability.csv      per configuration and signal: Spearman of the page ranking between
                           every pair of campaigns (from signals.csv.gz), and the mean

The `campaign` column holds the repetition (rep1..rep4) or the campaign id (--legacy).

Usage: aggregate.py [--campaigns rep1,rep2]   (default: every repetition with a csv/ directory)
       aggregate.py --legacy [--campaigns c1,c2]   (default: every campaign with a csv/ directory, except smoke, pooled and core)
"""
import argparse
import glob
import itertools
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402
import workloads as wl  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
KEY_NUMERIC = {"budget_pct", "target", "zipf_s", "round"}
SIGNALS = ("H", "C_proxy", "M", "C_cal", "C_TOR", "C_core")


def aggregate_table(frames):
    """frames: {campaign: DataFrame} -> (by_campaign, aggregated)."""
    by = pd.concat([f.assign(campaign=c) for c, f in frames.items()], ignore_index=True)
    keys = [c for c in by.columns if c != "campaign" and (not pd.api.types.is_numeric_dtype(by[c]) or c in KEY_NUMERIC)]
    vals = [c for c in by.columns if c not in keys and c != "campaign" and pd.api.types.is_numeric_dtype(by[c])
            and not c.endswith("_se")]
    if not keys:
        by["_all"] = "all"
        keys = ["_all"]
    g = by.groupby(keys, dropna=False)
    agg = g[vals].mean()
    n = g["campaign"].nunique().rename("campaigns")
    sd = g[vals].std(ddof=1).add_suffix("_sd")
    se = (g[vals].std(ddof=1) / np.sqrt(n.to_numpy()[:, None])).add_suffix("_se")
    out = pd.concat([agg, se, sd, g[vals].min().add_suffix("_min"), g[vals].max().add_suffix("_max"), n], axis=1)
    out = out.reset_index().drop(columns=["_all"], errors="ignore")
    by = by.drop(columns=["_all"], errors="ignore")
    return by, out


def ranking_stability(signal_frames):
    """signal_frames: {campaign: signals DataFrame} for one configuration -> rows per signal and campaign pair."""
    rows = []
    camps = sorted(signal_frames)
    for s in SIGNALS:
        for a, b in itertools.combinations(camps, 2):
            fa, fb = signal_frames[a], signal_frames[b]
            if s not in fa or s not in fb or fa[s].isna().all() or fb[s].isna().all():
                continue
            m = fa[["array", "page_index", s]].merge(fb[["array", "page_index", s]], on=["array", "page_index"])
            rows.append({"signal": s, "campaign_a": a, "campaign_b": b, "spearman": al.spearman(m[s + "_x"], m[s + "_y"])})
    return pd.DataFrame(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaigns")
    ap.add_argument("--root", default=os.path.join(REPO, "results"))
    ap.add_argument("--legacy", action="store_true", help="earlier campaigns under results/campaigns/")
    a = ap.parse_args(argv)
    if a.legacy:
        base = os.path.join(a.root, "campaigns")
        camps = a.campaigns.split(",") if a.campaigns else sorted(
            c for c in (os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(base, "*", "csv")))
            if c not in ("smoke", "pooled", "core"))  # smoke checks the pipeline; pooled and core are separate follow-ups
        out = os.path.join(a.root, "csv")
    else:
        base = os.path.join(a.root, "final", "reps")
        camps = a.campaigns.split(",") if a.campaigns else sorted(
            (c for c in (os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(base, "*", "csv")))
             if wl.is_rep(c)), key=lambda c: int(c[3:]))
        out = os.path.join(a.root, "final", "csv")
    if not camps:
        print(f"aggregate: no {'campaigns' if a.legacy else 'repetitions'} with csv/ found under {base}")
        return 1
    os.makedirs(out, exist_ok=True)
    names = sorted({os.path.basename(p) for c in camps for p in glob.glob(os.path.join(base, c, "csv", "*.csv"))})
    for n in names:
        frames = {c: pd.read_csv(os.path.join(base, c, "csv", n)) for c in camps
                  if os.path.exists(os.path.join(base, c, "csv", n))}
        if n == "configs.csv":
            next(iter(frames.values())).to_csv(os.path.join(out, n), index=False)
            continue
        by, agg = aggregate_table(frames)
        by.to_csv(os.path.join(out, n.replace(".csv", "_by_campaign.csv")), index=False, float_format="%.6g")
        agg.to_csv(os.path.join(out, n), index=False, float_format="%.6g")
    rows = []
    def sig_path(c, cfg):
        return os.path.join(wl.config_dir(c, cfg, a.root), "signals.csv.gz")
    for cfg in sorted({os.path.basename(os.path.dirname(p)) for c in camps
                       for p in glob.glob(sig_path(c, "*"))} if a.legacy else
                      {os.path.basename(os.path.dirname(os.path.dirname(p))) for c in camps
                       for p in glob.glob(sig_path(c, "*"))}):
        sf = {c: pd.read_csv(sig_path(c, cfg)) for c in camps if os.path.exists(sig_path(c, cfg))}
        if len(sf) > 1:
            rows.append(ranking_stability(sf).assign(config=cfg))
    if rows:
        rs = pd.concat(rows, ignore_index=True)
        rs.to_csv(os.path.join(out, "ranking_stability.csv"), index=False, float_format="%.6g")
    print(f"aggregate: {len(camps)} campaign(s) ({', '.join(camps)}), {len(names)} tables -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
