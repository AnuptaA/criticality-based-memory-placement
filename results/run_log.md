# Run log

- 2026-12-04 13:26–13:36 setup (`tools/setup.sh`) on commit 9209885: OK. Host: 2x Xeon Gold 6142, 2 NUMA nodes, Linux 5.15.0-203. DATA_ROOT=/mydata. SIFT index (64 threads, 21.9 s) recall@10 0.8075/0.9675/0.9974 at ef 16/64/256. GIST1M downloaded and size-checked. Machine settings verified (THP never, numa_balancing=0, paranoid=-1, governor performance).
- 2026-12-04 13:36–13:38 tests (`tests/run_all.sh`): 15 passed, 0 failed, 0 skipped (server halves of T5/T6/T7/T8/T11 included; T8 CV local 0.08%, remote 0.03%).
- 2026-12-04 13:38 dry run (`exp/run_all.sh --dry-run --start 13:38`): SIFT main 16:11, GIST main 19:27, full campaign c1 22:21 (plan includes a 35-min setup slot).
- 2026-12-04 13:39:14 [smoke] run_all start: scope smoke, 13 steps
- 2026-12-04 13:39:14 [smoke] start gt:sift (class A, est 1 min)
- 2026-12-04 13:39:14 [smoke] start graph:sift (class A, est 1 min)
- 2026-12-04 13:39:16 [smoke] done graph:sift in 0.0 min (est 1)
- 2026-12-04 13:40:44 [smoke] WARN gt:sift at 1.5 min exceeds 1.5x its estimate (1 min)
- 2026-12-04 13:42:14 [smoke] KILL gt:sift at 3.0 min (3x estimate 1 min)
- 2026-12-04 13:42:14 [smoke] FAILED gt:sift (rc -9) after 3.0 min; log results/logs/smoke/gt_sift.log
- 2026-12-04 13:42:14 [smoke] skipped (dependency failed): analysis:sift_r90, calib:sift_r90, counters:sift_r90, ctor:sift_r90, ef:sift_r90, figures, g5, pebs:sift_r90, place:sift_r90, signals:sift_r90, trace:sift_r90
- 2026-12-04 13:42:14 [smoke] run_all finished: 1 failed, 11 skipped
- 2026-12-04 13:55 fix (exact ground truth): `gt:sift` was killed by the time guard in the smoke run (reached 8192/10000 queries in 3 min). Cause: OpenBLAS's own thread pool on top of 64 OpenMP threads oversubscribed the cores (2,048 SIFT queries: 68 s default vs 9.5 s with OPENBLAS_NUM_THREADS=1). `exp/workloads.py` now runs `knn_exact` with OPENBLAS_NUM_THREADS=1 (exact kNN only; timed binaries unchanged). T12 extended to check the environment. tests/run_all.sh: 15 passed, 0 failed.
