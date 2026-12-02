#!/usr/bin/env bash
# Unattended experiment driver (server). Order:
#   settings -> a2 -> tests (T5-T8, T11 server halves) -> e1a -> e2 -> e3 -> e3_b64 -> e4 -> e3_ef16
#   -> e3_ef256 -> plots -> e1b -> e4_ef16 -> e4_ef256 -> plots_final
# (order after e4 and the ef 16/256 steps: A, 2026-12-02; drop from the end if time runs short)
# Each step writes results/.checkpoints/<step>.done on success; reruns skip
# finished steps. Logs: results/logs/<step>.log (timestamped). After every step
# derived results are committed and pushed; a background loop also pushes
# every 20 minutes. Any test failure or decision gate aborts with a summary on
# stderr and in NOTES.md.
#
# Usage: exp/run_all.sh [--dry-run] [--from STEP] [--only STEP]
source "$(dirname "$0")/common.sh"
STEPS=(settings a2 tests e1a e2 e3 e3_b64 e4 e3_ef16 e3_ef256 plots e1b e4_ef16 e4_ef256 plots_final)
declare -A EST=([settings]=1 [a2]=6 [tests]=20 [e1a]=30 [e2]=15 [e3]=150 [e3_b64]=3 [e4]=35 [e3_ef16]=120
  [e3_ef256]=150 [plots]=3 [e1b]=25 [e4_ef16]=30 [e4_ef256]=60 [plots_final]=3)
declare -A DESC=(
  [settings]="machine settings (THP off, numa_balancing 0, paranoid -1, governor) + verify"
  [a2]="A2 baseline local vs remote, ef 16/64/256, 3 interleaved rounds; gate G0"
  [tests]="server-only tests T5 T6 T7 T8 T11 (must PASS, not SKIP)"
  [e1a]="E1a counters G1-G3, 1 thread perquery, local/remote x ef 16/64/256 x 5 rounds (gate G1 via perf probe)"
  [e2]="E2 traces at ef 64/16/256 (100k learn), graph dump, exact kNN, hubness"
  [e3]="E3 PEBS pilot+tune on top 10% by pilot samples (gate G2), remote-miss + ldlat=30 runs, page_metrics, H4 counts"
  [e3_b64]="recompute page_metrics_ef64 with metric B from E3's saved PEBS runs (no new sampling)"
  [e4]="E4 page lists (incl. B) + 5 rounds x 29 placements at ef 64 (gate G3)"
  [e3_ef16]="E3 at ef 16: own pilot + tuning (G2 rules), PEBS runs, page_metrics_ef16, H4 counts"
  [e3_ef256]="E3 at ef 256: own pilot + tuning (G2 rules), PEBS runs, page_metrics_ef256, H4 counts"
  [e4_ef16]="E4 at ef 16: page lists (incl. B) + 5 rounds x 29 placements (gate G3)"
  [e4_ef256]="E4 at ef 256: page lists (incl. B) + 5 rounds x 29 placements (gate G3)"
  [plots_final]="all figures again, including E1b and E4 at ef 16/256"
  [e1b]="E1b counters G1/G2/G4, batched at threads 1/8/16, local/remote, ef 64 x 5 rounds"
  [plots]="all figures (paper PDF + talk PNG)")
DRY=0; FROM=""; ONLY=""
while [ $# -gt 0 ]; do case "$1" in
  --dry-run) DRY=1; shift ;; --from) FROM="$2"; shift 2 ;; --only) ONLY="$2"; shift 2 ;;
  *) echo "usage: run_all.sh [--dry-run] [--from STEP] [--only STEP]"; exit 2 ;; esac; done
CK="$REPO/results/.checkpoints"; LOGS="$REPO/results/logs"; mkdir -p "$CK" "$LOGS"

selected() {  # step -> 0 if it should run
  local s="$1"
  [ -n "$ONLY" ] && { [ "$s" = "$ONLY" ]; return; }
  if [ -n "$FROM" ]; then
    local hit=0; for x in "${STEPS[@]}"; do [ "$x" = "$FROM" ] && hit=1; [ "$x" = "$s" ] && return $((1-hit)); done
  fi
  return 0
}
cmd_for() {
  case "$1" in
    settings) echo "$REPO/tools/machine_settings.sh" ;;
    a2) echo "$REPO/exp/run_a2.sh" ;;
    tests) echo "$REPO/tests/run_all.sh --server-only --require-server" ;;
    e1a) echo "$REPO/exp/run_e1.sh a" ;;
    e2) echo "$REPO/exp/run_e2.sh" ;;
    e3) echo "$REPO/exp/run_e3.sh" ;;
    e3_b64) echo "E3_EF=64 $REPO/exp/run_e3.sh" ;;
    e3_ef16) echo "E3_EF=16 $REPO/exp/run_e3.sh" ;;
    e3_ef256) echo "E3_EF=256 $REPO/exp/run_e3.sh" ;;
    e4) echo "$REPO/exp/run_e4.sh" ;;
    e4_ef16) echo "E4_EF=16 $REPO/exp/run_e4.sh" ;;
    e4_ef256) echo "E4_EF=256 $REPO/exp/run_e4.sh" ;;
    plots_final) echo "python3 $REPO/exp/plots.py" ;;
    e1b) echo "$REPO/exp/run_e1.sh b" ;;
    plots) echo "python3 $REPO/exp/plots.py" ;;
  esac
}
plan_for() {
  case "$1" in a2) "$REPO/exp/run_a2.sh" --plan ;; e1a) "$REPO/exp/run_e1.sh" a --plan ;; e1b) "$REPO/exp/run_e1.sh" b --plan ;;
    e2) "$REPO/exp/run_e2.sh" --plan ;; e3) "$REPO/exp/run_e3.sh" --plan ;; e4) "$REPO/exp/run_e4.sh" --plan ;;
    e3_ef16) E3_EF=16 "$REPO/exp/run_e3.sh" --plan ;; e3_ef256) E3_EF=256 "$REPO/exp/run_e3.sh" --plan ;;
    e4_ef16) E4_EF=16 "$REPO/exp/run_e4.sh" --plan ;; e4_ef256) E4_EF=256 "$REPO/exp/run_e4.sh" --plan ;; *) true ;; esac
}
remaining() {  # minutes of selected, unfinished steps after index $1
  local t=0 i=0; for s in "${STEPS[@]}"; do
    if [ $i -gt "$1" ] && selected "$s" && [ ! -f "$CK/$s.done" ]; then t=$((t + ${EST[$s]})); fi; i=$((i+1)); done; echo $t
}

