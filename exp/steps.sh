#!/usr/bin/env bash
# One scheduler step: exp/steps.sh KIND [WORKLOAD] [CONFIG]
# Environment from exp/scheduler.py: CAMPAIGN, CAMPAIGN_DIR, STEP, WORKLOAD, CONFIG.
# Shared prep outputs (class A, reused by every campaign) live under $DATA_ROOT;
# measured outputs go to $CAMPAIGN_DIR (results/campaigns/<id>/).
source "$(dirname "$0")/common.sh"
set -o pipefail
kind="$1"; W="${2:-${WORKLOAD:-}}"; CID="${3:-${CONFIG:-}}"
if [ -n "$W" ]; then eval "$(python3 "$REPO/exp/workloads.py" env "$W")"; fi
EF=""; [ -n "$CID" ] && [ -f "$REPO/results/ef/$CID.json" ] && EF=$(python3 "$REPO/exp/select_ef.py" ef "$CID")
PREP="$DATA_ROOT/prep"; TR="$TRACE_DIR/$CID"
echo "[$(date '+%F %T')] step $kind W=$W CID=$CID ef=${EF:-?}"
case "$kind" in
  index)     # GIST index (SIFT's is built by tools/setup.sh); multi-threaded, manifest has threads + sha256
    [ -f "$INDEX.manifest.json" ] || "$BIN/build_index" --data "$DATA" --out "$INDEX" --M 16 --efc 200 \
      --threads "${BUILD_THREADS:-$NPROC}" || exit 1
    mkdir -p "$REPO/results/index"; cp "$INDEX.manifest.json" "$REPO/results/index/${W}_index_manifest.json" ;;
  prepare)   python3 "$REPO/exp/workloads.py" prepare "$W" || exit 1
             [ -f "$DATA/manifest.json" ] && { mkdir -p "$REPO/results/workloads"; cp "$DATA/manifest.json" "$REPO/results/workloads/$W.json"; } ;;
  gt)        python3 "$REPO/exp/workloads.py" gt "$W" ;;
  ef)        python3 "$REPO/exp/select_ef.py" run "$CID" ;;
  graph)     mkdir -p "$PREP/$W/graph"; "$BIN/graph_dump" --index "$INDEX" --out-dir "$PREP/$W/graph" ;;
  trace)     # all 100k training queries at the configuration's ef
    [ -f "$TR/manifest.json" ] || { mkdir -p "$TR"; "$BIN/trace_run2" --index "$INDEX" --data "$DATA" --queries learn \
      --nq 100000 --ef "$EF" --threads "${TRACE_THREADS:-$NPROC}" --out-dir "$TR" || exit 1; } ;;
  *) echo "step kind '$kind' not implemented yet"; exit 3 ;;
esac
