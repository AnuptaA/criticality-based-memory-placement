// search_ids: run a query set and dump result ids (int64, nq x k) for T1
// comparisons: clean vs trace build (tracing off), 1 vs N threads,
// perquery vs batched. Built twice: search_ids_clean and search_ids_trace.
#include <faiss/IndexHNSW.h>

#include "common.h"
#include "faiss_info.h"
#ifdef TRACE_BUILD
#include <faiss/impl/hnsw_trace.h>
#endif

using namespace hc;

int main(int argc, char** argv) {
    fixed_mmap_threshold();  // own page-aligned mapping per index array (faiss_info.h)
    Args a(argc, argv, {"index", "data", "ef", "k", "threads", "queries", "nq", "search-mode", "ids-out", "info-out"});
    std::string data = a.req("data"), qset = a.str("queries", "query"), mode = a.str("search-mode", "batched");
    int ef = (int)a.num("ef", 64), k = (int)a.num("k", 10), threads = (int)a.num("threads", 1);
    size_t nq, d, ng, kg;
    auto xq = read_vecs<float>(data + (qset == "query" ? "/sift_query.fvecs" : "/sift_learn.fvecs"), nq, d,
                               (size_t)a.num("nq", 0));
#ifdef TRACE_BUILD
    tr_enable(false);  // T1: the trace build with tracing off must match clean
#endif
    auto* index = load_hnsw(a.req("index"));
    omp_set_num_threads(threads);
    faiss::SearchParametersHNSW p;
    p.efSearch = ef;
    std::vector<faiss::idx_t> I(nq * k);
    std::vector<float> D(nq * k);
    if (mode == "perquery") {
        if (threads != 1) fatal("perquery requires --threads 1", EXIT_USAGE);
        for (size_t i = 0; i < nq; i++) index->search(1, &xq[i * d], k, &D[i * k], &I[i * k], &p);
    } else {
        index->search(nq, xq.data(), k, D.data(), I.data(), &p);
    }
    double recall = NAN;
    if (qset == "query") {
        auto gt = read_vecs<int32_t>(data + "/sift_groundtruth.ivecs", ng, kg);
        size_t hits = 0;
        for (size_t i = 0; i < nq; i++)
            for (int j = 0; j < k; j++)
                for (int l = 0; l < 10; l++)
                    if (I[i * k + j] == gt[i * kg + l]) hits++;
        recall = (double)hits / (nq * 10.0);
    }
    if (a.has("ids-out")) write_npy(a.str("ids-out"), I.data(), "<i8", {nq, (size_t)k}, 8);
    JObj o = faiss_build_info();
    o.f("recall10", recall).u("nq", nq).i("ef", ef).i("threads", threads).s("search_mode", mode)
            .s("query_set", qset).s("git_commit", GIT_COMMIT);
    if (a.has("info-out")) write_file(a.str("info-out"), o.str() + "\n");
    printf("%s\n", o.str().c_str());
    return 0;
}
