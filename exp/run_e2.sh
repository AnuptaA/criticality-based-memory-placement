#!/usr/bin/env bash
# E2: traces (training queries) at ef 64 (then 16, 256), graph dump, exact
# kNN for N10, hubness, compact derived outputs. Does not need NUMA/PMU.
source "$(dirname "$0")/common.sh"
EFS=(${E2_EFS:-64 16 256}); KNN_NQ=${KNN_NQ:-100000}
# default: node 0's physical cores (trace_run2/knn_exact refuse more; results are thread-count independent, T3)
N0=$(node0_cores); [ "$N0" -ge 1 ] || N0=1
THREADS=${E2_THREADS:-$N0}
if [ "${1:-}" = --plan ]; then echo "E2: trace_run2 (100k learn queries, $THREADS threads) at ef ${EFS[*]}, graph_dump, knn_exact (nq=$KNN_NQ), hubness, page_metrics (trace-only)"; exit 0; fi
G="$TRACE_DIR/graph"; mkdir -p "$G"
[ -f "$G/graph.json" ] || "${NUMACTL[@]}" "$BIN/graph_dump" --index "$INDEX" --out-dir "$G" || exit 1
for ef in "${EFS[@]}"; do
  T="$TRACE_DIR/ef$ef"; mkdir -p "$T"
  [ -f "$T/manifest.json" ] || "${NUMACTL[@]}" "$BIN/trace_run2" --index "$INDEX" --data "$SIFT_DIR" --ef "$ef" \
      --threads "$THREADS" --out-dir "$T" || exit 1
done
K="$TRACE_DIR/knn10_learn.npy"
if [ ! -f "$K.manifest.json" ] || [ "$(jq -r .nq "$K.manifest.json")" != "$KNN_NQ" ]; then
  "${NUMACTL[@]}" "$BIN/knn_exact" --data "$SIFT_DIR" --nq "$KNN_NQ" --threads "$THREADS" --out "$K" || exit 1
fi
NV="$G/nvalid.npy"  # valid neighbors per (node, level), for metric B (A, 2026-12-02)
[ -f "$NV" ] || python3 "$REPO/tools/nbr_counts.py" --index "$INDEX" --graph-dir "$G" --out "$NV" || exit $EXIT_G4
python3 "$REPO/tools/hubness.py" --graph-dir "$G" --knn "$K" --out "$TRACE_DIR/hubness.npz" || exit 1
cp "$TRACE_DIR/hubness.npz" "$DERIVED/hubness.npz"; cp "$TRACE_DIR/hubness.manifest.json" "$DERIVED/"
for ef in "${EFS[@]}"; do
  python3 "$REPO/exp/e2_summarize.py" --trace-dir "$TRACE_DIR/ef$ef" --ef "$ef" --hubness "$TRACE_DIR/hubness.npz" || exit 1
  # trace-only page metrics (PEBS columns empty); E3 overwrites ef64 with the full version
  python3 "$REPO/exp/page_metrics.py" --trace-dir "$TRACE_DIR/ef$ef" --hubness "$TRACE_DIR/hubness.npz" --nvalid "$NV" \
    --out "$CSV/page_metrics_ef${ef}.csv" || exit $EXIT_G4
done
