#!/usr/bin/env bash
# T13: uncore TOR event builder (fake sysfs), perf stat parser, G5 decision logic, G5 chase window.
# Server half: a short remote pointer chase counted in its timed loop only (G5 check 1 conditions).
TID=T13; source "$(dirname "$0")/lib.sh"
out=$(python3 "$REPO/tests/test_pipeline.py" tor "$TEST_OUT/t13" 2>&1) || fail "$(printf %s "$out" | tail -c 600)"
msg="${out#OK: }"
if ! have_pmu || [ "$(numa_nodes)" -lt 2 ] || ! ls -d /sys/bus/event_source/devices/uncore_cha_0 >/dev/null 2>&1; then
  pass "$msg; server half (windowed chase) needs perf, uncore CHA and 2 NUMA nodes"
fi
# --- server half
# machine settings: perf_event_max_sample_rate back at 100000 with the kernel's automatic lowering off,
# even when the rate was lowered beforehand (the kernel refuses rate writes while the percent is 0)
S=sudo; [ "$(id -u)" = 0 ] && S=""
if $S -n true 2>/dev/null; then
  $S -n sysctl -q kernel.perf_cpu_time_max_percent=25 && $S -n sysctl -q kernel.perf_event_max_sample_rate=50000
  ms=$("$REPO/tools/machine_settings.sh" 2>&1) || fail "machine_settings failed: $(printf %s "$ms" | tail -c 300)"
  r=$(cat /proc/sys/kernel/perf_event_max_sample_rate); c=$(cat /proc/sys/kernel/perf_cpu_time_max_percent)
  [ "$r" = 100000 ] && [ "$c" = 0 ] || fail "machine_settings left perf_event_max_sample_rate=$r perf_cpu_time_max_percent=$c (want 100000, 0)"
  msg="$msg; machine settings: max_sample_rate 100000 with perf_cpu_time_max_percent 0"
fi
srv=$(cd "$REPO/scripts" && python3 - "$TEST_OUT/t13/chase" <<'PY'
import os, sys
import tor
raw = sys.argv[1]; os.makedirs(raw, exist_ok=True)
steps = 20_000_000
core = tor.run_chase(1, steps, core=True, raw=raw)
rem = tor.derive(tor.run_chase(1, steps, tier="rem", raw=raw)["vals"])
loc = tor.derive(tor.run_chase(1, steps, tier="loc", raw=raw)["vals"])
cr = core["vals"].get("mem_load_l3_miss_retired.remote_dram") or 0
cl = core["vals"].get("mem_load_l3_miss_retired.local_dram") or 0
bad = []
if not 0.9 * steps <= cr <= 1.1 * steps: bad.append(f"core remote misses {cr:.4g} vs {steps} chase loads")
if cl >= 0.05 * cr: bad.append(f"core local misses {cl:.4g} >= 5% of remote {cr:.4g} (setup counted?)")
if rem["I"] < 0.9 * cr: bad.append(f"remote-filter inserts {rem['I']:.4g} < 90% of {cr:.4g}")
if loc["I"] >= 0.05 * cr: bad.append(f"local-filter inserts {loc['I']:.4g} >= 5% of {cr:.4g}")
print(("FAIL " + "; ".join(bad)) if bad else
      f"OK remote chase window: core remote {cr:.4g}, local {cl:.4g}; TOR inserts rem {rem['I']:.4g}, loc {loc['I']:.4g}")
PY
) || fail "windowed chase error: $(printf %s "$srv" | tail -c 400)"
case "$srv" in OK*) pass "$msg; server: ${srv#OK }" ;; *) fail "$srv" ;; esac
