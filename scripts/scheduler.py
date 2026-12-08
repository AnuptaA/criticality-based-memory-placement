#!/usr/bin/env python3
"""Experiment scheduler: a prep lane and a measurement lane with step classes.

Step classes
  A  deterministic prep, no hardware measurement (ground truth, ef selection,
     traces, index builds, parsing, signals, analysis, figures). Run in the
     prep lane, several at a time, never while a class C step runs.
  B  sampling counts (PEBS). Measurement lane; class A jobs may continue but
     are confined to node 1's cores while a B step runs.
  C  timing and counter ratios (G5/pointer chase, calibration, counter runs,
     placement rounds). Measurement lane, one at a time, machine quiet: the
     prep lane is paused (SIGSTOP to every prep process group, then checked
     that no prep process is runnable) and resumed (SIGCONT) afterwards.

Dependencies are hard, except `soft` ones: a placement step waits for its
configuration's C_TOR and C_core page lists (step ctor; and G5) for at most SOFT_WAIT_MIN
minutes, then runs without them and logs it. The policy set of a configuration is
fixed when its first placement round starts, so C_TOR is never added to an
already-placed configuration within a campaign.

Time guards: a step running longer than 1.5x its estimate logs a warning; at
3x it is killed, logged as failed, and every step depending on it is skipped
(listed in the run log). The driver then continues with the next workload.

Usage (via scripts/run_all.sh):
  run_all.sh [--campaign rep<k>] [--scope main|all] [--dry-run] [--start HH:MM]
             [--setup-minutes 35] [--only STEP] [--prep-jobs N]
  run_all.sh --smoke [--dry-run]     SIFT only, every step at tiny sizes (not results)
"""
import argparse
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import workloads as wl  # noqa: E402

REPO = wl.REPO
SOFT_WAIT_MIN = 30
GATES = {10: "G0", 11: "G1", 12: "G2", 13: "G3", 14: "G4"}  # stop the run (G5 never stops)
WARN_FACTOR, KILL_FACTOR = 1.5, 3.0

# Estimated minutes per step kind and workload family (basis: earlier runs on
# the same machine type; see docs/RUNBOOK.md). Keys: (kind, family).
EST = {
    ("index", "gist"): 6,
    ("prepare", "zipf"): 1,
    ("gt", "sift"): 2, ("gt", "gist"): 13, ("gt", "zipf"): 3,
    ("ef", "sift"): 3, ("ef", "gist"): 6, ("ef", "zipf"): 3,
    ("trace", "sift"): 3, ("trace", "gist"): 10, ("trace", "zipf"): 3,
    ("graph", "sift"): 1, ("graph", "gist"): 2, ("graph", "zipf"): 1,
    ("g5", None): 10,
    ("pebs", "sift"): 25, ("pebs", "gist"): 85, ("pebs", "zipf"): 25,  # pilot + main run + parsing
    ("calib", "sift"): 5, ("calib", "gist"): 13, ("calib", "zipf"): 5,
    ("counters", "sift"): 10, ("counters", "gist"): 18, ("counters", "zipf"): 10,  # incl. C_core's only-a-local runs
    ("signals", "sift"): 3, ("signals", "gist"): 5, ("signals", "zipf"): 3,
    ("ctor", "sift"): 1, ("ctor", "gist"): 1, ("ctor", "zipf"): 1,
    ("place", "sift"): 18, ("place", "gist"): 31, ("place", "zipf"): 18,  # six metrics (incl. C_core)
    ("analysis", "sift"): 3, ("analysis", "gist"): 5, ("analysis", "zipf"): 3,
    ("figures", None): 3, ("aggregate", None): 2,
}
CLASS = {"index": "A", "prepare": "A", "gt": "A", "ef": "A", "trace": "A", "graph": "A",
         "signals": "A", "ctor": "A", "analysis": "A", "figures": "A", "aggregate": "A",
         "pebs": "B", "g5": "C", "calib": "C", "counters": "C", "place": "C"}
