#!/usr/bin/env bash
# run_e2.sh's e2_summarize writes results/{csv,derived} (SIFT paths) for every workload: after each v2 e2, move the
# workload's copies into its v2 dirs and restore SIFT's from commit b7302a4e65a5fe2b5b4d000259e3f9957c33bf75
cd ~/repo
for w in "$@"; do
  until grep -qE "CHAIN: $w:e2(:[^ ]*)? exit 0" ~/v2.log; do sleep 15; done
  cp results/csv/trace_summary_ef64.csv results/csv/phase_hist_ef64.csv results/csv/v2/$w/ && mkdir -p results/derived/v2/$w && cp results/derived/nodes_ef64.npz results/derived/v2/$w/ \
    && git checkout b7302a4e65a5fe2b5b4d000259e3f9957c33bf75 -- results/csv/trace_summary_ef64.csv results/csv/phase_hist_ef64.csv results/derived/nodes_ef64.npz \
    && echo "[$(date +%T)] fix_e2: $w e2 outputs moved to v2/$w, SIFT files restored"
done
