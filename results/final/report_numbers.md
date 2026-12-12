# Key numbers

Compiled by `scripts/report_numbers.py` from the final run (results/final/); no new measurements. Repetitions (full repeats of the campaign): SIFT main and GIST main rep1-rep4 (4), every other configuration rep1-rep3 (3). "mean ± SE" is the mean over repetitions and the standard error across repetitions (SD / sqrt(n)) unless stated otherwise. Times and latencies are means of the per-repetition values.

## 1. Setup

- FAISS commit: `0c269acddb19bb77ad1c0d149b71a022c12d857b` (tools/FAISS_COMMIT.txt; the build stamps under $DATA_ROOT/faiss are not available here, so the stamp check was not repeated).

Index pages (4 KB) per ranked array, from the signals manifests (same in every repetition):

| Index | codes pages | neighbors pages | offsets pages | total pages | codes MB | neighbors MB | offsets MB |
|---|---|---|---|---|---|---|---|
| SIFT main | 125,001 | 32,290 | 1,954 | 159,245 | 512.0 | 132.3 | 8.0 |
| GIST main | 937,501 | 32,290 | 1,954 | 971,745 | 3,840.0 | 132.3 | 8.0 |

Pointer chase (G5 step, one run per repetition, rep1-rep4, n=4): local 102.8 ± 0.3 ns, remote 162.6 ± 0.2 ns, remote/local 1.582 ± 0.005. G5 outcome in every repetition: latency_only.

## 2. Bounds

Mean evaluation latency per query (µs), all-local and all-remote placement, mean ± SE across repetitions of each repetition's 10-round mean.

| Configuration | Repetitions | All-local (µs) | All-remote (µs) | Remote/local |
|---|---|---|---|---|
| SIFT main (recall 0.90) | rep1-rep4 | 127.7 ± 0.0 | 175.8 ± 0.1 | 1.376 |
| GIST main (recall 0.90) | rep1-rep4 | 2146.6 ± 0.3 | 3058.9 ± 0.4 | 1.425 |
| SIFT recall 0.80 | rep1-rep3 | 91.9 ± 0.0 | 125.6 ± 0.0 | 1.368 |
| SIFT recall 0.95 | rep1-rep3 | 220.7 ± 0.0 | 305.2 ± 0.1 | 1.383 |
| SIFT-Zipf s=0.6 | rep1-rep3 | 235.4 ± 0.1 | 325.8 ± 0.3 | 1.384 |
| SIFT-Zipf s=0.8 | rep1-rep3 | 234.6 ± 0.1 | 320.8 ± 0.0 | 1.367 |
| SIFT-Zipf s=0.99 | rep1-rep3 | 230.7 ± 0.0 | 306.0 ± 0.1 | 1.327 |

## 3. Core counters, all-local vs all-remote

rep1-rep4, 3 rounds per repetition on the first 10k training queries. Stall share = cycle_activity.stalls_l3_miss / cycles. With A1 = offcore_requests_outstanding.cycles_with_demand_data_rd, A2 = offcore_requests_outstanding.demand_data_rd, A3 = offcore_requests.demand_data_rd: latency = A2/A3 (cycles a demand data read is outstanding), MLP = A2/A1, AOL = A1/A3 (= latency / MLP, cycles). Non-stalled cycles = cycles - stalls_l3_miss; the change is all-remote vs all-local, per repetition, then mean ± SE.

| Index | Placement | Stall share | Latency (cycles) | MLP | AOL (cycles) | Cycles/query | Non-stalled cycles/query | Non-stalled change |
|---|---|---|---|---|---|---|---|---|
| SIFT main | all-local | 0.5476 ± 0.0001 | 213.10 ± 0.02 | 4.607 ± 0.002 | 46.25 ± 0.02 | 374,137 | 169,244 |  |
| SIFT main | all-remote | 0.6596 ± 0.0002 | 345.19 ± 0.02 | 5.008 ± 0.002 | 68.93 ± 0.03 | 511,664 | 174,160 | 2.91 ± 0.09 % |
| GIST main | all-local | 0.5257 ± 0.0003 | 186.69 ± 0.73 | 3.122 ± 0.005 | 59.80 ± 0.32 | 6,151,218 | 2,917,602 |  |
| GIST main | all-remote | 0.6302 ± 0.0004 | 303.82 ± 0.28 | 3.410 ± 0.003 | 89.10 ± 0.15 | 8,728,778 | 3,227,748 | 10.63 ± 0.12 % |

## 4. TOR (uncore) counters

