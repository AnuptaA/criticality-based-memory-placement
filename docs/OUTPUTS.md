# Outputs

Everything under `results/` and `figures/` is produced by the pipeline (`scripts/run_all.sh`, `scripts/aggregate.py`, `scripts/figures.py`). Bulky raw data stays outside the repository under `$DATA_ROOT`:
- traces: `traces/<config>/`;
- shared prep: `prep/`;
- per campaign: run JSONL, page lists, perf.data and full signals in `campaigns/<id>/<config>/`.

No committed file exceeds 50 MB.

The smoke run (`scripts/run_all.sh --smoke`, RUNBOOK §6) writes the same layout under `results/campaigns/smoke/`, including its own `configs.csv`, `ef/`, `gates/`, `SUMMARY.md` and `figures/`. Those are pipeline checks, not results: they are gitignored and excluded from `results/csv/` aggregation.

## Shared (class A, all campaigns)

| Path | Contents |
|---|---|
| `results/configs.csv` | `workload, role, target, ef, train_recall, eval_recall, config`. Roles: `main`, `ablation_skew`, `ablation_recall`. |
| `results/ef/<config>.json`, `results/ef/<workload>_sweep.csv` | ef scan (ef, recall@10 on 10k training queries), chosen ef, evaluation recall, index SHA-256 |
| `results/index/<workload>_index_manifest.json` (`sift_index_manifest.json` from setup) | index SHA-256, build threads, recall@10 at ef 16/64/256, FAISS library and SIMD level |
| `results/workloads/<zipf>.json` | Zipf manifest: s, seeds, request statistics, share of evaluation requests also in training, file SHA-256s |
| `results/run_log.md` | the run log: step start and end, outcome, warnings, prep pauses, overlaps, G5 outcome, slow runs, round reductions |
| `results/gates/G*.md` | gate reports (G5 is informational: outcome and the C_TOR variant) |
| `results/logs/<campaign>/<step>.log` | full output of each step |
| `results/.checkpoints/` | `shared/<step>.done`, `<campaign>/<step>.done` |
| `results/env/<host>/` | environment record, perf probe, available events |

## Per campaign and configuration: `results/campaigns/<id>/<config>/`

| File | Contents |
|---|---|
| `signals.csv.gz` (+ `signals.manifest.json`) | one row per page of the universe: `array, page_index, n_nodes, H, C_proxy, samples, M, C_cal, C_TOR`. The manifest has the reference base % 4096 per array, the PEBS period and query count, misses per query per array, the calibration (w(a) ± se, additivity) and the C_TOR variant. |
| `pebs_tune.json`, `pebs_summary.json`, `pebs_verify.json`, `pebs_pages.csv.gz` | PEBS pilot attempts and choice; main-run totals, throttling and lost samples; the boundary check; samples per page |
| `calib_runs.csv` | calibration runs: `round, policy` (local, remote, only_<a>, only_<a>_remote), `mean_us, p50_us, p99_us, recall10, pages_on_node0, verify_status, …` |
| `counters.csv` | one row per core-counter run: `run_id` (`<config>_r<round>_<placement>_<group>`), `group, nq, cycles, instructions`, the events, derived `mlp, latency_cycles, aol_cycles, stall_frac, remote_miss_frac`, `perf_mode, setup_frac` |
| `tor.csv` | one row per TOR run: `label, round, filter` (rem/loc), `n_cha, T1, T2, I, lat, mlp, aol, unc_ghz, lat_ns, timed_s, nq` |
| `tor_arrays.json` | AOL_rem, lat_rem and MLP_rem per array; C_TOR variant (`aol`, `lat` or `none`) and reason |
| `place_policies.txt` | the policy lists placed (fixed at round 0) |
| `placement_runs.csv` | one row per placement run: `round, policy, budget_pct, mean_us, p50_us, p99_us, recall10, headroom_frac, pages_on_node0, pages_requested_node0, bytes_requested, pagelist_offset_match, verify_status, placement_seconds, …` |
| `out/*.csv` | the analysis outputs below for this configuration (column `config`) |

`results/campaigns/<id>/G5.json` holds the G5 measurements and outcome.

## Analysis outputs: `results/campaigns/<id>/csv/` (all configurations) and `results/csv/` (aggregated)

