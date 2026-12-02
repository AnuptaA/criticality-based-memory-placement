#!/usr/bin/env bash
# Gate G1 probe: can perf start counters disabled (-D -1) and toggle them via
# --control fifo:CTL,ACK with acks, so that counts outside the window are
# excluded? Uses build/pebs_synth probe (known spin outside and inside).
#   Then exp/perf_events_check.py: every G1-G4 counter event is in `perf list`
#   and both PEBS events open; otherwise G1 (PERF_ALLOW_MISSING=1 after A approves).
#   pass  -> writes $PERF_DIR/.perf_probe_ok and results/env/<host>/perf_probe.json
#   fail  -> writes results/gates/G1.md and exits 11 (stop and report to A;
#            never fall back on our own)
#   no PMU in a container -> SKIP (77)
# Env: PERF (perf binary), PERF_PROBE_FORCE=1 to run even without a PMU (tests).
source "$(dirname "$0")/common.sh"
rm -f "$PERF_DIR/.perf_probe_ok"
X=${PROBE_ITERS:-50000000}
if [ "${PERF_PROBE_FORCE:-0}" != 1 ]; then
  if [ "$IN_CONTAINER" = 1 ] || ! command -v "$PERF" >/dev/null; then
    [ "$IN_CONTAINER" = 1 ] && { echo "SKIP: perf probe needs a real PMU (container)"; exit $EXIT_SKIP; }
    gate $EXIT_G1 G1 "perf binary '$PERF' not found; install linux-tools-$(uname -r)."
  fi
fi
ver=$("$PERF" --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+' | head -1)
maj=${ver%%.*}; min=${ver#*.}
if [ -z "$ver" ] || [ "$maj" -lt 5 ] || { [ "$maj" -eq 5 ] && [ "$min" -lt 10 ]; }; then
  gate $EXIT_G1 G1 "perf version '$ver' lacks --control fifo / -D -1 (needs >= 5.10)."
fi
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
count() {  # inside_iters -> instructions counted inside the window
  rm -f "$tmp/ctl" "$tmp/ack" "$tmp/out"; mkfifo "$tmp/ctl" "$tmp/ack"
  if ! timeout 120 "$PERF" stat -x, -o "$tmp/out" -e instructions:u -D -1 --control "fifo:$tmp/ctl,$tmp/ack" \
       -- "$BIN/pebs_synth" probe "$tmp/ctl" "$tmp/ack" $((5 * X)) "$1" >"$tmp/log" 2>&1; then
    echo "ERR"; return
  fi
  awk -F, '/instructions/ {print $1; exit}' "$tmp/out"
}
c1=$(count "$X"); c2=$(count $((2 * X))); c0=$(count 0)
detail="instructions counted: inside=X -> $c1, inside=2X -> $c2, inside=0 -> $c0 (outside spin = 10X, X=$X); perf $ver"
if ! [[ "$c1" =~ ^[0-9]+$ && "$c2" =~ ^[0-9]+$ && "$c0" =~ ^[0-9]+$ ]]; then
  gate $EXIT_G1 G1 "perf rejected the control-FIFO invocation or counts were unreadable. $detail. Log: $(tail -5 "$tmp/log" | tr '\n' ' ')
Approved fallbacks (only after A says so): PERF_MODE=amortized, then PERF_MODE=subtracted."
fi
ok=$(python3 -c "c0,c1,c2=$c0,$c1,$c2; r=c2/c1 if c1 else 0; print(int(abs(r-2)<=0.1 and c0 < 0.01*c1))")
if [ "$ok" != 1 ]; then
  gate $EXIT_G1 G1 "perf control FIFO accepted but counts are not restricted to the window. $detail.
Approved fallbacks (only after A says so): PERF_MODE=amortized, then PERF_MODE=subtracted."
fi
d="$REPO/results/env/$(hostname -s)"; mkdir -p "$d"
# Every counter (G1-G4) and PEBS event must exist / open on this machine.
if ! evmsg=$(python3 "$REPO/exp/perf_events_check.py" --perf "$PERF" --out "$d/perf_events.json" 2>&1); then
  gate $EXIT_G1 G1 "perf events missing on this machine (details: results/env/$(hostname -s)/perf_events.json).
$evmsg
Options for A: approve PERF_ALLOW_MISSING=1 (missing events are skipped and recorded per row in missing_events), or substitute event names."
fi
echo "$evmsg"
touch "$PERF_DIR/.perf_probe_ok"
printf '{"perf_version": "%s", "inside_X": %s, "inside_2X": %s, "inside_0": %s, "X": %s, "result": "pass"}\n' \
  "$ver" "$c1" "$c2" "$c0" "$X" >"$d/perf_probe.json"
echo "perf_probe: PASS ($detail)"
