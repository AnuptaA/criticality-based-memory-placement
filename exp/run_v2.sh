#!/usr/bin/env bash
# Morning plan v2 (A, 2026-12-02 morning): per-workload steps at ef 64.
#   exp/run_v2.sh e2       E2 trace at ef 64 for the workload (H, C_proxy, B, phases, hubness)
#   exp/run_v2.sh mlong    4x remote-miss PEBS run (M_long, C_hw_long, H_cache rates)
#   exp/run_v2.sh calib    C_cal calibration: remote, local, only_codes, only_neighbors, only_offsets
#                          on training queries, 1 thread, CAL_ROUNDS (5) interleaved rounds
#   exp/run_v2.sh metrics  metrics_v2.csv (H_thin, H_cache, M_long, C_hw_long, C_cal, ...) + w(a)
#   exp/run_v2.sh e4       E4 v2: budgets 1/2/5/10/25%, v2 policies + bounds, E4_ROUNDS rounds, eval queries
#   exp/run_v2.sh e4c      contention subset: 16 threads batched, budgets 1/5/25% (E4C_TAG, E4C_POL, E4_METRICS)
#   exp/run_v2.sh cal16    metrics_v2_cal16.csv: metrics_v2 + C_cal16 = M_long x w16(array) (calib16_w.json)
# Env: W = workload (sift | zipf099 | zipf06 | gist | gist_zipf099). Paths per workload below.
source "$(dirname "$0")/common.sh"
W="${W:-sift}"
case "$W" in
  sift) DATA="$SIFT_DIR"; IDX="$INDEX"; PM="$REPO/results/csv/page_metrics_ef64.csv"; TR="$TRACE_DIR/ef64" ;;
  zipf*) DATA="$DATA_ROOT/data/$W"; IDX="$INDEX"; TR="$TRACE_DIR/v2/$W/ef64"
         PM="$REPO/results/csv/v2/$W/page_metrics_ef64.csv" ;;
  gist*) DATA="$DATA_ROOT/data/$W"; IDX="$INDEX_DIR/gist_hnsw_M16.index"; TR="$TRACE_DIR/v2/$W/ef64"
         PM="$REPO/results/csv/v2/$W/page_metrics_ef64.csv" ;;
  *) echo "unknown workload $W" >&2; exit 2 ;;
esac
export SIFT_DIR="$DATA" INDEX="$IDX"
CW="$REPO/results/csv/v2/$W"; DV="$DERIVED/v2/$W"; P="$PERF_DIR/v2/$W"; R="$RUN_DIR/v2/$W"; PL="$REPO/exp/pagelists/v2/$W"
mkdir -p "$CW" "$DV" "$P" "$R" "$PL"
step="$1"; shift
echo "[$(date +%T)] v2 $W $step (data $DATA, index $IDX)"
shuffle() { python3 -c "import random,sys; x=sys.argv[2:]; random.Random(int(sys.argv[1])).shuffle(x); print('\n'.join(x))" "$@"; }

case "$step" in
  zipf)
    # generate the simZipf workload (ZIPF_S) and exact top-100 ground truth of its evaluation sequence
    case "$W" in gist*) ZSRC="$DATA_ROOT/data/gist" ;; *) ZSRC="$DATA_ROOT/data/sift" ;; esac  # groups from that set's queries
    python3 "$REPO/tools/make_zipf.py" --sift-dir "$ZSRC" --s "${ZIPF_S:?set ZIPF_S}" --out-dir "$DATA" \
      || exit 1
    G="$DATA/gt"; mkdir -p "$G"
    ln -sfn "$(readlink -f "$DATA/sift_base.fvecs")" "$G/sift_base.fvecs"; ln -sfn "$DATA/sift_query.fvecs" "$G/sift_learn.fvecs"
    N0=$(node0_cores)
    [ -f "$G/knn_eval.npy" ] || "${NUMACTL[@]}" "$BIN/knn_exact" --data "$G" --nq 10000 --k 100 --threads "$N0" \
      --out "$G/knn_eval.npy" || exit 1
    python3 -c "
