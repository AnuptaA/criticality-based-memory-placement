#!/usr/bin/env bash
# T8: timing noise. CV across 5 repeats < 3% for local and remote at ef 64,
# configurations interleaved (separate processes).
TID=T8; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t8"; rm -rf "$O"; mkdir -p "$O"
python3 - <<'PY' || fail "CV helper"
import sys; sys.path.insert(0, "exp"); import gate_g0, pandas as pd
d = pd.DataFrame({"placement": ["local"] * 5, "ef": [64] * 5, "mean_us": [100, 101, 99, 100, 100], "recall10": [0.9] * 5})
_, st, _ = gate_g0.evaluate(d, {"recall10": {}})
assert abs(st["cv"].iloc[0] - pd.Series([100, 101, 99, 100, 100]).std() / 100) < 1e-12
PY
if [ "$(numa_nodes)" -lt 2 ]; then skip "plumbing OK (CV computation); server half needs 2 NUMA nodes"; fi
for r in 0 1 2 3 4; do for pl in local remote; do
  NUMACTL "$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 64 --placement "$pl" --out "$O/$pl.jsonl" >/dev/null 2>&1 || fail "hnsw_run $pl"
done; done
python3 - "$O" <<'PY'
import json, sys, statistics as st
bad, msg = [], []
for pl in ("local", "remote"):
    m = [json.loads(l)["mean_us"] for l in open(f"{sys.argv[1]}/{pl}.jsonl")]
    cv = st.stdev(m) / st.mean(m); msg.append(f"{pl} CV {cv*100:.2f}%")
    if cv >= 0.03: bad.append(pl)
print(("FAIL" if bad else "PASS") + " T8: " + ", ".join(msg))
sys.exit(1 if bad else 0)
PY
