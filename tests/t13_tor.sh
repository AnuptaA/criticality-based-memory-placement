#!/usr/bin/env bash
# T13: uncore TOR event builder (fake sysfs), perf stat parser, G5 decision logic.
TID=T13; source "$(dirname "$0")/lib.sh"
out=$(python3 "$REPO/tests/test_pipeline.py" tor "$TEST_OUT/t13" 2>&1) || fail "$(printf %s "$out" | tail -c 600)"
pass "${out#OK: }"