SHARED = {"index", "prepare", "gt", "ef", "trace", "graph"}  # class A outputs shared across campaigns
# Smoke run (--smoke): SIFT main only, tiny sizes (2,000 training / 500 evaluation queries, fixed PEBS
# period, 1 calibration round, 1 counter round, 2 placement rounds). Minutes on the server.
# Basis: 10k exact SIFT ground truth 63 s on 6 container cores (shared with the full run; skipped if present);
# ef scan on 2k queries < 30 s; 2k-query trace < 10 s; G5 = 6 chase runs of 2e7 loads (~5 s each) + 2 short
# search runs; placement runs ~5 s each (8 calibration, 10 counter, 34 placement runs).
EST_SMOKE = {"gt": 1, "graph": 1, "ef": 1, "trace": 1, "g5": 2, "pebs": 2, "calib": 1, "counters": 2,
             "signals": 1, "ctor": 1, "place": 3, "analysis": 1, "figures": 1}
SMOKE_TARGET_MIN = 20


class Step:
    def __init__(self, name, kind, cls, est, deps=(), soft=(), config=None, workload=None, args=()):
        self.name, self.kind, self.cls, self.est = name, kind, cls, float(est)
        self.deps, self.soft = list(deps), list(soft)
        self.config, self.workload, self.args = config, workload, list(args)

    def __repr__(self):
        return f"Step({self.name},{self.cls},{self.est})"


def family(w):
    return wl.WORKLOADS[w]["kind"]


def build_steps(scope="all", est_scale=1.0):
    """Step table in priority order (prep and measurement interleaved by config)."""
    steps, seen = [], set()

    def add(name, kind, deps=(), soft=(), config=None, workload=None):
        if name in seen:
            return
        seen.add(name)
        fam = family(workload) if workload else None
        est = EST_SMOKE[kind] if scope == "smoke" else EST[(kind, fam)] * est_scale
        steps.append(Step(name, kind, CLASS[kind], est, deps, soft, config, workload,
                          [x for x in (kind, workload, config) if x]))

    cfgs = wl.configs(scope)
    for c in cfgs:
        w, cid = c["workload"], c["id"]
        base = []
        if family(w) == "gist":
            add(f"index:{w}", "index", workload=w)
            base = [f"index:{w}"]
        if family(w) == "zipf":
            add(f"prepare:{w}", "prepare", workload=w)
            base = [f"prepare:{w}"]
        add(f"gt:{w}", "gt", deps=base, workload=w)
        add(f"graph:{w}", "graph", deps=base, workload=w)
        add(f"ef:{cid}", "ef", deps=[f"gt:{w}"] + base, config=cid, workload=w)
        add(f"trace:{cid}", "trace", deps=[f"ef:{cid}"], config=cid, workload=w)
        if not any(s.kind == "g5" for s in steps):
            add("g5", "g5", deps=["ef:sift_r90"] if any(x["id"] == "sift_r90" for x in cfgs) else [])
        add(f"pebs:{cid}", "pebs", deps=[f"trace:{cid}"], config=cid, workload=w)
        add(f"calib:{cid}", "calib", deps=[f"trace:{cid}"], config=cid, workload=w)
        add(f"counters:{cid}", "counters", deps=[f"calib:{cid}"], config=cid, workload=w)
        add(f"signals:{cid}", "signals", deps=[f"trace:{cid}", f"pebs:{cid}", f"calib:{cid}"],
            config=cid, workload=w)
        add(f"ctor:{cid}", "ctor", deps=[f"signals:{cid}", f"counters:{cid}", "g5"], config=cid, workload=w)
        add(f"place:{cid}", "place", deps=[f"signals:{cid}"], soft=[f"ctor:{cid}"], config=cid, workload=w)
        add(f"analysis:{cid}", "analysis", deps=[f"place:{cid}", f"counters:{cid}", f"graph:{w}"],
            config=cid, workload=w)
    add("figures", "figures", deps=[f"analysis:{c['id']}" for c in cfgs])
    return steps