rep1-rep4. Remote TOR latency and MLP_TOR under the all-remote search, next to the core MLP (A2/A1) of the same placement (core counter runs). MLP_TOR sums occupancy over the CHAs of socket 0, so it counts per-CHA overlap (docs/OUTPUTS.md).

| Index | Remote TOR latency (ns) | Remote TOR latency (uncore cycles) | MLP_TOR | Core MLP | AOL_TOR (uncore cycles) |
|---|---|---|---|---|---|
| SIFT main | 154.14 ± 0.01 | 369.18 ± 0.01 | 1.2083 ± 0.0001 | 5.008 ± 0.002 | 305.53 ± 0.04 |
| GIST main | 160.79 ± 0.00 | 384.99 ± 0.01 | 1.5605 ± 0.0002 | 3.410 ± 0.003 | 246.71 ± 0.03 |

Per array, from the "only a remote" placements (uncore cycles):

| Index | Array | lat_rem | AOL_rem | MLP_rem |
|---|---|---|---|---|
| SIFT main | codes | 369.59 ± 0.01 | 304.78 ± 0.05 | 1.2126 ± 0.0001 |
| SIFT main | neighbors | 338.49 ± 0.01 | 337.80 ± 0.01 | 1.0020 ± 0.0000 |
| SIFT main | offsets | 345.49 ± 0.15 | 344.06 ± 0.19 | 1.0042 ± 0.0006 |
| GIST main | codes | 385.10 ± 0.00 | 245.96 ± 0.01 | 1.5657 ± 0.0000 |
| GIST main | neighbors | 357.42 ± 0.06 | 352.83 ± 0.06 | 1.0130 ± 0.0000 |
| GIST main | offsets | 348.22 ± 0.15 | 347.15 ± 0.16 | 1.0031 ± 0.0001 |

## 5. Calibration

