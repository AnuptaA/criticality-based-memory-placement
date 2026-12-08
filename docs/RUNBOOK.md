# Runbook

How to run the full pipeline on the measurement server (Dell c6420: 2x Xeon Gold 6142, Ubuntu 22.04, Linux 5.15). Run everything inside `tmux new -s run`.

## 0. Before cloning

- **Deploy key** with write access: put it at `~/.ssh/hnsw_deploy`, then add to `~/.ssh/config`:
  ```
  Host github.com
    IdentityFile ~/.ssh/hnsw_deploy
    IdentitiesOnly yes
  ```
  Then run `ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts` and check with `ssh -T git@github.com`. Pushes never prompt; a failed push only warns, and commits stay local.
- **Disk:** run `df -h ~`.
  - Needs ≥ 60 GB free: GIST alone takes ~6 GB of data plus a ~4 GB index, and PEBS perf.data runs several GB each.
  - Otherwise use the spare disk: `sudo /usr/local/etc/emulab/mkextrafs.pl /mydata && sudo chown $USER /mydata`, then `echo 'export DATA_ROOT=/mydata' >> ~/.bashrc`, and open a new shell.

## 1. Setup and tests

| # | Command | Duration | Notes |
|---|---|---|---|
| 1 | `git clone git@github.com:AnuptaA/criticality-based-memory-placement.git ~/repo && cd ~/repo` | 1 min | |
| 2 | `tools/setup.sh 2>&1 \| tee ~/setup.log` | ~35 min | See the step list below. Idempotent, so re-run after a failure. |
| 3 | `tests/run_all.sh 2>&1 \| tee ~/tests.log` | ~10 min | Must show 0 failed. On the server, PMU/NUMA tests run their server halves. A failure is gate **G4**. |
| 4 | `scripts/run_all.sh --dry-run --start HH:MM --write-runbook` | 1 s | Prints the plan with milestone times from the setup start (it also fills the "Planned schedule" section below). |
| 5 | `scripts/run_all.sh --smoke 2>&1 \| tee -a ~/smoke.log` | ~17 min (< 20) | Smoke run: every step for SIFT at tiny sizes (§6). Read `results/campaigns/smoke/SUMMARY.md` and the step logs, and fix anything that failed before the campaign. Its outputs are not results. |
| 6 | `scripts/run_all.sh --campaign c1 --scope all 2>&1 \| tee -a ~/run_all.log` | see plan | One full campaign. |

Setup steps (step 2), in order:
1. Packages, including `linux-tools-$(uname -r)` for perf.
2. FAISS clean + trace trees, built at the same opt level: AVX2, `libfaiss_avx2.a`.
3. Programs.
4. SIFT1M download (FTP, size-checked).
5. SIFT index, multi-threaded; the manifest records threads and SHA-256.
6. GIST1M download (2.7 GB, size-checked).
7. Environment record.
8. Machine settings.

Single steps: `tools/setup.sh --only gist`.

**Data sources:** `ftp://ftp.irisa.fr/local/texmex/corpus/{sift,gist}.tar.gz`. If FTP is blocked, copy the files into `$DATA_ROOT/data/sift/` and `$DATA_ROOT/data/gist_dl/gist/` by another route; setup only checks their sizes.

## 2. Machine settings and hygiene

`tools/machine_settings.sh` is run by setup and before timed work. It sets, and verifies:
- THP `never`;
- `kernel.numa_balancing=0`;
- `perf_event_paranoid=-1`;
- `kernel.perf_cpu_time_max_percent=0` (from c2 on; the kernel then no longer lowers `perf_event_max_sample_rate`). The kernel refuses writes to the rate while this is 0, so the script sets the rate to 100000 under the default (25) first, then sets 0, and verifies both;
- the performance governor.

Searches run on node 0's CPUs (`numactl --cpunodebind=0`); tools run on node 1.

Rules:
- Never two timed steps at once.
- No builds or downloads during timed steps.
- The scheduler enforces both (below). Don't start other work by hand while `run_all.sh` runs a class B or C step.

## 3. The scheduler

`scripts/run_all.sh` (implemented in `scripts/scheduler.py`, steps in `scripts/steps.sh`) runs two lanes.

