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
EXP = os.path.join(HERE, "..", "exp")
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


def run_tiny(fix, work, name="tiny"):
    d = os.path.join(fix, name)
    pb = os.path.join(d, "pebs")
    out = os.path.join(work, name)
    os.makedirs(out, exist_ok=True)
    for ev in ("remote_miss", "ldlat_remote"):
        r = py(os.path.join(EXP, "parse_perf.py"), "--script-text", os.path.join(pb, ev + ".txt"),
               "--layout", os.path.join(pb, "layout_remote.json"), "--out", os.path.join(out, ev))
        check(r.returncode == 0, f"parse_perf {name}/{ev} failed: {r.stderr[-300:]}")
        with open(os.path.join(out, ev + ".run.jsonl"), "w") as f:
            f.write(open(os.path.join(pb, ev + ".run.jsonl")).read())
    nv = os.path.join(out, "nvalid.npy")
    r = py(os.path.join(HERE, "..", "tools", "nbr_counts.py"), "--index", os.path.join(d, "tiny.index"),
           "--graph-dir", os.path.join(d, "graph"), "--out", nv)
    check(r.returncode == 0, f"nbr_counts on tiny index failed: {r.stderr[-300:]}")
    if r.returncode == 0:
        check(np.array_equal(np.load(nv), np.load(os.path.join(d, "nvalid_expected.npy"))),
              "nbr_counts: nvalid differs from the fixture's NVALID")
    if name == "tiny":  # nbr_counts must refuse a graph dump that disagrees with the index file
        bad = os.path.join(out, "graph_bad")
        os.makedirs(bad, exist_ok=True)
        for f in ("offsets.npy", "levels.npy"):
            np.save(os.path.join(bad, f), np.load(os.path.join(d, "graph", f)))
        ind = np.load(os.path.join(d, "graph", "indegree0.npy"))
        ind[0] += 1
        np.save(os.path.join(bad, "indegree0.npy"), ind)
        r = py(os.path.join(HERE, "..", "tools", "nbr_counts.py"), "--index", os.path.join(d, "tiny.index"),
               "--graph-dir", bad, "--out", os.path.join(out, "nvalid_bad.npy"))
        check(r.returncode == 3 and "indegree0_match" in r.stderr, "nbr_counts must exit 3 on a graph_dump mismatch")
    pm = os.path.join(out, "page_metrics.csv")
    r = py(os.path.join(EXP, "page_metrics.py"), "--trace-dir", os.path.join(d, "trace"), "--out", pm,
           "--nvalid", nv,
           "--remote-miss", os.path.join(out, "remote_miss"), "--period-remote-miss", "100",
           "--ldlat-remote", os.path.join(out, "ldlat_remote"), "--period-ldlat", "10")
    return r, pm


