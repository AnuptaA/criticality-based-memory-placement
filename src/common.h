// Shared helpers for all project binaries. Header-only, no FAISS dependency
// (FAISS-specific build info lives in faiss_info.h).
#pragma once

#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#ifndef GIT_COMMIT
#define GIT_COMMIT "unknown"
#endif

namespace hc {

[[noreturn]] inline void fatal(const std::string& msg, int code = 1) {
    fprintf(stderr, "FATAL: %s\n", msg.c_str());
    exit(code);
}

// Exit code meaning "skipped: hardware/environment not available".
constexpr int EXIT_SKIP = 77;
constexpr int EXIT_VERIFY_FAIL = 3;
constexpr int EXIT_USAGE = 2;

// ---------------------------------------------------------------- args
// Options are "--key value"; names in `flags` take no value.
struct Args {
    std::map<std::string, std::string> kv;
    std::set<std::string> present;

    Args(int argc, char** argv, const std::set<std::string>& valued,
         const std::set<std::string>& flags = {}) {
        for (int i = 1; i < argc; i++) {
            std::string a = argv[i];
            if (a.rfind("--", 0) != 0) fatal("unexpected argument " + a, EXIT_USAGE);
            std::string k = a.substr(2);
            std::string v;
            auto eq = k.find('=');
            if (eq != std::string::npos) {
                v = k.substr(eq + 1);
                k = k.substr(0, eq);
            } else if (flags.count(k)) {
                v = "1";
            } else if (valued.count(k)) {
                if (i + 1 >= argc) fatal("missing value for --" + k, EXIT_USAGE);
                v = argv[++i];
            }
            if (!valued.count(k) && !flags.count(k)) fatal("unknown option --" + k, EXIT_USAGE);
            kv[k] = v;
            present.insert(k);
        }
    }
    bool has(const std::string& k) const { return present.count(k) > 0; }
    std::string str(const std::string& k, const std::string& def = "") const {
        auto it = kv.find(k);
        return it == kv.end() ? def : it->second;
    }
    std::string req(const std::string& k) const {
        if (!has(k)) fatal("missing required option --" + k, EXIT_USAGE);
        return kv.at(k);
    }
    long num(const std::string& k, long def) const {
        if (!has(k)) return def;
        char* end = nullptr;
        long v = strtol(kv.at(k).c_str(), &end, 10);
        if (*end) fatal("--" + k + " expects an integer, got " + kv.at(k), EXIT_USAGE);
        return v;
    }
};

inline std::vector<std::string> split(const std::string& s, char sep) {
    std::vector<std::string> out;
    std::string cur;
    for (char c : s) {
        if (c == sep) {
            out.push_back(cur);
            cur.clear();
        } else {
            cur += c;
        }
    }
    out.push_back(cur);
    return out;
}

// ---------------------------------------------------------------- vecs I/O
// .fvecs/.ivecs: each row is int32 dim followed by dim 4-byte values.
// Validates the file size and every row's dimension. max_n=0 reads all.
template <typename T>
std::vector<T> read_vecs(const std::string& path, size_t& n, size_t& d, size_t max_n = 0) {
    static_assert(sizeof(T) == 4, "vecs elements are 4 bytes");
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) fatal("cannot open " + path + ": " + strerror(errno));
    int32_t dd;
    if (fread(&dd, 4, 1, f) != 1 || dd <= 0 || dd > 100000) fatal("bad header in " + path);
    d = (size_t)dd;
    fseek(f, 0, SEEK_END);
    size_t bytes = (size_t)ftell(f);
    size_t row = 4 * (d + 1);
    if (bytes % row != 0) fatal(path + ": size " + std::to_string(bytes) + " not a multiple of row size");
    size_t total = bytes / row;
    n = (max_n && max_n < total) ? max_n : total;
    fseek(f, 0, SEEK_SET);
    std::vector<T> out(n * d);
    for (size_t i = 0; i < n; i++) {
        int32_t di;
        if (fread(&di, 4, 1, f) != 1 || (size_t)di != d) fatal(path + ": bad row " + std::to_string(i));
        if (fread(&out[i * d], 4, d, f) != d) fatal(path + ": short read at row " + std::to_string(i));
    }
    fclose(f);
    return out;
}