import numpy as np, sys
I = np.load(sys.argv[1]).astype(np.int32); n, k = I.shape
out = np.empty((n, k + 1), np.int32); out[:, 0] = k; out[:, 1:] = I; out.tofile(sys.argv[2])
print(f'groundtruth: {n} x {k} -> {sys.argv[2]}')" "$G/knn_eval.npy" "$DATA/sift_groundtruth.ivecs" || exit 1
    cp "$DATA/manifest.json" "$CW/workload_manifest.json"
    ;;
  gist)
    # GIST1M: data dir with sift_* names (the binaries read {data}/sift_*), then build the index
    SRC="$DATA_ROOT/data/gist_dl/gist"; mkdir -p "$DATA"
    for k in base learn query; do ln -sfn "$SRC/gist_$k.fvecs" "$DATA/sift_$k.fvecs"; done
    ln -sfn "$SRC/gist_groundtruth.ivecs" "$DATA/sift_groundtruth.ivecs"
    T="${BUILD_THREADS:-$(node0_cores)}"
    [ -f "$IDX.manifest.json" ] || "${NUMACTL[@]}" "$BIN/build_index" --data "$DATA" --out "$IDX" --M 16 --efc 200 \
      --threads "$T" || exit 1
    jq -c . "$IDX.manifest.json"; cp "$IDX.manifest.json" "$CW/index_manifest.json"
    ;;
  e2)
    # trace + graph + knn + hubness + trace-only page metrics at ef 64, in the workload's own dirs
    mkdir -p "$(dirname "$TR")"
    TRACE_DIR="$(dirname "$TR")" CSV="$CW" DERIVED="$DV" E2_EFS=64 "$REPO/exp/run_e2.sh" || exit 1
    ;;
  mlong)
    N="${N:-216}"; NQ="${NQ:-1600000}"
    echo "remote_miss N=$N nq=$NQ ef 64 (remote)"
    [ -f "$P/remote_miss_long.summary.json" ] || \
      python3 "$REPO/exp/pebs.py" record --event remote_miss --period "$N" --placement remote --nq "$NQ" --ef 64 \
        --out "$P/remote_miss_long" || exit 1
    for x in summary.json layout.json pages.csv run.jsonl; do cp "$P/remote_miss_long.$x" "$DV/"; done
    gzip -c "$P/remote_miss_long.nodes.csv" >"$DV/remote_miss_long.nodes.csv.gz"
    jq -c '{nq, period, samples_pid, timed_s, throttle_events, lost_events, mapped_frac}' "$P/remote_miss_long.summary.json"
    ;;
  calib)
    NQ="${CAL_NQ:-100000}"; ROUNDS="${CAL_ROUNDS:-5}"; D="$R/calib"; mkdir -p "$D"
    for a in codes neighbors offsets; do
      [ -f "$PL/calib/only_$a.txt" ] || python3 "$REPO/exp/make_pagelists.py" --metrics "$PM" --out-dir "$PL/calib" \
        --whole-array "$a" || exit 1
    done
    echo "calib: $ROUNDS rounds x 5 placements, $NQ training queries, 1 thread"
    for r in $(seq 0 $((ROUNDS-1))); do
      for item in $(shuffle "$r" local remote only_codes only_neighbors only_offsets); do
        f="$D/r${r}_${item}_ef64.jsonl"; [ -s "$f" ] && continue
        case "$item" in local|remote) place="$item" ;; *) place="pages:$PL/calib/$item.txt" ;; esac
        hnsw --ef 64 --placement "$place" --queries learn --nq "$NQ" --repeats 1 --warmup 1000 --out "$f.tmp" \
          --tag "v2calib" || gate $EXIT_G3 G3 "calibration placement '$place' failed ($W round $r)"
        mv "$f.tmp" "$f"
      done
    done
    python3 "$REPO/exp/collect_runs.py" e4 --runs-dir "$D" --out "$CW/calib_runs.csv"
    ;;
  metrics)
    python3 "$REPO/exp/metrics_v2.py" --page-metrics "$PM" --trace-dir "$TR" --mlong "$P/remote_miss_long" \
      --calib "$CW/calib_runs.csv" ${THIN_TARGET:+--thin-target "$THIN_TARGET"} --out "$CW/metrics_v2.csv" || exit 1
    ;;
  cal16)
    # C_cal16 = M_long x w16(array) from the 16-thread calibration (A, 2026-12-02 evening, item 2)
    python3 "$REPO/exp/add_cal16.py" --metrics "$CW/metrics_v2.csv" --w16 "$CW/calib16_w.json" \
      --out "$CW/metrics_v2_cal16.csv" || exit 1
    ;;
  e4|e4c)
    ROUNDS="${E4_ROUNDS:-5}"; M="${E4_METRICS:-$CW/metrics_v2.csv}"
    if [ "$step" = e4 ]; then
      BUD="1,2,5,10,25"; SEEDS="${E4_SEEDS:-0}"; D="$R/e4"; L="$PL/e4"
      POL="H,H_thin_s1,H_thin_s2,H_cache,B,C_proxy,M_long,C_hw_long,C_cal"; RUNARGS=(--threads 1 --search-mode perquery)
    else
      # E4C_TAG names a fresh run/list set (e.g. e4c2: evening contention subset with E4C_POL)
      step="${E4C_TAG:-e4c}"; BUD="1,5,25"; SEEDS=0; D="$R/$step"; L="$PL/$step"
      POL="${E4C_POL:-H,H_thin_s1,M_long,C_cal,H_cache}"; RUNARGS=(--threads 16 --search-mode batched)
    fi
    mkdir -p "$D"
    python3 "$REPO/exp/make_pagelists.py" --metrics "$M" --out-dir "$L" --policies "$POL" \
      --budgets "$BUD" --seeds "$SEEDS" --require "$POL" || exit 1
    mapfile -t LISTS < <(cd "$L" && ls *.txt | sort)
    echo "$step: $ROUNDS rounds x (${#LISTS[@]} lists + local + remote) = $((ROUNDS * (${#LISTS[@]} + 2))) runs ${RUNARGS[*]}"
    for r in $(seq 0 $((ROUNDS-1))); do
      for item in $(shuffle "$r" local remote "${LISTS[@]}"); do
        if [ "$item" = local ] || [ "$item" = remote ]; then name="$item"; place="$item"
        else name="${item%.txt}"; place="pages:$L/$item"; fi
        f="$D/r${r}_${name}_ef64.jsonl"; [ -s "$f" ] && continue
        hnsw --ef 64 --placement "$place" "${RUNARGS[@]}" --repeats 1 --warmup "${WARMUP:-1000}" --out "$f.tmp" \
          --tag "v2$step" || gate $EXIT_G3 G3 "placement '$place' failed ($W $step round $r)"
        mv "$f.tmp" "$f"
      done
    done
    python3 "$REPO/exp/collect_runs.py" e4 --runs-dir "$D" --out "$CW/${step}_v2.csv"
    ;;
  *) echo "usage: W=<workload> run_v2.sh e2|mlong|calib|metrics|cal16|e4|e4c" >&2; exit 2 ;;
esac
echo "[$(date +%T)] v2 $W $step done"
