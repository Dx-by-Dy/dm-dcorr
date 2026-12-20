# K6. Parity

Done: `b9afa8f`, `c6ae1bb`, `c9a0aed`, `f107166`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K6 [full] GF(2^8) and the Cauchy code; parity entries with an accumulated delta; the old data read and verified at the
  write back of data; the CRC of parity from the physical place; parity bits in the bitmap; streets no longer than a
  column. Tests: Python recomputes the parities from the lower device. The user's choices of 2026-12-03: the code
  defined as D38 (polynomial 0x11d, generator 2, x_i = i for parity, y_j = m + j for data, a_ij = (x_0 + y_j) /
  (x_i + y_j) so the first row is ones, a product table of 256 x 256 built at load), the same definition written
  independently in Python for the tests; K6 split in K6a (the code, parity slots with their CRC, metadata and bits,
  whole stripes recomputed from all members, no parity entries; Python checks the parity on the lower device) and
  K6b (parity entries with deltas, the reserve, RMW and the recompute after failures, D37 points 2-7), one commit
  each. Without the log until K7 a crash may leave parity stale unmarked: acceptable, nothing reads parity before K9.
  The reserve of parity entries: m entries of the cache per device (the user's choice of 2026-12-03); a larger one,
  for several stripes written back at once when the cache is full, goes to TODO_OPTIMIZATION.md in K6b.
  K6a as agreed on 2026-12-03 after reading the write back (the first split had no parity entries, but a parity write
  needs the whole protocol of the metadata, so): parity through parity entries holding a whole parity, the reserve of
  m in K6a already; at each write back of data a stripe operation over the gathered range: wait for jobs in flight on
  its stripes, read the same range of the other k - 1 data columns from the device with their CRCs (a clear bit is
  zeros), overlay the new data, compute the m parities into parity entries, send the data streets then the parity
  streets; in batches of stripes when free entries are short, at least one. Members only from the device (dirty
  members from the cache come with K8). Failures minimal in K6a: a member that fails its CRC or its read leaves the
  parity of its stripe stale and the data is written (D37 point 7); a failed write of data leaves the parity stale
  until its retry recomputes; a failed write of a parity entry drops the entry; all counted. Discard leaves parity
  stale until K10, the tests of parity skip it. The table is refused when m >= the entries of the cache (only the
  smallest pools). D38 written.
  K6a state (2026-12-03): code in src/gf.c (tables at load), layout helpers (layout_member_slot, layout_slot_parity,
  layout_crc_sector replaces layout_data_logical), the stripe operation in writeback.c (cache_write_back_stripes,
  cache_stripe_compute, cache_take_parity, cache_stripes_busy over job->active and stripe keys), the reserve in
  cache_take_entry, failed parity entries dropped in cache_finish_entry, counters stripe_ops and stale_stripes (29
  counters), `streets` counts data streets only. tests/test_parity.py (10 tests) with the code of D38 in harness.py;
  make_stack takes columns, parity_columns, group_sectors. Positive controls done: coefficient (8 of 9 fail), other
  columns ignored (5 of 9), parity CRC seed off by one (9 of 9). Docs updated (ARCHITECTURE section Parity, glossary
  Code and Stale stripe, D-statuses, TESTS, TODO, README). First not-slow run: 13 old tests broke on parity, fixed:
  crash tests count settles of parity slots whose copies a crash left different (harness.parity_copies_differ);
  test_metadata reads +1 (the partial chunk is read for parity), pinned-areas test puts each chunk in its own
  stripe (a parity slot written twice between flushes takes a barrier and writes the trailing copy); test_data and
  test_superblock check the parity slots instead of zeros. Trap found: a batch of 128 stripes cut a street at 128
  chunks without the cut at a metadata block border -> batch now cut back like a street (cache_write_back_stripes).
  Not-slow after fixes: 431 passed, 1 skipped. -s run found: (1) a hang with m=6: the pressure thresholds counted
  over all 8 entries, never reached above a reserve of 6 -> cache_start_free/cache_stop_free over the entries above
  the reserve, test_writes_beside_a_large_reserve_find_the_worker_under_pressure (fails at 20.6 s on the old code);
  (2) 10 tests break on 2 metadata areas, as a write back pins 1+m regions -> crowded flush each time (shown by a run
  with 8 areas); (3) a street cut by a batch of 2 stripes; (4) 64 columns thrash metadata. User: mark normal_pools
  if the tests are not weakened (2026-12-03) -> done. deploy/vm.sh check clean (checkpatch else-after-brace fixed).
  User also: D38 gained the bit-matrix option (and ECC); TODO gained turning off functions the stack has (m = 0);
  the cost budget waits for the baseline; TODO and TODO_OPTIMIZATION gained "Kinds of drives" (stage 2).
  Final runs of K6a: -s not slow 400 passed, 33 skipped (+1 case of 32x25% marked normal_pools after the run, rerun
  alone); not slow 431 passed, 2 skipped; check clean. Waiting for the user's review of the diff; full run at the
  end of K6.
  K6b as proposed on 2026-12-03: RMW of data with deltas added at completion (D37 point 3), parity entries that stay
  in the cache gathering deltas, written back by RMW of the parity (point 4), the stripe operation of K6a only for
  the resync after failures (points 6-7, a RAM xarray of stripes to resync). The user's choices: a flush writes back
  the parity entries too, for now; K6b split into K6b1 (RMW and deltas) and K6b2 (failures and the resync). Open:
  a separate pool of parity entries (the user's idea) instead of the reserve, with a pending page per entry.
  The user's choices of 2026-12-03 for K6b1: a separate pool of 8 MiB (1024 entries of two pages), m entries on the
  smallest pools, 72 MiB per device in all; the model first (DataEntries/ParEntries, mutation parity-from-data-entries;
  rmw-during-recompute now caught by NoGarbage, 11 of 11 caught); D37 point 2 rewritten; minimal resync in K6b1 (marks
  in a RAM bitmap, not an xarray: a discard of a whole device would need hundreds of MiB, and no allocation under the
  spinlock), the stripe operation at the next write back of a member; counters rmw_chunks, rmw_parity, parity_waits
  (32). K6b1 state: code done, check clean, test_parity 14 tests, controls done (coefficient 12/13, no old-data CRC
  1/13, discard unmarked 2/13, all by stripe op 5/13, no parity write back in the pool wait: hang); bugs found by
  runs: mask of new parity entries, cut of batches, dirty without parity. Final runs: -s not slow 400 passed, 35
  skipped (2 fixed after: age test waits for parity, border street test normal_pools); not slow 434 passed, 1 skipped
  (1 fixed after); TLC all configs passed (M1 4.33M, M2 106M 389 s, S2 25.2M, Faults 33.8M, Live 8.67M, Sim 200k),
  11/11 mutations caught; check clean. Committed as c6ae1bb on 2026-12-03. Next: K6b2, then the full run of K6.
  K6b2, the user's choices of 2026-12-03: the resync at each flush (and suspend), not by a worker of its own (a
  passive background worker after the baseline, in TODO_OPTIMIZATION); a stripe with all data bits clear gets its
  parity bits cleared, not zeros written; a second RAM bitmap of stuck stripes (may be optimized later); the gauge
  resync_pending (33 counters). State: code done (batch kinds RMW/OP/PLAIN, cache_stripes_ready, the op by slots,
  cache_resync_marked, cache_clear_region with mark), check clean, test_parity 19 tests (5 new, the stale test
  renamed and extended), 6 controls caught. Trap: dm-flakey error_writes fails the empty flushes of the lower
  device too, so a flush fails while it is loaded. Found by the not-slow runs and fixed: cache_suspend raced the
  resync (WARNs in metadata_drop and metadata_cache_destroy), now it flushes the worker and waits for its jobs
  before cancelling it; the discard test reads 1 + parity_columns metadata blocks; the failed parity write test is
  normal_pools (crowded areas sync first, and that flush fails); WRITE_BACK_SECONDS 3 -> 5 (parity entries age a
  second time). Final runs: -s not slow 405 passed, 36 skipped; not slow 440 passed, 1 skipped; check clean; TLC not
  rerun (model unchanged). Committed as c9a0aed on 2026-12-03. Next: the full run of K6, then K6c.
  Traps: a parity entry must have mask 0xff (cache_gather zero-fills out of the mask); dirty in the status counts
  parity entries now, so wait_for_write_back waits for them.
- K6c the move of the parity code out of src/writeback.c (1972 lines at K6b1) into a new src/parity.c, the user's
  choice of 2026-12-03: the parity pool, the settle of parity entries and the marks for resync (now in cache.c),
  read-modify-write of data, the stripe operation, the write back of parity entries, the wait for a batch;
  writeback.c keeps the jobs, the streets and gather, the worker. A move only, no change of behaviour, its own
  commit after K6b and before K7; checked by `git diff --color-moved`, deploy/vm.sh check and the not-slow run.
  State: done in a worktree during the full run of K6, which was killed before any result: src/parity.c 1131
  lines (cache.c 1046 -> 920, writeback.c 2163 -> 1170); cache_stripes_busy, the job end and the streets stay in
  writeback.c and lose static; the allocation of the pool stays in cache_create. Removed and added lines match but for
  static, includes and indentation; vm.sh check clean. Committed as f107166 on 2026-12-03 (fast-forward, worktree
  removed), at the user's word. The full run of K6 now runs on f107166, covering K6c too.
  Full run of K6 on f107166: ordinary 481 passed, 1 skipped, 46 min, debug_locks 1, no devices left. Smallest: HANG
  (over 600 s) in test_ext4_survives_a_crash_at_any_flush, not a deadlock (no D tasks, no busy workqueues). Measured
  alone: ordinary 62 flushes, 105 FUA, 89 points, 112 s; smallest 1843 flushes, 805 FUA, 20184 log entries, 2045
  points at ~9.5 s each (~5.4 h). Cause believed: a stripe write back takes more metadata areas than the 2 of the
  smallest pools, so crowded flushes at almost every street (crowded_flushes not looked at; to confirm). Fix, the
  user's choice: of more than 100 points check 45 spread evenly (CRASH_POINTS_LIMIT/SAMPLE); TESTS row updated.
  Smallest rerun in full: HANG in test_file_survives_a_remount[ext4], sync of 128 MiB killed after 120 s and stuck
  in D; not a deadlock: the driver went on and finished (dirty 0, 33213 chunks), ~150 chunks/s, crowded_flushes =
  3 x rmw_chunks exactly (2 areas, data + 2 parity regions), parity_waits about the same (pool of m = 2). The user's
  choice: scale down the data of the slow tests on the smallest pools (POOLS.small_pools), not the driver. Measuring
  all slow tests on -s with SLOW_TEST_SECONDS 3000 and run timeout 1800 (temporary, in tests/conftest.py and
  tests/harness.py, restored since), --durations=0: stopped at a HANG in test_fio parallel[4k] (8 x 32 MiB, fio
  killed at 300 s); test_filesystem gave E in teardown for both (likely hung-task reports, sync over 30 s); test_cache
  and test_crash slow passed. Fix: pool_mib() in harness.py, 16 times less data on the smallest pools, for
  test_filesystem FILE_MIB, test_fio single and parallel sizes, test_lifecycle LOAD_MIB and SUSPEND_LOAD_MIB;
  TESTS en/ru (Pools paragraph, remount row). Full smallest run: HANG in the setup of
  test_reads_and_jobs_in_flight_stay_under_the_limit, dd of 32 MiB through dm-delay at ~1 chunk/s (metadata reread
  through the 100 ms delay after each crowded flush). Fix: slow_reads writes with no delay and reloads dm-delay with
  it after; LIMIT_READ_MIB = pool_mib(32). Passes on both pools; test_memory and test_lifecycle slow on -s 5 passed.
  Full smallest run from a fresh boot: 446 passed, 36 skipped, 1:04:15, debug_locks 1, no devices left. Slowest:
  crash at any flush 491 s, cache wait for free entries 292 s, crash after each fsync 4k 163 s, fio parallel[512]
  127 s. Full run of K6 done (ordinary on f107166 before the test fixes, which change nothing there but the
  slow_reads reload, checked alone on ordinary). Test fixes committed as 00b7da0; next T1.