# --------------------------------------------------------------- dry-run simulation
def simulate(steps, prep_jobs=2, dt_min=0.5, done=(), soft_wait=SOFT_WAIT_MIN):
    """Two-lane simulation. Returns {step: (start, end)} in minutes from 0.

    Measurement lane: serial, B/C steps in table order once hard deps are
    done (placement also waits up to soft_wait minutes for soft deps).
    Prep lane: up to prep_jobs class A jobs at once, in table order; each
    progresses at capacity 1 when no B/C step runs, 0.5 during class B
    (node-1 cores only) and 0 during class C (paused)."""
    by = {s.name: s for s in steps}
    finish = {n: 0.0 for n in done}
    start = {}
    remaining = {s.name: s.est for s in steps if s.name not in finish}
    running_prep, meas, meas_end = [], None, 0.0
    soft_since = {}
    t = 0.0
    guard = 0
    while len(finish) < len(steps):
        guard += 1
        if guard > 10_000_000:
            raise RuntimeError("simulation did not converge (dependency cycle?)")
        if meas is not None and t >= meas_end - 1e-9:
            finish[meas] = meas_end
            meas = None
        for n in list(running_prep):
            if remaining[n] <= 1e-9:
                finish[n] = t
                running_prep.remove(n)

        def ready(s):
            return s.name not in finish and s.name not in start and all(d in finish for d in s.deps)

        if meas is None:
            for s in steps:
                if s.cls == "A" or not ready(s):
                    continue
                if s.soft and not all(d in finish for d in s.soft):
                    t0 = soft_since.setdefault(s.name, t)
                    if t - t0 < soft_wait:
                        continue
                start[s.name] = t
                meas, meas_end = s.name, t + s.est
                break
        cls_now = by[meas].cls if meas else None
        cap = 0.0 if cls_now == "C" else (0.5 if cls_now == "B" else 1.0)
        if cap > 0:
            for s in steps:
                if len(running_prep) >= prep_jobs:
                    break
                if s.cls == "A" and ready(s):
                    start[s.name] = t
                    running_prep.append(s.name)
        for n in running_prep:
            if remaining[n] <= 1e-9:
                continue
            remaining[n] -= cap * dt_min
        if not running_prep and meas is None and len(finish) < len(steps):
            pending = [s for s in steps if s.name not in finish and s.name not in start]
            if not pending:
                break
            if all(not all(d in finish for d in s.deps) for s in pending) and not soft_since:
                missing = {d for s in pending for d in s.deps if d not in by and d not in finish}
                raise RuntimeError(f"unsatisfiable dependencies: {sorted(missing) or 'cycle'}")
        t += dt_min
    return {n: (start.get(n, 0.0), finish[n]) for n in by}


def milestones(times, scope):
    out = {}
    for cid, label in (("sift_r90", "SIFT main"), ("gist_r90", "GIST main")):
        k = f"analysis:{cid}"
        if k in times:
            out[label] = times[k][1]
    out["full campaign" if scope == "all" else "campaign (main scope)"] = max(e for _, e in times.values())
    return out


def fmt_clock(start_hhmm, minutes):
    if not start_hhmm:
        return f"+{int(minutes // 60)}h{int(minutes % 60):02d}"
    t0 = dt.datetime.combine(dt.date.today(), dt.datetime.strptime(start_hhmm, "%H:%M").time())
    t = t0 + dt.timedelta(minutes=minutes)
    day = "" if t.date() == t0.date() else f" (+{(t.date() - t0.date()).days}d)"
    return t.strftime("%H:%M") + day


def dry_run(a):
    steps = build_steps(a.scope)
    setup = a.setup_minutes
    times = simulate(steps, prep_jobs=a.prep_jobs)
    lines = [f"# Plan: campaign {a.campaign}, scope {a.scope}, setup {setup:g} min, prep jobs {a.prep_jobs}",
             "", "Times are wall clock from setup start" + (f" ({a.start})" if a.start else "") + ".",
             "Prep lane runs class A at full speed when the measurement lane is idle, half speed during class B",
             "(node-1 cores only) and is paused during class C. Placement waits up to 30 min for C_TOR and C_core lists.",
             "", "| step | class | deps | est (min) | start | end |", "|---|---|---|---|---|---|",
             f"| setup (tools/setup.sh + tests) | - | - | {setup} | {fmt_clock(a.start, 0)} | "
             f"{fmt_clock(a.start, setup)} |"]
    for s in sorted(steps, key=lambda s: times[s.name][0]):
        st, en = times[s.name]
        dep = ", ".join(s.deps + [f"{x} (soft)" for x in s.soft]) or "-"
        lines.append(f"| {s.name} | {s.cls} | {dep} | {s.est:g} | {fmt_clock(a.start, setup + st)} | "
                     f"{fmt_clock(a.start, setup + en)} |")
    if a.smoke:
        total = max(e for _, e in times.values())
        lines += ["", f"Smoke run: about {total:.0f} min (target < {SMOKE_TARGET_MIN} min); outputs in "
                  "results/campaigns/smoke/ (not results, excluded from aggregation)."]
    else:
        lines += ["", "Milestones (from setup start):"]
        for k, v in milestones(times, a.scope).items():
            lines.append(f"- {k}: {fmt_clock(a.start, setup + v)} ({(setup + v) / 60:.1f} h after setup start)")
        sm = max(e for _, e in simulate(build_steps("smoke"), prep_jobs=a.prep_jobs).values())
        lines.append(f"- optional smoke run before the campaign (`scripts/run_all.sh --smoke`): ~{sm:.0f} min, "
                     "not included above")
    text = "\n".join(lines) + "\n"
    print(text)
    if a.write_runbook:
        update_runbook(text, "smoke" if a.smoke else "plan")
    return 0


