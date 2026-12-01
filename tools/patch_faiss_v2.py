#!/usr/bin/env python3
"""Trace patch v2 for FAISS HNSW search (pinned commit, see tools/FAISS_COMMIT.txt).

Usage: patch_faiss_v2.py <faiss_source_tree>

Adds faiss/impl/hnsw_trace.h and thread-local event recording to
faiss/impl/HNSW.cpp. Thread-safe: each thread appends to its own
thread_local buffer; the only shared state is a relaxed atomic enable flag,
so with tracing off each hook costs one load and one predictable branch.

Anchoring: each anchor must occur exactly once inside the named function
(the function is sliced first), otherwise the script aborts without writing.
Idempotence: if the v2 sentinel is already present the script changes
nothing and exits 0; if the v1 patch is present it aborts.

Hooks (see NOTES.md, "FAISS source findings"):
  * search_impl: entry-point distance qdis(entry_point) -> VEC, batch 1,
    step 0, flag EP. Not counted in hnsw_stats.ndis (T2 expects ndis + nq).
  * greedy_update_nearest_impl: each iteration step++, NBR + OFF for
    `nearest` at `level`; distances_batch_4 -> 4 VEC events with batch 4;
    leftovers -> VEC batch 1.
  * search_from_candidates_fixVT: step++ at neighbor_range(v0, ...) (not at
    pop_min: a pop that hits the stopping check reads no list and is not
    counted in nhops), NBR + OFF for v0; both evaluator.evaluate sites ->
    `counter` VEC events with batch = counter.
"""
import hashlib
import os
import shutil
import sys

SENTINEL = "HNSW_TRACE_V2_PATCHED"

HEADER = r'''/*
 * Access tracing for the memory-placement study (trace patch v2).
 * Only present in the faiss-trace build. Never time anything with it.
 */
#pragma once

#include <atomic>
#include <cstdint>
#include <vector>

namespace faiss {
namespace hnsw_trace {

enum Kind : uint8_t { VEC = 0, NBR = 1, OFF = 2 };
enum Flag : uint8_t { FLAG_NONE = 0, FLAG_ENTRY = 1 };

struct Event {
    int32_t node;   // node id (storage index)
    uint8_t kind;   // Kind
    uint8_t level;  // HNSW level of the access
    uint8_t batch;  // b(r): 1..4 for VEC, 1 for NBR/OFF
    uint8_t flags;  // Flag
    uint32_t step;  // expansion number within the query (0 = before any)
};
static_assert(sizeof(Event) == 12, "Event layout");

struct ThreadState {
    std::vector<Event> buf;
    uint32_t step = 0;
};

extern std::atomic<bool> g_on;
ThreadState& tls();

inline bool on() {
    return g_on.load(std::memory_order_relaxed);
}

} // namespace hnsw_trace
} // namespace faiss

// Public API used by trace_run2.
inline void tr_enable(bool b) {
    faiss::hnsw_trace::g_on.store(b, std::memory_order_relaxed);
}
inline void tr_begin_query() {
    auto& t = faiss::hnsw_trace::tls();
    t.step = 0;
    t.buf.clear();
}
inline std::vector<faiss::hnsw_trace::Event> tr_take_events() {
    auto& t = faiss::hnsw_trace::tls();
    std::vector<faiss::hnsw_trace::Event> out;
    out.swap(t.buf);
    t.buf.reserve(out.capacity());
    return out;
}
'''

DEFS = '''
// ---- HNSW_TRACE_V2_PATCHED: access tracing (memory-placement study) ----
#include <faiss/impl/hnsw_trace.h>
namespace faiss {
namespace hnsw_trace {
std::atomic<bool> g_on{false};
static thread_local ThreadState t_state;
ThreadState& tls() {
    return t_state;
}
} // namespace hnsw_trace
} // namespace faiss
#define TRV2_ON() (::faiss::hnsw_trace::on())
#define TRV2_EMIT(node_, kind_, level_, batch_, flags_)                      \\
    ::faiss::hnsw_trace::t_state.buf.push_back(                              \\
            {(int32_t)(node_), (uint8_t)(kind_), (uint8_t)(level_),          \\
             (uint8_t)(batch_), (uint8_t)(flags_),                           \\
             ::faiss::hnsw_trace::t_state.step})
#define TRV2_EXPAND(node_, level_)                                           \\
    do {                                                                     \\
        if (TRV2_ON()) {                                                     \\
            ::faiss::hnsw_trace::t_state.step++;                             \\
            TRV2_EMIT(node_, ::faiss::hnsw_trace::NBR, level_, 1, 0);        \\
            TRV2_EMIT(node_, ::faiss::hnsw_trace::OFF, level_, 1, 0);        \\
        }                                                                    \\
    } while (0)
#define TRV2_VECS(ids_, n_, level_)                                          \\
    do {                                                                     \\
        if (TRV2_ON()) {                                                     \\
            for (int trv2_i = 0; trv2_i < (int)(n_); trv2_i++)               \\
                TRV2_EMIT((ids_)[trv2_i], ::faiss::hnsw_trace::VEC, level_,  \\
                          n_, 0);                                            \\
        }                                                                    \\
    } while (0)
// ---- end tracing definitions ----
'''