w(a) = (T_remote - T_only_a_local) / remote misses per query on a (µs per miss), mean ± SE across repetitions, the min-max over repetitions and the coefficient of variation across repetitions. Additivity ratio = sum of the three array savings / (T_remote - T_local) (one value per configuration, on the codes row). Remote misses per query per array from PEBS (M summed over the array's pages).

| Configuration | Repetitions | Array | w(a) (µs/miss) | w range | w CV | Remote misses/query | Additivity ratio |
|---|---|---|---|---|---|---|---|
| SIFT main (recall 0.90) | rep1-rep4 | codes | 0.0202 ± 0.0001 | 0.0200-0.0205 | 1.1 % | 2196.3 ± 10.4 | 1.032 ± 0.002 |
| SIFT main (recall 0.90) | rep1-rep4 | neighbors | 0.0365 ± 0.0010 | 0.0338-0.0387 | 5.7 % | 67.2 ± 0.1 |  |
| SIFT main (recall 0.90) | rep1-rep4 | offsets | 0.0472 ± 0.0013 | 0.0444-0.0505 | 5.7 % | 43.7 ± 0.2 |  |
| GIST main (recall 0.90) | rep1-rep4 | codes | 0.0248 ± 0.0002 | 0.0243-0.0250 | 1.3 % | 35146.0 ± 189.2 | 1.013 ± 0.002 |
| GIST main (recall 0.90) | rep1-rep4 | neighbors | 0.0378 ± 0.0030 | 0.0327-0.0451 | 16.1 % | 469.9 ± 0.8 |  |
| GIST main (recall 0.90) | rep1-rep4 | offsets | 0.0487 ± 0.0025 | 0.0414-0.0531 | 10.4 % | 316.9 ± 0.7 |  |
| SIFT recall 0.80 | rep1-rep3 | codes | 0.0197 ± 0.0001 | 0.0196-0.0198 | 0.5 % | 1569.0 ± 3.1 | 1.011 ± 0.006 |
| SIFT recall 0.80 | rep1-rep3 | neighbors | 0.0352 ± 0.0015 | 0.0324-0.0375 | 7.4 % | 46.0 ± 0.1 |  |
| SIFT recall 0.80 | rep1-rep3 | offsets | 0.0425 ± 0.0043 | 0.0341-0.0480 | 17.5 % | 29.7 ± 0.0 |  |
| SIFT recall 0.95 | rep1-rep3 | codes | 0.0205 ± 0.0000 | 0.0205-0.0205 | 0.2 % | 3824.3 ± 4.2 | 1.041 ± 0.003 |
| SIFT recall 0.95 | rep1-rep3 | neighbors | 0.0365 ± 0.0014 | 0.0345-0.0391 | 6.4 % | 125.1 ± 0.1 |  |
| SIFT recall 0.95 | rep1-rep3 | offsets | 0.0484 ± 0.0019 | 0.0461-0.0522 | 6.8 % | 81.1 ± 0.2 |  |
| SIFT-Zipf s=0.6 | rep1-rep3 | codes | 0.0200 ± 0.0001 | 0.0198-0.0201 | 0.8 % | 4268.9 ± 23.9 | 1.038 ± 0.002 |
| SIFT-Zipf s=0.6 | rep1-rep3 | neighbors | 0.0346 ± 0.0001 | 0.0344-0.0347 | 0.4 % | 129.6 ± 0.2 |  |
| SIFT-Zipf s=0.6 | rep1-rep3 | offsets | 0.0463 ± 0.0010 | 0.0445-0.0479 | 3.7 % | 84.6 ± 0.1 |  |
| SIFT-Zipf s=0.8 | rep1-rep3 | codes | 0.0201 ± 0.0000 | 0.0200-0.0201 | 0.3 % | 4081.5 ± 2.0 | 1.046 ± 0.004 |
| SIFT-Zipf s=0.8 | rep1-rep3 | neighbors | 0.0365 ± 0.0010 | 0.0352-0.0386 | 5.0 % | 126.0 ± 0.1 |  |
| SIFT-Zipf s=0.8 | rep1-rep3 | offsets | 0.0468 ± 0.0013 | 0.0447-0.0491 | 4.7 % | 81.9 ± 0.3 |  |
| SIFT-Zipf s=0.99 | rep1-rep3 | codes | 0.0196 ± 0.0000 | 0.0195-0.0197 | 0.4 % | 3670.6 ± 8.5 | 1.052 ± 0.007 |
| SIFT-Zipf s=0.99 | rep1-rep3 | neighbors | 0.0332 ± 0.0031 | 0.0273-0.0379 | 16.4 % | 113.8 ± 0.1 |  |
| SIFT-Zipf s=0.99 | rep1-rep3 | offsets | 0.0444 ± 0.0007 | 0.0433-0.0458 | 2.8 % | 73.3 ± 0.3 |  |

w_core(a) = (A1[all remote] - A1[only a local]) / remote misses per query on a, in core cycles per miss (A1 = offcore_requests_outstanding.cycles_with_demand_data_rd per query; 3 CORE_B rounds per repetition). Mean ± SD across repetitions, the range, the SE, and the timing w(a) in core cycles for comparison. Additivity = sum of the three A1 savings / the whole-index A1 saving (codes row). Each repetition's C_core uses its own w_core; a repetition whose w_core(a) is not positive ranks that array's pages last.

| Configuration | Repetitions | Array | w_core (cycles/miss), mean ± SD | w_core range | w_core SE | w(a) (cycles/miss) | w_core additivity |
|---|---|---|---|---|---|---|---|
| SIFT main (recall 0.90) | rep1-rep4 | codes | 59.2 ± 0.8 | 58.6 to 60.4 | 0.4 | 58.5 ± 0.3 | 1.037 ± 0.002 |
| SIFT main (recall 0.90) | rep1-rep4 | neighbors | 103.7 ± 2.0 | 101.9 to 106.6 | 1.0 | 105.7 ± 3.0 |  |
| SIFT main (recall 0.90) | rep1-rep4 | offsets | 129.8 ± 3.2 | 126.8 to 134.3 | 1.6 | 136.6 ± 3.9 |  |
| GIST main (recall 0.90) | rep1-rep4 | codes | 65.4 ± 0.8 | 64.6 to 66.2 | 0.4 | 71.6 ± 0.5 | 0.998 ± 0.017 |
| GIST main (recall 0.90) | rep1-rep4 | neighbors | 55.2 ± 64.4 | -34.1 to 112.5 | 32.2 | 109.3 ± 8.8 |  |
| GIST main (recall 0.90) | rep1-rep4 | offsets | 74.5 ± 112.6 | -88.0 to 153.9 | 56.3 | 140.9 ± 7.3 |  |
| SIFT recall 0.80 | rep1-rep3 | codes | 57.9 ± 0.2 | 57.7 to 58.1 | 0.1 | 57.1 ± 0.2 | 1.029 ± 0.003 |
| SIFT recall 0.80 | rep1-rep3 | neighbors | 102.1 ± 1.5 | 100.3 to 103.1 | 0.9 | 101.8 ± 4.4 |  |
| SIFT recall 0.80 | rep1-rep3 | offsets | 118.2 ± 15.0 | 103.1 to 133.2 | 8.7 | 123.0 ± 12.4 |  |
| SIFT recall 0.95 | rep1-rep3 | codes | 59.6 ± 0.1 | 59.5 to 59.8 | 0.1 | 59.3 ± 0.1 | 1.043 ± 0.004 |
| SIFT recall 0.95 | rep1-rep3 | neighbors | 101.2 ± 2.9 | 98.6 to 104.3 | 1.7 | 105.6 ± 3.9 |  |
| SIFT recall 0.95 | rep1-rep3 | offsets | 147.2 ± 16.6 | 131.8 to 164.8 | 9.6 | 140.0 ± 5.5 |  |
| SIFT-Zipf s=0.6 | rep1-rep3 | codes | 58.3 ± 0.5 | 57.8 to 58.7 | 0.3 | 57.8 ± 0.3 | 1.040 ± 0.001 |
| SIFT-Zipf s=0.6 | rep1-rep3 | neighbors | 101.8 ± 2.8 | 98.6 to 103.5 | 1.6 | 100.0 ± 0.3 |  |
| SIFT-Zipf s=0.6 | rep1-rep3 | offsets | 136.6 ± 2.5 | 133.7 to 138.6 | 1.5 | 134.0 ± 2.8 |  |
| SIFT-Zipf s=0.8 | rep1-rep3 | codes | 58.4 ± 0.2 | 58.3 to 58.6 | 0.1 | 58.1 ± 0.1 | 1.045 ± 0.002 |
| SIFT-Zipf s=0.8 | rep1-rep3 | neighbors | 101.4 ± 6.6 | 95.8 to 108.7 | 3.8 | 105.5 ± 3.0 |  |
| SIFT-Zipf s=0.8 | rep1-rep3 | offsets | 134.5 ± 5.9 | 129.2 to 140.8 | 3.4 | 135.4 ± 3.7 |  |
| SIFT-Zipf s=0.99 | rep1-rep3 | codes | 57.1 ± 0.4 | 56.7 to 57.5 | 0.2 | 56.8 ± 0.1 | 1.054 ± 0.007 |
| SIFT-Zipf s=0.99 | rep1-rep3 | neighbors | 105.6 ± 19.8 | 91.9 to 128.3 | 11.4 | 96.1 ± 9.1 |  |
| SIFT-Zipf s=0.99 | rep1-rep3 | offsets | 133.2 ± 17.0 | 121.9 to 152.8 | 9.8 | 128.4 ± 2.1 |  |

## 6. Rank agreement

Spearman over all ranked pages; Jaccard of the top-1% page sets.

| Configuration | Repetitions | H vs M | H vs C_cal | H vs C_proxy | H vs C_TOR | H vs C_core | C_TOR vs M | Top-1% Jaccard H, M | Top-1% Jaccard H, C_cal |
|---|---|---|---|---|---|---|---|---|---|
| SIFT main (recall 0.90) | rep1-rep4 | 0.950 ± 0.001 | 0.958 ± 0.001 | 0.854 ± 0.000 | 0.948 ± 0.001 | 0.957 ± 0.001 | 1.000 ± 0.000 | 0.043 ± 0.004 | 0.318 ± 0.001 |
| GIST main (recall 0.90) | rep1-rep4 | 0.672 ± 0.001 | 0.689 ± 0.003 | 0.987 ± 0.000 | 0.669 ± 0.001 | 0.658 ± 0.024 | 1.000 ± 0.000 | 0.318 ± 0.001 | 0.431 ± 0.006 |
| SIFT recall 0.80 | rep1-rep3 | 0.944 ± 0.000 | 0.953 ± 0.001 | 0.864 ± 0.000 | 0.942 ± 0.000 | 0.953 ± 0.000 | 1.000 ± 0.000 | 0.031 ± 0.002 | 0.201 ± 0.003 |
| SIFT recall 0.95 | rep1-rep3 | 0.957 ± 0.000 | 0.962 ± 0.000 | 0.828 ± 0.000 | 0.956 ± 0.000 | 0.962 ± 0.000 | 1.000 ± 0.000 | 0.059 ± 0.002 | 0.533 ± 0.001 |
| SIFT-Zipf s=0.6 | rep1-rep3 | 0.964 ± 0.000 | 0.971 ± 0.000 | 0.847 ± 0.000 | 0.962 ± 0.000 | 0.971 ± 0.000 | 1.000 ± 0.000 | 0.035 ± 0.002 | 0.463 ± 0.002 |
| SIFT-Zipf s=0.8 | rep1-rep3 | 0.957 ± 0.000 | 0.965 ± 0.000 | 0.856 ± 0.000 | 0.955 ± 0.000 | 0.965 ± 0.000 | 1.000 ± 0.000 | 0.045 ± 0.003 | 0.285 ± 0.001 |
| SIFT-Zipf s=0.99 | rep1-rep3 | 0.940 ± 0.000 | 0.950 ± 0.001 | 0.877 ± 0.000 | 0.938 ± 0.000 | 0.950 ± 0.000 | 1.000 ± 0.000 | 0.021 ± 0.001 | 0.073 ± 0.001 |

## 7. Misses per access by hotness bucket

M/H = remote-DRAM misses per query (PEBS) / traced reads per query, per array and H bucket. Buckets rank each array's pages by H: top 0.1%, next 0.1-1%, next 1-10%, rest. rep1-rep4.

**SIFT main (recall 0.90)**

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 0.037 ± 0.000 | 0.957 ± 0.004 | 2.749 ± 0.013 | 3.177 ± 0.015 |
| neighbors | 0.047 ± 0.002 | 0.752 ± 0.007 | 1.586 ± 0.007 | 1.795 ± 0.004 |
| offsets | 0.018 ± 0.001 | 0.178 ± 0.002 | 0.827 ± 0.007 | 1.139 ± 0.004 |

**GIST main (recall 0.90)**

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 2.203 ± 0.020 | 4.607 ± 0.033 | 5.689 ± 0.031 | 10.889 ± 0.057 |
| neighbors | 0.485 ± 0.005 | 1.723 ± 0.007 | 1.817 ± 0.003 | 1.787 ± 0.003 |
| offsets | 0.122 ± 0.014 | 0.861 ± 0.004 | 1.186 ± 0.003 | 1.210 ± 0.003 |

Per-query data read: the traces under $DATA_ROOT/traces are not available here (see trace_validation for traced reads per query).

## 8. Value per access

(M/H) x w(a), µs saved per traced read if the page were local, per array and H bucket; each repetition's own w(a).

**SIFT main (recall 0.90)** (rep1-rep4; ns per access)

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 0.746 ± 0.002 | 19.359 ± 0.050 | 55.621 ± 0.058 | 64.279 ± 0.055 |
| neighbors | 1.719 ± 0.039 | 27.467 ± 0.608 | 57.938 ± 1.882 | 65.570 ± 1.977 |
| offsets | 0.840 ± 0.049 | 8.404 ± 0.266 | 39.010 ± 0.911 | 53.752 ± 1.374 |

**GIST main (recall 0.90)** (rep1-rep4; ns per access)

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 54.512 ± 0.152 | 114.010 ± 0.054 | 140.786 ± 0.193 | 269.491 ± 0.448 |
| neighbors | 18.362 ± 1.594 | 65.110 ± 5.370 | 68.642 ± 5.572 | 67.525 ± 5.550 |
| offsets | 5.945 ± 0.756 | 41.951 ± 2.311 | 57.786 ± 3.108 | 58.943 ± 3.195 |

**SIFT-Zipf s=0.99** (rep1-rep3; ns per access)

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 1.305 ± 0.007 | 8.281 ± 0.027 | 35.346 ± 0.031 | 63.001 ± 0.025 |
| neighbors | 1.817 ± 0.238 | 15.331 ± 1.438 | 52.260 ± 5.035 | 61.742 ± 5.872 |
| offsets | 1.669 ± 0.089 | 10.860 ± 0.147 | 29.510 ± 0.465 | 49.806 ± 0.927 |

## 9. Hub check

Layer-0 in-degree of the nodes whose codes lie on the top-1% codes pages (rep1-rep4; "all nodes" is the same in every repetition).

| Index | Node set | Nodes | Mean in-degree | Median in-degree |
|---|---|---|---|---|
| SIFT main | top 1% codes pages by H | 10,000 | 24.86 ± 0.00 | 23.0 ± 0.0 |
| SIFT main | top 1% codes pages by M | 10,000 | 29.84 ± 0.03 | 28.0 ± 0.0 |
| SIFT main | all nodes | 1,000,000 | 22.13 ± 0.00 | 21.0 ± 0.0 |
| GIST main | top 1% codes pages by H | 11,010 | 62.46 ± 0.00 | 52.0 ± 0.0 |
| GIST main | top 1% codes pages by M | 9,570 | 52.14 ± 0.07 | 40.0 ± 0.0 |
| GIST main | all nodes | 1,000,000 | 12.40 ± 0.00 | 8.0 ± 0.0 |

## 10. Headroom per configuration

Headroom = (T_remote - T_policy) / (T_remote - T_local) per round, in %. Difference vs H is paired within rounds, in percentage points; SE = the larger of the across-repetition SE and the combined within-round SE (sqrt(sum of per-repetition SE^2) / n). ✓ = |difference| > 2 SE. Latency = mean evaluation latency (µs).

**SIFT main (recall 0.90)** (rep1-rep4; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 2.68 | 174.5 | 10.45 | 170.7 | 18.95 | 166.7 |
| C_proxy | 3.07 (+0.40 ± 0.24) | 174.3 | 10.13 (-0.31 ± 0.30) | 170.9 | 17.60 (-1.35 ± 0.28 ✓) | 167.3 |
| M | 1.87 (-0.81 ± 0.35 ✓) | 174.9 | 9.40 (-1.05 ± 0.28 ✓) | 171.3 | 17.10 (-1.85 ± 0.18 ✓) | 167.6 |
| C_cal | 3.62 (+0.94 ± 0.28 ✓) | 174.0 | 11.07 (+0.62 ± 0.29 ✓) | 170.5 | 18.46 (-0.49 ± 0.19 ✓) | 166.9 |
| C_TOR | 1.99 (-0.68 ± 0.25 ✓) | 174.8 | 8.95 (-1.50 ± 0.14 ✓) | 171.5 | 17.13 (-1.83 ± 0.10 ✓) | 167.5 |
| C_core | 3.61 (+0.94 ± 0.24 ✓) | 174.0 | 10.59 (+0.14 ± 0.37) | 170.7 | 18.53 (-0.42 ± 0.18 ✓) | 166.9 |

**GIST main (recall 0.90)** (rep1-rep4; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 6.80 | 2996.8 | 20.67 | 2870.3 | 31.72 | 2769.5 |
| C_proxy | 4.93 (-1.87 ± 0.11 ✓) | 3013.9 | 16.32 (-4.35 ± 0.07 ✓) | 2910.0 | 27.67 (-4.06 ± 0.06 ✓) | 2806.5 |
| M | 7.96 (+1.15 ± 0.07 ✓) | 2986.3 | 25.86 (+5.19 ± 0.06 ✓) | 2822.9 | 40.06 (+8.34 ± 0.06 ✓) | 2693.4 |
| C_cal | 8.22 (+1.41 ± 0.07 ✓) | 2983.9 | 25.96 (+5.29 ± 0.05 ✓) | 2822.0 | 39.99 (+8.26 ± 0.06 ✓) | 2694.1 |
| C_TOR | 7.87 (+1.06 ± 0.06 ✓) | 2987.1 | 25.79 (+5.12 ± 0.07 ✓) | 2823.6 | 39.95 (+8.23 ± 0.06 ✓) | 2694.4 |
| C_core | 8.07 (+1.26 ± 0.14 ✓) | 2985.3 | 25.67 (+5.00 ± 0.20 ✓) | 2824.7 | 39.64 (+7.92 ± 0.35 ✓) | 2697.2 |

**SIFT recall 0.80** (rep1-rep3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 2.26 | 124.9 | 10.72 | 122.0 | 18.71 | 119.3 |
| C_proxy | 3.39 (+1.13 ± 0.15 ✓) | 124.5 | 10.18 (-0.54 ± 0.13 ✓) | 122.2 | 17.81 (-0.90 ± 0.11 ✓) | 119.6 |
| M | 2.29 (+0.04 ± 0.16) | 124.8 | 9.36 (-1.36 ± 0.12 ✓) | 122.5 | 17.50 (-1.21 ± 0.10 ✓) | 119.7 |
| C_cal | 3.68 (+1.43 ± 0.16 ✓) | 124.4 | 10.97 (+0.25 ± 0.14) | 121.9 | 18.74 (+0.02 ± 0.12) | 119.3 |
| C_TOR | 2.14 (-0.11 ± 0.12) | 124.9 | 9.14 (-1.58 ± 0.17 ✓) | 122.5 | 17.11 (-1.61 ± 0.10 ✓) | 119.8 |
| C_core | 3.49 (+1.24 ± 0.12 ✓) | 124.4 | 10.65 (-0.07 ± 0.14) | 122.0 | 18.60 (-0.11 ± 0.10) | 119.3 |

**SIFT recall 0.95** (rep1-rep3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 3.44 | 302.3 | 11.28 | 295.7 | 19.05 | 289.1 |
| C_proxy | 3.66 (+0.22 ± 0.30) | 302.2 | 10.50 (-0.78 ± 0.33 ✓) | 296.4 | 18.30 (-0.74 ± 0.11 ✓) | 289.8 |
| M | 2.30 (-1.13 ± 0.27 ✓) | 303.3 | 9.57 (-1.71 ± 0.19 ✓) | 297.2 | 17.50 (-1.55 ± 0.10 ✓) | 290.5 |
| C_cal | 4.05 (+0.61 ± 0.23 ✓) | 301.8 | 11.20 (-0.08 ± 0.08) | 295.8 | 18.65 (-0.40 ± 0.12 ✓) | 289.5 |
| C_TOR | 2.22 (-1.22 ± 0.20 ✓) | 303.4 | 9.36 (-1.93 ± 0.09 ✓) | 297.3 | 17.20 (-1.85 ± 0.14 ✓) | 290.7 |
| C_core | 4.04 (+0.60 ± 0.22 ✓) | 301.8 | 11.05 (-0.23 ± 0.09 ✓) | 295.9 | 18.85 (-0.20 ± 0.12) | 289.3 |

**SIFT-Zipf s=0.6** (rep1-rep3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 3.21 | 322.9 | 11.01 | 315.8 | 19.71 | 308.0 |
| C_proxy | 3.75 (+0.55 ± 0.08 ✓) | 322.4 | 10.96 (-0.05 ± 0.25) | 315.9 | 18.67 (-1.03 ± 0.29 ✓) | 308.9 |
| M | 2.22 (-0.99 ± 0.17 ✓) | 323.8 | 9.62 (-1.39 ± 0.32 ✓) | 317.1 | 18.00 (-1.70 ± 0.13 ✓) | 309.5 |
| C_cal | 3.89 (+0.68 ± 0.10 ✓) | 322.3 | 11.25 (+0.24 ± 0.25) | 315.6 | 19.78 (+0.07 ± 0.10) | 307.9 |
| C_TOR | 2.31 (-0.90 ± 0.09 ✓) | 323.7 | 9.73 (-1.28 ± 0.29 ✓) | 317.0 | 18.03 (-1.68 ± 0.10 ✓) | 309.5 |
| C_core | 3.74 (+0.53 ± 0.27) | 322.4 | 11.51 (+0.50 ± 0.14 ✓) | 315.4 | 19.62 (-0.09 ± 0.16) | 308.1 |

**SIFT-Zipf s=0.8** (rep1-rep3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 2.73 | 318.4 | 10.81 | 311.5 | 19.70 | 303.8 |
| C_proxy | 3.66 (+0.93 ± 0.08 ✓) | 317.6 | 10.63 (-0.18 ± 0.30) | 311.6 | 18.89 (-0.81 ± 0.09 ✓) | 304.5 |
| M | 2.18 (-0.55 ± 0.08 ✓) | 318.9 | 9.99 (-0.82 ± 0.27 ✓) | 312.2 | 18.67 (-1.03 ± 0.11 ✓) | 304.7 |
| C_cal | 3.55 (+0.81 ± 0.16 ✓) | 317.7 | 11.53 (+0.72 ± 0.24 ✓) | 310.9 | 19.94 (+0.24 ± 0.22) | 303.6 |
| C_TOR | 2.27 (-0.46 ± 0.16 ✓) | 318.8 | 9.79 (-1.02 ± 0.32 ✓) | 312.4 | 18.68 (-1.02 ± 0.10 ✓) | 304.7 |
| C_core | 3.49 (+0.76 ± 0.12 ✓) | 317.8 | 11.62 (+0.81 ± 0.13 ✓) | 310.8 | 20.26 (+0.56 ± 0.10 ✓) | 303.3 |

**SIFT-Zipf s=0.99** (rep1-rep3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 1.73 | 304.7 | 10.26 | 298.3 | 19.96 | 291.0 |
| C_proxy | 3.55 (+1.83 ± 0.13 ✓) | 303.4 | 10.18 (-0.09 ± 0.16) | 298.4 | 18.88 (-1.08 ± 0.18 ✓) | 291.8 |
| M | 2.39 (+0.66 ± 0.15 ✓) | 304.2 | 11.09 (+0.82 ± 0.13 ✓) | 297.7 | 20.27 (+0.31 ± 0.15 ✓) | 290.8 |
| C_cal | 3.79 (+2.06 ± 0.23 ✓) | 303.2 | 12.76 (+2.49 ± 0.13 ✓) | 296.4 | 22.04 (+2.09 ± 0.11 ✓) | 289.4 |
| C_TOR | 2.76 (+1.03 ± 0.13 ✓) | 304.0 | 10.63 (+0.37 ± 0.28) | 298.0 | 20.02 (+0.06 ± 0.33) | 290.9 |
| C_core | 4.10 (+2.37 ± 0.13 ✓) | 302.9 | 12.92 (+2.66 ± 0.10 ✓) | 296.3 | 21.83 (+1.88 ± 0.13 ✓) | 289.6 |

## 11. Captured share vs headroom

Captured share of a metric = the metric summed over a policy's top-k pages / its total, from each repetition's signals (C_cal and M are that repetition's own; H is the trace). Linear fit of measured headroom on captured share over every placed policy (H, C_proxy, M, C_cal, C_TOR, C_core) x budget (1/5/10%) x configuration (126 points, each the mean over that configuration's repetitions: rep1-rep4 main, rep1-rep3 others). Also: the fit over all 414 per-repetition points, and the per-configuration fits (18 points each).

| Captured share of | R² (all configurations) | Slope | R² (per-repetition points) | R² per configuration: mean (min-max) |
|---|---|---|---|---|
| C_cal | 0.986 | 0.975 | 0.985 | 0.995 (0.993-0.999) |
| M | 0.974 | 0.954 | 0.975 | 0.972 (0.966-1.000) |
| H | 0.807 | 0.751 | 0.808 | 0.804 (0.636-0.927) |

## 12. Ranking noise

Split-half Jaccard of the top-k (binomial halves of each page's samples, seed 0) and the mean PEBS samples on the marginal pages (last 10% of the top-k), rep1-rep4.

| Index | Signal | Cutoff | Split-half Jaccard | Marginal samples (mean) | Range over repetitions |
|---|---|---|---|---|---|
| SIFT main | C_cal | 1% | 0.730 ± 0.020 | 132.0 ± 8.3 | 114.6-151.1 |
| SIFT main | C_cal | 5% | 0.490 ± 0.005 | 159.9 ± 3.0 | 156.4-168.8 |
| SIFT main | C_cal | 10% | 0.513 ± 0.003 | 141.8 ± 2.8 | 138.4-150.1 |
| SIFT main | M | 1% | 0.288 ± 0.006 | 186.6 ± 3.7 | 182.5-197.8 |
| SIFT main | M | 5% | 0.408 ± 0.006 | 155.5 ± 3.1 | 151.8-164.7 |
| SIFT main | M | 10% | 0.479 ± 0.003 | 139.4 ± 2.8 | 136.0-147.6 |
| GIST main | C_cal | 1% | 0.839 ± 0.003 | 896.7 ± 6.0 | 882.4-907.9 |
| GIST main | C_cal | 5% | 0.853 ± 0.001 | 504.1 ± 5.4 | 489.8-515.8 |
| GIST main | C_cal | 10% | 0.859 ± 0.001 | 356.1 ± 3.8 | 345.9-364.1 |
| GIST main | M | 1% | 0.816 ± 0.002 | 870.7 ± 9.6 | 845.0-891.6 |
| GIST main | M | 5% | 0.850 ± 0.001 | 503.0 ± 5.2 | 489.2-514.3 |
| GIST main | M | 10% | 0.859 ± 0.001 | 356.3 ± 3.7 | 346.3-364.2 |

## 13. PEBS validation

rep1-rep4. Sampled/counted = N x samples / n vs the remote-DRAM load count; split-half Spearman of M (binomial halves) and its Spearman-Brown correction.

| Index | Sampled / counted | Split-half Spearman | Spearman-Brown | Period rep1 / rep2 / rep3 / rep4 |
|---|---|---|---|---|
| SIFT main | 0.967 ± 0.004 | 0.9067 ± 0.0014 | 0.9510 ± 0.0008 | 200 / 220 / 220 / 220 |
| GIST main | 0.969 ± 0.007 | 0.9776 ± 0.0002 | 0.9887 ± 0.0001 | 200 / 200 / 200 / 205 |

## 14. Zipf request repeats

Share of the 10k evaluation requests that exactly repeat a training request (same group and member, hence the same vector), from the workload parameters (recomputed; matches the workload manifest). Also the share of requests that repeat an earlier request within the same sequence.

Not available here: the Zipf parameters under $DATA_ROOT/data are needed.