| # | File | Contents |
|---|---|---|
| 1 | `configs.csv` | operating points (above) |
| 2 | `chase.csv` | pointer chase: `local_ns, remote_ns, ratio, g5_outcome` |
| 3 | `counters.csv` | per configuration and placement (local, remote, only_<a>_remote): `stall_share`, `stall_cycles_per_query`, `nonstall_cycles_per_query`, `remote_dram_per_query`, `latency_cycles` (A2/A3), `mlp` (A2/A1), `aol_cycles` (A1/A3), `tor_{rem,loc}_{lat,mlp,aol,lat_ns}`. A row `remote/local` gives the ratios; non-stalled cycles should be ≈ 1, and stall cycles can be compared with latency. The TOR columns are present in every configuration, whatever the G5 outcome. In the only_<a>_remote rows, `tor_rem_lat`, `tor_rem_mlp` and `tor_rem_aol` are lat_rem(a), MLP_tor(a) and AOL_tor(a), next to the core `mlp`. |
| 4 | `cost_per_miss.csv` | per array: `w_us_per_miss, w_se, remote_misses_per_query, saving_us, additivity_ratio, aol_rem_cycles, lat_rem_cycles, mlp_rem, c_tor_variant` |
| 5 | `rank_agreement.csv` | per signal pair: `spearman, jaccard_top1, jaccard_top5, jaccard_top10`. When the per-array TOR values exist, it also includes the rank-only `C_TOR_aol` = M × AOL_rem(a). It sits next to the placed C_TOR (latency only: M × lat_rem(a)) and is never placed. |
| 5b | `ranking_noise.csv` | Diagnostic for C_cal and M (no new policy, no new run). Per `signal, budget_pct` (1, 5, 10; k = round(budget × ranked pages), as in `rank_agreement.csv`): `k`; `topk_samples_median`, the median PEBS samples of the top-k pages; `kth_samples`, the samples of the k-th page; `marginal_pages`, the last max(1, round(0.1 k)) pages of the top-k; `marginal_samples_min/median/mean`, their samples; `split_half_jaccard`, the Jaccard overlap of the top-k sets when the signal is recomputed from each half of every page's samples. These are the same binomial halves (seed 0) as `split_half_spearman` in `pebs_validation.csv`. M and C_cal are per-array multiples of the samples, so each half is scaled by the same per-array factor. A low marginal sample count or a low split-half Jaccard means the top-k boundary at that budget is set by sampling noise. For c1's configurations analysed before this diagnostic existed, it was backfilled with `analysis.py noise`. |
| 6 | `misses_per_access.csv` | per array and H bucket (top 0.1%, top 1%, top 10%, rest; within-array rank): `pages, H_per_query, M_per_query, misses_per_access` |
| 7 | `value_per_access.csv` | as 6, plus `value_per_access_us` = misses per access × w(a), and `value_per_access_aol` = × AOL_rem(a) when C_TOR exists |
| 8 | `hub_check.csv` | `set` (all nodes; top 1% codes pages by H; by M), `nodes, indeg_mean, indeg_median` (layer-0 in-degree) |
| 9 | `latency.csv` | per policy × budget (bounds: budget −1): `rounds, mean_us, mean_se_us, median_us, p99_us` |
| 10 | `headroom.csv` | per policy × budget: `headroom, headroom_se, slowdown, slowdown_se, diff_vs_H, diff_vs_H_se` (paired per round), `cv_local, cv_remote, cv_ok` |
| 11 | `captured_share.csv` | `policy, metric` (C_cal, M), `budget_pct` (20 log-spaced points from 0.1% to 10%), `captured` |
| 11 | `headroom_vs_captured.csv` | at 1/5/10%: `captured` C_cal share, measured `headroom`, linear fit `fit_slope, fit_intercept, fit_r2` |
| 12 | `ablation_skew.csv` | headroom and difference vs H per policy and budget across Zipf s ∈ {0, 0.6, 0.8, 0.99} (s = 0 is SIFT) |
| 12 | `ablation_recall.csv` | the same across SIFT recall targets {0.80, 0.90, 0.95} |
| 13 | `pebs_validation.csv` | `period, nq, samples_ranked, sampled_misses_per_query` (N × samples / n), `counted_remote_dram_per_query`, `sampled_over_counted`, throttle and lost counts, `split_half_spearman`, `spearman_brown` |
| 14 | `trace_validation.csv` | `traced_vec_reads` vs `ndis_plus_nq`, `traced_expansions` vs `nhops`. Tests T1 (clean vs traced IDs) and T3 (1 vs N threads) cover the rest. |