def die(msg):
    print(f"ABORT: {msg}", file=sys.stderr)
    sys.exit(1)


def once(text, old, new, what):
    n = text.count(old)
    if n != 1:
        die(f"anchor '{what}' found {n} times (expected 1)")
    return text.replace(old, new)


def func_slice(text, header):
    n = text.count(header)
    if n != 1:
        die(f"function header '{header}' found {n} times (expected 1)")
    start = text.index(header)
    end = text.index("\n}\n", start) + 3
    return start, end


def patch_function(src, header, edits):
    s, e = func_slice(src, header)
    f = src[s:e]
    for old, new, what in edits:
        f = once(f, old, new, what)
    return src[:s] + f + src[e:]


def main():
    if len(sys.argv) != 2:
        die("usage: patch_faiss_v2.py <faiss_source_tree>")
    tree = sys.argv[1]
    path = os.path.join(tree, "faiss/impl/HNSW.cpp")
    hdr_path = os.path.join(tree, "faiss/impl/hnsw_trace.h")
    src = open(path).read()
    if SENTINEL in src:
        print("already patched with v2; nothing to do")
        return
    if "g_tr_on" in src:
        die("trace patch v1 is present; start from a clean tree")

    # Definitions go right after the last faiss include, before `namespace faiss {`.
    inc = "#include <faiss/impl/hnsw/MinimaxHeap.h>\n"
    src = once(src, inc, inc + DEFS, "include block")

    src = patch_function(src, "HNSWStats greedy_update_nearest_impl(", [
        ("        hnsw.neighbor_range(nearest, level, &begin, &end);\n",
         "        hnsw.neighbor_range(nearest, level, &begin, &end);\n"
         "        TRV2_EXPAND(nearest, level);\n",
         "upper expansion"),
        ("                qdis.distances_batch_4(\n",
         "                TRV2_VECS(buffered_ids, 4, level);\n"
         "                qdis.distances_batch_4(\n",
         "upper batch of 4"),
        ("            float dis = qdis(buffered_ids[icnt]);\n",
         "            TRV2_VECS(&buffered_ids[icnt], 1, level);\n"
         "            float dis = qdis(buffered_ids[icnt]);\n",
         "upper leftover"),
    ])

    s, e = func_slice(src, "int search_from_candidates_fixVT(")
    f = src[s:e]
    f = once(f, "        hnsw.neighbor_range(v0, level, &begin, &end);\n",
             "        hnsw.neighbor_range(v0, level, &begin, &end);\n"
             "        TRV2_EXPAND(v0, level);\n",
             "level-0 expansion")
    old = "ndis += evaluator.evaluate(\n"
    if f.count(old) != 2:
        die(f"expected 2 evaluator.evaluate sites, found {f.count(old)}")
    f = f.replace(old, "TRV2_VECS(saved_j, counter, level);\n"
                       "            " + old)
    src = src[:s] + f + src[e:]

    src = patch_function(src, "HNSWStats search_impl(", [
        ("    float d_nearest = qdis(nearest);\n",
         "    float d_nearest = qdis(nearest);\n"
         "    if (TRV2_ON()) {\n"
         "        TRV2_EMIT(nearest, ::faiss::hnsw_trace::VEC, hnsw.max_level, 1,\n"
         "                  ::faiss::hnsw_trace::FLAG_ENTRY);\n"
         "    }\n",
         "entry-point distance"),
    ])

    # Sanity: the hooks we expect are all present.
    for tok, n in (("TRV2_EXPAND(", 2), ("TRV2_VECS(", 4), ("FLAG_ENTRY);", 1)):
        got = src.count(tok) - DEFS.count(tok)
        if got != n:
            die(f"post-check: {tok} appears {got} times, expected {n}")

    shutil.copy(path, path + ".orig")
    with open(path, "w") as fh:
        fh.write(src)
    with open(hdr_path, "w") as fh:
        fh.write(HEADER)
    me = hashlib.sha256(open(__file__, "rb").read()).hexdigest()
    with open(os.path.join(tree, "TRACE_PATCH_V2.txt"), "w") as fh:
        fh.write(f"patch_faiss_v2.py sha256 {me}\n")
    print(f"patched OK (v2, sha256 {me[:16]}); backup at {path}.orig")


if __name__ == "__main__":
    main()
