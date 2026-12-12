# Hotness vs. Criticality: Data Placement for HNSW

Code and data for the paper "Hotness vs. Criticality: Data Placement for HNSW".

When an HNSW index does not fit in fast memory, some of its pages must sit in a slower tier. The usual choice is to keep the most frequently accessed (hottest) pages fast. This repository measures whether that is the right choice for a FAISS HNSW index on two-tier memory, using a remote NUMA node as the slow tier. Pages are ranked from training queries by six metrics: access counts (H), batch-weighted accesses (C_proxy), sampled remote cache misses (M), and misses weighted by a cost per miss from timing (C_cal), from uncore TOR counters (C_TOR) or from core counters (C_core). Each ranking is placed once at fast-memory budgets of 1%, 5% and 10% of index pages, and the latency of held-out evaluation queries shows how much of the gap between all-remote and all-local placement each ranking closes.

## Key results

All numbers are from the final run in `results/final` (four repetitions of SIFT1M and GIST1M at recall 0.90, three of each ablation); each is taken or derived from [results/final/report_numbers.md](results/final/report_numbers.md).

**Hot pages are not the pages that miss.** On SIFT the 1% hottest pages and the 1% of pages with the most remote misses barely overlap (Jaccard 0.043): the hottest pages are mostly served from the caches. On GIST, remote misses per access on the vector array rise from 2.2 on the hottest 0.1% of pages to 10.9 on pages outside the hottest 10%, about 4.9×.

![Misses and time saved per access by hotness bucket](figures/png/rq1_per_access.png)

PDF: [figures/rq1_per_access.pdf](figures/rq1_per_access.pdf)

**A miss does not cost the same everywhere.** A remote miss on the offsets array costs 2.34× as much as one on the vector array on SIFT and 1.96× on GIST, because the vector reads overlap (core memory-level parallelism 5.0 on SIFT and 3.4 on GIST under all-remote placement). The uncore TOR counters see much less overlap (MLP_TOR 1.21 on SIFT and 1.56 on GIST), so C_TOR falls back to weighting misses by remote latency.

![Cost per remote miss by array](figures/png/rq1_cost_per_miss.png)

PDF: [figures/rq1_cost_per_miss.pdf](figures/rq1_cost_per_miss.pdf)

**Placement.**
- On SIFT, C_cal closes about 1% more of the gap than hotness at a 1% budget and 0.5% less at 10%; C_core behaves the same. M and C_TOR, which count misses without their cost, close 0.7–1.9% less than hotness.
- On GIST, every miss-based metric closes about 5% more of the gap than hotness at a 5% budget and 8% more at 10% (about 40% vs 32% for hotness). C_proxy closes 2–4% less of the gap than hotness.
- C_core and C_cal differ by at most 0.5% of the gap on SIFT and GIST.
- The share of total C_cal that a placement captures predicts the gap it closes (R² = 0.986 over all policies, budgets and configurations; 0.807 for the captured share of H).

![Gap closed vs. hotness](figures/png/rq3_placement.png)

PDF: [figures/rq3_placement.pdf](figures/rq3_placement.pdf)

![Where the budget goes](figures/png/rq3_budget_mix.png)

PDF: [figures/rq3_budget_mix.pdf](figures/rq3_budget_mix.pdf)

**Ablations.** With strongly skewed queries (SIFT-Zipf, s = 0.99), C_cal and C_core close about 2–2.7% more of the gap than hotness at every budget. With higher recall targets the advantage at a 1% budget shrinks: C_cal's lead over hotness falls from 1.4% at recall 0.80 to 0.6% at 0.95.

![Ablations: query skew and recall target](figures/png/rq4_ablations.png)

PDF: [figures/rq4_ablations.pdf](figures/rq4_ablations.pdf)

## Platform

- 2× Intel Xeon Gold 6142 (Skylake-SP), Ubuntu 22.04, Linux 5.15, Sub-NUMA Clustering on.
- Fast tier: NUMA node 0 (8 physical cores, socket 0). Slow tier: NUMA node 1 (socket 1). Pointer-chase latency 102.8 ns local, 162.6 ns remote.
- Searches run on a single thread under `numactl --cpunodebind=0 --membind=0`; all non-index memory stays on node 0. Measurement tools run on node 1.
- `tools/machine_settings.sh` sets and verifies, before every timed step:
  - transparent huge pages `never`;
  - `kernel.numa_balancing=0`;
  - `kernel.perf_event_paranoid=-1`;
  - `kernel.perf_cpu_time_max_percent=0`;
  - `kernel.perf_event_max_sample_rate=100000`;
  - the `performance` CPU frequency governor.

