#!/usr/bin/env bash
# One scheduler step: exp/steps.sh KIND [WORKLOAD] [CONFIG]
# Environment from exp/scheduler.py: CAMPAIGN, CAMPAIGN_DIR, STEP, WORKLOAD, CONFIG.
#
# Shared prep outputs (class A, reused by every campaign) live under
# $DATA_ROOT/prep/<config>/ and $TRACE_DIR/<config>/. Measured outputs of a
# campaign go to results/campaigns/<id>/<config>/ (committed) and bulky
# per-run data (run JSONL, page lists, perf.data) to $DATA_ROOT/campaigns/<id>/<config>/.
source "$(dirname "$0")/common.sh"
set -o pipefail
kind="$1"; W="${2:-${WORKLOAD:-}}"; CID="${3:-${CONFIG:-}}"
CAMPAIGN="${CAMPAIGN:-c1}"; CAMPAIGN_DIR="${CAMPAIGN_DIR:-$REPO/results/campaigns/$CAMPAIGN}"
if [ -n "$W" ]; then eval "$(python3 "$REPO/exp/workloads.py" env "$W")"; export SIFT_DIR="$DATA" INDEX; fi
if [ "${SMOKE:-0}" = 1 ]; then
  # Smoke run (exp/run_all.sh --smoke): tiny sizes, fixed PEBS period, and every output that would
  # otherwise be shared (ef choice, configs, traces, prep lists, gates, figures) kept under the
  # smoke campaign. Smoke outputs are not results.
  export RESULTS="$CAMPAIGN_DIR" EF_NQ=2000 EVAL_NQ=500 TRACE_DIR="$TRACE_DIR/smoke" GATES="$CAMPAIGN_DIR/gates"
  mkdir -p "$GATES"
  PREP_BASE="$DATA_ROOT/prep/smoke"; TRAIN_NQ=2000; CAL_NQ=2000; CAL_ROUNDS=1; CNT_ROUNDS=1; PLACE_ROUNDS=2
  WARMUP=500; SMOKE_N="${SMOKE_N:-500}"; G5_STEPS=20000000; FIG_OUT="$CAMPAIGN_DIR/figures"
else
  PREP_BASE="$DATA_ROOT/prep"; TRAIN_NQ=100000; EVAL_NQ=""; G5_STEPS=100000000; FIG_OUT="$REPO/figures"
fi
EF_DIR="${RESULTS:-$REPO/results}/ef"
EF=""; [ -n "$CID" ] && [ -f "$EF_DIR/$CID.json" ] && EF=$(python3 "$REPO/exp/select_ef.py" ef "$CID")
PREP="$PREP_BASE/$CID"; TR="$TRACE_DIR/$CID"; TP="$PREP/trace_pages.csv"
C="$CAMPAIGN_DIR/$CID"; RAW="$DATA_ROOT/campaigns/$CAMPAIGN/$CID"
G5="$CAMPAIGN_DIR/G5.json"
CAL_NQ="${CAL_NQ:-10000}"; CAL_ROUNDS="${CAL_ROUNDS:-5}"; CNT_ROUNDS="${CNT_ROUNDS:-3}"
PLACE_ROUNDS="${PLACE_ROUNDS:-10}"; WARMUP="${WARMUP:-1000}"
shuffle() { python3 -c "import random,sys; x=sys.argv[2:]; random.Random(int(sys.argv[1])).shuffle(x); print('\n'.join(x))" "$@"; }
need_ef() { [ -n "$EF" ] || { echo "no ef for $CID (run the ef step first)"; exit 1; }; }
echo "[$(date '+%F %T')] step $kind W=$W CID=$CID ef=${EF:-?} campaign=$CAMPAIGN${SMOKE:+ (smoke)}"

