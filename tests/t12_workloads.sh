#!/usr/bin/env bash
# T12: workloads (Zipf determinism, 1/rank^s popularity) and ef selection logic.
TID=T12; source "$(dirname "$0")/lib.sh"
out=$(python3 "$REPO/tests/test_pipeline.py" workloads "$TEST_OUT/t12" 2>&1) || fail "$(printf %s "$out" | tail -c 600)"
pass "${out#OK: }"