**Step classes:**
- **A, prep.** Deterministic, no hardware measurement: index build, Zipf generation, exact ground truth, ef selection, traces, graph dump, PEBS parsing, signals, analysis, figures. Several run at once (`--prep-jobs`, default 2), each in its own process group.
- **B, sampling counts (PEBS).** Measurement lane. While a B step runs, prep jobs are confined to node-1 cores (`taskset`), and the log records which prep jobs overlapped.
- **C, timing and counter ratios.** G5 and the pointer chase, calibration, counter runs, placement rounds. One at a time, with the machine quiet: the prep lane is paused (SIGSTOP to every prep process group, checked that none is runnable), then resumed (SIGCONT). Every pause and resume is logged.

**Order:**
- Configurations in priority order: SIFT main → GIST main → Zipf 0.99, 0.8, 0.6 → SIFT recall 0.80, 0.95.
- Prep runs ahead in the same priority order.
- Measurement steps start as soon as their inputs exist.

**C_TOR wait:**
- A configuration's placement step waits up to 30 min for G5 and that configuration's C_TOR page lists.
- After that it runs without C_TOR and logs it. C_TOR then joins from the next configuration or campaign.
- A configuration whose placement has started never gets C_TOR added within the same campaign.

**Time guards:**
- A step at 1.5× its estimate logs a warning.
- At 3× it is killed and logged as failed; its dependents are skipped and listed. The driver continues with the next workload.
- A placement run taking more than 2× the median run is logged.
- If rounds run slow, ablation configurations (never the main ones) may drop from 10 to 6 rounds, and this is logged.

**Campaigns:**
- `--campaign ID` writes measured outputs to `results/campaigns/ID/`.
- Class A outputs (indexes, ground truth, ef choices, traces) are shared across campaigns and keyed by index SHA-256. A repeat campaign reruns every class B and C step, including PEBS.
- `--scope main` runs SIFT and GIST main only.

**Checkpoints and resume:**
- Finished steps write `results/.checkpoints/shared/<step>.done` (class A, shared) or `results/.checkpoints/<campaign>/<step>.done`.
- Re-running the same command resumes. To redo a step, delete its checkpoint.
- `--only STEP[,STEP]` runs just those steps; their dependencies must already be done.

**Logs:**
- `results/run_log.md`: factual, committed and pushed. Step, start/end, outcome, pauses, warnings, fixes.
- `results/logs/<campaign>/<step>.log`: full output per step.
- Results are pushed after each placement and analysis step (`tools/git_push.sh`, which refuses files > 50 MB).

## 4. Gates

Exit codes: G0=10, G1=11, G2=12, G3=13, G4=14; SKIP=77. A step exiting with a G0–G4 code stops `run_all.sh` with that code (running prep jobs finish first). The report is in `results/gates/` and the run log. Fix the cause, then re-run the same command to resume. Other step failures don't stop the run: their dependents are skipped and listed, and the driver continues.

- **G0, index sanity:** the index SHA-256 differs from the one the configuration's ef was selected on (checked at the start of each PEBS step), or recall@10 differs from the index manifest (test T1). Stop.
- **G1, perf:**
  - The control-FIFO probe fails (counters must be limited to the search window), or a required core or PEBS event is missing.
  - Stop and report. With approval, `PERF_ALLOW_MISSING=1` covers missing uncore events only.
- **G2, PEBS tuning:**
  - Stops only if even the top 10% of pages by pilot sample count cannot reach 50 samples within the ~45 min cap.
  - Every PEBS run is validated: N × samples vs counted `remote_dram`; no throttling; lost samples ≤ 0.01% of recorded samples. A main run outside this gets one corrective run within the 50-min main-run cap (the tuning cap above stays ~45 min).
  - `results/gates/G2_<config>.md` is written on every path (pass, corrective run, stop). It records the boundary samples, throttle events, the lost count and fraction, and `perf_event_max_sample_rate` at the start and end of the step against the planned sample rate.