# ---------------------------------------------------------------- T10 (v2, A 2026-12-02 morning)
def t10_v2(work):
    """metrics_v2 (M_long, C_hw_long, H_thin, H_cache, C_cal + w(a)), make_pagelists v2 options,
    collect_runs v2 names, code_size, make_zipf: hand-computed synthetic cases."""
    import collect_runs
    import metrics_v2 as mv
    d = os.path.join(work, "v2")
    os.makedirs(os.path.join(d, "trace"), exist_ok=True)
    rows = [("codes", 0, 100), ("codes", 1, 50), ("codes", 2, 10), ("codes", 3, 0), ("neighbors", 0, 20),
            ("neighbors", 1, 5), ("offsets", 0, 30)]
    pm = pd.DataFrame([{"array": a, "page_index": p, "H": h, "C_proxy": h / 2, "B": h * 8} for a, p, h in rows])
    pmp = os.path.join(d, "pm.csv")
    pm.to_csv(pmp, index=False)
    json.dump({"query_set": "learn", "universe": 7, "ef": 64, "nq_trace": 10, "index_sha256": "x",
               "ref_base_mod_page": {"codes": 0, "neighbors": 0, "offsets": 0},
               "ref_bytes": {"codes": 4 * 4096, "neighbors": 2 * 4096, "offsets": 4096}}, open(pmp + ".manifest.json", "w"))
    vb = np.zeros((32, 4))
    vb[:, 3] = 2          # b̄ = 4 -> weight 1/4
    vb[0] = [2, 0, 0, 0]  # node 0: b̄ = 1 -> weight 1
    np.save(os.path.join(d, "trace", "vec_batch.npy"), vb)
    ml = os.path.join(d, "mlong")
    pd.DataFrame([{"array": "codes", "page_index": 0, "samples": 4}, {"array": "neighbors", "page_index": 0, "samples": 3},
                  {"array": "offsets", "page_index": 0, "samples": 1}]).to_csv(ml + ".pages.csv", index=False)
    pd.DataFrame([{"node": 0, "page_index": 0, "samples": 2}, {"node": 1, "page_index": 0, "samples": 2}]).to_csv(
        ml + ".nodes.csv", index=False)
    json.dump({"period": 10, "nq": 20}, open(ml + ".summary.json", "w"))
    cal = os.path.join(d, "calib.csv")
    pd.DataFrame([{"round": r, "policy": p, "mean_us": v + 2 * r} for r in (0, 1) for p, v in
                  (("remote", 100), ("local", 50), ("only_codes", 70), ("only_neighbors", 90), ("only_offsets", 95))]
                 ).to_csv(cal, index=False)
    out = os.path.join(d, "metrics_v2.csv")
    r = py(os.path.join(EXP, "metrics_v2.py"), "--page-metrics", pmp, "--trace-dir", os.path.join(d, "trace"),
           "--mlong", ml, "--calib", cal, "--thin-target", "50", "--out", out)
    check(r.returncode == 0, f"metrics_v2 failed: {r.stderr[-400:]}")
    if r.returncode != 0:
        return
    m = pd.read_csv(out).set_index(["array", "page_index"])
    man = json.load(open(out + ".manifest.json"))
    check(m.loc[("codes", 0), "M_long"] == 40 and m.loc[("neighbors", 0), "M_long"] == 30
          and m.loc[("offsets", 0), "M_long"] == 10 and m.loc[("codes", 1), "M_long"] == 0, "metrics_v2 M_long")
    check(close(m.loc[("codes", 0), "C_hw_long"], 25.0) and close(m.loc[("neighbors", 0), "C_hw_long"], 30.0),
          "metrics_v2 C_hw_long (10 x (2 x 1 + 2 x 1/4) = 25)")
    w = man["calibration"]["w"]
    check(close(w["codes"]["w_us_per_miss"], 15.0) and close(w["neighbors"]["w_us_per_miss"], 10 / 1.5)
          and close(w["offsets"]["w_us_per_miss"], 10.0), f"metrics_v2 w(a) (15, 6.667, 10): {w}")
    check(close(man["calibration"]["additivity_ratio"], 0.9) and close(w["codes"]["saving_se_us"], 0.0),
          "metrics_v2 calibration additivity 45/50 and zero spread of paired savings")
    check(close(m.loc[("codes", 0), "C_cal"], 600.0) and close(m.loc[("neighbors", 0), "C_cal"], 200.0),
          "metrics_v2 C_cal = M_long x w(array)")
    check(m.loc[("codes", 0), "bucket"] == "10-25%" and close(m.loc[("codes", 0), "H_cache"], 20.0)
          and m.loc[("codes", 1), "H_cache"] == 0, "metrics_v2 H_cache (r = (40/20)/(100/10) = 0.2)")
    th1 = m["H_thin_s1"].to_numpy()
    r2 = py(os.path.join(EXP, "metrics_v2.py"), "--page-metrics", pmp, "--trace-dir", os.path.join(d, "trace"),
            "--mlong", ml, "--calib", cal, "--thin-target", "50", "--out", out + ".2.csv")
    check(r2.returncode == 0 and np.array_equal(pd.read_csv(out + ".2.csv")["H_thin_s1"].to_numpy(), th1)
          and (th1 <= m["H"].to_numpy()).all() and close(man["thin_q"]["1"], 50 / 215),
          "metrics_v2 H_thin: seeded (reproducible), thinned (<= H), q = target / sum(H)")
    # make_pagelists v2 options on metrics_v2 output
    L = os.path.join(d, "lists")
    r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", out, "--out-dir", L, "--policies", "H,M_long,C_cal",
           "--budgets", "1,50", "--seeds", "0", "--require", "H,M_long,C_cal")
    names = sorted(os.listdir(L)) if os.path.isdir(L) else []
    check(r.returncode == 0 and "M_long_50.txt" in names and "random_1_seed0.txt" in names and "C_cal_1.txt" in names
          and not any(n.startswith("random_50_seed1") for n in names), f"make_pagelists --policies/--budgets/--seeds: {names}")
    if r.returncode == 0:
        sel = [ln.split()[0] + ":" + ln.split()[3] for ln in open(os.path.join(L, "M_long_50.txt"))
               if not ln.startswith("#") and not ln.startswith("array")]
        check(sel == ["codes:0", "codes:1", "neighbors:0", "offsets:0"], f"M_long top 4 (ties by array, page): {sel}")
    r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", out, "--out-dir", L, "--whole-array", "codes")
    n = sum(1 for ln in open(os.path.join(L, "only_codes.txt")) if ln.startswith("codes")) if r.returncode == 0 else -1
    check(n == 4, "make_pagelists --whole-array codes: all 4 codes pages")
    for nm, pol, bud in (("r0_H_thin_s1_5_ef64.jsonl", "H_thin_s1", "5"), ("r1_only_codes_ef64.jsonl", "only_codes", None),
                         ("r0_C_hw_long_25_ef64.jsonl", "C_hw_long", "25"), ("r0_C_hw_5_ef64.jsonl", "C_hw", "5"),
                         ("r2_M_long_1_ef64.jsonl", "M_long", "1"), ("r0_random_2_seed0_ef64.jsonl", "random", "2")):
        mm = collect_runs.E4_RE.search(nm)
        check(mm is not None and mm["policy"] == pol and mm["budget"] == bud, f"collect_runs E4_RE on {nm}")
    check(al.code_size({"arrays": {"codes": {"elem_size": 3840}}}) == 3840 and al.code_size({}) == 512, "code_size")
    # make_zipf: small synthetic query set
    sd = os.path.join(d, "sift")
    os.makedirs(sd, exist_ok=True)
    rng = np.random.default_rng(0)
    q = rng.integers(0, 255, size=(20, 4)).astype(np.float32)
    for f, x in (("sift_query.fvecs", q), ("sift_base.fvecs", q)):
        a = np.empty((len(x), 5), np.int32); a[:, 0] = 4; a[:, 1:] = x.view(np.int32); a.tofile(os.path.join(sd, f))
    outs = []
    for k in ("z1", "z2"):
        r = py(os.path.join(HERE, "..", "tools", "make_zipf.py"), "--sift-dir", sd, "--s", "0.99",
               "--out-dir", os.path.join(d, k), "--n-train", "200", "--n-eval", "50")
        check(r.returncode == 0, f"make_zipf failed: {r.stderr[-300:]}")
        outs.append(json.load(open(os.path.join(d, k, "manifest.json"))) if r.returncode == 0 else {})
    if outs[0] and outs[1]:
        check(outs[0]["sha256"] == outs[1]["sha256"], "make_zipf not deterministic for fixed seeds")
        z = np.load(os.path.join(d, "z1", "zipf_params.npz"))
        check((z["partner"] != np.arange(20)[:, None]).all() and (z["lam"] >= 0).all() and (z["lam"] < 0.5).all(),
              "make_zipf partner != self and lam in [0, 0.5)")
        tr = np.fromfile(os.path.join(d, "z1", "sift_learn.fvecs"), np.int32).reshape(-1, 5)[:, 1:].view(np.float32)
        g, mm_, lam = z["train_group"], z["train_member"], z["lam"]
        exp_ = (1 - lam[g, mm_])[:, None] * q[g] + lam[g, mm_][:, None] * q[z["partner"][g, mm_]]
        check(tr.shape == (200, 4) and np.allclose(tr, exp_, atol=1e-3), "make_zipf q' = (1 - lam) q + lam p")
        check(outs[0]["train"]["requests"] == 200 and outs[0]["eval"]["requests"] == 50, "make_zipf request counts")
    # analysis_v2: per-round headroom from that round's bounds, paired verdicts
    import analysis_v2 as av
    rows = []
    for r in range(4):
        rows += [{"round": r, "policy": "local", "budget_pct": np.nan, "seed": np.nan, "mean_us": 100 + r, "p99_us": 200,
                  "recall10": 0.9},
                 {"round": r, "policy": "remote", "budget_pct": np.nan, "seed": np.nan, "mean_us": 200 + r, "p99_us": 400,
                  "recall10": 0.9},
                 {"round": r, "policy": "H", "budget_pct": 1, "seed": np.nan, "mean_us": 150 + r, "p99_us": 300,
                  "recall10": 0.9},
                 {"round": r, "policy": "M_long", "budget_pct": 1, "seed": np.nan, "mean_us": 140 + r + 0.5 * (r % 2),
                  "p99_us": 300, "recall10": 0.9}]
    e4 = pd.DataFrame(rows)
    s, m, bnd = av.summarize_e4(e4)
    hh = s[(s.policy == "H") & (s.budget_pct == 1)]
    check(len(hh) == 1 and close(float(hh.headroom.iloc[0]), 0.5) and close(float(hh.headroom_p99.iloc[0]), 0.5),
          "analysis_v2.summarize_e4: headroom (200-150)/(200-100) = 0.5 per round")
    pr = av.paired(m, "M_long", "H", [1])
    check(len(pr) == 1 and pr[0]["verdict"] == "confirmed" and abs(pr[0]["diff_headroom"] - 0.0975) < 1e-9,
          f"analysis_v2.paired: M_long beats H by ~0.0975: {pr}")
    check(av.paired(m, "H", "M_long", [1])[0]["verdict"] == "refuted", "analysis_v2.paired: reverse is refuted")
    s2, _, _ = av.summarize_e4(e4.assign(p99_us=np.nan))  # contention runs: batched, no p99
    h2 = s2[(s2.policy == "H") & (s2.budget_pct == 1)]
    check(close(float(h2.headroom.iloc[0]), 0.5) and h2.headroom_p99.isna().all(),
          "analysis_v2.summarize_e4: p99 not measured -> mean headroom kept, p99 headroom NaN")
    import add_cal16
    mdf = pd.DataFrame({"array": ["codes", "neighbors", "offsets", "levels"], "page_index": [0, 0, 0, 0],
                        "M_long": [2.0, 3.0, 4.0, 5.0], "C_cal": [1.0, 1.0, 1.0, np.nan]})
    c16 = add_cal16.add_cal16(mdf, {"w": {"codes": {"w16": 0.5}, "neighbors": {"w16": 1.0}, "offsets": {"w16": 2.0}}})
    check(np.allclose(c16.C_cal16.to_numpy()[:3], [1.0, 3.0, 8.0]) and np.isnan(c16.C_cal16.iloc[3])
          and c16.C_cal.equals(mdf.C_cal), "add_cal16: C_cal16 = M_long x w16(array), other columns unchanged")


