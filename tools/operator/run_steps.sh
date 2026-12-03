#!/usr/bin/env bash
# Operator wrapper (not in repo): run exp/run_all.sh one step at a time so code
# can be merged into ~/repo between steps. Before each step: wait while
# ~/run_hold exists, then re-apply + verify machine settings (stop on failure).
# Usage: ~/run_steps.sh STEP [STEP...]   (env PERF_ALLOW_MISSING=1 exported)
export PERF_ALLOW_MISSING=1
cd ~/repo || exit 1
for s in "$@"; do
  while [ -f ~/run_hold ]; do echo "[$(date +%T)] HOLD before $s (rm ~/run_hold to continue)"; sleep 30; done
  tools/machine_settings.sh || { echo "[$(date +%T)] STOP: machine settings verification failed before $s"; exit 20; }
  gov=$(cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | sort -u)
  [ "$gov" = performance ] || { echo "[$(date +%T)] STOP: governor '$gov' before $s"; exit 20; }
  exp/run_all.sh --only "$s"; rc=$?
  echo "[$(date +%T)] WRAPPER: step $s exit $rc"
  [ $rc = 0 ] || exit $rc
done
echo "[$(date +%T)] WRAPPER: all requested steps done: $*"
