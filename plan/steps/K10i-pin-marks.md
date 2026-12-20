# K10i, steps C, D and E: pin marks, a table read only, a failed pass

Done: `55c8b42`, `12628c2`, `00964a6`, `a55c15e`, `e0ad959`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

**NIGHT SESSION 2026-12-18/19 (AGREED, see memory night-models-cde): models of C, D, E in branch `models-cde` from `21df473`.**
Commits there without the user's look (one per step); the user reviews the branch in the morning, then `dev-correction` is
fast-forwarded. No `src/`, `tests/`, VM, farm, whole runs. C: pin marks (new term; `written`, `write_failed`, `zeroed` of an
area) kept over a failed suspend, handed to the next table as the bitmap (D27); variants V1 (fresh in the next table, its first
sync writes the trailing copies; to be committed if it passes) and V3 (trailing copies at the resume after its flush; numbers only);
each part of the marks dropped in turn must fail a cfg. D: a read only table (new term) writes nothing, marks stripes by the log in
RAM, returns rebuilt data; a decision of its own. E: the pass keeps its own flag of a failed write back; no decision. A hole: decide
myself, but write the decision into the final report. FINAL REPORT: below, "NIGHT REPORT". Progress after each commit here and in memory.
NIGHT REPORT, 2026-12-19 (branch `models-cde`, 3 commits on `21df473`; `dev-correction` untouched, nothing pushed):
- C `55c8b42` (D52, finding 70): pin marks (new term, glossary) kept by a suspend whose sync failed and handed to the next table
  as the bitmap (variant (a), V1, as agreed). KnownForgotten -> TableForgotten.cfg; new TableDropped.cfg, TableLastFlush.cfg,
  SyncLastFlush.cfg; KnownLastFlush -> SliceLastFlush.cfg.
- D `12628c2` (D53, findings 38 and 62): a table read only marks its stripes by the log in RAM, settles nothing, gives what it
  rebuilds to the read alone. KnownReadOnly -> SliceReadOnly.cfg, KnownLostTrail -> SliceLostTrail.cfg (trace IX passes:
  38 closed too), KnownReadOnlyWrites deleted (same constants as SliceTables.cfg, which checks ReadOnlyKept now).
- E `00964a6` (finding 54, no decision as agreed): `ram.erred`, the pass remembers a failure; KnownRewritten -> SyncOverFailed.cfg.
- RUNS: after each step tlx on every cfg of the changed models, TLC = tlx on every changed cfg (31, 12, 22), all mutations
  (135, each caught), `--traces` passed (after C and E), check-docs: only the 3 known docs/ru problems. FINAL RUN ON HEAD
  `00964a6`: tlx on every cfg of slice, sync, table, copies, bitmaps passed (53 ordinary, 18 known faults found); mutations
  134 caught, 1 FLAKY: sync-without-the-first-flush (SyncOrder.cfg) breaks FlushKept and TrailAfterData at the same depth and
  the workers decide which is reported: missed 1 of 5 runs on `21df473` already, 3 of 4 on HEAD; no other sync cfg is steady
  (SyncNew always CrcKept, SyncLost passes, the others mixed). Not fixed: rerun it alone (trap 4 of B), or retarget with a cfg
  of FlushKept alone some day. Not run: VM, farm, whole runs of Parity (M2, S2...), nothing of the driver.
