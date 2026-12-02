G0 check (pass). remote/local ratio at ef 64: 1.390
New runs: faiss_lib=/users/Anupta/faiss/install-clean/lib/libfaiss_avx2.a, simd_level=AVX2

Per (placement, ef): mean latency (us), CV:
- local ef=16: 80.3 us, CV 0.09% (n=3)
- local ef=64: 224.6 us, CV 0.07% (n=3)
- local ef=256: 746.2 us, CV 0.13% (n=3)
- remote ef=16: 110.6 us, CV 0.13% (n=3)
- remote ef=64: 312.3 us, CV 0.02% (n=3)
- remote ef=256: 1029.5 us, CV 0.05% (n=3)

Old c6420 baseline vs new (information only, not a gate; old runs linked libfaiss.a, probably without AVX2 kernels, and bound all process memory):
- local ef=16: old 86.6 us, new 80.3 us (0.93x)
- local ef=64: old 247.4 us, new 224.6 us (0.91x)
- local ef=256: old 860.8 us, new 746.2 us (0.87x)
- remote ef=16: old 121.9 us, new 110.6 us (0.91x)
- remote ef=64: old 353.9 us, new 312.3 us (0.88x)
- remote ef=256: old 1200.8 us, new 1029.5 us (0.86x)
