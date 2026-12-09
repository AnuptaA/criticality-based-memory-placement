# Numbers for the write-up (final run)

Compiled by `analysis/paper_numbers.py` from results/final only; no new measurements. Repetitions are full repeats of the campaign: SIFT r90 and GIST r90 rep1-rep4 (n = 4), the other five configurations rep1-rep3 (n = 3). Unless stated otherwise: mean over repetitions, ± SE = standard error across repetitions (SD / sqrt(n)), SD = standard deviation across repetitions. r90 = recall target 0.90.

## a. Floor and ceiling

Ceiling = all index pages local, floor = all remote; mean evaluation latency per query (µs; each repetition's 10-round mean). Slowdown = floor / ceiling per repetition. L3-miss stall share of the added cycles = (stall cycles remote - stall cycles local) / (cycles remote - cycles local) per query, with stall cycles = cycle_activity.stalls_l3_miss (core counter runs, 3 rounds per repetition, first 10k training queries).

| Index | Ceiling, all local (µs) | Floor, all remote (µs) | Slowdown (floor / ceiling) | L3-miss stall share of added cycles |
|---|---|---|---|---|
| SIFT main | 127.7 ± 0.0 | 175.8 ± 0.1 | 1.376 ± 0.001 | 96.4 ± 0.1 % |
| GIST main | 2146.6 ± 0.3 | 3058.9 ± 0.4 | 1.425 ± 0.000 | 88.0 ± 0.1 % |

## b. Pointer chase (G5)

One run per repetition (n = 4): local 102.8 ± 0.3 ns, remote 162.6 ± 0.2 ns, remote / local 1.582 ± 0.005. G5 outcome in every repetition: latency_only.

## c. Chosen efSearch

Smallest efSearch whose recall@10 on the training queries reaches the target (selected once, in rep1's preparation, on the index every repetition uses); recall@10 on the training and evaluation queries. The last column is efSearch as recorded in each repetition's signals manifest.

| Configuration | Target | efSearch | Training recall@10 | Evaluation recall@10 | efSearch per repetition |
|---|---|---|---|---|---|
| SIFT main (recall 0.90) | 0.90 | 32 | 0.9019 | 0.9108 | 32 / 32 / 32 / 32 |
| GIST main (recall 0.90) | 0.90 | 256 | 0.9128 | 0.9173 | 256 / 256 / 256 / 256 |
| SIFT recall 0.80 | 0.80 | 20 | 0.8326 | 0.8457 | 20 / 20 / 20 |
| SIFT recall 0.95 | 0.95 | 64 | 0.9632 | 0.9675 | 64 / 64 / 64 |
| SIFT-Zipf s=0.6 | 0.90 | 64 | 0.9150 | 0.9185 | 64 / 64 / 64 |
| SIFT-Zipf s=0.8 | 0.90 | 64 | 0.9186 | 0.9183 | 64 / 64 / 64 |
| SIFT-Zipf s=0.99 | 0.90 | 64 | 0.9177 | 0.9190 | 64 / 64 / 64 |

## d. Gap closed

Gap closed (headroom) = (T_floor - T_policy) / (T_floor - T_ceiling) per round, in %. For H: mean ± SE. For the other metrics: difference from H in percentage points, paired within rounds, mean ± SE with SE = the larger of the across-repetition SE and the pooled within-round SE (sqrt(sum of per-repetition SE²) / n), as in report_numbers.md. * = |difference| > 2 SE.

**Gap closed by H (%)**

| Configuration | Repetitions | 1% | 5% | 10% |
|---|---|---|---|---|
| SIFT main (recall 0.90) | rep1-rep4 | 2.68 ± 0.12 | 10.45 ± 0.16 | 18.95 ± 0.10 |
| GIST main (recall 0.90) | rep1-rep4 | 6.80 ± 0.08 | 20.67 ± 0.05 | 31.72 ± 0.07 |
| SIFT recall 0.80 | rep1-rep3 | 2.26 ± 0.16 | 10.72 ± 0.14 | 18.71 ± 0.06 |
| SIFT recall 0.95 | rep1-rep3 | 3.44 ± 0.26 | 11.28 ± 0.13 | 19.05 ± 0.04 |
| SIFT-Zipf s=0.6 | rep1-rep3 | 3.21 ± 0.28 | 11.01 ± 0.09 | 19.71 ± 0.23 |
| SIFT-Zipf s=0.8 | rep1-rep3 | 2.73 ± 0.08 | 10.81 ± 0.30 | 19.70 ± 0.04 |
| SIFT-Zipf s=0.99 | rep1-rep3 | 1.73 ± 0.05 | 10.26 ± 0.12 | 19.96 ± 0.14 |

**Difference from H (percentage points) and the metric's own gap closed (%)**

| Configuration | Metric | 1% vs H | 5% vs H | 10% vs H | 1% gap | 5% gap | 10% gap |
|---|---|---|---|---|---|---|---|
| SIFT main (recall 0.90) | C_proxy | +0.40 ± 0.24 | -0.31 ± 0.30 | -1.35 ± 0.28 * | 3.07 | 10.13 | 17.60 |
| SIFT main (recall 0.90) | M | -0.81 ± 0.35 * | -1.05 ± 0.28 * | -1.85 ± 0.18 * | 1.87 | 9.40 | 17.10 |
| SIFT main (recall 0.90) | C_cal | +0.94 ± 0.28 * | +0.62 ± 0.29 * | -0.49 ± 0.19 * | 3.62 | 11.07 | 18.46 |
| SIFT main (recall 0.90) | C_core | +0.94 ± 0.24 * | +0.14 ± 0.37 | -0.42 ± 0.18 * | 3.61 | 10.59 | 18.53 |
| SIFT main (recall 0.90) | C_TOR | -0.68 ± 0.25 * | -1.50 ± 0.14 * | -1.83 ± 0.10 * | 1.99 | 8.95 | 17.13 |
| GIST main (recall 0.90) | C_proxy | -1.87 ± 0.11 * | -4.35 ± 0.07 * | -4.06 ± 0.06 * | 4.93 | 16.32 | 27.67 |
| GIST main (recall 0.90) | M | +1.15 ± 0.07 * | +5.19 ± 0.06 * | +8.34 ± 0.06 * | 7.96 | 25.86 | 40.06 |
| GIST main (recall 0.90) | C_cal | +1.41 ± 0.07 * | +5.29 ± 0.05 * | +8.26 ± 0.06 * | 8.22 | 25.96 | 39.99 |
| GIST main (recall 0.90) | C_core | +1.26 ± 0.14 * | +5.00 ± 0.20 * | +7.92 ± 0.35 * | 8.07 | 25.67 | 39.64 |
| GIST main (recall 0.90) | C_TOR | +1.06 ± 0.06 * | +5.12 ± 0.07 * | +8.23 ± 0.06 * | 7.87 | 25.79 | 39.95 |
| SIFT recall 0.80 | C_proxy | +1.13 ± 0.15 * | -0.54 ± 0.13 * | -0.90 ± 0.11 * | 3.39 | 10.18 | 17.81 |
| SIFT recall 0.80 | M | +0.04 ± 0.16 | -1.36 ± 0.12 * | -1.21 ± 0.10 * | 2.29 | 9.36 | 17.50 |
| SIFT recall 0.80 | C_cal | +1.43 ± 0.16 * | +0.25 ± 0.14 | +0.02 ± 0.12 | 3.68 | 10.97 | 18.74 |
| SIFT recall 0.80 | C_core | +1.24 ± 0.12 * | -0.07 ± 0.14 | -0.11 ± 0.10 | 3.49 | 10.65 | 18.60 |
| SIFT recall 0.80 | C_TOR | -0.11 ± 0.12 | -1.58 ± 0.17 * | -1.61 ± 0.10 * | 2.14 | 9.14 | 17.11 |
| SIFT recall 0.95 | C_proxy | +0.22 ± 0.30 | -0.78 ± 0.33 * | -0.74 ± 0.11 * | 3.66 | 10.50 | 18.30 |
| SIFT recall 0.95 | M | -1.13 ± 0.27 * | -1.71 ± 0.19 * | -1.55 ± 0.10 * | 2.30 | 9.57 | 17.50 |
| SIFT recall 0.95 | C_cal | +0.61 ± 0.23 * | -0.08 ± 0.08 | -0.40 ± 0.12 * | 4.05 | 11.20 | 18.65 |
| SIFT recall 0.95 | C_core | +0.60 ± 0.22 * | -0.23 ± 0.09 * | -0.20 ± 0.12 | 4.04 | 11.05 | 18.85 |
| SIFT recall 0.95 | C_TOR | -1.22 ± 0.20 * | -1.93 ± 0.09 * | -1.85 ± 0.14 * | 2.22 | 9.36 | 17.20 |
| SIFT-Zipf s=0.6 | C_proxy | +0.55 ± 0.08 * | -0.05 ± 0.25 | -1.03 ± 0.29 * | 3.75 | 10.96 | 18.67 |
| SIFT-Zipf s=0.6 | M | -0.99 ± 0.17 * | -1.39 ± 0.32 * | -1.70 ± 0.13 * | 2.22 | 9.62 | 18.00 |
| SIFT-Zipf s=0.6 | C_cal | +0.68 ± 0.10 * | +0.24 ± 0.25 | +0.07 ± 0.10 | 3.89 | 11.25 | 19.78 |
| SIFT-Zipf s=0.6 | C_core | +0.53 ± 0.27 | +0.50 ± 0.14 * | -0.09 ± 0.16 | 3.74 | 11.51 | 19.62 |
| SIFT-Zipf s=0.6 | C_TOR | -0.90 ± 0.09 * | -1.28 ± 0.29 * | -1.68 ± 0.10 * | 2.31 | 9.73 | 18.03 |
| SIFT-Zipf s=0.8 | C_proxy | +0.93 ± 0.08 * | -0.18 ± 0.30 | -0.81 ± 0.09 * | 3.66 | 10.63 | 18.89 |
| SIFT-Zipf s=0.8 | M | -0.55 ± 0.08 * | -0.82 ± 0.27 * | -1.03 ± 0.11 * | 2.18 | 9.99 | 18.67 |
| SIFT-Zipf s=0.8 | C_cal | +0.81 ± 0.16 * | +0.72 ± 0.24 * | +0.24 ± 0.22 | 3.55 | 11.53 | 19.94 |
| SIFT-Zipf s=0.8 | C_core | +0.76 ± 0.12 * | +0.81 ± 0.13 * | +0.56 ± 0.10 * | 3.49 | 11.62 | 20.26 |
| SIFT-Zipf s=0.8 | C_TOR | -0.46 ± 0.16 * | -1.02 ± 0.32 * | -1.02 ± 0.10 * | 2.27 | 9.79 | 18.68 |
| SIFT-Zipf s=0.99 | C_proxy | +1.83 ± 0.13 * | -0.09 ± 0.16 | -1.08 ± 0.18 * | 3.55 | 10.18 | 18.88 |
| SIFT-Zipf s=0.99 | M | +0.66 ± 0.15 * | +0.82 ± 0.13 * | +0.31 ± 0.15 * | 2.39 | 11.09 | 20.27 |
| SIFT-Zipf s=0.99 | C_cal | +2.06 ± 0.23 * | +2.49 ± 0.13 * | +2.09 ± 0.11 * | 3.79 | 12.76 | 22.04 |
| SIFT-Zipf s=0.99 | C_core | +2.37 ± 0.13 * | +2.66 ± 0.10 * | +1.88 ± 0.13 * | 4.10 | 12.92 | 21.83 |
| SIFT-Zipf s=0.99 | C_TOR | +1.03 ± 0.13 * | +0.37 ± 0.28 | +0.06 ± 0.33 | 2.76 | 10.63 | 20.02 |

## e. Rank agreement with H

Spearman correlation of the page ranking over all ranked pages (codes, neighbors, offsets together), and Jaccard similarity of the top-1% page sets, each metric against H, per repetition.

| Configuration | Metric | Spearman with H | Top-1% Jaccard with H | n |
|---|---|---|---|---|
| SIFT main (recall 0.90) | C_proxy | 0.8542 ± 0.0000 | 0.475 ± 0.000 | 4 |
| SIFT main (recall 0.90) | M | 0.9503 ± 0.0008 | 0.043 ± 0.004 | 4 |
| SIFT main (recall 0.90) | C_cal | 0.9575 ± 0.0005 | 0.318 ± 0.001 | 4 |
| SIFT main (recall 0.90) | C_core | 0.9575 ± 0.0006 | 0.318 ± 0.001 | 4 |
| SIFT main (recall 0.90) | C_TOR | 0.9483 ± 0.0008 | 0.031 ± 0.003 | 4 |
| GIST main (recall 0.90) | C_proxy | 0.9866 ± 0.0000 | 0.403 ± 0.000 | 4 |
| GIST main (recall 0.90) | M | 0.6724 ± 0.0008 | 0.318 ± 0.001 | 4 |
| GIST main (recall 0.90) | C_cal | 0.6895 ± 0.0035 | 0.431 ± 0.006 | 4 |
| GIST main (recall 0.90) | C_core | 0.6582 ± 0.0239 | 0.386 ± 0.032 | 4 |
| GIST main (recall 0.90) | C_TOR | 0.6691 ± 0.0008 | 0.313 ± 0.001 | 4 |
| SIFT recall 0.80 | C_proxy | 0.8636 ± 0.0000 | 0.371 ± 0.000 | 3 |
| SIFT recall 0.80 | M | 0.9442 ± 0.0005 | 0.031 ± 0.002 | 3 |
| SIFT recall 0.80 | C_cal | 0.9532 ± 0.0007 | 0.201 ± 0.003 | 3 |
| SIFT recall 0.80 | C_core | 0.9532 ± 0.0004 | 0.202 ± 0.003 | 3 |
| SIFT recall 0.80 | C_TOR | 0.9419 ± 0.0005 | 0.024 ± 0.000 | 3 |
| SIFT recall 0.95 | C_proxy | 0.8279 ± 0.0000 | 0.674 ± 0.000 | 3 |
| SIFT recall 0.95 | M | 0.9574 ± 0.0002 | 0.059 ± 0.002 | 3 |
| SIFT recall 0.95 | C_cal | 0.9625 ± 0.0002 | 0.533 ± 0.001 | 3 |
| SIFT recall 0.95 | C_core | 0.9624 ± 0.0002 | 0.534 ± 0.001 | 3 |
| SIFT recall 0.95 | C_TOR | 0.9559 ± 0.0002 | 0.040 ± 0.001 | 3 |
| SIFT-Zipf s=0.6 | C_proxy | 0.8470 ± 0.0000 | 0.582 ± 0.000 | 3 |
| SIFT-Zipf s=0.6 | M | 0.9638 ± 0.0002 | 0.035 ± 0.002 | 3 |
| SIFT-Zipf s=0.6 | C_cal | 0.9706 ± 0.0001 | 0.463 ± 0.002 | 3 |
| SIFT-Zipf s=0.6 | C_core | 0.9706 ± 0.0001 | 0.464 ± 0.002 | 3 |
| SIFT-Zipf s=0.6 | C_TOR | 0.9621 ± 0.0002 | 0.028 ± 0.002 | 3 |
| SIFT-Zipf s=0.8 | C_proxy | 0.8559 ± 0.0000 | 0.369 ± 0.000 | 3 |
| SIFT-Zipf s=0.8 | M | 0.9571 ± 0.0001 | 0.045 ± 0.003 | 3 |
| SIFT-Zipf s=0.8 | C_cal | 0.9654 ± 0.0002 | 0.285 ± 0.001 | 3 |
| SIFT-Zipf s=0.8 | C_core | 0.9653 ± 0.0003 | 0.285 ± 0.001 | 3 |
| SIFT-Zipf s=0.8 | C_TOR | 0.9553 ± 0.0001 | 0.036 ± 0.003 | 3 |
| SIFT-Zipf s=0.99 | C_proxy | 0.8775 ± 0.0000 | 0.186 ± 0.000 | 3 |
| SIFT-Zipf s=0.99 | M | 0.9400 ± 0.0003 | 0.021 ± 0.001 | 3 |
| SIFT-Zipf s=0.99 | C_cal | 0.9501 ± 0.0009 | 0.073 ± 0.001 | 3 |
| SIFT-Zipf s=0.99 | C_core | 0.9501 ± 0.0004 | 0.072 ± 0.002 | 3 |
| SIFT-Zipf s=0.99 | C_TOR | 0.9380 ± 0.0003 | 0.017 ± 0.001 | 3 |

## f. Counters, whole index local vs remote

Core counters (3 rounds per repetition, first 10k training queries): stall share = cycle_activity.stalls_l3_miss / cycles; with A1 = offcore_requests_outstanding.cycles_with_demand_data_rd, A2 = offcore_requests_outstanding.demand_data_rd, A3 = offcore_requests.demand_data_rd: latency = A2 / A3 (core cycles a demand data read is outstanding), MLP = A2 / A1, AOL = A1 / A3 (core cycles). Uncore (TOR, CHAs of socket 0) under the all-remote placement: remote TOR latency (ns) and MLP_TOR (occupancy summed over CHAs, so it counts per-CHA overlap).

| Index | Placement | Stall share | Latency (core cycles) | MLP (core) | AOL (core cycles) | TOR latency, remote (ns) | MLP_TOR, remote |
|---|---|---|---|---|---|---|---|
| SIFT main | all local | 0.5476 ± 0.0001 | 213.1 ± 0.0 | 4.607 ± 0.002 | 46.25 ± 0.02 |  |  |
| SIFT main | all remote | 0.6596 ± 0.0002 | 345.2 ± 0.0 | 5.008 ± 0.002 | 68.93 ± 0.03 | 154.14 ± 0.01 | 1.2083 ± 0.0001 |
| GIST main | all local | 0.5257 ± 0.0003 | 186.7 ± 0.7 | 3.122 ± 0.005 | 59.80 ± 0.32 |  |  |
| GIST main | all remote | 0.6302 ± 0.0004 | 303.8 ± 0.3 | 3.410 ± 0.003 | 89.10 ± 0.15 | 160.79 ± 0.00 | 1.5605 ± 0.0002 |

## g. Core AOL with one array remote (SIFT r90)

Core counters on the placements where only array a is remote and the other two are local (3 rounds per repetition). AOL = A1 / A3 in core cycles, with latency (A2 / A3) and MLP (A2 / A1). Next to the timing cost per miss w(a) (ns and core cycles) and w_core(a). The all-local and all-remote rows are for reference.

| Array remote | AOL (core cycles) | Latency (core cycles) | MLP (core) | w(a) (ns/miss) | w(a) (core cycles/miss) | w_core(a) (core cycles/miss) |
|---|---|---|---|---|---|---|
| codes | 66.74 ± 0.01 | 342.1 ± 0.0 | 5.126 ± 0.001 | 20.2 ± 0.1 | 58.5 ± 0.3 | 59.2 ± 0.4 |
| neighbors | 47.10 ± 0.01 | 214.3 ± 0.0 | 4.550 ± 0.001 | 36.5 ± 1.0 | 105.7 ± 3.0 | 103.7 ± 1.0 |
| offsets | 46.60 ± 0.04 | 213.5 ± 0.1 | 4.581 ± 0.002 | 47.2 ± 1.3 | 136.6 ± 3.9 | 129.8 ± 1.6 |
| (all local) | 46.25 ± 0.02 | 213.1 ± 0.0 | 4.607 ± 0.002 |  |  |  |
| (all remote) | 68.93 ± 0.03 | 345.2 ± 0.0 | 5.008 ± 0.002 |  |  |  |

Order by core AOL: codes > neighbors > offsets. Order by w: offsets > neighbors > codes.

## h. Additivity

Sum of the three single-array savings / the whole-index saving. Timing: savings T_floor - T_only_a_local over T_floor - T_ceiling (calibration placements, 5 rounds). Core cycles: the same with A1 per query in place of T (CORE_B on the same placements, 3 rounds).

| Configuration | Repetitions | Additivity, w (timing) | Additivity, w_core (core cycles) |
|---|---|---|---|
| SIFT main (recall 0.90) | rep1-rep4 | 1.032 ± 0.002 | 1.037 ± 0.002 |
| GIST main (recall 0.90) | rep1-rep4 | 1.013 ± 0.002 | 0.998 ± 0.017 |
| SIFT recall 0.80 | rep1-rep3 | 1.011 ± 0.006 | 1.029 ± 0.003 |
| SIFT recall 0.95 | rep1-rep3 | 1.041 ± 0.003 | 1.043 ± 0.004 |
| SIFT-Zipf s=0.6 | rep1-rep3 | 1.038 ± 0.002 | 1.040 ± 0.001 |
| SIFT-Zipf s=0.8 | rep1-rep3 | 1.046 ± 0.004 | 1.045 ± 0.002 |
| SIFT-Zipf s=0.99 | rep1-rep3 | 1.052 ± 0.007 | 1.054 ± 0.007 |

## i. Per-access facts

Pages of each array grouped by H rank within the array: top 0.1%, next 0.1-1%, next 1-10%, rest. Misses per access = remote misses per query (PEBS, M summed over the group) / traced reads per query (H summed over the group). Value per access = misses per access x w(a), in ns (each repetition's own w(a)).

**Misses per access**

| Index | Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|---|
| SIFT main | codes | 0.037 ± 0.000 | 0.957 ± 0.004 | 2.749 ± 0.013 | 3.177 ± 0.015 |
| SIFT main | neighbors | 0.047 ± 0.002 | 0.752 ± 0.007 | 1.586 ± 0.007 | 1.795 ± 0.004 |
| SIFT main | offsets | 0.018 ± 0.001 | 0.178 ± 0.002 | 0.827 ± 0.007 | 1.139 ± 0.004 |
| GIST main | codes | 2.203 ± 0.020 | 4.607 ± 0.033 | 5.689 ± 0.031 | 10.889 ± 0.057 |
| GIST main | neighbors | 0.485 ± 0.005 | 1.723 ± 0.007 | 1.817 ± 0.003 | 1.787 ± 0.003 |
| GIST main | offsets | 0.122 ± 0.014 | 0.861 ± 0.004 | 1.186 ± 0.003 | 1.210 ± 0.003 |

**Value per access (ns)**

| Index | Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|---|
| SIFT main | codes | 0.75 ± 0.00 | 19.36 ± 0.05 | 55.62 ± 0.06 | 64.28 ± 0.05 |
| SIFT main | neighbors | 1.72 ± 0.04 | 27.47 ± 0.61 | 57.94 ± 1.88 | 65.57 ± 1.98 |
| SIFT main | offsets | 0.84 ± 0.05 | 8.40 ± 0.27 | 39.01 ± 0.91 | 53.75 ± 1.37 |
| GIST main | codes | 54.51 ± 0.15 | 114.01 ± 0.05 | 140.79 ± 0.19 | 269.49 ± 0.45 |
| GIST main | neighbors | 18.36 ± 1.59 | 65.11 ± 5.37 | 68.64 ± 5.57 | 67.53 ± 5.55 |
| GIST main | offsets | 5.95 ± 0.76 | 41.95 ± 2.31 | 57.79 ± 3.11 | 58.94 ± 3.20 |

Summary:

- SIFT r90, hottest 0.1% of pages: misses per access codes 0.037, neighbors 0.047, offsets 0.018; typical codes pages (outside the top 0.1%): 0.1-1% 0.96, 1-10% 2.75, rest 3.18.
- GIST r90 codes, misses per access: hottest bucket (top 0.1%) 2.20, coldest bucket (rest) 10.89 (ratio 4.9x).
- SIFT r90, value per access outside the top 0.1% (ns; 0.1-1% / 1-10% / rest): codes 19.4 / 55.6 / 64.3; neighbors 27.5 / 57.9 / 65.6; offsets 8.4 / 39.0 / 53.8.
- GIST r90 codes, value per access: hottest bucket 54.5 ns, coldest bucket 269.5 ns.
- Share of GIST r90 remote misses (all-remote, PEBS M per query) that fall in codes: 97.81 ± 0.02 %.

## j. In-degree of nodes on the hottest pages

Layer-0 in-degree (number of layer-0 neighbor lists a node appears in) of the nodes whose vectors lie on the hottest 1% of codes pages by H, vs all nodes. The graph is the same in every repetition (SE 0 when H is identical).

| Index | Node set | Nodes | Mean in-degree | Median in-degree |
|---|---|---|---|---|
| SIFT main | top 1% codes pages by H | 10,000 | 24.86 ± 0.00 | 23.0 |
| SIFT main | all nodes | 1,000,000 | 22.13 ± 0.00 | 21.0 |
| GIST main | top 1% codes pages by H | 11,010 | 62.46 ± 0.00 | 52.0 |
| GIST main | all nodes | 1,000,000 | 12.40 ± 0.00 | 8.0 |

## k. Cost model

Linear fit of measured gap closed on the share of the total of C_cal, M or H held by the placed pages (each repetition's own signals), over every metric (H, C_proxy, M, C_cal, C_core, C_TOR) x budget (1/5/10%) x configuration (7): 126 points, each the mean over that configuration's repetitions. Also the fit over all 414 per-repetition points.

| Share of | R² (n = 126) | Slope | R² (per-repetition points, n = 414) |
|---|---|---|---|
| C_cal | 0.986 | 0.975 | 0.985 |
| M | 0.974 | 0.954 | 0.975 |
| H | 0.807 | 0.751 | 0.808 |

## l. Budget split

Share of each metric's top-k pages (the set placement uses: rank over all ranked pages, ties by array then page index, k = round(budget x pages)) that are codes / neighbors / offsets pages, in %, mean over repetitions; for C_cal and C_core also the range across repetitions. H and C_proxy do not depend on the repetition's samples.

| Index | Metric | Budget | codes % | neighbors % | offsets % |
|---|---|---|---|---|---|
| SIFT main | H | 1% | 48.2 | 3.5 | 48.4 |
| SIFT main | H | 10% | 86.9 | 0.8 | 12.3 |
| SIFT main | C_proxy | 1% | 12.6 | 4.1 | 83.3 |
| SIFT main | C_proxy | 10% | 80.5 | 7.2 | 12.3 |
| SIFT main | M | 1% | 95.4 | 0.0 | 4.6 |
| SIFT main | M | 10% | 96.3 | 0.0 | 3.7 |
| SIFT main | C_cal | 1% | 4.3 (1.8-6.6) | 0.0 (0.0-0.0) | 95.7 (93.4-98.2) |
| SIFT main | C_cal | 10% | 87.8 (87.8-87.8) | 0.0 (0.0-0.0) | 12.2 (12.2-12.2) |
| SIFT main | C_core | 1% | 7.6 (5.8-8.5) | 0.0 (0.0-0.0) | 92.4 (91.5-94.2) |
| SIFT main | C_core | 10% | 87.8 (87.8-87.9) | 0.0 (0.0-0.0) | 12.2 (12.1-12.2) |
| SIFT main | C_TOR | 1% | 97.6 | 0.0 | 2.4 |
| SIFT main | C_TOR | 10% | 97.3 | 0.0 | 2.7 |
| GIST main | H | 1% | 79.3 | 0.6 | 20.1 |
| GIST main | H | 10% | 92.3 | 5.7 | 2.0 |
| GIST main | C_proxy | 1% | 39.0 | 40.9 | 20.1 |
| GIST main | C_proxy | 10% | 68.9 | 29.1 | 2.0 |
| GIST main | M | 1% | 98.6 | 0.0 | 1.4 |
| GIST main | M | 10% | 98.0 | 0.0 | 2.0 |
| GIST main | C_cal | 1% | 81.4 (80.1-84.3) | 0.0 (0.0-0.1) | 18.5 (15.7-19.8) |
| GIST main | C_cal | 10% | 97.9 (97.7-97.9) | 0.1 (0.1-0.2) | 2.0 (2.0-2.0) |
| GIST main | C_core | 1% | 88.2 (79.9-100.0) | 0.0 (0.0-0.1) | 11.8 (0.0-20.0) |
| GIST main | C_core | 10% | 98.4 (97.8-100.0) | 0.1 (0.0-0.2) | 1.5 (0.0-2.0) |
| GIST main | C_TOR | 1% | 99.4 | 0.0 | 0.6 |
| GIST main | C_TOR | 10% | 98.0 | 0.0 | 2.0 |

## m. Vector data a GIST query reads

Traced vector reads per query (trace run, 100,000 training queries): 4,285.6 (identical in every repetition). Vector size 3,840 B (960 float32 dimensions; codes array 3,840 MB for 1,000,000 vectors). Vector data read per query: 16.46 MB (15.69 MiB), counting a vector once per read.
