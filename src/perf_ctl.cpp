#include "perf_ctl.h"

#include <fcntl.h>
#include <poll.h>
#include <unistd.h>

#include <cerrno>
#include <cstring>

#include "common.h"

namespace hc {

bool PerfCtl::open(const std::string& spec) {
    if (spec.empty()) return true;
    auto parts = split(spec, ',');
    if (parts.size() != 2) {
        last_error = "--perf-ctl expects <ctl_fifo>,<ack_fifo>";
        return false;
    }
    // perf opens the ctl FIFO for reading at startup, so this does not block
    // for long; the ack FIFO is opened non-blocking and polled.
    ctl_fd = ::open(parts[0].c_str(), O_WRONLY);
    if (ctl_fd < 0) {
        last_error = "open ctl fifo " + parts[0] + ": " + strerror(errno);
        return false;
    }
    ack_fd = ::open(parts[1].c_str(), O_RDONLY | O_NONBLOCK);
    if (ack_fd < 0) {
        last_error = "open ack fifo " + parts[1] + ": " + strerror(errno);
        return false;
    }
    active = true;
    return true;
}

bool PerfCtl::send(const char* cmd) {
    if (!active) return true;
    std::string msg = std::string(cmd) + "\n";
    if (write(ctl_fd, msg.data(), msg.size()) != (ssize_t)msg.size()) {
        last_error = std::string("write ") + cmd + ": " + strerror(errno);
        return false;
    }
    // Wait for "ack\n".
    std::string got;
    uint64_t deadline = now_ns() + (uint64_t)timeout_ms * 1000000ull;
    while (got.find("ack\n") == std::string::npos) {
        int left = (int)((deadline - std::min(deadline, now_ns())) / 1000000ull);
        if (left <= 0) {
            last_error = std::string("timeout waiting for ack of ") + cmd;
            return false;
        }
        pollfd p{ack_fd, POLLIN, 0};
        int rc = poll(&p, 1, left);
        if (rc < 0 && errno == EINTR) continue;
        if (rc <= 0) continue;
        char buf[64];
        ssize_t n = read(ack_fd, buf, sizeof buf);
        if (n > 0) got.append(buf, n);
        else if (n == 0) usleep(1000);  // writer not yet connected
    }
    (cmd[0] == 'e') ? n_enable++ : n_disable++;
    return true;
}

void PerfCtl::close() {
    if (ctl_fd >= 0) ::close(ctl_fd);
    if (ack_fd >= 0) ::close(ack_fd);
    ctl_fd = ack_fd = -1;
    active = false;
}

}  // namespace hc
