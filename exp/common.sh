# Shared shell setup for exp/*.sh. Source after setting nothing in particular.
source "$(dirname "${BASH_SOURCE[0]}")/../tools/env.sh"
export PATH="$HOME/.local/bin:$PATH"
PERF="${PERF:-perf}"
CSV="${CSV:-$REPO/results/csv}"; DERIVED="${DERIVED:-$REPO/results/derived}"; GATES="${GATES:-$REPO/results/gates}"
mkdir -p "$CSV" "$DERIVED" "$GATES" "$RUN_DIR" "$PERF_DIR" "$TRACE_DIR"
# Gate exit codes (run_all.sh maps them to G0..G4)
EXIT_G0=10; EXIT_G1=11; EXIT_G2=12; EXIT_G3=13; EXIT_G4=14; EXIT_SKIP=77
NUMACTL=(numactl --cpunodebind=0 --membind=0)
# physical cores on NUMA node 0 (hnsw binaries pin one OpenMP thread per node-0 physical core)
node0_cores() { lscpu -p=CORE,NODE 2>/dev/null | grep -v '^#' | awk -F, '$2==0 || $2==""{print $1}' | sort -u | wc -l; }
numa_nodes() { local n; n=$(ls -d /sys/devices/system/node/node[0-9]* 2>/dev/null | wc -l); [ "$n" -ge 1 ] && echo "$n" || echo 1; }
require_server() {
  if [ "$(numa_nodes)" -lt 2 ]; then
    echo "SKIP: $1 needs a 2-node NUMA machine (found $(numa_nodes))"; exit $EXIT_SKIP
  fi
}
# hnsw_run with the mandatory numactl prefix.
hnsw() { "${NUMACTL[@]}" "$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" "$@"; }
gate() {  # gate CODE NAME MESSAGE
  local f="$GATES/$2.md"
  { echo "# Decision gate $2 ($(date '+%F %T'))"; echo; echo "$3"; } >"$f"
  echo "GATE $2: $3" >&2
  exit "$1"
}
