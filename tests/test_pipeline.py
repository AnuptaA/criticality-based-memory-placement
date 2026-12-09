#!/usr/bin/env python3
"""Unit tests for the pipeline modules (no PMU / NUMA needed).

  test_pipeline.py workloads OUTDIR   T12: Zipf generator determinism and
                                      popularity ~ 1/rank^s; ef selection
  test_pipeline.py tor OUTDIR         T13: TOR event encodings, perf stat
                                      parser, G5 decision, C_TOR variant
  test_pipeline.py scheduler OUTDIR   T14: class rules (prep paused during
                                      class C), C_TOR soft wait, dry-run
                                      simulation on a toy table
Prints one summary line; exit 0 on success, 1 on failure.
"""
import glob
import json
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "scripts"))
sys.path.insert(0, os.path.join(REPO, "tools"))
FAILS = []


def check(cond, msg):
    if not cond:
        FAILS.append(msg)


def t_workloads(out):
    import make_zipf as mz
    import select_ef as se
    # determinism: same seeds -> identical groups and requests; train/eval seeds differ
    p1, l1 = mz.groups(1000, 7)
    p2, l2 = mz.groups(1000, 7)
    check(np.array_equal(p1, p2) and np.array_equal(l1, l2), "groups not deterministic")
    check(not np.any(p1 == np.arange(1000)[:, None]), "a member's partner is its own base query")
    check(l1.min() >= 0 and l1.max() < 0.5, "lambda outside U(0, 0.5)")
    for s in (0.6, 0.8, 0.99):
        probs, rank = mz.zipf_probs(1000, s, 11)
        probs2, rank2 = mz.zipf_probs(1000, s, 11)
        check(np.array_equal(rank, rank2), f"rank permutation not deterministic (s={s})")
        check(np.array_equal(mz.zipf_probs(1000, 0.3, 11)[1], rank), "rank permutation must not depend on s")
        g, m = mz.requests(200_000, probs, 5)
        g2, _ = mz.requests(200_000, probs, 5)
        check(np.array_equal(g, g2), "requests not deterministic")
        check(not np.array_equal(g[:1000], mz.requests(200_000, probs, 6)[0][:1000]), "different seeds, same requests")
        # popularity follows 1/rank^s: log-log slope of the counts of the top 50 ranks
        cnt = np.bincount(g, minlength=1000)
        by_rank = cnt[np.argsort(rank)]  # index r-1 -> group with rank r
        r = np.arange(1, 51)
        slope = np.polyfit(np.log(r), np.log(np.maximum(by_rank[:50], 1)), 1)[0]
        check(abs(-slope - s) < 0.12, f"Zipf slope {-slope:.3f} != s={s}")
        exp = probs[np.argsort(rank)][:20] * len(g)
        chi = ((by_rank[:20] - exp) ** 2 / exp).sum()
        check(chi < 45, f"chi-square of top-20 ranks too large ({chi:.1f}, s={s})")
        check(m.min() >= 0 and m.max() < mz.GROUP, "member index out of range")
    # ef selection: smallest grid ef reaching the target, scan stops there
    curve = {8: .6, 10: .7, 12: .74, 16: .79, 20: .83, 24: .86, 32: .9, 40: .92, 48: .95, 64: .97}
    seen = []
    ef, r, scanned = se.choose_ef(0.90, lambda e: seen.append(e) or curve.get(e, 1.0))
    check(ef == 32 and r == .9 and seen[-1] == 32, f"choose_ef(0.90) -> {ef}")
    check(se.choose_ef(0.80, curve.get)[0] == 20 and se.choose_ef(0.95, curve.get)[0] == 48, "choose_ef 0.80/0.95")
    check(se.choose_ef(0.999, lambda e: 0.5)[0] is None, "unreachable target must return None")
    I = np.array([[1, 2, 3, 4, 5, 6, 7, 8, 9, 10], [1, 2, 3, 4, 5, 6, 7, 8, 9, 99]])
    G = np.array([[10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0], [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]])
    check(abs(se.recall_at_10(I, G) - 0.95) < 1e-12, "recall_at_10")
    import workloads as wl
    ids = [c["id"] for c in wl.configs()]
    check(ids[:2] == ["sift_r90", "gist_r90"] and len(ids) == len(set(ids)) == 7, f"configs {ids}")
    check([c["id"] for c in wl.configs("main")] == ["sift_r90", "gist_r90"], "main scope")
    # exact kNN runs with single-threaded OpenBLAS (OpenMP x OpenBLAS threads oversubscribe the cores)
    captured = {}
    real_run = wl.subprocess.run
    wl.subprocess.run = lambda cmd, **kw: captured.update(cmd=cmd, **kw)
    try:
        wl.run_knn("sift", "learn", 10, 10, os.path.join(out, "knn.npy"))
    finally:
        wl.subprocess.run = real_run
    check((captured.get("env") or {}).get("OPENBLAS_NUM_THREADS") == "1", "knn_exact must run with OPENBLAS_NUM_THREADS=1")
    return "Zipf determinism, 1/rank^s popularity (s 0.6/0.8/0.99), ef selection, recall@10, configs, knn_exact env"


