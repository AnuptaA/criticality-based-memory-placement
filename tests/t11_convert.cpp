// T11 local half: byte-range page lists convert correctly between processes
// whose arrays have different base % 4096.
//   t11_convert            run the checks, print PASS/FAIL, exit 0/1
//   t11_convert --dump F   also write "mod offset page" lines for the Python
//                          cross-check of analysis_lib.page_of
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

int main(int argc, char** argv) {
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
