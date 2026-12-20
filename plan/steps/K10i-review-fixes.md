# K10i. The fixes of the reviews

Under way. Steps A (`1fac228`, `879683f`, `62c5a5d`) and B (`c77372f`, `21df473`).

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

**Next**

Counts on `models-cde`: 70 findings, 135 mutations, 18 known faults, 90 configurations. What follows is from before the night.
`dev-correction` is at `21df473`, 2 commits ahead of `origin/dev-correction`
(`62c5a5d`, the end of step A, pushed by the user): step B, `c77372f` models of D51, `21df473` driver of D51; not pushed. The working tree is clean (TODO_PLAN.md is untracked), the
VM and the farm are stopped.
NEXT: step C, 66 (point 2 below): present the problem and the fix to the user first (the marks of a failed suspend kept and handed to
the next table as the bitmap is, D27; closes the TODO item on the entries of discarded chunks not zeroed after a failed suspend);
the rule of 55 that 66 needed is in since B. KnownForgotten.cfg (table) is the known fault to turn ordinary. Then D (62), E (54), then
the enumeration of faults, then point 3 (the order of the sync, on paper).
69 findings, 122 mutations, 24 known faults, 88 configurations, 94 hand written traces, 646 tests (605 not slow). The presentation is
closed, the slides are not touched. docs/ru is behind since `276c2d8`; `check-docs.py` names three known problems there: the excerpt of
`Synced` in docs/ru/PROTOCOL.md, and the old name `test_lost_data_of_a_rewrite_reads_old_until_the_flush_then_is_rebuilt` in
docs/ru/REQUIREMENTS.md and docs/ru/TESTS.md (renamed in B to `test_lost_data_of_a_rewrite_is_rebuilt_at_once`).
STEP B, DONE 2026-12-18 (D51, the user's choices): a fresh chunk (glossary term: written back since the last sync, its write back not
failed) is accepted by its leading copy only, in a read (`lower_read_check`), a member of a stripe operation or RMW
(`cache_member_mismatches`), the members a rebuild reads, parities among them (`cache_rebuild_member`), and the value a rebuild takes
in a stripe not marked (`cache_rebuild_take`); a discard writes back the dirty parity entries of its stripes before it marks them
(`cache_discard_parity`); the parity of new data of a deferred member stays until the resync, as it did (the cheaper way, agreed).
The sync model has a deferred member now (D = m = 1, without the guard; `n.exposed` exempts Given beyond m - D); cost in sync+table:
states x1.38 (65.7M -> 90.8M, up to x1.96 on SyncLost), tlx 2m24s -> 3m43s. Tests: tests/test_fresh.py (4), test_lost_writes rewrite
test renamed. Runs: farm not slow 20261218-230151 clean, lockdep 6 of 6; mutate 20261218-222157, -223833; trace 20261218-224318, 499
taken; TLC = tlx on all changed cfgs. Patches in ~/.cache/dcorr-tla/stepB/mutations (make.py).
TRAPS OF B: (1) in a rebuild the rule has two halves, the parity read and the value taken; against one fault (a parity a refused
flush dropped) either is enough, so a mutation of one half alone is caught by nothing, in the model and the tests: break both together
(finding 69). (2) entries-not-zeroed was REMOVED from MUTATIONS: with D51 the zeroing of the entries of discarded chunks has no
positive control in the models (needed only for a range read only after both copies of a bitmap block are lost); put it back once the
order of the sync closes 60 with a crash. (3) On the smallest pools the driver syncs by itself before the reads that show the rule:
read/member mutants are caught on the ordinary pools only; a test that needs the first flush of the drive to be that of its flush is
`normal_pools`. (4) Flaky model mutations, caught by another invariant at times, also on HEAD: sync-takes-the-block (CopiesSound for
Kept), sync-bits-fail-goes-on (CrcCovers for LogCovers, under load): rerun alone before believing a MISSED; worth retargeting some day.
(5) `farm.py trace` puts a refused trace into the status of its test (refused), there is no separate line of traces taken.
(6) `git mv` is allowed here, but say in the report that the renames are staged.
THE RHYTHM OF STEP A, keep it: the models first, with the variants tried on copies in ~/.cache/dcorr-tla (a hole found there goes back to
the user before any code); a commit of the models with D-decision and FINDINGS; tests on the emulated drive that fail on the driver of
today, run in the VM; the driver; vm.sh check; farm not slow (both pools, lockdep), farm mutate with a patch per break (~/.cache/dcorr-tla/stepA/mutations/make.py is
the way to make them), farm trace, then the traces of the run checked again on the host if tools/tlc.py changed; docs; the user looks at
the diff; one commit. TRAPS of A: the emulated drive over TCP, not a UNIX socket, and its scheduler left alone (lockdep turns itself off
otherwise, until a reboot); its loops over a loss of power go only over flushes and FUA writes (1.5 s each); a farm VM may fail its reinit
after a mutate run with a hang (a device left busy): `farm.py stop` and a fresh run boots it; the farm checks test_lower_errors.py on the
bitmaps and the copies only, as the trace of stripes cannot take a bitmap taken over (D27).

  [local]

