#!/usr/bin/env python3
"""T10 (and the Python parts of T7, T9, T11): analysis pipeline on synthetic
inputs with known answers.

  test_analysis.py FIXTURE_DIR WORK_DIR {t7|t9|t10|t11} [T11_DUMP]
Prints one PASS/FAIL line and exits 0/1.
"""
import glob
import json
import math
import os
import struct
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, EXP)
sys.path.insert(0, HERE)
import analysis_lib as al  # noqa: E402
import make_fixtures as fx  # noqa: E402

FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def close(a, b, tol=1e-9):
    return (isinstance(a, float) and math.isnan(a) and math.isnan(b)) or abs(a - b) <= tol * max(1, abs(b))


def py(*args, **kw):
    return subprocess.run([sys.executable] + list(args), capture_output=True, text=True, **kw)


def run_tiny(fix, work, name="tiny", calib=None, tor=None):
    """parse_perf on the tiny fixture's remote-miss script, then signals.py."""
    d = os.path.join(fix, name)
    pb = os.path.join(d, "pebs")
    out = os.path.join(work, name)
    os.makedirs(out, exist_ok=True)
    pre = os.path.join(out, "remote_miss")
    r = py(os.path.join(EXP, "parse_perf.py"), "--script-text", os.path.join(pb, "remote_miss.txt"),
           "--layout", os.path.join(pb, "layout_remote.json"), "--out", pre)
    check(r.returncode == 0, f"parse_perf {name} failed: {r.stderr[-300:]}")
    with open(pre + ".run.jsonl", "w") as f:
        f.write(open(os.path.join(pb, "remote_miss.run.jsonl")).read())
    sm = json.load(open(pre + ".summary.json"))
    sm.update({"period": 100, "nq": 10})          # M = N x samples / n = 10 x samples
    json.dump(sm, open(pre + ".summary.json", "w"))
    sig = os.path.join(out, "signals.csv")
    args = [os.path.join(EXP, "signals.py"), "--trace-dir", os.path.join(d, "trace"), "--out", sig, "--pebs", pre]
    if calib:
        args += ["--calib", calib]
    if tor:
        args += ["--tor", tor]
    return py(*args), sig


