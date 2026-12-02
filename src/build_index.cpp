// build_index: build the SIFT1M HNSW index (IndexHNSWFlat, M, efConstruction),
// write it, and record <out>.manifest.json with its sha256 and recall@10 at
// ef in {16, 64, 256} (1 thread, one query per search call). Links faiss-clean.
#include <faiss/IndexHNSW.h>
#include <faiss/index_io.h>

#include "common.h"
#include "faiss_info.h"

using namespace hc;

static double recall_at(faiss::IndexHNSW* idx, const std::vector<float>& xq, size_t nq, size_t d,
                        const std::vector<int32_t>& gt, size_t kg, int ef) {
    const int k = 10;
    faiss::SearchParametersHNSW p;
    p.efSearch = ef;
    std::vector<faiss::idx_t> I(nq * k);
    std::vector<float> D(nq * k);
    for (size_t i = 0; i < nq; i++) idx->search(1, &xq[i * d], k, &D[i * k], &I[i * k], &p);
    size_t hits = 0;
    for (size_t i = 0; i < nq; i++)
        for (int j = 0; j < k; j++)
            for (int l = 0; l < 10; l++)
                if (I[i * k + j] == gt[i * kg + l]) hits++;
    return (double)hits / (nq * 10.0);
}

int main(int argc, char** argv) {
    Args a(argc, argv, {"data", "out", "M", "efc", "threads"}, {"recall-only"});
    std::string data = a.req("data"), out = a.req("out");
    int M = (int)a.num("M", 16), efc = (int)a.num("efc", 200), threads = (int)a.num("threads", 1);
    size_t nb, d, nq, d2, ng, kg;
    faiss::IndexHNSW* index;
    double build_s = 0;
    if (a.has("recall-only")) {
        index = load_hnsw(out);
        d = index->d;
    } else {
        auto xb = read_vecs<float>(data + "/sift_base.fvecs", nb, d);
        if (nb != 1000000 || (d != 128 && d != 960)) fatal("unexpected base shape");  // SIFT1M or GIST1M (A, 2026-12-02 morning)
        omp_set_num_threads(threads);
        auto* h = new faiss::IndexHNSWFlat((int)d, M);
        h->hnsw.efConstruction = efc;
        uint64_t t0 = now_ns();
        h->add(nb, xb.data());
        build_s = (now_ns() - t0) / 1e9;
        printf("built index in %.1f s with %d thread(s)\n", build_s, threads);
        faiss::write_index(h, out.c_str());
        index = h;
    }
    auto xq = read_vecs<float>(data + "/sift_query.fvecs", nq, d2);
    auto gt = read_vecs<int32_t>(data + "/sift_groundtruth.ivecs", ng, kg);
    omp_set_num_threads(1);
    JObj rec;
    for (int ef : {16, 64, 256}) {
        double r = recall_at(index, xq, nq, d, gt, kg, ef);
        printf("ef=%d recall@10=%.4f\n", ef, r);
        rec.f(std::to_string(ef), r);
    }
    JObj man = faiss_build_info();
    man.s("index", out)
            .s("index_sha256", sha256_file(out, false))
            .i("M", M)
            .i("efConstruction", efc)
            .i("build_threads", threads)
            .f("build_s", build_s)
            .i("ntotal", index->ntotal)
            .i("max_level", index->hnsw.max_level)
            .i("entry_point", index->hnsw.entry_point)
            .raw("cum_nneighbor_per_level", cum_nb_json(index))
            .o("recall10", rec)
            .s("recall_method", "query set, 1 thread, one search(1) per query, k=10 vs groundtruth top-10")
            .s("git_commit", GIT_COMMIT)
            .s("hostname", hostname())
            .s("timestamp", iso_now());
    write_file(out + ".manifest.json", man.str() + "\n");
    printf("wrote %s.manifest.json\n", out.c_str());
    return 0;
}