0. **THE SECOND PART OF REVIEW 6, READ 2026-12-17 (evening), answers/5 to 7, CONTINUE.md.** Part 5 whole, 6 and 7 cut short (6 has
   old counts and does not say which fixes it needed; 7 is seven lines). All 26 new configurations rerun here: 25 as it says, the
   counts of CONTINUE.md the same; TwoStripesHoldOff, which its script expects to pass, breaks AckReadable (a refused last flush,
   damage, a loss of power: an error of a read, finding 45 again). Ours: `ours/part2/`. NOT IN FINDINGS.md YET, nothing run in the VM:
   - NEW (to be 66): the sync of a suspend fails and the drive drops the data; the suspend forgets which chunks were written back
     since the last flush, so T keeps the CRC of the old data for good and no later sync writes it. After a resume or a reload, a
     flush from above is acknowledged, then the read gives the old data, no error. One fault, no crash: D49 point 1. Read in the code
     (metadata_unpin_all, metadata_drop, lower_read_check). The fix of 56 does not close it (run). Closed without a crash (run, one
     refused flush, two writes or discards) only by both: the marks kept over a failed suspend and handed to the next table as the
     bitmap is (D27), and the rule of 55 (a chunk written back since the last sync accepted by L only). Either alone fails. With a
     crash in the ack window 60 is left, as known.
   - NEW (to be 67), changes the fix of 61 and 65: the first flush of a table refused drops what the table has read already (T, or a
     copy of the bitmap), the retry succeeds, RAM keeps the old reading: after a loss of power no copy accepts the data, IOERR. So a
     flush before the first WRITE is not enough (slice: fails with one refused flush). A flush at every resume BEFORE ANYTHING IS
     READ is (slice, 14.9M states, whole, 3 writes, a restart, a crash, one refused flush). It would replace the two flushes before
     the first settle and the first write, and closes 56 too (reasoned). Blocks torn with that fix: reasoned, not run.
     AGREED by the user, 2026-12-17: while that flush goes on being refused the resume succeeds and reads are served; nothing is
     written below, flushes from above fail; once it succeeds, the bitmaps and the areas are read again, then the writes go.
   - LogResume is 65, found by it on its own. A wrong rebuild as its consequence: reasoned by it, not run.
   - TwoStripes (our question 2) finds nothing new: 90 171 states, 2 043 896 with damage and a refused flush. Narrow: one write of
     each chunk, at most one crash, no discard, no restart of the host, no suspend.
