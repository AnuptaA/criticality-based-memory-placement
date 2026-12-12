#!/usr/bin/env bash
# Server machine settings for every experiment (idempotent); verifies each.
# THP never, kernel.numa_balancing=0, kernel.perf_event_paranoid=-1, kernel.perf_cpu_time_max_percent=0,
# kernel.perf_event_max_sample_rate=100000, performance governor.
source "$(dirname "$0")/env.sh"
if [ "$IN_CONTAINER" = 1 ]; then echo "machine_settings: SKIP (container)"; exit 0; fi
S=sudo; [ "$(id -u)" = 0 ] && S=""
fail=0
echo never | $S tee /sys/kernel/mm/transparent_hugepage/enabled >/dev/null
grep -q '\[never\]' /sys/kernel/mm/transparent_hugepage/enabled || { echo "machine_settings: THP still enabled"; fail=1; }
$S sysctl -q kernel.numa_balancing=0
[ "$(cat /proc/sys/kernel/numa_balancing)" = 0 ] || { echo "machine_settings: numa_balancing not 0"; fail=1; }
$S sysctl -q kernel.perf_event_paranoid=-1
[ "$(cat /proc/sys/kernel/perf_event_paranoid)" = -1 ] || { echo "machine_settings: perf_event_paranoid not -1"; fail=1; }
# PEBS: allow high sample rates. perf_cpu_time_max_percent=0 turns off the kernel's automatic lowering of
# perf_event_max_sample_rate when perf interrupts run long.
# The kernel refuses writes to perf_event_max_sample_rate while perf_cpu_time_max_percent is 0, so set
# the rate under the default (25) first, then turn the automatic lowering off.
$S sysctl -q kernel.perf_cpu_time_max_percent=25
$S sysctl -q kernel.perf_event_max_sample_rate=100000 || true
$S sysctl -q kernel.perf_cpu_time_max_percent=0
[ "$(cat /proc/sys/kernel/perf_cpu_time_max_percent)" = 0 ] || { echo "machine_settings: perf_cpu_time_max_percent not 0"; fail=1; }
[ "$(cat /proc/sys/kernel/perf_event_max_sample_rate)" = 100000 ] || { echo "machine_settings: perf_event_max_sample_rate not 100000"; fail=1; }
echo "machine_settings: perf_event_max_sample_rate=$(cat /proc/sys/kernel/perf_event_max_sample_rate) perf_cpu_time_max_percent=$(cat /proc/sys/kernel/perf_cpu_time_max_percent)"
if command -v cpupower >/dev/null; then
  $S cpupower frequency-set -g performance >/dev/null 2>&1 || echo "machine_settings: cpupower failed (logged, continuing)"
fi
gov=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo n/a)
echo "machine_settings: governor=$gov thp=$(cat /sys/kernel/mm/transparent_hugepage/enabled) numa_balancing=$(cat /proc/sys/kernel/numa_balancing) paranoid=$(cat /proc/sys/kernel/perf_event_paranoid)"
exit $fail
