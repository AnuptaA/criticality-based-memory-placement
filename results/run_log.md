# Run log

- 2026-12-04 13:26–13:36 setup (`tools/setup.sh`) on commit 9209885: OK. Host: 2x Xeon Gold 6142, 2 NUMA nodes, Linux 5.15.0-203. DATA_ROOT=/mydata. SIFT index (64 threads, 21.9 s) recall@10 0.8075/0.9675/0.9974 at ef 16/64/256. GIST1M downloaded and size-checked. Machine settings verified (THP never, numa_balancing=0, paranoid=-1, governor performance).
- 2026-12-04 13:36–13:38 tests (`tests/run_all.sh`): 15 passed, 0 failed, 0 skipped (server halves of T5/T6/T7/T8/T11 included; T8 CV local 0.08%, remote 0.03%).
- 2026-12-04 13:38 dry run (`exp/run_all.sh --dry-run --start 13:38`): SIFT main 16:11, GIST main 19:27, full campaign c1 22:21 (plan includes a 35-min setup slot).