def synth_calib(path):
    """T_remote 200, T_local 100; only codes/neighbors/offsets local: 170/150/180 (savings 30/50/20)."""
    rows = []
    for rnd in range(3):
        for pol, t in (("remote", 200), ("local", 100), ("only_codes", 170), ("only_neighbors", 150),
                       ("only_offsets", 180), ("only_codes_remote", 130), ("only_neighbors_remote", 150),
                       ("only_offsets_remote", 120)):
            rows.append({"round": rnd, "policy": pol, "mean_us": t + 0.1 * rnd})
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def t10(fix, work):
    # (a) known-answer ranking comparisons
    arrays = np.array(["codes"] * 10)
    pages = np.arange(10)
    H = np.arange(10, 0, -1).astype(float)           # 10..1
    rev = H[::-1].copy()                              # 1..10
    check(close(al.spearman(H, rev), -1.0), "spearman reversed != -1")
    check(al.top_overlap(H, rev, arrays, pages, 0.2) == 0.0, "top-20% overlap of reversed != 0")
    check(close(al.capture(rev, H, arrays, pages, 0.2), 3 / 55), "capture(C_hw by H top 20%) != 3/55")
    sw = H.copy()
    sw[[0, 1]] = sw[[1, 0]]                           # swap the top two
    check(close(al.spearman(H, sw), 1 - 6 * 2 / (10 * 99)), "spearman with top-2 swap != 0.98788")
    check(al.top_overlap(H, sw, arrays, pages, 0.1) == 0.0, "top-10% overlap with top-2 swap != 0")
    check(al.top_overlap(H, sw, arrays, pages, 0.2) == 1.0, "top-20% overlap with top-2 swap != 1")
    # ties broken by (array, page_index)
    o = al.rank_order(np.array([1.0, 1.0, 1.0]), np.array(["offsets", "codes", "codes"]), np.array([0, 5, 2]))
    check(list(o) == [2, 1, 0], f"tie-break order {list(o)} != [2, 1, 0]")
    # page math
    check(int(al.page_of(4080, 16)) == 1 and int(al.page_of(4079, 16)) == 0, "page_of boundary")
    s, e = al.page_byte_range(7, 16, 10 ** 9)
    check((int(s), int(e)) == (28656, 32752), "page_byte_range(7, 16)")
    for src in al.SOURCES:
        check(al.classify_data_src(al.encode_data_src(src)) == src, f"data_src round trip {src}")
    # Kernel pebs_data_source encodings (arch/x86/events/intel/ds.c): default table
    # and the SKL/SKX overrides (intel_pmu_pebs_data_source_skl), which set no level bit.
    def ds(lvl, num=0, rem=0, op=0x2):
        return op | (lvl << 5) | (num << 33) | (rem << 37)
    H = al.LVL_HIT
    kernel_cases = [
        (ds(H | al.LVL_L1, 1), "l1"), (ds(H | al.LVL_L3, 3), "l3"),
        (ds(H | al.LVL_LOC_RAM, al.LVLNUM_RAM), "local_dram"),                 # 0x0a/0x0c default
        (ds(H | al.LVL_REM_RAM1, al.LVLNUM_RAM, 1), "remote_dram"),            # 0x0d default
        (ds(H | al.LVL_REM_RAM1, 3, 1), "remote_dram"),                        # 0x0b default
        (ds(H | al.LVL_REM_CCE1, 3, 1), "remote_cache"),                       # 0x08 default
        (ds(H, al.LVLNUM_RAM, 1), "remote_dram"),                              # 0x0b SKL/SKX
        (ds(H, al.LVLNUM_ANY_CACHE, 1), "remote_cache"),                       # 0x0c/0x0d SKL/SKX
        (ds(H, 4), "other"), (ds(H, al.LVLNUM_PMEM, 1), "other"),              # 0x08/0x09 SKL/SKX (L4/PMEM)
        (ds(al.LVL_MISS, 3, op=0x2), "other"),                                 # 0x00 unknown L3
        (ds(al.LVL_NA), "other"),
    ]
    for v, want in kernel_cases:
        check(al.classify_data_src(v) == want, f"data_src kernel encoding {v:#x} -> {want} (got {al.classify_data_src(v)})")

    # (b) signals on the tiny fixture vs hand-computed values
    tor_json = os.path.join(work, "tor_arrays.json")
    json.dump({"variant": "aol", "arrays": {"codes": {"aol_rem": 10, "lat_rem": 1, "mlp_rem": 2},
                                            "neighbors": {"aol_rem": 20, "lat_rem": 1, "mlp_rem": 2},
                                            "offsets": {"aol_rem": 30, "lat_rem": 1, "mlp_rem": 2}}},
              open(tor_json, "w"))
    r, sig = run_tiny(fix, work, calib=synth_calib(os.path.join(work, "calib.csv")), tor=tor_json)
    check(r.returncode == 0, f"signals tiny failed: {r.stderr[-400:]}")
    if r.returncode == 0:
        df = pd.read_csv(sig).set_index(["array", "page_index"])
        check(len(df) == 5, f"tiny universe has {len(df)} pages, expected 5")
        # samples: codes p0 3, codes p1 2, neighbors p0 5; N = 100, n = 10
        # misses/query: codes 50, neighbors 50, offsets 0 -> w = 30/50, 50/50, 0
        exp = {("codes", 0): {"H": 7, "C_proxy": 2.0, "n_nodes": 8, "M": 30, "C_cal": 18, "C_TOR": 300},
               ("codes", 1): {"H": 2, "C_proxy": 2.0, "n_nodes": 8, "M": 20, "C_cal": 12, "C_TOR": 200},
               ("codes", 2): {"H": 0, "C_proxy": 0.0, "M": 0, "C_cal": 0, "C_TOR": 0},
               ("neighbors", 0): {"H": 8, "C_proxy": 8.0, "n_nodes": 16, "M": 50, "C_cal": 50, "C_TOR": 1000},
               ("offsets", 0): {"H": 8, "C_proxy": 8.0, "n_nodes": 16, "M": 0, "C_cal": 0, "C_TOR": 0}}
        for key, e in exp.items():
            for col, v in e.items():
                got = float(df.loc[key, col])
                check(close(got, float(v), 1e-6), f"tiny {key} {col}: got {got}, expected {v}")
        man = json.load(open(sig + ".manifest.json"))
        cal = man["calibration"]
        check(close(cal["additivity_ratio"], 1.0, 1e-3) and close(cal["w"]["codes"]["w_us_per_miss"], 0.6, 1e-3),
              f"calibration {cal}")
        check(man["signals"] == ["H", "C_proxy", "M", "C_cal", "C_TOR"], f"signals {man['signals']}")
        # tie-breaking by global page index: H ties neighbors 0 and offsets 0 (8); neighbors first
        o = os.path.join(work, "pl")
        subprocess.run(["rm", "-rf", o])
        r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", sig, "--out-dir", o, "--policies", "H",
               "--budgets", "20,40")
        check(r.returncode == 0, f"make_pagelists: {r.stderr[-300:]}")
        rows = lambda n: [l.split()[0:1] + l.split()[3:4] for l in open(os.path.join(o, n))  # noqa: E731
                          if not l.startswith("#") and not l.startswith("array")]
        check(rows("H_20.txt") == [["neighbors", "0"]], f"H_20 {rows('H_20.txt')}")
        check(rows("H_40.txt") == [["neighbors", "0"], ["offsets", "0"]], f"H_40 {rows('H_40.txt')}")
        for a in ("codes", "neighbors"):
            r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", sig, "--out-dir", o, "--all-but-array", a)
            check(r.returncode == 0, "all-but-array")
        got = sorted({l.split()[0] for l in open(os.path.join(o, "only_codes_remote.txt"))
                      if not l.startswith(("#", "array"))})
        check(got == ["neighbors", "offsets"], f"only_codes_remote holds {got}")
    # (c) base % 4096 mismatch between trace and PEBS run is fatal
    r, _ = run_tiny(fix, work, "mismatch")
    check(r.returncode == 3 and "base % 4096 differs" in r.stderr, f"mismatch not fatal: rc={r.returncode}")
    # (d) PEBS period tuning: criterion = top 10% of pages by the pilot's own
    # sample count; G2 only if even those cannot reach 50 samples within the cap.
    import pebs
    # 1000-page universe; only 150 pages sampled (H-hot pages served from L3 get 0):
    # top 10% (100 pages) by pilot samples all have >= 10 -> feasible.
    pilot = np.r_[np.full(150, 10.0)]
    st_, best, b = pebs.decide(pilot, universe=1000, nq_p=20000, period_p=200, tq_p=400e-6)
    check(st_ == "ok" and best and best["est_boundary_samples"] >= 50 and best["est_seconds"] <= pebs.CAP_S,
          f"decide feasible case: {st_} {best}")
    check(b == 10.0, f"boundary page samples {b} != 10")
    # Larger pilot counts allow a larger (less intrusive) period.
    _, best_hi, _ = pebs.decide(np.full(150, 100.0), 1000, 20000, 200, 400e-6)
    check(best_hi and best_hi["period"] > best["period"], "more pilot samples should allow a larger period")
    # Fewer than 10% of pages sampled -> boundary page has 0 samples -> rerun pilot denser (not G2 yet).
    st_, best, b = pebs.decide(np.full(50, 10.0), 1000, 20000, 200, 400e-6)
    check(st_ == "sparse_pilot" and best is None and b == 0, f"sparse pilot: {st_} {best} {b}")
    # Unreachable: boundary page has 1 sample per 20k queries at N=200 and queries are slow.
    st_, best, b = pebs.decide(np.full(150, 1.0), 1000, 20000, 200, 5e-3)
    check(st_ == "unreachable" and best is None, f"unreachable case should trigger G2: {st_} {best}")
    # Rate floor: the chosen period never goes below min_period.
    _, best_f, _ = pebs.decide(np.full(150, 100.0), 1000, 20000, 200, 400e-6, min_period=330)
    check(best_f and best_f["period"] >= 330, f"decide ignored the rate floor: {best_f}")
    # verify_main: main-run check (boundary >= 50, no throttling) and one corrective run.
    base = {"period": 100, "nq": 100000, "timed_s": 40.0, "samples_pid": 2.6e6}
    st_, inf = pebs.verify_main(dict(base), np.full(150, 60.0), 1000)
    check(st_ == "ok", f"verify ok case: {st_} {inf}")
    st_, inf = pebs.verify_main(dict(base), np.full(150, 25.0), 1000)
    check(st_ == "rerun" and inf["period"] == 100 and inf["nq"] >= 100000 * 50 / 25, f"verify short: {st_} {inf}")
    st_, inf = pebs.verify_main(dict(base, throttle_events=9875), np.full(150, 60.0), 1000, max_rate=65750)
    check(st_ == "rerun" and inf["period"] >= 200 and inf["nq"] > 100000, f"verify throttled: {st_} {inf}")
    st_, inf = pebs.verify_main(dict(base, timed_s=2000.0), np.full(150, 5.0), 1000)
    check(st_ == "unreachable", f"verify infeasible -> G2: {st_} {inf}")
    # lost samples: tolerated up to 0.01% of recorded samples (c1 GIST main run: 8,231 of 139,374,370)
    gist = {"period": 200, "nq": 800000, "timed_s": 2889.457, "samples_pid": 139374370, "lost_events": 3,
            "lost_in_chunks": 8231, "throttle_events": 0, "ef": 256}
    st_, inf = pebs.verify_main(dict(gist), np.full(150, 337.0), 1000)
    check(st_ == "ok" and inf["lost_samples"] == 8231 and abs(inf["lost_frac"] - 8231 / 139374370) < 1e-12,
          f"verify lost within tolerance: {st_} {inf}")
    st_, inf = pebs.verify_main(dict(gist, lost_in_chunks=30000), np.full(150, 337.0), 1000, max_rate=100000)
    check(st_ == "rerun" and inf["period"] >= 400 and inf["est_seconds"] <= 50 * 60,
          f"lost over tolerance -> corrective run within the 50-min main-run cap: {st_} {inf}")
    st_, _ = pebs.verify_main(dict(gist, lost_in_chunks=30000), np.full(150, 337.0), 1000, cap_s=45 * 60,
                              max_rate=100000)
    check(st_ == "unreachable", "corrective run over a 45-min cap must be unreachable")
    st_, _ = pebs.verify_main(dict(gist, throttle_events=1), np.full(150, 337.0), 1000, max_rate=100000)
    check(st_ == "rerun", "any throttling still needs the corrective run")
    check(pebs.lost_total({"lost_samples": 5, "lost_in_chunks": 8231}) == 8236, "lost_total")
    # G2 report on every path, with the lost count and fraction and the sample-rate limit
    gdir = os.path.join(work, "gates")
    os.environ["GATES"], os.environ["CONFIG"] = gdir, "gist_r90"
    try:
        st_, inf = pebs.verify_main(dict(gist), np.full(150, 337.0), 1000)
        inf["status"] = st_
        pebs.gate_report(dict(gist, max_sample_rate_start=100000, max_sample_rate_end=79500,
                              planned_sample_rate=48000.0), inf)
        rep = open(os.path.join(gdir, "G2_gist_r90.md")).read()
        check("Status: **ok**" in rep and "lost samples: 8231" in rep and "0.0059%" in rep and "100000 at start, 79500 at end"
              in rep and "still above the planned sample rate" in rep, f"G2 report: {rep}")
        pebs.gate_report(dict(gist, max_sample_rate_start=100000, max_sample_rate_end=39750,
                              planned_sample_rate=48000.0), inf)
        check("below the planned sample rate" in open(os.path.join(gdir, "G2_gist_r90.md")).read(),
              "G2 report: limit lowered below the planned rate")
    finally:
        del os.environ["GATES"], os.environ["CONFIG"]
    # resume: a recorded and parsed run with the same plan is verified, not recorded again
    pre = os.path.join(work, "resume")
    al.write_json(pre + ".summary.json", dict(gist, parsed=139374370))
    open(pre + ".pages.csv", "w").write("array,page_index,samples\n")
    check(pebs.recorded(pre, 200, 800000) and not pebs.recorded(pre, 400, 800000), "recorded() resume check")
    # perf record uses the larger ring buffer
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pebs.record("remote_miss", 200, "remote", 10, os.path.join(work, "dry"), dry=True)
    check(f" -m {pebs.MMAP} " in buf.getvalue(), f"perf record -m: {buf.getvalue()}")
    check(pebs.main_plan({"nq": 100000, "period": 50}, 1e-3, 4, 50 * 60)["nq"] == 400000, "main plan 4x")
    mp = pebs.main_plan({"nq": 200000, "period": 50}, 1e-2, 4, 50 * 60)
    check(mp["capped"] and mp["nq"] == 300000, f"main plan capped at 50 min: {mp}")
    # perf 5.15.223 on the c6420 prints data_src raw hex, then decoded text WITHOUT the leading
    # "|OP LOAD|LVL ", then weight.
    import parse_perf
    real = ["  54270 cpu/mem-loads,ldlat=30/P: fffff41e859a2c74     11868100242 LFB or LFB hit|SNP None|TLB L1 or L2 "
            "hit|LCK No|BLK  N/A              68",
            "  54270 cpu/mem-loads,ldlat=30/P: fffff41e89963740     10268100142 L1 or L1 hit|SNP None|TLB L1 or L2 "
            "hit|LCK No|BLK  N/A                45"]
    got = [parse_perf.parse_line(l) for l in real]
    check([g[3] for g in got] == [68, 45] and [g[4] for g in got] == [0x11868100242, 0x10268100142]
          and [al.classify_data_src(g[4]) for g in got] == ["lfb", "l1"], f"perf 5.15.223 lines: {got}")
    # parse_perf fast path (chunked regex + numpy, worker processes) == the line-by-line reference pass
    pp_dir = os.path.join(work, "pp")
    os.makedirs(pp_dir, exist_ok=True)
    lay_p = os.path.join(pp_dir, "layout.json")
    cb, nb, ob = 0x7f0000001040, 0x7f1000000000, 0x7f2000000800
    al.write_json(lay_p, {"pid": 4242, "page_size": 4096, "arrays": {
        "codes": {"base": cb, "bytes": 3840 * 4000, "elem_size": 3840},
        "neighbors": {"base": nb, "bytes": 4096 * 50}, "offsets": {"base": ob, "bytes": 4096 * 3}}})
    rg = np.random.default_rng(7)
    dsv = ["11868100242", "10268100142", "2080000142", "4100000142", "1a00000142"]
    dec = ["LFB or LFB hit|SNP None|TLB L1 or L2 hit|LCK No|BLK  N/A", "Remote RAM (1 hop) hit|SNP Miss|TLB L1 or L2 hit|LCK No|BLK  N/A"]
    lines = []
    for i in range(30000):
        arr = rg.integers(0, 3)
        base, size = [(cb, 3840 * 4000), (nb, 4096 * 50), (ob, 4096 * 3)][arr]
        addr = base + int(rg.integers(0, size))
        pid_ = 4242 if rg.random() > 0.05 else 99
        ev = "mem_load_l3_miss_retired.remote_dram:pp" if rg.random() > 0.03 else "cpu/mem-loads,ldlat=30/P"
        w = int(rg.integers(30, 900))
        k = rg.random()
        if k < 0.85:    # perf 5.15.223 form (fast path)
            lines.append(f"  {pid_} {ev}: {addr:16x}     {dsv[i % len(dsv)]} {dec[i % 2]}              {w}")
        elif k < 0.90:  # older form: decoded block starts with '|OP LOAD'
            lines.append(f"  {pid_} {ev}: {addr:x} {w} |OP LOAD|LVL L3 or L3 hit|SNP None|TLB L1 or L2 hit|LCK No")
        elif k < 0.93:  # pid/tid
            lines.append(f"  {pid_}/{pid_} {ev}: {addr:x}     {dsv[0]} {dec[0]}   {w}")
        elif k < 0.95:  # unmapped address
            lines.append(f"  {pid_} {ev}: 7f9000000000     {dsv[1]} {dec[1]}  {w}")
        elif k < 0.96:
            lines.append("")
        elif k < 0.97:
            lines.append("# comment")
        elif k < 0.98:
            lines.append("garbage line without fields")
        else:           # no data_src block
            lines.append(f"  {pid_} {ev}: {addr:x} {w}")
    txt = os.path.join(pp_dir, "script.txt")
    open(txt, "w").write("\n".join(lines) + "\n")

    def pp_run(tag, *extra, env_=None):
        out_ = os.path.join(pp_dir, tag)
        r_ = subprocess.run([sys.executable, os.path.join(EXP, "parse_perf.py"), "--script-text", txt, "--layout", lay_p,
                             "--out", out_, "--min-parsed", "0", *extra], capture_output=True, text=True,
                            env=dict(os.environ, **(env_ or {})))
        check(r_.returncode == 0, f"parse_perf {tag}: {r_.stderr[-300:]}")
        sm = al.load_json(out_ + ".summary.json")
        return open(out_ + ".pages.csv").read(), open(out_ + ".nodes.csv").read(), sm
    ref_ = pp_run("ref", "--reference")
    for tag, extra, env_ in (("fast1", ("--jobs", "1"), None), ("fast3", ("--jobs", "3"), {"PARSE_PERF_CHUNK": "65536"})):
        got_ = pp_run(tag, *extra, env_=env_)
        check(got_[0] == ref_[0], f"parse_perf {tag}: pages.csv differs from the reference")
        check(got_[1] == ref_[1], f"parse_perf {tag}: nodes.csv differs from the reference")
        for k in ("lines", "parsed", "samples_pid", "samples_mapped", "per_array", "events", "other_event_skipped"):
            check(got_[2][k] == ref_[2][k], f"parse_perf {tag}: summary {k} {got_[2][k]} != {ref_[2][k]}")
    got_ = pp_run("event", "--jobs", "2", "--event", "remote_dram", env_={"PARSE_PERF_CHUNK": "100000"})
    ref_e = pp_run("event_ref", "--reference", "--event", "remote_dram")
    check(got_[0] == ref_e[0] and got_[2]["other_event_skipped"] == ref_e[2]["other_event_skipped"] > 0,
          "parse_perf --event: fast != reference")
    # perf_stats parses perf report --stats
    fk = os.path.join(work, "perfstats")
    with open(fk, "w") as f:
        f.write("#!/bin/sh\necho '            LOST events:          2  ( 0.0%)'\n"
                "echo '        THROTTLE events:       9875  ( 0.4%)'\necho '          SAMPLE events:    2599314  (99.2%)'\n")
    os.chmod(fk, 0o755)
    ps_ = pebs.perf_stats(fk, "x")
    check(ps_["throttle_events"] == 9875 and ps_["lost_events"] == 2, f"perf_stats: {ps_}")
    # (e) perf stat CSV parsing and derived counters
    import perf_run
    p = os.path.join(work, "perf.csv")
    with open(p, "w") as f:
        f.write("# started\n1000,,cycles,1,100.00,,\n800,,instructions,1,100.00,,\n"
                f"400,,{perf_run.A1},1,100.00,,\n1200,,{perf_run.A2},1,100.00,,\n10,,{perf_run.A3},1,100.00,,\n"
                "<not counted>,,mem_load_l3_miss_retired.local_dram,0,0.00,,\n")
    v = perf_run.parse_perf_csv(p)
    d = perf_run.derive(v)
    check(close(d["mlp"], 3.0) and close(d["latency_cycles"], 120.0) and close(d["aol_cycles"], 40.0),
          f"derived counters {d}")
    check(math.isnan(v["mem_load_l3_miss_retired.local_dram"]), "<not counted> should parse as NaN")

    # (f) analysis functions on synthetic inputs
    import analysis as an
    runs = []
    for rnd, (h, m) in enumerate(((180, 160), (170, 160))):
        for pol, b, t in (("local", None, 100), ("remote", None, 200), ("H", 1, h), ("M", 1, m)):
            runs.append({"round": rnd, "policy": pol, "budget_pct": b, "mean_us": t, "p50_us": t, "p99_us": t})
    lat, hd, cv = an.headroom_stats(pd.DataFrame(runs))
    hdi = hd.set_index("policy")
    check(close(hdi.loc["H", "headroom"], 0.25) and close(hdi.loc["H", "headroom_se"], 0.05), f"headroom H {hdi}")
    check(close(hdi.loc["M", "headroom"], 0.4) and close(hdi.loc["M", "diff_vs_H"], 0.15), "headroom M / diff vs H")
    check(close(hdi.loc["H", "slowdown"], 0.75) and cv["local"] == 0.0, "slowdown / CV")
    df = pd.DataFrame({"array": ["codes"] * 4, "page_index": range(4), "H": [4.0, 3, 2, 1],
                       "M": [1.0, 2, 3, 4], "C_cal": [1.0, 2, 3, 4]})
    cs = an.captured_share(df, ["H", "M"], ("C_cal",), [0.25, 0.5])
    g = cs.set_index(["policy", "budget_pct"]).captured
    check(close(g[("H", 25.0)], 0.1) and close(g[("M", 50.0)], 0.7), f"captured share {cs}")
    k, c0, r2 = an.linear_fit([0, 1, 2], [1, 3, 5])
    check(close(k, 2) and close(c0, 1) and close(r2, 1), "linear fit")
    big = pd.DataFrame({"array": ["codes"] * 1000, "page_index": range(1000), "H": np.arange(1000, 0, -1.0),
                        "M": np.r_[np.zeros(10), np.ones(990)]})
    mpa = an.misses_per_access(big, 1.0, {"codes": 2.0, "neighbors": 1, "offsets": 1}).set_index("bucket")
    check(mpa.loc["top 0.1%", "pages"] == 1 and mpa.loc["top 1%", "pages"] == 9 and mpa.loc["rest", "pages"] == 900,
          f"H buckets {mpa.pages.to_dict()}")
    check(mpa.loc["top 1%", "misses_per_access"] == 0 and mpa.loc["rest", "value_per_access_us"] > 0, "value per access")
    ra = an.rank_agreement(df, ["H", "M"])
    check(close(ra.spearman[0], -1.0) and close(ra.jaccard_top10[0], 0.0), f"rank agreement {ra}")
    r_, sb = an.split_half(np.full(500, 0) + np.arange(500) * 4)
    check(r_ > 0.9 and sb > r_, f"split-half {r_} {sb}")
    # ranking noise: halves are the split-half halves; marginal-page samples; split-half top-k Jaccard
    s5 = np.arange(500) * 4
    a5 = np.random.default_rng(0).binomial(s5, 0.5)
    check(close(r_, al.spearman(a5, s5 - a5)), "split_half uses the same halves as before (seed 0)")
    ha, hb = an.halves(s5)
    check(np.array_equal(ha, a5) and np.array_equal(ha + hb, s5), "halves() = split_half draws")
    arrs = np.array(["codes"] * 600 + ["neighbors"] * 300 + ["offsets"] * 100)
    smp = np.full(1000, 10)
    smp[[0, 5, 650, 700, 950, 960, 990, 30, 40, 50]] = 10000
    wv = pd.Series(arrs).map({"codes": 1.0, "neighbors": 2.0, "offsets": 3.0}).to_numpy()
    nd = pd.DataFrame({"array": arrs, "page_index": np.r_[np.arange(600), np.arange(300), np.arange(100)],
                       "samples": smp, "M": smp / 3000.0})
    nd["C_cal"] = nd.M * wv
    rn = an.ranking_noise(nd).set_index(["signal", "budget_pct"])
    check(list(rn.columns[:3]) == ["k", "topk_samples_median", "kth_samples"] and len(rn) == 6, f"ranking_noise cols {rn}")
    for sgl in ("C_cal", "M"):
        r1, r5 = rn.loc[(sgl, 1)], rn.loc[(sgl, 5)]
        check(r1.k == 10 and r1.marginal_pages == 1 and r1.kth_samples == 10000 and r1.marginal_samples_min == 10000,
              f"ranking_noise 1% marginal {sgl}: {r1.to_dict()}")
        check(close(r1.split_half_jaccard, 1.0), f"separated top-1% must be split-half stable: {r1.split_half_jaccard}")
        check(r5.k == 50 and r5.marginal_pages == 5 and r5.kth_samples == 10 and r5.marginal_samples_median == 10,
              f"ranking_noise 5% marginal {sgl}: {r5.to_dict()}")
        check(r5.split_half_jaccard < 0.5, f"top-5% beyond the separated pages must be noisy: {r5.split_half_jaccard}")
    bad = nd.assign(M=nd.M + np.linspace(0, 1, 1000))
    try:
        an.ranking_noise(bad, ["M"])
        check(False, "ranking_noise must refuse a signal that is not a multiple of the samples")
    except al.AnalysisError:
        pass
    import pooled as po
    import collect_runs as cr
    s1, s2 = np.array([4.0, 0.0, 2.0]), np.array([2.0, 6.0, 0.0])
    check(np.allclose(po.pool_m([s1], [100], [200]), 100 * s1 / 200), "pool_m on one campaign must equal M")
    check(np.allclose(po.pool_m([s1, s2], [100, 50], [200, 200]), (s1 + s2) / (2 + 4)), "pool_m over two periods")
    pa, pp = np.array(["codes"] * 100), np.arange(100)
    v = np.arange(100, 0, -1).astype(float)
    check(po.topk_jaccard(v, v, pa, pp, 0.10) == (10, 1.0), "topk_jaccard identical rankings")
    check(close(po.topk_jaccard(v, v[::-1], pa, pp, 0.10)[1], 0.0), "topk_jaccard disjoint top-k")
    for f, pol in (("r3_M_pool_5_ef32.jsonl", "M_pool"), ("r3_C_cal_pool_10_ef32.jsonl", "C_cal_pool"),
                   ("r3_C_cal_10_ef32.jsonl", "C_cal"), ("r3_M_1_ef32.jsonl", "M"),
                   ("r3_C_core_5_ef32.jsonl", "C_core")):
        m = cr.E4_RE.match(f)
        check(m is not None and m["policy"] == pol, f"collect_runs name {f} -> {m and m['policy']}")
    cnt = []
    for lab, cyc, st, a1, a2, a3 in (("local", 1000, 200, 100, 300, 10), ("remote", 1500, 700, 100, 500, 10)):
        cnt.append({"run_id": f"x_r0_{lab}_CORE_A", "group": "CORE_A", "nq": 10, "cycles": cyc,
                    "cycle_activity.stalls_l3_miss": st, "mem_load_l3_miss_retired.remote_dram": 5,
                    "mem_load_l3_miss_retired.local_dram": 1})
        cnt.append({"run_id": f"x_r0_{lab}_CORE_B", "group": "CORE_B", "nq": 10, "cycles": cyc,
                    an.A1: a1, an.A2: a2, an.A3: a3})
    ct = an.counter_table(pd.DataFrame(cnt)).set_index("placement")
    check(close(ct.loc["remote/local", "nonstall_cycles_per_query"], 1.0) and close(ct.loc["remote", "mlp"], 5.0)
          and close(ct.loc["remote/local", "stall_cycles_per_query"], 3.5), f"counter table {ct}")
    import core as co
    check(co.item_of("pages:/x/calib/only_codes_remote.txt") == "only_codes_remote" and co.item_of("local") == "local"
          and co.item_of("pages:/x/calib/only_offsets.txt") == "only_offsets", "core item_of")
    # A1 per query: remote 100, local 40, only-a-local codes 50 / neighbors 90 / offsets 100,
    # only-a-remote codes 85 / neighbors 48 / offsets 47; misses codes 10, neighbors 2, offsets 1
    a1q = {"remote": 100, "local": 40, "only_codes": 50, "only_neighbors": 90, "only_offsets": 100,
           "only_codes_remote": 85, "only_neighbors_remote": 48, "only_offsets_remote": 47}
    cb = []
    for it, v in a1q.items():
        for r in range(2):
            pl = it if it in ("local", "remote") else f"pages:/x/calib/{it}.txt"
            cb.append({"group": "CORE_B", "placement": pl, "nq": 10, an.A1: 10 * v, an.A3: 5 * v,
                       "cycles": 2e6, "timed_s": 1e-3})
    pq = co.per_query(pd.DataFrame(cb))
    lo = pq.loc[[i for i in pq.index if i.startswith("only_") and not i.endswith("_remote")]]
    mis = {"codes": 10.0, "neighbors": 2.0, "offsets": 1.0}
    man = {"calibration": {"w": {a: {"misses_per_query": mis[a], "w_us_per_miss": 0.5} for a in mis}}}
    wt = co.w_core_table(lo, pq, man, None).set_index("array")
    check(np.allclose(wt.w_core, [5.0, 5.0, 0.0]) and np.allclose(wt.w_core_check, [4.5, 4.0, 7.0])
          and np.allclose(wt.aol_core, 2.0) and close(wt.additivity.iloc[0], 60 / 60)
          and close(wt.w_cycles.iloc[0], 0.5 * 2000), f"core w_core table {wt}")
    return "rankings and ties, data_src, signals H/C_proxy/M/C_cal/C_TOR on the tiny trace, calibration and " \
           "additivity, base-mod mismatch fatal, PEBS tuning and main plan, counters, headroom/captured share/" \
           "buckets/split-half, pooled signals, core w_core"


