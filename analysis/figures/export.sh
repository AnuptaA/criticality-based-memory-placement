#!/usr/bin/env bash
# Rebuild F1-F6 (analysis/figures/out/) and copy the PDFs into figures/ under their final names.
# Uses the local python3 if it has pandas and matplotlib, otherwise the hnswdev container
# (repo mounted at /repo; override with CONTAINER=...). Any script that fails (missing input or a
# number that differs from results/report_numbers.md) stops the export before anything is copied.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
CONTAINER="${CONTAINER:-hnswdev}"

SCRIPTS=(f1_placement f2_per_access f3_budget_mix f4_ablations f5_cost_model f6_cost_per_miss)
# out/<name>.pdf -> figures/<final name>
COPIES=(
  "f1_placement:placement.pdf"
  "f2_per_access:per_access.pdf"
  "f6_cost_per_miss:cost_per_miss.pdf"
  "f3_budget_mix:budget_mix.pdf"
  "f5_cost_model:cost_model.pdf"
  "f4_ablations:ablations.pdf"
)

if python3 -c 'import pandas, matplotlib' 2>/dev/null; then
  run() { (cd "$HERE" && python3 "$1.py"); }
else
  run() { docker exec -w /repo/analysis/figures "$CONTAINER" python3 "$1.py"; }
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
