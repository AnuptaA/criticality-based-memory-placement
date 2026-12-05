// graph_dump: dump graph structure needed for attribution and hubness:
// offsets.npy (uint64), levels.npy (int32), indegree0.npy (uint32,
// level-0 in-degree), graph.json (cum_nneighbor_per_level, max_level,
// entry_point, ntotal, layout). Links faiss-clean.
#include "common.h"
#include "faiss_info.h"

using namespace hc;

int main(int argc, char** argv) {
    fixed_mmap_threshold();  // own page-aligned mapping per index array (faiss_info.h)
    Args a(argc, argv, {"index", "out-dir"});
    std::string dir = a.req("out-dir");
    auto* h = load_hnsw(a.req("index"));
    const auto& hn = h->hnsw;
    size_t n = h->ntotal;
    std::vector<uint64_t> off(hn.offsets.begin(), hn.offsets.end());
    std::vector<int32_t> lev(hn.levels.begin(), hn.levels.end());
    std::vector<uint32_t> indeg(n, 0);
    int c0 = hn.cum_nneighbor_per_level[0], c1 = hn.cum_nneighbor_per_level[1];
    for (size_t v = 0; v < n; v++)
        for (size_t j = hn.offsets[v] + c0; j < hn.offsets[v] + c1; j++) {
            int u = hn.neighbors[j];
            if (u < 0) break;
            indeg[u]++;
        }
    write_npy(dir + "/offsets.npy", off);
    write_npy(dir + "/levels.npy", lev);
    write_npy(dir + "/indegree0.npy", indeg);
    JObj o;
    o.raw("cum_nneighbor_per_level", cum_nb_json(h)).i("max_level", hn.max_level).i("entry_point", hn.entry_point)
            .u("ntotal", n).u("neighbors_len", hn.neighbors.size()).s("index_sha256", sha256_file(a.req("index")))
            .raw("layout", layout_json(index_regions(h), getpid()));
    write_file(dir + "/graph.json", o.str() + "\n");
    printf("graph_dump: n=%zu max_level=%d entry=%d\n", n, hn.max_level, hn.entry_point);
    return 0;
}