- MY DECISIONS (to confirm):
  1. HOLE in C: finding 70, two refused flushes (data dropped, then the trailing copy dropped by the refused last flush of the
     next sync), suspend, resume of the same table: old data without an error, D49 point 2 (TableLastFlush.cfg). Fixed by
     folding the fix of 45 into D52 as its point 3: a sync takes the marks off only once its last flush succeeds. That needed
     one more rule, found by the slice: a chunk whose entries wait to be zeroed takes the barrier (else the next sync zeroes
     the CRC of a write back after the discard; caught as Available on SliceLastFlush). So 45 is closed in the models too.
  2. A removal after such a suspend: the model counts the lost marks as lost entries in the history (RamLost); the destructor
     is to say how many (D52 point 1). Limit, as for the bitmap.
  3. What a reload gives the history for a member fresh by the handed marks follows the leading copy only (model of the
     history; without it a false alarm: the rebuild gave the newer value the history did not allow).
  4. The parity mark (psince) and the zero marks have no positive control within D49 (two faults with damage, two refusals,
     three changes tried): kept, as in the driver they are the marks of any slot; their mutations removed; said in D52.
  5. Five mutations retargeted (the text or the first invariant moved): no-barrier, sync-no-barrier (text);
     sync-no-barrier-after-a-clear now breaks both barriers of a discard (the zero barrier covers every discard of a chunk
     written); table-bitmap-not-written caught by TrailAfterData first; table-resumed-without-a-flush on TableFails.cfg.
     sync-status-not-told (text, E).
  6. FOR THE USER: with the marks kept, the same table resumed no longer needs the flush of D50 in the model (TableResumes
     passes without it); a reload, a new table and a restart still do. D50 not changed.
  7. Term "Table read only" (the docs already said "a table read only"), not "Read only table" as proposed.
  8. V3 (a sync first after the marks are handed over) passes, 2 to 5% fewer states, spares nothing: the zero marks wait for
     the bitmap anyway (in D52).