def t7(fix, work):
    d = os.path.join(fix, "t7")
    out = os.path.join(work, "t7")
    r = py(os.path.join(EXP, "parse_perf.py"), "--script-text", os.path.join(d, "script.txt"),
           "--layout", os.path.join(d, "layout.json"), "--out", out)
    check(r.returncode == 0, f"parse_perf failed: {r.stderr[-300:]}")
    frac = target_fraction(os.path.join(d, "layout.json"), out)
    check(frac >= 0.95, f"only {frac:.3f} of samples on the target page")
    # --perf-data path against a perf 5.15-like binary: `perf script` has no
    # --max-events (unknown option, exit 129). Must give identical pages.
    fake = os.path.join(work, "perf515")
    with open(fake, "w") as f:
        f.write("#!/bin/sh\nfor a in \"$@\"; do [ \"$a\" = --max-events ] && "
                "echo \"  Error: unknown option \\`max-events'\" >&2 && exit 129; done\n"
                f"[ \"$1\" = script ] && exec cat '{os.path.join(d, 'script.txt')}'\nexit 1\n")
    os.chmod(fake, 0o755)
    out2 = os.path.join(work, "t7_perfdata")
    r = py(os.path.join(EXP, "parse_perf.py"), "--perf-data", os.path.join(d, "script.txt"), "--perf", fake,
           "--layout", os.path.join(d, "layout.json"), "--out", out2)
    check(r.returncode == 0, f"parse_perf --perf-data with perf 5.15 (no --max-events) failed: {r.stderr[-300:]}")
    check(r.returncode == 0 and open(out + ".pages.csv").read() == open(out2 + ".pages.csv").read(),
          "parse_perf --perf-data and --script-text give different pages")
    return f"{frac:.3f} of synthetic samples mapped to the target page; --perf-data OK without --max-events"


