#!/usr/bin/env bash
# E3: PEBS sampling under `remote` on training queries (remote-DRAM misses and
# load latency, threshold 64 cycles) plus load latency under `local`.
# Pilot -> auto-tuned period N (top-10%-by-H pages >= 50 samples each, <=45 min
# per configuration) -> main runs -> parse_perf -> page_metrics (full).
# Stops at G2 if the target is unreachable.
source "$(dirname "$0")/common.sh"
EF=${E3_EF:-64}
if [ "${1:-}" = --plan ]; then echo "E3: pilot (2 x 20k learn queries) -> tune N -> 3 main PEBS runs (remote-miss@remote, ldlat@remote, ldlat@local), each <= 45 min -> parse_perf -> page_metrics_ef$EF"; exit 0; fi
require_server E3
"$REPO/exp/perf_probe.sh" || exit $?
P="$PERF_DIR/e3"; mkdir -p "$P" "$DERIVED/pebs"
TM="$CSV/page_metrics_ef${EF}.csv"
[ -f "$TM" ] || { echo "E3 needs E2's trace page metrics ($TM)"; exit 1; }
TRACE_PM="$P/trace_page_metrics_ef$EF.csv"; cp "$TM" "$TRACE_PM"; cp "$TM.manifest.json" "$TRACE_PM.manifest.json"
TUNE="$DERIVED/pebs/tune.json"
if [ ! -f "$TUNE" ]; then
  python3 "$REPO/exp/pebs.py" tune --metrics "$TRACE_PM" --pilot-dir "$P/pilot" --out "$TUNE" || exit $?
fi
Nr=$(jq -r .events.remote_miss.main.period "$TUNE"); Qr=$(jq -r .events.remote_miss.main.nq "$TUNE")
Nl=$(jq -r .events.ldlat.main.period "$TUNE"); Ql=$(jq -r .events.ldlat.main.nq "$TUNE")
run() { [ -f "$P/$1.summary.json" ] || python3 "$REPO/exp/pebs.py" record --event "$2" --period "$3" --placement "$4" --nq "$5" --ef "$EF" --out "$P/$1" || exit 1; }
run remote_miss remote_miss "$Nr" remote "$Qr"
run ldlat_remote ldlat "$Nl" remote "$Ql"
run ldlat_local ldlat "$Nl" local "$Ql"
for x in remote_miss ldlat_remote ldlat_local; do
  for s in pages.csv nodes.csv summary.json run.jsonl layout.json; do cp "$P/$x.$s" "$DERIVED/pebs/$x.$s"; done
  gzip -f "$DERIVED/pebs/$x.nodes.csv"
done
python3 "$REPO/exp/page_metrics.py" --trace-dir "$TRACE_DIR/ef$EF" --hubness "$TRACE_DIR/hubness.npz" \
  --remote-miss "$P/remote_miss" --period-remote-miss "$Nr" \
  --ldlat-remote "$P/ldlat_remote" --period-ldlat "$Nl" --ldlat-local "$P/ldlat_local" \
  --out "$CSV/page_metrics_ef${EF}.csv" || exit $EXIT_G4
