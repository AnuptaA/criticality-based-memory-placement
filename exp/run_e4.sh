#!/usr/bin/env bash
# E4: equal-budget placements. Page lists from page_metrics (training only),
# then for 5 rounds run every policy x budget plus the local and remote bounds
# at one ef (E4_EF, default 64) on evaluation queries, in a per-round shuffled
# order (seeded); local and remote bounds in the same session. ef 64 keeps the
# original paths; other ef use exp/pagelists/ef{ef}, runs/e4_ef{ef} and
# e4_placement_ef{ef}.csv (A, 2026-12-02).
source "$(dirname "$0")/common.sh"
EF=${E4_EF:-64}; ROUNDS=${E4_ROUNDS:-5}
PL="$REPO/exp/pagelists"; D="$RUN_DIR/e4"; OUTCSV="$CSV/e4_placement.csv"
if [ "$EF" != 64 ]; then PL="$REPO/exp/pagelists/ef$EF"; D="$RUN_DIR/e4_ef$EF"; OUTCSV="$CSV/e4_placement_ef$EF.csv"; fi
if [ "${1:-}" = --plan ]; then echo "E4 (ef $EF): make_pagelists (random x3 seeds + H, C_proxy, B, M, W, C_hw) x budgets {5,10,25}% -> $ROUNDS rounds x (27 lists + local + remote) = $((ROUNDS*29)) runs"; exit 0; fi
require_server E4
python3 "$REPO/exp/make_pagelists.py" --metrics "$CSV/page_metrics_ef${EF}.csv" --out-dir "$PL" \
  --require H,C_proxy,B,M,W,C_hw || exit 1
mkdir -p "$D"
mapfile -t LISTS < <(cd "$PL" && ls *.txt | sort)
for r in $(seq 0 $((ROUNDS-1))); do
  mapfile -t ORDER < <(python3 -c "import random,sys; x=sys.argv[2:]; random.Random(int(sys.argv[1])).shuffle(x); print('\n'.join(x))" \
    "$r" local remote "${LISTS[@]}")
  for item in "${ORDER[@]}"; do
    if [ "$item" = local ] || [ "$item" = remote ]; then name="$item"; place="$item"
    else name="${item%.txt}"; place="pages:$PL/$item"; fi
    f="$D/r${r}_${name}_ef${EF}.jsonl"
    [ -s "$f" ] && continue
    hnsw --ef "$EF" --placement "$place" --repeats 1 --warmup 1000 --out "$f.tmp" --tag "e4" \
      || gate $EXIT_G3 G3 "placement '$place' failed verification or migration (round $r). Propose mbind(MPOL_MF_MOVE) over ranges."
    mv "$f.tmp" "$f"
  done
done
python3 "$REPO/exp/collect_runs.py" e4 --runs-dir "$D" --out "$OUTCSV"
