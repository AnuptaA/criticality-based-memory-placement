# NOTES: Hotness vs. Criticality for HNSW on tiered (remote NUMA) memory

This file is the source of truth for the server-side instance. Read **Current state** and **Server runbook** first.

## Morning summary (for A; updated after each completed step; times ET)

*Updated Dec 2 02:45 ET.* **All planned steps are done and pushed with final plots (20 PDF + 20 PNG), ~19 h before the 21:30 ET deadline. Nothing is waiting on A; two optional extra runs are offered under item 3.** Read item 0 under "For A to review" first.

- **Finished:** setup (AVX2, no dd fallback), tests 12/0/0, A2 (G0 pass), E1a, E2, E3 ef 64 (v2), E4 ef 64 (with B), E3 ef 16 (25 min), E3 ef 256 (27 min), plots (18 PDF + 18 PNG; F7 per-ef waits for E4 ef 16/256), E1b (9 min, 90/90 runs), E4 ef 16 (6 min, 145 runs). E4 ef 256 (30 min, 145 runs), final plots (02:40 ET, rerun after an F12 legend fix).
- **Key results:** recall@10 0.80754 / 0.96746 / 0.99737 (ef 16/64/256). A2 at ef 64: local 224.6 µs, remote 312.3 µs, ratio **1.39**, CV ≤ 0.13%. E1a, remote vs local (1 thread): MLP 5.03–5.06 vs 4.55–4.59; AOL 70–74 vs 46–48 cycles; L3-miss stall fraction 0.65–0.67 vs 0.53–0.55.
- **E2 (training queries, 100k):** per query at ef 16/64/256: vector reads 504 / 1284 / 3880; level-0 expansions 19.3 / 65.5 / 256.5; batch-4 share 91.4 / 91.2 / 89.7%. Top 1% of nodes take 19.6 / 9.3 / 5.2% of vector reads (top 10%: 39.0 / 29.4 / 25.6%). Level-0 in-degree mean 22.1, max 127.
- **E3 ef 64 (v2):** PEBS boundary samples 80 (remote-miss, N 216, 400k queries) and 65 (load latency, N 22, 600k); no throttling or loss. **H4: 0 / 15,924** top-10%-by-H pages with 0 or < 5 remote-miss samples. Served-from under remote: **LFB 74%**, remote DRAM 21%, L3 2.6%, L1+L2 2.7%. Mean sampled load latency 569 cycles.
- **E4 at ef 64 (RQ4), headroom recovered %, mean of 5 rounds (std ≤ 0.8 except B 5%):** H 10.9 / 18.2 / 37.8 at 5 / 10 / 25% budget; C_hw 10.7 / 17.3 / 36.7; C_proxy 10.6 / 17.5 / 35.8; M 8.9 / 15.8 / 36.3; W 7.7 / 14.4 / 33.1; B 6.9 (± 2.9; ≈ 8.3 without one outlier run) / 15.4 / 34.6; random 4.1 / 8.2 / 21.0. Bounds: local 224.7 µs, remote 312.6 µs. Recall unchanged (0.96746) in all 145 runs.
- **E3 ef 16:** boundary samples 66 (remote-miss, N 214, 900k queries) and 65 (load latency, N 21, 1.6M); no throttling or loss. Each event needed its one corrective run (first attempts 44 and 29; see Overnight log 01:10 ET). H4: 0 / 15,924 pages with 0 samples, 2 with < 5. Served-from under remote: LFB 73.8%, remote DRAM 19.5%, L3 3.2%, L1+L2 3.4% (local: LFB 74.7%, local DRAM 19.2%), i.e. same profile as ef 64. Spearman with H: C_proxy 0.87, B 0.95, M 0.92, W 0.87, C_hw 0.90; top-10% overlap with H: C_proxy 0.85, B 0.87, M 0.61, W 0.63, C_hw 0.69.
- **E3 ef 256:** boundary samples 66 (remote-miss, N 210, 100k queries, first attempt) and 72 (load latency, N 31, 300k; first attempt 25, one corrective run); no throttling or loss. H4: 0 / 15,924 with 0 or < 5. Served-from under remote: LFB 74.8%, remote DRAM 20.5%, L3 2.2%, L1+L2 2.4%. Spearman with H: **C_proxy 0.72**, B 0.95, M 0.94, W 0.88, C_hw 0.85; top-10% overlap with H: C_proxy 0.81, B 0.88, M 0.68, W 0.64, C_hw 0.70.
- **RQ3 first look (F11, F12):** Spearman(H, C_proxy) falls with ef (0.87 / 0.83 / 0.72 at ef 16/64/256) and Spearman(H, C_hw) drops at 256 (0.90 / 0.90 / 0.85); B, M, W stay flat. Visit concentration falls with ef (top 1% of nodes: 19.6 / 9.3 / 5.2% of vector reads) and so does the approach-phase share (37 / 29 / 27% at f = 20%). Top-10%-by-H pages served mostly by L3: 0.21 / 0.05 / 0.01% (essentially none at any ef; see item 0's LFB finding).
- **E1b (batched, ef 64, threads 1/8/16, local vs remote, 5 rounds):** MLP local 4.59 / 4.57 / 4.56 vs remote 5.07 / 5.01 / 4.96 (std ≤ 0.005); L3-miss stall fraction local 0.55 / 0.57 / 0.54 vs remote 0.68 / 0.70 / 0.70. UPI rx data flits per run: remote ~5.3–5.7e9, local ~1–3e6. G4 rows record `unc_upi_txl_flits.all_data;unc_m_cas_count.rd` as missing (A's uncore-only fallback).
- **E4 at ef 16, headroom recovered %, mean of 5 rounds (std ≤ 0.8):** H 10.3 / 18.0 / 37.5 at 5 / 10 / 25%; C_hw 10.0 / 17.2 / 36.4; C_proxy 9.8 / 17.2 / 35.8; M 8.5 / 15.3 / 35.3; B 8.1 / 15.7 / 35.2; W 7.9 / 14.9 / 33.7; random 4.2 / 8.0 / 20.4. Bounds: local 80.2 µs, remote 110.7 µs. Recall 0.80754 in all 145 runs, 0 failed moves, largest deviation from a cell median 0.42 µs (no outliers). Same ordering as ef 64: H ≥ C_hw ≈ C_proxy > M ≈ B > W ≫ random.
- **E4 at ef 256, headroom recovered %, mean of 5 rounds (std ≤ 0.9):** H 11.3 / 18.3 / 37.6 at 5 / 10 / 25%; C_hw 10.9 / 17.7 / 36.0; C_proxy 10.9 / 17.2 / 34.0; M 9.6 / 16.7 / 36.2; B 7.5 / 14.7 / 33.5; W 7.1 / 13.7 / 32.3; random 4.1 / 7.9 / 20.8. Bounds: local 745.9 µs, remote 1027.8 µs. Recall 0.99737 in all 145 runs, 0 failed moves, largest deviation from a cell median 4.2 µs (0.44%; no outliers).
- **RQ4 across ef (F7, F7_ef16, F7_ef256):** H recovers the most headroom at every ef and budget; C_hw and C_proxy are within ~1 point of H at 5–10%; W or B is lowest of the metrics in every cell (B at ef 64 / 5% includes the item-0b outlier); every metric recovers 1.5–2.8× what random placement does.
- **RQ1 first look (ef 64, 159,245 pages):** Spearman with H: C_proxy 0.83, B 0.95, M 0.94, W 0.87, C_hw 0.90. Top-10% overlap with H: C_proxy 0.86, B 0.87, **M 0.67, W 0.63, C_hw 0.72**.
- **Validation (morning, analysis-only):** see section "Validation": remote-miss PEBS matches counting (0.96–0.97); load-latency PEBS × N is ~1.1% of counted loads (hardware tags a subset), so W is proportional only; split-half shows most H-vs-PEBS disagreement is sampling noise except at the top 1% (cache filtering there); non-stalled cycles unchanged; the first 32 B load of a vector is the DRAM miss, later loads mostly LFB. Five short runs proposed, none started.
- **For A to review (most important first):**
  0. **E3 v1 superseded** (Overnight log, Dec 1 23:47 ET): perf 5.15.223 output misparsed (W and served-from wrong), remote-miss run throttled by the kernel, G2 target missed in both main runs. Fixed (`d3d1cdb`), E3 rerunning with verified main runs. **Finding:** 74% of sampled ≥ 30-cycle index loads hit the line-fill buffer, not L3/DRAM; F6 now shows LFB; F12's L3 fraction will be near zero.
  0b. **E4 outlier** (Overnight log, 00:40 ET): one B-at-5% run 5.5 µs slow, unexplained; data kept. Option for A: add rounds 5–9 to the ef 64 session (~11 min).
  1. Index provenance (A's question): built on this server single-threaded at Dec 1 22:25–22:35 ET; byte-identical to the local ARM build because FAISS's add path at the pinned commit is deterministic and SIFT distances are exact in float32. Details in Overnight log, 23:35 ET.
  2. Fixes made without A: E2 thread count (`afd39f6`); exact perf event matching (`c191192`, E1b G4 runs without DRAM CAS reads, see Overnight log 01:50 ET). A-approved: T7 parse_perf and uncore-only PERF_ALLOW_MISSING (`0df02be`, `0c7aa67`).
  3. Optional extra runs (A's call; the machine is idle until 22:00 ET): (a) `E4_ROUNDS=10` at ef 64 to settle the item-0b outlier (~11 min); (b) E1b G4 with the kernel alias `uncore_imc/cas_count_read/` for DRAM CAS reads (~5 min; new event name in the data, Overnight log 01:50 ET). Neither is needed for the figures.
- **Timeline (ET, Dec 2):** all steps done 02:40 (E4 ef 16 02:01, E4 ef 256 02:31, final plots 02:40 after F12 fix). Nothing scheduled. Check point 14:00 ET is moot (E4 finished); deadlines remain: final push 21:30 ET, reservation end 22:00 ET.
- **10:10 ET — SIFT-uniform v2 done (E4 v2: 620 runs, 10 rounds, bounds local 225 / remote 313 µs).** Predictions: (a) M_long closes the gap to H: refuted (M_long 1.6–2.6 pts below H); C_hw_long ≈ H. (b) M_long ≥ H_thin: refuted (H_thin ≈ H). (c) C_cal ≥ M_long: confirmed at 1–10%; M_long ≥ H refuted. (d) H_cache > H at 1–2%: refuted (0.9–1.8 pts below H). (e) criticality beats H at 1–2%: confirmed at 1% only (C_cal +0.5 pts, C_hw_long +0.4), inconclusive at 2%. Why: X6–X10 (a graph-structure miss costs 2–3x a code miss; policies that rank by miss count over-fill with code pages). Figures V1–V5 (paper, talk).

## Research questions (A, 2026-12-02)

- **RQ1:** Do hotness and criticality rank HNSW index pages differently on disaggregated memory?
- **RQ2:** What do hardware counters reveal about the gap between them, from cache filtering and from memory-level parallelism?
- **RQ3:** How do graph structure (hubs) and the search-time setting efSearch shape the relationship between hotness and criticality?
- **RQ4:** At an equal fast-tier budget, what is the performance difference between placing by each?

## Current state / next step
- **Reservation change (A, Dec 2 09:2x ET): reservation ends 21:02 ET (19:02 machine), not 22:00.** New cutoffs: last timed step must end by 19:45 ET; final figures, NOTES and push by 20:30 ET (18:30 machine); 30 min margin before the end. Queued chain2 (`~/follow_v2.sh`, tmux `chain2`) starts only after chain1 prints CHAIN DONE: Zipf 0.99 (zipf, e2, mlong, calib, metrics, e4) → Zipf 0.6 (same) → e4c sift, zipf099 → gist e2. GIST mlong needs the pilot (N/nq rule), so it is not queued. Watchdog: log-stall and no-chain alerts plus a self-check every 20 min.

**Time zone (A, Dec 1):** A's times are US Eastern (ET). This machine's clock is MST (UTC−7), so **ET = machine time + 2 h**. Deadlines: check whether E4 will finish at **14:00 ET (12:00 machine)**; E4 must finish by **21:00 ET (19:00 machine)**; everything pushed with final plots by **21:30 ET (19:30 machine)**; reservation ends **Dec 2 22:00 ET (20:00 machine)**. Timestamps written by scripts (logs, "Run status") are machine time (MST); entries written by the operator say ET or MST explicitly.

*Updated 2026-12-01 (pre-launch audit): local development complete, including A's PEBS tuning criterion and ldlat = 30. A clean clone of origin/main ran `tools/setup.sh` + `tests/run_all.sh` in the container with the same result as below. Audit fixes: SKX data_src decoding, perf event detection gate, non-blocking pushes, disk check (see Log).*

- All code is written and tested locally in an Ubuntu 22.04 ARM container: `FAISS_OPT_LEVEL=generic`, one NUMA node, no PMU.
- `tests/run_all.sh` locally: **T0 to T4, T9, T10 PASS. T5, T6, T7, T8, T11 SKIP** with their local plumbing halves passing (they need 2 NUMA nodes or a PMU).
- **Next step (server, Dec 1 22:00 window):** follow the **Server runbook** below, verbatim.
- **Server (c6420, 2026-12-01):** hardware confirmed (2x Xeon Gold 6142, 2 NUMA nodes). Step 0: deploy key `~/.ssh/github_deploy` via `~/.ssh/config`; `~` has 55 GB free on local ext3, so no /mydata (DATA_ROOT=~). Step 2 setup done 20:35 MST (EXIT 0, AVX2 build OK, no dd fallback): both trees `libfaiss_avx2.a` at 0c269acd, simd_level=AVX2; index built 1 thread in 601 s, recall@10 0.8075/0.9675/0.9974 at ef 16/64/256. Step 3 tests ran 20:37-20:56.
- **Step 3 tests (after G4 fixes, 20:58 MST): 12 PASS, 0 FAIL, 0 SKIP** with PERF_ALLOW_MISSING=1 (uncore-only, A pre-approved; `unc_upi_txl_flits.all_data` missing on this host).
- **Done:** settings; A2 (G0 pass, ef 64 remote/local 1.39); tests; E1a (9 min).
- **Changes 1 and 2 (A, 2026-12-02) merged into main at 21:15 MST, between E1a and E2; tests/run_all.sh 12 PASS / 0 FAIL / 0 SKIP.** No completed checkpoint is invalidated (the touched scripts either belong to steps not yet run or change nothing for completed ones).
- **Idle since Dec 2 02:40 ET: all run_all steps done** (last: `~/run_steps.sh e1b e4_ef16 e4_ef256 plots_final` in tmux `runall6`, then `plots_final` again in `plots2` after the F12 fix; earlier `runall5`, Dec 1 23:58 ET, e3 through plots). Log `~/run_all.log`. E3 v1 was superseded (Overnight log, 23:47 ET).
- **Wrapper:** `~/run_steps.sh` (outside the repo) runs `exp/run_all.sh --only STEP` per step, re-verifies machine settings and the governor before each step, and waits while `~/run_hold` exists (for merges between steps). Run the tests from tmux, not from a node-1-pinned shell: `trace_run2` refuses to start without node-0 CPUs in its affinity (T2 fails with "need 1 physical cores on node 0").
- **Known log artifact:** each `run_all.sh --only` call ends by appending "run_all: all steps complete" below; it means only that this one step finished.
- **Estimated timeline:** see Morning summary (ET).

## Server runbook

Run everything from a tmux session (`tmux new -s hnsw`). The server instance may itself be pinned to node 1. Experiments pin themselves to node 0.

| # | Command | Expected duration | On failure |
|---|---|---|---|
| 0 | **Before cloning.** (a) Deploy key with write access (A adds it under the GitHub repo's Settings → Deploy keys): put it at `~/.ssh/github_deploy` (on the c6420 A set this up as `~/.ssh/github_deploy`), then add `Host github.com` / `IdentityFile ~/.ssh/github_deploy` / `IdentitiesOnly yes` to `~/.ssh/config`, and run `ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts`. Check with `ssh -T git@github.com`. (b) Disk: `df -h ~`. If less than 40 GB is free there (or `~` is NFS), use the node's spare disk: `sudo /usr/local/etc/emulab/mkextrafs.pl /mydata && sudo chown $USER /mydata`, then `echo 'export DATA_ROOT=/mydata' >> ~/.bashrc` and open a new shell, so every later command sees it. | 5 min | No deploy key: clone over HTTPS (public repo); `tools/git_push.sh` then fails fast without prompting, and results stay committed locally. Report to A. |
| 1 | `git clone git@github.com:AnuptaA/criticality-based-memory-placement.git ~/repo && cd ~/repo` | 1 min | check SSH key / network |
| 2 | `FAISS_OPT_LEVEL=avx2 tools/setup.sh 2>&1 \| tee ~/setup.log` | ~45 min (apt 5, FAISS 2 builds ~15, SIFT download 2, single-threaded index build 15–20, recall check 3) | Re-run: setup is idempotent and skips finished steps. If FAISS fails to build, read `~/faiss/make-*.log`. |
| 3 | `tests/run_all.sh 2>&1 \| tee ~/tests.log` | ~20 min | **Must show 0 failed and 0 skipped** on the server (T5–T8 and T11 run their server halves). Any FAIL → gate **G4**: stop and report. |
| 4 | `exp/run_all.sh --dry-run`, then `exp/run_all.sh 2>&1 \| tee -a ~/run_all.log` (in tmux) | ~4 h 40 min (see plan below) | Stops at the first test failure or decision gate, writes `results/gates/G*.md`, appends to this file, and pushes. Report to A and **do not continue past a gate** without A's answer. |

- **Resuming:** `exp/run_all.sh` skips finished steps (`results/.checkpoints/<step>.done`). Use `--from STEP` or `--only STEP` to rerun parts. A finished step re-runs only if its checkpoint file is deleted.
- **Data locations on the server:**
  - FAISS trees: `~/faiss/{install-clean,install-trace}`
  - SIFT: `~/data/sift`
  - Index: `~/indexes/sift_hnsw_M16.index` plus `.manifest.json`
  - Traces: `~/traces`; perf data: `~/perfdata`; raw runs: `~/runs`
  - Derived and committed results: `results/`; figures: `figures/`
- **Pushes:** after every step, plus every 20 min in the background, pinned to node 1's CPUs (`tools/git_push.sh`, which refuses files over 50 MB). Pushes never prompt (SSH BatchMode, `GIT_TERMINAL_PROMPT=0`). A failed push only warns, and commits stay local. `HNSW_DEPLOY_KEY=/path` is an alternative to `~/.ssh/config`.
- **SIFT1M download** is `ftp://ftp.irisa.fr/local/texmex/corpus/sift.tar.gz` (reachable 2026-12-01). If FTP is blocked, copy the four `.fvecs`/`.ivecs` files into `$DATA_ROOT/data/sift/` by another route (e.g. scp from A's laptop, `~/hnsw-data/data/sift/`). `setup.sh` only checks their sizes.

### Plan printed by `exp/run_all.sh --dry-run` (local container; on the server the opt level reads avx2)

```
run_all.sh plan (host hnswdev, FAISS_OPT_LEVEL=generic, data /data)
  settings ~  1 min  [todo] machine settings (THP off, numa_balancing 0, paranoid -1, governor) + verify
  a2       ~  6 min  [todo] A2 baseline local vs remote, ef 16/64/256, 3 interleaved rounds; gate G0
           A2: 3 rounds x {local,remote} x ef {16 64 256} = 18 runs of 10k queries
  tests    ~ 20 min  [todo] server-only tests T5 T6 T7 T8 T11 (must PASS, not SKIP)
  e1a      ~ 30 min  [todo] E1a counters G1-G3, 1 thread perquery, local/remote x ef 16/64/256 x 5 rounds (gate G1 via perf probe)
           E1a: 5 rounds x {local,remote} x 9 (threads mode ef group) configs = 90 perf-stat runs
  e2       ~ 15 min  [todo] E2 traces at ef 64/16/256 (100k learn), graph dump, exact kNN, hubness
           E2: trace_run2 (100k learn queries) at ef 64 16 256, graph_dump, knn_exact (nq=100000), hubness, page_metrics (trace-only)
  e3       ~150 min  [todo] E3 PEBS pilot+tune on top 10% by pilot samples (gate G2), remote-miss + ldlat=30 runs, page_metrics, H4 counts
           E3: pilots (20k learn queries each; rerun denser if too sparse) -> tune N so the top 10% of pages by pilot sample count get >= 50 samples -> 3 main PEBS runs (remote-miss@remote, ldlat=30@remote, ldlat=30@local), each <= 45 min -> parse_perf -> page_metrics_ef64 -> e3_summary.json (H4 counts)
  e4       ~ 30 min  [todo] E4 page lists + 5 rounds x 26 placements at ef 64 (gate G3)
           E4: make_pagelists (random x3 seeds + H, C_proxy, M, W, C_hw) x budgets {5,10,25}% -> 5 rounds x (24 lists + local + remote) = 130 runs
  e1b      ~ 25 min  [todo] E1b counters G1/G2/G4, batched at threads 1/8/16, local/remote, ef 64 x 5 rounds
           E1b: 5 rounds x {local,remote} x 9 (threads mode ef group) configs = 90 perf-stat runs
             E1b uses search-mode batched at threads 1, 8, 16 (nq=50000, evaluation queries cycled)
  plots    ~  3 min  [todo] all figures (paper PDF + talk PNG)
  estimated total remaining: ~280 min (~4 h 40 min)
```

### Decision gates (the server instance stops here and reports to A)

- **G0 (revised, R2).** After A2, `exp/gate_g0.py` stops the run only if one of these holds:
  1. recall@10 at any ef differs from this index file's `index_manifest.json` value (exact match required);
  2. at ef 64, the mean latency ratio remote/local is outside [1.2, 1.8];
  3. the coefficient of variation across repeats exceeds 3% for any (placement, ef).

  Comparing absolute latencies with the old baseline is **not** a gate. The old binary linked `libfaiss.a` (probably no AVX2 kernels) and bound all process memory remote. The comparison goes to `results/gates/G0_info.md` and `results/csv/g0_comparison.csv` as information, alongside the new runs' `faiss_lib` and `simd_level`. On a stop, report the A2 CSV, `results/env/<host>/`, and which condition fired.
- **G1 (revised, R3).** Before E1a, `exp/perf_probe.sh` checks that perf 5.15 can start counters disabled (`-D -1`) and toggle them through `--control fifo:ctl,ack`, with acks, and that counts outside the window are excluded. The probe then runs `exp/perf_events_check.py`: every G1–G4 counter event (Skylake-SP names, including the uncore UPI/IMC events) must be in `perf list`, and both PEBS events (`mem_load_l3_miss_retired.remote_dram:pp`, `cpu/mem-loads,ldlat=30/P`) must open under `perf record -d -W`. Results go to `results/env/<host>/perf_events.json`. A missing event is a G1 stop that names the event; with A's approval, `PERF_ALLOW_MISSING=1` continues with missing events skipped and recorded per row (`missing_events`). The probe runs at the start of both E1a and E3. If any check fails: **stop the first time and report to A.** Do not fall back on your own. Once A approves, rerun with `PERF_MODE` set to the approved fallback, in this order of preference:
  1. `amortized`: repeat the query set until load + setup is < 2% of counted cycles. `setup_frac` = cycles of a `--load-only` run with the same binary and placement ÷ the run's counted cycles, measured and recorded per run. Rows above 2% are flagged (`setup_flag`).
  2. `subtracted`: measure a `--load-only` run per (binary, placement, group, repeat) and subtract its counts. Raw and load counts are kept (`raw_*`, `load_*` columns).

  Every counter CSV row records `perf_mode` and `setup_frac`.
- **G2 (revised).** E3 tunes the sampling period N per event from a pilot run under `remote`.
  - **Criterion:** the pages in the top 10% of the page universe *by that pilot's own sample count* must each receive ≥ 50 samples in the main run. For the remote-miss event that means the top 10% by remote-miss samples; the load-latency event uses its own samples the same way. Each main run is capped at ~45 min.
  - **Choice:** the fewest queries first (one 100k training pass if possible, otherwise the training set repeated), then the largest such period.
  - **Sparse pilot:** if the 10%-boundary page got no pilot sample at all, the pilot was too sparse to extrapolate from. It is repeated at a 4× smaller period, at most twice. This is not a gate.
  - **Stop condition:** `exp/pebs.py tune` stops with exit 12 and `results/gates/G2.md` **only if even the top 10% by sample count cannot reach 50 samples within the cap.** The report gives every pilot attempt, the boundary page's samples and the time per query. Proposals: coarser regions (64 KB) or top-pages-only analysis.
  - **H4 counts are a result, not a gate.** The number and fraction of top-10%-*by-H* pages with zero and with < 5 remote-miss samples go into `results/derived/pebs/e3_summary.json` (`h4_main`, from the main run), the `page_metrics_ef64.csv.manifest.json` (`h4`), and `tune.json` (`h4_pilot`).
- **G3.** A placement fails verification, or migration is too slow (`hnsw_run` exits 3; `results/gates/G3.md`). Report, and propose `mbind(MPOL_MF_MOVE)` over ranges.
- **G4.** Any test fails or any result is implausible (including a base % 4096 mismatch in `page_metrics.py`, exit 3) → stop, report raw data, don't build on it.

Exit codes used by the scripts: G0=10, G1=11, G2=12, G3=13, G4=14, SKIP=77.

## Open questions for A (none block the run)

1. **Served-from columns.** The Section 7 `frac_*` columns are computed under `remote`. The `local` profile is in extra `*_local` columns, plus `frac_lfb`, `frac_remote_cache` and `frac_other` (appended; nothing renamed). With ldlat = 30, `frac_l1` and `frac_l2` are ~0 by construction. F6 reports L3 vs local DRAM vs remote DRAM, with the small remainder shown as "Other".
2. **F3 talk version** shows in-degree and visit concentration; N10 is in the paper version only, to keep the slide readable.

(Resolved: the PEBS "every top-10%-by-H page" target and the `PEBS_QUANTILE` question are replaced by the revised G2 criterion above.)

## FAISS source findings (pinned commit `0c269acd`; the source wins over the spec)

1. `search_impl` (HNSW.cpp:1777) calls `qdis(entry_point)`, which FAISS does **not** count in `ndis`. A decided to trace it as a vector read (batch 1, step 0, flag ENTRY). **T2 checks traced vector reads = `ndis + nq`.**
2. The stats symbol is `faiss::hnsw_stats` (IndexHNSW.cpp:47). It is accumulated with `combine_atomic` in `hnsw_search` only when `get_search_stats_enabled()` is true (the default).
   - Upper levels: `nhops += 1` per greedy iteration.
   - Level 0: `nhops += nstep`, with `n1`/`n2` only when `level == 0`.
   - The level-0 `step++` hook is therefore at `neighbor_range(v0, …)` (L1170), **not at `pop_min`**: a pop that hits the `do_dis_check` break reads no neighbor list and is not counted in `nhops`. **T2 checks traced expansions = `nhops` exactly.**
3. Upper-level reads in `greedy_update_nearest_impl` (L702): `distances_batch_4` counts as batch 4; leftovers go through `qdis(…)` as batch 1.
4. Level 0 has two `evaluator.evaluate(saved_j, counter, …)` sites in `search_from_candidates_fixVT` (L1209, L1219); batch = `counter`.
   - The neighbor list is scanned twice (prefetch loop, then eval loop) but counted as one list read.
   - The RaBitQ evaluator shares the template and is not hooked.
5. `neighbor_range` reads `offsets[no]` once. `cum_nneighbor_per_level` is tiny and not traced.
6. Only the default bounded-queue / `SM_DEFAULT` path is hooked. `trace_run2` asserts that path is active.
7. `hnsw_search` uses `omp parallel if (i1 - i0 > 1)`, so `search(1, …)` runs single-threaded and the thread_local trace buffer is safe (T3: 1 vs N threads byte-identical).
8. Array types: `hnsw.offsets` (`std::vector<size_t>`), `hnsw.neighbors` (`MaybeOwnedVector<int32>`), `hnsw.levels` (`std::vector<int>`), `IndexFlatCodes::codes` (`MaybeOwnedVector<uint8_t>`, 512 B per vector).
   - All four are separate mmap'd allocations. Locally, base % 4096 = 16 for every array (the glibc chunk header), so a 512 B vector straddles two pages for 1 in 8 vectors.
9. **SIMD and library selection (R2).** `FAISS_OPT_LEVEL` ∈ {generic, avx2, avx512, avx512_spr, sve, dd}.
   - In a non-`dd` build, `libfaiss.a` is the baseline (`SIMDLevel::NONE` on x86). AVX2 code is only in `libfaiss_avx2.a`, built only when `FAISS_OPT_LEVEL=avx2`.
   - `dd` adds runtime dispatch to `libfaiss.a`, selected with the `FAISS_SIMD_LEVEL` env var.
   - Consequence: the old baseline linked `libfaiss.a`, so it **probably ran without AVX2 distance kernels**. Old absolute latencies are not comparable.
   - Every manifest records `faiss_lib`, `faiss_lib_sha256`, `faiss_opt_level`, `simd_level` (`SIMDConfig::get_level_name()`), `simd_dispatched`, `simd_dd` and `simd_compiled_mask`.
   - The local container reports `ARM_NEON`. The server is expected to report `AVX2`.
10. **Same opt level for both trees (R6).** `tools/faiss_build.sh` builds `faiss-clean` and `faiss-trace` with one `FAISS_OPT_LEVEL` and refuses to reuse a tree stamped with another level. T1 asserts the two binaries report identical `faiss_opt_level` / `simd_level` and identical result IDs.
11. FAISS's `install` target always needs the generic `faiss` target, so the build script builds only the target for the chosen level and copies the library and headers by hand. Build directories are deleted afterwards.
12. perf 5.15.224 (checked against the `linux-tools-5.15.0-204-generic` binary's `--help`):
    - `-D, --delay <n>` with `-1` = start with events disabled.
    - `--control fifo:ctl-fifo[,ack-fifo]` accepts the commands `enable` / `disable` and replies `ack\n`. Both `perf stat` and `perf record` support it.
    - `perf script -F` accepts `pid,addr,weight,data_src`. `weight` and `data_src` are missing from the `-h` text but present in the binary.
    - In perf's output, `data_src` comes as raw hex followed by a decoded `|OP …|LVL …|…` block, then `weight`. `parse_perf.py` handles either order and decodes the raw `data_src` bits itself (`analysis_lib.classify_data_src`).

## Design decisions (A-approved)

- **R1, page identity across processes.**
  - Every `layout.json` and run manifest records `base_mod_page = base % 4096` per array.
  - `page_metrics.py` asserts that this matches across the trace, PEBS remote-miss, and PEBS load-latency runs, and fails loudly (exit 3, G4) on a mismatch.
  - Page lists are stored as array-relative byte ranges `array byte_start byte_end page_index_ref`. `hnsw_run` converts them to its own pages at runtime (`ranges_to_pages`). If the list's `ref_base_mod_page` differs, it warns, still converts by byte range (`pagelist_offset_match=false`), and records the actual `pages_on_node0`.
  - T11 checks this locally on synthetic layouts and cross-process on the server.
- **R3:** no silent perf fallback (see G1).
- **R4:** every figure is produced as `figures/paper/*.pdf` and `figures/talk/*.png` (1920×1080). T10 checks both.
- **R5:** local hubness may use a 10k-query subset. It was not needed: the full 100k exact kNN took 283 s locally, so the local scale equals the server's.
- **R7:** `hnsw_run --search-mode {perquery,batched}` is always explicit. A2, E1a, E3 and E4 use perquery at 1 thread. **E1b uses batched at every thread count, including 1.**
- **PEBS tuning criterion (A, 2026-12-01).** N is tuned on the top 10% of pages by the pilot's own sample count. The top-10%-by-H zero / < 5 sample counts are reported as H4 evidence. G2 fires only if even the top 10% by sample count cannot reach the target (see G2). Code: `exp/pebs.py` (`decide`, `h4_from_pages`, `summarize`), `analysis_lib.h4_counts`.
- **Load-latency threshold ldlat = 30 (A, 2026-12-01).** All load-latency runs use `cpu/mem-loads,ldlat=30/P` (perf mem's default) instead of 64. An L3 hit on Skylake-SP is ~50–70 cycles, so a 64-cycle threshold would drop many L3 hits and bias the served-from profile toward memory. W(p) uses the same 30-cycle runs.
  - The threshold is recorded in every run manifest (`ldlat_threshold`; null for runs without load-latency sampling), in each PEBS summary, in `tune.json`, `e3_summary.json`, the page-metrics manifest and the page-list manifests.
  - `page_metrics.py` refuses (exit 3, G4) any load-latency run whose manifest threshold is not 30.
- **Single-node machines:** `hnsw_run --placement local` skips migration and verification (status `single-node`), because the container blocks `move_pages`. `remote` and `pages:` exit 77 (SKIP).

- **Scope additions (A, 2026-12-02).**
  - **Change 1, bytes-moved metric B** (a third baseline, after the SHINE paper's reasoning). Definition under Definitions. B is in `page_metrics` (column `B`), all rank comparisons (F4 Spearman matrix, `results/csv/rank_compare.csv` with Spearman and top-1/5/10% overlap for every metric pair and ef, F5 capture curves), `make_pagelists` (policy `B` at 5/10/25%), E4 and the policy figures (F7, F11). T10 has hand-computed B values.
  - **B's neighbor-list size (A, 2026-12-02):** the actual neighbors, i.e. the entries before the first −1, not the allocated slots and not counting the −1 sentinel read. `tools/nbr_counts.py` parses the FAISS index file (`IHNf` layout at the pinned commit) and must match `graph_dump`'s `offsets`, `levels` and level-0 in-degree exactly (else exit 3, G4). Output: `$TRACE_DIR/graph/nvalid.npy` (uint8, node × level).
  - **E4 at ef 64 includes B in the same interleaved session.** E3 at ef 64 ran before Change 1 was merged, so step `e3_b64` recomputes `page_metrics_ef64` with B from E3's saved PEBS runs (tuning and sampling are skipped because their outputs exist; no new samples). E4 at ef 64 then runs once, with B.
  - **Change 2, hardware criticality across efSearch (RQ3).** E3 also runs at ef 16 and ef 256 (`E3_EF`), each with its own pilot and tuning under the same G2 rules. ef 64 keeps its original paths. Other ef use `$PERF_DIR/e3_ef{ef}`, `results/derived/pebs/ef{ef}/` (tune.json, e3_summary.json, PEBS tables), `page_metrics_ef{ef}.csv` and `results/gates/G2_ef{ef}.md`. Raw perf.data for ef ≠ 64 carries `_ef{ef}` in its name. Then, if time allows, E4 at ef 16 and 256 (`E4_EF`), with all policies including B and local/remote bounds per session: `exp/pagelists/ef{ef}/`, `runs/e4_ef{ef}`, `e4_placement_ef{ef}.csv`.
  - **New figures:** F11 = Spearman(H, X) vs efSearch for each other metric X. F12 = small multiples vs efSearch: top-1% and top-10% visit share; approach-phase share of vector reads (f = 10/20/30 in the paper version, 20 in the talk version); fraction of top-10%-by-H pages served mostly from L3. F4–F7 are also produced per ef (`_ef16`, `_ef256` suffixes; ef 64 keeps the original names) where data exists.
  - **F12 "served mostly from L3" (approved by A, Dec 1 23:30 ET):** more than 50% of the page's sampled loads (≥ 30 cycles, under `remote`) come from L3, among top-10%-by-H pages with ≥ 1 load-latency sample.
  - **Order after the core run reaches E4:** e4 (ef 64, with B) → e3_ef16 → e3_ef256 → plots → e1b → e4_ef16 → e4_ef256 → plots_final. Drop from the end if time runs short. Everything pushed with final plots by Dec 2 21:30.
- **Morning plan v2 (A, 2026-12-02 morning).** Goal: a fair comparison of hotness and criticality, a better criticality metric, realistic workloads. Applies to every v2 workload (SIFT-uniform `sift`, SIFT-Zipf 0.99 `zipf099`, SIFT-Zipf 0.6 `zipf06`, GIST1M `gist`, GIST-Zipf 0.99 `gist_zipf099`), at ef 64 (SIFT-uniform keeps its ef 16/256 data).
  - **M_long, C_hw_long:** M and C_hw from a remote-miss PEBS run 4x longer than the original ef 64 main run (N 216, 1.6M training queries = 16 passes), for ~0.98 reliability (Validation check 2).
  - **H_thin:** trace H after seeded binomial thinning (seeds 1, 2) to the main remote-miss run's sample count (sampled hotness at equal noise). *Operator reading:* the count is the ranked-array samples of a 1x run, i.e. the original main run's 7,470,657 for SIFT-uniform, and M_long's / 4 for workloads that only have the 4x run.
  - **C_cal (headline criticality):** placements on training queries at ef 64, 1 thread: all remote, only codes local, only neighbors local, only offsets local, all local; 5 interleaved rounds. w(a) = (T_remote − T_only_a, paired by round) / (remote misses on a per query from M_long); C_cal(p) = M_long(p) × w(array(p)). w(a) reported with standard error (paired-round spread / √rounds) and the additivity check Σ_a saving(a) / (T_remote − T_local).
  - **H_cache:** H(p) × r(bucket, array), r = remote misses per visit (Σ M_long / nq_long) / (Σ H / nq_trace) of p's within-array H-rank bucket (top 0.1%, 0.1–1%, 1–5%, 5–10%, 10–25%, rest), from the M_long run.
  - **Budgets** 1, 2, 5, 10, 25%. **E4 v2** policies: random (3 seeds SIFT-uniform, 1 otherwise), H, H_thin (both seeds), H_cache, B, C_proxy, M_long, C_hw_long, C_cal + local/remote bounds, interleaved, 10 rounds SIFT-uniform / 5 others; mean, p99, recall, headroom.
  - **simZipf** (after Aker, PVLDB 2026, Sec. 5.1): 10k groups of 50 queries q' = (1 − λ) q + λ p (p another sift_query vector, λ ~ U(0, 0.5), seeded and stored), Zipf popularity over groups (1/rank^s, ranks from a seeded permutation), s ∈ {0.99, 0.6}; training sequence 100k (seed A = 1), evaluation 10k (seed B = 2); exact top-100 ground truth for evaluation by `knn_exact`. **Train and eval share group popularity by design (persistent popularity) and may contain repeats.** Data `~/data/zipf*/` (sift_learn = training sequence, sift_query = evaluation sequence, sift_base symlink), parameters `zipf_params.npz`, manifest copied to `results/csv/v2/zipf*/workload_manifest.json`.
  - **GIST1M:** `ftp://ftp.irisa.fr/local/texmex/corpus/gist.tar.gz`, HNSW M = 16, efConstruction = 200, multithreaded build (threads and sha256 recorded). Uniform: train = first 100k of gist_learn (500k), eval = gist_query (1,000). The binaries read `{data}/sift_*`, so `~/data/gist/sift_*` are symlinks to the `gist_*` files; vector size for page math comes from the layout's `elem_size` (3840 B) instead of the SIFT constant.
  - **Contention subset** (SIFT-uniform, SIFT-Zipf 0.99): 16 threads, batched, budgets 1/5/25%, random, H, H_thin, M_long, C_cal, H_cache + bounds, 5 rounds. *Operator note:* batched mode (FAISS parallelizes over queries) yields throughput only; p99 needs per-query timing under threads, which hnsw_run does not have (proposed if time).
  - Every result gets an entry in **Explanations** (result, explanation, evidence, status).

## Explanations (A, 2026-12-02 morning: result, explanation, evidence, status ∈ explained / hypothesis / tested-confirmed / tested-refuted)

- **X1. Load-latency PEBS × N_ℓ ≈ 1.1% of counted loads.** Explanation: the load-latency facility tags only a subset of loads. Evidence: `validation_pebs_vs_count.csv` (0.011 for remote and local DRAM at every ef; 0 throttle/lost). Status: hypothesis (test: optional step 7).
- **X2. Most H-vs-PEBS disagreement over all pages is sampling noise.** Evidence: `validation_split_half.csv` (H-vs-M 0.94 ≥ M split-half reliability 0.92 at ef 64; disattenuated 0.96–0.98). Status: tested-confirmed (analysis); M_long tests it with 4x samples.
- **X3. Cache filtering exists only for the hottest ~1% of pages.** Evidence: `validation_cache_filter.csv` (codes top 0.1%: 0.02–0.25 misses per read vs ~3.2 rest). Status: tested-confirmed (SIFT-uniform).
- **X4. LFB samples are loads waiting on in-flight lines.** Evidence: `validation_lfb_lines.csv` (first 32 B load of a vector 78–83% DRAM; later loads mostly LFB with DRAM-like latency). Status: tested-confirmed (analysis).
- **X5. Remote slowdown is all L3-miss stall time.** Evidence: `validation_stall.csv` (non-stalled cycles ratio 1.005–1.020; 97.5–99.4% of extra cycles are stalls). Status: tested-confirmed.
- **X6. A remote miss on graph structure costs 2–3x more than one on vector codes (SIFT-uniform, ef 64, 1 thread).** w(a) from C_cal calibration (5 rounds, 100k training queries): codes 0.0205 ± 0.00004 µs/miss, neighbors 0.035 ± 0.002, offsets 0.055 ± 0.002; per-query savings 78.9 / 4.5 / 4.5 µs of 86.6 total (additivity 1.015). Explanation: neighbor-list and offset loads are on the dependent pointer chase (the next vector address depends on them) and are few per hop, so their latency is exposed; code misses within a distance computation overlap (memory-level parallelism, cf. X4: later loads wait in the LFB on lines already in flight). Evidence: `results/csv/v2/sift/calib_runs.csv`, `metrics_v2.csv.manifest.json` (calibration). Status: result tested; explanation hypothesis.
- **X7. SIFT-uniform E4 v2: headroom tracks captured C_cal, not captured misses or captured H.** Fits of headroom on captured share (60 lists, 10 rounds): C_cal R² 0.998 (slope 0.87), ≤ 2% budgets 0.979; M_long 0.986, ≤ 2% 0.486; H 0.979, ≤ 2% 0.736. Evidence: `results/csv/v2/sift/a2_fits.csv`, `e4v2_summary.csv`. Status: tested-confirmed (SIFT-uniform).
- **X8. Miss-count policies (M_long, H_cache) lose to H by 0.9–2.6 pts of headroom at every budget because they fill the budget with code pages.** At 1%: M_long 1469 codes + 123 offsets pages, H_cache 1457 + 134, H 442 codes + 1116 offsets + 34 neighbors. Codes carry 95% of remote misses, but a code miss is worth 0.021 µs vs 0.055 for offsets (X6). Weighting misses by w(a) (C_cal) or by load latency (C_hw_long) restores the offsets and matches or beats H. Evidence: `a1_a2_lists.csv`, `predictions.csv` (M_long − H −1.6 to −2.6 pts, H_cache − H −0.9 to −1.8, se 0.09–0.20). Status: tested-confirmed (composition and w(a) measured; no separate ablation run).
- **X9. More samples are not the limit: H_thin (H thinned to the main remote-miss run's sample count, 2 seeds) equals H within ±0.3 pts at every budget, and M_long (4x samples) still loses.** So M's deficit vs H is what M counts (misses, mostly codes), not sampling noise; this extends X2. Evidence: `e4v2_summary.csv`. Status: tested-confirmed (SIFT-uniform).
- **X10. Criticality wins only at the smallest budget, by a small margin.** C_cal − H = +0.50 ± 0.13 pts at 1% (4 se), +0.24 ± 0.13 at 2% (inconclusive), ≤ 0 at 5–25% (H +0.3–1.2 pts better at 10–25%; C_cal cannot rank pages within an array). At p99 C_cal ≥ H at 1–10% (3.5 vs 2.8% at 1%; single-run p99s, no paired test). Explanation: at ≥ 5% both policies already hold all 1954 offsets pages and differ only in which code pages they add, where C_cal ranks by miss count (X8's weakness) and H by accesses. Status: result tested; explanation hypothesis.

## Validation (A, 2026-12-02 morning; analysis-only, no new runs, no Definition or existing result changed)

Tool `exp/validate_pebs.py` (`6c207b0`, merged `634e7cd`; suite 12/0/0). `extract` re-read the 9 main E3 perf.data files with timestamps into `~/perfdata/validation/*.npz` (outside the repo); for every run the sample count and every page's (samples, lat_sum) equal the committed pages.csv, and the sampled span equals the run's timed search phase (e.g. 148.97 s vs 148.98 s at ef 64). Recomputing M, W, C_hw from these samples reproduces page_metrics_ef*.csv (M exact; C_hw and W to ≤ 5e-6 relative = the CSV's 6-digit rounding; `results/csv/validation_reproduce.json`). Outputs: `results/csv/validation_{pebs_vs_count,split_half,stall,cache_filter,lfb_lines}.csv`. ET 07:30–08:10.

1. **PEBS vs counting** (`validation_pebs_vs_count.csv`). Remote-miss: N × samples / nq vs E1a's counted `mem_load_l3_miss_retired.remote_dram` per query = **0.974 / 0.959 / 0.967** (ef 16/64/256): within 10%. Residual: different query sets (PEBS = training, E1a = evaluation), zero throttle/lost. **Load latency: N_ℓ × samples is only ~1.1% of the counted loads** for the same source (remote DRAM 0.011, local DRAM 0.011, L3 0.013–0.014), the same at every ef and placement. Not throttling (0 throttle/lost) and not the window (span = timed phase). Explanation (Intel SDM, load-latency facility): hardware tags only a subset of loads for latency measurement, so the ldlat counter counts tagged loads over the threshold, not all of them. Consequence: **W is proportional to, not an estimate of, total sampled latency**; ranks are unaffected if tagging is uniform across pages, which existing data cannot prove (one tagged load in flight at a time could under-tag loads in high-MLP bursts). The identical 1.1% for local and remote DRAM argues against a strong latency dependence. PEBS also slows the run: per-query time +15–20% vs E1a (sampling interrupts); counts per query are unaffected (ratio above).
2. **Split-half reliability** (`validation_split_half.csv`; halves = alternating training passes, and separately even/odd samples; the two agree to ±0.003 except ef 256 remote-miss, which has 1 pass, so its pass split = different queries, 0.807 vs 0.835). Half-vs-half Spearman (Spearman–Brown full-run reliability): **M 0.843 / 0.856 / 0.835 (0.92 / 0.92 / 0.91); C_hw 0.754 / 0.755 / 0.671 (0.86 / 0.86 / 0.80); W 0.808 / 0.795 / 0.802 (0.89 / 0.89 / 0.89)** at ef 16/64/256. Existing H-vs-X Spearman: M 0.92 / 0.94 / 0.94, C_hw 0.90 / 0.90 / 0.85, W 0.87 / 0.87 / 0.88, i.e. **at or above each metric's own reliability**. Corrected for attenuation (H is a deterministic trace count, so only X is noisy): ρ(H, M) 0.96–0.98, ρ(H, C_hw) 0.95–0.98, ρ(H, W) 0.92–0.93. **Most of the measured H-vs-PEBS disagreement over all pages is sampling noise.** Top-10% overlap tells the same story (half-vs-half 0.49–0.58 vs H-vs-X 0.61–0.72). Exception, the very top: top-1% overlap H-vs-M 0.06 / 0.11 / 0.26 and H-vs-W 0.40 / 0.17 / 0.05 are below the half-vs-half values (M 0.30–0.32, W 0.27–0.47), so at the top 1% M and W disagree with H by more than noise (consistent with check 4). C_hw's top 1% is stable (half-vs-half 0.87–0.89) because neighbors/offsets pages (weight 1) dominate it. Spearman over all 159,245 pages is pulled down by the many low-count pages; the doubled-samples M is the Spearman–Brown column.
3. **Stall accounting** (`validation_stall.csv`, E1a G1/G2, 1 thread, evaluation queries). Non-stalled cycles per query remote/local **1.020 / 1.008 / 1.005**: unchanged. Stalled-cycle ratio 1.69 / 1.71 / 1.71 vs counters' latency ratio (A2/A3) 1.66 / 1.69 / 1.69: close (stall ratio 1–2% higher). Extra remote cycles that are L3-miss stall cycles: **97.5 / 99.1 / 99.4%**. Total-cycle ratio 1.38 / 1.39 / 1.38 = A2 latency ratio 1.38 / 1.39 / 1.38. Consistent.
4. **Cache filtering by H bucket** (`validation_cache_filter.csv`; buckets within each array by H; misses per visit = (M / nq_pebs) / (H / nq_trace)). Codes at ef 16/64/256: **top 0.1% (125 pages, 0.5 MB): 0.022 / 0.065 / 0.25 misses per vector read**; 0.1–1% (to 4.9 MB): 0.58 / 1.55 / 2.48; 1–5% (to 24 MB): 2.30 / 2.74 / 2.87; 5–10%: 2.92 / 2.96 / 3.01; 10–25%: ~3.1; rest: 3.23–3.27. Load-latency L3 share: 15–19% in the top 0.1% vs 1.6% in the rest. Neighbors and offsets show the same shape (top 0.1%: 0.03–0.28 misses per list read vs 1.8–1.9 rest; offsets 0.01–0.13 vs 1.1–1.2). **H4 holds at the scale of the top ~1% of pages (≤ 5 MB, well inside the 22 MB L3) and fades by the 1–5% bucket; the top 10% as a whole (~49 MB of codes) is not filtered**, which is why H4's top-10% count found no zero-sample pages. A vector read costs ~3.2 remote-DRAM demand misses outside the top buckets, not 8–9 (lines per vector): see check 5.
5. **LFB by line** (`validation_lfb_lines.csv`, load-latency samples, codes/neighbors/offsets, remote and local). Codes base % 64 = 16, so each 512 B vector spans 9 lines and the AVX2 kernel's 32 B loads at vector offsets 0, 32, … split a line every second load; a sample's address is the load's start, so "hardware line" = 64 B chunk index for every sampled load. By 64 B line, line 0 is the most DRAM-heavy (remote DRAM 41%, LFB 48%), lines 1–7 66–87% LFB with lines 3 and 7 elevated DRAM (24%, 29%). By **32 B load: the vector's first load (offset 0) is 78–83% DRAM and 8% LFB at every ef; the odd (line-split) loads are 79–95% LFB except loads 7 and 15 (the last split load of each 256 B half, 72–82% LFB, 11–22% DRAM); the even loads after the first are 54–82% LFB, 17–41% DRAM.** So the hypothesis holds at load granularity: the first touch misses to DRAM; most later loads find their line in flight (an earlier split load or the hardware prefetcher; FAISS issues no software prefetch for d = 128 codes, checked in `distances_avx2.cpp`/`HNSW.cpp`). LFB-dominated samples carry DRAM-like latency (ef 64, odd loads: 390–720 cycles remote vs 270–480 local; the first half of the vector is slower than the second), so they are memory stalls, not cache hits. Neighbors: level-0 list lines 90–92% LFB; offsets: 93% DRAM (one 8 B load per expansion).

**Proposed short runs (not started; A decides):** (a) independent repeat of remote-miss at ef 64, same N = 216, 400k queries: test-retest including between-run variance (placement, allocation); ~10 min. (b) perf stat counting of `cpu/mem-loads,ldlat=30/` next to `mem_load_retired.*` and `mem_load_l3_miss_retired.*` (ef 64, local/remote, 5 rounds): checks the load-latency tagging explanation in check 1 directly; ~5 min. (c) PEBS sampling of `mem_load_retired.l3_hit:pp` and `mem_load_retired.fb_hit:pp` with addresses at ef 64 under remote (tuned like G2): direct per-page cache filtering and LFB per page; needs two event entries in pebs.py + a test; ~25 min. (d) a 4× longer remote-miss run at ef 64 (1.6M queries, N 216): Spearman–Brown predicts M reliability ~0.98, enough to measure H-vs-M disagreement above noise; ~15 min. (e) `E4_ROUNDS=10` at ef 64 for the B-at-5% outlier; ~11 min. All five ≈ 66 min, well inside the 21:00 ET cutoff.

## Local results (container, informational only)

- Index: recall@10 = 0.80754 / 0.96746 / 0.99737 at ef 16 / 64 / 256, matching the c6420 numbers.
  - sha256 `4ee4b03d…` (multithreaded local build; the server builds its own single-threaded index and records its own manifest). The server build turned out byte-identical; see Overnight log, Dec 1 23:35 ET.
- Trace ef 64, 100k training queries: per query, 1283.7 vector reads, 65.5 level-0 and 10.2 upper expansions.
  - 91.2% of vector reads come in batches of 4.
  - The top 1% / 5% / 10% of nodes take 9.3% / 19.6% / 29.4% of vector reads.
- Page universe: 159,245 pages (codes 125,001, neighbors 32,290, offsets 1,954); levels has 977 pages.

## Log

- 2026-12-01 01:30 UTC: environment set up (Colima, `hnswdev` container). FAISS clean and trace built (generic, about 3 min each). SIFT1M downloaded; index built (141 s, 6 threads).
- 2026-12-01 ~02:30 UTC: all C++ and Python components written. `tests/run_all.sh`: 7 PASS, 0 FAIL, 5 SKIP (server-only).
- 2026-12-01 ~03:30 UTC, pre-launch audit: a clean clone of origin/main in the container (`tools/setup.sh` against the existing /data, then `tests/run_all.sh`) gave 7 PASS, 0 FAIL, 5 SKIP, the same as the working copy. FAISS configures with `FAISS_OPT_LEVEL=avx2` (target `faiss_avx2`), but an x86 build cannot be tried on ARM. Fixes:
  - `classify_data_src` now handles the SKL/SKX kernel encoding (level only in `mem_lvl_num` + `remote`). Before the fix, remote DRAM samples would have been classified as "other". T10 has the kernel-table cases.
  - `perf_probe.sh` checks that every event is available (G1 if not). T6 plumbing covers it.
  - `git_push.sh` never prompts and autostashes on rebase.
  - The background pusher is pinned to node 1.
  - `setup.sh` warns when DATA_ROOT has < 40 GB free.
  - The runbook gains step 0 (deploy key, disk).
- 2026-12-01: A's changes applied: PEBS tuning on the top 10% by pilot sample count, H4 zero / < 5 counts reported, G2 narrowed, ldlat 30 everywhere with the threshold in manifests, F6 shows L3/local/remote. T10 extended. Suite: 7 PASS, 0 FAIL, 5 SKIP.

- 2026-12-01 ~21:10 MST, server G4 fixes (A-approved):
  - **T7:** `parse_perf.py` probed field sets with `perf script --max-events 1`, which perf 5.15.223 rejects. Now `probe_fields()` reads one line of `perf script` output and stops it. T7 local half adds a perf-5.15-like fake perf (rejects `--max-events`) and requires identical pages from `--perf-data` and `--script-text`. The new check fails on the old code.
  - **T6 / G1, uncore:** `unc_upi_txl_flits.all_data` is not in `perf list` on the c6420 (rx flits and `unc_m_cas_count.rd` are). Pre-approved: E1b group G4 runs with PERF_ALLOW_MISSING=1, the missing event recorded per row (`missing_events`). `perf_events_check.py` now lets PERF_ALLOW_MISSING=1 skip only `unc_*` events; a missing core or PEBS event still stops at G1 (new T6 cases).
- 2026-12-01 21:18 MST, E2 failed at start (exit 1, not a gate): `run_e2.sh` defaulted `trace_run2`/`knn_exact --threads` to `$NPROC` (64 logical CPUs); the binaries pin one thread per node-0 physical core and refuse more ("need 64 physical cores on node 0, have 16"). Fix: default to node 0's physical cores (`node0_cores` in `exp/common.sh`; 16 here). Results are thread-count independent (T3), so no definition or metric changes. T3 now checks E2's default fits node 0. Settings/a2/tests/e1a checkpoints are unaffected; E2 had produced no outputs yet.

## Overnight log (times ET; machine time = ET − 2 h)

A is asleep from Dec 1 ~23:30 ET. Operator decides bugs, small fixes, retries, reruns, clear-cause gates that change no metric, and reordering/dropping lower-priority steps; stops only for Definition/metric changes, data-integrity doubts, or irreversible actions.

- **Dec 1 23:35 ET — time zone correction (A).** A's times are ET; the machine is MST. Converted the deadlines (see Current state) and the timeline (Morning summary). No script or scheduled job uses wall-clock times (checked `exp/`, `tools/`, `tests/`); `~/run_steps.sh`/`~/queue2.sh` run steps back to back. Earlier operator entries in Current state and Log that say "MST" are machine time. Affects: documentation only.
- **Dec 1 23:35 ET — index provenance (A's question).** Finding: `~/indexes/sift_hnsw_M16.index` **was built on this server**, not copied.
  - Evidence: `~/setup.log` step index logged "building index with 1 thread(s)" at 20:25:04 MST and "built index in 601.4 s with 1 thread(s)" (the reuse branch, "index present with matching manifest", did not fire). File mtime 20:35:07 MST, 656,258,362 bytes. The manifest (`results/index/index_manifest_node0.json`) records `build_threads` 1, `build_s` 601.43, `faiss_lib` `install-clean/lib/libfaiss_avx2.a`, `simd_level` AVX2, git `96fc37b`.
  - Its sha256 `4ee4b03d9477efd8d78f7a62e28b6f725ce1917019ea26c7df0d89f640b8690a` equals the committed local manifest `results/index/index_manifest_hnswdev.json` (ARM container, 6 threads, `libfaiss.a`, ARM_NEON, 140.8 s). Same entry point 118295, max level 5 and recall.
  - Why identical: at the pinned FAISS commit `IndexHNSW::add` always calls `hnsw_add_vertices_deterministic` (IndexHNSW.cpp:573; ParlayANN-style prefix-doubling batches, fixed-order reverse-link merge), so the graph does not depend on thread count. SIFT1M components are integers 0–255, so every squared L2 distance is an integer ≤ 128·255² ≈ 8.3·10⁶ < 2²⁴ and is exact in float32 regardless of SIMD summation order (NEON, AVX2 or scalar). Hence identical construction decisions and identical bytes. Expected, not a sign of copying.
  - How it was checked: `setup.sh` only compares the file with its **own** manifest (to skip a rebuild). **T1** checks sha256(index) == its own manifest's `index_sha256` (server manifest, not the local one), recall@10 at ef 64 == manifest exactly (1e-9) and within 0.9675 ± 0.01, plus result-ID identity clean/trace, 1/N threads, perquery/batched. **G0** (`exp/gate_g0.py --index-manifest`) compares recall@10 at every ef with this index's own manifest (exact match). Nothing compared against the committed local manifest; the match was observed by A from the two committed manifests.
  - Action: none (nothing rebuilt or changed). Affects: documentation only.
- **Dec 1 23:35 ET — F12 threshold approved by A** (> 50% of sampled loads from L3). Already implemented that way (`exp/plots.py` `l3_mostly_frac`). Affects: F12 only.
- **Dec 1 23:47–23:58 ET — E3 at ef 64 (v1) superseded; parser bug, throttling and missed G2 target found and fixed; E3 rerun.** E3 v1 finished in 7 min (est. 150) with exit 0; the queue was held before anything used it.
  - **What happened:** (1) `parse_perf` misread perf 5.15.223's output, which prints raw `data_src` hex then decoded text **without** the leading `|OP LOAD|LVL ` (e.g. `11868100242 LFB or LFB hit|SNP None|…|BLK  N/A   68`). It took the hex digits as the weight (latencies ~10¹⁰) and found no data_src, so **every load-latency sample was "other"**: W and all `frac_*` columns in v1 are wrong. H, C_proxy, B, M, C_hw and H4 use only counts and addresses and were not affected by this. (2) The remote-miss main run (N = 100, 100k queries) was **rate-capped by the kernel**: 65.6k samples/s = the lowered `perf_event_max_sample_rate` (65,750), 9,875 THROTTLE events (≈ one per tick), 2 lost chunks. The pilot (N = 200, unthrottled at 54k/s) implies ≈ 10.8 M remote misses/s, so N = 100 needed ≈ 108k/s. M = N × samples is then not an estimate of the miss count. (3) **G2 target not met in either main run:** top-10% boundary 29 (remote-miss; tuner estimated 60) and 25 (load latency; tuner estimated 62.5 from a pilot boundary of **1 sample**). No step checked the main run afterwards, so E3 exited 0. Each run used ≤ 71 s of its 45-min cap, so this is not a G2 stop under A's rule ("only if even the top 10% … cannot reach 50 samples within the cap").
  - **Chosen (operator; no Definition or metric meaning changed):** commit `d3d1cdb`. `parse_perf` takes data_src = first hex token after the address and weight = last number (verified on the real v1 perf.data: all 2,564,810 lines parse, mean latency 570 cycles). `pebs.py tune` adds a period floor so the expected rate ≤ 0.5 × `perf_event_max_sample_rate` (from the pilot's unthrottled event rate) and records perf's THROTTLE/LOST counts; a throttled pilot is redone at 4× the period. New `pebs.py verify` after each remote main run: boundary ≥ 50 and zero throttle/lost, else **one** corrective run with more queries (training set repeated; larger period if throttled) within the cap; still short → G2 (`results/gates/G2.md`). Tests: real perf 5.15.223 lines, rate floor, verify cases, perf_stats (T10). Suite 12/0/0.
  - **Superseded, not deleted:** `$PERF_DIR/e3_superseded_v1/`, `$PERF_DIR/pebs/superseded_v1/*.perf.data`, `results/derived/pebs/superseded_v1/`, `results/csv/superseded/page_metrics_ef64_v1.csv`, checkpoint moved to `results/.checkpoints/superseded/e3.done.v1`. E3 at ef 64 reruns in full (pilots + tuning + verified main runs), restarted 23:58 ET in tmux window `runall5`: `~/run_steps.sh e3 e4 e3_ef16 e3_ef256 plots e1b e4_ef16 e4_ef256 plots_final`.
  - **`e3_b64` dropped:** the rerun computes B directly (`--nvalid`), so the recompute step is unnecessary.
  - **Alternatives considered:** re-parse v1 only (fixes W/frac but leaves throttled, under-target M/C_hw); stop for A (cause is clear and the fix changes no metric, so within overnight authority); raise `perf_event_max_sample_rate` (the kernel lowers it again when interrupts take too long).
  - **Finding for A (RQ2, affects F6/F12 interpretation, not a definition):** re-parsed v1 load-latency samples under `remote`: **LFB 74%**, remote DRAM 20.5%, L3 2.6%, L1 2.5%, L2 0.2% (neighbors 90% LFB; offsets 92% remote DRAM). Most ≥ 30-cycle loads hit a line already in flight (likely FAISS's software prefetch in the neighbor loop). NOTES assumed LFB was a small remainder and L1/L2 ≈ 0 by construction; L1+L2 is ≈ 2.7%. F6 now shows LFB as its own segment; F12's "mostly L3" fraction will be near zero. The served-from Definition is unchanged.
  - **Affects:** E3 ef 64 (all PEBS-derived columns), and everything downstream (E4, F4–F7, F11, F12), none of which had run.
- **Dec 2 00:25 ET — E3 at ef 64 (v2) done and checked; released E4.** 26 min. The new verify step fired once per event, as designed: first attempts reached boundary 41 (remote-miss, N = 216 from the rate floor, 200k queries) and 23 (load latency, N = 22, 200k), both unthrottled; one corrective run each → **boundary 80** (remote-miss, N = 216, 400k queries = 4 training passes, 149 s) and **65** (load latency, N = 22, 600k, 210 s). THROTTLE = LOST = 0 in all three main runs. H4 (main): 0 of 15,924 top-10%-by-H pages with 0 or < 5 remote-miss samples. Served-from under `remote`: LFB 74.1%, remote DRAM 20.6%, L3 2.6%, L1 2.5%, L2 0.2%; under `local`: LFB 75.1%, local DRAM 20.2%, L3 2.6% (remote DRAM 0 under local and local DRAM 0 under remote: consistent). The kernel lowered `perf_event_max_sample_rate` to 77,250 during the pilots; the floor uses the live value. Comment-only commit `251def1` (timestamps) merged as `f8af06a`, suite 12/0/0. Affects: E4 and all later figures use these v2 metrics.
- **Dec 2 00:40 ET — E4 at ef 64 (with B) done: 11 min, 145 runs, recall 0.96746 in every run, 0 failed page moves, local 224.7 ± 0.3 µs, remote 312.6 ± 0.4 µs.** One outlier: `r2_B_5_ef64` (round 2, B at 5%, 22:33:25 machine = 00:33 ET) ran 311.0 µs vs 305.2–305.9 µs in the other four rounds (p50 and p99 shifted equally, so a whole-run slowdown; same 7,962 pages, all verified). Next-largest deviation from any cell median in E4: 1.3 µs. No push or operator command ran at that time (pushes 22:25, 22:27, 22:40 machine time). **Chosen:** keep the data unchanged and flag it; headroom for B at 5% is 6.9 ± 2.9% (mean of 5) or ≈ 8.3% (median / without round 2). **Not done:** rerunning B alone (breaks A's same-session rule for E4); adding rounds 5–9 to the whole ef 64 session (`E4_ROUNDS=10`, ~11 min, existing rounds kept) is cheap but is A's call. Affects: F7 and RQ4 at the 5% budget for B only.
- **Dec 2 01:10 ET — E3 ef 16 done (exit 0).** Both main runs missed the 50-sample boundary on the first attempt (remote-miss 44, load latency 29) and passed after the single corrective run that `run_e3.sh` allows (66, 65); first attempts kept under `$PERF_DIR/e3_ef16/try1/`. Zero throttle/lost events. No decision needed; alternatives (longer pilot) not pursued since the gate passed. Affects: results/derived/pebs/ef16, results/csv/page_metrics_ef16.csv.
- **Dec 2 01:35 ET — E3 ef 256 done (27 min, est. 150) and plots done.** Remote-miss passed on its first attempt (66); load latency needed its one corrective run (25 → 72). Zero throttle/lost. No decision needed. Affects: results/derived/pebs/ef256, page_metrics_ef256.csv, F4–F6 (ef 256), F11, F12.
- **Dec 2 01:50 ET — E1b stopped after 1 min (exit 1); bug fixed, no data affected.** Cause: `perf stat` rejected `unc_m_cas_count.rd` ("event syntax error") in the first G4 run. perf 5.15 on this host has no event by that name; `perf_run.resolve_events` matched names as substrings of `perf list`, so it accepted it via `unc_m_cas_count.rd_reg` and the text "Derived from unc_m_cas_count.rd." (the same check fed `perf_events_check`, so T6/G1 never flagged it). **Chosen:** match events as whole tokens of the listing (`c191192`, merged `c136fbb`, new T6 case); `unc_m_cas_count.rd` is now reported missing and skipped under the pre-approved uncore-only PERF_ALLOW_MISSING=1, recorded per row like `unc_upi_txl_flits.all_data`. G1–G3 events all resolve identically under both rules, so E1a is unaffected. **Alternatives not taken:** substitute the kernel alias `uncore_imc/cas_count_read/` (same IMC event, 0x04/0x03) — likely equivalent but a new event name in the data, so left for A; no figure uses the CAS count (F8's G4 panel uses UPI flits only). E1b resumes (finished run_ids are skipped: 4 runs of round 0 kept). Also in `c191192`: F12's left-panel legend moved to upper right (it covered the top-10% line); cosmetic. Suite rerun from tmux `tests9` before E1b restarts.
- **Dec 2 01:54 ET — suite 12/0/0 and E1b done (9 min, 90/90 runs).** The first suite rerun (tmux `tests9`) showed T6 FAIL only because I launched it without PERF_ALLOW_MISSING=1 (the real-host event check now correctly reports `unc_m_cas_count.rd` missing); rerun with it as the wrapper exports: 12/0/0 (`~/tests10.log`). Restart hiccup: tmux window `runall5` was stuck because three orphaned `sleep 1200` processes (from the 20-min push loops of earlier run_all calls, parents gone) held its `tee` pipe open, so typed commands queued unread; I killed that window (so the queued command can never start a duplicate run) and started `~/run_steps.sh e1b e4_ef16 e4_ef256 plots_final` in window `runall6`. E1b resumed after its 4 finished round-0 runs; values match E1a. Affects: results/csv/e1_counters.csv, F8.
- **Dec 2 02:31 ET — E4 at ef 256 done (30 min, 145 runs, recall 0.99737 throughout, 0 failed moves, no outliers).** No decision needed.
- **Dec 2 02:40 ET — final plots rerun after an F12 fix.** The first `plots_final` (02:33) left F12's talk-style left-panel legend overlapping data (the 24-pt legend is panel-wide; my 01:50 move to upper right was not enough). **Chosen:** y-limit headroom above the lines, short labels ("top 1%", "top 10%"; "to the top nodes" moved to the y label); checked talk PNG and paper PDF by eye (`7e72d3a`, merged `1c9fa8c`), suite 12/0/0 (`~/tests11.log`), then moved the checkpoint to `results/.checkpoints/superseded/plots_final.done.1` and reran `plots_final` (20 PDF + 20 PNG). Cosmetic only; no data or metric touched. Affects: F12 only.
- **Dec 2 08:00–09:05 ET — v2 start (A's morning plan).** 08:01 SIFT M_long run (N 216, 1.6M training queries, 597 s, 30,018,194 samples, 0 throttle/lost); GIST1M downloaded/extracted on node 1 during it. **Rule breach, checked:** at 08:07:30–08:08:06 ET I ran T10 (~36 s Python, not on node 1) during the M_long run. Remote-miss samples per second in that window 50,062 vs 50,320 run mean (−0.5%, ~1.9 se of a 50 s mean); the window is 6% of the run, so ≤ 0.03% on M_long, and a CPU-contention slowdown lowers samples/s, not misses/query. Data kept. (Unrelated: one 1-s dip at 08:09:59, −8.5 sd, no operator activity.) **Lost ~30 min:** the M_long run finished 08:25 but my wait loop used `pgrep -f "run_v2.sh mlong"`, which matched itself; noticed at 08:57. Also killed my own shell once more with `pkill -f` (no effect on runs). v2 tooling merged `b1f4bab` (build_index rebuilt for d = 960); chain `~/chain_v2.sh` in tmux `chain1`: tests → GIST build → SIFT calib → metrics (THIN_TARGET 7,470,657) → E4 v2 (10 rounds, seeds 0,1,2).
- **Dec 2 10:50 ET — raw M_long perf.data name collision (no data lost).** `pebs.py` writes raw data to `$PERF_DIR/pebs/<out basename>.perf.data`, so the Zipf 0.99 M_long run reused SIFT's raw file name; perf renamed SIFT's file to `.old`, which I moved to `~/perfdata/v2/sift/remote_miss_long.perf.data`. SIFT's derived files (pages, nodes, summary) were never touched. `~/move_raw.sh` (tmux `moveraw`) now moves each workload's raw file into `~/perfdata/v2/<W>/` once its summary exists (zipf099, zipf06; GIST added when queued). No code change while steps run.

## Definitions (Section 3 of the project prompt, verbatim)

- **Index arrays:**
  - **Page universe:** `codes` (vector storage, 512 B per SIFT vector), `neighbors` (int32), and `offsets` (size_t, read on every expansion). Rankings and placement lists cover only these three.
  - **Moved but not ranked:** `levels` moves with the `remote` placement but is excluded from rankings. Report its PEBS sample count to confirm it's rarely touched.
- **Page:** a 4 KB virtual page (`sysconf(_SC_PAGESIZE)`) of an index array, identified by `(array, page_index)`, where `page_index = (addr >> 12) - (array_base >> 12)`. Arrays need not be page-aligned; edge pages are fine.
- **Placements.** Process memory (queries, results, visited tables, heaps) always stays on node 0.
  - `local`: index arrays on node 0.
  - `remote`: all pages of all four index arrays moved to node 1.
  - `pages:<file>`: start from `remote`, then move the listed `(array, page_index)` pages back to node 0.
- **Queries:**
  - **Training:** the first 100,000 vectors of `sift_learn.fvecs`. Used for all rankings, traces, and PEBS runs that feed rankings.
  - **Evaluation:** `sift_query.fvecs` (10,000), with `sift_groundtruth.ivecs`. Used for recall and all placement timing.
  - Never mix the two.
- **Reads and attribution to pages:**
  - A **vector read** of node v touches `codes[v*512 : v*512+512]`. Attribute it to the page containing its first byte.
  - A **neighbor-list read** of node v at level L touches the list starting at `neighbors[offsets[v] + cum_nb_neighbors(L)]`. Attribute it to the `neighbors` page containing the list's first entry.
  - It also reads `offsets[v]`: attribute one read to that `offsets` page, with the same batch size as the list read (1).
- **b(r):** batch size of read r. For vector reads, the `counter` value (1 to 4) passed to `evaluator.evaluate` at level 0. At upper levels, 4 for `distances_batch_4` calls and 1 for leftovers. For neighbor-list and offsets reads, 1.
  - **b̄(v):** average b over node v's vector reads.
- **Per-page metrics** (over training queries; R(p) is the set of reads attributed to page p):
  - **Hotness:** H(p) = |R(p)|.
  - **Proxy criticality:** C_proxy(p) = Σ_{r ∈ R(p)} 1/b(r).
  - **Miss count:** M(p) = N × (number of PEBS samples of `mem_load_l3_miss_retired.remote_dram` with data address on p), measured under `remote`. N is the sampling period.
  - **Latency-weighted:** W(p) = N_ℓ × Σ of sampled load latencies (PEBS load-latency sampling) on p, under `remote`.
  - **Overlap-adjusted hardware criticality (headline):** C_hw(p) = N × Σ over remote-miss samples i on p of 1/b̄(node(i)). For `codes` addresses, node(i) = (addr − codes_base) // 512. For `neighbors` and `offsets` addresses, use 1/b = 1.
  - **Served-from profile:** fractions of sampled loads on p served from L1, L2, L3, local DRAM, and remote DRAM, from the PEBS data-source field, under `local` and under `remote`.
- **Global diagnostic counters** (not rankings): A1 = `offcore_requests_outstanding.cycles_with_demand_data_rd`, A2 = `offcore_requests_outstanding.demand_data_rd`, A3 = `offcore_requests.demand_data_rd`. Derived: MLP = A2/A1, latency = A2/A3, AOL = A1/A3, stall fraction = `cycle_activity.stalls_l3_miss` / cycles.
- **Hubs:** the top 1% (and, separately, the top 5%) of nodes by vector-read count. Data-side hubness per node:
  - level-0 in-degree;
  - N₁₀: number of training queries whose *exact* 10 nearest neighbors include the node.
- **Phase:** within one query, steps are numbered in order: upper-level expansions first, then level-0 expansions. Approach = upper-level steps plus the first f% of level-0 expansions; converge = the rest. Compute for f ∈ {10, 20, 30}; A picks the headline value later.
- **Bytes moved (A, 2026-12-02):** B(p) = Σ_{r ∈ R(p)} bytes(r), where bytes(r) = 512 for a vector read (code_size), 4 × (number of neighbor entries in the list read at that level) for a neighbor-list read, and 8 for an offsets read. Computed from the same training traces as H and C_proxy. "Number of neighbor entries" = the list's valid entries before the first −1 (A, 2026-12-02).
- **Headroom fraction recovered** by placement P: (T_remote − T_P) / (T_remote − T_local), where T is mean latency over evaluation queries.

Implementation notes on the definitions:
- The entry-point read (finding 1) is a vector read with b = 1 at step 0, so it counts as approach.
- "First f% of level-0 expansions" = the first ⌊f·n0/100⌋ of the query's n0 level-0 expansions.
- **Load-latency sampling (W and the served-from profile)** uses threshold ldlat = 30 cycles. Loads faster than 30 cycles are never sampled, so **the L1 and L2 fractions are ~0 by construction**. They are not a finding: L1/L2 hits don't matter for tiering. The served-from profile is reported as L3 vs local DRAM vs remote DRAM; LFB and remote-cache hits make up a small "other" remainder. W(p) = N_ℓ × Σ sampled latencies over these ≥ 30-cycle loads.
- **PEBS sampling period N** is tuned so that the top 10% of pages by the pilot's own sample count get ≥ 50 samples each (see G2). It is not tuned on the top 10% by H, because hot pages served from L3 can legitimately get ~0 remote-miss samples (H4). How many top-10%-by-H pages get 0 or < 5 remote-miss samples is a reported result.
- `pages:<file>` lists are byte ranges (R1). Each range is the reference page's byte span, so with matching base % 4096 it selects exactly that `(array, page_index)`.

## Run status (appended by exp/run_all.sh)
- 2026-12-01 20:58:43 run_all: step settings OK in 0 min
- 2026-12-01 20:58:44 run_all: all steps complete
- 2026-12-01 21:00:30 run_all: step a2 OK in 1 min
- 2026-12-01 21:00:31 run_all: all steps complete
- 2026-12-01 21:02:00 run_all: step tests OK in 1 min
- 2026-12-01 21:02:01 run_all: all steps complete
- 2026-12-01 21:11:41 run_all: step e1a OK in 9 min
- 2026-12-01 21:11:42 run_all: all steps complete
- 2026-12-01 21:17:44 run_all: STOPPED at step e2: failure (exit 1) after 0 min. Log: results/logs/e2.log (last lines below). Gate reports: results/gates/.
- 2026-12-01 21:38:46 run_all: step e2 OK in 17 min
- 2026-12-01 21:39:01 run_all: all steps complete
- 2026-12-01 21:47:00 run_all: step e3 OK in 7 min
- 2026-12-01 21:47:11 run_all: all steps complete
- 2026-12-01 22:24:20 run_all: step e3 OK in 26 min
- 2026-12-01 22:24:32 run_all: all steps complete
- 2026-12-01 22:40:01 run_all: step e4 OK in 11 min
- 2026-12-01 22:40:05 run_all: all steps complete
- 2026-12-01 23:05:17 run_all: step e3_ef16 OK in 25 min
- 2026-12-01 23:05:28 run_all: all steps complete
- 2026-12-01 23:33:21 run_all: step e3_ef256 OK in 27 min
- 2026-12-01 23:33:32 run_all: all steps complete
- 2026-12-01 23:35:43 run_all: step plots OK in 2 min
- 2026-12-01 23:35:44 run_all: all steps complete
- 2026-12-01 23:36:52 run_all: STOPPED at step e1b: failure (exit 1) after 1 min. Log: results/logs/e1b.log (last lines below). Gate reports: results/gates/.
- 2026-12-01 23:54:23 run_all: step e1b OK in 9 min
- 2026-12-01 23:54:24 run_all: all steps complete
- 2026-12-02 00:01:20 run_all: step e4_ef16 OK in 6 min
- 2026-12-02 00:01:23 run_all: all steps complete
- 2026-12-02 00:31:27 run_all: step e4_ef256 OK in 30 min
- 2026-12-02 00:31:28 run_all: all steps complete
- 2026-12-02 00:33:41 run_all: step plots_final OK in 2 min
- 2026-12-02 00:33:42 run_all: all steps complete
- 2026-12-02 00:39:55 run_all: step plots_final OK in 2 min
- 2026-12-02 00:39:57 run_all: all steps complete
