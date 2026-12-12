#!/usr/bin/env bash
# T0: all binaries build; readers return the expected shapes.
TID=T0; source "$(dirname "$0")/lib.sh"
make -s -C "$REPO" FAISS_ROOT="$FAISS_ROOT" FAISS_CLEAN="$FAISS_CLEAN" FAISS_TRACE="$FAISS_TRACE" \
  FAISS_OPT_LEVEL="$FAISS_OPT_LEVEL" all >"$TEST_OUT/t0_make.log" 2>&1 || fail "make failed (see $TEST_OUT/t0_make.log)"
for b in hnsw_run build_index search_ids_clean search_ids_trace trace_access knn_exact graph_dump pebs_synth t11_convert vecs_info; do
  [ -x "$BIN/$b" ] || fail "missing binary $b"
done
out=$("$BIN/vecs_info" "$SIFT_DIR/sift_base.fvecs" "$SIFT_DIR/sift_query.fvecs" "$SIFT_DIR/sift_groundtruth.ivecs" "$SIFT_DIR/sift_learn.fvecs") || fail "reader error"
read -r _ bn bd <<<"$(sed -n 1p <<<"$out")"; read -r _ qn qd <<<"$(sed -n 2p <<<"$out")"
read -r _ gn gd <<<"$(sed -n 3p <<<"$out")"; read -r _ ln ld <<<"$(sed -n 4p <<<"$out")"
[ "$bn $bd" = "1000000 128" ] || fail "base shape $bn x $bd"
[ "$qn $qd" = "10000 128" ] || fail "query shape $qn x $qd"
[ "$gn $gd" = "10000 100" ] || fail "groundtruth shape $gn x $gd"
[ "$ln" -ge 100000 ] && [ "$ld" = 128 ] || fail "learn shape $ln x $ld"
pass "10 binaries; base 1000000x128, query 10000x128, gt 10000x100, learn ${ln}x128"
