// FAISS-dependent helpers: build/SIMD info for manifests, index
// loading, index-array regions, CPU pinning.
#pragma once

#include <faiss/IndexFlatCodes.h>
#include <faiss/IndexHNSW.h>
#include <faiss/index_io.h>
#include <faiss/utils/simd_levels.h>
#include <malloc.h>
#include <omp.h>
#include <sched.h>

#include <fstream>
#include <set>

#include "common.h"
#include "numa_place.h"

#ifndef FAISS_LIB_PATH
#define FAISS_LIB_PATH "unknown"
#endif
#ifndef FAISS_LIB_SHA256
#define FAISS_LIB_SHA256 "unknown"
#endif
#ifndef FAISS_FLAVOR
#define FAISS_FLAVOR "unknown"
#endif
#ifndef FAISS_OPT_LEVEL_STR
#define FAISS_OPT_LEVEL_STR "unknown"
#endif

namespace hc {

inline JObj faiss_build_info() {
    JObj o;
    o.s("faiss_build", FAISS_FLAVOR)
            .s("faiss_lib", FAISS_LIB_PATH)
            .s("faiss_lib_sha256", FAISS_LIB_SHA256)
            .s("faiss_opt_level", FAISS_OPT_LEVEL_STR)
            .s("simd_level", faiss::SIMDConfig::get_level_name())
            .s("simd_dispatched", faiss::to_string(faiss::SIMDConfig::get_dispatched_level()))
            .b("simd_dd", faiss::SIMDConfig::has_dynamic_dispatch())
            .u("simd_compiled_mask", faiss::compiled_simd_levels());
    return o;
}

// Each large index array in its own page-aligned mapping (base % 4096 = 16, glibc's chunk header).
// A fixed mmap threshold turns off glibc's dynamic adjustment, which otherwise lets large arrays
// come from the heap, next to each other: a 4 KB page shared by two arrays and a base % 4096 that
// varies from process to process. Called first in every binary that loads the index.
inline void fixed_mmap_threshold() { mallopt(M_MMAP_THRESHOLD, 128 * 1024); }

inline faiss::IndexHNSW* load_hnsw(const std::string& path) {
    fixed_mmap_threshold();  // before the index arrays are allocated
    if (!file_exists(path)) fatal("index not found: " + path);
    faiss::Index* idx = faiss::read_index(path.c_str());
    auto* h = dynamic_cast<faiss::IndexHNSW*>(idx);
    if (!h) fatal(path + " is not an IndexHNSW");
    if (!dynamic_cast<faiss::IndexFlatCodes*>(h->storage)) fatal(path + ": storage is not IndexFlatCodes");
    return h;
}

// The four index arrays. codes/neighbors/offsets form the page universe;
// levels moves with `remote` but is not ranked.
inline std::vector<Region> index_regions(faiss::IndexHNSW* h) {
    auto* flat = dynamic_cast<faiss::IndexFlatCodes*>(h->storage);
    std::vector<Region> r(4);
    r[0] = {"codes", (uintptr_t)flat->codes.data(), flat->codes.size() * sizeof(uint8_t), flat->code_size, true};
    r[1] = {"neighbors", (uintptr_t)h->hnsw.neighbors.data(),
            h->hnsw.neighbors.size() * sizeof(faiss::HNSW::storage_idx_t), sizeof(faiss::HNSW::storage_idx_t), true};
    r[2] = {"offsets", (uintptr_t)h->hnsw.offsets.data(), h->hnsw.offsets.size() * sizeof(size_t), sizeof(size_t),
            true};
    r[3] = {"levels", (uintptr_t)h->hnsw.levels.data(), h->hnsw.levels.size() * sizeof(int), sizeof(int), false};
    return r;
}

// Log base % 4096 of every array (stderr, i.e. the step log); warn when a ranked array is not
// page-aligned as expected (16).
inline void report_layout(const std::vector<Region>& regions) {
    std::string s = "layout: base % 4096";
    for (auto& r : regions) s += " " + r.name + "=" + std::to_string(base_mod_page(r));
    fprintf(stderr, "%s\n", s.c_str());
    for (auto& r : regions)
        if (r.ranked && base_mod_page(r) != 16)
            fprintf(stderr, "WARN: ranked array %s base %% 4096 = %zu (expected 16: own page-aligned mapping)\n",
                    r.name.c_str(), base_mod_page(r));
}

inline std::string cum_nb_json(faiss::IndexHNSW* h) {
    std::string s = "[";
    for (size_t j = 0; j < h->hnsw.cum_nneighbor_per_level.size(); j++)
        s += (j ? ", " : "") + std::to_string(h->hnsw.cum_nneighbor_per_level[j]);
    return s + "]";
}

// ---------------------------------------------------------------- CPUs
inline std::vector<int> parse_cpulist(const std::string& s) {
    std::vector<int> out;
    for (auto& part : split(s, ',')) {
        if (part.empty() || part == "\n") continue;
        auto dash = part.find('-');
        int a = atoi(part.c_str()), b = dash == std::string::npos ? a : atoi(part.c_str() + dash + 1);
        for (int c = a; c <= b; c++) out.push_back(c);
    }
    return out;
}

inline std::string read_line(const std::string& p) {
    std::ifstream in(p);
    std::string l;
    if (in) std::getline(in, l);
    return l;
}

// Physical cores of `node`: one CPU per core (the lowest-numbered hyperthread
// sibling), restricted to the CPUs this process may run on.
inline std::vector<int> physical_cores(int node = 0) {
    cpu_set_t allowed;
    CPU_ZERO(&allowed);
    sched_getaffinity(0, sizeof allowed, &allowed);
    std::vector<int> cpus;
    std::string nl = read_line("/sys/devices/system/node/node" + std::to_string(node) + "/cpulist");
    if (!nl.empty()) cpus = parse_cpulist(nl);
    else
        for (int c = 0; c < CPU_SETSIZE; c++)
            if (CPU_ISSET(c, &allowed)) cpus.push_back(c);
    std::vector<int> out;
    std::set<int> seen_core;
    for (int c : cpus) {
        if (!CPU_ISSET(c, &allowed)) continue;
        std::string sib = read_line("/sys/devices/system/cpu/cpu" + std::to_string(c) + "/topology/thread_siblings_list");
        int first = sib.empty() ? c : parse_cpulist(sib).front();
        if (seen_core.insert(first).second) out.push_back(first);
    }
    return out;
}

// Pin the OpenMP team (size n) to the first n physical cores of node 0, one
// thread per core, and the calling thread to the first. Returns chosen CPUs.
// With HNSW_NO_PIN=1 nothing is pinned (prep jobs whose CPU set the scheduler
// controls, e.g. traces confined to node 1); returns an empty list.
inline std::vector<int> pin_threads(int n) {
    if (const char* np = getenv("HNSW_NO_PIN"); np && np[0] == '1') {
        omp_set_num_threads(n);
        return {};
    }
    auto cores = physical_cores(0);
    // In a container the "first sibling" may be outside our affinity mask;
    // fall back to the allowed CPUs.
    if ((int)cores.size() < n) fatal("need " + std::to_string(n) + " physical cores on node 0, have " +
                                     std::to_string(cores.size()));
    std::vector<int> chosen(cores.begin(), cores.begin() + n);
    omp_set_num_threads(n);
    omp_set_dynamic(0);
    std::vector<int> ok(n, 0);
#pragma omp parallel num_threads(n)
    {
        int t = omp_get_thread_num();
        cpu_set_t m;
        CPU_ZERO(&m);
        CPU_SET(chosen[t], &m);
        ok[t] = sched_setaffinity(0, sizeof m, &m) == 0;
    }
    for (int t = 0; t < n; t++)
        if (!ok[t]) fatal("sched_setaffinity failed for cpu " + std::to_string(chosen[t]));
    return chosen;
}

inline std::string int_list_json(const std::vector<int>& v) {
    std::string s = "[";
    for (size_t j = 0; j < v.size(); j++) s += (j ? ", " : "") + std::to_string(v[j]);
    return s + "]";
}

}  // namespace hc