def update_runbook(text, which="plan"):
    path = os.path.join(REPO, "docs", "RUNBOOK.md")
    tag = "dry-run plan" if which == "plan" else "smoke plan"
    begin, end = f"<!-- {tag}: begin -->", f"<!-- {tag}: end -->"
    doc = open(path).read() if os.path.exists(path) else ""
    block = f"{begin}\n{text}{end}"
    if begin in doc and end in doc:
        doc = doc[:doc.index(begin)] + block + doc[doc.index(end) + len(end):]
    else:
        title = ("Planned schedule (`scripts/run_all.sh --dry-run`)" if which == "plan"
                 else "Smoke run plan (`scripts/run_all.sh --smoke --dry-run`)")
        doc = doc.rstrip() + f"\n\n## {title}\n\n" + block + "\n"
    with open(path, "w") as f:
        f.write(doc)


# --------------------------------------------------------------- execution
class Runner:
    """Runs the step table. Commands: scripts/steps.sh KIND [WORKLOAD] [CONFIG]."""

    def __init__(self, a, steps):
        self.a, self.steps = a, steps
        self.by = {s.name: s for s in steps}
        self.res = os.environ.get("RESULTS_DIR", os.path.join(REPO, "results"))
        self.camp = wl.campaign_dir(a.campaign, self.res)
        self.ck_shared = os.path.join(self.res, ".checkpoints", "shared")
        self.ck_camp = os.path.join(self.res, ".checkpoints", a.campaign)
        for d in (self.camp, self.ck_shared, self.ck_camp):
            os.makedirs(d, exist_ok=True)
        self.log_path = os.path.join(self.res, "run_log.md")
        self.prep = {}  # name -> Popen (own session/process group)
        self.paused = False
        self.confined = False
        self.failed, self.skipped = set(), set()
        self.soft_since = {}
        self.gate = None
        self.cmd = a.step_cmd or [os.path.join(REPO, "scripts", "steps.sh")]

    # bookkeeping
    def ck(self, s):
        shared = s.kind in SHARED and not self.a.smoke  # smoke never reuses or creates shared checkpoints
        return os.path.join(self.ck_shared if shared else self.ck_camp, s.name.replace(":", "_") + ".done")

    def is_done(self, s):
        return os.path.exists(self.ck(s))

    def log(self, msg):
        line = f"- {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} [{self.a.campaign}] {msg}"
        print(line, flush=True)
        with open(self.log_path, "a") as f:
            f.write(line + "\n")

    def env(self, s):
        e = dict(os.environ, CAMPAIGN=self.a.campaign, CAMPAIGN_DIR=self.camp, STEP=s.name, STEP_EST_MIN=str(s.est))
        if s.config:
            e["CONFIG"] = s.config
        if s.workload:
            e["WORKLOAD"] = s.workload
        if self.a.smoke:
            e["SMOKE"] = "1"
        return e

    # prep-lane control
    def prep_pids(self):
        pids = []
        for p in self.prep.values():
            try:
                out = subprocess.run(["ps", "-o", "pid=,stat=", "-g", str(p.pid)], capture_output=True, text=True)
                pids += [line.split() for line in out.stdout.strip().splitlines() if line.strip()]
            except OSError:
                pass
        return pids

    def pause_prep(self, why):
        if not self.prep or self.paused:
            return
        for p in self.prep.values():
            try:
                os.killpg(p.pid, signal.SIGSTOP)
            except ProcessLookupError:
                pass
        for _ in range(50):
            running = [pid for pid, st in self.prep_pids() if st.startswith("R")]
            if not running:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError(f"prep processes still runnable after SIGSTOP: {running}")
        self.paused = True
        self.paused_at = time.time()
        self.log(f"prep lane paused ({len(self.prep)} job(s): {', '.join(self.prep)}) for {why}")

    def resume_prep(self):
        if not self.paused:
            return
        # time spent paused does not count towards a prep job's time guard or duration
        dt = time.time() - getattr(self, "paused_at", time.time())
        for p in self.prep.values():
            p.t0 += dt
            try:
                os.killpg(p.pid, signal.SIGCONT)
            except ProcessLookupError:
                pass
        self.paused = False
        self.log("prep lane resumed")

    def set_prep_affinity(self, node1_only):
        cpus = self.a.node1_cpus if node1_only else self.a.all_cpus
        if not cpus:
            return
        for pid, _ in self.prep_pids():
            subprocess.run(["taskset", "-a", "-p", "-c", cpus, pid], capture_output=True)
        self.confined = node1_only
        jobs = ", ".join(self.prep) or "none running"
        self.log(f"prep lane confined to node-1 cores ({cpus}); overlapping prep jobs: {jobs}" if node1_only
                 else "prep lane on all cores")

    def start_prep(self, s):
        pre = ["taskset", "-c", self.a.node1_cpus] if self.confined and self.a.node1_cpus else []
        self.log(f"start {s.name} (class A, est {s.est:g} min)")
        p = subprocess.Popen(pre + self.cmd + s.args, env=self.env(s), start_new_session=True,
                             stdout=open(self.step_log(s), "a"), stderr=subprocess.STDOUT)
        p.t0, p.step, p.warned = time.time(), s, False
        self.prep[s.name] = p

    def step_log(self, s):
        d = os.path.join(self.res, "logs", self.a.campaign)
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, s.name.replace(":", "_") + ".log")

    def finish(self, s, rc, elapsed):
        mins = elapsed / 60
        if rc == 0:
            open(self.ck(s), "w").write(json.dumps({"minutes": round(mins, 2), "est": s.est}) + "\n")
            self.log(f"done {s.name} in {mins:.1f} min (est {s.est:g})")
        else:
            self.failed.add(s.name)
            self.log(f"FAILED {s.name} (rc {rc}) after {mins:.1f} min; log {os.path.relpath(self.step_log(s), REPO)}")
            if rc in GATES:
                self.gate = (GATES[rc], s.name)
                self.log(f"GATE {GATES[rc]} at {s.name}: stopping; see results/gates/ and the step log")
            self.skip_dependents(s.name)

    def skip_dependents(self, name):
        changed = True
        while changed:
            changed = False
            for s in self.steps:
                if s.name in self.skipped or self.is_done(s):
                    continue
                if any(d in self.failed or d in self.skipped for d in s.deps):
                    self.skipped.add(s.name)
                    changed = True
        if self.skipped:
            self.log(f"skipped (dependency failed): {', '.join(sorted(self.skipped))}")

    def guard(self, s, t0, proc):
        el = (time.time() - t0) / 60
        if el > WARN_FACTOR * s.est and not getattr(proc, "warned", False):
            proc.warned = True
            self.log(f"WARN {s.name} at {el:.1f} min exceeds 1.5x its estimate ({s.est:g} min)")
        if el > KILL_FACTOR * s.est:
            self.log(f"KILL {s.name} at {el:.1f} min (3x estimate {s.est:g} min)")
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            return True
        return False

    def poll_prep(self):
        for name, p in list(self.prep.items()):
            killed = self.guard(p.step, p.t0, p) if not self.paused else False
            rc = p.poll()
            if rc is not None or killed:
                p.wait()
                del self.prep[name]
                self.finish(p.step, rc if not killed else -9, time.time() - p.t0)

    def ready(self, s):
        if self.is_done(s) or s.name in self.failed or s.name in self.skipped:
            return False
        if s.name in self.prep:
            return False
        return all(self.is_done(self.by[d]) if d in self.by else True for d in s.deps)

    def run_measurement(self, s):
        if s.cls == "C":
            self.pause_prep(s.name)
        else:
            self.set_prep_affinity(True)
        self.log(f"start {s.name} (class {s.cls}, est {s.est:g} min)")
        t0 = time.time()
        p = subprocess.Popen(self.cmd + s.args, env=self.env(s), start_new_session=True,
                             stdout=open(self.step_log(s), "a"), stderr=subprocess.STDOUT)
        killed = False
        while p.poll() is None:
            if self.guard(s, t0, p):
                killed = True
                break
            if s.cls == "B":
                self.poll_prep()
                self.launch_prep()
            time.sleep(self.a.poll)
        p.wait()
        self.finish(s, -9 if killed else p.returncode, time.time() - t0)
        if s.cls == "C":
            self.resume_prep()
        else:
            self.set_prep_affinity(False)
        if s.kind in ("place", "analysis") and not self.a.no_push and not self.a.smoke:
            subprocess.run([os.path.join(REPO, "tools", "git_push.sh"), f"results: {s.name} ({self.a.campaign})"],
                           capture_output=True)

    def launch_prep(self):
        if self.paused:
            return
        for s in self.steps:
            if len(self.prep) >= self.a.prep_jobs:
                break
            if s.cls == "A" and self.ready(s):
                self.start_prep(s)

    def next_measurement(self):
        now = time.time()
        for s in self.steps:
            if s.cls == "A" or not self.ready(s):
                continue
            if s.soft:
                pending = [d for d in s.soft if d in self.by and not self.is_done(self.by[d])
                           and d not in self.failed and d not in self.skipped]
                if pending:
                    t0 = self.soft_since.setdefault(s.name, now)
                    if now - t0 < SOFT_WAIT_MIN * 60 * self.a.soft_scale:
                        continue
                    self.log(f"{s.name}: waited {SOFT_WAIT_MIN} min for {', '.join(pending)}; "
                             "running without C_TOR (it joins from the next configuration or campaign)")
                    open(os.path.join(self.camp, f"{s.config}.no_ctor"), "w").write("timeout\n")
            return s
        return None

    def run(self):
        self.log(f"run_all start: scope {self.a.scope}, {len(self.steps)} steps")
        while True:
            self.poll_prep()
            if self.gate:
                for p in list(self.prep.values()):
                    p.wait()
                self.poll_prep()
                self.log(f"run_all stopped at gate {self.gate[0]} ({self.gate[1]})")
                return {v: k for k, v in GATES.items()}[self.gate[0]]
            self.launch_prep()
            s = self.next_measurement()
            if s is not None:
                self.run_measurement(s)
                continue
            pending = [x for x in self.steps if not self.is_done(x) and x.name not in self.failed
                       and x.name not in self.skipped]
            if not pending and not self.prep:
                break
            if not self.prep and not any(self.ready(x) for x in pending) and not self.soft_since:
                self.log(f"stuck: no runnable step; pending {[x.name for x in pending]}")
                return 1
            time.sleep(self.a.poll)
        self.log(f"run_all finished: {len(self.failed)} failed, {len(self.skipped)} skipped")
        return 1 if self.failed else 0