- **G3, placement:** any page on the wrong node after placement, or drift during a run (`hnsw_run` exit 3). Stop.
- **G4, tests:** any test failure or implausible result. Stop.
- **G5, TOR counters (non-blocking, automatic fallback):**
  - Runs once per session before the first counter run. Pointer chase with its buffer on node 1, then node 0, CPU on node 0. Every chase run is counted in its timed loop only (perf control FIFO); the buffer setup and warm-up are outside the window.
  - Check 1: remote-filter inserts ≥ 90% of the chase's L3 misses, and local-filter inserts < 5% (mirror for the local chase).
  - Check 2: remote-filter ΣT1/ΣI in ns within ±30% of the chase's measured remote latency.
  - Then MLP_tor vs core MLP on the SIFT all-remote search.
  - **Pass** (checks hold, MLP_tor ≥ 1.5): C_TOR uses AOL_rem.
  - **Latency only** (MLP_tor < 1.5): C_TOR uses lat_rem.
  - **Fail:** C_TOR is dropped and the run continues with four signals.
  - Written to `results/gates/G5.md` and the run log; the run never waits.
- **Timing CV:** CV ≥ 3% across rounds for a bound is recorded and the run continues (no automatic rerun).

**Basis for the step estimates** (`EST` in `scripts/scheduler.py`): durations measured on the same machine type with the same binaries:
- SIFT: 100k-query trace ~3 min; remote-miss PEBS run ~10 min plus ~10 min parsing; 470 placement runs in ~75 min.
- GIST: index build ~4 min; 20k-query exact kNN 7 min; PEBS run 79 min plus 30 min parsing; 310 placement runs in 46 min; 20k-query calibration 12 min.
- Scaled to the per-step query counts and run counts here. Class A estimates assume a step runs alone; the dry run halves prep speed during class B and stops it during class C.

## 5. Repeat campaigns

`scripts/run_all.sh --campaign c2 --scope main` (or `--scope all`), then `python3 scripts/aggregate.py` for per-campaign values, mean, spread and ranking stability. See [OUTPUTS.md](OUTPUTS.md).

## 6. Smoke run (`scripts/run_all.sh --smoke`)

A pipeline check before the first campaign: SIFT main (`sift_r90`) only, through every step at tiny sizes.

**Steps:** ground truth, ef selection (writes `configs.csv`), trace, G5 with the pointer chase, PEBS, calibration, core and TOR counters, signals, C_TOR, page lists, placement, analysis, figures.

**Sizes:**

| Item | Size |
|---|---|
| ef selection | 2,000 training queries |
| Trace | 2,000 training queries |
| PEBS | fixed period N = 500 (`SMOKE_N`), 2,000 training queries; no tuning and no 50-sample check, so G2 cannot fire |
| Calibration | 1 round × 8 placements, 2,000 training queries |
| Counters | 1 round × 5 placements (core + TOR), 2,000 training queries |
| G5 pointer chase | 2·10⁷ loads per run |
| Placement | 2 rounds × (H, C_proxy, M, C_cal, C_TOR at 1/5/10% + bounds), 500 evaluation queries, warm-up 500 training queries |

**Target:** under 20 minutes. `scripts/run_all.sh --smoke --dry-run` prints the plan.

**Isolation:** everything goes to the `smoke` campaign and never touches shared or campaign outputs:
- `results/campaigns/smoke/`: ef choice, `configs.csv`, gate reports, analysis CSVs, `SUMMARY.md`, figures;
- `results/.checkpoints/smoke/`, `results/logs/smoke/`;
- `$DATA_ROOT/{traces,prep}/smoke/` and `$DATA_ROOT/campaigns/smoke/`.

Exceptions: the exact ground truth (`gt/train10k.npy`) and the graph dump are written to their shared locations. They are deterministic inputs and are reused, not results.

**Not results:**
- These paths are gitignored and never pushed.
- `scripts/aggregate.py` skips the `smoke` campaign, and `results/SUMMARY.md` is not touched.
- Lines in `results/run_log.md` are tagged `[smoke]`.
- To rerun from scratch: `rm -rf results/campaigns/smoke results/.checkpoints/smoke results/logs/smoke $DATA_ROOT/{traces,prep,campaigns}/smoke`.

