# K10f. Chunks interleaved by stripes

Done: `f24f185`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

  K10f STATE (2026-12-12, not committed): D45 in the driver (dcorr_chunk_slot / dcorr_slot_logical / dcorr_unit_left,
  superblock field interleave_chunks at 160, crc at 168, dcorrsetup --interleave, discard and dcorr_refused cut by
  units, io_opt = k x min(u,R) x 4 KiB); tests: harness INTERLEAVE = 128 ordinary, 1 on the smallest pools (the user's
  idea: u = 1 stresses the smallest pools), marker region_order (autouse fixture default_interleave monkeypatches
  harness.INTERLEAVE to REGION_ORDER = 1024) on 18 tests and test_metadata.py whole; 21 new cases; bitmap_place by
  slot; farm.py --failed bug fixed (it read runs/latest after pointing it at the new run). Trap: in groups of 16 MiB
  R = 116 < 128, so the ordinary pools see the old order there; only u = 1 (smallest) and groups >= 64 MiB differ.
  Mutations (run 20261212-212647-mutate) 4 of 4 caught on both pools. Fresh not slow 20261212-213357: 569 + 1 skipped,
  518 + 52 skipped, lockdep on. slow 20261212-215201: all but test_reads_and_jobs_in_flight_stay_under_the_limit on
  the smallest (u = 1 spreads a run over 30 regions, 2 metadata areas), marked region_order, passed on both alone.
  Docs done (D45 in the code, ARCHITECTURE, DIAGRAMS line, TESTS, DEPLOY, README, ECC, TODO); counts 611 / 570.
  Matrix DONE 2026-12-13 02:25: ~/.cache/dcorr-cost/2026-12-12-k10f (8 default with u = 128, plus 30+2/1G/0/1024,
  4+2/1G/0/1024); tables in /tmp/cost-k10f.txt (report). x seq first/rewrite/fsync: 30+2/1G/0 1.31/1.28/1.17,
  30+2/1G/m 1.74/1.96/1.74, 30+2/32M/0 1.34/1.31/1.16, 30+2/32M/m 1.73 unchanged, 4+2/1G/0 3.11/3.10/2.73 (NO gain),
  4+2/1G/m 2.36/2.36/2.10, 4+2/32M/0 3.10/3.09/2.81 (NO gain), 4+2/32M/m 2.04/2.02/2.04; u = 1024 3.11 (control).
  Rand unchanged. Distances seq D=0 grew (30+2/1G/0 median 20 -> 79 ms, p90 153 -> 780). Numbers written (user
  2026-12-13) into TODO_OPTIMIZATION (Parity table, SSD item), D45 "Measured", ECC note.
  4+2 D=0 anomaly, the user's request of 2026-12-13 to find out: rmw_parity 1048064 = 2 x chunks, parity_waits 1951
  (31 at 30+2). Cause by the code: cache_gather (writeback.c) joins neighbouring dirty slots of a column up to 1024
  in a region; with D45 the units j, j+1, ... of a column are neighbours, so one gather takes column 0 far ahead
  (cache starts at 50% = 8192 chunks, 8192/k per column: 4+2 ~2048 stripes > the 512 stripes of the pool at m = 2;
  30+2 ~273 fits), the pool fills, parity_waits writes entries of one delta each. Check without changing the driver:
  /tmp/k10f-gather (8+2/1G/0, 20+2/1G/0, seq, 1 GiB): predicted 8+2 no gain, 20+2 (~410) gain.
  Check DONE: 8+2 3.09/3.08 (rmw_parity = 2 x chunks), 20+2 2.00/1.74, as predicted. User 2026-12-13: fix, test,
  matrix again whole. FIX: cache_gather bounds a gather of data by its interleave unit (layout_unit_first new in
  layout.h; parity gathers unbounded). vm.sh check clean. New test test_a_write_in_a_row_gathers_the_deltas_of_whole_stripes
  (normal_pools, 4+2/64M, R = 868, 6 units = 768 stripes): 1536 rmw_parity with the fix, 6144 with the fix broken
  in the VM copy (--no-sync) -> fails. Docs: TESTS (23 in test_parity, row, control table), ARCHITECTURE Parity, D45
  (Measured + In the code), TODO_OPTIMIZATION (cause, fixed), ECC note (to update after the matrix: 4+2 still 3.1).
  Farm not slow DONE 20261213-111446: ordinary 570 passed + 1 skipped, smallest 518 + 53 skipped, lockdep on all 6;
  counts 612 / 571 / 53 skipped written in TESTS and README. Matrix again DONE 2026-12-13 (rc=0):
  ~/.cache/dcorr-cost/2026-12-13-k10f-gather, tables /tmp/cost-k10f-gather.txt. x seq first/rewrite/fsync:
  30+2/1G/0 1.13/1.12/1.17, 30+2/1G/m 1.73/1.72/1.73, 30+2/32M/0 1.11/1.13/1.16, 30+2/32M/m 1.73/1.72/1.73,
  4+2/1G/0 1.64/1.66/1.61, 4+2/1G/m 2.08/2.07/2.08, 4+2/32M/0 1.61/1.68/1.58, 4+2/32M/m 2.07; u = 1024 3.11 both.
  Paper 1.3 / 1.55: 30+2 better (parity 178 MiB vs 137 full), 4+2 near (1179 vs 1024). D=m higher than D=0: parity
  written once per 3 members at 30+2, per 2 at 4+2, not looked into (for K10g). Distances D=0 seq 25-419 ms (30+2/1G/0
  median 379 ms), D=m 17-62 ms. Numbers in TODO_OPTIMIZATION, D45, ECC. Traces 20261213-164223-trace: 93+1 skipped, 76+18 skipped, lockdep on. COMMITTED f24f185 (K10f done). NEXT: K10g.
  [local]
  Answer 2 (rebuild math, answers/rebuild-crc.md) checked on 2026-12-12, nothing changed yet, waiting for the user:
  arithmetic right (checked in /tmp/review2/check.py). Main point, true: CRC64 is linear and salt/place change only
  the affine part, so a wrong value passes iff the delta e has crc64_be(0, e) = 0; for data unrelated to the CRC
  2^-64 per candidate, for sectors that end with a CRC-64/ECMA non-reflected of their own bytes (any init/xorout)
  certain. Findings 1 (try with zeros, delta = data of X), 2 (stale tombstone kept as cache_zero_tombs skips a stripe
  marked again), 3 (two versions of Y with the same CRC after a crash) are real sequences, silent only with such
  deltas; 4 is a two-fault case that DiscardRebuild does not promise (Lost ∩ Tombs); 5 is 2^-64; 6 is D42 p.4 as
  designed. The model holds the CRC ideal. Max tries C(46,18) = 2.8e12 per sector: needs a bound for time anyway.
  Proposed: reword D42/D44 ("rejects" -> "except a CRC collision"), the CRC itself into D46 (keyed polynomial or a
  non-linear 64-bit hash), a bound on tries, a tombstone of a stripe settled since taken as zeros (RAM knows it).
  User 2026-12-12: nothing critical, only record the ideas. Recorded (uncommitted, with K10f): D44 "The CRC is
  linear" + points 2, 4 qualified, D42 model note, TODO_OPTIMIZATION CRC item and tries numbers, TODO.md item 4
  of "A rebuild fails in places...". docs/ru: add these at T5.
