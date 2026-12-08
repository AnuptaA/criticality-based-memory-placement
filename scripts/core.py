#!/usr/bin/env python3
"""Core-counter placement metric C_core (campaign "core", kept out of the main aggregate).

A1 = offcore_requests_outstanding.cycles_with_demand_data_rd, per query (count / nq), mean over the
CORE_B rounds of a placement; misses(a) = remote-DRAM misses per query on array a (PEBS, the
campaign's calibration manifest).
  w_core(a)  = (A1[all remote] - A1[only a local]) / misses(a)    primary (mirrors timing w(a))
  w_core'(a) = (A1[only a remote] - A1[all local]) / misses(a)    check
  AOL_core(a) = A1 / A3 in the only-a-remote runs (ratio of round sums; diagnostic)
  additivity  = sum_a (A1[all remote] - A1[only a local]) / (A1[all remote] - A1[all local])
  C_core(p)   = M(p) * w_core(a(p))   (cycles per query)
The only-a-local CORE_B runs are campaign "core"'s own (results/campaigns/core/CID/counters.csv);
all-remote, all-local and only-a-remote come from each source campaign's counters.csv. Timing w(a) is
shown in µs and in core cycles (cycles / timed seconds of the same campaign's counter runs);
Latency_rem is the uncore TOR lat_rem of tor_arrays.json (uncore cycles, and ns via the CHA clock).

Layout: results/campaigns/core/counters/CID/ (only-a-local CORE_B runs, out/w_core.csv for every
campaign) and results/campaigns/core/<campaign>/CID/ (that campaign's C_core signals and placement batch);
raw data under $DATA_ROOT/campaigns/core/... in the same layout.

Usage:
  core.py wcore   --config CID [--campaigns c1,c2,c3,c4]
      writes results/campaigns/core/counters/CID/out/w_core.csv
  core.py signals --config CID --campaign C
      C_core added to C's signals.csv (C's M and w_core) -> $DATA_ROOT/campaigns/core/C/CID/signals.csv
      (+manifest), results/campaigns/core/C/CID/signals.csv.gz, signals.manifest.json
  core.py report  --config CID --campaign C
      reads core/C/CID/placement_runs.csv; writes out/latency.csv, out/headroom.csv,
      out/rank_agreement.csv, out/budget_split.csv
  core.py add     --config CID --counters C/counters.csv --signals RAW/signals.csv --wcore-out C/w_core.csv
      [--tor C/tor_arrays.json]: C_core inside one rep of the final run (step ctor of scripts/steps.sh)
  core.py pool    --configs CID,... [--campaigns ...]
      per-campaign core batches pooled with the estimator of results/report_numbers.md section 10
      (mean over campaigns of the per-campaign paired difference vs H; SE = max(across-campaign SE,
      sqrt(sum se_c^2)/n)), next to the main aggregate (results/csv/headroom_by_campaign.csv);
      writes results/campaigns/core/pooled_headroom.csv (or --out NAME)
"""
import argparse
import os
import shutil
import subprocess
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import analysis_lib as al  # noqa: E402
import analysis as an  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RES = os.path.join(REPO, "results")
A1, A3 = an.A1, an.A3
ARR = al.RANKED_ARRAYS


def item_of(placement):
    """counters.csv placement -> item name (local, remote, only_codes, only_codes_remote, ...)."""
    if placement in ("local", "remote"):
        return placement
    return os.path.basename(str(placement)).removesuffix(".txt")


def per_query(df):
    """CORE_B rows -> per item: A1/query (mean over rounds), its SE, AOL (sum A1 / sum A3), cycles per µs."""
    d = df[df["group"] == "CORE_B"].copy()
    d["item"] = d.placement.map(item_of)
    d["a1q"] = d[A1] / d.nq
    d["cyc_per_us"] = d.cycles / (d.timed_s * 1e6)
    g = d.groupby("item")
    return pd.DataFrame({"a1q": g.a1q.mean(), "a1q_se": g.a1q.sem(), "rounds": g.size(),
                         "aol": g[A1].sum() / g[A3].sum(), "cyc_per_us": g.cyc_per_us.mean()})


