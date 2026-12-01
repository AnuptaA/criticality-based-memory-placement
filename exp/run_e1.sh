#!/usr/bin/env bash
# E1: search-phase counters through the perf control FIFO.
#   run_e1.sh a : 1 thread perquery, {local,remote} x ef {16,64,256} x G1..G3 x 5 repeats
#   run_e1.sh b : threads {1,8,16} batched (R7: batched for every thread count),
#                 {local,remote} x ef 64 x {G1,G2,G4} x 5 repeats
# Rounds are interleaved; finished run_ids are skipped (resumable).
source "$(dirname "$0")/common.sh"
part="${1:-a}"; plan=0; [ "${2:-}" = --plan ] && plan=1
REPS=${E1_REPEATS:-5}
if [ "$part" = a ]; then CFG=(); for ef in 16 64 256; do for g in G1 G2 G3; do CFG+=("1 perquery $ef $g"); done; done
else CFG=(); for t in 1 8 16; do for g in G1 G2 G4; do CFG+=("$t batched 64 $g"); done; done; fi
NQ_B=${E1B_NQ:-50000}
if [ $plan = 1 ]; then
  echo "E1$part: $REPS rounds x {local,remote} x ${#CFG[@]} (threads mode ef group) configs = $((REPS*2*${#CFG[@]})) perf-stat runs"
  [ "$part" = b ] && echo "  E1b uses search-mode batched at threads 1, 8, 16 (nq=$NQ_B, evaluation queries cycled)"
  exit 0
fi
require_server "E1$part"
"$REPO/exp/perf_probe.sh" || exit $?   # G1: stop the first time, never fall back silently
DONE="$RUN_DIR/e1$part.done"; touch "$DONE"
for r in $(seq 0 $((REPS-1))); do
  pls=(local remote); [ $((r % 2)) = 1 ] && pls=(remote local)
  for c in "${CFG[@]}"; do read -r t mode ef g <<<"$c"
    for pl in "${pls[@]}"; do
      id="e1${part}_r${r}_${pl}_t${t}_ef${ef}_${g}"
      grep -qx "$id" "$DONE" && continue
      extra=(); [ "$mode" = batched ] && extra=(--nq "$NQ_B")
      "$REPO/exp/perf_stat.sh" "$g" --csv "$CSV/e1_counters.csv" --run-id "$id" --placement "$pl" --ef "$ef" \
        --threads "$t" --search-mode "$mode" --repeat "$r" "${extra[@]}" || exit $?
      echo "$id" >>"$DONE"
    done
  done
done