inline size_t vecs_rows(const std::string& path, size_t& d) {
    FILE* f = fopen(path.c_str(), "rb");
    if (!f) fatal("cannot open " + path);
    int32_t dd;
    if (fread(&dd, 4, 1, f) != 1) fatal("bad header " + path);
    fseek(f, 0, SEEK_END);
    size_t bytes = (size_t)ftell(f);
    fclose(f);
    d = (size_t)dd;
    return bytes / (4 * (d + 1));
}

// ---------------------------------------------------------------- time
inline uint64_t now_ns() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec;
}

inline std::string iso_now() {
    time_t t = time(nullptr);
    char buf[64];
    strftime(buf, sizeof buf, "%Y-%m-%dT%H:%M:%SZ", gmtime(&t));
    return buf;
}

// Linear-interpolated percentile, p in [0, 100].
inline double percentile(std::vector<double> v, double p) {
    if (v.empty()) return NAN;
    std::sort(v.begin(), v.end());
    double pos = p / 100.0 * (v.size() - 1);
    size_t lo = (size_t)std::floor(pos), hi = (size_t)std::ceil(pos);
    return v[lo] + (v[hi] - v[lo]) * (pos - lo);
}

inline double mean(const std::vector<double>& v) {
    double s = 0;
    for (double x : v) s += x;
    return v.empty() ? NAN : s / v.size();
}

// ---------------------------------------------------------------- JSON
inline std::string jesc(const std::string& s) {
    std::string o = "\"";
    for (char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\t': o += "\\t"; break;
            default:
                if ((unsigned char)c < 0x20) {
                    char b[8];
                    snprintf(b, sizeof b, "\\u%04x", c);
                    o += b;
                } else {
                    o += c;
                }
        }
    }
    return o + "\"";
}

// Ordered JSON object builder.
struct JObj {
    std::vector<std::pair<std::string, std::string>> items;
    JObj& s(const std::string& k, const std::string& v) { items.emplace_back(k, jesc(v)); return *this; }
    JObj& i(const std::string& k, long long v) { items.emplace_back(k, std::to_string(v)); return *this; }
    JObj& u(const std::string& k, unsigned long long v) { items.emplace_back(k, std::to_string(v)); return *this; }
    JObj& b(const std::string& k, bool v) { items.emplace_back(k, v ? "true" : "false"); return *this; }
    JObj& f(const std::string& k, double v) {
        if (std::isnan(v) || std::isinf(v)) {
            items.emplace_back(k, "null");
        } else {
            char buf[64];
            snprintf(buf, sizeof buf, "%.10g", v);
            items.emplace_back(k, buf);
        }
        return *this;
    }
    JObj& null(const std::string& k) { items.emplace_back(k, "null"); return *this; }
    JObj& raw(const std::string& k, const std::string& json) { items.emplace_back(k, json); return *this; }
    JObj& o(const std::string& k, const JObj& v) { items.emplace_back(k, v.str()); return *this; }
    std::string str() const {
        std::string out = "{";
        for (size_t j = 0; j < items.size(); j++) {
            if (j) out += ", ";
            out += jesc(items[j].first) + ": " + items[j].second;
        }
        return out + "}";
    }
};

inline void append_line(const std::string& path, const std::string& line) {
    FILE* f = fopen(path.c_str(), "a");
    if (!f) fatal("cannot append to " + path);
    fprintf(f, "%s\n", line.c_str());
    fclose(f);
}

inline void write_file(const std::string& path, const std::string& content) {
    FILE* f = fopen(path.c_str(), "w");
    if (!f) fatal("cannot write " + path);
    fwrite(content.data(), 1, content.size(), f);
    fclose(f);
}

inline std::string read_file(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) fatal("cannot read " + path);
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