# ---------------------------------------------------------------- T10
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

    # (b) tiny fixture end to end: parse_perf + page_metrics vs hand-computed values
    r, pm = run_tiny(fix, work)
    check(r.returncode == 0, f"page_metrics tiny failed: {r.stderr[-400:]}")
    if r.returncode == 0:
        df = pd.read_csv(pm).set_index(["array", "page_index"])
        check(len(df) == 3 + 1 + 1, f"tiny universe has {len(df)} pages, expected 5")
        for key, exp in fx.EXPECT.items():
            for col, v in exp.items():
                got = float(df.loc[key, col])
                check(close(got, float(v), 1e-6), f"tiny {key} {col}: got {got}, expected {v}")
        man = json.load(open(pm + ".manifest.json"))
        check(man.get("levels_samples_remote_miss") == 1, "levels samples not reported")
        check(man.get("ldlat_threshold") == 30, f"page_metrics manifest ldlat_threshold {man.get('ldlat_threshold')}")
        h4 = man.get("h4") or {}
        check(all(h4.get(k) == v for k, v in fx.EXPECT_H4.items()), f"tiny H4 counts {h4} != {fx.EXPECT_H4}")
        check(float(df.loc[("codes", 0), "frac_l1"]) == 0.0, "tiny frac_l1 should be 0")
        # E3 summary carries H4 counts and the threshold
        import pebs as _pebs
        class _A: pass
        sa = _A(); sa.metrics = pm; sa.tune = None; sa.out = os.path.join(work, "e3_summary.json")
        _pebs.summarize(sa)
        es = json.load(open(sa.out))
        check(es["ldlat_threshold"] == 30 and es["h4_main"]["top10_by_H_pages"] == 1
              and close(es["overall_frac_l3"], 0.5), f"e3_summary {es}")
        summ = json.load(open(os.path.join(work, "tiny", "remote_miss.summary.json")))
        check(summ["samples_pid"] == 11 and summ["samples_mapped"] == 11, f"pid filter/mapping: {summ}")

    # (c) R1: base % 4096 mismatch must be fatal
    r, _ = run_tiny(fix, work, "mismatch")
    check(r.returncode == 3 and "base % 4096 differs" in r.stderr, f"mismatch not fatal: rc={r.returncode}")

    # (c2) a load-latency run recorded with a threshold other than 30 is fatal
    wd = os.path.join(work, "tiny")
    rl = os.path.join(wd, "ldlat_remote.run.jsonl")
    good = open(rl).read()
    open(rl, "w").write(good.replace('"ldlat_threshold": 30', '"ldlat_threshold": 64'))
    r = py(os.path.join(EXP, "page_metrics.py"), "--trace-dir", os.path.join(fix, "tiny", "trace"),
           "--out", os.path.join(work, "pm_badthr.csv"), "--remote-miss", os.path.join(wd, "remote_miss"),
           "--period-remote-miss", "100", "--ldlat-remote", os.path.join(wd, "ldlat_remote"), "--period-ldlat", "10")
    open(rl, "w").write(good)
    check(r.returncode == 3 and "ldlat_threshold" in r.stderr, f"ldlat 64 run accepted (rc={r.returncode})")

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
    # Rate floor (Dec 1 23:50 ET): the chosen period never goes below min_period.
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
    # perf 5.15.223 on the c6420 prints data_src raw hex, then decoded text WITHOUT the leading
    # "|OP LOAD|LVL ", then weight (Dec 1 23:50 ET; v1 parsed the hex as weight and every source as other).
    import parse_perf
    real = ["  54270 cpu/mem-loads,ldlat=30/P: fffff41e859a2c74     11868100242 LFB or LFB hit|SNP None|TLB L1 or L2 "
            "hit|LCK No|BLK  N/A              68",
            "  54270 cpu/mem-loads,ldlat=30/P: fffff41e89963740     10268100142 L1 or L1 hit|SNP None|TLB L1 or L2 "
            "hit|LCK No|BLK  N/A                45"]
    got = [parse_perf.parse_line(l) for l in real]
    check([g[3] for g in got] == [68, 45] and [g[4] for g in got] == [0x11868100242, 0x10268100142]
          and [al.classify_data_src(g[4]) for g in got] == ["lfb", "l1"], f"perf 5.15.223 lines: {got}")
    # perf_stats parses perf report --stats
    fk = os.path.join(work, "perfstats")
    with open(fk, "w") as f:
        f.write("#!/bin/sh\necho '            LOST events:          2  ( 0.0%)'\n"
                "echo '        THROTTLE events:       9875  ( 0.4%)'\necho '          SAMPLE events:    2599314  (99.2%)'\n")
    os.chmod(fk, 0o755)
    ps_ = pebs.perf_stats(fk, "x")
    check(ps_["throttle_events"] == 9875 and ps_["lost_events"] == 2, f"perf_stats: {ps_}")
    # H4 counts: top 10% by H with zero / < 5 remote-miss samples (a result, not a gate).
    Hh = np.arange(20, 0, -1).astype(float)
    smp = np.r_[0, 3, np.full(18, 9.0)]                   # top-2 by H: one zero, one with 3 samples
    h4 = al.h4_counts(Hh, smp, np.array(["codes"] * 20), np.arange(20))
    check(h4 == {"top10_by_H_pages": 2, "zero_samples": 1, "lt5_samples": 2, "frac_zero": 0.5, "frac_lt5": 1.0},
          f"h4_counts {h4}")
    tp = pd.DataFrame({"array": ["codes"] * 20, "page_index": np.arange(20), "H": Hh})
    pg = pd.DataFrame({"array": ["codes"] * 18, "page_index": np.arange(2, 20), "samples": np.full(18, 9)})
    h4p = pebs.h4_from_pages(tp, pg)                       # absent pages count as zero samples
    check(h4p["zero_samples"] == 2 and h4p["lt5_samples"] == 2, f"h4_from_pages {h4p}")

    # (e) perf stat CSV parsing and derived counters
    import perf_run
    p = os.path.join(work, "perf.csv")
    with open(p, "w") as f:
        f.write("# started\n1000,,cycles,1,100.00,,\n800,,instructions,1,100.00,,\n"
                f"400,,{perf_run.A1},1,100.00,,\n1200,,{perf_run.A2},1,100.00,,\n10,,{perf_run.A3},1,100.00,,\n"
                "<not counted>,,mem_load_retired.l3_hit,0,0.00,,\n"
                "77,,cpu/mem-loads,ldlat=30/,1,100.00,,\n")
    v = perf_run.parse_perf_csv(p)
    d = perf_run.derive(v)
    check(close(d["mlp"], 3.0) and close(d["latency_cycles"], 120.0) and close(d["aol_cycles"], 40.0),
          f"derived counters {d}")
    check(math.isnan(v["mem_load_retired.l3_hit"]), "<not counted> should parse as NaN")
    check(v.get("mem-loads,ldlat=30") == 77.0, f"raw event name with commas (cpu/mem-loads,ldlat=30/) must parse: {v}")

    # (f) gate G0 rules
    import gate_g0
    man = {"recall10": {"16": 0.8, "64": 0.9675, "256": 0.99}}
    rows = []
    for ef, rec in ((16, 0.8), (64, 0.9675), (256, 0.99)):
        for pl, t in (("local", 100.0), ("remote", 150.0)):
            for r_ in range(3):
                rows.append({"placement": pl, "ef": ef, "mean_us": t * (1 + 0.001 * r_), "recall10": rec})
    a2 = pd.DataFrame(rows)
    probs, _, ratio = gate_g0.evaluate(a2, man)
    check(not probs and close(ratio, 150.0 / 100.0, 1e-2), f"G0 should pass: {probs}")
    bad = a2.copy()
    bad.loc[bad.placement == "remote", "mean_us"] = 100.0
    check(any("ratio" in x for x in gate_g0.evaluate(bad, man)[0]), "G0 ratio rule")
    bad = a2.copy()
    bad.loc[0, "recall10"] = 0.81
    check(any("recall" in x for x in gate_g0.evaluate(bad, man)[0]), "G0 recall rule")
    bad = a2.copy()
    bad.loc[(bad.placement == "local") & (bad.ef == 64), "mean_us"] = [100, 110, 90]
    check(any("CV" in x for x in gate_g0.evaluate(bad, man)[0]), "G0 CV rule")

    # (g) collect_runs e4 headroom
    import collect_runs
    rd = os.path.join(work, "e4runs")
    os.makedirs(rd, exist_ok=True)
    for f_ in glob.glob(os.path.join(rd, "*")):
        os.remove(f_)
    for name, t in (("local", 100.0), ("remote", 200.0), ("H_5", 150.0), ("random_5_seed0", 190.0)):
        with open(os.path.join(rd, f"r0_{name}_ef64.jsonl"), "w") as f:
            f.write(json.dumps({"kind": "repeat", "mean_us": t, "nq": 10, "manifest": {}}) + "\n")
    df = collect_runs.e4_headroom(collect_runs.collect("e4", rd)).set_index("policy")
    check(close(df.loc["H", "headroom_frac"], 0.5) and close(df.loc["random", "headroom_frac"], 0.1)
          and df.loc["random", "seed"] == 0 and df.loc["H", "budget_pct"] == 5, "e4 headroom/parse")

    # (h) plots: both versions of every figure; talk PNGs are 1920x1080
    out = os.path.join(work, "figs")
    r = py(os.path.join(EXP, "plots.py"), "--csv-dir", os.path.join(fix, "plots", "csv"),
           "--derived-dir", os.path.join(fix, "plots", "derived"), "--out-dir", out)
    check(r.returncode == 0, f"plots failed: {r.stderr[-500:]}")
    pdfs = sorted(glob.glob(os.path.join(out, "paper", "F*.pdf")))
    pngs = sorted(glob.glob(os.path.join(out, "talk", "F*.png")))
    # 12 figures at ef 64 + F4-F7 for ef 16 and 256 (Change 2)
    check(len(pdfs) == 20 and len(pngs) == 20, f"expected 20 PDFs + 20 PNGs, got {len(pdfs)} + {len(pngs)}: "
          f"{r.stdout[-300:]}")
    rc = os.path.join(fix, "plots", "csv", "rank_compare.csv")
    check(os.path.exists(rc), "plots did not write rank_compare.csv")
    if os.path.exists(rc):
        rcd = pd.read_csv(rc)
        check(sorted(rcd.ef.unique()) == [16, 64, 256] and len(rcd) == 3 * 15
              and ((rcd.x == "H") & (rcd.y == "B")).sum() == 3
              and rcd[["spearman", "overlap_top1", "overlap_top5", "overlap_top10"]].notna().all().all(),
              f"rank_compare.csv: expected 15 pairs x 3 ef incl. (H, B), got {len(rcd)} rows")
    for p in pngs:
        with open(p, "rb") as f:
            hdr = f.read(24)
        w, h = struct.unpack(">II", hdr[16:24])
        check((w, h) == (1920, 1080), f"{os.path.basename(p)} is {w}x{h}, expected 1920x1080")
    # missing inputs: skip, don't crash
    r = py(os.path.join(EXP, "plots.py"), "--csv-dir", os.path.join(work, "nonexistent"),
           "--derived-dir", os.path.join(work, "nonexistent"), "--out-dir", os.path.join(work, "figs_empty"))
    check(r.returncode == 0 and "skip" in r.stdout, "plots should skip missing inputs gracefully")
    t10_v2(work)  # morning plan v2 (A, 2026-12-02 morning)
    # (validation) validate_pebs pure helpers: perf 5.15 line parse, pass split, Spearman-Brown
    import io
    import validate_pebs as vp
    txt = ("63078  7684.858006: cpu/mem-loads,ldlat=30/P: 7f1e8b179c40     10268100142 L1 or L1 hit|SNP None|"
           "TLB L1 or L2 hit|LCK No|BLK  N/A              46\n"
           "62413  7164.659521: mem_load_l3_miss_retired.remote_dram:pp:     7f65dbb2a3f0         5080022 "
           "N/A|SNP N/A|TLB N/A|LCK N/A|BLK  N/A               0\n# comment\n")
    pid, t, addr, ds, w, bad = vp.parse_lines(io.StringIO(txt))
    check(pid.tolist() == [63078, 62413] and w.tolist() == [46, 0] and bad == 1 and int(addr[1]) == 0x7f65dbb2a3f0
          and int(ds[0]) == 0x10268100142 and abs(t[0] - 7684.858006) < 1e-9, "validate_pebs.parse_lines")
    pi, P = vp.pass_index(np.linspace(0.0, 4.0, 400), 400_000)
    check(P == 4 and np.bincount(pi).tolist() == [100] * 4, "validate_pebs.pass_index: 4 equal passes")
    s = pd.DataFrame({"t": np.linspace(0.0, 4.0, 400)})
    m, _ = vp.split_masks(s, 400_000, "pass")
    check(m.sum() == 200 and m[:100].all() and not m[100:200].any(), "validate_pebs.split_masks pass")
    m, _ = vp.split_masks(s, 100_000, "pass")
    check(m.sum() == 200 and m[:200].all(), "validate_pebs.split_masks one pass = time halves")
    m, _ = vp.split_masks(s, 400_000, "sample")
    check(m.sum() == 200 and m[0] and not m[1], "validate_pebs.split_masks even/odd")
    check(close(vp.sb(0.5), 2 / 3) and close(vp.sb(1.0), 1.0), "validate_pebs.sb (Spearman-Brown)")
    return f"rankings, tiny page_metrics ({sum(len(v) for v in fx.EXPECT.values())} values + H4 + ldlat=30), " \
           f"R1 and ldlat mismatch fatal, PEBS tuning (ok/sparse/G2) and H4 counts, counters, G0, E4 headroom, " \
           f"{len(pdfs)} PDF + {len(pngs)} PNG figures"


