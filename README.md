# Hotness vs. criticality for HNSW page placement on tiered memory

Do FAISS HNSW index pages that are visited most often ("hot") also matter most for latency when a remote NUMA node stands in for a slow memory tier? Or does hardware-measured criticality (caching, memory-level parallelism) rank them differently?

- **Start here:** [NOTES.md](NOTES.md) has the current state, server runbook, decision gates, definitions, and FAISS source findings.
- **Outputs:** [results/README.md](results/README.md) documents every CSV.
- **Layout:** `src/` C++ (hnsw_run, trace_run2, placement, perf control), `tools/` (setup, FAISS build, trace patch v2, hubness), `exp/` (experiment drivers, analysis, plots), `tests/` (T0–T11, `tests/run_all.sh`).

Quick start on a fresh Ubuntu 22.04 machine:

```
FAISS_OPT_LEVEL=avx2 tools/setup.sh     # FAISS builds, SIFT1M, index, binaries
tests/run_all.sh                        # T0–T11
exp/run_all.sh --dry-run && exp/run_all.sh
```

Local development on macOS: `tools/dev_container.sh 'tools/setup.sh && tests/run_all.sh'` (Colima/Docker, Ubuntu 22.04 container; NUMA and perf tests SKIP with their plumbing halves checked).
