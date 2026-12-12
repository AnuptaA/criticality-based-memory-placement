# Outputs

Everything under `results/` and `figures/` is produced by the pipeline (`scripts/run_all.sh`), `scripts/aggregate.py`, `scripts/report_numbers.py`, `analysis/key_numbers.py` and `analysis/figures/export.sh`. Definitions are in [DESIGN.md](DESIGN.md).

The repository includes the outputs of the final run: four repetitions (`rep1`–`rep4`) of SIFT and GIST at recall 0.90, and three (`rep1`–`rep3`) of the five ablation configurations. Bulky raw data (traces, run JSONL, page lists, `perf.data`, full-precision signals) stays outside the repository under `$DATA_ROOT`:
- shared preparation: `prep/<config>/`, `prep/graph_<workload>/`;
- traces: `traces/<config>/`;
- per repetition: `final/<config>/rep<k>/` and `final/reps/rep<k>/`.

No committed file exceeds 50 MB.

## Layout

| Path | Contents |
|---|---|
| `results/configs.csv` | `workload, role, target, ef, train_recall, eval_recall, config`. Roles: `main`, `ablation_skew`, `ablation_recall`. |
| `results/ef/<config>.json`, `results/ef/<workload>_sweep.csv` | ef scan (ef, recall@10 on 10k training queries), chosen ef, evaluation recall, index SHA-256 |
| `results/index/<workload>_index_manifest.json` | index SHA-256, build threads, recall@10 at ef 16/64/256, FAISS library and SIMD level |
| `results/workloads/<zipf>.json` | Zipf manifest: s, seeds, request statistics, share of evaluation requests also in training, file SHA-256s |
| `results/gates/` | check reports written during the run (e.g. `G2_<config>.md`, the PEBS main-run check) |
| `results/env/node0/` | environment record of the measurement node: CPU and NUMA layout, kernel settings, perf version and available events, FAISS commit and build stamps |
| `results/final/<config>/rep<k>/` | one repetition's outputs for one configuration (below) |
| `results/final/reps/rep<k>/` | one repetition across configurations: `G5.json`, `csv/` (analysis tables), `SUMMARY.md`, `figures/` (diagnostic figures); a new run also writes its `run_log.md` here |
| `results/final/csv/` | the analysis tables aggregated over repetitions (below) |
| `results/final/report_numbers.md` | every number used in the paper, by section, with its source |
| `results/final/key_numbers.md` | the headline numbers in one place |
| `figures/` | the five paper figures (PDF), and `figures/png/` with a 200 dpi PNG of each (shown in the README) |

A smoke run (`scripts/run_all.sh --smoke`) writes the same layout under `results/campaigns/smoke/`. It is a pipeline check, not a result: it is gitignored and never aggregated. During a run the scheduler also writes `results/.checkpoints/` and `results/logs/<campaign>/<step>.log` (gitignored).

## Per configuration and repetition: `results/final/<config>/rep<k>/`

| File | Contents |
|---|---|
| `signals.csv.gz` (+ `signals.manifest.json`) | one row per page of the universe: `array, page_index, n_nodes, H, C_proxy, samples, M, C_cal, C_TOR, C_core`. The manifest has the reference base % 4096 per array, the PEBS period and query count, misses per query per array, the calibration (w(a) ± se, additivity), w_core and the C_TOR variant. |
| `pebs_tune.json`, `pebs_summary.json`, `pebs_verify.json`, `pebs_pages.csv.gz` | PEBS pilot attempts and choice; main-run totals, throttling and lost samples; the boundary check; samples per page |
| `calib_runs.csv` | calibration runs: `round, policy` (local, remote, only_<a>, only_<a>_remote), `mean_us, p50_us, p99_us, recall10, pages_on_node0, verify_status, …` |
| `counters.csv` | one row per core-counter run: `run_id` (`<config>_r<round>_<placement>_<group>`), `group, nq, threads, cycles, instructions`, the events, derived `mlp, latency_cycles, aol_cycles, stall_frac, remote_miss_frac`, `perf_mode, setup_frac` |
| `tor.csv` | one row per TOR run: `label, round, filter` (rem/loc), `n_cha, T1, T2, I, lat, mlp, aol, unc_ghz, lat_ns, timed_s, nq` |
| `tor_arrays.json` | AOL_rem, lat_rem and MLP_rem per array; C_TOR variant (`aol`, `lat` or `none`) and reason |
| `w_core.csv` | per array: `w_core`, `w_core_se`, `w_core_check`, `aol_core`, the timing `w_us` and `w_cycles`, `lat_rem_uncore_cycles`, `additivity`, and the A1-per-query inputs |
| `place_policies.txt` | the policies placed (fixed at round 0) |
| `placement_runs.csv` | one row per placement run: `round, policy, budget_pct, mean_us, p50_us, p99_us, recall10, headroom_frac, pages_on_node0, pages_requested_node0, bytes_requested, pagelist_offset_match, verify_status, placement_seconds, …` |
| `out/*.csv` | the analysis tables below for this configuration (column `config`) |

`results/final/reps/rep<k>/G5.json` holds the pointer-chase and TOR check measurements and outcome.

## Analysis tables: `results/final/reps/rep<k>/csv/` and `results/final/csv/`

