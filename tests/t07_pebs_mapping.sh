#!/usr/bin/env bash
# T7: PEBS address mapping. A synthetic program reads one known page with
# cache-missing loads; >= 95% of its samples must map to that page via
# scripts/parse_perf.py. Local half: parse_perf on a synthetic perf-script file.
TID=T7; source "$(dirname "$0")/lib.sh"
F="$TEST_OUT/fixtures"; O="$TEST_OUT/t7"; mkdir -p "$O"
out=$(python3 "$REPO/tests/test_analysis.py" "$F" "$O/py" t7) || fail "local half: $out"
if ! have_pmu || [ "$(numa_nodes)" -lt 2 ]; then skip "local half OK (${out#PASS T7: }); server half needs PEBS + 2 nodes"; fi
perf record -e mem_load_l3_miss_retired.remote_dram:pp -c 50 -d -W -o "$O/perf.data" -- \
  numactl --cpunodebind=0 --membind=0 "$BIN/pebs_synth" page "$O/layout.json" 20000000 1 >"$O/record.log" 2>&1 || fail "perf record failed"
python3 "$REPO/scripts/parse_perf.py" --perf-data "$O/perf.data" --layout "$O/layout.json" --out "$O/synth" >"$O/parse.log" 2>&1 || fail "parse_perf failed"
frac=$(python3 -c "
import sys; sys.path.insert(0, '$REPO/tests'); import test_analysis as t
print(f'{t.target_fraction(\"$O/layout.json\", \"$O/synth\"):.4f}')")
n=$(jq .samples_pid "$O/synth.summary.json")
python3 -c "import sys; sys.exit(0 if $frac >= 0.95 and $n >= 100 else 1)" || fail "only $frac of $n samples on the target page"
pass "$frac of $n remote-DRAM samples mapped to the known page"
