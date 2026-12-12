#!/usr/bin/env bash
# T11: cross-process page identity. Local half: byte-range conversion on
# synthetic layouts with base % 4096 in {0, 16, 2048, 4095}, and Python/C++
# page math agreement. Server half: list built from process 1's layout,
# applied in process 2; every page overlapping the chosen vectors' bytes must
# be on node 0.
TID=T11; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t11"; rm -rf "$O"; mkdir -p "$O"
c=$("$BIN/t11_convert" --dump "$O/dump.txt") || fail "t11_convert: $c"
p=$(python3 "$REPO/tests/test_analysis.py" "$TEST_OUT/fixtures" "$O/py" t11 "$O/dump.txt") || fail "$p"
if [ "$(numa_nodes)" -lt 2 ]; then skip "local half OK ($c; ${p#PASS T11: }); server half needs 2 NUMA nodes"; fi
sh=$("$BIN/t11_convert" --shared-numa) && [[ "$sh" == *"--shared-numa: 0 mismatches"* ]] || fail "shared page between two arrays: $sh"
NUMACTL "$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 16 --nq 10 --warmup 0 --placement local \
  --layout "$O/layout_p1.json" --out "$O/p1.jsonl" >/dev/null 2>&1 || fail "process 1 failed"
"$BIN/graph_dump" --index "$INDEX" --out-dir "$O" >/dev/null || fail "graph_dump"
cum=$(jq -r '.cum_nneighbor_per_level | map(tostring) | join(",")' "$O/graph.json")
python3 "$REPO/scripts/make_pagelists.py" --vectors 3,7,8,15,4096,65535,500000,999999 --layout "$O/layout_p1.json" \
  --offsets "$O/offsets.npy" --cum "$cum" --out "$O/list.txt" >/dev/null || fail "make_pagelists"
NUMACTL "$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 16 --nq 10 --warmup 0 --placement "pages:$O/list.txt" \
  --verify-ranges --layout "$O/layout_p2.json" --out "$O/p2.jsonl" >"$O/p2.log" 2>&1 || fail "process 2: $(tail -3 "$O/p2.log")"
m=$(jq .placement_info.pagelist_offset_match "$O/p2.jsonl")
pass "local half OK; server: shared page between two arrays verified (${sh#t11_convert --shared-numa: }); all pages overlapping 8 vectors' codes and neighbor-list bytes on node 0 (pagelist_offset_match=$m)"
