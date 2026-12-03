#!/usr/bin/env bash
# Operator chain (outside repo): run v2 steps in order; verify settings before each; stop on failure.
# Usage: ~/chain_v2.sh "W:step[:ENV=V,...]" ...
export PERF_ALLOW_MISSING=1
cd ~/repo || exit 1
for spec in "$@"; do
  IFS=: read -r w s envs <<<"$spec"
  while [ -f ~/run_hold ]; do echo "[$(date +%T)] HOLD before $spec"; sleep 30; done
  if [ "$s" = tests ]; then
    tests/run_all.sh > ~/tests_v2.log 2>&1; rc=$?; tail -1 ~/tests_v2.log
  else
    tools/machine_settings.sh >/dev/null || { echo "[$(date +%T)] CHAIN STOP: settings before $spec"; exit 20; }
    [ "$(cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | sort -u)" = performance ] || { echo "[$(date +%T)] CHAIN STOP: governor"; exit 20; }
    ev=${envs//,/ }; env W="$w" ${ev//+/,} exp/run_v2.sh "$s"; rc=$?
  fi
  echo "[$(date +%T)] CHAIN: $spec exit $rc"
  [ $rc = 0 ] || { echo "[$(date +%T)] CHAIN STOP at $spec"; exit $rc; }
  (cd ~/repo && tools/git_push.sh "v2: $spec done" results NOTES.md exp/pagelists >/dev/null 2>&1 &)
done
echo "[$(date +%T)] CHAIN DONE: $*"