1. **K10h8b, DONE, `445c7e3`**, every run of it passed (tlx, TLC, mutations, traces, simulation) (the facts in D48, D49, FINDINGS 61 to 65, TODO.md):
   - `Contract.tla`: `RamLost(h, v)`, a restart of the host or a table gone; `powered`: a read after it settles `last`, not `can`.
   - The step HostRestart (MaxRestarts) in ChunkSlice, Copies, Bitmaps, Sync, Table; NOT in Parity (the user, by the counts).
   - NEW, 65: the log of a new table is written with no flush; found by Bitmaps with the restart. Same cause as 61, same fix.
     After a REFUSED first flush that drops a copy the fix is not enough: the table has to read both copies again.
   - 61 also without a restart: a suspend whose sync failed, a removal, a new table (run on Table.tla, 3 writes).
   - The slice has the read only table as the code is; `flushed`, `second` in its RAM; a bit of a block still dirty is not known.
   - Sync: the XOR in the rebuild over the vector (no price, so there was nothing to choose), MaxDamage, StatusKept, Lying.
   - Parity: Synced settles only what is fresh (the user: by the set, not by two copies).
   - When the driver is fixed: `Available` goes into SliceRestart.cfg, `CopyLeft` into a cfg of the log with a restart, CopiesTwo and
     CopiesNew and SyncOrder get a restart (they pass with the fix: 30M, 15M, 41M states); KnownHostRestart*.cfg become ordinary.
   - Left out: two flushes from above at once.
