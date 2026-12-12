#include "numa_place.h"

#include <numa.h>
#include <numaif.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <set>
#include <sstream>

#include "common.h"

namespace hc {

size_t page_size() {
    static size_t ps = (size_t)sysconf(_SC_PAGESIZE);
    return ps;
}

size_t n_pages(const Region& r) {
    if (r.bytes == 0) return 0;
    size_t ps = page_size();
    return (r.base + r.bytes - 1) / ps - r.base / ps + 1;
}

std::vector<size_t> ranges_to_pages(const Region& r, const std::vector<ByteRange>& ranges) {
    std::vector<size_t> out;
    for (const auto& br : ranges) {
        if (br.array != r.name) continue;
        uint64_t s = br.start, e = std::min<uint64_t>(br.end, r.bytes);
        if (e <= s) continue;
        size_t p0 = page_of_offset(r, s), p1 = page_of_offset(r, e - 1);
        for (size_t p = p0; p <= p1; p++) out.push_back(p);
    }
    std::sort(out.begin(), out.end());
    out.erase(std::unique(out.begin(), out.end()), out.end());
    return out;
}

// Parse {"a": 1, "b": 2} following `"key":` in a JSON text. Small and
// permissive; only used for our own manifests.
static std::map<std::string, long> json_int_object(const std::string& txt, const std::string& key) {
    std::map<std::string, long> out;
    auto k = txt.find("\"" + key + "\"");
    if (k == std::string::npos) return out;
    auto lb = txt.find('{', k), rb = txt.find('}', k);
    if (lb == std::string::npos || rb == std::string::npos || rb < lb) return out;
    std::string body = txt.substr(lb + 1, rb - lb - 1);
    for (auto& item : split(body, ',')) {
        auto c = item.find(':');
        if (c == std::string::npos) continue;
        std::string name = item.substr(0, c);
        name.erase(std::remove_if(name.begin(), name.end(), [](char ch) { return ch == '"' || isspace((unsigned char)ch); }),
                   name.end());
        out[name] = strtol(item.substr(c + 1).c_str(), nullptr, 10);
    }
    return out;
}

static std::string json_str_field(const std::string& txt, const std::string& key) {
    auto k = txt.find("\"" + key + "\"");
    if (k == std::string::npos) return "";
    auto q1 = txt.find('"', txt.find(':', k) + 1);
    auto q2 = txt.find('"', q1 + 1);
    if (q1 == std::string::npos || q2 == std::string::npos) return "";
    return txt.substr(q1 + 1, q2 - q1 - 1);
}

PageList read_pagelist(const std::string& path) {
    PageList pl;
    pl.path = path;
    std::ifstream in(path);
    if (!in) fatal("cannot open page list " + path, EXIT_USAGE);
    std::string line;
    size_t lineno = 0;
    while (std::getline(in, line)) {
        lineno++;
        if (line.empty() || line[0] == '#') continue;
        std::istringstream ss(line);
        ByteRange br;
        std::string a, b;
        if (!(ss >> br.array >> a >> b)) fatal(path + ":" + std::to_string(lineno) + ": malformed line", EXIT_USAGE);
        if (br.array == "array") continue;  // header
        br.start = strtoull(a.c_str(), nullptr, 10);
        br.end = strtoull(b.c_str(), nullptr, 10);
        if (br.end <= br.start) fatal(path + ":" + std::to_string(lineno) + ": empty byte range", EXIT_USAGE);
        if (br.array != "codes" && br.array != "neighbors" && br.array != "offsets")
            fatal(path + ":" + std::to_string(lineno) + ": array must be codes|neighbors|offsets", EXIT_USAGE);
        pl.ranges.push_back(br);
    }
    pl.sha256 = sha256_file(path, false);
    std::string man = path + ".manifest.json";
    if (file_exists(man)) {
        std::string txt = read_file(man);
        pl.ref_base_mod_page = json_int_object(txt, "ref_base_mod_page");
        pl.query_set = json_str_field(txt, "query_set");
    }
    return pl;
}

int numa_node_count() {
    if (numa_available() < 0) return 1;
    int n = numa_num_configured_nodes();
    return n < 1 ? 1 : n;
}

static std::vector<void*> page_addrs(const Region& r, const std::vector<size_t>& pages) {
    size_t ps = page_size();
    uintptr_t first = r.base / ps * ps;
    std::vector<void*> v(pages.size());
    for (size_t j = 0; j < pages.size(); j++) v[j] = (void*)(first + pages[j] * ps);
    return v;
}

static std::vector<size_t> all_pages(const Region& r) {
    std::vector<size_t> v(n_pages(r));
    for (size_t j = 0; j < v.size(); j++) v[j] = j;
    return v;
}

void move_region_pages(const Region& r, const std::vector<size_t>& pages, int node, PlaceReport& rep) {
    const size_t CHUNK = 16384;
    auto addrs = page_addrs(r, pages);
    std::vector<int> nodes(CHUNK, node), status(CHUNK);
    for (size_t off = 0; off < addrs.size(); off += CHUNK) {
        size_t m = std::min(CHUNK, addrs.size() - off);
        long rc = move_pages(0, m, &addrs[off], nodes.data(), status.data(), MPOL_MF_MOVE);
        if (rc < 0 && !rep.policy_fallback && (errno == EINVAL || errno == EPERM || errno == EACCES)) {
            // Memory policy may block the move: switch to the default policy and retry once.
            fprintf(stderr, "numa_place: move_pages failed (%s); retrying after set_mempolicy(MPOL_DEFAULT)\n",
                    strerror(errno));
            set_mempolicy(MPOL_DEFAULT, nullptr, 0);
            rep.policy_fallback = true;
            rc = move_pages(0, m, &addrs[off], nodes.data(), status.data(), MPOL_MF_MOVE);
        }
        rep.moved_requests += m;
        if (rc < 0) {
            int e = errno;
            for (size_t j = 0; j < m; j++) status[j] = -e;
        }
        for (size_t j = 0; j < m; j++) {
            if (status[j] != node) {
                rep.n_failed++;
                rep.failed_pages.emplace_back(r.name, pages[off + j]);
                if (rep.failures.size() < 100)
                    rep.failures.push_back(r.name + " " + std::to_string(pages[off + j]) + " " +
                                           std::to_string(status[j]));
            }
        }
    }
}

bool place(const std::vector<Region>& regions, const std::string& mode, const PageList* pl, PlaceReport& rep) {
    uint64_t t0 = now_ns();
    if (mode == "local") {
        for (auto& r : regions) move_region_pages(r, all_pages(r), 0, rep);
    } else if (mode == "remote") {
        for (auto& r : regions) move_region_pages(r, all_pages(r), 1, rep);
    } else if (mode.rfind("pages:", 0) == 0) {
        if (!pl) return false;
        for (auto& r : regions) move_region_pages(r, all_pages(r), 1, rep);
        for (auto& r : regions) {
            auto pg = ranges_to_pages(r, pl->ranges);
            rep.pages_requested_node0 += pg.size();
            if (!pg.empty()) move_region_pages(r, pg, 0, rep);
        }
        for (auto& br : pl->ranges) rep.bytes_requested += br.end - br.start;
    } else {
        return false;
    }
    rep.seconds = (now_ns() - t0) / 1e9;
    return true;
}

std::map<std::string, std::vector<int>> query_nodes(const std::vector<Region>& regions) {
    std::map<std::string, std::vector<int>> out;
    const size_t CHUNK = 16384;
    for (auto& r : regions) {
        auto addrs = page_addrs(r, all_pages(r));
        std::vector<int> st(addrs.size(), -1);
        for (size_t off = 0; off < addrs.size(); off += CHUNK) {
            size_t m = std::min(CHUNK, addrs.size() - off);
            long rc = move_pages(0, m, &addrs[off], nullptr, &st[off], 0);
            if (rc < 0) {
                int e = errno;
                for (size_t j = 0; j < m; j++) st[off + j] = -e;
            }
        }
        out[r.name] = std::move(st);
    }
    return out;
}

static std::set<std::pair<std::string, size_t>> failed_set(const PlaceReport& rep) {
    return std::set<std::pair<std::string, size_t>>(rep.failed_pages.begin(), rep.failed_pages.end());
}

std::map<std::string, std::vector<int>> expected_nodes(const std::vector<Region>& regions, const std::string& mode,
                                                       const PageList* pl) {
    const size_t ps = page_size();
    const bool pages_mode = mode.rfind("pages:", 0) == 0 && pl;
    std::set<uintptr_t> listed;  // virtual page numbers some region's list moves to node 0
    if (pages_mode)
        for (auto& r : regions)
            for (size_t p : ranges_to_pages(r, pl->ranges)) listed.insert(r.base / ps + p);
    std::map<std::string, std::vector<int>> out;
    for (auto& r : regions) {
        std::vector<int> e(n_pages(r), mode == "local" ? 0 : 1);
        if (pages_mode)
            for (size_t p = 0; p < e.size(); p++)
                if (listed.count(r.base / ps + p)) e[p] = 0;
        out[r.name] = std::move(e);
    }
    return out;
}

size_t verify(const std::vector<Region>& regions, const std::string& mode, const PageList* pl, PlaceReport& rep,
              std::vector<std::string>* mismatches) {
    auto nodes = query_nodes(regions);
    auto failed = failed_set(rep);
    auto exp_all = expected_nodes(regions, mode, pl);
    size_t bad = 0;
    for (auto& r : regions) {
        const std::vector<int>& expected = exp_all[r.name];
        ArrayStatus as;
        as.pages = expected.size();
        auto& got = nodes[r.name];
        for (size_t p = 0; p < got.size(); p++) {
            int g = got[p];
            if (g < 0) as.errors++;
            else if (g == 0) as.on_node0++;
            else if (g == 1) as.on_node1++;
            else as.on_other++;
            if (g >= 0 && g != expected[p] && !failed.count({r.name, p})) {
                bad++;
                if (mismatches && mismatches->size() < 100)
                    mismatches->push_back(r.name + " page " + std::to_string(p) + " on node " +
                                          std::to_string(g) + " expected " + std::to_string(expected[p]));
            }
        }
        rep.per_array[r.name] = as;
    }
    return bad;
}

size_t verify_ranges_on_node0(const std::vector<Region>& regions, const PageList& pl, std::vector<std::string>* bad) {
    auto nodes = query_nodes(regions);
    size_t nbad = 0;
    for (auto& r : regions) {
        auto& got = nodes[r.name];
        for (auto& br : pl.ranges) {
            if (br.array != r.name) continue;
            for (size_t p : ranges_to_pages(r, {br})) {
                if (got[p] != 0) {
                    nbad++;
                    if (bad && bad->size() < 100)
                        bad->push_back(r.name + " bytes [" + std::to_string(br.start) + "," +
                                       std::to_string(br.end) + ") page " + std::to_string(p) + " node " +
                                       std::to_string(got[p]));
                }
            }
        }
    }
    return nbad;
}

std::string layout_json(const std::vector<Region>& regions, long pid) {
    JObj arrays;
    for (auto& r : regions) {
        JObj a;
        a.u("base", r.base).u("base_mod_page", base_mod_page(r)).u("bytes", r.bytes).u("elem_size", r.elem_size)
                .u("n_pages", n_pages(r)).b("ranked", r.ranked);
        arrays.o(r.name, a);
    }
    JObj top;
    top.i("pid", pid).u("page_size", page_size()).s("hostname", hostname()).s("timestamp", iso_now()).o("arrays", arrays);
    return top.str();
}

std::string base_mod_json(const std::vector<Region>& regions) {
    JObj o;
    for (auto& r : regions) o.u(r.name, base_mod_page(r));
    return o.str();
}

std::string report_json(const PlaceReport& rep) {
    JObj arrays;
    for (auto& kv : rep.per_array) {
        JObj a;
        a.u("pages", kv.second.pages).u("on_node0", kv.second.on_node0).u("on_node1", kv.second.on_node1)
                .u("on_other", kv.second.on_other).u("query_errors", kv.second.errors);
        arrays.o(kv.first, a);
    }
    std::string fails = "[";
    for (size_t j = 0; j < rep.failures.size(); j++) fails += (j ? ", " : "") + jesc(rep.failures[j]);
    fails += "]";
    JObj o;
    o.o("arrays", arrays).u("pages_failed", rep.n_failed).raw("failures_head", fails).u("moved_requests", rep.moved_requests)
            .f("seconds", rep.seconds).b("policy_fallback", rep.policy_fallback)
            .u("pages_requested_node0", rep.pages_requested_node0).u("bytes_requested", rep.bytes_requested);
    return o.str();
}

}  // namespace hc