inline bool file_exists(const std::string& p) {
    struct stat st;
    return stat(p.c_str(), &st) == 0;
}

// ---------------------------------------------------------------- sha256
// Uses sha256sum(1). Caches the result next to the file, keyed on size and
// mtime, so per-run manifests do not re-hash a 650 MB index every time.
inline std::string sha256_file(const std::string& path, bool use_cache = true) {
    struct stat st;
    if (stat(path.c_str(), &st) != 0) fatal("sha256: cannot stat " + path);
    std::string key = std::to_string((long long)st.st_size) + " " + std::to_string((long long)st.st_mtime);
    std::string cache = path + ".sha256cache";
    if (use_cache && file_exists(cache)) {
        std::string c = read_file(cache);
        auto parts = split(c, '\n');
        if (parts.size() >= 2 && parts[1] == key && parts[0].size() == 64) return parts[0];
    }
    std::string cmd = "sha256sum '" + path + "'";
    FILE* p = popen(cmd.c_str(), "r");
    if (!p) fatal("popen sha256sum failed");
    char buf[128] = {0};
    if (!fgets(buf, sizeof buf, p)) fatal("sha256sum produced no output for " + path);
    pclose(p);
    std::string h(buf, 64);
    if (use_cache) {
        FILE* f = fopen(cache.c_str(), "w");
        if (f) {  // cache is optional (e.g. read-only dir)
            fprintf(f, "%s\n%s\n", h.c_str(), key.c_str());
            fclose(f);
        }
    }
    return h;
}

inline std::string hostname() {
    char b[256] = {0};
    gethostname(b, sizeof b - 1);
    return b;
}

inline std::string self_exe() {
    char b[4096] = {0};
    ssize_t n = readlink("/proc/self/exe", b, sizeof b - 1);
    return n > 0 ? std::string(b, n) : "unknown";
}

// ---------------------------------------------------------------- npy
// Minimal .npy (v1.0) writer for C-contiguous arrays.
inline void write_npy(const std::string& path, const void* data, const std::string& descr,
                      const std::vector<size_t>& shape, size_t elem_size) {
    std::string sh = "(";
    size_t count = 1;
    for (size_t j = 0; j < shape.size(); j++) {
        sh += std::to_string(shape[j]);
        sh += (shape.size() == 1 || j + 1 < shape.size()) ? "," : "";
        count *= shape[j];
    }
    sh += ")";
    std::string hdr = "{'descr': '" + descr + "', 'fortran_order': False, 'shape': " + sh + ", }";
    size_t total = 10 + hdr.size() + 1;
    hdr += std::string((64 - total % 64) % 64, ' ') + "\n";
    FILE* f = fopen(path.c_str(), "wb");
    if (!f) fatal("cannot write " + path);
    const char magic[] = "\x93NUMPY\x01\x00";
    fwrite(magic, 1, 8, f);
    uint16_t hl = (uint16_t)hdr.size();
    fwrite(&hl, 2, 1, f);
    fwrite(hdr.data(), 1, hdr.size(), f);
    if (count && fwrite(data, elem_size, count, f) != count) fatal("short write " + path);
    fclose(f);
}

template <typename T>
inline const char* npy_descr();
template <> inline const char* npy_descr<uint32_t>() { return "<u4"; }
template <> inline const char* npy_descr<int32_t>() { return "<i4"; }
template <> inline const char* npy_descr<uint64_t>() { return "<u8"; }
template <> inline const char* npy_descr<int64_t>() { return "<i8"; }
template <> inline const char* npy_descr<float>() { return "<f4"; }
template <> inline const char* npy_descr<double>() { return "<f8"; }
template <> inline const char* npy_descr<uint8_t>() { return "|u1"; }

template <typename T>
inline void write_npy(const std::string& path, const std::vector<T>& v, std::vector<size_t> shape = {}) {
    if (shape.empty()) shape = {v.size()};
    write_npy(path, v.data(), npy_descr<T>(), shape, sizeof(T));
}

}  // namespace hc
