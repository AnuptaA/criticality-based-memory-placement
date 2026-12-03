#!/usr/bin/env bash
# GIST pipeline after chain2 (operator, outside repo). 1) While zipf099:e4c runs, set ~/run_hold so chain2 stops before
# its gist:e2 (queued without KNN_NQ); then replace chain2. 2) gist:e2 with KNN_NQ=20000 (exact kNN for hubness at
# d=960: 100k queries would take ~2 h). 3) PEBS tune pilot for GIST (pebs.py tune, same N rule as E3). 4) M_long =
# tuned period, 4x tuned nq (capped at 50 min est.). 5) calib (CAL_NQ 20000), metrics, e4.
log() { echo "[$(date +%T)] GISTCHAIN: $*" | tee -a ~/v2.log; }
until grep -q "v2 zipf099 e4c (data" ~/v2.log; do sleep 10; done
touch ~/run_hold; log "hold set (zipf099:e4c running)"
until grep -qE "CHAIN: zipf099:e4c exit|CHAIN STOP" ~/v2.log; do sleep 10; done
until grep -q "HOLD before gist:e2" ~/v2.log; do sleep 5; done
tmux kill-window -t cc:chain2; rm -f ~/run_hold; log "chain2 replaced before gist:e2"
~/chain_v2.sh "gist:e2:KNN_NQ=20000" || { log "STOP after gist:e2"; exit 1; }
cd ~/repo && source exp/common.sh && export PERF_ALLOW_MISSING=1
W=gist; export SIFT_DIR="$DATA_ROOT/data/gist" INDEX="$INDEX_DIR/gist_hnsw_M16.index"
P="$PERF_DIR/v2/gist"; CW="$REPO/results/csv/v2/gist"; mkdir -p "$P" "$CW"
tools/machine_settings.sh >/dev/null || { log "STOP: settings before tune"; exit 20; }
[ -f "$CW/pebs_tune.json" ] || python3 exp/pebs.py tune --metrics "$CW/page_metrics_ef64.csv" --pilot-dir "$P/pilot" \
  --out "$CW/pebs_tune.json" --ef 64 2>&1 | tee -a ~/v2.log || { log "STOP: tune failed"; exit 1; }
read N NQ EST < <(python3 -c "
import json,math; t=json.load(open('$CW/pebs_tune.json')); m=t['events']['remote_miss']['main']
nq=4*m['nq']; est=4*m['est_seconds']; cap=50*60
if est>cap: nq=max(100000,int(math.floor(nq*cap/est/100000))*100000); est=nq*m['est_seconds']/m['nq']
print(m['period'], nq, int(est))")
log "tune: remote_miss main period $N; M_long nq $NQ (est ${EST}s)"
(cd ~/repo && tools/git_push.sh "v2 gist: PEBS tune" results >/dev/null 2>&1)
exec ~/chain_v2.sh "gist:mlong:N=$N,NQ=$NQ" "gist:calib:CAL_NQ=20000" "gist:metrics" "gist:e4"
