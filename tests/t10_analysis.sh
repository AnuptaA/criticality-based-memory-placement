#!/usr/bin/env bash
# T10: analysis + plotting scripts on synthetic inputs with known answers.
TID=T10; source "$(dirname "$0")/lib.sh"
python3 "$REPO/tests/test_analysis.py" "$TEST_OUT/fixtures" "$TEST_OUT/t10" t10
