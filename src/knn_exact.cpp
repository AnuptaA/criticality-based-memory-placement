// knn_exact: exact k nearest neighbors (L2) of the first --nq queries of a
// query set (--queries learn|query) over the base vectors (IndexFlatL2,
// multithreaded). Output int32 (nq x k) .npy. Ground truth for ef selection
// (training queries) and for evaluation recall (Zipf evaluation sequences).
#include <faiss/IndexFlat.h>

#include "common.h"
#include "faiss_info.h"

using namespace hc;

int main(int argc, char** argv) {
    Args a(argc, argv, {"data", "nq", "k", "threads", "out", "queries"});
    std::string data = a.req("data"), out = a.req("out");
    size_t nb, d, nq, d2;
    int k = (int)a.num("k", 10), threads = (int)a.num("threads", omp_get_max_threads());
    omp_set_num_threads(threads);
    auto xb = read_vecs<float>(data + "/sift_base.fvecs", nb, d);
    const std::string qset = a.str("queries", "learn");
    if (qset != "learn" && qset != "query") fatal("--queries must be learn or query", EXIT_USAGE);
    auto xq = read_vecs<float>(data + (qset == "learn" ? "/sift_learn.fvecs" : "/sift_query.fvecs"), nq, d2,
                               (size_t)a.num("nq", 100000));
    faiss::IndexFlatL2 index((int)d);
    index.add(nb, xb.data());
    std::vector<faiss::idx_t> I(nq * k);
    std::vector<float> D(nq * k);
    uint64_t t0 = now_ns();
    const size_t B = 4096;  // bounded memory for the distance tiles
    for (size_t i0 = 0; i0 < nq; i0 += B) {
        size_t m = std::min(B, nq - i0);
        index.search(m, &xq[i0 * d], k, &D[i0 * k], &I[i0 * k]);
        fprintf(stderr, "\rknn_exact: %zu/%zu", i0 + m, nq);
    }
    fprintf(stderr, "\n");
    std::vector<int32_t> I32(I.begin(), I.end());
    write_npy(out, I32, {nq, (size_t)k});
    JObj o;
    o.s("query_set", qset).u("nq", nq).i("k", k).i("threads", threads).f("seconds", (now_ns() - t0) / 1e9)
            .s("git_commit", GIT_COMMIT).s("timestamp", iso_now());
    write_file(out + ".manifest.json", o.str() + "\n");
    printf("%s\n", o.str().c_str());
    return 0;
}
