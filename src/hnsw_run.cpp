// hnsw_run: timed HNSW search under a given index-array placement.
// Links faiss-clean only. Launch under `numactl --cpunodebind=0 --membind=0`.
//
// Exit codes: 0 ok, 77 SKIP (needs 2 NUMA nodes), 3 placement verification
// failed, 2 usage error, 1 other error.
#include <faiss/impl/HNSW.h>

#include <cstdio>
#include <string>
#include <vector>

#include "common.h"
#include "faiss_info.h"
#include "numa_place.h"
#include "perf_ctl.h"

using namespace hc;

static const char* USAGE =
        "hnsw_run --index PATH --data SIFT_DIR --ef N [--k 10] [--threads 1]\n"
        "         [--queries query|learn] [--nq N] [--repeats 1] [--warmup 1000] [--warmup-queries learn|query]\n"
        "         [--search-mode perquery|batched] [--placement local|remote|pages:FILE]\n"
        "         [--perf-ctl CTL_FIFO,ACK_FIFO] [--layout PATH] --out JSONL\n"
        "         [--per-query-out CSV.GZ] [--load-only] [--verify-ranges] [--tag STR]\n";

int main(int argc, char** argv) {
    fixed_mmap_threshold();  // own page-aligned mapping per index array (faiss_info.h)
    Args a(argc, argv,
           {"index", "data", "ef", "k", "threads", "queries", "nq", "repeats", "warmup", "search-mode", "placement",
            "perf-ctl", "layout", "out", "per-query-out", "tag", "warmup-queries"},
           {"load-only", "verify-ranges", "help"});
    if (a.has("help")) {
        printf("%s", USAGE);
        return 0;
    }
    uint64_t t_start = now_ns();
    const std::string index_path = a.req("index"), data = a.req("data"), out = a.req("out");
    const int ef = (int)a.num("ef", 64), k = (int)a.num("k", 10), threads = (int)a.num("threads", 1);
    const int repeats = (int)a.num("repeats", 1), warmup = (int)a.num("warmup", 1000);
    const std::string qset = a.str("queries", "query"), mode = a.str("search-mode", "perquery");
    const std::string placement = a.str("placement", "local");
    const bool load_only = a.has("load-only"), verify_ranges = a.has("verify-ranges");
    if (qset != "query" && qset != "learn") fatal("--queries must be query or learn", EXIT_USAGE);
    if (mode != "perquery" && mode != "batched") fatal("--search-mode must be perquery or batched", EXIT_USAGE);
    if (mode == "perquery" && threads != 1) fatal("--search-mode perquery requires --threads 1", EXIT_USAGE);
    bool is_pages = placement.rfind("pages:", 0) == 0;
    if (placement != "local" && placement != "remote" && !is_pages) fatal("bad --placement " + placement, EXIT_USAGE);
    if (verify_ranges && !is_pages) fatal("--verify-ranges requires --placement pages:FILE", EXIT_USAGE);

    // Placement prerequisites before any expensive work.
    int nodes = numa_node_count();
    if ((placement == "remote" || is_pages) && nodes < 2) {
        printf("SKIP: placement '%s' needs 2 NUMA nodes; this machine has %d\n", placement.c_str(), nodes);
        return EXIT_SKIP;
    }
    PageList pl;
    if (is_pages) {
        pl = read_pagelist(placement.substr(6));
        // T9: page lists must come from training-query artifacts only.
        bool ok = pl.query_set == "learn" || (verify_ranges && pl.query_set == "synthetic");
        if (!ok)
            fatal("page list " + pl.path + " has query_set='" + pl.query_set +
                          "' in its manifest; only 'learn' is allowed (T9)",
                  EXIT_USAGE);
    }

    // Queries (cycled if --nq exceeds the set) and ground truth.
    size_t nq_all, d, ng = 0, kg = 0;
    std::string qfile = data + (qset == "query" ? "/sift_query.fvecs" : "/sift_learn.fvecs");
    auto xq_all = read_vecs<float>(qfile, nq_all, d);
    size_t nq = a.has("nq") ? (size_t)a.num("nq", 0) : nq_all;
    std::vector<float> xq(nq * d);
    for (size_t i = 0; i < nq; i++)
        std::copy(&xq_all[(i % nq_all) * d], &xq_all[(i % nq_all) * d + d], &xq[i * d]);
    std::vector<int32_t> gt;
    if (qset == "query") gt = read_vecs<int32_t>(data + "/sift_groundtruth.ivecs", ng, kg);

    // Index, regions, layout.
    uint64_t t_load0 = now_ns();
    faiss::IndexHNSW* index = load_hnsw(index_path);
    double load_s = (now_ns() - t_load0) / 1e9;
    if ((size_t)index->d != d) fatal("query dim != index dim");
    auto regions = index_regions(index);
    report_layout(regions);
    std::string layout_path = a.str("layout", out + ".layout.json");
    write_file(layout_path, layout_json(regions, (long)getpid()));

    bool offset_match = true;
    if (is_pages) {
        for (auto& r : regions) {
            if (!r.ranked) continue;
            auto it = pl.ref_base_mod_page.find(r.name);
            long ref = it == pl.ref_base_mod_page.end() ? -1 : it->second;
            if (ref != (long)base_mod_page(r)) {
                offset_match = false;
                fprintf(stderr,
                        "WARN: %s base %% 4096 = %zu here, %ld in page list manifest; converting by byte range "
                        "(correct, but edge pages may differ from the reference)\n",
                        r.name.c_str(), base_mod_page(r), ref);
            }
        }
    }

    // Placement and verification.
    PlaceReport rep;
    std::vector<std::string> mism;
    size_t nbad = 0;
    std::string verify_status = "ok";
    if (nodes == 1) {
        // Single node (e.g. the dev container, where move_pages is also
        // blocked): `local` is trivially satisfied; nothing to move or query.
        verify_status = "single-node";
    } else {
        if (!place(regions, placement, is_pages ? &pl : nullptr, rep)) fatal("placement failed", EXIT_USAGE);
        nbad = verify(regions, placement, is_pages ? &pl : nullptr, rep, &mism);
        size_t qerr = 0;
        for (auto& kv : rep.per_array) qerr += kv.second.errors;
        if (qerr > 0) {
            fprintf(stderr, "FATAL: could not query page nodes (%zu errors)\n", qerr);
            return EXIT_VERIFY_FAIL;
        }
    }
    if (nbad > 0) {
        fprintf(stderr, "FATAL: placement verification failed: %zu pages on the wrong node\n", nbad);
        for (auto& m : mism) fprintf(stderr, "  %s\n", m.c_str());
        return EXIT_VERIFY_FAIL;
    }
    if (rep.n_failed > 0) {
        fprintf(stderr, "WARN: %zu pages failed to move (logged, excluded from verification):\n", rep.n_failed);
        for (size_t j = 0; j < rep.failures.size() && j < 10; j++) fprintf(stderr, "  %s\n", rep.failures[j].c_str());
    }
    size_t range_bad = 0;
    if (verify_ranges) {
        std::vector<std::string> bad;
        range_bad = verify_ranges_on_node0(regions, pl, &bad);
        for (auto& b : bad) fprintf(stderr, "  range not on node 0: %s\n", b.c_str());
        if (range_bad) {
            fprintf(stderr, "FATAL: %zu pages overlapping requested byte ranges are not on node 0\n", range_bad);
            return EXIT_VERIFY_FAIL;
        }
    }

    // Threads, search parameters.
    auto cpus = pin_threads(threads);
    index->hnsw.efSearch = ef;
    faiss::SearchParametersHNSW params;
    params.efSearch = ef;

    // Manifest.
    JObj man = faiss_build_info();
    man.s("git_commit", GIT_COMMIT)
            .s("binary", self_exe())
            .s("index", index_path)
            .s("index_sha256", sha256_file(index_path))
            .s("query_set", qset)
            .s("warmup_query_set", a.str("warmup-queries", qset))
            .u("nq", nq)
            .i("ef", ef)
            .i("k", k)
            .i("threads", threads)
            .s("search_mode", mode)
            .s("search_mode_semantics", mode == "perquery"
                                                ? "one index->search(1) call per query, timed individually"
                                                : "one index->search(nq) call; FAISS parallelizes over queries")
            .s("placement", placement)
            .s("pagelist", is_pages ? pl.path : "")
            .s("pagelist_sha256", is_pages ? pl.sha256 : "")
            .s("hostname", hostname())
            .s("timestamp", iso_now())
            .i("pid", getpid())
            .i("numa_nodes", nodes)
            .raw("base_mod_page", base_mod_json(regions))
            .raw("cpus", int_list_json(cpus))
            .s("layout", layout_path)
            .s("tag", a.str("tag"));
    // Load-latency sampling threshold (cycles) of an enclosing `perf record`
    // run, or null when this run is not load-latency sampled.

    // perf control FIFO (no-op when not given).
    PerfCtl perf;
    if (!perf.open(a.str("perf-ctl"))) fatal("perf-ctl: " + perf.last_error);

    std::vector<faiss::idx_t> I(nq * k);
    std::vector<float> D(nq * k);
    // Warm-up (not timed, not counted): the first `warmup` queries of the
    // --warmup-queries set (default: the timed set). Placement runs warm up on
    // training queries so evaluation queries are used only for timing.
    const std::string wset = a.str("warmup-queries", qset);
    if (wset != "query" && wset != "learn") fatal("--warmup-queries must be query or learn", EXIT_USAGE);
    size_t nw = 0;
    if (wset == qset) {
        nw = std::min<size_t>(warmup, nq);
        if (nw > 0) index->search(nw, xq.data(), k, D.data(), I.data(), &params);
    } else if (warmup > 0) {
        size_t nwq, dw;
        auto xw = read_vecs<float>(data + (wset == "query" ? "/sift_query.fvecs" : "/sift_learn.fvecs"), nwq, dw,
                                   (size_t)warmup);
        nw = nwq;
        std::vector<faiss::idx_t> Iw(nw * k);
        std::vector<float> Dw(nw * k);
        index->search(nw, xw.data(), k, Dw.data(), Iw.data(), &params);
    }
    double setup_s = (now_ns() - t_start) / 1e9;

    JObj pinfo;
    pinfo.s("status", verify_status).u("mismatches", nbad).raw("report", report_json(rep))
            .b("pagelist_offset_match", offset_match).u("range_pages_not_node0", range_bad);

    if (load_only) {
        JObj line;
        line.s("kind", "load_only").f("load_s", load_s).f("setup_s", setup_s).o("placement_info", pinfo)
                .o("manifest", man);
        append_line(out, line.str());
        return 0;
    }

    FILE* pq = nullptr;
    if (a.has("per-query-out")) {
        std::string cmd = "gzip -c > '" + a.str("per-query-out") + "'";
        pq = popen(cmd.c_str(), "w");
        if (!pq) fatal("cannot open per-query output");
        fprintf(pq, "repeat,q,latency_us\n");
    }

    for (int rpt = 0; rpt < repeats; rpt++) {
        std::vector<double> lat;
        if (!perf.enable()) fatal("perf enable: " + perf.last_error);
        uint64_t t0 = now_ns();
        if (mode == "perquery") {
            lat.resize(nq);
            for (size_t i = 0; i < nq; i++) {
                uint64_t q0 = now_ns();
                index->search(1, &xq[i * d], k, &D[i * k], &I[i * k], &params);
                lat[i] = (now_ns() - q0) / 1e3;
            }
        } else {
            index->search(nq, xq.data(), k, D.data(), I.data(), &params);
        }
        uint64_t t1 = now_ns();
        if (!perf.disable()) fatal("perf disable: " + perf.last_error);
        double timed_s = (t1 - t0) / 1e9;

        double recall = NAN;
        if (qset == "query") {
            size_t hits = 0;
            for (size_t i = 0; i < nq; i++) {
                const int32_t* g = &gt[(i % nq_all) * kg];
                for (int j = 0; j < k; j++)
                    for (int l = 0; l < 10 && l < (int)kg; l++)
                        if (I[i * k + j] == g[l]) hits++;
            }
            recall = (double)hits / (nq * 10.0);
        }
        if (pq)
            for (size_t i = 0; i < lat.size(); i++) fprintf(pq, "%d,%zu,%.3f\n", rpt, i, lat[i]);

        JObj line;
        line.s("kind", "repeat").i("repeat", rpt).u("nq", nq).f("timed_s", timed_s)
                .f("mean_us", mode == "perquery" ? mean(lat) : timed_s * 1e6 / nq)
                .f("p50_us", mode == "perquery" ? percentile(lat, 50) : NAN)
                .f("p99_us", mode == "perquery" ? percentile(lat, 99) : NAN)
                .f("qps", nq / timed_s)
                .f("recall10", recall)
                .f("load_s", load_s)
                .f("setup_s", setup_s)
                .b("perf_ctl_active", perf.active)
                .o("placement_info", pinfo)
                .o("manifest", man);
        append_line(out, line.str());
        printf("repeat %d: mean %.1f us  qps %.0f  recall@10 %.4f\n", rpt,
               mode == "perquery" ? mean(lat) : timed_s * 1e6 / nq, nq / timed_s, recall);
    }
    if (pq) pclose(pq);

    // Post-run check: placement must not have drifted during the run.
    if (nodes >= 2) {
        PlaceReport rep2;
        rep2.failed_pages = rep.failed_pages;
        size_t bad2 = verify(regions, placement, is_pages ? &pl : nullptr, rep2, nullptr);
        if (bad2) {
            fprintf(stderr, "FATAL: %zu pages moved during the run\n", bad2);
            return EXIT_VERIFY_FAIL;
        }
    }
    return 0;
}