**TOR MLP vs core MLP.** MLP_tor = ΣT1/ΣT2 sums occupancy and busy cycles over the CHAs of socket 0. One core's misses are spread over all CHAs, so each CHA rarely holds more than one of them at a time. MLP_tor therefore measures per-CHA overlap, not the core's overlap. It comes out far below the core MLP (A2/A1): ~1.2 vs ~5.0 for the SIFT all-remote search. The gap is reported as an output: compare `tor_rem_mlp` with `mlp` in `counters.csv`, and `search_all_remote.mlp` with `core_mlp` in `G5.json`. Below 1.5 it gives G5's "latency only" outcome, and C_TOR then weights M by lat_rem(a).

In `results/csv/` each table is aggregated over campaigns:
- `<name>.csv` has, per key, the mean of every numeric column, plus `_se` (across campaigns), `_sd`, `_min`, `_max` and `campaigns`.
- `<name>_by_campaign.csv` has every campaign's rows.
- `ranking_stability.csv` has, per configuration and signal, the Spearman of the page ranking between each pair of campaigns.

`results/SUMMARY.md` has one paragraph per output above with the key numbers. It is rewritten after each workload's analysis.

## Pooled-PEBS follow-up: `results/campaigns/pooled/sift_r90/`

A separate follow-up on SIFT main (`scripts/pooled.py`). It has no `csv/` directory, and `scripts/aggregate.py` skips it, so it is not part of `results/csv/`. It uses no new PEBS runs: the signals are pooled from the c1–c4 `sift_r90` PEBS samples.
- `M_pool(p) = Σ_c samples_c(p) / Σ_c (n_c / N_c)`. This sums each page's samples over the campaigns and divides by the total number of sampled queries. Each campaign's queries are counted in units of its period N_c (c1 400, c2–c4 ~218), so M_pool is in misses per query. Its ranking is the same as that of the summed samples.
- `C_cal_pool = M_pool × w̄(a)`, where w̄ is the c1–c4 mean of w(a).
- The page universe and H are c4's. All four campaigns must have the same universe and H.

