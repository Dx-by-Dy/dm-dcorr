# K7. The log of dirty stripes

Done: `fe49b30`, `b91dace`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K7 [full] the log of dirty stripes and the resync after a crash; crash tests with `dm-log-writes`.
  The user's choices of 2026-12-05: K7a a move of the code common to the blocks of both bitmaps out of
  src/written.c into src/bitmap.c, no change of behaviour, own commit (as K6c); K7b the log (src/stripe_log.c,
  prefix stripe_log_, roles DCORR_DIRTY_LEAD/TRAIL, empty valid blocks at the format) and its tests. The resync of the
  stripes the log marks runs at once after the first resume, by the worker, without waiting for a flush from above.
  The marks are taken at every first resume of a table, not only after a crash (D37 point 9 reworded): stuck stripes
  survive a reload. The model is not extended with two copies and torn writes for now; crash tests with a torn copy
  instead. New term "dirty stripe": a stripe whose bit is set in the bitmap of dirty stripes, in RAM or on the device.
  Defaults presented and not objected to: a failed set fails the jobs of its stripes without I/O (as after a failed
  barrier sync); a failed clear leaves the block to be rewritten at the next sync; a block invalid in both copies
  marks all its stripes and is rewritten at the first sync; counters log_writes, log_errors (35).
  K7a state (2026-12-05): src/bitmap.c and bitmap.h, struct bitmap_blocks (prefix bitmap_blocks_, as bitmap_ is the
  kernel's), embedded in struct written_map: CRC and check of a block, the sector of a copy (offsets now fields),
  the choice of a copy, the writes of both copies and their end; written.c keeps the bits by slot, the read of the
  headers, take over and the wrappers written_write_first/second/abort. Messages and counters unchanged. Check clean;
  farm not slow 827 s: 440 passed 1 skipped, 405 passed 36 skipped, lockdep on in 6 VMs. No doc names written.c.
  Committed as fe49b30 on 2026-12-05.
  K7b design notes: the set goes per street in cache_write_back_chunks, after cache_prepare_street, before
  cache_submit_job (all data and parity writes pass there; a failed set drops the street like a failed sync); the
  clear at the sync after step 2, its first copies written with the trailing metadata of step 4, the second ones
  with FUA after that flush; busy stripes from a walk of the tree of entries and the parity pool, plus resync and
  stuck; one header read for both bitmaps; a flag that makes the worker run cache_resync_marked after a resume with
  marks from the log.
  K7b state (2026-12-05): code done: roles DCORR_DIRTY_LEAD/TRAIL, dcorrsetup writes empty log blocks, struct
  bitmap_kind (name, roles, rewrite_invalid) and counter pointers in bitmap_blocks, one loader for both bitmaps
  (bitmap_blocks_load_once, one read per header; written_load_once gone), src/stripe_log.c (set with FUA first copy
  waited, second async; clear; write_first/second at the sync; wait), cache_resync_logged at preresume (every first
  resume, writable tables only, resync_due makes the worker resync without a flush), cache_clear_log in the sync
  (busy scratch bitmap from a walk of the tree), set per street in cache_write_back_chunks before the job, the sync
  waits for the second copies of the log first; counters log_writes, log_errors (35). Tests: tests/test_log.py (8),
  test_crash.py +2 (LogCovers over an in-memory replay, resync after a crash); LowerView and Image moved to
  harness.py; test_a_second_crash_after_one_between_the_copies reworked (the resync at resume settles the parity;
  barrier or crowded flush on the smallest pools). Not slow on the farm before that fix: only that test failed.
  Docs en/ru done (ARCHITECTURE sections Bitmap of dirty stripes and Log of dirty stripes, glossary Dirty stripe,
  D32 in force, D37 point 9 reworded, TESTS 492, TODO, TODO_OPTIMIZATION walk under the lock, READMEs 35 counters
  and 492 tests, the README count was stale at 409). Mutations done, 9 of 9 caught (table in TESTS): the clear that
  ignores the entries of the cache only on the smallest pools (no sync between data and parity on the ordinary
  ones); the invalid block made read only only once the message was checked whole (the clears rewrite it anyway).
  check clean after the last change of src/. Full farm run of K7b (2026-12-05, 1471 s): ordinary 491 passed, 1
  skipped; smallest 454 passed, 37 skipped, 1 failed: test_ext4_survives_a_crash_after_each_fsync[4k blocks], as
  dm-log-writes ran out of its 128 MiB log (the syncs of the smallest pools now write the log too); LOG_MIB 512, the
  slow crash tests rerun on both pools: 3 + 3 passed (the 4k case 224 s on the smallest), lockdep on in all 6 VMs.
  Committed as b91dace on 2026-12-05 after the user's review.
  Traps after the mutations of K7b: durations.json holds the durations of the 10 tests of the log under mutations
  (the full run of K7b overwrites them); runs/latest points at a mutation run, so no `run --failed` before a real run.