**Failures:** a failing smoke step names the problem without costing campaign time. Gates behave as in a campaign (G0, G1 and G3 stop the run; G5 falls back). Steps after a failed one are skipped and listed.

## Planned schedule (`scripts/run_all.sh --dry-run`)

<!-- dry-run plan: begin -->
# Plan: campaign c1, scope all, setup 35 min, prep jobs 2

Times are wall clock from setup start (15:00).
Prep lane runs class A at full speed when the measurement lane is idle, half speed during class B
(node-1 cores only) and is paused during class C. Placement waits up to 30 min for C_TOR lists.

| step | class | deps | est (min) | start | end |
|---|---|---|---|---|---|
| setup (tools/setup.sh + tests) | - | - | 35 | 15:00 | 15:35 |
| gt:sift | A | - | 2 | 15:35 | 15:37 |
| graph:sift | A | - | 1 | 15:35 | 15:36 |
| index:gist | A | - | 6 | 15:36 | 15:52 |
| ef:sift_r90 | A | gt:sift | 3 | 15:37 | 15:40 |
| g5 | C | ef:sift_r90 | 10 | 15:40 | 15:50 |
| trace:sift_r90 | A | ef:sift_r90 | 3 | 15:50 | 15:53 |
| gt:gist | A | index:gist | 13 | 15:52 | 16:17 |
| pebs:sift_r90 | B | trace:sift_r90 | 25 | 15:53 | 16:18 |
| graph:gist | A | index:gist | 2 | 15:53 | 15:57 |
| prepare:zipf099 | A | - | 1 | 15:57 | 15:59 |
| gt:zipf099 | A | prepare:zipf099 | 3 | 15:59 | 16:05 |
| graph:zipf099 | A | prepare:zipf099 | 1 | 16:05 | 16:07 |
| ef:zipf099_r90 | A | gt:zipf099, prepare:zipf099 | 3 | 16:07 | 16:13 |
| trace:zipf099_r90 | A | ef:zipf099_r90 | 3 | 16:13 | 16:31 |
| ef:gist_r90 | A | gt:gist, index:gist | 6 | 16:17 | 16:41 |
| calib:sift_r90 | C | trace:sift_r90 | 5 | 16:18 | 16:23 |
| counters:sift_r90 | C | calib:sift_r90 | 8 | 16:23 | 16:31 |
| signals:sift_r90 | A | trace:sift_r90, pebs:sift_r90, calib:sift_r90 | 3 | 16:31 | 16:37 |
| pebs:zipf099_r90 | B | trace:zipf099_r90 | 25 | 16:31 | 16:56 |
| ctor:sift_r90 | A | signals:sift_r90, counters:sift_r90, g5 | 1 | 16:37 | 16:39 |
| prepare:zipf08 | A | - | 1 | 16:39 | 16:41 |
| trace:gist_r90 | A | ef:gist_r90 | 10 | 16:41 | 17:27 |
| gt:zipf08 | A | prepare:zipf08 | 3 | 16:41 | 16:47 |
| graph:zipf08 | A | prepare:zipf08 | 1 | 16:47 | 16:49 |
| ef:zipf08_r90 | A | gt:zipf08, prepare:zipf08 | 3 | 16:49 | 16:55 |
| trace:zipf08_r90 | A | ef:zipf08_r90 | 3 | 16:55 | 17:27 |
| place:sift_r90 | C | signals:sift_r90, ctor:sift_r90 (soft) | 15 | 16:56 | 17:11 |
| calib:zipf099_r90 | C | trace:zipf099_r90 | 5 | 17:11 | 17:16 |
| counters:zipf099_r90 | C | calib:zipf099_r90 | 8 | 17:16 | 17:24 |
| analysis:sift_r90 | A | place:sift_r90, counters:sift_r90, graph:sift | 3 | 17:27 | 17:33 |
| pebs:gist_r90 | B | trace:gist_r90 | 85 | 17:27 | 18:52 |
| signals:zipf099_r90 | A | trace:zipf099_r90, pebs:zipf099_r90, calib:zipf099_r90 | 3 | 17:27 | 17:33 |
| ctor:zipf099_r90 | A | signals:zipf099_r90, counters:zipf099_r90, g5 | 1 | 17:33 | 17:35 |
| prepare:zipf06 | A | - | 1 | 17:33 | 17:35 |
| gt:zipf06 | A | prepare:zipf06 | 3 | 17:35 | 17:41 |
| graph:zipf06 | A | prepare:zipf06 | 1 | 17:35 | 17:37 |
| ef:sift_r80 | A | gt:sift | 3 | 17:37 | 17:43 |
| ef:zipf06_r90 | A | gt:zipf06, prepare:zipf06 | 3 | 17:41 | 17:47 |
| trace:sift_r80 | A | ef:sift_r80 | 3 | 17:43 | 17:49 |
| trace:zipf06_r90 | A | ef:zipf06_r90 | 3 | 17:47 | 17:53 |
| ef:sift_r95 | A | gt:sift | 3 | 17:49 | 17:55 |
| trace:sift_r95 | A | ef:sift_r95 | 3 | 17:55 | 18:01 |
| calib:gist_r90 | C | trace:gist_r90 | 13 | 18:52 | 19:05 |
| counters:gist_r90 | C | calib:gist_r90 | 15 | 19:05 | 19:20 |
| place:zipf099_r90 | C | signals:zipf099_r90, ctor:zipf099_r90 (soft) | 15 | 19:20 | 19:35 |
| signals:gist_r90 | A | trace:gist_r90, pebs:gist_r90, calib:gist_r90 | 5 | 19:35 | 19:45 |
| analysis:zipf099_r90 | A | place:zipf099_r90, counters:zipf099_r90, graph:zipf099 | 3 | 19:35 | 19:41 |
| pebs:zipf08_r90 | B | trace:zipf08_r90 | 25 | 19:35 | 20:00 |
| ctor:gist_r90 | A | signals:gist_r90, counters:gist_r90, g5 | 1 | 19:45 | 19:47 |
| place:gist_r90 | C | signals:gist_r90, ctor:gist_r90 (soft) | 26 | 20:00 | 20:26 |
| calib:zipf08_r90 | C | trace:zipf08_r90 | 5 | 20:26 | 20:31 |
| counters:zipf08_r90 | C | calib:zipf08_r90 | 8 | 20:31 | 20:39 |
| analysis:gist_r90 | A | place:gist_r90, counters:gist_r90, graph:gist | 5 | 20:39 | 20:49 |
| signals:zipf08_r90 | A | trace:zipf08_r90, pebs:zipf08_r90, calib:zipf08_r90 | 3 | 20:39 | 20:45 |
| pebs:zipf06_r90 | B | trace:zipf06_r90 | 25 | 20:39 | 21:04 |
| ctor:zipf08_r90 | A | signals:zipf08_r90, counters:zipf08_r90, g5 | 1 | 20:45 | 20:47 |
| place:zipf08_r90 | C | signals:zipf08_r90, ctor:zipf08_r90 (soft) | 15 | 21:04 | 21:19 |
| calib:zipf06_r90 | C | trace:zipf06_r90 | 5 | 21:19 | 21:24 |
| counters:zipf06_r90 | C | calib:zipf06_r90 | 8 | 21:24 | 21:32 |
| analysis:zipf08_r90 | A | place:zipf08_r90, counters:zipf08_r90, graph:zipf08 | 3 | 21:32 | 21:38 |
| signals:zipf06_r90 | A | trace:zipf06_r90, pebs:zipf06_r90, calib:zipf06_r90 | 3 | 21:32 | 21:38 |
| pebs:sift_r80 | B | trace:sift_r80 | 25 | 21:32 | 21:57 |
| ctor:zipf06_r90 | A | signals:zipf06_r90, counters:zipf06_r90, g5 | 1 | 21:38 | 21:40 |
| place:zipf06_r90 | C | signals:zipf06_r90, ctor:zipf06_r90 (soft) | 15 | 21:57 | 22:12 |
| calib:sift_r80 | C | trace:sift_r80 | 5 | 22:12 | 22:17 |
| counters:sift_r80 | C | calib:sift_r80 | 8 | 22:17 | 22:25 |
| analysis:zipf06_r90 | A | place:zipf06_r90, counters:zipf06_r90, graph:zipf06 | 3 | 22:25 | 22:31 |
| signals:sift_r80 | A | trace:sift_r80, pebs:sift_r80, calib:sift_r80 | 3 | 22:25 | 22:31 |
| pebs:sift_r95 | B | trace:sift_r95 | 25 | 22:25 | 22:50 |
| ctor:sift_r80 | A | signals:sift_r80, counters:sift_r80, g5 | 1 | 22:31 | 22:33 |
| place:sift_r80 | C | signals:sift_r80, ctor:sift_r80 (soft) | 15 | 22:50 | 23:05 |
| calib:sift_r95 | C | trace:sift_r95 | 5 | 23:05 | 23:10 |
| counters:sift_r95 | C | calib:sift_r95 | 8 | 23:10 | 23:18 |
| analysis:sift_r80 | A | place:sift_r80, counters:sift_r80, graph:sift | 3 | 23:18 | 23:21 |
| signals:sift_r95 | A | trace:sift_r95, pebs:sift_r95, calib:sift_r95 | 3 | 23:18 | 23:21 |
| ctor:sift_r95 | A | signals:sift_r95, counters:sift_r95, g5 | 1 | 23:21 | 23:22 |
| place:sift_r95 | C | signals:sift_r95, ctor:sift_r95 (soft) | 15 | 23:22 | 23:37 |
| analysis:sift_r95 | A | place:sift_r95, counters:sift_r95, graph:sift | 3 | 23:37 | 23:40 |
| figures | A | analysis:sift_r90, analysis:gist_r90, analysis:zipf099_r90, analysis:zipf08_r90, analysis:zipf06_r90, analysis:sift_r80, analysis:sift_r95 | 3 | 23:40 | 23:43 |