| File | Contents |
|---|---|
| `configs.csv` | operating points (above) |
| `chase.csv` | pointer chase: `local_ns, remote_ns, ratio, g5_outcome` |
| `counters.csv` | per configuration and placement (local, remote, only_<a>_remote): `stall_share`, `stall_cycles_per_query`, `nonstall_cycles_per_query`, `remote_dram_per_query`, `latency_cycles` (A2/A3), `mlp` (A2/A1), `aol_cycles` (A1/A3), `tor_{rem,loc}_{lat,mlp,aol,lat_ns}`. A row `remote/local` gives the ratios. In the only_<a>_remote rows, `tor_rem_lat`, `tor_rem_mlp` and `tor_rem_aol` are lat_rem(a), MLP_tor(a) and AOL_tor(a). |
| `cost_per_miss.csv` | per array: `w_us_per_miss, w_se, remote_misses_per_query, saving_us, additivity_ratio, aol_rem_cycles, lat_rem_cycles, mlp_rem, c_tor_variant` |
| `w_core.csv` | per configuration and array: the `w_core.csv` columns above |
| `rank_agreement.csv` | per signal pair: `spearman, jaccard_top1, jaccard_top5, jaccard_top10`. It also includes the rank-only `C_TOR_aol` = M × AOL_rem(a), which is never placed. |
| `ranking_noise.csv` | per `signal, budget_pct` for M and C_cal: `k`; `topk_samples_median`; `kth_samples`; `marginal_samples_min/median/mean` (the last max(1, round(0.1 k)) pages of the top-k); `split_half_jaccard`, the top-k overlap when the signal is recomputed from each binomial half of every page's samples (seed 0). A low marginal sample count or split-half Jaccard means the top-k boundary at that budget is set by sampling noise. |
| `misses_per_access.csv` | per array and H bucket (top 0.1%, top 1%, top 10%, rest; within-array rank): `pages, H_per_query, M_per_query, misses_per_access` |
| `value_per_access.csv` | as above, plus `value_per_access_us` = misses per access × w(a), and `value_per_access_aol` = × AOL_rem(a) |
| `hub_check.csv` | `set` (all nodes; top 1% codes pages by H; by M), `nodes, indeg_mean, indeg_median` (layer-0 in-degree) |
| `latency.csv` | per policy × budget (bounds: budget −1): `rounds, mean_us, mean_se_us, median_us, p99_us` |
| `headroom.csv` | per policy × budget: `headroom, headroom_se, slowdown, slowdown_se, diff_vs_H, diff_vs_H_se` (paired per round), `cv_local, cv_remote, cv_ok` |
| `captured_share.csv` | `policy, metric` (C_cal, M), `budget_pct` (20 log-spaced points from 0.1% to 10%), `captured` |
| `headroom_vs_captured.csv` | at 1/5/10%: `captured` C_cal share, measured `headroom`, linear fit `fit_slope, fit_intercept, fit_r2` |
| `ablation_skew.csv` | headroom and difference vs H per policy and budget across Zipf s ∈ {0, 0.6, 0.8, 0.99} (s = 0 is SIFT) |
| `ablation_recall.csv` | the same across SIFT recall targets {0.80, 0.90, 0.95} |
| `pebs_validation.csv` | `period, nq, samples_ranked, sampled_misses_per_query` (N × samples / n), `counted_remote_dram_per_query`, `sampled_over_counted`, throttle and lost counts, `split_half_spearman`, `spearman_brown` |
| `trace_validation.csv` | `traced_vec_reads` vs `ndis_plus_nq`, `traced_expansions` vs `nhops` |

In `results/final/csv/` each table is aggregated over repetitions (`scripts/aggregate.py`):
- `<name>.csv` has, per key, the mean of every numeric column, plus `_se` (across repetitions), `_sd`, `_min`, `_max` and `campaigns` (the number of repetitions).
- `<name>_by_campaign.csv` has every repetition's rows; the `campaign` column is the repetition.
- `ranking_stability.csv` has, per configuration and signal, the Spearman of the page ranking between each pair of repetitions.

**TOR MLP vs core MLP.** MLP_tor = ΣT1/ΣT2 sums occupancy and busy cycles over the CHAs of socket 0. One core's misses are spread over all CHAs, so each CHA rarely holds more than one of them at a time: MLP_tor measures per-CHA overlap, not the core's. It comes out far below the core MLP (A2/A1). Below 1.5 the pointer-chase check gives the "latency only" outcome, and C_TOR then weights M by lat_rem(a).

## Figures

The five paper figures in `figures/` (and their PNGs in `figures/png/`) are built by `analysis/figures/export.sh` from `results/final` only (scripts `analysis/figures/rq*.py`; they stop if a number they compute differs from `report_numbers.md`). The per-repetition diagnostic figures in `results/final/reps/rep<k>/figures/` come from `scripts/figures.py`.

## Number reports

`scripts/report_numbers.py` writes `results/final/report_numbers.md` from existing outputs only: `results/final/csv/*_by_campaign.csv` and each repetition's `signals.csv.gz` and manifests. Three items use raw data under `$DATA_ROOT` when it is present (FAISS build stamps, traces, Zipf parameters); without it those sections say so and the rest is unchanged. Each section names its source. `analysis/key_numbers.py` writes `results/final/key_numbers.md`, the headline numbers, from the same data.
