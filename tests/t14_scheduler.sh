#!/usr/bin/env bash
# T14: scheduler class rules, C_TOR soft wait, dry-run simulation.
TID=T14; source "$(dirname "$0")/lib.sh"
[ -d /proc/self ] || skip "needs /proc (Linux)"
out=$(python3 "$REPO/tests/test_pipeline.py" scheduler "$TEST_OUT/t14" 2>&1) || fail "$(printf %s "$out" | tail -c 600)"
pass "${out#OK: }"