def t_scheduler(out):
    import scheduler as sc
    os.makedirs(out, exist_ok=True)
    # (1) dry-run simulation on a toy table (hand-computed, dt 0.5 min)
    S = sc.Step
    toy = [S("a1", "x", "A", 4), S("c1", "x", "C", 2), S("b1", "x", "B", 4, deps=["c1"]),
           S("a2", "x", "A", 2, deps=["a1"]), S("c2", "x", "C", 1, deps=["a2"])]
    t = sc.simulate(toy, prep_jobs=1)
    # c1 runs 0-2 (prep paused, so a1 cannot start before 2); b1 2-6 at half speed:
    # a1 has 4 units -> 2 done by t=6, rest at full speed -> ends 8; a2 8-10; c2 10-11
    exp = {"c1": (0, 2), "b1": (2, 6), "a1": (2, 8), "a2": (8, 10), "c2": (10, 11)}
    for k, v in exp.items():
        check(abs(t[k][0] - v[0]) < 0.51 and abs(t[k][1] - v[1]) < 0.51, f"simulate {k}: {t[k]} != {v}")
    # soft dependency: placement waits <= 30 min for ctor, then runs without it
    soft = [S("sig", "x", "A", 1), S("ctor", "x", "A", 100, deps=["sig"]),
            S("place", "x", "C", 5, deps=["sig"], soft=["ctor"])]
    t = sc.simulate(soft, prep_jobs=2)
    check(abs(t["place"][0] - 31) < 0.6, f"soft wait: place starts at {t['place'][0]}, expected ~31")
    soft[1].est = 10
    t = sc.simulate(soft, prep_jobs=2)
    check(abs(t["place"][0] - 11) < 0.6, f"soft dep met: place starts at {t['place'][0]}, expected ~11")
    # smoke run: SIFT main only, every step kind, under the 20-minute target
    sm = sc.build_steps("smoke")
    check({x.config for x in sm if x.config} == {"sift_r90"}, "smoke must cover SIFT main only")
    check({x.kind for x in sm} >= {"gt", "ef", "trace", "g5", "pebs", "calib", "counters", "signals", "ctor", "place",
                                    "analysis", "figures"}, f"smoke step kinds {sorted({x.kind for x in sm})}")
    st = sc.simulate(sm)
    check(max(e for _, e in st.values()) < sc.SMOKE_TARGET_MIN, "smoke dry run must stay under 20 minutes")
    # full table: dry-run meets the milestone targets
    times = sc.simulate(sc.build_steps("all"))
    ms = sc.milestones(times, "all")
    check(35 + ms["SIFT main"] <= 240 and 35 + ms["GIST main"] <= 480, f"milestones {ms}")
    # (2) real lanes: a class C step must find every prep process stopped
    fake = os.path.join(out, "fake_step.sh")
    with open(fake, "w") as f:
        f.write("""#!/bin/bash
kind=$1; d=%s
case $kind in
  prep) echo $$ >> $d/prep.pids; end=$((SECONDS+8)); while [ $SECONDS -lt $end ]; do :; done ;;
  meas) sleep 0.5; for p in $(cat $d/prep.pids); do s=$(awk '{print $3}' /proc/$p/stat 2>/dev/null); echo "$p $s" >> $d/states; done ;;
  place) [ -f $d/ctor.done ] && echo with_ctor > $d/place.out || echo no_ctor > $d/place.out ;;
  ctor) sleep 6; touch $d/ctor.done ;;
esac
""" % out)
    os.chmod(fake, 0o755)
    for f in ("prep.pids", "states", "place.out", "ctor.done"):
        if os.path.exists(os.path.join(out, f)):
            os.remove(os.path.join(out, f))
    table = [dict(name="p1", kind="x", cls="A", est=5, args=["prep"]),
             dict(name="c1", kind="x", cls="C", est=5, deps=["sig"], args=["meas"]),
             dict(name="sig", kind="x", cls="A", est=5, args=["noop"]),
             dict(name="ctor", kind="x", cls="A", est=5, deps=["sig"], args=["ctor"]),
             dict(name="place", kind="x", cls="C", est=5, deps=["sig", "c1"], soft=["ctor"], args=["place"])]
    tj = os.path.join(out, "table.json")
    json.dump(table, open(tj, "w"))
    env = dict(os.environ, PYTHONPATH=os.path.join(REPO, "scripts"), RESULTS_DIR=os.path.join(out, "results"))
    subprocess.run(["rm", "-rf", os.path.join(out, "results")])
    res = os.path.join(out, "res")
    r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "scheduler.py"), "--campaign", "tst",
                        "--steps-json", tj, "--step-cmd", fake, "--poll", "0.2", "--no-push",
                        "--soft-scale", str(2.0 / (30 * 60))], capture_output=True, text=True, env=env,
                       cwd=out, timeout=120)
    states = open(os.path.join(out, "states")).read().split() if os.path.exists(os.path.join(out, "states")) else []
    check(r.returncode == 0, f"scheduler run failed: {r.stdout[-400:]} {r.stderr[-400:]}")
    st = states[1::2]
    check(st and all(x == "T" for x in st), f"prep processes not stopped during class C: {states}")
    check("prep lane paused" in r.stdout and "prep lane resumed" in r.stdout, "pause/resume not logged")
    po = open(os.path.join(out, "place.out")).read().strip() if os.path.exists(os.path.join(out, "place.out")) else ""
    check(po == "no_ctor" and "running without C_TOR" in r.stdout,
          f"placement should run without C_TOR after the soft wait (got {po!r})")
    # (2b) time paused during a class C step does not count towards a prep job's time guard
    pfake = os.path.join(out, "pause_step.sh")
    open(pfake, "w").write("#!/bin/bash\ncase $1 in short) sleep 1 ;; long) sleep 10 ;; esac\n")
    os.chmod(pfake, 0o755)
    pt = os.path.join(out, "pause_table.json")
    json.dump([dict(name="short", kind="x", cls="A", est=0.05, args=["short"]),
               dict(name="long", kind="x", cls="C", est=5, args=["long"])], open(pt, "w"))
    subprocess.run(["rm", "-rf", os.path.join(out, "results")])
    r3 = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "scheduler.py"), "--campaign", "tstp", "--steps-json",
                         pt, "--step-cmd", pfake, "--poll", "0.2", "--no-push"], capture_output=True, text=True,
                        env=env, cwd=out, timeout=60)
    check(r3.returncode == 0 and "KILL" not in r3.stdout and "prep lane paused" in r3.stdout,
          f"paused prep job must not be killed by its time guard: {r3.stdout[-500:]}")
    # (3) a gate exit code stops the run with that code; later steps do not run
    gfake = os.path.join(out, "gate_step.sh")
    open(gfake, "w").write("#!/bin/bash\ncase $1 in gate) exit 13 ;; after) touch %s/after.ran ;; esac\n" % out)
    os.chmod(gfake, 0o755)
    if os.path.exists(os.path.join(out, "after.ran")):
        os.remove(os.path.join(out, "after.ran"))
    gt = os.path.join(out, "gate_table.json")
    json.dump([dict(name="g", kind="x", cls="C", est=5, args=["gate"]),
               dict(name="later", kind="x", cls="C", est=5, args=["after"])], open(gt, "w"))
    r2 = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "scheduler.py"), "--campaign", "tst", "--steps-json",
                         gt, "--step-cmd", gfake, "--poll", "0.2", "--no-push"], capture_output=True, text=True,
                        env=env, cwd=out, timeout=60)
    check(r2.returncode == 13 and "GATE G3" in r2.stdout and not os.path.exists(os.path.join(out, "after.ran")),
          f"gate exit must stop the run (rc {r2.returncode}): {r2.stdout[-300:]}")
    return ("dry-run simulation (toy table, soft 30-min wait, milestones <= 4 h / 8 h), prep paused during class C, "
            "C_TOR timeout, gate exit stops the run, paused time excluded from prep time guards")


