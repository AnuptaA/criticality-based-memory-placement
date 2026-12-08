// trace_access: per-node access traces over training queries (faiss-trace).
//
// One query per search call inside an OpenMP loop over queries; each thread
// has its own thread_local event buffer (patch v2) and its own per-node
// accumulators, merged after the loop. Per query the events are split into
// phases: steps are numbered upper-level expansions first (1..U), then
// level-0 expansions (U+1..U+n0); approach = step <= U + floor(f*n0/100),
// converge = the rest. The entry-point read (step 0) is approach.
//
// Outputs (in --out-dir): see results/README.md, "trace outputs".
#include <faiss/impl/HNSW.h>
#include <faiss/impl/hnsw_trace.h>

#include <map>

#include "common.h"
#include "faiss_info.h"

using namespace hc;
using faiss::hnsw_trace::Event;

struct Acc {
    size_t n = 0;
    int F = 0;
    std::vector<uint32_t> vec_batch, entry, nbr0, nbrU;
    std::vector<std::vector<uint32_t>> vec_app, vec_conv, nbr0_app, nbr0_conv;
    std::vector<uint64_t> hist;  // [F][2 phases][4 batch]
    std::map<std::pair<int32_t, int>, uint32_t> upper;  // (node, level) -> list reads
    void init(size_t n_, int F_) {
        n = n_;
        F = F_;
        vec_batch.assign(n * 4, 0);
        entry.assign(n, 0);
        nbr0.assign(n, 0);
        nbrU.assign(n, 0);
        for (auto* v : {&vec_app, &vec_conv, &nbr0_app, &nbr0_conv}) v->assign(F, std::vector<uint32_t>(n, 0));
        hist.assign((size_t)F * 2 * 4, 0);
    }
    void add(const Acc& o) {
        auto sum = [](std::vector<uint32_t>& a, const std::vector<uint32_t>& b) {
            for (size_t j = 0; j < a.size(); j++) a[j] += b[j];
        };
        sum(vec_batch, o.vec_batch);
        sum(entry, o.entry);
        sum(nbr0, o.nbr0);
        sum(nbrU, o.nbrU);
        for (int f = 0; f < F; f++) {
            sum(vec_app[f], o.vec_app[f]);
            sum(vec_conv[f], o.vec_conv[f]);
            sum(nbr0_app[f], o.nbr0_app[f]);
            sum(nbr0_conv[f], o.nbr0_conv[f]);
        }
        for (size_t j = 0; j < hist.size(); j++) hist[j] += o.hist[j];
        for (auto& kv : o.upper) upper[kv.first] += kv.second;
    }
};

struct QSummary {
    uint32_t upper_steps = 0, l0_steps = 0, vec = 0, vec_upper = 0, nbr = 0;
};

