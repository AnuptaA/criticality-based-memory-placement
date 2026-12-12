# Design

This document defines what the pipeline measures and how. Operation is described in [RUNBOOK.md](RUNBOOK.md), and outputs in [OUTPUTS.md](OUTPUTS.md).

## Setting

The pipeline does static, profile-guided page placement for a FAISS HNSW index on two-tier memory:
- A remote NUMA node stands in for the slow tier.
- Signals are computed only from **training queries**.
- Pages are placed once per run; nothing migrates during a run.
- Held-out **evaluation queries** are timed.

Evaluation queries are never used for rankings, ef selection, sampling-period tuning, calibration or warm-up.

## Platform and hygiene

- **Hardware and OS:** 2× Xeon Gold 6142 (Skylake-SP), Ubuntu 22.04, Linux 5.15, Sub-NUMA Clustering on (4 NUMA nodes, two per socket).
- **Tiers:** NUMA node 0 (8 physical cores, socket 0) is the fast tier; node 1 (socket 1) is the slow tier. Measured pointer-chase latency: 102.8 ns local, 162.6 ns remote.
- **Pinning:** search runs as a single thread under `numactl --cpunodebind=0 --membind=0`, so all non-index memory is on node 0. Tools run on node 1.
- **Machine state** (`tools/machine_settings.sh`, before each timed step): THP `never`, `kernel.numa_balancing=0`, `kernel.perf_event_paranoid=-1`, `kernel.perf_cpu_time_max_percent=0` (the kernel never lowers the sample-rate limit), `kernel.perf_event_max_sample_rate=100000`, the performance governor.
- **Quiet machine:** timed steps never overlap each other, builds or downloads. The scheduler enforces this (RUNBOOK §4).

## Index

- **Build:** FAISS HNSW at the commit in `tools/FAISS_COMMIT.txt`, built with AVX2 (`libfaiss_avx2.a`), M = 16, efConstruction = 200.
  - Multi-threaded build; the manifest records the thread count, the SHA-256 and recall@10 at ef 16/64/256.
  - A rebuilt index (new SHA-256) invalidates that workload's results.
- **Trace build:** a second, trace-patched FAISS tree is built at the same opt level (`tools/patch_faiss_trace.py`). Its search results equal the clean build's (test T1). The build stamps record the patch script's SHA-256. The script in this repository differs from the one used for the final run only in identifier names, so its hash differs from the one in `results/env/node0/faiss_stamps.txt`.
- **Page universe:** every 4 KB page of the arrays `codes`, `neighbors` and `offsets`. `levels` moves with the index but is not ranked.
- **Page lists:** byte ranges within each array (`array byte_start byte_end page_index_ref`). Each process converts them to its own pages, so page identity survives different allocation offsets (test T11).
- **Placement:** all other process memory (query buffers, result and candidate heaps, visited table) stays on node 0 in every configuration, so differences come from the index alone.
- **Allocation layout:** every binary that loads the index fixes glibc's mmap threshold at 128 KiB at startup. Each index array then gets its own page-aligned mapping (base % 4096 = 16), so no 4 KB page holds bytes of two arrays. Every process logs base % 4096 per array and warns if a ranked array is not at 16.

