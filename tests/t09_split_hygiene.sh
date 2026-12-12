#!/usr/bin/env bash
# T9: page lists and rankings come only from training-query artifacts
# (manifest field checked in code); random lists byte-identical per seed.
TID=T9; source "$(dirname "$0")/lib.sh"
python3 "$REPO/tests/test_analysis.py" "$TEST_OUT/fixtures" "$TEST_OUT/t9" t9