- NEXT IN THE DAY: the driver of C (D52: keep the marks over a failed suspend and hand them over, `metadata_unpin_all`,
  `written_take_over`; marks off after the last flush, `metadata_write_trails`; the zero barrier; the destructor's count), D
  (D53: `cache_settle_reads`, `cache_rebuild_chunk`, `cache_resync_logged` in a table read only), E (`cache_mark_dirty`,
  `cache_complete_flushes`), each with tests on the emulated drive that fail before, farm not slow, mutate, trace.
  Then the enumeration of faults, then point 3 (the order of the sync). docs/ru still behind (D52, D53 too).

**NOW (2026-12-19, after the night). START HERE IN A NEW SESSION.** Read the NIGHT REPORT above first: the models of C, D, E were
in branch `models-cde` (`55c8b42`, `12628c2`, `00964a6`); the user approved them and `dev-correction` is fast-forwarded to `00964a6`
(not pushed). DONE 2026-12-19 (see DRIVER REPORT), the user's word: the driver of C, D and E as ONE BATCH, AGREED: the store of pin marks
PREALLOCATED (32 records, 45 KiB a table; fix the cost in D52); commits into branch `models-cde` (several, without the user's look,
as in the night); a hole: decide myself and say it in the report ("DRIVER REPORT" below). Plan as presented: 0 Copies.tla +
CopiesTrace to D52 point 3 and the zero barrier; 1 tests on the emulated drive failing first (66, 70, 45, zero barrier, discard
before a failed suspend, removal count, read only with marks, 62, 38, 54 with a drive fault that waits); 2 C (store, hold at a
failed suspend, taken at area load, pinned only if the table may write, preresume loads the store, handover in dcorr_take_bitmap,
dtr count, marks off after the last flush, zeroed kept, barrier written||zeroed); 3 D (cache->read_only, gate shut||read_only,
marks by the log without the resync, flush from above = lower flush, ro tests untraced); 4 E (cache->erred); 5 runs and docs.
DRIVER REPORT:
- 0 `a55c15e` Copies.tla + CopiesTrace to D52 (marks kept to the last flush, handed over, held by the next table, zero barrier);
  CopiesLastFlush.cfg (two refused flushes dropping data or T, a reload, NO crash: with a crash it breaks by the known ack
  window 60/36); 4 mutations copies-pin-marks-*; the zero barrier has NO positive control in Copies (SyncZero puts the zeroed
  chunks into since, so they take the barrier anyway, unless L may not be written), tried 2 cfgs; new trace event MarksTaken
  (tlc.py: projection goes on from the old table, as TakeOver); ok-copies-taken-over rewritten (it encoded 66: settle of a
  fresh chunk), the old one is bad-copies-marks-not-handed-over; + ok/bad traces of the refused last flush. Runs: tlx all
  copies cfgs passed, TLC = tlx on all 12, mutations 138 of 139 caught (sync-takes-the-block flaky as known, 1 of 3 alone),
  traces 97 as expected, check-docs 3 known.
- TESTS written, all failing on today's driver for the reason expected (VM, 2026-12-19): tests/test_pin_marks.py (8),
  tests/test_read_only.py (3), tests/test_flush_errors.py (1). Not committed yet (with the driver).
- DRIVER of C, D, E written (not committed yet): metadata records `kept` (METADATA_AREAS, allocated with the cache),
  metadata_keep_marks (failed suspend), metadata_take_kept_locked (at load; pinned only if may_pin), metadata_load_kept
  (preresume, last), metadata_take_marks_over (dcorr_take_bitmap, trace MarksTaken), metadata_kept_chunks (dtr message),
  metadata_unpin_synced (after the last flush OK or nothing sent), zero_leads keeps zeroed, barrier written||zeroed;
  cache->read_only + cache_writes_nothing (settle, worker, rebuild in place, crowded flush, suspend), cache_resync_logged
  marks in ro without resync_due, ro flush REMAPPED to the lower device; cache->erred (set at a failed entry, reset when the
  worker takes flushes, cache_complete_flushes fails on it). MY DECISION (hole, finding 71): the areas pinned by
  cache_zero_tombs ALONE are written and unpinned at once (metadata_write_tombs), as before: else the areas run out (more
  data columns than areas); tombstones/zeros accept no data, so a refused last flush leaves at worst a tombstone. Areas
  already pinned get the tomb marks written by the next sync. vm.sh check clean; the 12 new tests pass (ordinary), 8 + 4
  normal_pools skipped (smallest; 4 marked normal_pools: driver syncs by itself on 2 areas, trap 3 of B). Mutation patches in
  ~/.cache/dcorr-tla/batch/mutations (make.py, 14). Docs mostly done (D49, D52, D53, FINDINGS 38 45 54 62 66 70 closed + 71,
  TODO items removed, ARCHITECTURE, PROTOCOL, DIAGRAMS metadata area redrawn, TESTS, README).
- 1 `e0ad959` DRIVER of C, D, E committed. RUNS: vm.sh check clean; farm not slow 20261219-151522: 1234 runs, 1164 passed, 70
  skipped (1 ordinary, 69 smallest), 0 failed, lockdep on 6 of 6; mutate 20261219-153426 + -155904: 13 of 14 mutants caught on the
  ordinary pools (on the smallest most are not reached: trap 3 of B); NOT caught: no-zero-barrier (no positive control, as in the
  models: the zeroing sync counts the chunk written anyway, unless the leading block cannot be written). The mutation
  zeroed-cleared-by-the-sync was caught by no test -> test_the_entries_zeroed_before_a_refused_last_flush_are_zeroed_again added
  (finding 72). farm trace 20261219-160231: 498 taken, 41 skipped, 1 refused (smallest, reload with the resume refused too): the
  Copies model kept an area with marks pinned in a table shut, the driver drops and reloads it (marks in the record) -> MODEL
  fixed, LoadAgain/LoadAs keep the marks of a shut table (finding 73); all 499 traces of that run pass again on the host
  (--on=copies); mutation pinned-area-dropped rewritten to drop the marks too. tlx = TLC on all copies cfgs (counts unchanged);
  mutations 138 of 139 (sync-takes-the-block flaky as known). The new test files traced on copies (run 20261219-170705): 4
  refused where the test marks Damaged (a refused flush dropping data): the projection starts a piece with no marks; they stay
  out of the farm's trace set, as test_resume/test_fresh (said in TESTS). 659 tests, 618 not slow. 73 findings. Farm and VM
  stopped. Nothing pushed.
- REVIEWED by the user 2026-12-19, `dev-correction` fast-forwarded to `e0ad959` (7 ahead of origin, not pushed). NEXT: the
  enumeration of faults (present its plan first), then point 3 (the order of the sync).
