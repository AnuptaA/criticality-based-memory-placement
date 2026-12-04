#!/usr/bin/env bash
# T15: campaign aggregation and the analysis/figure chain on synthetic campaigns.
TID=T15; source "$(dirname "$0")/lib.sh"
out=$(FIXTURES="$TEST_OUT/fixtures" python3 "$REPO/tests/test_pipeline.py" campaign "$TEST_OUT/t15" 2>&1) || fail "$(printf %s "$out" | tail -c 800)"
pass "$(printf %s "$out" | tail -1 | sed "s/^OK: //")"
