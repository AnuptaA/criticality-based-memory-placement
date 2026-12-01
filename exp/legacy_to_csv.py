#!/usr/bin/env python3
"""Convert earlier text results (old c6420 node) into CSVs:
  results/csv/chase.csv            node, latency_ns, mlp, aol_cycles, stall_frac
  results/csv/legacy_baseline.csv  placement, ef, repeat, latency_us, qps, recall10
The legacy baseline bound ALL process memory with numactl --membind and
linked libfaiss.a (probably no AVX2 kernels); it is informational only (G0)."""
import os
import re
import sys

R = os.path.join(os.path.dirname(__file__), "..", "results")


def counters(path):
    txt = open(path).read()
    lat = re.search(r"([\d.]+) ns", txt)
    c = {m.group(2): float(m.group(1).replace(",", "")) for m in re.finditer(r"^\s*([\d,]+)\s+(\S+)", txt, re.M)}
    return (float(lat.group(1)) if lat else None), c


def main():
    os.makedirs(os.path.join(R, "csv"), exist_ok=True)
    rows = []
    for node in (0, 1):
        lat, g1 = counters(os.path.join(R, f"chase_g1_node{node}.txt"))
        _, pf = counters(os.path.join(R, f"chase_perf_node{node}.txt"))
        a1 = g1["offcore_requests_outstanding.cycles_with_demand_data_rd"]
        a2 = g1["offcore_requests_outstanding.demand_data_rd"]
        a3 = g1["offcore_requests.demand_data_rd"]
        stall = pf["cycle_activity.stalls_l3_miss"] / pf["cpu_clk_unhalted.thread"]
        rows.append(f"{node},{lat},{a2 / a1:.4f},{a1 / a3:.2f},{stall:.4f}")
    with open(os.path.join(R, "csv", "chase.csv"), "w") as f:
        f.write("mem_node,latency_ns,mlp,aol_cycles,stall_frac\n" + "\n".join(rows) + "\n")
    out = ["placement,ef,repeat,latency_us,qps,recall10"]
    for pl in ("local", "remote"):
        rep = -1
        for line in open(os.path.join(R, f"hnsw_all_{pl}.txt")):
            if line.startswith("base="):
                rep += 1
            m = re.match(r"efSearch=\s*(\d+)\s+recall@10=([\d.]+)\s+QPS=(\d+)\s+latency=([\d.]+)", line)
            if m:
                out.append(f"{pl},{m.group(1)},{rep},{m.group(4)},{m.group(3)},{m.group(2)}")
    with open(os.path.join(R, "csv", "legacy_baseline.csv"), "w") as f:
        f.write("\n".join(out) + "\n")
    print("wrote results/csv/chase.csv and results/csv/legacy_baseline.csv")


if __name__ == "__main__":
    sys.exit(main())