# ---------------------------------------------------------------- T7 local half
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
    r, pm = run_tiny(fix, work)
    check(r.returncode == 0, "tiny page_metrics failed")
    outs = []
    for k in ("a", "b"):
        o = os.path.join(work, f"pl_{k}")
        r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", pm, "--out-dir", o)
        check(r.returncode == 0, f"make_pagelists failed: {r.stderr[-300:]}")
        outs.append(o)
    rnd = sorted(glob.glob(os.path.join(outs[0], "random_*.txt")))
    check(len(rnd) == 9, f"expected 9 random lists, got {len(rnd)}")
    for p in rnd:
        q = os.path.join(outs[1], os.path.basename(p))
        check(open(p, "rb").read() == open(q, "rb").read(), f"{os.path.basename(p)} not byte-identical")
    m = json.load(open(os.path.join(outs[0], "H_25.txt.manifest.json")))
    check(m["query_set"] == "learn" and "ref_base_mod_page" in m and m["ref_base_mod_page"]["codes"] == 16,
          f"page-list manifest provenance: {m}")
    check(os.path.exists(os.path.join(outs[0], "B_10.txt")), "make_pagelists wrote no B list")
    # --require: B without nvalid has no data -> fatal, never silently skipped (A, 2026-12-02)
    nob = os.path.join(work, "noB_metrics.csv")
    r = py(os.path.join(EXP, "page_metrics.py"), "--trace-dir", os.path.join(fix, "tiny", "trace"), "--out", nob)
    check(r.returncode == 0, "page_metrics without --nvalid failed")
    r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", nob, "--out-dir", os.path.join(work, "pl_nob"),
           "--require", "H,B")
    check(r.returncode != 0 and "required policy B" in r.stderr, f"make_pagelists --require B accepted B-less metrics")
    # refuse non-training metrics
    bad = os.path.join(work, "bad_metrics.csv")
    open(bad, "w").write(open(pm).read())
    bm = json.load(open(pm + ".manifest.json"))
    bm["query_set"] = "query"
    json.dump(bm, open(bad + ".manifest.json", "w"))
    r = py(os.path.join(EXP, "make_pagelists.py"), "--metrics", bad, "--out-dir", os.path.join(work, "pl_bad"))
    check(r.returncode == 4, f"make_pagelists accepted query_set=query (rc={r.returncode})")
    # page_metrics refuses a non-training trace
    tdir = os.path.join(work, "bad_trace")
    subprocess.run(["rm", "-rf", tdir])
    subprocess.run(["cp", "-r", os.path.join(fix, "tiny", "trace"), tdir])
    tm = json.load(open(os.path.join(tdir, "manifest.json")))
    tm["query_set"] = "query"
    json.dump(tm, open(os.path.join(tdir, "manifest.json"), "w"))
    r = py(os.path.join(EXP, "page_metrics.py"), "--trace-dir", tdir, "--out", os.path.join(work, "x.csv"))
    check(r.returncode == 3, "page_metrics accepted a query-set trace")
    # list lines are byte ranges with page_index_ref
    first = [l for l in open(os.path.join(outs[0], "H_25.txt")) if not l.startswith("#")][:2]
    check(first[0].split() == ["array", "byte_start", "byte_end", "page_index_ref"], "page list header")
    return f"{len(rnd)} random lists byte-identical; provenance enforced in make_pagelists and page_metrics"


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