## Layout

| Path | Contents |
|---|---|
| `src/` | C++ programs: index build, timed search with page placement (`hnsw_run`), access tracing (`trace_access`, patched FAISS), exact kNN, graph dump, pointer chase (`chase.c`) |
| `scripts/` | the pipeline: driver and steps (`run_all.sh`, `scheduler.py`, `steps.sh`), workloads and ef selection, PEBS, counters, signals, page lists, analysis, aggregation, number report |
| `tools/` | setup, FAISS build and trace patch, Zipf workload generator, machine settings, local container |
| `analysis/` | `key_numbers.py`, `check_rep.py` (per-repetition sanity check) and the paper figure scripts (`analysis/figures/`) |
| `tests/` | test suite (`tests/run_all.sh`) |
| `docs/` | [DESIGN.md](docs/DESIGN.md) (definitions), [RUNBOOK.md](docs/RUNBOOK.md) (how to run), [OUTPUTS.md](docs/OUTPUTS.md) (every output file) |
| `results/` | outputs of the final run (`results/final`) and the shared preparation outputs |
| `figures/` | the five paper figures (PDF); `figures/png/` has a PNG of each for this README |

## Requirements

**To rerun the measurements:**
- A two-socket Intel Xeon server with uncore CHA counters (Skylake-SP or similar), at least two NUMA nodes, Ubuntu 22.04 and `perf` for the running kernel.
- Root (sudo) for the machine settings.
- About 60 GB of disk for datasets, indexes and sampling data.
- `tools/setup.sh` installs everything else: build tools, OpenBLAS, libnuma, numactl, FAISS at the commit in `tools/FAISS_COMMIT.txt`, and the Python packages in `requirements.txt`.

**To regenerate tables and figures from the included data:** Python 3.10+ with the packages in `requirements.txt` (`python3 -m pip install -r requirements.txt`).

## Reproducing the measurements

```
git clone <repo-url> repo && cd repo
tools/setup.sh                                     # ~35 min: packages, FAISS, programs, SIFT1M, GIST1M, index, machine settings
tests/run_all.sh                                   # ~10 min, must show 0 failed
scripts/run_all.sh --smoke                         # ~17 min: every step on SIFT at tiny sizes (pipeline check, not results)
scripts/run_all.sh --campaign rep1 --scope all     # ~5.7 h: one repetition of all seven configurations
scripts/run_all.sh --campaign rep2 --scope all
scripts/run_all.sh --campaign rep3 --scope all
scripts/run_all.sh --campaign rep4 --scope main    # ~3.3 h: SIFT and GIST at recall 0.90 only
```

Each command resumes from checkpoints if interrupted. A step that fails a check stops the run with a documented exit code; [docs/RUNBOOK.md](docs/RUNBOOK.md) lists them. Then aggregate and rebuild the tables and figures as below.

## Regenerating tables and figures from the included data

`results/final` holds every per-repetition output needed, so no measurement is required:

```
python3 scripts/aggregate.py          # results/final/csv/: per-repetition rows, means, spread, ranking stability
python3 scripts/report_numbers.py     # results/final/report_numbers.md
python3 analysis/key_numbers.py       # results/final/key_numbers.md
analysis/figures/export.sh            # figures/*.pdf
```

`export.sh` uses the local `python3` if it has the packages and otherwise the `hnswdev` container (`tools/dev_container.sh`). Each figure script recomputes its numbers from `results/final` and stops if any differs from `report_numbers.md`.

| Paper figure | File | Script | Numbers in `report_numbers.md` |
|---|---|---|---|
| RQ1, per access | `figures/rq1_per_access.pdf` | `analysis/figures/rq1_per_access.py` | sections 7, 8 |
| RQ1, cost per miss | `figures/rq1_cost_per_miss.pdf` | `analysis/figures/rq1_cost_per_miss.py` | sections 4, 5 |
| RQ3, placement | `figures/rq3_placement.pdf` | `analysis/figures/rq3_placement.py` | section 10 |
| RQ3, budget mix | `figures/rq3_budget_mix.pdf` | `analysis/figures/rq3_budget_mix.py` | section 1 (page counts) |
| RQ4, ablations | `figures/rq4_ablations.pdf` | `analysis/figures/rq4_ablations.py` | section 10 |

The counter tables come from `report_numbers.md` sections 3 (core counters), 4 (TOR counters) and 5 (calibration and w_core).
