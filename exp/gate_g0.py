#!/usr/bin/env python3
"""Decision gate G0 (revised, R2) on the A2 baseline.

Stops (exit 10) only if:
  1. recall@10 at any ef differs from this index file's index_manifest value;
  2. at ef 64 the mean-latency ratio remote/local is outside [1.2, 1.8];
  3. the coefficient of variation across repeats exceeds 3% for any
     (placement, ef).
The comparison with the old c6420 baseline (results/csv/legacy_baseline.csv)
is informational only and is written to results/csv/g0_comparison.csv and
results/gates/G0_info.md (appended to NOTES.md by run_all.sh).

Usage: gate_g0.py --a2 results/csv/a2_baseline.csv --index-manifest M.json
"""
import argparse
import json
import os
import sys

import pandas as pd

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EXIT_G0 = 10


def evaluate(a2, man, lo=1.2, hi=1.8, cv_max=0.03):
    problems = []
    for ef, g in a2.groupby("ef"):
        want = man["recall10"].get(str(int(ef)))
        if want is None:
            continue
        got = g["recall10"].unique()
        if len(got) != 1 or abs(got[0] - want) > 1e-9:
            problems.append(f"recall@10 at ef={ef}: {list(got)} != index manifest {want}")
    stats = a2.groupby(["placement", "ef"])["mean_us"].agg(["mean", "std", "count"]).reset_index()
    stats["cv"] = stats["std"] / stats["mean"]
    for _, r in stats.iterrows():
        if r["count"] > 1 and r["cv"] > cv_max:
            problems.append(f"CV {r['cv'] * 100:.2f}% > {cv_max * 100:.0f}% for {r['placement']} ef={r['ef']}")
    s64 = stats[stats.ef == 64].set_index("placement")["mean"]
    ratio = float("nan")
    if {"local", "remote"} <= set(s64.index):
        ratio = s64["remote"] / s64["local"]
        if not (lo <= ratio <= hi):
            problems.append(f"remote/local latency ratio at ef=64 is {ratio:.3f}, outside [{lo}, {hi}]")
    else:
        problems.append("missing local or remote runs at ef=64")
    return problems, stats, ratio


def comparison(stats, legacy_csv):
    if not os.path.exists(legacy_csv):
        return None
    old = pd.read_csv(legacy_csv).groupby(["placement", "ef"])["latency_us"].mean().rename("old_mean_us")
    new = stats.set_index(["placement", "ef"])["mean"].rename("new_mean_us")
    df = pd.concat([old, new], axis=1).reset_index()
    df["new_over_old"] = df["new_mean_us"] / df["old_mean_us"]
    return df


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--a2", required=True)
    ap.add_argument("--index-manifest", required=True)
    ap.add_argument("--legacy", default=os.path.join(REPO, "results", "csv", "legacy_baseline.csv"))
    ap.add_argument("--out-dir", default=os.path.join(REPO, "results"))
    a = ap.parse_args(argv)
    a2 = pd.read_csv(a.a2)
    man = json.load(open(a.index_manifest))
    problems, stats, ratio = evaluate(a2, man)
    cmp = comparison(stats, a.legacy)
    os.makedirs(os.path.join(a.out_dir, "gates"), exist_ok=True)
    info = [f"G0 check ({'STOP' if problems else 'pass'}). remote/local ratio at ef 64: {ratio:.3f}",
            f"New runs: faiss_lib={a2['faiss_lib'].iloc[0]}, simd_level={a2['simd_level'].iloc[0]}",
            "", "Per (placement, ef): mean latency (us), CV:"]
    info += [f"- {r.placement} ef={r.ef}: {r['mean']:.1f} us, CV {r.cv * 100:.2f}% (n={r['count']})"
             for _, r in stats.iterrows()]
    if cmp is not None:
        cmp.to_csv(os.path.join(a.out_dir, "csv", "g0_comparison.csv"), index=False)
        info += ["", "Old c6420 baseline vs new (information only, not a gate; old runs linked libfaiss.a, "
                     "probably without AVX2 kernels, and bound all process memory):"]
        info += [f"- {r.placement} ef={r.ef}: old {r.old_mean_us:.1f} us, new {r.new_mean_us:.1f} us "
                 f"({r.new_over_old:.2f}x)" for r in cmp.itertuples() if pd.notna(r.new_mean_us)]
    if problems:
        info += ["", "G0 STOP conditions:"] + [f"- {p}" for p in problems]
    text = "\n".join(info) + "\n"
    open(os.path.join(a.out_dir, "gates", "G0_info.md" if not problems else "G0.md"), "w").write(text)
    print(text)
    return EXIT_G0 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
