#!/usr/bin/env bash
# The experiment driver: one campaign = one full measured pass over the
# configurations (exp/workloads.py). See exp/scheduler.py for step classes,
# lanes, time guards and checkpoints, and docs/RUNBOOK.md for operation.
#
#   exp/run_all.sh --dry-run --start 15:00 [--write-runbook]   plan with milestones
#   exp/run_all.sh [--campaign c1] [--scope main|all]          run (resumes from checkpoints)
source "$(dirname "$0")/common.sh"
exec python3 "$REPO/exp/scheduler.py" "$@"