case "$kind" in
  index)     # GIST index (SIFT's is built by tools/setup.sh); multi-threaded, manifest has threads + sha256
    [ -f "$INDEX.manifest.json" ] || "$BIN/build_index" --data "$DATA" --out "$INDEX" --M 16 --efc 200 \
      --threads "${BUILD_THREADS:-$NPROC}" || exit 1
    mkdir -p "$REPO/results/index"; cp "$INDEX.manifest.json" "$REPO/results/index/${W}_index_manifest.json" ;;
  prepare)   python3 "$REPO/exp/workloads.py" prepare "$W" || exit 1
             [ -f "$DATA/manifest.json" ] && { mkdir -p "$REPO/results/workloads"; cp "$DATA/manifest.json" "$REPO/results/workloads/$W.json"; } ;;
  gt)        python3 "$REPO/exp/workloads.py" gt "$W" ;;
  ef)        python3 "$REPO/exp/select_ef.py" run "$CID" ;;
  graph)     mkdir -p "$DATA_ROOT/prep/graph_$W"; "$BIN/graph_dump" --index "$INDEX" --out-dir "$DATA_ROOT/prep/graph_$W" ;;
  trace)     # all 100k training queries at the configuration's ef; trace-only page table; calibration lists
    need_ef; mkdir -p "$TR" "$PREP"
    # unpinned (the scheduler sets the CPU set of prep jobs); per-node totals do not depend on threads (T3)
    [ -f "$TR/manifest.json" ] || HNSW_NO_PIN=1 "$BIN/trace_run2" --index "$INDEX" --data "$DATA" --queries learn \
      --nq "$TRAIN_NQ" --ef "$EF" --threads "${TRACE_THREADS:-$(node0_cores)}" --out-dir "$TR" || exit 1
    python3 "$REPO/exp/signals.py" --trace-dir "$TR" --out "$TP" || exit 1
    for a in codes neighbors offsets; do
      python3 "$REPO/exp/make_pagelists.py" --metrics "$TP" --out-dir "$PREP/calib" --whole-array "$a" || exit 1
      python3 "$REPO/exp/make_pagelists.py" --metrics "$TP" --out-dir "$PREP/calib" --all-but-array "$a" || exit 1
    done ;;
  pebs)      # class B: pilot + tuning (gate G2), then the main run (4x pilot-derived queries, capped), parsed and verified
    need_ef; "$REPO/exp/perf_probe.sh" || exit $?
    # G0: the index must be the one ef was selected on (a rebuilt index invalidates the configuration)
    want=$(jq -r .index_sha256 "$EF_DIR/$CID.json"); have=$(sha256sum "$INDEX" | cut -d' ' -f1)
    [ "$want" = "$have" ] || gate $EXIT_G0 G0 "index sha256 $have differs from the one ef was selected on ($want) for $CID"
    P="$RAW/pebs"; mkdir -p "$P" "$C"
    # perf_event_max_sample_rate back to the setup value (the kernel lowers it when perf interrupts run long)
    SETUP_MSR=$(python3 -c "import sys; sys.path.insert(0, '$REPO/exp'); import pebs; print(pebs.SETUP_MAX_SAMPLE_RATE)")
    sudo -n sysctl -q kernel.perf_event_max_sample_rate="$SETUP_MSR" 2>/dev/null || sysctl -q kernel.perf_event_max_sample_rate="$SETUP_MSR" 2>/dev/null || true
    echo "- $(date '+%F %T') [$CAMPAIGN] pebs:$CID: perf_event_max_sample_rate in effect $(cat /proc/sys/kernel/perf_event_max_sample_rate) (setup value $SETUP_MSR)" \
      | tee -a "$REPO/results/run_log.md"
    if [ "${SMOKE:-0}" = 1 ]; then  # fixed period, no tuning or verification
      [ -f "$P/remote_miss.summary.json" ] || python3 "$REPO/exp/pebs.py" record --period "$SMOKE_N" --placement remote \
        --nq "$TRAIN_NQ" --ef "$EF" --out "$P/remote_miss" || exit 1
      cp "$P/remote_miss.summary.json" "$C/pebs_summary.json"; gzip -c "$P/remote_miss.pages.csv" >"$C/pebs_pages.csv.gz"
      exit 0
    fi
    [ -f "$P/tune.json" ] || python3 "$REPO/exp/pebs.py" tune --metrics "$TP" --pilot-dir "$P/pilot" --out "$P/tune.json" \
      --ef "$EF" || exit $?
    [ "$(jq -r .status "$P/remote_miss.verify.json" 2>/dev/null)" = ok ] || python3 "$REPO/exp/pebs.py" main --tune "$P/tune.json" --metrics "$TP" \
      --out "$P/remote_miss" --ef "$EF" --factor "${PEBS_FACTOR:-4}" --cap-min "${PEBS_CAP_MIN:-50}" || exit $?
    cp "$P/tune.json" "$C/pebs_tune.json"
    for x in summary.json verify.json; do cp "$P/remote_miss.$x" "$C/pebs_$x"; done
    gzip -c "$P/remote_miss.pages.csv" >"$C/pebs_pages.csv.gz" ;;
  calib)     # class C: 8 placements x CAL_ROUNDS interleaved rounds on the first CAL_NQ training queries
    need_ef; D="$RAW/calib"; mkdir -p "$D" "$C"
    for r in $(seq 0 $((CAL_ROUNDS - 1))); do
      for item in $(shuffle "$((1000 + r))" local remote only_codes only_neighbors only_offsets \
                    only_codes_remote only_neighbors_remote only_offsets_remote); do
        f="$D/r${r}_${item}_ef${EF}.jsonl"; [ -s "$f" ] && continue
        case "$item" in local|remote) place="$item" ;; *) place="pages:$PREP/calib/$item.txt" ;; esac
        hnsw --ef "$EF" --placement "$place" --queries learn --nq "$CAL_NQ" --repeats 1 --warmup "$WARMUP" \
          --out "$f.tmp" --tag "calib:$CID" || gate $EXIT_G3 G3 "calibration placement $item failed ($CID round $r)"
        mv "$f.tmp" "$f"
      done
    done
    python3 "$REPO/exp/collect_runs.py" e4 --runs-dir "$D" --out "$C/calib_runs.csv" ;;
  counters)  # class C: core groups + TOR (always, whatever the G5 outcome) on local, remote and the three "only a remote" placements
    need_ef; "$REPO/exp/perf_probe.sh" || exit $?
    # CNT_ITEMS / CNT_GROUPS / CNT_TOR=0 narrow the step (follow-up runs); the defaults are the campaign step
    mkdir -p "$C"; TOR_OK="${CNT_TOR:-1}"
    for r in $(seq 0 $((CNT_ROUNDS - 1))); do
      for item in $(shuffle "$((2000 + r))" ${CNT_ITEMS:-local remote only_codes_remote only_neighbors_remote only_offsets_remote}); do
        case "$item" in local|remote) place="$item" ;; *) place="pages:$PREP/calib/$item.txt" ;; esac
        for g in ${CNT_GROUPS:-CORE_A CORE_B}; do
          id="${CID}_r${r}_${item}_${g}"
          grep -q "^$id," "$C/counters.csv" 2>/dev/null && continue
          python3 "$REPO/exp/perf_run.py" --group "$g" --csv "$C/counters.csv" --run-id "$id" --placement "$place" \
            --ef "$EF" --queries learn --nq "$CAL_NQ" --repeat "$r" --tag "$item" || exit $?
        done
        if [ "$TOR_OK" = 1 ]; then
          python3 "$REPO/exp/tor.py" run --placement "$place" --label "$item" --round "$r" --ef "$EF" --nq "$CAL_NQ" \
            --csv "$C/tor.csv" --raw-dir "$RAW/tor" || echo "tor run failed for $item (C_TOR may be unavailable)"
        fi
      done
    done ;;
  g5)        # class C: TOR counter validation (non-blocking; outcome pass | latency_only | fail)
    "$REPO/exp/perf_probe.sh" || exit $?
    mkdir -p "$CAMPAIGN_DIR"; eval "$(python3 "$REPO/exp/workloads.py" env sift)"; export SIFT_DIR="$DATA" INDEX
    python3 "$REPO/exp/tor.py" g5 --out "$G5" --ef "$(python3 "$REPO/exp/select_ef.py" ef sift_r90)" \
      --nq "$CAL_NQ" --steps "$G5_STEPS" \
      --raw-dir "$DATA_ROOT/campaigns/$CAMPAIGN/g5" || { echo '{"outcome": "fail", "reason": "g5 step error"}' >"$G5"; }
    jq -r '"- G5 outcome ('"$CAMPAIGN"'): \(.outcome) (\(.reason // ""))"' "$G5" | tee -a "$REPO/results/run_log.md" ;;
  signals)   # H, C_proxy, M, C_cal; page lists for those four policies at budgets 1/5/10%
    need_ef; mkdir -p "$C"
    python3 "$REPO/exp/signals.py" --trace-dir "$TR" --pebs "$RAW/pebs/remote_miss" --calib "$C/calib_runs.csv" \
      --out "$RAW/signals.csv" || exit 3
    python3 "$REPO/exp/make_pagelists.py" --metrics "$RAW/signals.csv" --out-dir "$RAW/pagelists" \
      --policies H,C_proxy,M,C_cal --require H,C_proxy,M,C_cal || exit 1
    gzip -c "$RAW/signals.csv" >"$C/signals.csv.gz"; cp "$RAW/signals.csv.manifest.json" "$C/signals.manifest.json" ;;
  ctor)      # C_TOR from the "only a remote" TOR runs and the G5 outcome; page lists for C_TOR
    need_ef; out=$(python3 "$REPO/exp/tor.py" arrays --g5 "$G5" --csv "$C/tor.csv" --out "$C/tor_arrays.json") || exit 1
    echo "$out"
    if [ "$(jq -r .variant "$C/tor_arrays.json")" = none ]; then echo "C_TOR not available: $(jq -r .reason "$C/tor_arrays.json")"; exit 0; fi
    python3 "$REPO/exp/signals.py" --trace-dir "$TR" --pebs "$RAW/pebs/remote_miss" --calib "$C/calib_runs.csv" \
      --tor "$C/tor_arrays.json" --out "$RAW/signals.csv" || exit 3
    python3 "$REPO/exp/make_pagelists.py" --metrics "$RAW/signals.csv" --out-dir "$RAW/pagelists" --policies C_TOR \
      --require C_TOR || exit 1
    gzip -c "$RAW/signals.csv" >"$C/signals.csv.gz"; cp "$RAW/signals.csv.manifest.json" "$C/signals.manifest.json" ;;
  place)     # class C: PLACE_ROUNDS rounds; every round runs all policies x budgets + bounds in a fresh seeded order
    need_ef; D="$RAW/place"; mkdir -p "$D" "$C"
    POL="$C/place_policies.txt"   # fixed at the first round: C_TOR is never added to a started configuration
    if [ ! -f "$POL" ]; then
      (cd "$RAW/pagelists" && ls *.txt | sed 's/\.txt$//' | sort) >"$POL"
      [ -f "$CAMPAIGN_DIR/$CID.no_ctor" ] && echo "# C_TOR lists not ready within the wait; placed without C_TOR" >>"$POL"
    fi
    mapfile -t LISTS < <(grep -v '^#' "$POL")
    echo "place: $PLACE_ROUNDS rounds x (${#LISTS[@]} lists + local + remote), eval queries, warm-up on training queries"
    ROLE=$(python3 -c "import sys; sys.path.insert(0,'$REPO/exp'); import workloads as w; print(next(c['role'] for c in w.configs() if c['id']=='$CID'))")
    T0=$(date +%s); DUR="$D/durations.txt"; touch "$DUR"
    for r in $(seq 0 $((PLACE_ROUNDS - 1))); do
      # ablation configurations (never main ones) stop after 6 rounds when running slower than estimated
      if [ "$ROLE" != main ] && [ "$r" = 6 ] && [ -n "${STEP_EST_MIN:-}" ] && \
         [ $(( $(date +%s) - T0 )) -gt "$(python3 -c "print(int(${STEP_EST_MIN} * 60 * 6 / $PLACE_ROUNDS))")" ]; then
        echo "- $(date '+%F %T') [$CAMPAIGN] place:$CID: rounds slower than estimated; ablation configuration reduced to 6 rounds" \
          | tee -a "$REPO/results/run_log.md"; break
      fi
      for item in $(shuffle "$((3000 + r))" local remote "${LISTS[@]}"); do
        case "$item" in local|remote) place="$item" ;; *) place="pages:$RAW/pagelists/$item.txt" ;; esac
        f="$D/r${r}_${item}_ef${EF}.jsonl"; [ -s "$f" ] && continue
        t1=$(date +%s.%N)
        hnsw --ef "$EF" --placement "$place" --queries query ${EVAL_NQ:+--nq "$EVAL_NQ"} --repeats 1 --warmup "$WARMUP" \
          --warmup-queries learn --out "$f.tmp" --tag "place:$CID" || gate $EXIT_G3 G3 "placement $item failed ($CID round $r)"
        mv "$f.tmp" "$f"
        dt=$(python3 -c "import time; print(f'{time.time() - $t1:.2f}')"); echo "$dt" >>"$DUR"
        med=$(sort -n "$DUR" | awk '{a[NR]=$1} END {print a[int((NR+1)/2)]}')
        python3 -c "import sys; sys.exit(0 if $dt > 2 * $med and $(wc -l <"$DUR") >= 5 else 1)" && \
          echo "- $(date '+%F %T') [$CAMPAIGN] place:$CID: run r$r $item took ${dt}s (> 2x median ${med}s)" | tee -a "$REPO/results/run_log.md"
      done
    done
    python3 "$REPO/exp/collect_runs.py" e4 --runs-dir "$D" --out "$C/placement_runs.csv" ;;
  analysis)  python3 "$REPO/exp/analysis.py" config --campaign "$CAMPAIGN" --config "$CID" || exit 1
             python3 "$REPO/exp/figures.py" --campaign "$CAMPAIGN" --out "$FIG_OUT" || echo "figures failed (analysis CSVs kept)" ;;
  figures)   python3 "$REPO/exp/analysis.py" summary --campaign "$CAMPAIGN" && \
             python3 "$REPO/exp/figures.py" --campaign "$CAMPAIGN" --out "$FIG_OUT" ;;
  *) echo "unknown step kind '$kind'"; exit 2 ;;
esac
