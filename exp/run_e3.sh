#!/usr/bin/env bash
# E3: PEBS sampling under `remote` on training queries (remote-DRAM misses and
# load latency, threshold ldlat=30 cycles) plus load latency under `local`.
# Pilot -> auto-tuned period N per event (the top 10% of pages by that event's
# own pilot sample count must each get >= 50 samples in the main run, <= 45 min
# per configuration) -> main runs -> parse_perf -> page_metrics (full) ->
# e3_summary.json (includes the H4 counts: top-10%-by-H pages with zero / < 5
# remote-miss samples; a result, not a gate). Stops at G2 only if even the
# top 10% by sample count cannot reach the target within the cap.
source "$(dirname "$0")/common.sh"
# E3_EF=16|64|256 (A, 2026-12-02): each ef has its own pilot + tuning under the same G2 rules. ef 64 keeps
# the original paths; other ef use e3_ef{ef} (perf dir) and results/derived/pebs/ef{ef}/.
EF=${E3_EF:-64}
SUF=""; [ "$EF" = 64 ] || SUF="_ef$EF"
if [ "${1:-}" = --plan ]; then echo "E3: pilots (20k learn queries each; rerun denser if too sparse) -> tune N so the top 10% of pages by pilot sample count get >= 50 samples -> 3 main PEBS runs (remote-miss@remote, ldlat=30@remote, ldlat=30@local), each <= 45 min -> parse_perf -> page_metrics_ef$EF -> e3_summary.json (H4 counts)"; exit 0; fi
require_server E3
"$REPO/exp/perf_probe.sh" || exit $?
P="$PERF_DIR/e3$SUF"; DP="$DERIVED/pebs"; [ "$EF" = 64 ] || DP="$DERIVED/pebs/ef$EF"; mkdir -p "$P" "$DP"
TM="$CSV/page_metrics_ef${EF}.csv"
[ -f "$TM" ] || { echo "E3 needs E2's trace page metrics ($TM)"; exit 1; }
TRACE_PM="$P/trace_page_metrics_ef$EF.csv"; cp "$TM" "$TRACE_PM"; cp "$TM.manifest.json" "$TRACE_PM.manifest.json"
TUNE="$DP/tune.json"
if [ ! -f "$TUNE" ]; then
  python3 "$REPO/exp/pebs.py" tune --metrics "$TRACE_PM" --pilot-dir "$P/pilot" --out "$TUNE" --ef "$EF" || exit $?
fi
Nr=$(jq -r .events.remote_miss.main.period "$TUNE"); Qr=$(jq -r .events.remote_miss.main.nq "$TUNE")
Nl=$(jq -r .events.ldlat.main.period "$TUNE"); Ql=$(jq -r .events.ldlat.main.nq "$TUNE")
run() { [ -f "$P/$1.summary.json" ] || python3 "$REPO/exp/pebs.py" record --event "$2" --period "$3" --placement "$4" --nq "$5" --ef "$EF" --out "$P/$1" || exit 1; }
run remote_miss remote_miss "$Nr" remote "$Qr"
run ldlat_remote ldlat "$Nl" remote "$Ql"
run ldlat_local ldlat "$Nl" local "$Ql"
for x in remote_miss ldlat_remote ldlat_local; do
  for s in pages.csv nodes.csv summary.json run.jsonl layout.json; do cp "$P/$x.$s" "$DP/$x.$s"; done
  gzip -f "$DP/$x.nodes.csv"
done
# valid neighbors per (node, level) for metric B (A, 2026-12-02); checked against graph_dump
NV="$TRACE_DIR/graph/nvalid.npy"
[ -f "$NV" ] || python3 "$REPO/tools/nbr_counts.py" --index "$INDEX" --graph-dir "$TRACE_DIR/graph" --out "$NV" \
  || exit $EXIT_G4
python3 "$REPO/exp/page_metrics.py" --trace-dir "$TRACE_DIR/ef$EF" --hubness "$TRACE_DIR/hubness.npz" --nvalid "$NV" \
  --remote-miss "$P/remote_miss" --period-remote-miss "$Nr" \
  --ldlat-remote "$P/ldlat_remote" --period-ldlat "$Nl" --ldlat-local "$P/ldlat_local" \
  --out "$CSV/page_metrics_ef${EF}.csv" || exit $EXIT_G4
python3 "$REPO/exp/pebs.py" summarize --metrics "$CSV/page_metrics_ef${EF}.csv" --tune "$TUNE" \
  --out "$DP/e3_summary.json" || exit 1
