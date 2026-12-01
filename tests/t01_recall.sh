#!/usr/bin/env bash
# T1: recall regression + result-ID identity (clean vs trace, 1 vs N threads,
# perquery vs batched) + clean/trace build agreement (R6).
TID=T1; source "$(dirname "$0")/lib.sh"
MAN="$INDEX.manifest.json"
[ -f "$INDEX" ] && [ -f "$MAN" ] || fail "index or manifest missing ($INDEX)"
want_sha=$(jq -r .index_sha256 "$MAN"); have_sha=$(sha256sum "$INDEX" | cut -d' ' -f1)
[ "$want_sha" = "$have_sha" ] || fail "index sha256 differs from its manifest"
O="$TEST_OUT/t1"; rm -rf "$O"; mkdir -p "$O"
NUMACTL "$BIN/hnsw_run" --index "$INDEX" --data "$SIFT_DIR" --ef 64 --threads 1 --search-mode perquery \
  --warmup 1000 --out "$O/run.jsonl" >"$O/run.log" 2>&1 || fail "hnsw_run failed: $(tail -3 "$O/run.log")"
for flavor in clean trace; do
  "$BIN/search_ids_$flavor" --index "$INDEX" --data "$SIFT_DIR" --ef 64 --threads "$NTHREADS" --search-mode batched \
    --ids-out "$O/ids_${flavor}_N.npy" --info-out "$O/info_$flavor.json" >/dev/null || fail "search_ids_$flavor failed"
done
"$BIN/search_ids_clean" --index "$INDEX" --data "$SIFT_DIR" --ef 64 --threads 1 --search-mode perquery \
  --ids-out "$O/ids_clean_1pq.npy" >/dev/null || fail "search_ids_clean 1-thread failed"
py - "$O" "$MAN" <<'PY' || exit 1
import json, sys, numpy as np
O, man = sys.argv[1], json.load(open(sys.argv[2]))
run = json.loads(open(f"{O}/run.jsonl").readline())
want = man["recall10"]["64"]; got = run["recall10"]
def fail(m): print(f"FAIL T1: {m}"); sys.exit(1)
for k in ("faiss_lib", "simd_level", "faiss_opt_level"):
    if k not in run["manifest"]: fail(f"run manifest lacks {k}")
if abs(got - want) > 1e-9: fail(f"recall@10 {got} != index manifest {want}")
if abs(got - 0.9675) > 0.01: fail(f"recall@10 {got} outside 0.9675 +- 0.01")
a = np.load(f"{O}/ids_clean_N.npy"); b = np.load(f"{O}/ids_trace_N.npy"); c = np.load(f"{O}/ids_clean_1pq.npy")
if not np.array_equal(a, b): fail(f"clean vs trace ids differ in {(a != b).any(1).sum()} queries")
if not np.array_equal(a, c): fail(f"1-thread perquery vs N-thread batched ids differ in {(a != c).any(1).sum()} queries")
ic, it = (json.load(open(f"{O}/info_{f}.json")) for f in ("clean", "trace"))
for k in ("faiss_opt_level", "simd_level", "simd_dispatched"):
    if ic[k] != it[k]: fail(f"clean/trace builds differ in {k}: {ic[k]} vs {it[k]} (R6)")
print(f"PASS T1: recall@10={got:.5f} (manifest {want:.5f}); ids identical clean/trace, 1/N threads, perquery/batched; "
      f"simd={ic['simd_level']} opt={ic['faiss_opt_level']}")
PY
