// T11 local half: byte-range page lists convert correctly between processes
// whose arrays have different base % 4096.
//   t11_convert            run the checks, print PASS/FAIL, exit 0/1
//   t11_convert --dump F   also write "mod offset page" lines for the Python
//                          cross-check of analysis_lib.page_of
//   t11_convert --shared-numa   (2 NUMA nodes) place and verify two arrays that
//                          share a 4 KB page; the verifier must accept it
#include <numa.h>

#include <cstdio>
#include <set>
#include <string>
#include <vector>

#include "common.h"
#include "numa_place.h"

using namespace hc;

static Region mk(size_t mod, size_t bytes) {
    Region r;
    r.name = "codes";
    r.base = 0x7f0000000000ull + mod;
    r.bytes = bytes;
    r.elem_size = 512;
    return r;
}

// Byte range of reference page p of an array whose base % ps == mod.
static ByteRange ref_page_range(size_t p, size_t mod, size_t bytes) {
    const size_t ps = page_size();
    long long s = (long long)(p * ps) - (long long)mod, e = (long long)((p + 1) * ps) - (long long)mod;
    ByteRange br;
    br.array = "codes";
    br.start = s < 0 ? 0 : (uint64_t)s;
    br.end = (uint64_t)std::min<long long>(e, (long long)bytes);
    return br;
}

// Two arrays sharing one 4 KB page: "levels" ends and "offsets" starts in the same page.
static std::vector<Region> shared_pair(uintptr_t base) {
    const size_t ps = page_size();
    Region lv, of;
    lv.name = "levels";
    lv.base = base + 3008;
    lv.bytes = 3 * ps;  // ends 3008 + 3*ps - 1 -> last page = page 3 of the block
    lv.elem_size = 4;
    lv.ranked = false;
    of.name = "offsets";
    of.base = lv.base + lv.bytes;  // starts in that same page
    of.bytes = 4 * ps;
    of.elem_size = 8;
    return {lv, of};
}

static int shared_numa() {
    const size_t ps = page_size();
    if (numa_available() < 0 || numa_num_configured_nodes() < 2) {
        printf("t11_convert --shared-numa: needs 2 NUMA nodes\n");
        return 77;
    }
    char* blk = (char*)numa_alloc_onnode(10 * ps, 0);
    for (size_t i = 0; i < 10 * ps; i += 64) blk[i] = 1;
    auto regs = shared_pair((uintptr_t)blk);
    PageList pl;
    pl.ranges = {ByteRange{"offsets", 0, 100}};  // first page of offsets = last page of levels
    PlaceReport rep;
    place(regs, "pages:x", &pl, rep);
    std::vector<std::string> mism;
    size_t bad = verify(regs, "pages:x", &pl, rep, &mism);
    numa_free(blk, 10 * ps);
    printf("t11_convert --shared-numa: %zu mismatches%s\n", bad, bad ? (" (" + mism[0] + ")").c_str() : "");
    return bad ? 1 : 0;
}

int main(int argc, char** argv) {
    if (argc == 2 && std::string(argv[1]) == "--shared-numa") return shared_numa();
    const size_t ps = page_size();
    const size_t bytes = 300 * ps + 123;
    const std::vector<size_t> mods = {0, 16, 2048, 4095};
    int fails = 0, checks = 0;
    for (size_t ma : mods) {
        Region A = mk(ma, bytes);
        for (size_t mb : mods) {
            Region B = mk(mb, bytes);
            for (size_t p = 0; p < n_pages(A); p++) {
                ByteRange br = ref_page_range(p, ma, bytes);
                if (br.end <= br.start) continue;
                // Under layout A the range is exactly page p.
                auto pa = ranges_to_pages(A, {br});
                checks++;
                if (pa.size() != 1 || pa[0] != p) {
                    fails++;
                    fprintf(stderr, "FAIL A-identity mod=%zu p=%zu\n", ma, p);
                }
                // Under layout B: covers every byte, and no returned page is disjoint.
                auto pb = ranges_to_pages(B, {br});
                std::set<size_t> sb(pb.begin(), pb.end());
                for (uint64_t off : {br.start, (br.start + br.end) / 2, br.end - 1}) {
                    checks++;
                    if (!sb.count(page_of_offset(B, off))) {
                        fails++;
                        fprintf(stderr, "FAIL cover ma=%zu mb=%zu p=%zu off=%llu\n", ma, mb, p,
                                (unsigned long long)off);
                    }
                }
                for (size_t q : pb) {
                    // page q of B spans offsets [q*ps - mb, (q+1)*ps - mb)
                    long long qs = (long long)(q * ps) - (long long)mb, qe = qs + (long long)ps;
                    checks++;
                    if (!(qs < (long long)br.end && qe > (long long)br.start)) {
                        fails++;
                        fprintf(stderr, "FAIL disjoint ma=%zu mb=%zu p=%zu q=%zu\n", ma, mb, p, q);
                    }
                }
                checks++;
                if (pb.empty() || pb.size() > 2) {
                    fails++;
                    fprintf(stderr, "FAIL count ma=%zu mb=%zu p=%zu n=%zu\n", ma, mb, p, pb.size());
                }
                if (ma == mb && (pb.size() != 1 || pb[0] != p)) {
                    fails++;
                    fprintf(stderr, "FAIL same-mod ma=%zu p=%zu\n", ma, p);
                }
            }
        }
    }
    // A 512 B vector (node v) maps to the page holding its first byte.
    Region C = mk(16, 1000000ull * 512);
    for (size_t v : {0ul, 7ul, 8ul, 123456ul, 999999ul}) {
        ByteRange br{"codes", v * 512, v * 512 + 512};
        auto pg = ranges_to_pages(C, {br});
        checks++;
        if (pg.empty() || pg[0] != page_of_offset(C, v * 512)) {
            fails++;
            fprintf(stderr, "FAIL vector v=%zu\n", v);
        }
    }
    // Shared page: expected on node 0 for both arrays when either array's list covers it.
    {
        auto regs = shared_pair(0x7f0000100000ull);
        PageList pl;
        pl.ranges = {ByteRange{"offsets", 0, 100}};
        auto e = expected_nodes(regs, "pages:x", &pl);
        const auto &lv = e["levels"], &of = e["offsets"];
        checks++;
        if (!(lv.size() == 4 && lv[0] == 1 && lv[1] == 1 && lv[2] == 1 && lv[3] == 0 && of[0] == 0 && of[1] == 1)) {
            fails++;
            fprintf(stderr, "FAIL shared page: levels %d%d%d%d offsets %d%d\n", lv[0], lv[1], lv[2], lv[3], of[0], of[1]);
        }
        auto el = expected_nodes(regs, "local", nullptr), er = expected_nodes(regs, "remote", nullptr);
        checks++;
        if (el["levels"][3] != 0 || er["levels"][3] != 1 || er["offsets"][0] != 1) {
            fails++;
            fprintf(stderr, "FAIL shared page local/remote\n");
        }
    }
    if (argc == 3 && std::string(argv[1]) == "--dump") {
        FILE* f = fopen(argv[2], "w");
        for (size_t m : mods) {
            Region R = mk(m, bytes);
            for (uint64_t off = 0; off < bytes; off += 997) fprintf(f, "%zu %llu %zu\n", m, (unsigned long long)off,
                                                                    page_of_offset(R, off));
        }
        fclose(f);
    }
    printf("t11_convert: %d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
