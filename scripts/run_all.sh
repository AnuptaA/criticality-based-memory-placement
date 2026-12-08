#!/usr/bin/env bash
# The experiment driver: one campaign = one full measured pass over the
# configurations (scripts/workloads.py). See scripts/scheduler.py for step classes,
# lanes, time guards and checkpoints, and docs/RUNBOOK.md for operation.
#
#   scripts/run_all.sh --dry-run --start 15:00 [--write-runbook]   plan with milestones
#   scripts/run_all.sh [--campaign c1] [--scope main|all]          run (resumes from checkpoints)
source "$(dirname "$0")/common.sh"
exec python3 "$REPO/scripts/scheduler.py" "$@"
