# Data rescue (2026-12-08)

The node's `/mydata` is not preserved. Before it expired, everything needed to recompute the
results was copied into the repo.

## Already in the repo (derived, gzip CSV / JSON)

Under `results/campaigns/<campaign>/<config>/`, for c1-c4 × 8 configs, `core/c1..c4`, `pooled`, `smoke`:
- `signals.csv.gz`: per-page array, n_nodes, H, C_proxy, PEBS samples, M, C_cal, C_TOR (C_core in `core/`)
- `signals.manifest.json`: w per array (calibration), period, nq, universe, layout
- `pebs_pages.csv.gz`: per-page PEBS sample counts and data-source breakdown (identical to `pebs/remote_miss.pages.csv`)
- `placement_runs.csv`, `calib_runs.csv`, `counters.csv`: per-run timing and counters
- `tor.csv`, `tor_arrays.json`: TOR values (Latency_rem)
- `out/*.csv`: budget split, per-access value, cost per miss, misses per access, headroom, latency, rank agreement and the other analysis outputs
- `results/campaigns/core/counters/<config>/{counters.csv,out/w_core.csv}`: w_core inputs and values
- `results/csv/*_by_campaign.csv`: the aggregate tables the figure scripts (`analysis/figures/`, branch figures) read. They read only `results/`, never `/mydata`.

## Added by this rescue: `results/rescue/`

Raw run records from `/mydata/campaigns/<campaign>/`, as tar.gz. These include every per-run JSONL
(placement, calibration, counters, gates g5), page lists and their manifests, TOR raw files,
PEBS `remote_miss.nodes.csv`/`layout.json`, and step logs.
Excluded: `*.perf.data*`, `signals.csv` (in the repo as `signals.csv.gz`) and `pebs/remote_miss.pages.csv` (in the repo as `pebs_pages.csv.gz`).

| file | content |
|---|---|
| `raw_c1.tar.gz.part00..01`, `raw_c2…`, `raw_c3…` | c1-c3, split at 45 MB: `cat raw_c1.tar.gz.part* > raw_c1.tar.gz` |
| `raw_c4.tar.gz`, `raw_core.tar.gz`, `raw_pooled.tar.gz`, `raw_smoke.tar.gz` | same, unsplit |
| `aux_indegree_tracemeta.tar.gz` | `prep/graph_*/indegree0.npy` (read by `exp/analysis.py` hub check), `traces/*/{layout,manifest}.json` |
| `raw_core_diag.tar.gz` | batch-effect diagnostic run records (core/diag, SIFT r90) |
| `SHA256SUMS` | checksums of the files above |

## Left only on /mydata (lost when the node expires)

- Raw PEBS dumps `*.perf.data*` (~54 GB). Their per-page and per-node reductions are saved.
- Access traces `traces/<config>/*.npy` (~82 MB each; regenerable from index + query set with the trace step).
  Only `layout.json` and `manifest.json` are saved. The `exp/analysis.py` steps that read the trace layout
  or arrays (trace validation) cannot be rerun without regenerating the traces. Their outputs are saved in `out/`.
- Indexes, datasets and prep (`/mydata/indexes` 4.4 GB, `/mydata/data` 6.5 GB, `/mydata/prep` except indegree0): inputs, regenerable from the public datasets with the build scripts.
- The FAISS build tree (`/mydata/faiss`).
