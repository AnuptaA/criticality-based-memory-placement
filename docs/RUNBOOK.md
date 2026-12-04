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
| 4 | `exp/run_all.sh --dry-run --start HH:MM --write-runbook` | 1 s | Prints the plan with milestone times from the setup start (it also fills the "Planned schedule" section below). |
| 5 | `exp/run_all.sh --campaign c1 --scope all 2>&1 \| tee -a ~/run_all.log` | see plan | One full campaign. |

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
- the performance governor.

Searches run on node 0's CPUs (`numactl --cpunodebind=0`); tools run on node 1.

Rules:
- Never two timed steps at once.
- No builds or downloads during timed steps.
- The scheduler enforces both (below). Don't start other work by hand while `run_all.sh` runs a class B or C step.

## 3. The scheduler

`exp/run_all.sh` (implemented in `exp/scheduler.py`, steps in `exp/steps.sh`) runs two lanes.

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

Exit codes: G0=10, G1=11, G2=12, G3=13, G4=14; SKIP=77.

- **G0, index sanity:** recall@10 differs from the index manifest, or the index SHA-256 changed. Stop.
- **G1, perf:**
  - The control-FIFO probe fails (counters must be limited to the search window), or a required core or PEBS event is missing.
  - Stop and report. With approval, `PERF_ALLOW_MISSING=1` covers missing uncore events only.
- **G2, PEBS tuning:**
  - Stops only if even the top 10% of pages by pilot sample count cannot reach 50 samples within the ~45 min cap.
  - Every PEBS run is validated: N × samples vs counted `remote_dram`, and no throttling or lost samples.
- **G3, placement:** any page on the wrong node after placement, or drift during a run (`hnsw_run` exit 3). Stop.
- **G4, tests:** any test failure or implausible result. Stop.
- **G5, TOR counters (non-blocking, automatic fallback):**
  - Runs once per session before the first counter run. Pointer chase with its buffer on node 1, then node 0, CPU on node 0.
  - Check 1: remote-filter inserts ≥ 90% of the chase's L3 misses, and local-filter inserts < 5% (mirror for the local chase).
  - Check 2: remote-filter ΣT1/ΣI in ns within ±30% of the chase's measured remote latency.
  - Then MLP_tor vs core MLP on the SIFT all-remote search.
  - **Pass** (checks hold, MLP_tor ≥ 1.5): C_TOR uses AOL_rem.
  - **Latency only** (MLP_tor < 1.5): C_TOR uses lat_rem.
  - **Fail:** C_TOR is dropped and the run continues with four signals.
  - Written to `results/gates/G5.md` and the run log; the run never waits.
- **Timing CV:** CV ≥ 3% across rounds for a bound is recorded and the run continues (no automatic rerun).

**Basis for the step estimates** (`EST` in `exp/scheduler.py`): durations measured on the same machine type with the same binaries:
- SIFT: 100k-query trace ~3 min; remote-miss PEBS run ~10 min plus ~10 min parsing; 470 placement runs in ~75 min.
- GIST: index build ~4 min; 20k-query exact kNN 7 min; PEBS run 79 min plus 30 min parsing; 310 placement runs in 46 min; 20k-query calibration 12 min.
- Scaled to the per-step query counts and run counts here. Class A estimates assume a step runs alone; the dry run halves prep speed during class B and stops it during class C.

## 5. Repeat campaigns

`exp/run_all.sh --campaign c2 --scope main` (or `--scope all`), then `python3 exp/aggregate.py` for per-campaign values, mean, spread and ranking stability. See [OUTPUTS.md](OUTPUTS.md).

