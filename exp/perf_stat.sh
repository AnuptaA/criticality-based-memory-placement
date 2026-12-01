#!/usr/bin/env bash
# perf_stat.sh GROUP [perf_run.py options...]
# Runs hnsw_run under `perf stat` with one event group (G1..G4), counting only
# the timed search window through the perf control FIFO, and appends one row
# per repeat to --csv. See exp/perf_run.py --help.
source "$(dirname "$0")/common.sh"
[ $# -ge 1 ] || { echo "usage: perf_stat.sh G1|G2|G3|G4 [options]"; exit 2; }
grp="$1"; shift
exec python3 "$REPO/exp/perf_run.py" --group "$grp" "$@"