int main(int argc, char** argv) {
    fixed_mmap_threshold();  // own page-aligned mapping per index array (faiss_info.h)
    Args a(argc, argv, {"index", "data", "queries", "nq", "ef", "k", "threads", "out-dir", "f"});
    const std::string data = a.req("data"), dir = a.req("out-dir"), qset = a.str("queries", "learn");
    const int ef = (int)a.num("ef", 64), k = (int)a.num("k", 10), threads = (int)a.num("threads", 1);
    std::vector<int> fvals;
    for (auto& s : split(a.str("f", "10,20,30"), ',')) fvals.push_back(atoi(s.c_str()));
    const int F = (int)fvals.size();

    size_t nq, d;
    auto xq = read_vecs<float>(data + (qset == "learn" ? "/sift_learn.fvecs" : "/sift_query.fvecs"), nq, d,
                               (size_t)a.num("nq", 0));
    auto* index = load_hnsw(a.req("index"));
    const auto& hn = index->hnsw;
    if (!hn.search_bounded_queue || hn.search_method != faiss::HNSW::SM_DEFAULT)
        fatal("trace hooks cover only the bounded-queue SM_DEFAULT search path");
    const size_t n = index->ntotal;
    auto regions = index_regions(index);
    report_layout(regions);
    write_file(dir + "/layout.json", layout_json(regions, getpid()));

    auto cpus = pin_threads(threads);
    faiss::SearchParametersHNSW params;
    params.efSearch = ef;
    faiss::hnsw_stats.reset();
    faiss::set_search_stats_enabled(true);
    tr_enable(true);

    std::vector<Acc> accs(threads);
    std::vector<QSummary> qs(nq);
    std::vector<int> err(threads, 0);
    uint64_t t0 = now_ns();
#pragma omp parallel num_threads(threads)
    {
        int t = omp_get_thread_num();
        Acc& A = accs[t];
        A.init(n, F);
        std::vector<faiss::idx_t> I(k);
        std::vector<float> D(k);
#pragma omp for schedule(dynamic, 64)
        for (size_t q = 0; q < nq; q++) {
            tr_begin_query();
            index->search(1, &xq[q * d], k, D.data(), I.data(), &params);
            std::vector<Event> ev = tr_take_events();
            QSummary& s = qs[q];
            uint32_t n_off = 0;
            for (auto& e : ev) {
                if (e.kind == faiss::hnsw_trace::NBR) (e.level > 0 ? s.upper_steps : s.l0_steps)++;
                if (e.kind == faiss::hnsw_trace::OFF) n_off++;
            }
            if (n_off != s.upper_steps + s.l0_steps) err[t] = 1;
            const uint32_t U = s.upper_steps, n0 = s.l0_steps;
            std::vector<uint32_t> thr(F);
            for (int f = 0; f < F; f++) thr[f] = U + (uint32_t)((uint64_t)fvals[f] * n0 / 100);
            for (auto& e : ev) {
                const int32_t v = e.node;
                if (e.kind == faiss::hnsw_trace::VEC) {
                    s.vec++;
                    if (e.level > 0 && !(e.flags & faiss::hnsw_trace::FLAG_ENTRY)) s.vec_upper++;
                    if (e.batch < 1 || e.batch > 4) err[t] = 2;
                    A.vec_batch[(size_t)v * 4 + (e.batch - 1)]++;
                    if (e.flags & faiss::hnsw_trace::FLAG_ENTRY) A.entry[v]++;
                    for (int f = 0; f < F; f++) {
                        bool app = e.step <= thr[f];
                        (app ? A.vec_app[f] : A.vec_conv[f])[v]++;
                        A.hist[((size_t)f * 2 + (app ? 0 : 1)) * 4 + (e.batch - 1)]++;
                    }
                } else if (e.kind == faiss::hnsw_trace::NBR) {
                    s.nbr++;
                    if (e.level == 0) {
                        A.nbr0[v]++;
                        for (int f = 0; f < F; f++) (e.step <= thr[f] ? A.nbr0_app[f] : A.nbr0_conv[f])[v]++;
                    } else {
                        A.nbrU[v]++;
                        A.upper[{v, (int)e.level}]++;
                    }
                }
            }
        }
    }
    double secs = (now_ns() - t0) / 1e9;
    tr_enable(false);
    for (int t = 0; t < threads; t++)
        if (err[t]) fatal("trace consistency error " + std::to_string(err[t]) + " in thread " + std::to_string(t));
    Acc& M = accs[0];
    for (int t = 1; t < threads; t++) M.add(accs[t]);

    // ---- outputs
    write_npy(dir + "/vec_batch.npy", M.vec_batch, {n, 4});
    write_npy(dir + "/entry.npy", M.entry);
    write_npy(dir + "/nbr0.npy", M.nbr0);
    write_npy(dir + "/nbrU.npy", M.nbrU);
    for (int f = 0; f < F; f++) {
        std::string sf = "_f" + std::to_string(fvals[f]) + ".npy";
        write_npy(dir + "/vec_app" + sf, M.vec_app[f]);
        write_npy(dir + "/vec_conv" + sf, M.vec_conv[f]);
        write_npy(dir + "/nbr0_app" + sf, M.nbr0_app[f]);
        write_npy(dir + "/nbr0_conv" + sf, M.nbr0_conv[f]);
    }
    std::vector<uint64_t> off(hn.offsets.begin(), hn.offsets.end());
    write_npy(dir + "/offsets.npy", off);
    {
        std::string s = "node,level,count\n";
        for (auto& kv : M.upper)
            s += std::to_string(kv.first.first) + "," + std::to_string(kv.first.second) + "," +
                 std::to_string(kv.second) + "\n";
        write_file(dir + "/upper_lists.csv", s);
        std::string h = "f,phase,batch,count\n";
        for (int f = 0; f < F; f++)
            for (int ph = 0; ph < 2; ph++)
                for (int b = 0; b < 4; b++)
                    h += std::to_string(fvals[f]) + "," + (ph ? "converge" : "approach") + "," + std::to_string(b + 1) +
                         "," + std::to_string(M.hist[((size_t)f * 2 + ph) * 4 + b]) + "\n";
        write_file(dir + "/phase_hist.csv", h);
        FILE* pq = popen(("gzip -c > '" + dir + "/per_query.csv.gz'").c_str(), "w");
        fprintf(pq, "q,upper_steps,l0_steps,vec_reads,vec_reads_upper,nbr_reads\n");
        for (size_t q = 0; q < nq; q++)
            fprintf(pq, "%zu,%u,%u,%u,%u,%u\n", q, qs[q].upper_steps, qs[q].l0_steps, qs[q].vec, qs[q].vec_upper,
                    qs[q].nbr);
        pclose(pq);
    }
    uint64_t tv = 0, te = 0, tn = 0;
    for (size_t j = 0; j < n * 4; j++) tv += M.vec_batch[j];
    for (size_t v = 0; v < n; v++) te += M.entry[v], tn += M.nbr0[v] + M.nbrU[v];
    const auto& st = faiss::hnsw_stats;
    std::string fl = "[";
    for (int f = 0; f < F; f++) fl += (f ? ", " : "") + std::to_string(fvals[f]);
    fl += "]";
    JObj stats;
    stats.u("traced_vec_reads", tv).u("traced_entry_reads", te).u("traced_expansions", tn)
            .u("hnsw_ndis", st.ndis).u("hnsw_nhops", st.nhops).u("hnsw_n1", st.n1).u("hnsw_n2", st.n2);
    JObj man = faiss_build_info();
    man.s("git_commit", GIT_COMMIT).s("binary", self_exe()).s("index", a.req("index"))
            .s("index_sha256", sha256_file(a.req("index"))).s("query_set", qset).u("nq", nq).i("ef", ef).i("k", k)
            .i("threads", threads).raw("f_values", fl).raw("cum_nneighbor_per_level", cum_nb_json(index))
            .i("max_level", hn.max_level).i("entry_point", hn.entry_point).u("ntotal", n)
            .raw("base_mod_page", base_mod_json(regions)).raw("cpus", int_list_json(cpus))
            .s("hostname", hostname()).s("timestamp", iso_now()).f("seconds", secs)
            .s("phase_rule", "approach = upper steps + first floor(f*n0/100) level-0 expansions; entry read = step 0")
            .o("stats", stats);
    write_file(dir + "/manifest.json", man.str() + "\n");
    printf("trace_access: nq=%zu ef=%d threads=%d %.1fs  vec=%llu (entry %llu) ndis=%zu  exp=%llu nhops=%zu\n", nq, ef,
           threads, secs, (unsigned long long)tv, (unsigned long long)te, st.ndis, (unsigned long long)tn, st.nhops);
    return 0;
}
