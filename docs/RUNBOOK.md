# Runbook

How to run the pipeline on the measurement server. Definitions are in [DESIGN.md](DESIGN.md) and outputs in [OUTPUTS.md](OUTPUTS.md).

The final run used a dual-socket Xeon Gold 6142 (Skylake-SP) server with Ubuntu 22.04 and Linux 5.15, Sub-NUMA Clustering on (4 NUMA nodes). NUMA node 0 (8 physical cores on socket 0) is the fast tier and node 1 (on socket 1) the slow tier. The pipeline needs at least two NUMA nodes, root (sudo) for the machine settings, and an Intel CPU with the core and uncore events in DESIGN.md. Run long jobs inside `tmux`.

## 1. Disk and data location

- Bulky data goes to `$DATA_ROOT` (default `$HOME`): datasets, indexes, FAISS builds, traces, `perf.data`, run JSONL.
- It needs at least 60 GB free: GIST alone takes ~6 GB of data plus a ~4 GB index, and each PEBS `perf.data` is several GB.
- To use another disk: `export DATA_ROOT=/path/to/disk` (add it to `~/.bashrc`) before setup.

## 2. Setup and tests

| # | Command | Duration | Notes |
|---|---|---|---|
| 1 | `git clone <repo-url> repo && cd repo` | 1 min | |
| 2 | `tools/setup.sh 2>&1 \| tee ~/setup.log` | ~35 min | Idempotent: re-run after a failure. Single steps: `tools/setup.sh --only gist`. |
| 3 | `tests/run_all.sh 2>&1 \| tee ~/tests.log` | ~10 min | Must show 0 failed. Tests that need perf or two NUMA nodes run only on the server and are skipped elsewhere. |
| 4 | `scripts/run_all.sh --smoke 2>&1 \| tee -a ~/smoke.log` | ~17 min | Every step for SIFT at tiny sizes (§5). |
| 5 | `scripts/run_all.sh --campaign rep1 --scope all 2>&1 \| tee -a ~/run_all.log` | ~5.7 h | One repetition (§4). |

Setup steps, in order:
1. Packages, including `linux-tools-$(uname -r)` for perf, and the Python packages in `requirements.txt`.
2. FAISS at the commit in `tools/FAISS_COMMIT.txt`, built twice at the same opt level (AVX2): a clean tree for every timed run and a trace-patched tree (`tools/patch_faiss_trace.py`) for traces only.
3. The programs in `src/` (`make`, into `build/`).
4. SIFT1M download (size-checked).
5. SIFT index, multi-threaded; the manifest records threads and SHA-256.
6. GIST1M download (2.7 GB, size-checked).
7. Environment record (`results/env/<host>/`).
8. Machine settings (§3).

Data source: `ftp://ftp.irisa.fr/local/texmex/corpus/{sift,gist}.tar.gz`. If FTP is blocked, copy the files into `$DATA_ROOT/data/sift/` and `$DATA_ROOT/data/gist_dl/gist/` by another route; setup only checks their sizes.

Without the server, the build and most tests run in an Ubuntu 22.04 container: `tools/dev_container.sh` creates one (`hnswdev`, repo at `/repo`), then `tools/dev_container.sh 'tools/setup.sh --only packages,faiss,programs,data,index && tests/run_all.sh'`.

## 3. Machine settings

`tools/machine_settings.sh` runs during setup and before timed work. It sets and verifies:
- transparent huge pages `never`;
- `kernel.numa_balancing=0`;
- `kernel.perf_event_paranoid=-1`;
- `kernel.perf_cpu_time_max_percent=0`, so the kernel never lowers the PEBS sample-rate limit when perf interrupts run long;
- `kernel.perf_event_max_sample_rate=100000`;
- the `performance` CPU frequency governor.

Searches run as a single thread under `numactl --cpunodebind=0 --membind=0`; tools run on node 1. Timed steps never overlap each other, builds or downloads; the scheduler enforces this, so don't start other work by hand while `run_all.sh` runs.

## 4. Running repetitions

