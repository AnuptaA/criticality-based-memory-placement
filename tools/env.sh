# Shared paths and settings. Source this from every script:
#   source "$(dirname "$0")/../tools/env.sh"   (adjust relative path)
# Override any variable from the environment before sourcing.
REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
if [ -f /.dockerenv ] || grep -qa 'docker\|containerd' /proc/1/cgroup 2>/dev/null; then
  IN_CONTAINER=1
else
  IN_CONTAINER=0
fi
if [ "$IN_CONTAINER" = 1 ]; then
  DATA_ROOT="${DATA_ROOT:-/data}"
  FAISS_OPT_LEVEL="${FAISS_OPT_LEVEL:-generic}"
else
  DATA_ROOT="${DATA_ROOT:-$HOME}"
  FAISS_OPT_LEVEL="${FAISS_OPT_LEVEL:-avx2}"
fi
SIFT_DIR="${SIFT_DIR:-$DATA_ROOT/data/sift}"
INDEX_DIR="${INDEX_DIR:-$DATA_ROOT/indexes}"
TRACE_DIR="${TRACE_DIR:-$DATA_ROOT/traces}"
PERF_DIR="${PERF_DIR:-$DATA_ROOT/perfdata}"
RUN_DIR="${RUN_DIR:-$DATA_ROOT/runs}"
FAISS_ROOT="${FAISS_ROOT:-$DATA_ROOT/faiss}"
FAISS_COMMIT="$(cat "$REPO/tools/FAISS_COMMIT.txt")"
FAISS_CLEAN="${FAISS_CLEAN:-$FAISS_ROOT/install-clean}"
FAISS_TRACE="${FAISS_TRACE:-$FAISS_ROOT/install-trace}"
INDEX="${INDEX:-$INDEX_DIR/sift_hnsw_M16.index}"
BIN="${BIN:-$REPO/build}"
NPROC="$(nproc 2>/dev/null || sysctl -n hw.ncpu)"
export REPO IN_CONTAINER DATA_ROOT FAISS_OPT_LEVEL SIFT_DIR INDEX_DIR TRACE_DIR PERF_DIR RUN_DIR \
       FAISS_ROOT FAISS_COMMIT FAISS_CLEAN FAISS_TRACE INDEX BIN NPROC
log() { echo "[$(date '+%F %T')] $*"; }
die() { echo "[$(date '+%F %T')] FATAL: $*" >&2; exit 1; }