def target_fraction(layout_path, prefix):
    lay = json.load(open(layout_path))
    tgt = lay["target"]
    pages = pd.read_csv(prefix + ".pages.csv")
    tot = pages["samples"].sum()
    hit = pages[(pages.array == tgt["array"]) & (pages.page_index == tgt["page_index"])]["samples"].sum()
    return hit / tot if tot else 0.0


# ---------------------------------------------------------------- T9
def t9(fix, work):
    r, sig = run_tiny(fix, work)
    check(r.returncode == 0, f"tiny signals failed: {r.stderr[-300:]}")
    outs = []
    for k in ("a", "b"):
        o = os.path.join(work, f"pl_{k}")
        subprocess.run(["rm", "-rf", o])
        r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", sig, "--out-dir", o, "--policies", "H,C_proxy,M",
               "--budgets", "20,40,60")
        check(r.returncode == 0, f"make_pagelists failed: {r.stderr[-300:]}")
        outs.append(o)
    lists = sorted(glob.glob(os.path.join(outs[0], "*.txt")))
    check(len(lists) == 9, f"expected 9 lists, got {len(lists)}")
    for p in lists:
        q = os.path.join(outs[1], os.path.basename(p))
        check(open(p, "rb").read() == open(q, "rb").read(), f"{os.path.basename(p)} not byte-identical")
    m = json.load(open(os.path.join(outs[0], "H_40.txt.manifest.json")))
    check(m["query_set"] == "learn" and m["ref_base_mod_page"]["codes"] == 16, f"page-list manifest provenance: {m}")
    r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", sig, "--out-dir", os.path.join(work, "pl_c"),
           "--require", "H,C_cal", "--policies", "H,C_cal")
    check(r.returncode != 0 and "required policy C_cal" in r.stderr, "missing C_cal data must be fatal with --require")
    bad = os.path.join(work, "bad.csv")
    open(bad, "w").write(open(sig).read())
    bm = json.load(open(sig + ".manifest.json"))
    bm["query_set"] = "query"
    json.dump(bm, open(bad + ".manifest.json", "w"))
    r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", bad, "--out-dir", os.path.join(work, "pl_bad"))
    check(r.returncode == 4, f"make_pagelists accepted query_set=query (rc={r.returncode})")
    tdir = os.path.join(work, "bad_trace")
    subprocess.run(["rm", "-rf", tdir])
    subprocess.run(["cp", "-r", os.path.join(fix, "tiny", "trace"), tdir])
    tm = json.load(open(os.path.join(tdir, "manifest.json")))
    tm["query_set"] = "query"
    json.dump(tm, open(os.path.join(tdir, "manifest.json"), "w"))
    r = py(os.path.join(EXP, "signals.py"), "--trace-dir", tdir, "--out", os.path.join(work, "x.csv"))
    check(r.returncode == 3, "signals accepted an evaluation-query trace")
    first = [l for l in open(os.path.join(outs[0], "H_40.txt")) if not l.startswith("#")][:1]
    check(first[0].split() == ["array", "byte_start", "byte_end", "page_index_ref"], "page list header")
    return f"{len(lists)} page lists byte-identical across runs; training-query provenance enforced"


# ---------------------------------------------------------------- T11 python half
def t11(dump):
    n = 0
    for line in open(dump):
        m, off, pg = (int(x) for x in line.split())
        check(int(al.page_of(off, m)) == pg, f"page_of({off}, {m}) != C++ {pg}")
        n += 1
    return f"{n} offsets: analysis_lib.page_of == C++ page_of_offset"


def main():
    fix, work, which = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(work, exist_ok=True)
    tid = which.upper()
    try:
        msg = {"t7": lambda: t7(fix, work), "t9": lambda: t9(fix, work), "t10": lambda: t10(fix, work),
               "t11": lambda: t11(sys.argv[4])}[which]()
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        FAILS.append(f"exception: {e!r}")
        msg = ""
    if FAILS:
        print(f"FAIL {tid}: " + "; ".join(FAILS[:8]))
        return 1
    print(f"PASS {tid}: {msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
