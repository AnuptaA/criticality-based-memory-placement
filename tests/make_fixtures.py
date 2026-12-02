#!/usr/bin/env python3
"""Generate synthetic inputs with known answers for T7 (local half), T9, T10.

  make_fixtures.py OUT_DIR

OUT_DIR/tiny/      tiny trace + PEBS runs (16 nodes) with hand-computed metrics
OUT_DIR/mismatch/  same, but the PEBS run's codes base % 4096 differs (R1)
OUT_DIR/t7/        perf script text where 97% of samples hit one known page
OUT_DIR/plots/     csv/ + derived/ inputs for every figure F1..F10
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "exp"))
import analysis_lib as al  # noqa: E402

PS = 4096


def wjson(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1)


def layout(pid, bases, sizes):
    return {"pid": pid, "page_size": PS, "arrays": {
        a: {"base": bases[a], "base_mod_page": bases[a] % PS, "bytes": sizes[a],
            "elem_size": {"codes": 512, "neighbors": 4, "offsets": 8, "levels": 4}[a],
            "n_pages": al.n_pages(sizes[a], bases[a] % PS), "ranked": a != "levels"} for a in bases}}


def perf_line(pid, event, addr, weight, data_src):
    # perf 5.15 order: pid, event, addr, data_src (+decoded), weight
    dec = "|OP LOAD|LVL L3 or L3 hit|SNP None|TLB L1 or L2 hit|LCK No|BLK  N/A"
    return f"{pid:>7} {event}: {addr:>16x} {data_src:>16x} {dec}{weight:>16}"


# ---------------------------------------------------------------- tiny
N_NODES = 16
CUM = [0, 4, 6]
OFFSETS = np.array([0] + [6 + 4 * (v - 1) for v in range(1, N_NODES + 1)], dtype=np.uint64)  # node 0 has level 1
SIZES = {"codes": N_NODES * 512, "neighbors": int(OFFSETS[-1]) * 4, "offsets": (N_NODES + 1) * 8,
         "levels": N_NODES * 4}
TRACE_BASES = {"codes": 0x10000010, "neighbors": 0x20000010, "offsets": 0x30000010, "levels": 0x40000010}
PEBS_BASES = {a: b + 0x5000000 for a, b in TRACE_BASES.items()}  # different process, same base % 4096

# Expected values (hand-computed; see tests/test_analysis.py)
EXPECT = {
    ("codes", 0): {"H": 7, "C_proxy": 2.0, "M": 300, "C_hw": 75.0, "W": 4000, "n_nodes": 8,
                   "approach_share_f10": 4 / 7, "frac_l3": 0.5, "frac_remote_dram": 0.5, "B": 7 * 512},
    ("codes", 1): {"H": 2, "C_proxy": 2.0, "M": 200, "C_hw": 200 / 3, "n_nodes": 8, "B": 2 * 512},
    ("codes", 2): {"H": 0, "C_proxy": 0.0, "M": 0, "n_nodes": 0, "B": 0},
    # B: level-0 list reads node 0 x5 (3 valid) + node 3 x2 (4 valid, full); level-1 read node 0 x1 (1 valid)
    ("neighbors", 0): {"H": 8, "C_proxy": 8.0, "M": 500, "C_hw": 500.0, "n_nodes": 16,
                       "B": 4 * (5 * 3 + 2 * 4) + 4 * (1 * 1)},
    ("offsets", 0): {"H": 8, "C_proxy": 8.0, "n_nodes": 16, "B": 8 * 8},
}
# valid neighbors per (node, level) for B; node 0 has 2 levels (slots 4, 2), others 1 (slots 4)
NVALID = np.zeros((N_NODES, 2), np.uint8)
NVALID[:, 0] = 2
NVALID[0] = (3, 1)
NVALID[3, 0] = 4
# H4 on the tiny universe (5 pages): top 10% by H = 1 page = neighbors page 0
# (H=8, ties with offsets page 0 broken by array order), which has 5 remote-miss
# samples -> no zero / < 5 pages.
EXPECT_H4 = {"top10_by_H_pages": 1, "zero_samples": 0, "lt5_samples": 0}


def write_tiny(d, pebs_bases):
    tr = os.path.join(d, "trace")
    os.makedirs(tr, exist_ok=True)
    vb = np.zeros((N_NODES, 4), np.uint32)
    vb[0, 3] = 4  # node 0: 4 reads at batch 4
    vb[7, 2] = 3  # node 7: 3 reads at batch 3 (vector straddles pages 0/1 when base%4096=16)
    vb[8, 0] = 2  # node 8: 2 reads at batch 1
    np.save(os.path.join(tr, "vec_batch.npy"), vb)
    z = np.zeros(N_NODES, np.uint32)
    np.save(os.path.join(tr, "entry.npy"), z)
    nbr0 = z.copy()
    nbr0[0], nbr0[3] = 5, 2
    nbrU = z.copy()
    nbrU[0] = 1
    np.save(os.path.join(tr, "nbr0.npy"), nbr0)
    np.save(os.path.join(tr, "nbrU.npy"), nbrU)
    np.save(os.path.join(tr, "offsets.npy"), OFFSETS)
    for f in (10, 20, 30):
        va = z.copy()
        va[0] = 4
        vc = vb.sum(1).astype(np.uint32) - va
        na = z.copy()
        na[0] = 5
        np.save(os.path.join(tr, f"vec_app_f{f}.npy"), va)
        np.save(os.path.join(tr, f"vec_conv_f{f}.npy"), vc)
        np.save(os.path.join(tr, f"nbr0_app_f{f}.npy"), na)
        np.save(os.path.join(tr, f"nbr0_conv_f{f}.npy"), (nbr0 - na).astype(np.uint32))
    with open(os.path.join(tr, "upper_lists.csv"), "w") as f:
        f.write("node,level,count\n0,1,1\n")
    wjson(os.path.join(tr, "layout.json"), layout(111, TRACE_BASES, SIZES))
    write_tiny_index(d)
    wjson(os.path.join(tr, "manifest.json"), {"query_set": "learn", "nq": 10, "ef": 64, "f_values": [10, 20, 30],
                                              "cum_nneighbor_per_level": CUM, "index_sha256": "tiny"})
    # PEBS runs (pid 222): remote-miss and load-latency under remote.
    pid = 222
    lay = layout(pid, pebs_bases, SIZES)
    pb = os.path.join(d, "pebs")
    wjson(os.path.join(pb, "layout_remote.json"), lay)
    cb, nb = pebs_bases["codes"], pebs_bases["neighbors"]
    rm = []
    rm += [perf_line(pid, "mem_load_l3_miss_retired.remote_dram", cb + 0 * 512 + 64 * i, 0,
                     al.encode_data_src("remote_dram")) for i in range(3)]          # node 0, page 0
    rm += [perf_line(pid, "mem_load_l3_miss_retired.remote_dram", cb + 7 * 512 + 500, 0,
                     al.encode_data_src("remote_dram")) for _ in range(2)]         # node 7, second half -> page 1
    rm += [perf_line(pid, "mem_load_l3_miss_retired.remote_dram", nb + 8, 0,
                     al.encode_data_src("remote_dram")) for _ in range(5)]         # neighbors page 0
    rm += [perf_line(999, "mem_load_l3_miss_retired.remote_dram", cb, 0, 0)]       # other pid: ignored
    rm += [perf_line(pid, "mem_load_l3_miss_retired.remote_dram", pebs_bases["levels"] + 4, 0, 0)]  # levels
    ll = [perf_line(pid, "cpu/mem-loads,ldlat=30/P", cb + 16 * i, 100, al.encode_data_src(s))
          for i, s in enumerate(["l3", "l3", "remote_dram", "remote_dram"])]       # codes page 0, lat 400
    with open(os.path.join(pb, "remote_miss.txt"), "w") as f:
        f.write("# synthetic perf script output\n" + "\n".join(rm) + "\n")
    with open(os.path.join(pb, "ldlat_remote.txt"), "w") as f:
        f.write("\n".join(ll) + "\n")
    for name, thr in (("remote_miss", None), ("ldlat_remote", 30)):
        run = {"kind": "repeat", "manifest": {"query_set": "learn", "tag": "synthetic", "layout": "layout_remote.json",
                                              "ldlat_threshold": thr}}
        with open(os.path.join(pb, name + ".run.jsonl"), "w") as f:
            f.write(json.dumps(run) + "\n")


def write_tiny_index(d):
    """Minimal IndexHNSWFlat file (header + HNSW arrays; no storage) whose lists
    have NVALID valid entries, plus graph_dump-style offsets/levels/indegree0."""
    import struct
    levels = np.ones(N_NODES, np.int32)
    levels[0] = 2
    nb = np.full(int(OFFSETS[-1]), -1, np.int32)
    indeg = np.zeros(N_NODES, np.uint32)
    for v in range(N_NODES):
        for lvl in range(int(levels[v])):
            for k in range(int(NVALID[v, lvl])):
                u = (v + 3 * k + 1) % N_NODES
                nb[int(OFFSETS[v]) + CUM[lvl] + k] = u
                if lvl == 0:
                    indeg[u] += 1

    def vec(a, fmt):
        a = np.asarray(a)
        return struct.pack("<Q", len(a)) + a.astype(fmt).tobytes()
    blob = (b"IHNf" + struct.pack("<iqqq", 4, N_NODES, 1 << 20, 1 << 20) + b"\x01" + struct.pack("<i", 1)
            + vec(np.array([0.5, 0.5]), "<f8") + vec(CUM, "<i4") + vec(levels, "<i4") + vec(OFFSETS, "<u8")
            + vec(nb, "<i4") + struct.pack("<iiiii", 0, 1, 40, 16, 1))
    with open(os.path.join(d, "tiny.index"), "wb") as f:
        f.write(blob)
    g = os.path.join(d, "graph")
    os.makedirs(g, exist_ok=True)
    np.save(os.path.join(g, "offsets.npy"), OFFSETS)
    np.save(os.path.join(g, "levels.npy"), levels)
    np.save(os.path.join(g, "indegree0.npy"), indeg)
    np.save(os.path.join(d, "nvalid_expected.npy"), NVALID)


# ---------------------------------------------------------------- t7
def write_t7(d):
    os.makedirs(d, exist_ok=True)
    base = 0x7f0000000010
    lay = {"pid": 4242, "page_size": PS, "arrays": {"synth": {"base": base, "base_mod_page": base % PS,
                                                              "bytes": 64 << 20, "elem_size": 1,
                                                              "n_pages": al.n_pages(64 << 20, base % PS),
                                                              "ranked": True}},
           "target": {"array": "synth", "page_index": 1000}}
    wjson(os.path.join(d, "layout.json"), lay)
    tgt = base - base % PS + 1000 * PS
    lines = [perf_line(4242, "mem_load_l3_miss_retired.remote_dram", tgt + (i * 64) % PS, 0,
                       al.encode_data_src("remote_dram")) for i in range(970)]
    lines += [perf_line(4242, "mem_load_l3_miss_retired.remote_dram", base + 5 * PS + i, 0, 0) for i in range(30)]
    with open(os.path.join(d, "script.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------- plots
def write_plots(d, chase_csv):
    rng = np.random.default_rng(7)
    c = os.path.join(d, "csv")
    dv = os.path.join(d, "derived")
    os.makedirs(c, exist_ok=True)
    os.makedirs(dv, exist_ok=True)
    if os.path.exists(chase_csv):
        open(os.path.join(c, "chase.csv"), "w").write(open(chase_csv).read())
    rows = ["run_id,round,placement,ef,repeat,mean_us,p50_us,p99_us,qps,recall10,search_mode"]
    for ef, base in ((16, 87), (64, 247), (256, 860)):
        for pl, mul in (("local", 1.0), ("remote", 1.4)):
            for r in range(3):
                m = base * mul * (1 + rng.normal(0, 0.01))
                rows.append(f"x,{r},{pl},{ef},{r},{m:.2f},{m * 0.95:.2f},{m * 2:.2f},{1e6 / m:.0f},0.9675,perquery")
    open(os.path.join(c, "a2_baseline.csv"), "w").write("\n".join(rows) + "\n")
    n = 20000
    visits = rng.zipf(1.6, n).astype(float)
    np.savez_compressed(os.path.join(dv, "nodes_ef64.npz"), vec_reads=visits,
                        indegree0=(visits ** 0.3 * 10 + rng.integers(0, 10, n)).astype(np.uint32),
                        n10=rng.poisson(visits ** 0.5).astype(np.uint32))
    P = 3000
    arr = np.array(["codes"] * 2400 + ["neighbors"] * 500 + ["offsets"] * 100)
    H = rng.zipf(1.5, P).astype(float)
    cols = {"array": arr, "page_index": np.concatenate([np.arange(2400), np.arange(500), np.arange(100)]),
            "n_nodes": 8, "H": H, "C_proxy": H * rng.uniform(0.25, 1, P), "M": H * rng.uniform(0.1, 1, P) * 100,
            "W": H * rng.uniform(0.1, 1, P) * 2000, "C_hw": H * rng.uniform(0.05, 1, P) * 50,
            "B": H * np.where(arr == "codes", 512, np.where(arr == "neighbors", 4 * rng.integers(8, 33, P), 8)),
            "samples_remote_miss": rng.poisson(50, P), "samples_ldlat": rng.poisson(80, P) + 1}
    hot = H / H.max()
    l3 = np.clip(0.2 + 0.6 * hot, 0, 0.8)
    for suf, rem in (("", 1), ("_local", 0)):
        # ldlat = 30 cycles: L1/L2 hits ~0 by construction; small LFB remainder
        cols["frac_l1" + suf] = 0.0
        cols["frac_lfb" + suf] = 0.02
        cols["frac_l2" + suf] = 0.0
        cols["frac_l3" + suf] = l3
        rest = 1 - 0.02 - l3
        cols["frac_remote_dram" + suf] = rest * rem
        cols["frac_local_dram" + suf] = rest * (1 - rem)
    cols["samples_ldlat_local"] = cols["samples_ldlat"]
    for f in (10, 20, 30):
        cols[f"approach_share_f{f}"] = np.clip(f / 100 + 0.5 * hot + rng.normal(0, 0.02, P), 0, 1)
    import pandas as pd
    pdf = pd.DataFrame(cols)
    pdf.to_csv(os.path.join(c, "page_metrics_ef64.csv"), index=False)
    # other ef (Change 2): perturbed copies so F11/F12 and per-ef F4-F7 have inputs
    for ef, k in ((16, 0.6), (256, 1.3)):
        q = pdf.copy()
        for m in ("C_proxy", "M", "W", "C_hw"):
            q[m] = q[m] * rng.uniform(1 - 0.5 * k, 1, P)
        q["frac_l3"] = np.clip(q["frac_l3"] * k, 0, 0.98)
        q.to_csv(os.path.join(c, f"page_metrics_ef{ef}.csv"), index=False)
        np.savez_compressed(os.path.join(dv, f"nodes_ef{ef}.npz"), vec_reads=visits ** k)
    rows = ["round,policy,budget_pct,seed,ef,repeat,mean_us,p50_us,p99_us,recall10,pages_on_node0,pages_failed,"
            "headroom_frac"]
    eff = {"random": 0.05, "H": 0.6, "C_proxy": 0.58, "B": 0.59, "M": 0.62, "W": 0.61, "C_hw": 0.63}
    for b in (5, 10, 25):
        for pol, e in eff.items():
            for s in ((0, 1, 2) if pol == "random" else ("",)):
                for r in range(5):
                    h = min(1, e * (b / 25) ** 0.5 + (b / 100 if pol == "random" else 0)) + rng.normal(0, 0.02)
                    rows.append(f"{r},{pol},{b},{s},64,{r},300,290,600,0.9675,100,0,{h:.4f}")
    open(os.path.join(c, "e4_placement.csv"), "w").write("\n".join(rows) + "\n")
    for ef in (16, 256):
        open(os.path.join(c, f"e4_placement_ef{ef}.csv"), "w").write("\n".join(
            [rows[0]] + [r.replace(",64,", f",{ef},", 1) for r in rows[1:]]) + "\n")
    rows = ["run_id,placement,ef,threads,group,repeat,nq,cycles,instructions,unc_upi_txl_flits.all_data,mlp,"
            "latency_cycles,aol_cycles,stall_frac,remote_miss_frac,perf_mode,setup_frac"]
    for ef in (16, 64, 256):
        for pl, rem in (("local", 0), ("remote", 1)):
            for g in ("G1", "G2", "G3"):
                rows.append(f"x,{pl},{ef},1,{g},0,10000,1e9,1e9,,{3.2 - 0.2 * rem},{250 + 120 * rem},"
                            f"{80 + 60 * rem},{0.3 + 0.1 * rem},{0.9 * rem},fifo,0")
    for t in (1, 8, 16):
        for pl, rem in (("local", 0), ("remote", 1)):
            rows.append(f"x,{pl},64,{t},G4,0,10000,1e9,1e9,{(1e6 * t) * (0.1 + rem)},,,,,,fifo,0")
    open(os.path.join(c, "e1_counters.csv"), "w").write("\n".join(rows) + "\n")
    rows = ["f,phase,batch,count"]
    for f in (10, 20, 30):
        for ph, dist in (("approach", (5, 3, 2, 90)), ("converge", (15, 8, 7, 70))):
            for b, cnt in enumerate(dist, 1):
                rows.append(f"{f},{ph},{b},{cnt * 1000}")
    open(os.path.join(c, "phase_hist_ef64.csv"), "w").write("\n".join(rows) + "\n")
    for ef, sh in ((16, 1.4), (256, 0.7)):
        out = [rows[0]] + [r if ",approach," not in r else
                           ",".join(r.split(",")[:3] + [str(int(int(r.split(",")[3]) * sh))]) for r in rows[1:]]
        open(os.path.join(c, f"phase_hist_ef{ef}.csv"), "w").write("\n".join(out) + "\n")


def main():
    out = sys.argv[1]
    write_tiny(os.path.join(out, "tiny"), PEBS_BASES)
    bad = dict(PEBS_BASES)
    bad["codes"] = PEBS_BASES["codes"] + 16  # base % 4096 = 32 instead of 16
    write_tiny(os.path.join(out, "mismatch"), bad)
    write_t7(os.path.join(out, "t7"))
    write_plots(os.path.join(out, "plots"),
                os.path.join(os.path.dirname(__file__), "..", "results", "csv", "chase.csv"))
    print(f"fixtures written to {out}")


if __name__ == "__main__":
    main()