Milestones (from setup start):
- SIFT main: 17:33 (2.5 h after setup start)
- GIST main: 20:49 (5.8 h after setup start)
- full campaign: 23:43 (8.7 h after setup start)
- optional smoke run before the campaign (`scripts/run_all.sh --smoke`): ~17 min, not included above
<!-- dry-run plan: end -->

## Smoke run plan (`scripts/run_all.sh --smoke --dry-run`)

<!-- smoke plan: begin -->
# Plan: campaign smoke, scope smoke, setup 0 min, prep jobs 2

Times are wall clock from setup start (15:00).
Prep lane runs class A at full speed when the measurement lane is idle, half speed during class B
(node-1 cores only) and is paused during class C. Placement waits up to 30 min for C_TOR lists.

| step | class | deps | est (min) | start | end |
|---|---|---|---|---|---|
| setup (tools/setup.sh + tests) | - | - | 0 | 15:00 | 15:00 |
| gt:sift | A | - | 1 | 15:00 | 15:01 |
| graph:sift | A | - | 1 | 15:00 | 15:01 |
| ef:sift_r90 | A | gt:sift | 1 | 15:01 | 15:02 |
| g5 | C | ef:sift_r90 | 2 | 15:02 | 15:04 |
| trace:sift_r90 | A | ef:sift_r90 | 1 | 15:04 | 15:05 |
| pebs:sift_r90 | B | trace:sift_r90 | 2 | 15:05 | 15:07 |
| calib:sift_r90 | C | trace:sift_r90 | 1 | 15:07 | 15:08 |
| counters:sift_r90 | C | calib:sift_r90 | 2 | 15:08 | 15:10 |
| signals:sift_r90 | A | trace:sift_r90, pebs:sift_r90, calib:sift_r90 | 1 | 15:10 | 15:11 |
| ctor:sift_r90 | A | signals:sift_r90, counters:sift_r90, g5 | 1 | 15:11 | 15:12 |
| place:sift_r90 | C | signals:sift_r90, ctor:sift_r90 (soft) | 3 | 15:12 | 15:15 |
| analysis:sift_r90 | A | place:sift_r90, counters:sift_r90, graph:sift | 1 | 15:15 | 15:16 |
| figures | A | analysis:sift_r90 | 1 | 15:16 | 15:17 |

Smoke run: about 17 min (target < 20 min); outputs in results/campaigns/smoke/ (not results, excluded from aggregation).
<!-- smoke plan: end -->
