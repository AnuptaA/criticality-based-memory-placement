#!/usr/bin/env bash
# Operator diagnostic for X14 (not part of A's metrics): C_cal calibration placements under 16 threads, batched,
# 100k training queries, 5 interleaved rounds; w16(a) = per-query time saved / remote misses per query (M_long).
cd ~/repo || exit 1; export PERF_ALLOW_MISSING=1
for W in "$@"; do
  tools/machine_settings.sh >/dev/null || { echo "[$(date +%T)] CHAIN STOP: settings before calib16 $W"; exit 20; }
  ( source exp/common.sh
    case "$W" in sift) DATA="$SIFT_DIR";; *) DATA="$DATA_ROOT/data/$W";; esac; export SIFT_DIR="$DATA"
    PL="$REPO/exp/pagelists/v2/$W/calib"; D="$RUN_DIR/v2/$W/calib16"; mkdir -p "$D"
    shuffle() { python3 -c "import random,sys; x=sys.argv[2:]; random.Random(int(sys.argv[1])).shuffle(x); print('\n'.join(x))" "$@"; }
    for r in 0 1 2 3 4; do for item in $(shuffle "$r" local remote only_codes only_neighbors only_offsets); do
      f="$D/r${r}_${item}_ef64.jsonl"; [ -s "$f" ] && continue
      case "$item" in local|remote) place="$item";; *) place="pages:$PL/$item.txt";; esac
      hnsw --ef 64 --placement "$place" --queries learn --nq 100000 --threads 16 --search-mode batched --repeats 1 \
        --warmup 1000 --out "$f.tmp" --tag v2calib16 || exit 1
      mv "$f.tmp" "$f"
    done; done
    python3 exp/collect_runs.py e4 --runs-dir "$D" --out "results/csv/v2/$W/calib16_runs.csv" ) || { echo "[$(date +%T)] CHAIN STOP at calib16 $W"; exit 1; }
  echo "[$(date +%T)] CHAIN: calib16 $W exit 0"
done
