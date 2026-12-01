// perf control-FIFO protocol (perf >= 5.10): perf is started with
//   perf stat|record --delay=-1 --control fifo:<ctl>,<ack> ...
// so counters start disabled. We write "enable\n"/"disable\n" to <ctl> and
// wait for "ack\n" on <ack>. With no FIFO spec every call is a no-op.
#pragma once
#include <string>

namespace hc {

struct PerfCtl {
    int ctl_fd = -1, ack_fd = -1;
    bool active = false;
    int timeout_ms = 10000;
    int n_enable = 0, n_disable = 0;
    std::string last_error;

    // spec: "<ctl_fifo>,<ack_fifo>" or "" (inactive). Returns false on error.
    bool open(const std::string& spec);
    bool enable() { return send("enable"); }
    bool disable() { return send("disable"); }
    void close();
    ~PerfCtl() { close(); }

   private:
    bool send(const char* cmd);
};

}  // namespace hc
