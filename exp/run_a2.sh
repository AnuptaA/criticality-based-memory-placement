#!/usr/bin/env bash
# A2 baseline: local vs remote at ef {16, 64, 256}, 3 repeats, interleaved
# (round r runs every config once, order alternating). Evaluation queries,
# 1 thread, perquery. Then gate G0 (revised). Resumable: finished runs skip.
source "$(dirname "$0")/common.sh"
EFS=(16 64 256); ROUNDS=${A2_ROUNDS:-3}
if [ "${1:-}" = --plan ]; then echo "A2: ${ROUNDS} rounds x {local,remote} x ef {${EFS[*]}} = $((ROUNDS*6)) runs of 10k queries"; exit 0; fi
require_server A2
D="$RUN_DIR/a2"; mkdir -p "$D"
for r in $(seq 0 $((ROUNDS-1))); do
  pls=(local remote); [ $((r % 2)) = 1 ] && pls=(remote local)
  for ef in "${EFS[@]}"; do for pl in "${pls[@]}"; do
    f="$D/r${r}_${pl}_ef${ef}.jsonl"
    [ -s "$f" ] && continue
    hnsw --ef "$ef" --placement "$pl" --repeats 1 --warmup 1000 --out "$f.tmp" --tag "a2" \
      || gate $EXIT_G3 G3 "hnsw_run failed for A2 $pl ef=$ef (placement verification or migration). See logs."
    mv "$f.tmp" "$f"
  done; done
done
python3 "$REPO/exp/collect_runs.py" a2 --runs-dir "$D" --out "$CSV/a2_baseline.csv" || exit 1
python3 "$REPO/exp/gate_g0.py" --a2 "$CSV/a2_baseline.csv" --index-manifest "$INDEX.manifest.json" || exit $EXIT_G0
