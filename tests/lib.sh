# Shared helpers for tests/*.sh. Each test prints exactly one final line
# "PASS Tn: ...", "FAIL Tn: ..." or "SKIP Tn: ..." and exits 0 / 1 / 77.
source "$(dirname "${BASH_SOURCE[0]}")/../tools/env.sh"
TEST_OUT="${TEST_OUT:-$DATA_ROOT/test_out}"
mkdir -p "$TEST_OUT"
NTHREADS="${NTHREADS:-$(( NPROC > 8 ? 8 : NPROC ))}"
pass() { echo "PASS $TID: $*"; exit 0; }
fail() { echo "FAIL $TID: $*"; exit 1; }
skip() { echo "SKIP $TID: $*"; exit 77; }
numa_nodes() { local n; n=$(ls -d /sys/devices/system/node/node[0-9]* 2>/dev/null | wc -l); [ "$n" -ge 1 ] && echo "$n" || echo 1; }
have_pmu() { command -v perf >/dev/null && perf stat -e cycles -x, true >/dev/null 2>&1 && [ "$IN_CONTAINER" = 0 ]; }
NUMACTL() { if command -v numactl >/dev/null && [ "$(numa_nodes)" -ge 2 ]; then numactl --cpunodebind=0 --membind=0 "$@"; else "$@"; fi; }
py() { python3 "$@"; }
