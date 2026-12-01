// vecs_info FILE...: read each .fvecs/.ivecs with hc::read_vecs (full row
// validation) and print "path rows dim". Used by T0.
#include "common.h"
int main(int argc, char** argv) {
    for (int i = 1; i < argc; i++) {
        size_t n, d;
        std::string p = argv[i];
        if (p.size() > 6 && p.substr(p.size() - 6) == ".ivecs") hc::read_vecs<int32_t>(p, n, d);
        else hc::read_vecs<float>(p, n, d);
        printf("%s %zu %zu\n", p.c_str(), n, d);
    }
    return 0;
}
