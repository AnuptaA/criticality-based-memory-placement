# Hotness vs. criticality for HNSW page placement on tiered memory

This project measures which pages of a FAISS HNSW index should go in fast memory when the rest sits in slow memory. A remote NUMA node stands in for the slow tier. Pages are ranked from training queries by several signals: access counts (hotness), batch-weighted accesses, sampled remote cache misses, and miss counts weighted by a calibrated or hardware-measured cost per miss. A page list is placed once per fixed fast-memory budget, and the latency of held-out evaluation queries shows how much of the local-vs-remote gap each ranking recovers.

Full documentation: [docs/DESIGN.md](docs/DESIGN.md) (definitions), [docs/RUNBOOK.md](docs/RUNBOOK.md) (how to run), [docs/OUTPUTS.md](docs/OUTPUTS.md) (what is produced).

## Requirements

- Two-socket Intel Xeon (Skylake-SP; uncore CHA counters), Ubuntu 22.04, Linux 5.15, perf for that kernel, root or `perf_event_paranoid=-1`.
- ~60 GB disk for data, indexes and sampling data.
- FAISS at the commit in `tools/FAISS_COMMIT.txt`, built by `tools/setup.sh`.
- A local ARM or x86 Ubuntu 22.04 container runs every test that does not need NUMA or a PMU (`tools/dev_container.sh`).

## Quick start

```
tools/setup.sh                                   # packages, FAISS, programs, SIFT1M, GIST1M, SIFT index
tests/run_all.sh                                 # unit and integration tests
scripts/run_all.sh --dry-run --start 15:00           # planned schedule
scripts/run_all.sh --smoke                           # pipeline check: SIFT, every step, tiny sizes (~17 min; not results)
scripts/run_all.sh --campaign c1 --scope all         # one full campaign (resumable)
```

## Layout

| Path | Contents |
|---|---|
| `src/` | C++ tools: index build, timed search with page placement (`hnsw_run`), access tracing (`trace_access`, patched FAISS), exact kNN, graph dump |
| `src/chase.c` | pointer-chase latency probe |
| `scripts/` | scheduler and steps (`run_all.sh`, `scheduler.py`, `steps.sh`), workloads and ef selection, PEBS, counters, signals, page lists, analysis, figures |
| `tools/` | setup, FAISS build and trace patch, Zipf workload generator, machine settings, push helper |
| `tests/` | test suite (`tests/run_all.sh`) |
| `docs/` | design, runbook, outputs |
| `results/`, `figures/` | outputs of the pipeline only (see docs/OUTPUTS.md) |

## Reproducing all results

Run setup, the tests and one or more campaigns as in the quick start (details and gates in docs/RUNBOOK.md). Then run `python3 scripts/aggregate.py` and `python3 scripts/figures.py`. Every figure is rebuilt from the CSVs in `results/`.
