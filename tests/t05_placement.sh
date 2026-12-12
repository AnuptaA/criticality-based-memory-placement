#!/usr/bin/env bash
# T5: placement verification. After each placement every index page's node is
# queried (move_pages, nodes=NULL): local -> all node 0; remote -> all node 1;
# pages: -> listed pages node 0, rest node 1. Tolerance 0 except logged failures.
TID=T5; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t5"; rm -rf "$O"; mkdir -p "$O"
# --- local plumbing: argument handling and graceful SKIP on one node
"$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 16 --placement bogus --out "$O/x.jsonl" >/dev/null 2>&1
[ $? = 2 ] || fail "bad --placement should exit 2"
"$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 16 --search-mode perquery --threads 2 --out "$O/x.jsonl" >/dev/null 2>&1
[ $? = 2 ] || fail "perquery with 2 threads should exit 2"
if [ "$(numa_nodes)" -lt 2 ]; then
  out=$("$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 16 --placement remote --out "$O/x.jsonl" 2>&1); rc=$?
  [ $rc = 77 ] && grep -q '^SKIP' <<<"$out" || fail "remote on 1 node should SKIP with 77 (rc=$rc)"
  "$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 16 --placement "pages:$O/none.txt" --out "$O/x.jsonl" >/dev/null 2>&1
  [ $? = 77 ] || fail "pages: on 1 node should SKIP with 77"
  skip "plumbing OK (usage errors exit 2; remote/pages: SKIP 77 on 1 node); server half needs 2 NUMA nodes"
fi
# --- server half
G="$TEST_OUT/t5/graph"; mkdir -p "$G"
"$BIN/graph_dump" --index "$INDEX" --out-dir "$G" >/dev/null || fail "graph_dump"
cum=$(jq -r '.cum_nneighbor_per_level | map(tostring) | join(",")' "$G/graph.json")
python3 "$REPO/scripts/make_pagelists.py" --vectors 0,1,7,8,4242,123456,999999 --layout <(jq .layout "$G/graph.json") \
  --offsets "$G/offsets.npy" --cum "$cum" --out "$O/t5_list.txt" >/dev/null || fail "make_pagelists --vectors"
for pl in local remote "pages:$O/t5_list.txt"; do
  extra=(); [[ $pl == pages:* ]] && extra=(--verify-ranges)
  NUMACTL "$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 16 --nq 500 --warmup 100 --placement "$pl" \
    "${extra[@]}" --out "$O/run_${pl%%:*}.jsonl" >"$O/run_${pl%%:*}.log" 2>&1 || fail "hnsw_run $pl failed (rc=$?): $(tail -3 "$O/run_${pl%%:*}.log")"
done
python3 - "$O" <<'PY'
import json, sys
O = sys.argv[1]; bad = []
for name, want in (("local", 0), ("remote", 1)):
    j = json.loads(open(f"{O}/run_{name}.jsonl").readline())
    rep = j["placement_info"]["report"]
    for arr, s in rep["arrays"].items():
        on = s["on_node0"] if want == 0 else s["on_node1"]
        if on + rep["pages_failed"] < s["pages"] or (rep["pages_failed"] == 0 and on != s["pages"]):
            bad.append(f"{name}/{arr}: {on}/{s['pages']} on node {want}")
j = json.loads(open(f"{O}/run_pages.jsonl").readline())
rep = j["placement_info"]["report"]
n0 = sum(s["on_node0"] for s in rep["arrays"].values())
if n0 != rep["pages_requested_node0"]: bad.append(f"pages: {n0} pages on node0, requested {rep['pages_requested_node0']}")
if j["placement_info"]["mismatches"] != 0: bad.append("pages: mismatches")
print(("FAIL T5: " + "; ".join(bad)) if bad else f"PASS T5: local/remote/pages verified page by page (pages: {n0} pages on node 0; failed moves {rep['pages_failed']})")
sys.exit(1 if bad else 0)
PY
