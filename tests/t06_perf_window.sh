#!/usr/bin/env bash
# T6: perf counts are restricted to the search window: doubling the query
# count roughly doubles counts (+-5%); an (almost) empty window counts ~0.
# Also: no silent fallback when FIFO control is unavailable (R3).
TID=T6; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t6"; rm -rf "$O"; mkdir -p "$O/perfdir" "$O/gates"
# --- local plumbing
fake="$O/fake_perf"; printf '#!/bin/sh\n[ "$1" = --version ] && echo "perf version 5.15.0" && exit 0\nexit 1\n' >"$fake"; chmod +x "$fake"
GATES="$O/gates" PERF_DIR="$O/perfdir" PERF="$fake" PERF_PROBE_FORCE=1 "$REPO/exp/perf_probe.sh" >/dev/null 2>&1; rc=$?
[ $rc = 11 ] && [ -f "$O/gates/G1.md" ] || fail "perf_probe with a broken perf should stop at G1 (rc=$rc)"
old="$O/old_perf"; printf '#!/bin/sh\necho "perf version 5.4.0"\n' >"$old"; chmod +x "$old"
GATES="$O/gates" PERF_DIR="$O/perfdir" PERF="$old" PERF_PROBE_FORCE=1 "$REPO/exp/perf_probe.sh" >/dev/null 2>&1
[ $? = 11 ] || fail "perf 5.4 should stop at G1"
PERF_DIR="$O/perfdir" python3 "$REPO/exp/perf_run.py" --group G1 --csv "$O/x.csv" --run-id t6 --placement local --ef 16 >/dev/null 2>&1
[ $? = 11 ] || fail "perf_run in fifo mode without a passing probe must stop at G1 (no fallback)"
PERF_MODE=bogus PERF_DIR="$O/perfdir" python3 "$REPO/exp/perf_run.py" --group G1 --csv "$O/x.csv" --run-id t6 --placement local --ef 16 >/dev/null 2>&1
[ $? = 2 ] || fail "unknown PERF_MODE must be rejected"
python3 "$REPO/exp/perf_run.py" --group G2 --csv "$O/x.csv" --run-id t6 --placement remote --ef 64 --dry-run | grep -q 'mode=fifo' || fail "dry-run"
if ! have_pmu || [ "$(numa_nodes)" -lt 2 ]; then
  skip "plumbing OK (G1 stop on broken/old perf, no fallback without probe, mode validation); server half needs perf + PMU"
fi
# --- server half
GATES="$O/gates" "$REPO/exp/perf_probe.sh" >"$O/probe.log" 2>&1 || fail "perf probe failed: $(tail -3 "$O/probe.log")"
for nq in 5000 10000 1; do
  python3 "$REPO/exp/perf_run.py" --group G1 --csv "$O/t6.csv" --run-id "t6_nq$nq" --placement local --ef 64 --nq "$nq" >>"$O/run.log" 2>&1 \
    || fail "perf_run nq=$nq failed"
done
python3 - "$O/t6.csv" <<'PY'
import sys, pandas as pd
d = pd.read_csv(sys.argv[1]).set_index("nq")
r = d.loc[10000, "cycles"] / d.loc[5000, "cycles"]; e = d.loc[1, "cycles"] / d.loc[5000, "cycles"]
ri = d.loc[10000, "instructions"] / d.loc[5000, "instructions"]
ok = abs(r - 2) <= 0.10 and abs(ri - 2) <= 0.10 and e < 0.01
print(("PASS" if ok else "FAIL") + f" T6: cycles ratio 2x queries = {r:.3f}, instructions {ri:.3f}, 1-query window / 5000 = {e:.4f}")
sys.exit(0 if ok else 1)
PY