2. **NEXT: the fixes of the driver that do not depend on the order of the sync, taken out of K10i.** One step, one commit; the model
   first, then a test that fails before the fix, the driver, not slow and `farm.py trace`, the known fault turned into an ordinary cfg,
   the docs:
   - **A. 61, 65, 67, 56: DONE 2026-12-18, `1fac228`, `879683f`, `62c5a5d`. What follows is kept for its traps.** A flush at every resume before anything is read. In `dcorr_preresume`, before
     `dcorr_take_bitmap` and `bitmap_blocks_load_once`; `lower_flushed` is of one resume. Refused: see 67 in point 0. No write below
     before it succeeds: the settle, the streets, `stripe_log_set` (also of a discard), a rebuild in place, the sync. Read again
     only what came from the device: not a bitmap in RAM of the same table, nor one taken over (D27). To be run in the models first:
     refused twice with a read between, a torn block (Bitmaps), the reload and the resume (Table). A decision of its own (D50). Tests:
     `ours/test_review6.py` test_first_write_back_of_a_table made to assert; the flush refused at a resume. 66 and 67 go into
     FINDINGS.md with this commit.
     MODELS OF A ON COPIES, 2026-12-17 (`ours/part2/` slice.py, bitmaps.py, table.py; the tree untouched; Copies.tla not yet):
     the flush before reading passes whole (slice 17.0M; torn blocks, log and written; resume, reload, removal; 56 closed). The
     AGREED part on refusals HAS A HOLE (slice, NoSilent): refused at the resume, read, refused again and the drop of a copy of the bitmap that
     the table had read, then read again: a chunk discarded, read as zeros, gives its old data, no loss of power (D49 point 2).
     AGREED INSTEAD, the user, 2026-12-17: the resume sends the flush up to three times; still refused, the table is SHUT (a new term, for
     the glossary): it reads, writes nothing below and refuses writes from above until the next resume, which opens it as a new
     table: its bitmaps read again, but for one it took over or had before a suspend that failed.
     MODELS DONE, `1fac228`: ChunkSlice, Bitmaps, Copies, Sync, Table (Opened / Opens, ResumeRefused, ResumeShut,
     Reopen; `flushed`, FlushFirst gone; "open" in Failing), CopiesTrace (aside.flushed), BitmapsTrace. New cfgs: SliceOpening,
     BitmapsLogRestart, BitmapsLogOpening, BitmapsWrittenOpening, CopiesOpening, SyncOpening, TableOpening, KnownForgotten (66; passes with no change of
     the table). Gone: KnownHostRestart, KnownHostRestartLog, KnownResumeSettle. CopiesTwo, CopiesNew, SyncOrder have a restart.
     All of slice, bitmaps, copies, sync, table passed by tlx and TLC, the same states; 114 mutations caught; the hand written traces pass.
     THE EMULATED DRIVE (the user, 2026-12-17: ours, extended as needed): NBD served by a thread of the test process, over TCP. `drive.faults`
     says what happens to each request (Fault: refused, lost, a flush that drops), `state_after(k)` the state after any request,
     `host_gone` a host that goes; `EmulatedStack.restart_host` and `lose_power`. TRAPS: over a UNIX socket, or with the scheduler of
     the queue changed, lockdep reports a cycle of the kernel alone (NBD) and turns itself off until a reboot; the attributes of the queue stay those
     of the drive before until the size is right; a write with RWF_DSYNC from user space is FUA and then a flush too.
     THE DRIVER OF A DONE 2026-12-18, NOT COMMITTED, waits for the user's look at the diff: cache_open (sync.c), shut, the worker and the suspend of a
     table shut, bitmap_blocks_forget, cache_forget_logged, the status field `shut` (44), lower_flushed and cache_flush_before_settle gone.
     Runs: vm.sh check clean; farm not slow 20261218-000943, 1137 passed, 65 skipped, lockdep on 6 of 6; farm mutate 20261218-002827, 11 of 11
     caught (patches in ~/.cache/dcorr-tla/stepA/mutations); farm trace 20261218-005032, 496 taken, 3 refused by the projection of the copies (a second Resume of
     the same table), tools/tlc.py fixed, those three pass, all traces of the run checked again on the host. Docs brought up (D50 in the
     code, FINDINGS 56, 61, 65, 67 closed, ARCHITECTURE Flushes, status 44 fields, TESTS 642, REQUIREMENTS, DIAGRAMS).
     The trace of stripes cannot take a bitmap taken over (D27): known, test_lower_errors.py is checked on bitmaps and copies only.
     A VM of the farm, local/vm1, failed its reinit after the mutate run (a device left busy); the trace run went on with 5.
 6, all fail on the driver of today for the reason expected, in the VM
     2026-12-17: no flush before the bitmaps or after a resume; 61, 56 and 67 reproduced, EIO after a loss of power; one flush, not three,
     and writes taken, where the table is to be shut. They replay a loss of power after each request. NOT AGREED YET: how the code does it.
     LEFT: the driver; the trace asks for the flush before a load (CopiesTrace, aside.flushed); the tests of the drive into
     TESTS.md with their count; the drive into ARCHITECTURE (glossary) and DEPLOY if the farm needs anything.
   - **After E: the enumeration of faults (AGREED 2026-12-17)** over short scenarios on the emulated drive: every single fault, every single
     fault with a loss of power at each point after it, every pair; reads against the history of the writes, the trace of each run against the
     models; the known faults marked as expected. Before the order of the sync is chosen, so that the new order goes through it too.
   - **B. 55: DONE 2026-12-18, `c77372f`, `21df473` (D51, see NOW).** Moved up as 66 needs it: a chunk written back since the last sync, whose write did not fail, accepted by its leading
     copy only (reads, stripe operations, rebuild); a discard waits for the parity entries of its stripes. Without a crash closes also
     the ack window, 60 and the fault 63 showed.
   - **C. 66:** the marks of a failed suspend kept, and handed to the next table as the bitmap is (D27); closes with it the item of
     TODO.md on the entries of discarded chunks not zeroed. A removal still loses them, as it does the bitmap.
   - **D. 62:** no settle and no write in place in a read only table; with it the one that marks no stripe (KnownReadOnly.cfg).
   - **E. 54:** the pass remembers that an entry failed, whatever comes over it (cache_mark_dirty, cache_complete_flushes).
3. **On paper, for the choice in K10i:** flushes and writes of a sync for the new order (four flushes, flush from above last) against
   versions in the format, by the way D47 counts; what each closes: 36, 60 with a crash, 37. The choice is the user's, then outside review 7.

NOT NOW: the slice of two stripes (the reviewer's task), the choice of the order, the whole runs (M2, S2, S2d, Faults, Faultsd; 11 to 14 h
by our estimate since `d284494`), which come after K10i, for a night the user names.
