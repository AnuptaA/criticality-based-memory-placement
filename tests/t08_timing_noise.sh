#!/usr/bin/env bash
# T8: timing noise. CV across 5 repeats < 3% for local and remote at ef 64 (SIFT),
# configurations interleaved (separate processes).
TID=T8; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t8"; rm -rf "$O"; mkdir -p "$O"
python3 - <<'PY' || fail "CV helper"
import sys; sys.path.insert(0, "scripts"); import analysis, pandas as pd
m = [100, 101, 99, 100, 100]
d = pd.DataFrame([{"round": r, "policy": p, "budget_pct": None, "mean_us": v * (2 if p == "remote" else 1),
                   "p50_us": v, "p99_us": v} for r, v in enumerate(m) for p in ("local", "remote")])
_, _, cv = analysis.headroom_stats(d)
assert abs(cv["local"] - pd.Series(m).std() / 100) < 1e-12 and abs(cv["remote"] - cv["local"]) < 1e-12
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