def w_core_table(local_only, camp, man, tor):
    """local_only: per_query of the core campaign's only-a-local runs; camp: per_query of one campaign."""
    rows = []
    rem, loc = camp.loc["remote", "a1q"], camp.loc["local", "a1q"]
    cyc_us = camp.cyc_per_us.mean()
    sav = {a: rem - local_only.loc[f"only_{a}", "a1q"] for a in ARR}
    add = sum(sav.values()) / (rem - loc)
    for a in ARR:
        mis = man["calibration"]["w"][a]["misses_per_query"]
        wt = man["calibration"]["w"][a]["w_us_per_miss"]
        t = tor["arrays"][a] if tor else {}
        rows.append({"array": a, "misses_per_query": mis,
                     "w_core": sav[a] / mis,
                     "w_core_se": np.hypot(camp.loc["remote", "a1q_se"], local_only.loc[f"only_{a}", "a1q_se"]) / mis,
                     "w_core_check": (camp.loc[f"only_{a}_remote", "a1q"] - loc) / mis,
                     "aol_core": camp.loc[f"only_{a}_remote", "aol"],
                     "w_us": wt, "w_cycles": wt * cyc_us, "core_cycles_per_us": cyc_us,
                     "lat_rem_uncore_cycles": t.get("lat_rem", np.nan),
                     "a1_saving_per_query": sav[a], "a1_remote_per_query": rem, "a1_local_per_query": loc,
                     "a1_only_local_per_query": local_only.loc[f"only_{a}", "a1q"],
                     "a1_only_remote_per_query": camp.loc[f"only_{a}_remote", "a1q"],
                     "additivity": add})
    return pd.DataFrame(rows)


def unc_ghz(campaign, cid):
    t = pd.read_csv(os.path.join(RES, "campaigns", campaign, cid, "tor.csv"))
    return float(t.unc_ghz.mean())


def wcore(a):
    R = os.path.join(RES, "campaigns", "core", "counters", a.config)
    lo = per_query(pd.read_csv(os.path.join(R, "counters.csv")))
    need = {f"only_{x}" for x in ARR}
    if not need <= set(lo.index):
        raise al.AnalysisError(f"core counters lack {sorted(need - set(lo.index))}")
    tabs = []
    for c in a.campaigns.split(","):
        C = os.path.join(RES, "campaigns", c, a.config)
        man = al.load_json(os.path.join(C, "signals.manifest.json"))
        tp = os.path.join(C, "tor_arrays.json")
        tor = al.load_json(tp) if os.path.exists(tp) else None
        t = w_core_table(lo, per_query(pd.read_csv(os.path.join(C, "counters.csv"))), man, tor)
        t["lat_rem_ns"] = t.lat_rem_uncore_cycles / unc_ghz(c, a.config)
        t.insert(0, "campaign", c)
        tabs.append(t)
    w = pd.concat(tabs, ignore_index=True)
    w.insert(0, "config", a.config)
    os.makedirs(os.path.join(R, "out"), exist_ok=True)
    w.to_csv(os.path.join(R, "out", "w_core.csv"), index=False, float_format="%.6g")
    pd.set_option("display.width", 250)
    cols = ["campaign", "array", "w_core", "w_core_se", "w_core_check", "aol_core", "w_us", "w_cycles",
            "lat_rem_uncore_cycles", "lat_rem_ns", "additivity"]
    print(w[cols].to_string(index=False))


def signals(a):
    """C_core for one campaign from its own PEBS samples (M) and its own w_core."""
    sc = a.campaign
    lo = per_query(pd.read_csv(os.path.join(RES, "campaigns", "core", "counters", a.config, "counters.csv")))
    C = os.path.join(RES, "campaigns", sc, a.config)
    w = w_core_table(lo, per_query(pd.read_csv(os.path.join(C, "counters.csv"))),
                     al.load_json(os.path.join(C, "signals.manifest.json")), None)
    wc = w.set_index("array").w_core.to_dict()   # full precision (w_core.csv is rounded)
    dr = os.environ.get("DATA_ROOT") or al.die("DATA_ROOT is not set")
    src = os.path.join(dr, "campaigns", sc, a.config, "signals.csv")
    raw = os.path.join(dr, "campaigns", "core", sc, a.config)
    R = os.path.join(RES, "campaigns", "core", sc, a.config)
    os.makedirs(raw, exist_ok=True)
    os.makedirs(R, exist_ok=True)
    s = pd.read_csv(src)
    smn = al.load_json(src + ".manifest.json")
    s["C_core"] = s.M * s.array.map(wc)
    s = s[["array", "page_index", "n_nodes", "H", "C_proxy", "samples", "M", "C_cal", "C_core"]]
    out = os.path.join(raw, "signals.csv")
    s.to_csv(out, index=False, float_format="%.8g")
    man = dict(smn)
    man.update({"signals": ["H", "C_proxy", "M", "C_cal", "C_core"], "signals_campaign": sc,
                "w_core_cycles_per_miss": wc,
                "definition": "C_core = M * w_core(a); w_core(a) = (A1[all remote] - A1[only a local]) / misses(a), "
                              "A1 per query (offcore_requests_outstanding.cycles_with_demand_data_rd)"})
    al.write_json(out + ".manifest.json", man)
    subprocess.run(f"gzip -c {out} > {os.path.join(R, 'signals.csv.gz')}", shell=True, check=True)
    shutil.copy(out + ".manifest.json", os.path.join(R, "signals.manifest.json"))
    print(f"C_core {sc}/{a.config}: w_core = " + ", ".join(f"{k} {v:.2f}" for k, v in wc.items()))


