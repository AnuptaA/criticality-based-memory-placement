#!/usr/bin/env bash
# T4: for every node and every f, approach + converge == unsplit totals.
TID=T4; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t2/tN"
[ -f "$O/vec_batch.npy" ] || fail "run T2 first"
py - "$O" <<'PY'
import json, sys, numpy as np, pandas as pd
d = sys.argv[1]; m = json.load(open(f"{d}/manifest.json"))
vt = np.load(f"{d}/vec_batch.npy").sum(1); n0 = np.load(f"{d}/nbr0.npy")
h = pd.read_csv(f"{d}/phase_hist.csv")
bad = []
for f in m["f_values"]:
    va, vc = np.load(f"{d}/vec_app_f{f}.npy"), np.load(f"{d}/vec_conv_f{f}.npy")
    na, nc = np.load(f"{d}/nbr0_app_f{f}.npy"), np.load(f"{d}/nbr0_conv_f{f}.npy")
    if not np.array_equal(va.astype(np.int64) + vc, vt): bad.append(f"vec f={f}")
    if not np.array_equal(na.astype(np.int64) + nc, n0): bad.append(f"nbr0 f={f}")
    if h[h.f == f]["count"].sum() != vt.sum(): bad.append(f"phase_hist f={f}")
print(("FAIL T4: " + ", ".join(bad)) if bad else f"PASS T4: approach+converge == totals for f={m['f_values']} over {len(vt)} nodes")
sys.exit(1 if bad else 0)
PY