if [ $DRY = 1 ]; then
  echo "run_all.sh plan (host $(hostname -s), FAISS_OPT_LEVEL=$FAISS_OPT_LEVEL, data $DATA_ROOT)"
  total=0
  for s in "${STEPS[@]}"; do
    selected "$s" || continue
    st="todo"; [ -f "$CK/$s.done" ] && st="done (skipped)"
    printf '  %-8s ~%3d min  [%s] %s\n' "$s" "${EST[$s]}" "$st" "${DESC[$s]}"
    printf '           cmd: %s\n' "$(cmd_for "$s")"
    plan_for "$s" | sed 's/^/           /'
    [ -f "$CK/$s.done" ] || total=$((total + ${EST[$s]}))
  done
  echo "  estimated total remaining: ~${total} min (~$((total / 60)) h $((total % 60)) min)"
  echo "  gates: G0 after a2, G1 at first perf use (e1a), G2 in e3, G3 any placement failure, G4 test failure/implausible"
  exit 0
fi

# Refuse to start if binaries are stale: never build while timed steps run.
make -q -C "$REPO" FAISS_ROOT="$FAISS_ROOT" FAISS_OPT_LEVEL="$FAISS_OPT_LEVEL" all 2>/dev/null \
  || { echo "run_all: binaries out of date; run tools/setup.sh --only programs first" >&2; exit 1; }

notes() { printf -- '- %s %s\n' "$(date '+%F %T')" "$*" >>"$REPO/NOTES.md"; }
# Background pusher runs on node 1's CPUs so it never competes with timed runs (pinned to node 0).
PIN=(); [ "$(numa_nodes)" -ge 2 ] && command -v numactl >/dev/null && PIN=(numactl --cpunodebind=1)
( while sleep 1200; do "${PIN[@]}" "$REPO/tools/git_push.sh" "auto: progress push ($(date +%T))" >/dev/null 2>&1; done ) &
PUSHER=$!
trap 'kill $PUSHER 2>/dev/null' EXIT

i=0
for s in "${STEPS[@]}"; do
  if ! selected "$s" || [ -f "$CK/$s.done" ]; then i=$((i+1)); continue; fi
  log="$LOGS/$s.log"; t0=$(date +%s)
  echo "[$(date +%T)] step $s: ${DESC[$s]} (est ${EST[$s]} min)"
  set +e
  bash -c "$(cmd_for "$s")" 2>&1 | while IFS= read -r l; do printf '[%s] %s\n' "$(date '+%F %T')" "$l"; done >>"$log"
  rc=${PIPESTATUS[0]}
  set -e; set +e
  mins=$(( ($(date +%s) - t0) / 60 ))
  if [ "$rc" = 0 ]; then
    touch "$CK/$s.done"
    notes "run_all: step $s OK in ${mins} min"
    "$REPO/tools/git_push.sh" "results: step $s done (${mins} min)" results figures NOTES.md exp/pagelists
    echo "[$(date +%T)] step $s OK (${mins} min); estimated remaining ~$(remaining $i) min"
  else
    case "$rc" in 10) why="decision gate G0";; 11) why="decision gate G1";; 12) why="decision gate G2";;
      13) why="decision gate G3";; 14) why="decision gate G4";; 77) why="step skipped: environment lacks NUMA/PMU";;
      *) why="failure (exit $rc)";; esac
    msg="run_all: STOPPED at step $s: $why after ${mins} min. Log: results/logs/$s.log (last lines below). Gate reports: results/gates/."
    { echo "$msg"; tail -15 "$log"; } >&2
    notes "$msg"
    "$REPO/tools/git_push.sh" "results: STOP at $s ($why)" results figures NOTES.md exp/pagelists
    exit "$rc"
  fi
  i=$((i+1))
done
notes "run_all: all steps complete"
"$REPO/tools/git_push.sh" "results: run_all complete" results figures NOTES.md exp/pagelists
echo "[$(date +%T)] all steps complete"