def t_tor(out):
    import tor
    # fake sysfs: kernel 5.15 SKX CHA format (two CHAs)
    root = os.path.join(out, "sysfs")
    fmt = {"event": "config:0-7", "umask": "config:8-15", "thresh8": "config:24-31", "filter_rem": "config1:32",
           "filter_loc": "config1:33", "filter_all_op": "config1:35", "filter_nm": "config1:36",
           "filter_not_nm": "config1:37", "filter_opc_0": "config1:41-50", "filter_opc_1": "config1:51-60"}
    for i in (0, 1, 10):
        d = os.path.join(root, f"uncore_cha_{i}", "format")
        os.makedirs(d, exist_ok=True)
        for k, v in fmt.items():
            open(os.path.join(d, k), "w").write(v + "\n")
    pmus = tor.read_pmus(root)
    check(list(pmus) == ["uncore_cha_0", "uncore_cha_1", "uncore_cha_10"], f"PMU order {list(pmus)}")
    f0 = pmus["uncore_cha_0"]
    both = dict(tor.tor_filter("rem"), loc=1)
    # perfmon SKX: TOR IA_MISS_DRD filter FILTER1 = 0x40433 (rem|loc|nm|not_nm|opc0=0x202), in config1[63:32]
    check(tor.encode(f0, both)["config1"] == 0x40433 << 32, f"filter both tiers {tor.encode(f0, both)['config1']:#x}")
    check(tor.encode(f0, tor.tor_filter("rem"))["config1"] == 0x40431 << 32, "remote-only filter")
    check(tor.encode(f0, tor.tor_filter("loc"))["config1"] == 0x40432 << 32, "local-only filter")
    check(tor.encode(f0, {"event": 0x1F, "thresh": 1})["config"] == 0x0100001F, "COUNTER0_OCCUPANCY thresh 1")
    check(tor.encode(f0, {"event": 0x36, "umask": 0x21})["config"] == 0x2136, "TOR_OCCUPANCY.IA_MISS")
    check(tor.parse_format("config:0-7,21") == ("config", [(0, 7), (21, 21)]), "split format field")
    check(tor.encode({"x": ("config", [(0, 3), (8, 9)])}, {}) == {}, "empty encode")
    evs = tor.event_list(pmus, "rem")
    names = [n for n, _ in evs]
    check(len(evs) == 3 * 3 + 1 and names.count("clk_cha0") == 1, f"event list {names}")
    check(evs[0][1] == "uncore_cha_0/config=0x2136,config1=%#x,name=t1_cha0/" % (0x40431 << 32), f"event string {evs[0][1]}")
    try:
        tor.encode(f0, {"umask": 0x1FF})
        check(False, "oversized value must raise")
    except ValueError:
        pass
    # canned perf stat -x, output (two CHAs) -> sums and derived values
    canned = """# started on Fri Dec  4 15:00:00 2026

6000,,t1_cha0,1000000,100.00,,
3000,,t2_cha0,1000000,100.00,,
100,,ins_cha0,1000000,100.00,,
2000000000,,clk_cha0,1000000,100.00,,
2000,,t1_cha1,1000000,100.00,,
1000,,t2_cha1,1000000,100.00,,
100,,ins_cha1,1000000,100.00,,
<not counted>,,t1_cha10,0,0.00,,
"""
    v = tor.parse_stat(canned)
    check(v["t1_cha0"] == 6000 and v["t1_cha10"] is None, "parse_stat")
    d = tor.derive(v, seconds=1.0)
    check(d["T1"] == 8000 and d["T2"] == 4000 and d["I"] == 200 and d["missing"] == ["t1_cha10"], f"derive sums {d}")
    check(abs(d["lat"] - 40) < 1e-9 and abs(d["mlp"] - 2) < 1e-9 and abs(d["aol"] - 20) < 1e-9, "lat/mlp/aol")
    check(abs(d["unc_ghz"] - 2.0) < 1e-9 and abs(d["lat_ns"] - 20) < 1e-9, "uncore GHz and ns")
    # G5 decision on canned numbers
    good_r = {"ins_rem": 95, "ins_loc": 2, "core_rem": 100, "core_loc": 1, "lat_ns": 130, "chase_ns": 140}
    good_l = {"ins_rem": 1, "ins_loc": 96, "core_rem": 1, "core_loc": 100, "lat_ns": 80, "chase_ns": 90}
    check(tor.g5_decide(good_r, good_l, 2.5)["outcome"] == "pass", "G5 pass")
    check(tor.g5_decide(good_r, good_l, 1.2)["outcome"] == "latency_only", "G5 latency only")
    check(tor.g5_decide(dict(good_r, ins_rem=80), good_l, 2.5)["outcome"] == "fail", "G5 check 1 (inserts < 90%)")
    check(tor.g5_decide(good_r, dict(good_l, ins_rem=6), 2.5)["outcome"] == "fail", "G5 check 1 (other filter >= 5%)")
    check(tor.g5_decide(dict(good_r, lat_ns=200), good_l, 2.5)["outcome"] == "fail", "G5 check 2 (latency +43%)")
    # G5 pointer chase: counted only in the timed loop (control FIFO), never the whole process
    fifo = ("/x/ctl", "/x/ack")
    real_pmus = tor.read_pmus
    tor.read_pmus = lambda root=None: pmus
    try:
        for core, tier in ((True, None), (False, "rem"), (False, "loc")):
            c = tor.chase_perf_cmd(1, 1000, tier, core, "/x/out.csv", fifo)
            check(c[c.index("-D") + 1] == "-1" and c[c.index("--control") + 1] == "fifo:/x/ctl,/x/ack",
                  f"chase perf must start disabled with the control FIFO ({tier or 'core'}): {c}")
            check(c[-1] == "/x/ctl,/x/ack" and c[-4].endswith("chase"), f"chase must get the FIFO spec: {c[-4:]}")
    finally:
        tor.read_pmus = real_pmus
    # per-array summary and variant
    rows = [{"label": f"only_{a}_remote", "filter": "rem", "aol": str(x), "lat": str(2 * x), "mlp": "2"}
            for a, x in (("codes", 10), ("neighbors", 20), ("offsets", 30)) for _ in range(2)]
    s = tor.arrays_summary(rows, {"outcome": "pass"})
    check(s["variant"] == "aol" and s["arrays"]["neighbors"]["aol_rem"] == 20 and s["arrays"]["codes"]["rounds"] == 2,
          "arrays summary (pass)")
    check(tor.arrays_summary(rows, {"outcome": "latency_only"})["variant"] == "lat", "variant lat")
    check(tor.arrays_summary(rows, {"outcome": "fail", "reason": "x"})["variant"] == "none", "variant none on fail")
    check(tor.arrays_summary(rows[:2], {"outcome": "pass"})["variant"] == "none", "variant none on missing arrays")
    return "sysfs encodings (= perfmon FILTER1 0x40433), event list, perf stat parser, derived lat/MLP/AOL/ns, G5 outcomes, C_TOR variant"


