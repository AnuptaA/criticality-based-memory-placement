/* pebs_synth: synthetic workload for server-only tests.
 *
 * Mode "page" (T7): allocates a 64 MB array, optionally moves it to --node,
 * writes its own layout JSON (same schema as hnsw_run's layout.json, array
 * name "synth", plus "target"), then repeatedly flushes and reloads the
 * cache lines of ONE known page so that nearly every L3-missing load in the
 * process hits that page.
 *   pebs_synth page <layout_out> <iterations> <node>
 *
 * Mode "probe" (G1 / T6): spins a known number of iterations outside the
 * perf window, `inside` iterations inside it (enable/disable via the perf
 * control FIFOs), then spins again outside. perf_probe.sh checks that the
 * counted instructions scale with `inside` only.
 *   pebs_synth probe <ctl_fifo> <ack_fifo> <outside_iters> <inside_iters>
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <numa.h>
#include <numaif.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

static void flush_line(volatile char* p) {
#if defined(__x86_64__)
    __asm__ volatile("clflush (%0)" ::"r"(p) : "memory");
    __asm__ volatile("mfence" ::: "memory");
#elif defined(__aarch64__)
    __asm__ volatile("dc civac, %0" ::"r"(p) : "memory");
    __asm__ volatile("dsb ish" ::: "memory");
#else
    (void)p;
#endif
}

static volatile uint64_t sink;

static void spin(uint64_t iters) {
    uint64_t x = 1;
    for (uint64_t i = 0; i < iters; i++) x = x * 6364136223846793005ull + 1442695040888963407ull;
    sink = x;
}

static int ctl_cmd(int ctl, int ack, const char* cmd) {
    char buf[64];
    size_t n = strlen(cmd);
    if (write(ctl, cmd, n) != (ssize_t)n) return -1;
    struct pollfd p = {ack, POLLIN, 0};
    if (poll(&p, 1, 10000) <= 0) return -1;
    ssize_t r = read(ack, buf, sizeof buf - 1);
    if (r <= 0) return -1;
    buf[r] = 0;
    return strstr(buf, "ack") ? 0 : -1;
}

int main(int argc, char** argv) {
    if (argc >= 5 && strcmp(argv[1], "page") == 0) {
        const char* layout = argv[2];
        long iters = atol(argv[3]);
        int node = atoi(argv[4]);
        size_t bytes = 64ul << 20, ps = (size_t)sysconf(_SC_PAGESIZE);
        char* a = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (a == MAP_FAILED) { perror("mmap"); return 1; }
        memset(a, 1, bytes);
        size_t target = 1000;  /* page index within the array */
        if (node >= 0 && numa_available() >= 0 && numa_max_node() >= node) {
            void* pg = a + target * ps;
            int st = -1;
            if (move_pages(0, 1, &pg, &node, &st, MPOL_MF_MOVE) != 0 || st != node)
                fprintf(stderr, "pebs_synth: move to node %d failed (status %d)\n", node, st);
        }
        FILE* f = fopen(layout, "w");
        if (!f) { perror(layout); return 1; }
        uintptr_t base = (uintptr_t)a;
        fprintf(f,
                "{\"pid\": %d, \"page_size\": %zu, \"arrays\": {\"synth\": {\"base\": %lu, \"base_mod_page\": %lu, "
                "\"bytes\": %zu, \"elem_size\": 1, \"n_pages\": %zu, \"ranked\": true}}, "
                "\"target\": {\"array\": \"synth\", \"page_index\": %zu}}\n",
                getpid(), ps, (unsigned long)base, (unsigned long)(base % ps), bytes, bytes / ps, target);
        fclose(f);
        volatile char* t = a + target * ps;
        uint64_t s = 0;
        for (long i = 0; i < iters; i++) {
            volatile char* line = t + ((i * 64) % ps);
            flush_line(line);
            s += *line;
        }
        sink = s;
        return 0;
    }
    if (argc >= 6 && strcmp(argv[1], "probe") == 0) {
        int ctl = open(argv[2], O_WRONLY), ack = open(argv[3], O_RDONLY | O_NONBLOCK);
        if (ctl < 0 || ack < 0) { perror("fifo"); return 1; }
        uint64_t outside = strtoull(argv[4], NULL, 10), inside = strtoull(argv[5], NULL, 10);
        spin(outside);
        if (ctl_cmd(ctl, ack, "enable\n")) { fprintf(stderr, "enable not acked\n"); return 2; }
        spin(inside);
        if (ctl_cmd(ctl, ack, "disable\n")) { fprintf(stderr, "disable not acked\n"); return 2; }
        spin(outside);
        return 0;
    }
    fprintf(stderr, "usage: pebs_synth page <layout> <iters> <node> | probe <ctl> <ack> <outside> <inside>\n");
    return 64;
}