def pool(a):
    import report_numbers as rn
    main = pd.read_csv(os.path.join(RES, "csv", "headroom_by_campaign.csv"))
    rows = []
    for cfg in a.configs.split(","):
        frames = []
        for c in a.campaigns.split(","):
            p = os.path.join(RES, "campaigns", "core", c, cfg, "out", "headroom.csv")
            if os.path.exists(p):
                frames.append(pd.read_csv(p).assign(campaign=c))
        if not frames:
            continue
        core = pd.concat(frames, ignore_index=True)
        camps = sorted(core.campaign.unique())
        # C_core - C_cal paired within round, per campaign (same batches), as a diff_vs_H-shaped table
        for c in camps:
            r = pd.read_csv(os.path.join(RES, "campaigns", "core", c, cfg, "placement_runs.csv"))
            b = r[r.policy.isin(["local", "remote"])].pivot_table(index="round", columns="policy", values="mean_us")
            q = r[r.policy.isin(["C_core", "C_cal"])].merge(b.reset_index(), on="round")
            q["hr"] = (q.remote - q.mean_us) / (q.remote - q.local)
            w = q.pivot_table(index=["round", "budget_pct"], columns="policy", values="hr").reset_index()
            w["d"] = w.C_core - w.C_cal
            g = w.groupby("budget_pct").d.agg(["mean", "sem"]).reset_index()
            core = pd.concat([core, pd.DataFrame({"policy": "C_core-C_cal", "budget_pct": g.budget_pct.astype(int),
                                                  "headroom": np.nan, "diff_vs_H": g["mean"],
                                                  "diff_vs_H_se": g["sem"], "campaign": c})], ignore_index=True)
        for src, df, pols in (("core", core, ("C_core", "C_cal", "C_core-C_cal")),
                              ("main", main[(main.config == cfg) & main.campaign.isin(camps)], ("C_cal",))):
            for pol in pols:
                for b in (1, 5, 10):
                    g = df[(df.policy == pol) & (df.budget_pct == b)]
                    if g.empty:
                        continue
                    h, d, se, sig = rn.headroom_cell(g)
                    hh = 100 * df[(df.policy == "H") & (df.budget_pct == b)].headroom.mean()
                    rows.append({"config": cfg, "source": src, "campaigns": "+".join(sorted(g.campaign)),
                                 "policy": pol, "budget_pct": b, "headroom_pct": h, "headroom_H_pct": hh,
                                 "diff_vs_H_pts": d, "diff_vs_H_se_pts": se, "sig_2se": sig})
    out = pd.DataFrame(rows)
    out.to_csv(os.path.join(RES, "campaigns", "core", a.out), index=False, float_format="%.6g")
    pd.set_option("display.width", 250)
    print(out.to_string(index=False))


