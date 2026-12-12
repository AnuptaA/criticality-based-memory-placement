#!/usr/bin/env bash
# Run the test suite. Prints PASS/FAIL/SKIP per test with reasons and exits
# nonzero on any FAIL.
#   tests/run_all.sh                    all tests, local or server
#   tests/run_all.sh --server-only      only server-only tests (T5 T6 T7 T8 T11)
#   tests/run_all.sh --require-server   treat SKIP as FAIL (used by scripts/run_all.sh)
#   tests/run_all.sh --only T3          one test (T2 runs first for T3)
cd "$(dirname "$0")/.."
source tools/env.sh
ALL=(T0 T1 T2 T3 T5 T6 T7 T8 T9 T10 T11 T12 T13 T14 T15); SERVER=(T5 T6 T7 T8 T11)
declare -A FILE=([T0]=t00_build [T1]=t01_recall [T2]=t02_trace_invariants [T3]=t03_trace_threads
  [T5]=t05_placement [T6]=t06_perf_window [T7]=t07_pebs_mapping [T8]=t08_timing_noise
  [T9]=t09_split_hygiene [T10]=t10_analysis [T11]=t11_page_identity [T12]=t12_workloads [T13]=t13_tor [T14]=t14_scheduler [T15]=t15_campaigns)
SEL=("${ALL[@]}"); REQ=0
while [ $# -gt 0 ]; do case "$1" in
  --server-only) SEL=("${SERVER[@]}"); shift ;; --require-server) REQ=1; shift ;;
  --only) SEL=("$2"); [[ "$2" == T3 ]] && SEL=(T2 "$2"); shift 2 ;;
  *) echo "unknown option $1"; exit 2 ;; esac; done
export TEST_OUT="${TEST_OUT:-$DATA_ROOT/test_out}"; mkdir -p "$TEST_OUT"
python3 tests/make_fixtures.py "$TEST_OUT/fixtures" >/dev/null || { echo "FAIL fixtures: make_fixtures.py"; exit 1; }
np=0; nf=0; ns=0; summary=()
for t in "${SEL[@]}"; do
  t0=$(date +%s)
  out=$(bash "tests/${FILE[$t]}.sh" 2>"$TEST_OUT/${t}.stderr"); rc=$?
  line=$(grep -E "^(PASS|FAIL|SKIP) $t" <<<"$out" | tail -1)
  [ -z "$line" ] && line="FAIL $t: no result line (rc=$rc); stderr: $(tail -3 "$TEST_OUT/${t}.stderr" | tr '\n' ' ')"
  if [ $rc = 77 ] && [ $REQ = 1 ]; then line="FAIL $t: skipped but --require-server was given (${line#SKIP $t: })"; rc=1; fi
  [ $rc != 0 ] && [ $rc != 77 ] && [[ $line == PASS* ]] && line="FAIL $t: exit code $rc"
  echo "$line  [$(( $(date +%s) - t0 ))s]"
  case "$line" in PASS*) np=$((np+1)) ;; SKIP*) ns=$((ns+1)) ;; *) nf=$((nf+1)) ;; esac
done
echo "tests: $np passed, $nf failed, $ns skipped"
[ $nf = 0 ]