`scripts/run_all.sh` (driver `scripts/scheduler.py`, steps in `scripts/steps.sh`):
- `--campaign rep<k>` runs repetition k and writes to `results/final/<config>/rep<k>/` and `results/final/reps/rep<k>/`.
- `--scope all` runs all seven configurations (~5.7 h); `--scope main` runs SIFT and GIST at recall 0.90 only (~3.3 h).
- `--dry-run --start HH:MM` prints the step plan with estimated times.
- Re-running the same command resumes from checkpoints (`results/.checkpoints/`). To redo a step, delete its checkpoint. `--only STEP[,STEP]` runs just those steps; their dependencies must be done.

The final run was:
```
scripts/run_all.sh --campaign rep1 --scope all
scripts/run_all.sh --campaign rep2 --scope all
scripts/run_all.sh --campaign rep3 --scope all
scripts/run_all.sh --campaign rep4 --scope main
```

Preparation outputs (indexes, ground truth, ef choices, traces) are deterministic and shared by all repetitions. Every repetition reruns every measured step: PEBS, calibration, counters and placement.

**Step classes.**
- **A, preparation:** no hardware measurement (ground truth, ef selection, traces, graph dump, PEBS parsing, signals, analysis, figures). Up to `--prep-jobs` (default 2) run at once.
- **B, PEBS sampling:** while it runs, preparation jobs are confined to node-1 cores.
- **C, timing and counter ratios:** pointer chase, calibration, counter runs, placement rounds. One at a time with the preparation lane paused (SIGSTOP/SIGCONT, logged).

Configurations run in priority order: SIFT main, GIST main, SIFT-Zipf 0.99, 0.8, 0.6, SIFT recall 0.80, 0.95. A placement step waits up to 30 min for C_TOR's page lists; after that it runs without C_TOR and logs it.

**Time guards.** A step at 1.5× its estimate logs a warning; at 3× it is killed and logged as failed, its dependents are skipped, and the driver moves on. Ablation configurations (never the main ones) may drop from 10 to 6 placement rounds when rounds run slow; this is logged.

**Logs.** `results/final/reps/rep<k>/run_log.md` (steps, outcomes, pauses, warnings) and `results/logs/<campaign>/<step>.log` (full output of each step).

**Checks that stop the run.** A step exiting with one of these codes stops `run_all.sh` (running preparation jobs finish first). The report is in `results/gates/` and the run log. Fix the cause and re-run the same command to resume.

| Exit code | Check |
|---|---|
| 10 (G0) | the index SHA-256 or recall differs from the one the operating point was chosen on |
| 11 (G1) | the perf control-FIFO probe fails (counts must be limited to the search window), or a required event is missing |
| 12 (G2) | PEBS cannot give the top 10% of pages ≥ 50 samples each within the time cap |
| 13 (G3) | a page is on the wrong node after placement, or drifts during a run |
| 14 (G4) | a test fails |

The pointer-chase check of the TOR counters (G5) never stops the run: it chooses the C_TOR variant (AOL, latency only, or none) and writes `results/gates/G5.md` and `results/final/reps/rep<k>/G5.json`. Other step failures don't stop the run either: their dependents are skipped and listed.

## 5. Smoke run

`scripts/run_all.sh --smoke` runs SIFT at recall 0.90 through every step at tiny sizes (2,000 training queries, fixed PEBS period, 1 calibration and counter round, 2 placement rounds on 500 evaluation queries), in about 17 minutes. Read `results/campaigns/smoke/SUMMARY.md` and the step logs before a full repetition.

It writes only to `results/campaigns/smoke/`, `results/.checkpoints/smoke/`, `results/logs/smoke/` and `$DATA_ROOT/{traces,prep,campaigns}/smoke/`; all are gitignored and never aggregated. To start it over: `rm -rf results/campaigns/smoke results/.checkpoints/smoke results/logs/smoke $DATA_ROOT/{traces,prep,campaigns}/smoke`.

## 6. After the run

```
python3 scripts/aggregate.py          # results/final/csv/: per-repetition rows, mean, spread, ranking stability
python3 scripts/report_numbers.py     # results/final/report_numbers.md
python3 analysis/key_numbers.py       # results/final/key_numbers.md
analysis/figures/export.sh            # the five paper figures, into figures/
```
