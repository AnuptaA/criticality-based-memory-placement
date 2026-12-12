#!/usr/bin/env bash
# T3: per-node traced totals are exactly equal with 1 and N threads.
TID=T3; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t2"
[ -f "$O/t1/vec_batch.npy" ] && [ -f "$O/tN/vec_batch.npy" ] || fail "run T2 first (outputs missing)"
n=0
for f in "$O"/t1/*.npy "$O"/t1/upper_lists.csv "$O"/t1/phase_hist.csv; do
  b=$(basename "$f"); cmp -s "$f" "$O/tN/$b" || fail "$b differs between 1 and $NTHREADS threads"; n=$((n+1))
done
pass "$n per-node/phase outputs byte-identical (1 vs $NTHREADS threads)"
