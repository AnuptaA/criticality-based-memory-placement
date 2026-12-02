# results/

Derived, committed outputs. Raw artifacts (perf.data, traces, run JSONL) stay outside the repo under `$DATA_ROOT` (`~` on the server): `~/traces`, `~/perfdata`, `~/runs`. Every file below is under 50 MB.

Every run's JSON line carries a `manifest` with these fields:
- `git_commit, binary, faiss_build, index_sha256, query_set, nq, ef, threads, placement, pagelist_sha256, hostname, timestamp`
- R2 additions: `faiss_lib, faiss_lib_sha256, faiss_opt_level, simd_level, simd_dispatched, simd_dd, simd_compiled_mask`
- `search_mode`, plus `base_mod_page` (base % 4096 per array), `cpus`, and `ldlat_threshold` (load-latency threshold in cycles of an enclosing PEBS run: 30, or null).

Units: latencies in µs, counters in raw event counts, cycles in core cycles.

## csv/

| File | Produced by | Regenerate | Columns |
|---|---|---|---|
| `chase.csv` | `exp/legacy_to_csv.py` | `python3 exp/legacy_to_csv.py` | `mem_node` (0 = local, 1 = remote), `latency_ns` (pointer-chase load latency), `mlp` (A2/A1), `aol_cycles` (A1/A3), `stall_frac` (stalls_l3_miss / cycles). From the old c6420 node. |
| `legacy_baseline.csv` | `exp/legacy_to_csv.py` | same | `placement, ef, repeat, latency_us, qps, recall10`. Old c6420 baseline: all process memory bound with numactl, `libfaiss.a`. Information only (G0). |
| `a2_baseline.csv` | `exp/run_a2.sh` → `exp/collect_runs.py a2` | `exp/run_all.sh --only a2` | `run_id, round, placement, ef, repeat, mean_us, p50_us, p99_us, qps, recall10, nq, search_mode, simd_level, faiss_lib, pages_on_node0, pages_failed, pages_requested_node0, bytes_requested, pagelist_offset_match, verify_status, placement_seconds, timestamp, run_file` |
| `g0_comparison.csv` | `exp/gate_g0.py` | `exp/run_all.sh --only a2` | `placement, ef, old_mean_us, new_mean_us, new_over_old` (information only) |
| `e1_counters.csv` | `exp/run_e1.sh a/b` → `exp/perf_stat.sh` → `exp/perf_run.py` (one row per perf-stat run) | `exp/run_all.sh --only e1a` / `--only e1b` | `run_id, placement, ef, threads, group, repeat, nq, search_mode, queries, perf_mode` (fifo/amortized/subtracted), `setup_frac` (load-only cycles / counted cycles; 0 for fifo), `setup_flag` (amortized and > 2%), `mean_us, timed_s, missing_events, simd_level, faiss_lib, timestamp, cycles, instructions`, one column per counted event (`offcore_requests_outstanding.*`, `cycle_activity.stalls_l3_miss`, `mem_load_l3_miss_retired.*`, `mem_load_retired.*`, `dtlb_load_misses.*`, `unc_upi_*`, `unc_m_cas_count.rd`), derived `mlp` (A2/A1), `latency_cycles` (A2/A3), `aol_cycles` (A1/A3), `stall_frac`, `remote_miss_frac` (remote / (local + remote) DRAM misses). Subtracted mode adds `raw_*` and `load_*`. A group's derived columns are NaN when its events are absent (e.g. MLP comes only from G1 rows). |
| `page_metrics_ef<ef>.csv` (+ `.manifest.json`) | `exp/page_metrics.py` (trace-only from E2; full with PEBS from E3 at ef 64) | `exp/run_all.sh --only e3` | One row per page of codes/neighbors/offsets (the full universe, zero-read pages included). Section 7 columns: `array, page_index, n_nodes` (nodes whose attributed read lands on the page), `H, C_proxy, M, W, C_hw, samples_remote_miss, samples_ldlat, frac_l1, frac_l2, frac_l3, frac_local_dram, frac_remote_dram` (load-latency samples under remote), `approach_share_f10/f20/f30, contains_hub_top1, contains_hub_top5, indegree_max, n10_max`. Appended: `frac_lfb, frac_remote_cache, frac_other, samples_ldlat_local, frac_*_local` (under local), `H_vec, H_nbr, H_off`. The manifest has `query_set=learn`, `ref_base_mod_page`, `ref_bytes`, `universe`, sampling periods, `ldlat_threshold` (30), `h4` (top-10%-by-H pages with zero / < 5 remote-miss samples, with fractions; a result, not a gate), and `levels_samples_*` (PEBS samples on the unranked `levels` array). `frac_l1`/`frac_l2` are ~0 by construction (ldlat = 30 cycles); report L3 vs local DRAM vs remote DRAM. |
| `e4_placement.csv` | `exp/run_e4.sh` → `exp/collect_runs.py e4` | `exp/run_all.sh --only e4` | Section 7 columns `round, policy, budget_pct, seed, ef, repeat, mean_us, p50_us, p99_us, recall10, pages_on_node0, pages_failed, headroom_frac`, then `T_local_round, T_remote_round` (bounds from the same round), `pages_requested_node0` (pages derived from the byte ranges in this process), `bytes_requested, pagelist_offset_match, nq, search_mode, simd_level, faiss_lib, verify_status, placement_seconds, timestamp, run_file`. `policy` ∈ {local, remote, random, H, C_proxy, M, W, C_hw}. |
| `phase_hist_ef<ef>.csv` | `exp/e2_summarize.py` | `exp/run_all.sh --only e2` | `f, phase` (approach/converge), `batch` (1–4), `count` (vector reads) |
| `trace_summary_ef<ef>.csv` | `exp/e2_summarize.py` | same | per-query means (`mean_upper_steps, mean_l0_steps, mean_vec_reads, mean_vec_reads_upper, mean_nbr_reads`), `vec_share_b1..b4`, `top{1,5,10,25}pct_nodes_share` |

