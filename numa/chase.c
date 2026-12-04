/* Pointer chase: dependent loads over a 512 MB random cycle on memory node
 * argv[1], CPU on node 0. Prints ns per load. Usage: chase NODE [STEPS] [CTL,ACK]
 * With CTL,ACK (perf stat -D -1 --control fifo:CTL,ACK), counting is enabled
 * only around the timed loop: buffer setup (the index shuffle) and warm-up are
 * not counted. Same protocol as src/perf_ctl.cpp. */
#define _GNU_SOURCE
#include <numa.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <string.h>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>

static uint64_t s = 88172645463325252ULL;
static uint64_t rnd(void) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; return s; }

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

static int ctl_fd = -1, ack_fd = -1;

static void ctl_open(const char *spec) {
    char ctl[4096], *ack;
    snprintf(ctl, sizeof ctl, "%s", spec);
    ack = strchr(ctl, ',');
    if (!ack) { fprintf(stderr, "chase: FIFO spec must be CTL,ACK\n"); exit(2); }
    *ack++ = 0;
    ctl_fd = open(ctl, O_WRONLY);
    ack_fd = open(ack, O_RDONLY | O_NONBLOCK);
    if (ctl_fd < 0 || ack_fd < 0) { perror("chase: open control FIFO"); exit(2); }
}

static void ctl_send(const char *cmd) {
    if (ctl_fd < 0) return;
    char msg[16], got[256] = {0};
    size_t len = 0;
    int n = snprintf(msg, sizeof msg, "%s\n", cmd);
    if (write(ctl_fd, msg, n) != n) { perror("chase: write control FIFO"); exit(2); }
    double t_end = now() + 10.0;
    while (!strstr(got, "ack\n")) {
        if (now() > t_end) { fprintf(stderr, "chase: timeout waiting for ack of %s\n", cmd); exit(2); }
        struct pollfd p = {ack_fd, POLLIN, 0};
        if (poll(&p, 1, 100) <= 0) continue;
        ssize_t r = read(ack_fd, got + len, sizeof got - 1 - len);
        if (r > 0) { len += r; got[len] = 0; if (len > sizeof got - 8) { memmove(got, got + len - 4, 4); len = 4; got[len] = 0; } }
        else if (r == 0) usleep(1000);
    }
}

static double measure(int mem_node, size_t bytes, long steps) {
    size_t n = bytes / sizeof(void *);
    void **buf = numa_alloc_onnode(bytes, mem_node);
    size_t *idx = malloc(n * sizeof(size_t));
    for (size_t i = 0; i < n; i++) idx[i] = i;
    for (size_t i = n - 1; i > 0; i--) {
        size_t j = rnd() % (i + 1);
        size_t t = idx[i]; idx[i] = idx[j]; idx[j] = t;
    }
    for (size_t i = 0; i < n; i++) buf[idx[i]] = &buf[idx[(i + 1) % n]];

    void **p = &buf[idx[0]];
    for (long i = 0; i < steps / 10; i++) p = (void **)*p;  /* warm up */
    ctl_send("enable");
    double t0 = now();
    for (long i = 0; i < steps; i++) p = (void **)*p;
    double t1 = now();
    ctl_send("disable");
    if (p == NULL) printf("x");
    free(idx);
    numa_free(buf, bytes);
    return (t1 - t0) / steps * 1e9;
}

int main(int argc, char **argv) {
    if (numa_available() < 0) { printf("no NUMA support\n"); return 1; }
    int mem_node = argc > 1 ? atoi(argv[1]) : 0;
    numa_run_on_node(0);
    size_t bytes = 512UL << 20;
    long steps = argc > 2 ? atol(argv[2]) : 300000000;
    if (argc > 3 && argv[3][0]) ctl_open(argv[3]);
    printf("CPU node0 -> mem node%d: %.1f ns (%ld steps)\n", mem_node, measure(mem_node, bytes, steps), steps);
    return 0;
}
