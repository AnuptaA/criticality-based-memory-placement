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
# event detection: fake perf whose listing lacks one event, or whose PEBS record fails
all_ev=$(cd "$REPO/exp" && python3 -c 'import perf_run; print("\n".join(e for g in perf_run.GROUPS.values() for s in g for e in s))')
mkfake() {  # name listing_filter record_rc
  printf '%s\n' "$all_ev" | grep -v "$2" >"$O/$1.list"
  printf '#!/bin/sh\n[ "$1" = list ] && cat "%s" && exit 0\n[ "$1" = record ] && exit %s\nexit 1\n' "$O/$1.list" "$3" >"$O/$1"
  chmod +x "$O/$1"
}
# evc: as without approval (PERF_ALLOW_MISSING cleared even if the suite runs with it); evca: with it set
evc() { env -u PERF_ALLOW_MISSING PERF_DIR="$O/perfdir" python3 "$REPO/exp/perf_events_check.py" --perf "$O/$1" --out "$O/$1.json" >"$O/$1.log" 2>&1; }
evca() { env PERF_ALLOW_MISSING=1 PERF_DIR="$O/perfdir" python3 "$REPO/exp/perf_events_check.py" --perf "$O/$1" --out "$O/$1.json" >"$O/$1.log" 2>&1; }
mkfake ev_ok '^$' 0;          evc ev_ok;  [ $? = 0 ] || fail "event check with all events should pass: $(cat "$O/ev_ok.log")"
mkfake ev_nounc unc_m_cas 0;  evc ev_nounc; [ $? = 11 ] && grep -q 'unc_m_cas_count.rd' "$O/ev_nounc.log" || fail "missing uncore event must stop at G1 and be named"
evca ev_nounc || fail "PERF_ALLOW_MISSING=1 should continue"
# perf 5.15 lists only longer names containing the event (unc_m_cas_count.rd_reg, "Derived from unc_m_cas_count.rd.")
mkfake ev_prefix '^unc_m_cas_count.rd$' 0; printf '  unc_m_cas_count.rd_reg\n       [Derived from unc_m_cas_count.rd.]\n' >>"$O/ev_prefix.list"
rm -f "$O/perfdir/.perf_list.txt"; evc ev_prefix; [ $? = 11 ] && grep -q 'unc_m_cas_count.rd' "$O/ev_prefix.log" || fail "an event listed only as a prefix of other names must count as missing"
mkfake ev_nog5 mem_inst_retired.all_loads 0; evc ev_nog5; [ $? = 0 ] || fail "optional group G5 must not be required by the event check: $(cat "$O/ev_nog5.log")"
rm -f "$O/perfdir/.perf_list.txt"; g5=$(cd "$REPO/exp" && PERF_DIR="$O/perfdir" python3 -c "import perf_run as p; print(p.resolve_events('G5', '$O/ev_ok')[0][0])")
[ "$g5" = "cpu/mem-loads,ldlat=30/" ] || fail "raw cpu/... events must resolve without being listed (got '$g5')"; rm -f "$O/perfdir/.perf_list.txt"
mkfake ev_nocore cycle_activity.stalls_l3_miss 0; evca ev_nocore
[ $? = 11 ] && grep -q 'uncore events only' "$O/ev_nocore.log" || fail "PERF_ALLOW_MISSING=1 must not skip a missing core event"
mkfake ev_nopebs '^$' 1;      evc ev_nopebs; [ $? = 11 ] && grep -q 'PEBS:mem_load_l3_miss_retired.remote_dram:pp' "$O/ev_nopebs.log" || fail "unopenable PEBS event must stop at G1"
evca ev_nopebs; [ $? = 11 ] || fail "PERF_ALLOW_MISSING=1 must not skip an unopenable PEBS event"
if ! have_pmu || [ "$(numa_nodes)" -lt 2 ]; then
  skip "plumbing OK (G1 stop on broken/old perf, no fallback without probe, mode validation, event detection); server half needs perf + PMU"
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
