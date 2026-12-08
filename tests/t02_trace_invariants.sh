#!/usr/bin/env bash
# T2: traced vector reads == hnsw_stats.ndis + nq (entry-point read, which FAISS
# does not count), traced expansions == hnsw_stats.nhops.
# T3 and T4 reuse the outputs written here.
TID=T2; source "$(dirname "$0")/lib.sh"
O="$TEST_OUT/t2"; rm -rf "$O"; mkdir -p "$O/t1" "$O/tN"
NQ=${T2_NQ:-5000}
"$BIN/trace_access" --index "$INDEX" --data "$SIFT_DIR" --nq "$NQ" --ef 64 --threads 1 --out-dir "$O/t1" >"$O/t1.log" 2>&1 || fail "trace_access (1 thread) failed"
"$BIN/trace_access" --index "$INDEX" --data "$SIFT_DIR" --nq "$NQ" --ef 64 --threads "$NTHREADS" --out-dir "$O/tN" >"$O/tN.log" 2>&1 || fail "trace_access ($NTHREADS threads) failed"
py - "$O/tN/manifest.json" "$NQ" <<'PY'
import json, sys
m = json.load(open(sys.argv[1])); s = m["stats"]; nq = int(sys.argv[2])
ok1 = s["traced_vec_reads"] == s["hnsw_ndis"] + nq and s["traced_entry_reads"] == nq
ok2 = s["traced_expansions"] == s["hnsw_nhops"]
msg = (f"vec={s['traced_vec_reads']} ndis+nq={s['hnsw_ndis'] + nq} entry={s['traced_entry_reads']}; "
       f"expansions={s['traced_expansions']} nhops={s['hnsw_nhops']}")
print(("PASS T2: " if ok1 and ok2 else "FAIL T2: ") + msg)
sys.exit(0 if ok1 and ok2 else 1)
PY
