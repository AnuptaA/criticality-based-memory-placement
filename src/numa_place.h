// Page placement of the HNSW index arrays across NUMA nodes.
//
// Definitions (docs/DESIGN.md):
//   page = 4 KB virtual page of an index array; page_index =
//   (addr >> 12) - (base >> 12). Page lists are stored as array-relative
//   byte ranges [byte_start, byte_end) and converted to this process's pages
//   at runtime, so they stay correct even if base % 4096 differs
//   between the process that made the list and the one applying it.
#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace hc {

struct Region {
    std::string name;    // codes | neighbors | offsets | levels
    uintptr_t base = 0;  // address of element 0
    size_t bytes = 0;
    size_t elem_size = 1;
    bool ranked = true;  // part of the page universe (levels: false)
};

size_t page_size();
inline size_t base_mod_page(const Region& r) { return r.base % page_size(); }
size_t n_pages(const Region& r);
// Page index (array-relative) containing byte `off` of the array.
inline size_t page_of_offset(const Region& r, uint64_t off) {
    size_t ps = page_size();
    return (size_t)((r.base + off) / ps - r.base / ps);
}

struct ByteRange {
    std::string array;
    uint64_t start = 0, end = 0;  // [start, end) relative to array element 0
};

// Pages (array-relative indices, sorted, unique) overlapping any of the ranges.
// Ranges are clipped to [0, bytes). Empty ranges are ignored.
std::vector<size_t> ranges_to_pages(const Region& r, const std::vector<ByteRange>& ranges);

struct PageList {
    std::string path;
    std::string sha256;
    std::vector<ByteRange> ranges;
    std::map<std::string, long> ref_base_mod_page;  // from <path>.manifest.json; -1 if absent
    std::string query_set;                          // from manifest; "" if absent
};
PageList read_pagelist(const std::string& path);

int numa_node_count();  // 1 when libnuma/NUMA syscalls are unavailable

struct ArrayStatus {
    size_t pages = 0;
    size_t on_node0 = 0, on_node1 = 0, on_other = 0, errors = 0;
};

struct PlaceReport {
    std::map<std::string, ArrayStatus> per_array;  // after placement, from verify
    std::vector<std::string> failures;             // "array page status" lines (first 100)
    size_t n_failed = 0;
    std::vector<std::pair<std::string, size_t>> failed_pages;  // all pages whose move failed
    size_t moved_requests = 0;
    double seconds = 0;
    bool policy_fallback = false;  // set_mempolicy(MPOL_DEFAULT) retry used
    size_t pages_requested_node0 = 0;  // pages: mode, actual pages derived from ranges
    uint64_t bytes_requested = 0;
};

// Move the given (array-relative) pages of region r to `node`.
// Appends per-page failures to rep.
void move_region_pages(const Region& r, const std::vector<size_t>& pages, int node, PlaceReport& rep);

// Expected node of every page of every region after `mode` (map region name -> per-page node).
// Decided per virtual page across all regions: a page shared by two regions (one array ending and
// the next starting in the same 4 KB page) is expected on node 0 if any region's list covers it,
// because place() moves every listed page to node 0 after moving everything to node 1.
std::map<std::string, std::vector<int>> expected_nodes(const std::vector<Region>& regions, const std::string& mode,
                                                       const PageList* pl);

// mode: "local" | "remote" | "pages:<file>". Returns false on a usage error.
// Caller must check numa_node_count() >= 2 for remote/pages.
bool place(const std::vector<Region>& regions, const std::string& mode, const PageList* pl,
           PlaceReport& rep);

// Query the node of every page of every region (move_pages with nodes=NULL).
// node_of[array][page] = node id, or negative errno.
std::map<std::string, std::vector<int>> query_nodes(const std::vector<Region>& regions);

// Expected-node check. expected(array, page) -> 0 or 1.
// Returns number of mismatching pages; fills rep.per_array.
size_t verify(const std::vector<Region>& regions, const std::string& mode, const PageList* pl,
              PlaceReport& rep, std::vector<std::string>* mismatches = nullptr);

// Check that every page overlapping each range is on node 0 (T11).
size_t verify_ranges_on_node0(const std::vector<Region>& regions, const PageList& pl,
                              std::vector<std::string>* bad = nullptr);

std::string layout_json(const std::vector<Region>& regions, long pid);
std::string base_mod_json(const std::vector<Region>& regions);
std::string report_json(const PlaceReport& rep);

}  // namespace hc