## derived/

| File | Produced by | Contents |
|---|---|---|
| `nodes_ef<ef>.npz` | `exp/e2_summarize.py` | per node (1M entries): `vec_reads, vec_batch` (n×4), `nbr0, nbrU, entry, vec_app_f10/20/30, indegree0, n10` |
| `hubness.npz` (+ manifest) | `tools/hubness.py` | `indegree0` (level-0 in-degree), `n10` (training queries whose exact top-10 contains the node), `nq` |
| `pebs/*.pages.csv` | `exp/parse_perf.py` via `exp/pebs.py record` | `array, page_index, samples, lat_sum` (sum of PEBS weights in cycles), `l1, lfb, l2, l3, local_dram, remote_dram, remote_cache, other` (sample counts by data source) |
| `pebs/*.nodes.csv.gz` | same | `node, page_index, samples, lat_sum` (codes samples; a 512 B vector may straddle two pages) |
| `pebs/*.summary.json` | same | totals, pid filter, mapped fraction, per-array counts (including `levels`), period, nq, throttling flag |
| `pebs/tune.json` | `exp/pebs.py tune` | criterion (top 10% of pages by the pilot's own sample count, ≥ 50 samples, 45 min cap), `ldlat_threshold`; per event the pilot attempts (period, nq, status ok / sparse_pilot / unreachable, boundary-page samples, time per query), the chosen `main` period and nq; `h4_pilot` for remote_miss |
| `pebs/e3_summary.json` | `exp/pebs.py summarize` | `ldlat_threshold`, periods, `h4_main` (top-10%-by-H pages with zero / < 5 remote-miss samples in the main run), overall L3 / local DRAM / remote DRAM fractions under remote and local, and the tune record |

## Other

- `index/index_manifest_<host>.json`: the index's sha256, recall@10 at ef 16/64/256, build parameters, and FAISS library and SIMD level.
- `env/<host>/`: environment record (`uname`, `perf --version`, `lscpu`, `numactl --hardware`, `perf list`, kernel settings, gcc, FAISS stamps, index sha256, `perf_probe.json`, `perf_events.json` (per-group chosen/missing counter events, PEBS events open or not)).
- `gates/`: decision-gate reports (`G0_info.md` is informational; `G*.md` means the run stopped there).
- `logs/<step>.log`: timestamped logs of `exp/run_all.sh` steps. `.checkpoints/<step>.done`: completed steps.
- Older text results (`chase_*.txt`, `hnsw_all_*.txt`, `*_hotness_vs_proxy.txt`) are kept as is.

## Trace outputs (outside the repo: `~/traces/ef<ef>/`, from `src/trace_run2.cpp`)

| File | Contents |
|---|---|
| `vec_batch.npy` | n×4 uint32: vector reads by batch size 1–4 (including the entry-point read) |
| `entry.npy` | entry-point reads per node |
| `nbr0.npy`, `nbrU.npy` | level-0 and upper-level neighbor-list reads (= expansions) per node |
| `vec_app_f*.npy`, `vec_conv_f*.npy`, `nbr0_app_f*.npy`, `nbr0_conv_f*.npy` | phase split per f |
| `upper_lists.csv` | `node, level, count` (upper-level list reads, for page attribution) |
| `phase_hist.csv`, `per_query.csv.gz`, `offsets.npy`, `layout.json` | phase histogram, per-query summary, offsets, layout |
| `manifest.json` | includes `stats`: traced totals and FAISS `hnsw_stats` (`ndis, nhops, n1, n2`) for T2 |