**Read attribution:**
- A vector read of node v goes to the page holding `codes[v·s]`, with s = 512 B (SIFT) or 3840 B (GIST).
- A neighbor-list read of v at level L goes to the page holding the start of the list, `(offsets[v] + cum_nneighbor[L])·4`.
- The accompanying offsets read goes to the page holding `offsets[v]`.
- The entry-point distance (not counted in FAISS's `ndis`) is traced as a batch-1 vector read. Test T2 checks that traced vector reads = `ndis` + one per query.

## Workloads

Training and evaluation queries are always disjoint sets of query vectors.

| Workload | Training | Evaluation |
|---|---|---|
| SIFT | first 100,000 of `sift_learn` | 10,000 `sift_query` |
| GIST | first 100,000 of `gist_learn` | 1,000 `gist_query` |
| SIFT-Zipf-s, s ∈ {0.6, 0.8, 0.99} | 100,000 requests (train seed) | 10,000 requests (eval seed) |

**Zipf recipe** (`tools/make_zipf.py`, after Aker et al., PVLDB 2026, Sec. 5.1):
- **Groups:** for each of the 10,000 `sift_query` vectors q, 50 members q′ = (1−λ)q + λp, where p is another uniformly random `sift_query` vector and λ ~ U(0, 0.5). The group seed is fixed and shared by all s.
- **Requests:** a request picks a group with probability ∝ 1/rank^s, then a member uniformly. The rank order is a fixed random permutation of groups, the same for all s.
- **Training vs evaluation:** independent request sequences with different seeds over the same groups and popularity. Both can repeat requests, and evaluation requests can coincide with training requests; the manifest records the share.
- **Files:** members are reproducible from `zipf_params.npz` (partner, λ, rank, request group and member). The request sequences are written as `.fvecs`, with the seeds in `manifest.json`.

## Operating points

`scripts/select_ef.py` picks the operating point per workload and target recall:
1. **Choose ef:** the **smallest** efSearch in {8, 10, 12, 16, 20, 24, 32, 40, 48, 64, 80, 96, 128, 160, 192, 256, 320, 384, 512} whose recall@10 on the first 10,000 training queries reaches the target. Ground truth is exact brute-force search (`knn_exact`).
2. **Report:** the evaluation recall at that ef is also recorded. Zipf evaluation ground truth comes from exact search over the evaluation sequence.

Targets:
- **Main:** 0.90 for SIFT, GIST and the three Zipf workloads.
- **Accuracy ablation:** 0.80 and 0.95, SIFT only.

A configuration is a workload at a target recall. Every configuration gets its own trace, PEBS run, calibration, counter runs, signals and page lists.

## Signals (training queries only)

**Inputs:**
- Traces use all 100,000 training queries.
- PEBS samples `mem_load_l3_miss_retired.remote_dram:pp` with the whole index remote, in the search phase only (control FIFO).

Notation:

| Symbol | Meaning |
|---|---|
| R(p) | traced reads attributed to page p |
| b(r) | distance batch size of read r (1 for list and offsets reads) |
| S(p) | PEBS samples on p |
| N | sampling period |
| n | queries in the sampled run |
| a(p) | the array p belongs to |

| Signal | Definition |
|---|---|
| H(p) | \|R(p)\| |
| C_proxy(p) | Σ_{r∈R(p)} 1/b(r) |
| M(p) | N·\|S(p)\|/n |
| C_cal(p) | M(p)·w(a(p)), with w(a) = (T_remote − T_only-a-local) / (remote misses per query on a) |
| C_TOR(p) | M(p)·AOL_rem(a(p)); M(p)·lat_rem(a(p)) if the TOR check is "latency only"; absent if it fails |
| C_core(p) | M(p)·w_core(a(p)), with w_core(a) = (A1[all remote] − A1[only a local]) / (remote misses per query on a), A1 per query from the core counters below |

Ties are broken by global page index, ascending (codes, then neighbors, then offsets, each by page index).

**PEBS tuning** (`scripts/pebs.py`):
1. A pilot run sets N so that the top 10% of pages by the pilot's own sample count each get ≥ 50 samples.
2. If that is impossible within the cap, the run stops (exit code 12, G2).
3. The main run uses 4× the pilot-derived query count, capped at 50 min.
4. The main run is verified: the boundary page has ≥ 50 samples, nothing was throttled, and lost samples (perf ring-buffer overruns, PERF_RECORD_LOST) are at most 0.01% of the recorded samples. Otherwise one corrective rerun is allowed, within the same 50-min cap as the main run.
5. Recording uses a 256 MB ring buffer (`perf record -m 256M`). Before each PEBS step, `perf_event_max_sample_rate` is reset to the setup value (100,000) and the value in effect is logged. If the kernel lowers it during the step, that is recorded in the gate report, together with whether it fell below the planned sample rate.

**Calibration:**
- Eight placements: all remote; only codes, only neighbors or only offsets local; all local; only codes, only neighbors or only offsets remote.
- Each runs on the first 10,000 training queries, in 5 interleaved rounds.
- w(a) uses paired per-round savings. The additivity check compares Σ_a (T_remote − T_only-a-local) with T_remote − T_local.

## Counters (training queries)

**Core groups** (`scripts/perf_run.py`):
- Each group has ≤ 4 programmable events plus the fixed `cycles` and `instructions`, with no multiplexing. Counting covers the search phase only, through the perf control FIFO (`-D -1 --control fifo`, checked by a probe before any counter run).
  - `CORE_A`: `cycle_activity.stalls_l3_miss`, `mem_load_l3_miss_retired.local_dram`, `mem_load_l3_miss_retired.remote_dram`.
  - `CORE_B`: A1 `offcore_requests_outstanding.cycles_with_demand_data_rd`, A2 `offcore_requests_outstanding.demand_data_rd`, A3 `offcore_requests.demand_data_rd`.
- Derived: latency = A2/A3, MLP = A2/A1, AOL = A1/A3, stall share = stalls_l3_miss/cycles.
- Run on all local, all remote, the three "only a remote" and (CORE_B, for C_core) the three "only a local" placements, in 3 interleaved rounds.

**Uncore TOR group** (`scripts/tor.py`):
- Counted on every CHA of socket 0, for demand data reads that missed the LLC.
- **Counter group** (each CHA):

  | Name | Event | Encoding | Notes |
  |---|---|---|---|
  | T1 | `TOR_OCCUPANCY.IA_MISS` | event 0x36, umask 0x21 | counter 0 only; the kernel's CHA constraint places it there |
  | T2 | `COUNTER0_OCCUPANCY` | event 0x1F, thresh 1 | cycles in which counter 0's occupancy is ≥ 1, i.e. at least one such TOR entry |
  | I | `TOR_INSERTS.IA_MISS` | event 0x35, umask 0x21 | |
  | CLK | `CLOCKTICKS` | event 0x00 | first CHA only; uncore clock, to convert latency to ns |

- **TOR filter** (box FILTER1, kernel `config1[63:32]`), shared by every event in a CHA box:
  - opcode DRd 0x202 (`filter_opc_0`);
  - `filter_nm` = `filter_not_nm` = 1;
  - target `filter_rem` = 1 (remote tier) or `filter_loc` = 1 (local tier).
  - Remote: FILTER1 = 0x40431, i.e. `config1` = 0x40431 << 32. Local: 0x40432 << 32.
  - Both together would be 0x40433, which is the perfmon value for `UNC_CHA_TOR_INSERTS.IA_MISS_DRD`.
- **Separate runs:**
  - Because the filter is per box, the remote and local tiers need separate runs. The local filter runs only in the all-local placement.
  - The uncore group is a separate run of the same placement, through the same control FIFO (`perf stat -a -C <first CPU of socket 0>`). `-a` would make core events system-wide, so core and uncore cannot share a run.
- **Derived per tier:**
  - lat = ΣT1/ΣI (uncore cycles; ns via the CHA clock);
  - MLP_tor = ΣT1/ΣT2;
  - AOL_tor = ΣT2/ΣI.
  - In the "only a remote" run, AOL_rem(a) and lat_rem(a) are those remote-filter values.
- **Encodings:** built from the bit positions in `/sys/bus/event_source/devices/uncore_cha_*/format/*` and passed as raw `config`/`config1`, never perf's named aliases. Kernels before a 2024 fix carried wrong SKX/CLX CHA TOR filter encodings in those aliases. `tor.py events` prints the final strings.
- **Sources:**
  - Intel perfmon SKX uncore event list (github.com/intel/perfmon, `SKX/events/`): event and umask codes, the IA_MISS_DRD filter 0x40433.
  - Intel Xeon Scalable uncore performance monitoring guide (336274), CHA chapter: TOR occupancy on counter 0 only, COUNTER0_OCCUPANCY with threshold, FILTER1 layout and opcode DRd = 0x202.
  - `man libpfm_intel_skx_unc_cha`: the `loc`, `rem` and threshold `t` modifiers.
  - Linux `arch/x86/events/intel/uncore_snbep.c` (SKX CHA format and filter mask).

**TOR check (G5).** Once per repetition, a pointer chase with its buffer on node 1, then node 0 (CPU on node 0), checks these counters, counted in the chase's timed loop only:
1. remote-filter inserts ≥ 90% of the chase's L3 misses and local-filter inserts < 5% (mirrored for the local chase);
2. remote-filter ΣT1/ΣI in ns within ±30% of the chase's measured latency.

Then MLP_tor is compared with the core MLP on the SIFT all-remote search. If the checks hold and MLP_tor ≥ 1.5, C_TOR uses AOL_rem; if MLP_tor < 1.5 ("latency only", the outcome in every repetition of the final run), C_TOR uses lat_rem; if a check fails, C_TOR is dropped. The run never stops on this check.

The TOR group runs in every counter run, whatever the outcome, so the per-array lat_rem, MLP_tor and AOL_tor are always reported.

**Units:**
- TOR latency and AOL are in **uncore** (CHA) clock cycles; the conversion to ns uses the measured CHA clock (CLK ÷ elapsed time).
- C_TOR's per-array weights are compared only within one configuration, so the clock domain does not affect rankings.

## Placement and timing (evaluation queries)

**Configurations:**
- Each configuration is placed under the policies H, C_proxy, M, C_cal, C_TOR (when available) and C_core at budgets 1%, 5% and 10% of index pages, plus all-local and all-remote bounds.
- A configuration's policy set is fixed when its first round starts.

Each placement run does the following:
1. Start a fresh process and load the index on node 0.
2. Move every index page to node 1, then move the listed pages back.
3. Verify every page's node; a mismatch stops the run (exit code 13, G3). The expected node is decided per page across all arrays: a page shared by two arrays is expected on node 0 if either array's list covers it.
4. Warm up with 1,000 **training** queries.
5. Time each evaluation query individually on one thread.

**Rounds:**
- 10 rounds (ablation configurations may drop to 6 when running slow; this is logged).
- Each round runs every policy × budget and both bounds in a fresh seeded random order.
- Per round, the mean, median and p99 latency are recorded.

**Derived:**
- headroom(X) = (T_remote − T_X)/(T_remote − T_local);
- slowdown(X) = T_X/T_local − 1;
- the paired per-round difference vs H;
- mean ± standard error across rounds.

The CV of the bounds across rounds is recorded. If it is ≥ 3%, this is noted and the run continues.

## Hub check (diagnostic)

The hub check compares the mean and median layer-0 in-degree (`graph_dump`) of nodes whose vectors start on the top 1% of `codes` pages, ranked by H and by M, with all nodes. It shows whether the hottest (hub) pages are the ones the caches absorb. There are no hub-specific policies.