| File | Contents |
|---|---|
| `signals.csv.gz`, `signals.manifest.json` | per page: `H, C_proxy`, pooled `samples`, `M, C_cal` (c4's own), `M_pool, C_cal_pool`. The manifest has the periods, nq, per-campaign and mean w(a), and Spearman of H against each signal. |
| `place_policies.txt`, `placement_runs.csv` | the placement step (`scripts/steps.sh place`, campaign `pooled`). It uses the campaigns' protocol: interleaved rounds (20, in two batches; see below) of H, M, C_cal (c4's lists, byte-identical) and M_pool, C_cal_pool at 1/5/10%, plus the local and remote bounds. |
| `out/latency.csv`, `out/headroom.csv` | the same columns as outputs 9 and 10, over every round in `placement_runs.csv`. `diff_vs_H ± diff_vs_H_se` is paired within rounds against H (c4's H list). |
| `out/{latency,headroom}_batch1.csv`, `out/{latency,headroom}_batch2.csv` | the same, for each batch alone (`pooled.py report --rounds LO-HI --tag T`). Batch 1 is rounds 0–9 (round seeds 3000–3009, as in the campaigns). Batch 2 is rounds 10–19 (`PLACE_ROUNDS=20`; the step skips rounds already done, seeds 3010–3019). `out/headroom.csv` combines all 20 rounds and keeps every run. |
| `out/ranking_noise_pooled.csv` | per pooled signal and budget: `k`; `split_half_jaccard`, the top-k Jaccard between the signal rebuilt from c1+c2 and from c3+c4 (a split by campaign, not the binomial halves of output 5b); `kth_samples` and `marginal_samples_min/median`, the pooled samples at the top-k boundary; `jaccard_vs_ref`, the overlap with c4's own M or C_cal top-k; `jaccard_vs_H`. |

## Core-counter metric follow-up: `results/campaigns/core/`

A separate follow-up (`scripts/core.py`). Like `pooled/`, it has no `csv/` directory, and `scripts/aggregate.py` skips it. It reuses each campaign's PEBS samples and calibration. The only new counter runs are CORE_B (A1–A3) on the three "only a local" calibration placements, once per configuration: 3 rounds on the 10k training queries, `scripts/steps.sh counters` with `CAMPAIGN=core/counters CNT_ITEMS="only_codes only_neighbors only_offsets" CNT_GROUPS=CORE_B CNT_TOR=0`.
- A1 is per query (count / nq), averaged over rounds. misses(a) is the PEBS remote misses per query on array a, from the campaign's calibration manifest.
- **Primary:** `w_core(a) = (A1[all remote] − A1[only a local]) / misses(a)`, in core cycles per miss. Only-a-local is from `core/counters`; all-remote is the campaign's own.
- **Check:** `w_core'(a) = (A1[only a remote] − A1[all local]) / misses(a)`, all from the campaign.
- `AOL_core(a) = ΣA1/ΣA3` in the only-a-remote runs (diagnostic).
- `additivity = Σ_a (A1[all remote] − A1[only a local]) / (A1[all remote] − A1[all local])`.
- `C_core(p) = M(p) × w_core(a(p))`, from **each campaign's own** M and w_core (primary, full precision). Each campaign's batch places that campaign's own H and C_cal lists (checked byte-identical) next to its C_core lists, so every comparison is paired within one campaign's signals.

| Path | Contents |
|---|---|
| `counters/<config>/counters.csv` | the new CORE_B only-a-local runs (same columns as the campaigns' `counters.csv`) |
| `counters/<config>/out/w_core.csv` | per campaign and array: `w_core`, `w_core_se` (from the round SEs), `w_core_check`, `aol_core`, `w_us` and `w_cycles` (timing w(a), converted with that campaign's core cycles per µs from its counter runs), `lat_rem_uncore_cycles` and `lat_rem_ns` (TOR, `tor_arrays.json`), `additivity`, and the A1-per-query inputs |
| `<campaign>/<config>/signals.csv.gz`, `signals.manifest.json` | the campaign's per-page `H, C_proxy, samples, M, C_cal` plus `C_core`. The manifest adds `w_core_cycles_per_miss` and `signals_campaign` |
| `<campaign>/<config>/place_policies.txt`, `placement_runs.csv` | the placement step (campaign `core/<campaign>`, the campaigns' protocol and gates): 10 interleaved rounds (round seeds 3000–3009) of H, C_cal and C_core at 1/5/10%, plus the local and remote bounds |
| `<campaign>/<config>/out/latency.csv`, `out/headroom.csv` | as in outputs 9 and 10; `diff_vs_H` is paired within rounds |
| `<campaign>/<config>/out/rank_agreement.csv` | Spearman over all pages: C_core vs C_cal, M and H; C_cal vs H and M |
| `<campaign>/<config>/out/budget_split.csv` | pages per array in the top-k of C_core, C_cal and H at 1/5/10% |
| `pooled_headroom.csv` (main: c1–c4), `pooled_headroom_ablations.csv` (SIFT ablations: c1–c3) | per configuration, policy and budget: `source` `core` (these batches; C_core, C_cal, and `C_core-C_cal`, the C_core minus C_cal headroom paired within round, in the `diff_vs_H` columns) or `main` (the main aggregate's C_cal rows from `results/csv/headroom_by_campaign.csv`, same campaigns). The estimator is the one in `results/report_numbers.md` section 10: the mean over campaigns of each campaign's paired difference vs H. SE = max(across-campaign SE, sqrt(Σ se_c²)/n). `sig_2se` = \|difference\| > 2 SE |

## Figures: `figures/<topic>/<name>.{pdf,png}`

All figures come from the CSVs above (`scripts/figures.py`; `--aggregate` uses `results/csv/`).

| Figure | Shows |
|---|---|
| `placement/headroom_<config>`, `placement/headroom_all` | headroom vs budget per policy, ± standard error |
| `value/value_per_access` (+ `_aol`) | value per access by array and H bucket: SIFT, GIST, SIFT-Zipf 0.99 |
| `value/misses_per_access_<config>` | misses per access by array and H bucket |
| `ranking/rank_agreement_<config>` | Spearman matrix of the signals |
| `captured/captured_share_<config>` | share of total C_cal captured vs budget |
| `captured/headroom_vs_captured` | headroom vs captured C_cal share, with fit and R² |
| `counters/counters` | all-local vs all-remote stall share, latency, MLP, AOL |
| `ablation/ablation_skew`, `ablation/ablation_recall` | difference vs H across Zipf s and recall targets |
| `setup/chase` | pointer-chase latency |

Policy colors are fixed in this order: H blue, C_proxy orange, M aqua, C_cal yellow, C_TOR pink. Bounds and references are gray.

## Key-number summary: `results/report_numbers.md`

`scripts/report_numbers.py` compiles it from existing outputs only: the `results/csv/*_by_campaign.csv` tables, the per-campaign `signals.csv.gz`, the trace manifests, the Zipf workload parameters, the FAISS build stamps and `results/campaigns/pooled/`. It uses SIFT main and GIST main from c1–c4 and the other configurations from c1–c3, and each section names its source. Captured-share fits for H (section 11) and the per-query data-read figures (section 7) are computed there and are not stored elsewhere.
