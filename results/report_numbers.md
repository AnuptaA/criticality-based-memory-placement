# Key numbers

Compiled by `exp/report_numbers.py` from existing outputs; no new measurements. Campaign sets: SIFT main and GIST main use c1-c4 (4 campaigns), every other configuration c1-c3 (3 campaigns); each section names its source. "mean ± SE" is the mean over campaigns and the standard error across campaigns (SD / sqrt(n)) unless stated otherwise. Times and latencies are means of the per-campaign values.

## 1. Setup

- FAISS commit: `0c269acddb19bb77ad1c0d149b71a022c12d857b` (tools/FAISS_COMMIT.txt; both builds, clean and trace, are stamped with it; opt level avx2).

Index pages (4 KB) per ranked array, from the signals manifests (same in every campaign):

| Index | codes pages | neighbors pages | offsets pages | total pages | codes MB | neighbors MB | offsets MB |
|---|---|---|---|---|---|---|---|
| SIFT main | 125,001 | 32,290 | 1,954 | 159,245 | 512.0 | 132.3 | 8.0 |
| GIST main | 937,501 | 32,290 | 1,954 | 971,745 | 3,840.0 | 132.3 | 8.0 |

Pointer chase (G5 step, one run per campaign, c1-c4, n=4): local 106.3 ± 0.5 ns, remote 169.1 ± 0.4 ns, remote/local 1.590 ± 0.009. G5 outcome in every campaign: latency_only.

## 2. Bounds

Mean evaluation latency per query (µs), all-local and all-remote placement, mean ± SE across campaigns of each campaign's 10-round mean.

| Configuration | Campaigns | All-local (µs) | All-remote (µs) | Remote/local |
|---|---|---|---|---|
| SIFT main (recall 0.90) | c1-c4 | 129.6 ± 0.1 | 179.7 ± 0.2 | 1.387 |
| GIST main (recall 0.90) | c1-c4 | 2251.2 ± 0.2 | 3104.4 ± 0.2 | 1.379 |
| SIFT recall 0.80 | c1-c3 | 93.1 ± 0.0 | 128.3 ± 0.0 | 1.378 |
| SIFT recall 0.95 | c1-c3 | 224.7 ± 0.1 | 312.1 ± 0.0 | 1.389 |
| SIFT-Zipf s=0.6 | c1-c3 | 239.2 ± 0.1 | 333.1 ± 0.3 | 1.392 |
| SIFT-Zipf s=0.8 | c1-c3 | 236.7 ± 0.0 | 328.0 ± 0.0 | 1.386 |
| SIFT-Zipf s=0.99 | c1-c3 | 228.7 ± 0.0 | 313.1 ± 0.3 | 1.369 |

## 3. Core counters, all-local vs all-remote

c1-c4, 3 rounds per campaign on the first 10k training queries. Stall share = cycle_activity.stalls_l3_miss / cycles. With A1 = offcore_requests_outstanding.cycles_with_demand_data_rd, A2 = offcore_requests_outstanding.demand_data_rd, A3 = offcore_requests.demand_data_rd: latency = A2/A3 (cycles a demand data read is outstanding), MLP = A2/A1, AOL = A1/A3 (= latency / MLP, cycles). Non-stalled cycles = cycles - stalls_l3_miss; the change is all-remote vs all-local, per campaign, then mean ± SE.

| Index | Placement | Stall share | Latency (cycles) | MLP | AOL (cycles) | Cycles/query | Non-stalled cycles/query | Non-stalled change |
|---|---|---|---|---|---|---|---|---|
| SIFT main | all-local | 0.5394 ± 0.0002 | 210.78 ± 0.01 | 4.547 ± 0.001 | 46.36 ± 0.01 | 377,976 | 174,099 |  |
| SIFT main | all-remote | 0.6631 ± 0.0002 | 352.92 ± 0.01 | 5.016 ± 0.003 | 70.37 ± 0.05 | 522,417 | 176,010 | 1.10 ± 0.04 % |
| GIST main | all-local | 0.5293 ± 0.0001 | 192.76 ± 0.22 | 3.079 ± 0.001 | 62.60 ± 0.09 | 6,446,728 | 3,034,222 |  |
| GIST main | all-remote | 0.6327 ± 0.0002 | 313.25 ± 0.18 | 3.432 ± 0.003 | 91.27 ± 0.12 | 8,850,702 | 3,250,458 | 7.13 ± 0.04 % |

