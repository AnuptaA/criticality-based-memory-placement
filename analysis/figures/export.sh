#!/usr/bin/env bash
# Rebuild the RQ figures from results/final (analysis/figures/out/), copy the PDFs into figures/ and the
# PNGs into analysis/figures/out/slides/ under the same names, then sync figures/ to the Overleaf project
# with private/sync_figures.sh when it exists (pass --no-sync to skip; the sync also removes the old copies
# listed in private/figures_manifest.txt).
# Uses the local python3 if it has pandas and matplotlib, otherwise the hnswdev container
# (repo mounted at /repo; override with CONTAINER=...). Any script that fails (missing input or a
# number that differs from results/report_numbers.md) stops the export before anything is copied.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
CONTAINER="${CONTAINER:-hnswdev}"

SYNC=1
[ "${1:-}" = "--no-sync" ] && SYNC=0
# rq3_cost_model.py is kept but not exported (no longer in the paper).
SCRIPTS=(rq1_per_access rq1_cost_per_miss rq3_placement rq3_budget_mix rq4_ablations)
# out/<name>.pdf -> figures/<name>.pdf
COPIES=(
  "rq1_per_access:rq1_per_access.pdf"
  "rq1_cost_per_miss:rq1_cost_per_miss.pdf"
  "rq3_placement:rq3_placement.pdf"
  "rq3_budget_mix:rq3_budget_mix.pdf"
  "rq4_ablations:rq4_ablations.pdf"
)

if python3 -c 'import pandas, matplotlib' 2>/dev/null; then
  run() { (cd "$HERE" && python3 "$1.py"); }
else
  run() { docker exec -e SOURCE_DATE_EPOCH=0 -w /repo/analysis/figures "$CONTAINER" python3 "$1.py"; }
fi

mkdir -p "$HERE/out"
for s in "${SCRIPTS[@]}"; do
  echo "== $s"
  run "$s" > "$HERE/out/$s.log" 2>&1 || { cat "$HERE/out/$s.log"; echo "export: $s failed; nothing copied" >&2; exit 1; }
  grep -E 'match results|wrote' "$HERE/out/$s.log"
done

mkdir -p "$REPO/figures"
for c in "${COPIES[@]}"; do
  src="$HERE/out/${c%%:*}.pdf"; dst="$REPO/figures/${c#*:}"
  command cp -f "$src" "$dst"
  echo "copied out/${c%%:*}.pdf -> figures/${c#*:}"
done

# PNGs (200 dpi, 13 pt) for slides, under the same final names
mkdir -p "$HERE/out/slides"
for c in "${COPIES[@]}"; do
  png="${c#*:}"; png="${png%.pdf}.png"
  command cp -f "$HERE/out/${c%%:*}.png" "$HERE/out/slides/$png"
  echo "copied out/${c%%:*}.png -> out/slides/$png"
done

SYNC_SH="$REPO/private/sync_figures.sh"
if [ "$SYNC" = 1 ] && [ -x "$SYNC_SH" ]; then
  echo "== Overleaf sync"
  "$SYNC_SH"
elif [ "$SYNC" = 1 ]; then
  echo "export: no $SYNC_SH; Overleaf not synced"
fi