def report(a):
    R = os.path.join(RES, "campaigns", "core", a.campaign, a.config)
    os.makedirs(os.path.join(R, "out"), exist_ok=True)
    runs = pd.read_csv(os.path.join(R, "placement_runs.csv"))
    lat, hd, cv = an.headroom_stats(runs)
    for name, d in (("latency.csv", lat), ("headroom.csv", hd)):
        d = d.copy()
        d.insert(0, "config", a.config)
        d.to_csv(os.path.join(R, "out", name), index=False, float_format="%.6g")
    s = pd.read_csv(os.path.join(R, "signals.csv.gz"))
    arr, pg = s.array.to_numpy(), s.page_index.to_numpy()
    sp = [{"config": a.config, "pair": f"{x} vs {y}", "spearman": al.spearman(s[x], s[y])}
          for x, y in (("C_core", "C_cal"), ("C_core", "M"), ("C_core", "H"), ("C_cal", "H"), ("C_cal", "M"))]
    rows = []
    for pol in ("C_core", "C_cal", "H"):
        for b in (1, 5, 10):
            n = al.budget_count(len(s), b)
            top = al.top_n(s[pol].to_numpy(np.float64), arr, pg, n)
            cnt = pd.Series(arr[top]).value_counts()
            rows.append({"config": a.config, "policy": pol, "budget_pct": b, "pages": n,
                         **{f"{x}_pages": int(cnt.get(x, 0)) for x in ARR},
                         **{f"{x}_share": float(cnt.get(x, 0)) / n for x in ARR}})
    pd.DataFrame(sp).to_csv(os.path.join(R, "out", "rank_agreement.csv"), index=False, float_format="%.6g")
    pd.DataFrame(rows).to_csv(os.path.join(R, "out", "budget_split.csv"), index=False, float_format="%.6g")
    hd = hd.assign(sig_2se=(hd.diff_vs_H.abs() > 2 * hd.diff_vs_H_se))
    pd.set_option("display.width", 250)
    print(f"rounds {runs['round'].nunique()}; bounds CV: local {cv['local']:.4f}, remote {cv['remote']:.4f}")
    print(hd.to_string(index=False))
    print(pd.DataFrame(sp).to_string(index=False))
    print(pd.DataFrame(rows).to_string(index=False))


def add(a):
    """C_core inside one campaign (rep<k> of the final run): every CORE_B run, including the only-a-local
    ones, is in that campaign's own counters.csv. Same w_core and C_core formulas as wcore/signals above.
    Adds the C_core column to --signals in place (keeping every other column) and its manifest."""
    cnt = per_query(pd.read_csv(a.counters))
    need = {f"only_{x}" for x in ARR} | {f"only_{x}_remote" for x in ARR} | {"local", "remote"}
    if not need <= set(cnt.index):
        raise al.AnalysisError(f"{a.counters} lacks CORE_B runs for {sorted(need - set(cnt.index))}")
    man = al.load_json(a.signals + ".manifest.json")
    tor = al.load_json(a.tor) if a.tor and os.path.exists(a.tor) else None
    w = w_core_table(cnt, cnt, man, tor)
    w.insert(0, "config", a.config)
    w.to_csv(a.wcore_out, index=False, float_format="%.6g")
    wc = w.set_index("array").w_core.to_dict()   # full precision (the csv is rounded)
    s = pd.read_csv(a.signals)
    s["C_core"] = s.M * s.array.map(wc)
    s.to_csv(a.signals, index=False, float_format="%.8g")
    man["signals"] = [x for x in man.get("signals", []) if x != "C_core"] + ["C_core"]
    man["w_core_cycles_per_miss"] = wc
    man["definition_C_core"] = ("C_core = M * w_core(a); w_core(a) = (A1[all remote] - A1[only a local]) / misses(a), "
                                "A1 per query (offcore_requests_outstanding.cycles_with_demand_data_rd)")
    al.write_json(a.signals + ".manifest.json", man)
    print(f"C_core {a.config}: w_core = " + ", ".join(f"{k} {v:.2f}" for k, v in wc.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("wcore", "signals", "report", "pool", "add"))
    ap.add_argument("--config")
    ap.add_argument("--configs", default="sift_r90,gist_r90")
    ap.add_argument("--campaign")
    ap.add_argument("--out", default="pooled_headroom.csv", help="pool: file name under results/campaigns/core/")
    ap.add_argument("--campaigns", default="c1,c2,c3,c4")
    ap.add_argument("--counters", help="add: the campaign's counters.csv (all CORE_B runs)")
    ap.add_argument("--signals", help="add: signals.csv to extend with C_core (manifest next to it)")
    ap.add_argument("--tor", help="add: tor_arrays.json (optional, for the Latency_rem column)")
    ap.add_argument("--wcore-out", help="add: where to write the w_core table")
    a = ap.parse_args(argv)
    try:
        {"wcore": wcore, "signals": signals, "report": report, "pool": pool, "add": add}[a.cmd](a)
    except al.AnalysisError as e:
        print(f"core: FATAL {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
