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
srv=$(cd "$REPO/exp" && python3 - "$TEST_OUT/t13/chase" <<'PY'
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
