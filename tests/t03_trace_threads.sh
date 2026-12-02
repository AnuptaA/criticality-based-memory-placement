#!/usr/bin/env bash
# T3: per-node traced totals are exactly equal with 1 and N threads.
TID=T3; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t2"
[ -f "$O/t1/vec_batch.npy" ] && [ -f "$O/tN/vec_batch.npy" ] || fail "run T2 first (outputs missing)"
n=0
for f in "$O"/t1/*.npy "$O"/t1/upper_lists.csv "$O"/t1/phase_hist.csv; do
  b=$(basename "$f"); cmp -s "$f" "$O/tN/$b" || fail "$b differs between 1 and $NTHREADS threads"; n=$((n+1))
done
# E2's default thread count must fit node 0's physical cores (hnsw binaries refuse more)
n0=$(bash -c "source '$REPO/exp/common.sh' >/dev/null 2>&1; node0_cores")
e2t=$(env -u E2_THREADS "$REPO/exp/run_e2.sh" --plan | sed -n 's/.*learn queries, \([0-9]*\) threads.*/\1/p')
[ -n "$e2t" ] && [ "$e2t" -ge 1 ] && [ "$e2t" -le "$n0" ] || fail "E2 default threads '$e2t' exceeds node-0 physical cores $n0"
pass "$n per-node/phase outputs byte-identical (1 vs $NTHREADS threads)"
