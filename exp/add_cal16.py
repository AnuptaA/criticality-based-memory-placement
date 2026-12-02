#!/usr/bin/env python3
"""Add the load-aware calibrated criticality C_cal16 to a metrics_v2 table (A, 2026-12-02 evening, item 2).

  C_cal16(p) = M_long(p) x w16(array(p))

w16(a) comes from the 16-thread batched calibration (calib16_w.json, key w.<array>.w16, us saved per remote miss
per query, using the 1-thread M_long misses per query). Every other column is copied unchanged; pages of arrays
without a w16 get NaN (as C_cal does).

  add_cal16.py --metrics metrics_v2.csv --w16 calib16_w.json --out metrics_v2_cal16.csv
"""
import argparse
import json
import sys

import numpy as np
import pandas as pd


def add_cal16(df, w16):
    out = df.copy()
    out["C_cal16"] = out.M_long * out.array.map({a: v["w16"] for a, v in w16["w"].items()})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--metrics", required=True)
    ap.add_argument("--w16", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    w16 = json.load(open(a.w16))
    df = add_cal16(pd.read_csv(a.metrics), w16)
    if df.C_cal16.notna().sum() == 0:
        sys.exit("add_cal16: no page got a C_cal16 value")
    df.to_csv(a.out, index=False, float_format="%.6g")
    man = json.load(open(a.metrics + ".manifest.json"))  # same pages, same training query set
    man.update({"source_metrics_v2": a.metrics, "w16_source": a.w16, "C_cal16": "M_long x w16(array)"})
    json.dump(man, open(a.out + ".manifest.json", "w"), indent=1)
    print(f"C_cal16: {int(df.C_cal16.notna().sum())} pages, w16 "
          + ", ".join(f"{k} {v['w16']:.4g}" for k, v in w16["w"].items()) + f" -> {a.out}")


if __name__ == "__main__":
    main()