## Planned schedule (`exp/run_all.sh --dry-run`)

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
| index:gist | A | - | 6 | 15:36 | 15:54 |
| ef:sift_r90 | A | gt:sift | 3 | 15:37 | 15:40 |
| g5 | C | ef:sift_r90 | 10 | 15:40 | 15:50 |
| trace:sift_r90 | A | ef:sift_r90 | 3 | 15:50 | 15:56 |
| pebs:sift_r90 | B | ef:sift_r90 | 15 | 15:50 | 16:05 |
| gt:gist | A | index:gist | 13 | 15:54 | 16:25 |
| graph:gist | A | index:gist | 2 | 15:56 | 16:00 |
| prepare:zipf099 | A | - | 1 | 16:00 | 16:02 |
| gt:zipf099 | A | prepare:zipf099 | 3 | 16:02 | 16:19 |
| calib:sift_r90 | C | trace:sift_r90 | 5 | 16:05 | 16:10 |
| counters:sift_r90 | C | calib:sift_r90 | 8 | 16:10 | 16:18 |
| parse:sift_r90 | A | pebs:sift_r90 | 10 | 16:19 | 16:29 |
| ef:gist_r90 | A | gt:gist, index:gist | 6 | 16:25 | 16:31 |
| signals:sift_r90 | A | trace:sift_r90, parse:sift_r90, calib:sift_r90 | 3 | 16:29 | 16:33 |
| trace:gist_r90 | A | ef:gist_r90 | 10 | 16:31 | 16:51 |
| pebs:gist_r90 | B | ef:gist_r90 | 60 | 16:31 | 17:31 |
| ctor:sift_r90 | A | signals:sift_r90, counters:sift_r90, g5 | 1 | 16:33 | 16:35 |
| graph:zipf099 | A | prepare:zipf099 | 1 | 16:35 | 16:37 |
| ef:zipf099_r90 | A | gt:zipf099, prepare:zipf099 | 3 | 16:37 | 16:43 |
| trace:zipf099_r90 | A | ef:zipf099_r90 | 3 | 16:43 | 16:49 |
| prepare:zipf08 | A | - | 1 | 16:49 | 16:51 |
| gt:zipf08 | A | prepare:zipf08 | 3 | 16:51 | 16:57 |
| graph:zipf08 | A | prepare:zipf08 | 1 | 16:51 | 16:53 |
| prepare:zipf06 | A | - | 1 | 16:53 | 16:55 |
| gt:zipf06 | A | prepare:zipf06 | 3 | 16:55 | 17:01 |
| ef:zipf08_r90 | A | gt:zipf08, prepare:zipf08 | 3 | 16:57 | 17:03 |
| graph:zipf06 | A | prepare:zipf06 | 1 | 17:01 | 17:03 |
| trace:zipf08_r90 | A | ef:zipf08_r90 | 3 | 17:03 | 17:09 |
| ef:zipf06_r90 | A | gt:zipf06, prepare:zipf06 | 3 | 17:03 | 17:09 |
| trace:zipf06_r90 | A | ef:zipf06_r90 | 3 | 17:09 | 17:15 |
| ef:sift_r80 | A | gt:sift | 3 | 17:09 | 17:15 |
| trace:sift_r80 | A | ef:sift_r80 | 3 | 17:15 | 17:21 |
| ef:sift_r95 | A | gt:sift | 3 | 17:15 | 17:21 |
| trace:sift_r95 | A | ef:sift_r95 | 3 | 17:21 | 17:27 |
| place:sift_r90 | C | signals:sift_r90, ctor:sift_r90 (soft) | 15 | 17:31 | 17:46 |
| calib:gist_r90 | C | trace:gist_r90 | 13 | 17:46 | 17:59 |
| counters:gist_r90 | C | calib:gist_r90 | 15 | 17:59 | 18:14 |
| analysis:sift_r90 | A | place:sift_r90, counters:sift_r90, graph:sift | 3 | 18:14 | 18:20 |
| parse:gist_r90 | A | pebs:gist_r90 | 30 | 18:14 | 20:08 |
| pebs:zipf099_r90 | B | ef:zipf099_r90 | 15 | 18:14 | 18:29 |
| calib:zipf099_r90 | C | trace:zipf099_r90 | 5 | 18:29 | 18:34 |
| counters:zipf099_r90 | C | calib:zipf099_r90 | 8 | 18:34 | 18:42 |
| parse:zipf099_r90 | A | pebs:zipf099_r90 | 10 | 18:42 | 19:15 |
| pebs:zipf08_r90 | B | ef:zipf08_r90 | 15 | 18:42 | 18:57 |
| calib:zipf08_r90 | C | trace:zipf08_r90 | 5 | 18:57 | 19:02 |
| counters:zipf08_r90 | C | calib:zipf08_r90 | 8 | 19:02 | 19:10 |
| pebs:zipf06_r90 | B | ef:zipf06_r90 | 15 | 19:10 | 19:25 |
| signals:zipf099_r90 | A | trace:zipf099_r90, parse:zipf099_r90, calib:zipf099_r90 | 3 | 19:15 | 19:21 |
| ctor:zipf099_r90 | A | signals:zipf099_r90, counters:zipf099_r90, g5 | 1 | 19:21 | 19:23 |
| parse:zipf08_r90 | A | pebs:zipf08_r90 | 10 | 19:23 | 20:24 |
| place:zipf099_r90 | C | signals:zipf099_r90, ctor:zipf099_r90 (soft) | 15 | 19:25 | 19:40 |
| calib:zipf06_r90 | C | trace:zipf06_r90 | 5 | 19:40 | 19:45 |
| counters:zipf06_r90 | C | calib:zipf06_r90 | 8 | 19:45 | 19:53 |
| pebs:sift_r80 | B | ef:sift_r80 | 15 | 19:53 | 20:08 |
| calib:sift_r80 | C | trace:sift_r80 | 5 | 20:08 | 20:13 |
| counters:sift_r80 | C | calib:sift_r80 | 8 | 20:13 | 20:21 |
| signals:gist_r90 | A | trace:gist_r90, parse:gist_r90, calib:gist_r90 | 5 | 20:21 | 20:31 |
| pebs:sift_r95 | B | ef:sift_r95 | 15 | 20:21 | 20:36 |
| analysis:zipf099_r90 | A | place:zipf099_r90, counters:zipf099_r90, graph:zipf099 | 3 | 20:24 | 20:30 |
| signals:zipf08_r90 | A | trace:zipf08_r90, parse:zipf08_r90, calib:zipf08_r90 | 3 | 20:30 | 20:36 |
| ctor:gist_r90 | A | signals:gist_r90, counters:gist_r90, g5 | 1 | 20:31 | 20:33 |
| parse:zipf06_r90 | A | pebs:zipf06_r90 | 10 | 20:33 | 21:39 |
| place:gist_r90 | C | signals:gist_r90, ctor:gist_r90 (soft) | 26 | 20:36 | 21:02 |
| calib:sift_r95 | C | trace:sift_r95 | 5 | 21:02 | 21:07 |
| counters:sift_r95 | C | calib:sift_r95 | 8 | 21:07 | 21:15 |
| analysis:gist_r90 | A | place:gist_r90, counters:gist_r90, graph:gist | 5 | 21:15 | 21:20 |
| ctor:zipf08_r90 | A | signals:zipf08_r90, counters:zipf08_r90, g5 | 1 | 21:20 | 21:21 |
| place:zipf08_r90 | C | signals:zipf08_r90, ctor:zipf08_r90 (soft) | 15 | 21:21 | 21:36 |
| analysis:zipf08_r90 | A | place:zipf08_r90, counters:zipf08_r90, graph:zipf08 | 3 | 21:36 | 21:39 |
| signals:zipf06_r90 | A | trace:zipf06_r90, parse:zipf06_r90, calib:zipf06_r90 | 3 | 21:39 | 21:42 |
| parse:sift_r80 | A | pebs:sift_r80 | 10 | 21:39 | 22:04 |
| ctor:zipf06_r90 | A | signals:zipf06_r90, counters:zipf06_r90, g5 | 1 | 21:42 | 21:43 |
| place:zipf06_r90 | C | signals:zipf06_r90, ctor:zipf06_r90 (soft) | 15 | 21:43 | 21:58 |
| analysis:zipf06_r90 | A | place:zipf06_r90, counters:zipf06_r90, graph:zipf06 | 3 | 21:58 | 22:01 |
| parse:sift_r95 | A | pebs:sift_r95 | 10 | 22:01 | 22:26 |
| signals:sift_r80 | A | trace:sift_r80, parse:sift_r80, calib:sift_r80 | 3 | 22:04 | 22:07 |
| ctor:sift_r80 | A | signals:sift_r80, counters:sift_r80, g5 | 1 | 22:07 | 22:08 |
| place:sift_r80 | C | signals:sift_r80, ctor:sift_r80 (soft) | 15 | 22:08 | 22:23 |
| analysis:sift_r80 | A | place:sift_r80, counters:sift_r80, graph:sift | 3 | 22:23 | 22:26 |
| signals:sift_r95 | A | trace:sift_r95, parse:sift_r95, calib:sift_r95 | 3 | 22:26 | 22:29 |
| ctor:sift_r95 | A | signals:sift_r95, counters:sift_r95, g5 | 1 | 22:29 | 22:30 |
| place:sift_r95 | C | signals:sift_r95, ctor:sift_r95 (soft) | 15 | 22:30 | 22:45 |
| analysis:sift_r95 | A | place:sift_r95, counters:sift_r95, graph:sift | 3 | 22:45 | 22:48 |
| figures | A | analysis:sift_r90, analysis:gist_r90, analysis:zipf099_r90, analysis:zipf08_r90, analysis:zipf06_r90, analysis:sift_r80, analysis:sift_r95 | 3 | 22:48 | 22:51 |

Milestones (from setup start):
- SIFT main: 18:20 (3.3 h after setup start)
- GIST main: 21:20 (6.3 h after setup start)
- full campaign: 22:51 (7.8 h after setup start)
<!-- dry-run plan: end -->