def cpu_lists():
    try:
        n1 = open("/sys/devices/system/node/node1/cpulist").read().strip()
    except OSError:
        n1 = ""
    return n1, f"0-{os.cpu_count() - 1}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", default="rep1",
                    help="rep<k> = repetition k of the final run, written to results/final/<config>/rep<k>/ "
                         "(other ids: results/campaigns/<id>/)")
    ap.add_argument("--scope", choices=["main", "all", "smoke"], default="all")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--start", help="setup start time HH:MM for the printed plan")
    ap.add_argument("--setup-minutes", type=float, default=35)
    ap.add_argument("--write-runbook", action="store_true", help="dry-run: write the plan into docs/RUNBOOK.md")
    ap.add_argument("--prep-jobs", type=int, default=2)
    ap.add_argument("--only", help="run only these steps (comma-separated names); deps must be done")
    ap.add_argument("--poll", type=float, default=2.0)
    ap.add_argument("--soft-scale", type=float, default=1.0, help=argparse.SUPPRESS)  # tests
    ap.add_argument("--step-cmd", nargs="+", help=argparse.SUPPRESS)  # tests: replace scripts/steps.sh
    ap.add_argument("--steps-json", help=argparse.SUPPRESS)  # tests: custom step table
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--smoke", action="store_true",
                    help="SIFT only, every step at tiny sizes, into results/campaigns/smoke/ (not results)")
    a = ap.parse_args(argv)
    if a.smoke:
        a.campaign, a.scope, a.setup_minutes = "smoke", "smoke", 0
    a.node1_cpus, a.all_cpus = cpu_lists()
    if a.steps_json:
        steps = [Step(**d) for d in json.load(open(a.steps_json))]
    else:
        steps = build_steps(a.scope)
    if a.only:
        keep = set(a.only.split(","))
        steps = [s for s in steps if s.name in keep]
    if a.dry_run:
        return dry_run(a)
    return Runner(a, steps).run()


if __name__ == "__main__":
    sys.exit(main())