## 4. TOR (uncore) counters

c1-c4. Remote TOR latency and MLP_TOR under the all-remote search, next to the core MLP (A2/A1) of the same placement (core counter runs). MLP_TOR sums occupancy over the CHAs of socket 0, so it counts per-CHA overlap (docs/OUTPUTS.md).

| Index | Remote TOR latency (ns) | Remote TOR latency (uncore cycles) | MLP_TOR | Core MLP | AOL_TOR (uncore cycles) |
|---|---|---|---|---|---|
| SIFT main | 157.53 ± 0.01 | 377.29 ± 0.02 | 1.2093 ± 0.0003 | 5.016 ± 0.003 | 311.99 ± 0.09 |
| GIST main | 162.54 ± 0.00 | 389.19 ± 0.01 | 1.5667 ± 0.0001 | 3.432 ± 0.003 | 248.41 ± 0.02 |

Per array, from the "only a remote" placements (uncore cycles):

| Index | Array | lat_rem | AOL_rem | MLP_rem |
|---|---|---|---|---|
| SIFT main | codes | 377.72 ± 0.02 | 311.26 ± 0.06 | 1.2135 ± 0.0002 |
| SIFT main | neighbors | 353.40 ± 0.05 | 352.55 ± 0.06 | 1.0024 ± 0.0001 |
| SIFT main | offsets | 359.70 ± 0.35 | 356.66 ± 2.12 | 1.0089 ± 0.0054 |
| GIST main | codes | 389.37 ± 0.00 | 247.71 ± 0.03 | 1.5719 ± 0.0002 |
| GIST main | neighbors | 373.06 ± 0.09 | 367.86 ± 0.15 | 1.0141 ± 0.0002 |
| GIST main | offsets | 380.69 ± 0.55 | 379.33 ± 0.92 | 1.0036 ± 0.0010 |

## 5. Calibration