def t_campaign(out):
    """T15: aggregation math; synthetic campaigns end to end (analysis, summary, figures, aggregate)."""
    import pandas as pd
    import aggregate as ag
    f1 = pd.DataFrame({"config": ["a", "a"], "policy": ["H", "M"], "budget_pct": [1, 1], "headroom": [0.2, 0.4],
                       "headroom_se": [0.01, 0.01]})
    f2 = f1.assign(headroom=[0.4, 0.4])
    by, agg = ag.aggregate_table({"c1": f1, "c2": f2})
    a = agg.set_index("policy")
    check(len(by) == 4 and set(by.campaign) == {"c1", "c2"}, "by-campaign rows")
    check(abs(a.loc["H", "headroom"] - 0.3) < 1e-12 and abs(a.loc["H", "headroom_se"] - 0.1) < 1e-12
          and a.loc["M", "headroom_sd"] == 0 and a.loc["H", "campaigns"] == 2, f"aggregate {agg}")
    # end to end on the tiny fixture
    fix = os.environ["FIXTURES"]
    sys.path.insert(0, HERE)
    import test_analysis as ta
    import analysis as an
    import figures as fg
    root = os.path.join(out, "e2e")
    subprocess.run(["rm", "-rf", root])
    res, data, traces = (os.path.join(root, x) for x in ("results", "data", "traces"))
    an.RES = res
    an.wl.DATA_ROOT = data
    os.environ["TRACE_DIR"] = traces
    os.makedirs(traces)
    cfgs = ("sift_r90", "gist_r90")
    for cfg in cfgs:
        os.symlink(os.path.join(fix, "tiny", "trace"), os.path.join(traces, cfg))
    for w in ("sift", "gist"):
        g = os.path.join(data, "prep", f"graph_{w}")
        os.makedirs(g)
        np.save(os.path.join(g, "indegree0.npy"), np.load(os.path.join(fix, "tiny", "graph", "indegree0.npy")))
    tor_json = os.path.join(root, "tor_arrays.json")
    json.dump({"variant": "aol", "arrays": {a: {"aol_rem": x, "lat_rem": 2 * x, "mlp_rem": 2.0}
                                            for a, x in (("codes", 10), ("neighbors", 20), ("offsets", 30))}},
              open(tor_json, "w"))
    rng = np.random.default_rng(0)
    # earlier campaigns (results/campaigns/<c>/<cfg>) and final-run repetitions (results/final/<cfg>/rep<k>)
    for camp in ("c1", "c2", "rep1", "rep2"):
        cdir = an.wl.campaign_dir(camp, res)
        os.makedirs(cdir)
        json.dump({"outcome": "pass", "chase_local": {"chase_ns": 90.0}, "chase_remote": {"chase_ns": 140.0}},
                  open(os.path.join(cdir, "G5.json"), "w"))
        for cfg in cfgs:
            C = an.wl.config_dir(camp, cfg, res)
            os.makedirs(C)
            r, sig = ta.run_tiny(fix, os.path.join(root, "w", camp, cfg),
                                 calib=ta.synth_calib(os.path.join(root, f"calib_{camp}_{cfg}.csv")), tor=tor_json)
            check(r.returncode == 0, f"signals: {r.stderr[-300:]}")
            subprocess.run(f"gzip -c {sig} > {C}/signals.csv.gz", shell=True, check=True)
            subprocess.run(["cp", sig + ".manifest.json", os.path.join(C, "signals.manifest.json")], check=True)
            subprocess.run(["cp", tor_json, os.path.join(C, "tor_arrays.json")], check=True)
            json.dump({"period": 100, "nq": 10, "throttle_events": 0, "lost_events": 0},
                      open(os.path.join(C, "pebs_summary.json"), "w"))
            runs = []
            for rnd in range(3):
                runs += [{"round": rnd, "policy": "local", "budget_pct": None, "mean_us": 100 + rng.normal()},
                         {"round": rnd, "policy": "remote", "budget_pct": None, "mean_us": 200 + rng.normal()}]
                for p, base in (("H", 190), ("C_proxy", 189), ("M", 188), ("C_cal", 186), ("C_TOR", 187)):
                    for b in (1, 5, 10):
                        runs.append({"round": rnd, "policy": p, "budget_pct": b, "mean_us": base - 5 * b + rng.normal()})
            pr = pd.DataFrame(runs)
            pr["p50_us"], pr["p99_us"] = pr.mean_us, pr.mean_us * 1.5
            pr.to_csv(os.path.join(C, "placement_runs.csv"), index=False)
            cnt = []
            for lab, cyc, st in (("local", 1000, 200), ("remote", 1500, 700), ("only_codes_remote", 1200, 400)):
                cnt.append({"run_id": f"{cfg}_r0_{lab}_CORE_A", "group": "CORE_A", "nq": 10, "cycles": cyc,
                            "cycle_activity.stalls_l3_miss": st, "mem_load_l3_miss_retired.remote_dram": 300,
                            "mem_load_l3_miss_retired.local_dram": 1})
                cnt.append({"run_id": f"{cfg}_r0_{lab}_CORE_B", "group": "CORE_B", "nq": 10, "cycles": cyc,
                            an.A1: 100, an.A2: 300, an.A3: 10})
            pd.DataFrame(cnt).to_csv(os.path.join(C, "counters.csv"), index=False)
            pd.DataFrame([{"label": "remote", "filter": "rem", "lat": 300, "mlp": 2, "aol": 150, "lat_ns": 120}]).to_csv(
                os.path.join(C, "tor.csv"), index=False)
            written = an.config_outputs(camp, cfg)
            check(len(written) >= 12, f"{camp}/{cfg}: only {written}")
            # rank-only C_TOR_aol (M x AOL_rem) next to the placed C_TOR: Spearman and top-k vs M and C_cal
            ra = pd.read_csv(os.path.join(C, "out", "rank_agreement.csv"))
            pairs = {frozenset((x, y)) for x, y in zip(ra.signal_a, ra.signal_b)}
            for t in ("C_TOR", "C_TOR_aol"):
                for o in ("M", "C_cal"):
                    check(frozenset((t, o)) in pairs, f"rank_agreement lacks ({t}, {o})")
            check({"jaccard_top1", "jaccard_top5", "jaccard_top10"} <= set(ra.columns), "rank_agreement top-k columns")
            for f_ in ("captured_share.csv", "headroom.csv", "latency.csv"):
                if os.path.exists(os.path.join(C, "out", f_)):
                    check("C_TOR_aol" not in open(os.path.join(C, "out", f_)).read(), f"C_TOR_aol must be rank-only ({f_})")
        an.summary(camp)
        summ = open(os.path.join(cdir, "SUMMARY.md")).read()
        for k in ("**2. Pointer chase.**", "**4. Cost per miss.**", "**10. Headroom", "**13. PEBS validation.**",
                  "**14. Trace validation.**"):
            check(k in summ, f"SUMMARY.md lacks {k}")
    figs = os.path.join(root, "figures")
    fg.main(["--src", os.path.join(res, "campaigns", "c1", "csv"), "--out", figs])
    pdfs = glob.glob(os.path.join(figs, "*", "*.pdf"))
    pngs = glob.glob(os.path.join(figs, "*", "*.png"))
    check(len(pdfs) >= 12 and len(pdfs) == len(pngs), f"figures: {len(pdfs)} pdf, {len(pngs)} png")
    for args, csv_dir, ids in ((["--legacy"], os.path.join(res, "csv"), {"c1", "c2"}),
                               ([], os.path.join(res, "final", "csv"), {"rep1", "rep2"})):
        ag.main(["--root", res] + args)
        hd = pd.read_csv(os.path.join(csv_dir, "headroom.csv"))
        check((hd.campaigns == 2).all() and "headroom_sd" in hd, f"aggregated headroom ({csv_dir})")
        hb = pd.read_csv(os.path.join(csv_dir, "headroom_by_campaign.csv"))
        check(set(hb.campaign) == ids, f"aggregate {csv_dir}: campaigns {set(hb.campaign)}, expected {ids}")
        rs = pd.read_csv(os.path.join(csv_dir, "ranking_stability.csv"))
        check(len(rs) == 10 and np.allclose(rs.spearman.dropna(), 1.0), f"ranking stability {rs}")
    return (f"aggregation mean/se/sd; 2 synthetic campaigns and 2 synthetic final-run repetitions x 2 configs "
            f"through analysis (outputs 2-14), SUMMARY.md, {len(pdfs)} figures (PDF+PNG), aggregate (both layouts) "
            f"and ranking stability")


def main():
    which, out = sys.argv[1], sys.argv[2]
    msg = {"workloads": t_workloads, "scheduler": t_scheduler, "tor": t_tor, "campaign": t_campaign}[which](out)
    if FAILS:
        print("FAIL: " + "; ".join(FAILS))
        return 1
    print("OK: " + msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
