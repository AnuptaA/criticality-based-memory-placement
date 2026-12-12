#!/usr/bin/env bash
# Rebuild the paper figures from results/final (analysis/figures/out/), copy the PDFs into figures/, the
# PNGs (200 dpi, white background; shown in the README) into figures/png/, and the PNGs into
# analysis/figures/out/slides/ under the same names.
# SOURCE_DATE_EPOCH=0 makes the PDFs byte-identical across rebuilds.
# Uses the local python3 if it has pandas and matplotlib, otherwise the hnswdev container
# (repo mounted at /repo; override with CONTAINER=...). Any script that fails (missing input or a
# number that differs from results/final/report_numbers.md) stops the export before anything is copied.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
CONTAINER="${CONTAINER:-hnswdev}"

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
  run() { (cd "$HERE" && SOURCE_DATE_EPOCH=0 python3 "$1.py"); }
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

# PNG copies (200 dpi, white background, 13 pt fonts) for the README: out/<name>.png -> figures/png/<name>.png
mkdir -p "$REPO/figures/png"
for c in "${COPIES[@]}"; do
  png="${c#*:}"; png="${png%.pdf}.png"
  command cp -f "$HERE/out/${c%%:*}.png" "$REPO/figures/png/$png"
  echo "copied out/${c%%:*}.png -> figures/png/$png"
done

# PNG copies (200 dpi, 13 pt fonts) under the same names
mkdir -p "$HERE/out/slides"
for c in "${COPIES[@]}"; do
  png="${c#*:}"; png="${png%.pdf}.png"
  command cp -f "$HERE/out/${c%%:*}.png" "$HERE/out/slides/$png"
  echo "copied out/${c%%:*}.png -> out/slides/$png"
done