w(a) = (T_remote - T_only_a_local) / remote misses per query on a (µs per miss), mean ± SE across campaigns, the min-max over campaigns and the coefficient of variation across campaigns. Additivity ratio = sum of the three array savings / (T_remote - T_local) (one value per configuration, on the codes row). Remote misses per query per array from PEBS (M summed over the array's pages).

| Configuration | Campaigns | Array | w(a) (µs/miss) | w range | w CV | Remote misses/query | Additivity ratio |
|---|---|---|---|---|---|---|---|
| SIFT main (recall 0.90) | c1-c4 | codes | 0.0203 ± 0.0000 | 0.0202-0.0204 | 0.4 % | 2223.3 ± 7.2 | 1.004 ± 0.003 |
| SIFT main (recall 0.90) | c1-c4 | neighbors | 0.0388 ± 0.0006 | 0.0373-0.0397 | 2.9 % | 67.7 ± 0.3 |  |
| SIFT main (recall 0.90) | c1-c4 | offsets | 0.0512 ± 0.0020 | 0.0473-0.0551 | 7.8 % | 43.8 ± 0.1 |  |
| GIST main (recall 0.90) | c1-c4 | codes | 0.0234 ± 0.0000 | 0.0234-0.0235 | 0.1 % | 34047.9 ± 18.4 | 1.005 ± 0.005 |
| GIST main (recall 0.90) | c1-c4 | neighbors | 0.0381 ± 0.0027 | 0.0337-0.0460 | 14.3 % | 471.3 ± 2.1 |  |
| GIST main (recall 0.90) | c1-c4 | offsets | 0.0611 ± 0.0042 | 0.0528-0.0729 | 13.8 % | 315.3 ± 0.2 |  |
| SIFT recall 0.80 | c1-c3 | codes | 0.0202 ± 0.0000 | 0.0202-0.0202 | 0.2 % | 1577.0 ± 1.6 | 0.993 ± 0.005 |
| SIFT recall 0.80 | c1-c3 | neighbors | 0.0397 ± 0.0016 | 0.0374-0.0427 | 6.8 % | 46.1 ± 0.0 |  |
| SIFT recall 0.80 | c1-c3 | offsets | 0.0477 ± 0.0041 | 0.0420-0.0556 | 14.8 % | 29.8 ± 0.1 |  |
| SIFT recall 0.95 | c1-c3 | codes | 0.0206 ± 0.0000 | 0.0206-0.0207 | 0.3 % | 3843.7 ± 2.5 | 1.011 ± 0.007 |
| SIFT recall 0.95 | c1-c3 | neighbors | 0.0395 ± 0.0027 | 0.0349-0.0442 | 11.8 % | 125.2 ± 0.2 |  |
| SIFT recall 0.95 | c1-c3 | offsets | 0.0498 ± 0.0023 | 0.0467-0.0543 | 8.1 % | 81.1 ± 0.1 |  |
| SIFT-Zipf s=0.6 | c1-c3 | codes | 0.0199 ± 0.0000 | 0.0199-0.0200 | 0.2 % | 4283.8 ± 5.6 | 1.006 ± 0.004 |
| SIFT-Zipf s=0.6 | c1-c3 | neighbors | 0.0353 ± 0.0015 | 0.0324-0.0377 | 7.5 % | 130.1 ± 0.2 |  |
| SIFT-Zipf s=0.6 | c1-c3 | offsets | 0.0526 ± 0.0046 | 0.0454-0.0612 | 15.2 % | 85.8 ± 0.2 |  |
| SIFT-Zipf s=0.8 | c1-c3 | codes | 0.0201 ± 0.0000 | 0.0201-0.0202 | 0.3 % | 4143.9 ± 4.2 | 1.010 ± 0.002 |
| SIFT-Zipf s=0.8 | c1-c3 | neighbors | 0.0391 ± 0.0007 | 0.0377-0.0399 | 3.2 % | 126.0 ± 0.1 |  |
| SIFT-Zipf s=0.8 | c1-c3 | offsets | 0.0506 ± 0.0019 | 0.0468-0.0527 | 6.5 % | 82.0 ± 0.1 |  |
| SIFT-Zipf s=0.99 | c1-c3 | codes | 0.0207 ± 0.0001 | 0.0205-0.0208 | 0.7 % | 3716.7 ± 12.1 | 1.013 ± 0.003 |
| SIFT-Zipf s=0.99 | c1-c3 | neighbors | 0.0413 ± 0.0010 | 0.0395-0.0428 | 4.0 % | 114.3 ± 0.4 |  |
| SIFT-Zipf s=0.99 | c1-c3 | offsets | 0.0531 ± 0.0012 | 0.0516-0.0554 | 3.9 % | 73.8 ± 0.1 |  |

## 6. Rank agreement

Spearman over all ranked pages; Jaccard of the top-1% page sets.

| Configuration | Campaigns | H vs M | H vs C_cal | H vs C_proxy | H vs C_TOR | C_TOR vs M | Top-1% Jaccard H, M | Top-1% Jaccard H, C_cal |
|---|---|---|---|---|---|---|---|---|
| SIFT main (recall 0.90) | c1-c4 | 0.944 ± 0.004 | 0.952 ± 0.004 | 0.854 ± 0.000 | 0.943 ± 0.004 | 1.000 ± 0.000 | 0.036 ± 0.001 | 0.315 ± 0.001 |
| GIST main (recall 0.90) | c1-c4 | 0.674 ± 0.000 | 0.693 ± 0.002 | 0.987 ± 0.000 | 0.672 ± 0.000 | 1.000 ± 0.000 | 0.318 ± 0.001 | 0.435 ± 0.001 |
| SIFT recall 0.80 | c1-c3 | 0.943 ± 0.000 | 0.953 ± 0.000 | 0.864 ± 0.000 | 0.942 ± 0.000 | 1.000 ± 0.000 | 0.030 ± 0.003 | 0.204 ± 0.001 |
| SIFT recall 0.95 | c1-c3 | 0.958 ± 0.001 | 0.963 ± 0.001 | 0.828 ± 0.000 | 0.957 ± 0.001 | 1.000 ± 0.000 | 0.055 ± 0.002 | 0.533 ± 0.001 |
| SIFT-Zipf s=0.6 | c1-c3 | 0.965 ± 0.001 | 0.971 ± 0.001 | 0.847 ± 0.000 | 0.964 ± 0.001 | 1.000 ± 0.000 | 0.038 ± 0.001 | 0.462 ± 0.002 |
| SIFT-Zipf s=0.8 | c1-c3 | 0.957 ± 0.000 | 0.965 ± 0.000 | 0.856 ± 0.000 | 0.955 ± 0.000 | 1.000 ± 0.000 | 0.039 ± 0.001 | 0.284 ± 0.001 |
| SIFT-Zipf s=0.99 | c1-c3 | 0.939 ± 0.001 | 0.950 ± 0.001 | 0.877 ± 0.000 | 0.938 ± 0.001 | 1.000 ± 0.000 | 0.021 ± 0.002 | 0.074 ± 0.000 |

## 7. Misses per access by hotness bucket

M/H = remote-DRAM misses per query (PEBS) / traced reads per query, per array and H bucket. Buckets rank each array's pages by H: top 0.1%, next 0.1-1%, next 1-10%, rest. c1-c4.

**SIFT main (recall 0.90)**

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 0.037 ± 0.000 | 0.959 ± 0.003 | 2.782 ± 0.010 | 3.217 ± 0.010 |
| neighbors | 0.048 ± 0.001 | 0.756 ± 0.008 | 1.593 ± 0.010 | 1.808 ± 0.008 |
| offsets | 0.018 ± 0.000 | 0.180 ± 0.001 | 0.828 ± 0.004 | 1.143 ± 0.002 |

**GIST main (recall 0.90)**

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 2.134 ± 0.005 | 4.450 ± 0.003 | 5.504 ± 0.004 | 10.556 ± 0.005 |
| neighbors | 0.477 ± 0.002 | 1.733 ± 0.006 | 1.824 ± 0.010 | 1.792 ± 0.008 |
| offsets | 0.108 ± 0.001 | 0.866 ± 0.002 | 1.180 ± 0.000 | 1.203 ± 0.001 |

Per query (100k training queries of the trace run). "Data read" sums each traced read's size: codes vector (code size), neighbor list (level-0 32 x 4 B, upper 16 x 4 B), offsets entry (8 B). Distinct pages per query are not recorded; "pages touched, upper bound" counts one 4 KB page per traced read (a vector, a list and its offsets entry per expansion), which over-counts pages shared within a query. Hottest bucket = the top-0.1% H pages of each array (pages and MB).

| Index | Vector reads/query | List reads/query | Data read/query (MB) | codes / neighbors / offsets (MB) | Pages touched, upper bound (MB) | Top-0.1% bucket: codes / neighbors / offsets pages (MB) | Top-0.1% bucket total (MB) |
|---|---|---|---|---|---|---|---|
| SIFT main | 775 | 45 | 0.402 | 0.397 / 0.0051 / 0.0004 | 3.54 | 125 (0.51) / 32 (0.13) / 2 (0.01) | 0.65 |
| GIST main | 4,286 | 267 | 16.492 | 16.457 / 0.0335 / 0.0021 | 19.74 | 938 (3.84) / 32 (0.13) / 2 (0.01) | 3.98 |

## 8. Value per access

(M/H) x w(a), µs saved per traced read if the page were local, per array and H bucket; each campaign's own w(a).

**SIFT main (recall 0.90)** (c1-c4; ns per access)

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 0.745 ± 0.007 | 19.491 ± 0.060 | 56.552 ± 0.164 | 65.395 ± 0.159 |
| neighbors | 1.867 ± 0.036 | 29.291 ± 0.606 | 61.752 ± 1.142 | 70.067 ± 1.265 |
| offsets | 0.946 ± 0.047 | 9.220 ± 0.344 | 42.392 ± 1.728 | 58.498 ± 2.355 |

**GIST main (recall 0.90)** (c1-c4; ns per access)

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 49.965 ± 0.079 | 104.222 ± 0.049 | 128.902 ± 0.060 | 247.212 ± 0.084 |
| neighbors | 18.194 ± 1.370 | 65.937 ± 4.500 | 69.399 ± 4.651 | 68.182 ± 4.647 |
| offsets | 6.606 ± 0.433 | 52.921 ± 3.532 | 72.139 ± 5.002 | 73.526 ± 5.057 |

**SIFT-Zipf s=0.99** (c1-c3; ns per access)

| Array | top 0.1% | 0.1-1% | 1-10% | rest |
|---|---|---|---|---|
| codes | 1.408 ± 0.022 | 8.822 ± 0.049 | 37.796 ± 0.151 | 67.182 ± 0.061 |
| neighbors | 2.303 ± 0.151 | 19.578 ± 0.664 | 65.287 ± 1.612 | 76.872 ± 1.940 |
| offsets | 2.145 ± 0.129 | 12.835 ± 0.310 | 35.454 ± 0.640 | 59.961 ± 1.300 |

## 9. Hub check

Layer-0 in-degree of the nodes whose codes lie on the top-1% codes pages (c1-c4; "all nodes" is the same in every campaign).

| Index | Node set | Nodes | Mean in-degree | Median in-degree |
|---|---|---|---|---|
| SIFT main | top 1% codes pages by H | 10,000 | 24.86 ± 0.00 | 23.0 ± 0.0 |
| SIFT main | top 1% codes pages by M | 10,000 | 29.82 ± 0.06 | 28.0 ± 0.0 |
| SIFT main | all nodes | 1,000,000 | 22.13 ± 0.00 | 21.0 ± 0.0 |
| GIST main | top 1% codes pages by H | 11,010 | 62.46 ± 0.00 | 52.0 ± 0.0 |
| GIST main | top 1% codes pages by M | 9,561 | 51.89 ± 0.10 | 39.8 ± 0.2 |
| GIST main | all nodes | 1,000,000 | 12.40 ± 0.00 | 8.0 ± 0.0 |

## 10. Headroom per configuration

Headroom = (T_remote - T_policy) / (T_remote - T_local) per round, in %. Difference vs H is paired within rounds, in percentage points; SE = the larger of the across-campaign SE and the pooled within-round SE (sqrt(sum of per-campaign SE^2) / n). ✓ = |difference| > 2 SE. Latency = mean evaluation latency (µs).

**SIFT main (recall 0.90)** (c1-c4; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 3.42 | 178.0 | 10.57 | 174.4 | 18.01 | 170.7 |
| C_proxy | 3.65 (+0.22 ± 0.08 ✓) | 177.9 | 10.03 (-0.54 ± 0.17 ✓) | 174.7 | 16.88 (-1.13 ± 0.26 ✓) | 171.3 |
| M | 2.68 (-0.74 ± 0.08 ✓) | 178.4 | 9.05 (-1.52 ± 0.30 ✓) | 175.2 | 16.21 (-1.80 ± 0.18 ✓) | 171.6 |
| C_cal | 3.72 (+0.30 ± 0.20) | 177.9 | 10.33 (-0.24 ± 0.29) | 174.5 | 17.07 (-0.95 ± 0.19 ✓) | 171.2 |
| C_TOR | 2.25 (-1.17 ± 0.07 ✓) | 178.6 | 8.32 (-2.24 ± 0.14 ✓) | 175.5 | 15.25 (-2.77 ± 0.39 ✓) | 172.1 |

**GIST main (recall 0.90)** (c1-c4; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 7.40 | 3041.2 | 20.44 | 2930.0 | 30.87 | 2841.0 |
| C_proxy | 5.36 (-2.04 ± 0.14 ✓) | 3058.7 | 16.13 (-4.31 ± 0.06 ✓) | 2966.8 | 26.99 (-3.88 ± 0.07 ✓) | 2874.1 |
| M | 7.61 (+0.21 ± 0.15) | 3039.4 | 24.83 (+4.39 ± 0.06 ✓) | 2892.5 | 38.13 (+7.26 ± 0.07 ✓) | 2779.0 |
| C_cal | 8.09 (+0.69 ± 0.14 ✓) | 3035.4 | 24.87 (+4.43 ± 0.05 ✓) | 2892.2 | 38.02 (+7.14 ± 0.05 ✓) | 2780.0 |
| C_TOR | 7.46 (+0.06 ± 0.15) | 3040.8 | 24.54 (+4.09 ± 0.04 ✓) | 2895.0 | 37.92 (+7.05 ± 0.05 ✓) | 2780.8 |

**SIFT recall 0.80** (c1-c3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 2.41 | 127.5 | 10.41 | 124.6 | 17.77 | 122.1 |
| C_proxy | 2.85 (+0.44 ± 0.09 ✓) | 127.3 | 9.50 (-0.92 ± 0.12 ✓) | 125.0 | 16.36 (-1.40 ± 0.34 ✓) | 122.6 |
| M | 2.03 (-0.38 ± 0.09 ✓) | 127.6 | 8.34 (-2.07 ± 0.09 ✓) | 125.4 | 15.70 (-2.07 ± 0.08 ✓) | 122.8 |
| C_cal | 3.23 (+0.82 ± 0.17 ✓) | 127.2 | 9.90 (-0.51 ± 0.13 ✓) | 124.8 | 16.27 (-1.50 ± 0.36 ✓) | 122.6 |
| C_TOR | 1.60 (-0.81 ± 0.15 ✓) | 127.7 | 7.93 (-2.48 ± 0.10 ✓) | 125.5 | 15.25 (-2.52 ± 0.09 ✓) | 122.9 |

**SIFT recall 0.95** (c1-c3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 3.69 | 308.8 | 10.88 | 302.6 | 17.92 | 296.4 |
| C_proxy | 3.74 (+0.05 ± 0.13) | 308.8 | 9.94 (-0.95 ± 0.09 ✓) | 303.4 | 16.77 (-1.15 ± 0.21 ✓) | 297.4 |
| M | 2.45 (-1.24 ± 0.10 ✓) | 309.9 | 9.01 (-1.87 ± 0.08 ✓) | 304.2 | 16.29 (-1.62 ± 0.16 ✓) | 297.8 |
| C_cal | 3.77 (+0.08 ± 0.08) | 308.8 | 10.08 (-0.81 ± 0.11 ✓) | 303.3 | 16.98 (-0.94 ± 0.14 ✓) | 297.2 |
| C_TOR | 1.90 (-1.79 ± 0.11 ✓) | 310.4 | 8.28 (-2.61 ± 0.08 ✓) | 304.8 | 15.44 (-2.48 ± 0.12 ✓) | 298.6 |

**SIFT-Zipf s=0.6** (c1-c3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 3.35 | 330.0 | 10.87 | 322.9 | 18.33 | 315.9 |
| C_proxy | 3.85 (+0.50 ± 0.16 ✓) | 329.5 | 10.44 (-0.43 ± 0.11 ✓) | 323.3 | 17.17 (-1.16 ± 0.28 ✓) | 317.0 |
| M | 2.15 (-1.20 ± 0.16 ✓) | 331.1 | 9.01 (-1.87 ± 0.07 ✓) | 324.6 | 16.52 (-1.81 ± 0.08 ✓) | 317.6 |
| C_cal | 3.95 (+0.60 ± 0.15 ✓) | 329.4 | 10.84 (-0.03 ± 0.08) | 322.9 | 18.04 (-0.29 ± 0.11 ✓) | 316.2 |
| C_TOR | 2.30 (-1.05 ± 0.12 ✓) | 330.9 | 8.83 (-2.04 ± 0.12 ✓) | 324.8 | 16.49 (-1.84 ± 0.08 ✓) | 317.6 |

**SIFT-Zipf s=0.8** (c1-c3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 2.85 | 325.4 | 10.72 | 318.2 | 18.70 | 310.9 |
| C_proxy | 3.65 (+0.80 ± 0.12 ✓) | 324.7 | 10.37 (-0.35 ± 0.10 ✓) | 318.5 | 17.59 (-1.11 ± 0.09 ✓) | 311.9 |
| M | 2.19 (-0.66 ± 0.10 ✓) | 326.0 | 9.08 (-1.64 ± 0.13 ✓) | 319.7 | 16.87 (-1.82 ± 0.07 ✓) | 312.6 |
| C_cal | 3.81 (+0.96 ± 0.09 ✓) | 324.5 | 10.82 (+0.11 ± 0.14) | 318.1 | 18.23 (-0.46 ± 0.13 ✓) | 311.4 |
| C_TOR | 2.22 (-0.63 ± 0.10 ✓) | 326.0 | 8.96 (-1.75 ± 0.10 ✓) | 319.8 | 16.84 (-1.86 ± 0.08 ✓) | 312.6 |

**SIFT-Zipf s=0.99** (c1-c3; headroom % (difference vs H ± SE), and mean latency µs)

| Policy | 1% headroom | 1% µs | 5% headroom | 5% µs | 10% headroom | 10% µs |
|---|---|---|---|---|---|---|
| H | 2.37 | 311.1 | 10.95 | 303.8 | 19.96 | 296.2 |
| C_proxy | 3.52 (+1.14 ± 0.12 ✓) | 310.1 | 10.46 (-0.48 ± 0.10 ✓) | 304.2 | 19.00 (-0.96 ± 0.10 ✓) | 297.0 |
| M | 3.05 (+0.67 ± 0.09 ✓) | 310.5 | 10.20 (-0.75 ± 0.14 ✓) | 304.5 | 18.51 (-1.45 ± 0.20 ✓) | 297.4 |
| C_cal | 4.30 (+1.92 ± 0.11 ✓) | 309.4 | 11.88 (+0.93 ± 0.12 ✓) | 303.0 | 19.71 (-0.25 ± 0.21) | 296.4 |
| C_TOR | 2.93 (+0.55 ± 0.08 ✓) | 310.6 | 10.15 (-0.80 ± 0.09 ✓) | 304.5 | 18.38 (-1.58 ± 0.11 ✓) | 297.6 |

## 11. Captured share vs headroom

Captured share of a metric = the metric summed over a policy's top-k pages / its total, from each campaign's signals (C_cal and M are that campaign's own; H is the trace). Linear fit of measured headroom on captured share over every placed policy (H, C_proxy, M, C_cal, C_TOR) x budget (1/5/10%) x configuration (105 points, each the mean over that configuration's campaigns: c1-c4 main, c1-c3 others). Also: the fit over all 345 per-campaign points, and the per-configuration fits (15 points each).

| Captured share of | R² (all configurations) | Slope | R² (per-campaign points) | R² per configuration: mean (min-max) |
|---|---|---|---|---|
| C_cal | 0.976 | 0.904 | 0.975 | 0.989 (0.978-1.000) |
| M | 0.954 | 0.885 | 0.956 | 0.952 (0.930-0.999) |
| H | 0.819 | 0.688 | 0.820 | 0.828 (0.668-0.934) |

## 12. Ranking noise

Split-half Jaccard of the top-k (binomial halves of each page's samples, seed 0) and the mean PEBS samples on the marginal pages (last 10% of the top-k), c1-c4. c1 sampled at a coarser period (SIFT 400 vs ~218 in c2-c4), so its counts are lower; the range shows it.

| Index | Signal | Cutoff | Split-half Jaccard | Marginal samples (mean) | Range over campaigns |
|---|---|---|---|---|---|
| SIFT main | C_cal | 1% | 0.751 ± 0.023 | 112.8 ± 17.6 | 65.7-145.6 |
| SIFT main | C_cal | 5% | 0.466 ± 0.021 | 141.5 ± 17.5 | 89.2-159.9 |
| SIFT main | C_cal | 10% | 0.488 ± 0.022 | 125.2 ± 15.6 | 78.5-141.1 |
| SIFT main | M | 1% | 0.261 ± 0.019 | 165.0 ± 20.2 | 104.3-185.7 |
| SIFT main | M | 5% | 0.381 ± 0.024 | 137.3 ± 17.0 | 86.4-154.8 |
| SIFT main | M | 10% | 0.451 ± 0.022 | 123.1 ± 15.3 | 77.3-138.8 |
| GIST main | C_cal | 1% | 0.845 ± 0.001 | 898.1 ± 1.6 | 893.6-900.9 |
| GIST main | C_cal | 5% | 0.852 ± 0.000 | 491.4 ± 0.4 | 490.4-492.4 |
| GIST main | C_cal | 10% | 0.857 ± 0.000 | 347.0 ± 0.3 | 346.4-347.7 |
| GIST main | M | 1% | 0.814 ± 0.002 | 849.1 ± 0.4 | 848.1-849.9 |
| GIST main | M | 5% | 0.850 ± 0.000 | 490.6 ± 0.4 | 489.9-491.6 |
| GIST main | M | 10% | 0.858 ± 0.000 | 347.3 ± 0.2 | 347.0-347.8 |

## 13. PEBS validation

c1-c4. Sampled/counted = N x samples / n vs the remote-DRAM load count; split-half Spearman of M (binomial halves) and its Spearman-Brown correction.

| Index | Sampled / counted | Split-half Spearman | Spearman-Brown | Period c1 / c2 / c3 / c4 |
|---|---|---|---|---|
| SIFT main | 0.972 ± 0.004 | 0.8935 ± 0.0130 | 0.9436 ± 0.0074 | 400 / 219 / 217 / 219 |
| GIST main | 0.959 ± 0.003 | 0.9770 ± 0.0000 | 0.9884 ± 0.0000 | 200 / 200 / 200 / 200 |

## 14. Zipf request repeats

Share of the 10k evaluation requests that exactly repeat a training request (same group and member, hence the same vector), from the workload parameters (recomputed; matches the workload manifest). Also the share of requests that repeat an earlier request within the same sequence.

| s | Eval requests also in training | Repeats within eval | Repeats within training | Distinct eval requests |
|---|---|---|---|---|
| 0.6 | 32.28 % | 3.96 % | 20.62 % | 9,604 |
| 0.8 | 48.11 % | 13.85 % | 35.78 % | 8,615 |
| 0.99 | 64.92 % | 31.45 % | 55.09 % | 6,855 |

## 15. Pooled SIFT main (follow-up, outside the aggregate)

results/campaigns/pooled/sift_r90: M_pool and C_cal_pool from the c1-c4 PEBS samples summed per page (no new PEBS runs; C_cal_pool uses the c1-c4 mean w(a)); H, M and C_cal are c4's lists. 20 interleaved rounds in two batches of 10 (round seeds 3000-3009 and 3010-3019). Difference vs H paired within rounds, SE across rounds, ✓ = |difference| > 2 SE. "All runs" keeps every run (µs = its mean latency); "excl. 2 outliers" drops round 6 C_cal_pool 10% (175.3 µs; its other rounds 170.9-171.2) and round 17 H 5% (177.6 µs; its other batch-2 rounds 174.3-174.7). Without the H run, round 17 has no H reference at 5%, so the 5% differences use 19 rounds; C_cal_pool 10% uses 19.

| Policy | 1% all runs | 1% µs | 1% excl. 2 outliers | 5% all runs | 5% µs | 5% excl. 2 outliers | 10% all runs | 10% µs | 10% excl. 2 outliers |
|---|---|---|---|---|---|---|---|---|---|
| H (c4) | 2.53 | 178.3 | 2.53 | 9.65 | 174.8 | 9.98 | 17.30 | 171.0 | 17.30 |
| C_cal (c4) | 3.32 (+0.79 ± 0.16 ✓) | 177.9 | 3.32 (+0.79 ± 0.16 ✓) | 10.01 (+0.36 ± 0.34) | 174.6 | 10.01 (+0.06 ± 0.16) | 16.87 (-0.43 ± 0.07 ✓) | 171.2 | 16.87 (-0.43 ± 0.07 ✓) |
| C_cal_pool | 3.56 (+1.03 ± 0.15 ✓) | 177.8 | 3.56 (+1.03 ± 0.15 ✓) | 10.24 (+0.59 ± 0.35) | 174.5 | 10.24 (+0.27 ± 0.14) | 16.68 (-0.62 ± 0.44) | 171.3 | 17.08 (-0.19 ± 0.10) |
| M (c4) | 1.80 (-0.73 ± 0.14 ✓) | 178.7 | 1.80 (-0.73 ± 0.14 ✓) | 8.36 (-1.29 ± 0.32 ✓) | 175.4 | 8.36 (-1.58 ± 0.14 ✓) | 15.47 (-1.83 ± 0.09 ✓) | 171.9 | 15.47 (-1.83 ± 0.09 ✓) |
| M_pool | 2.05 (-0.48 ± 0.14 ✓) | 178.6 | 2.05 (-0.48 ± 0.14 ✓) | 8.54 (-1.11 ± 0.32 ✓) | 175.3 | 8.54 (-1.41 ± 0.12 ✓) | 15.80 (-1.50 ± 0.13 ✓) | 171.7 | 15.80 (-1.50 ± 0.13 ✓) |

Pooled split-half Jaccard (c1+c2 vs c3+c4): M_pool 0.45 / 0.58 / 0.64; C_cal_pool 0.88 / 0.64 / 0.67 at 1 / 5 / 10%.
