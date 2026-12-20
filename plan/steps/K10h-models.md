# K10h. The models of the protocols

Done: `e884714` to `445c7e3`, `c78ee0c`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K10h also (the user, 2026-12-13, found by the chain of FR11 in T5b): a mutation no-resync-at-resume (Recover without
  resync' = logDur) and an invariant checked after the resume that catches it, as LogCovers is checked before Recover;
  PROTOCOL.md "The resync at the first resume" then names it. Found by T5c1 too: no mutation breaks "The old parity
  verified" (ParRead taking Bad), and none breaks NoBadInParity alone (NoGarbage or OpDataRight fail first); a
  mutation for each, or the reason none can be, in K10h. T5c2 adds DeferTracked: no mutation breaks it alone.
- K10h, after T5 and before K11 (the user, 2026-12-13: after the presentation, placed by me): the review of silent
  wrong data. Before K11 because K11 builds the scrub and the model of the copies of the metadata over the sync, which
  the fix of the ack window changes; the model of the copies moves from K11 (before K11c) into K10h. Present the plan
  first. Parts, roughly: K10h1 tests in the VM that reproduce #3 and #1 (positive controls before any fix): dm-flakey
  drop_writes over one metadata sector or one data chunk, the crash point from dm-log-writes in the ack window;
  K10h2 the model of the copies: two physical copies, bounded lost writes, the trailing copies and the log clear
  as separate writes, Recover choosing between copies of a bitmap block; must find #1, #3, #2, #5 before the fix;
  K10h3 the decision (new D) and the fix of the ack window (A); K10h4 the small ones: a log block with one valid copy
  taken as all set (B), a read-only table marks in RAM (C); #2 for the bitmap of written chunks and #4 fixed or
  written down as limits. Doubt 2 (SetLog honours trail_first) checked on the way.
  Review 3 adds a way for #2: complete the flushes from above only once both copies of the changed bitmap blocks are
  durable (one flush more before the ack); decided with the ack window, one order of cache_sync.
  REVIEW 4 ANSWERED 2026-12-13 (~/dm-dcorr-review/4-contract-and-copies/answers/: README.md, traces.md I-XI,
  checks.md, Contract.tla, BaseCheck.tla + 4 cfg, Copies.tla + Copies.cfg, check.py, results.txt, cross.txt), all
  rerun by us on the host the same day (/tmp/review4-rerun.log): BaseCheck, Wide, Overlap, Repair pass with the same
  state counts; the 47 runs of check.py as expected. Findings: Parity.tla has no read from above (ReadAt ignores the
  cache and the CRC; RebuildRight compares with the device), so no invariant checked the contract; Contract.tla is
  a monitor (history: can, tip, old, req; NoSilent), passes on the model as it is. Copies.tla is a projection on one
  chunk X (not an extension of Parity: its vars frozen), copies L/T, bitmaps W and G in two copies with generations,
  pending writes persisted in any order between flushes, one lost write anywhere, unreadable copy at resume, ro.
  O0, O1, O2, O3 all fail (O3 only by XI: two first write backs, two crashes, a lost data write; and by combos);
  O4 = F1, T, Fx, W1, F2, (W2, D1, D2, C1), F3, A, C2 FUA + first write back accepted only by L in RAM + discard
  clears entries even with bit clear + wait both FUAs of a set G + one valid G -> all set + ro marks + one valid W
  -> IOERR for the range (changes D18): passes the projection up to two writes, two crashes (935k states). Cost:
  4 lower flushes before the ack instead of 2. IV: entries cleared before the discard bit is durable -> IOERR after
  one crash (do not move them earlier). Documented in TODO.md (ack window item: the orders, O4, its price, versions
  in the format to weigh; one-copy item VI and VII; read-only item IX; discard item IV; Models item: the monitor).
  K10h now: K10h1 tests in the VM (unchanged); K10h2 take Contract.tla (+ BaseCheck adapter) into model/, a read from
  above into Parity.tla, NoSilent checked on every cfg; then the copies into Parity.tla, guided by Copies.tla, must
  find I-XI; K10h3 choose O4 or versions in the format (a generation telling the newer copy; ties to D46, stage 2):
  count on paper the flushes per sync of each (D47), measure fsync latency; then the decision and the fix; K10h4 the
  small ones (log one copy -> all set, ro marks: both closed their cases in the projection).

- K10h AS AGREED 2026-12-16 (replaces the parts K10h1 to K10h7 of the item below; the rest of it holds). One commit each:
  K10h0 tlx 0.3.0 in tools/tlc.py, DONE 2026-12-16, `e884714`: 55 traces, 40 mutations, M1, R3, M1d, R2d and
    Live whole with the same states as 0.2.1 (97, 69, 425, 584, 602 s); Lived, Live, Sim, M2d simulated, all passed; a
    control without the fairness of ParSend refused in simulation; Lived whole out of memory at 66.5M states with 21g,
    stays simulated. The fallback to TLC is gone.
  K10h1 the monitor: Contract.tla of review 4 as a module of its own that does not extend Parity, an adapter with the
    read from above; model/Parity.tla is NOT changed, so its 13 cfgs, the excerpts of PROTOCOL.md and the traces stay
    valid; NoSilent on small cfgs of its own, not on every cfg (M2 takes 144 min without it); tlc.py and check-docs.py
    for several modules (a cfg names its module); the four missing mutations: no-resync-at-resume is probably caught by
    AtRestConsistent already (reasoned, not run), no new invariant then. Control: 112 784 states on BaseCheck.cfg.
    K10h1 DONE 2026-12-16, `d2a4fe7`: model/Contract.tla (the history, an INSTANCE, as None is a constant of
    both), model/ParityContract.tla, six Contract*.cfg (DEPLOY has the table); the four cfgs of the review gave its counts to
    the state (112784, 1288614, 1016796, 895248) before they were enlarged; two stripes of 3 + 2 with two writes did not
    end in 5 min without a crash, so W2d keeps one write. Ten mutations, 50 in all; tlc.py: module_of, modules_under,
    mutate. Docs: PROTOCOL (NoSilent), D48 "As built", TODO, REQUIREMENTS FR3, ARCHITECTURE, FINDINGS 41, 42.
    The monitor's `lost` is not used yet: the slice needs it. Limit: one flush from above under way at a time.
  K10h2 the slice of one chunk, before the models of the mechanisms, as the interface guarantees are tried on it as
    invariants first: Copies.tla in our terms, checked against the code, with the settle after a read and a failed flush
    added; finds the faults of review 4 on the order of today. IV and VIII are read errors, which NoSilent cannot see:
    a second invariant, of availability (one crash and no damage: no read error). IV is a mutation (the entries cleared
    before the bit), not a fault of today.
    K10h2 DONE 2026-12-16, `65d8829`: model/ChunkSlice.tla written anew from src/ (not Copies.tla adapted):
    dev/vol/ram/n/hist, the writes of a batch one step, a crash keeps any of them. Slice{New,Old,Faults,Tables}.cfg pass,
    12 Known*.cfg are known faults (tlc.py: a line "Known fault: NAME"), ten mutations, 60 in all. Guarantees that hold:
    CopiesSound, WrittenSound, LogSound; the wording of D48 fails with no fault (run). NEW FINDING 45: the last flush of
    a sync fails -> no barrier -> a crash in the next write back -> IOERR also for acknowledged data; for K10i, with a
    test in the VM first. XI of the review does not exist on today's order (T never before W1): it is for O1 to O3.
    KnownNoWritten is not trace X as the review had it (a discard with the bit clear, finding 39): a shorter one
    comes first. Left out, for K10h3 to K10h5: unread metadata blocks, torn blocks of a bitmap, CRCs of the parity,
    failed writes; both copies of a log block unread for a while restart its generation at 0 (a doubt, not checked).
  K10h3 DONE 2026-12-16, `dfc8104`: model/Copies.tla, two chunks of one metadata block; neighbours as
    guarantees (env: bits, clean, par). Copies{Two,New,Fails,Refused,Unread,Damage,Lost,LostDiscard}.cfg pass, five
    Known*.cfg (OneCopy, UnreadLead: 46; RefusedCopy: 47; Swapped: 48; OldEntries: 49), 11 mutations, 71 in all; TLC
    gives the same counts. Invariants CopiesSound, Kept, Served. FOUR NEW FINDINGS 46 to 49, all for K10i with a test in
    the VM first; 50 is the model (WriteLost took the data below a clear bit; fixed in ChunkSlice.tla too, its counts
    unchanged). Left out: a write back of a part of a chunk (several streets of one entry), the tombstone.
    Trap: tlx takes SUBSET A \ B, TLC refuses it: parentheses; run a new module on TLC once before its docs.
    K10h4 DONE 2026-12-16, `809deaf`: model/Bitmaps.tla, one block of either bitmap (Kind), torn copies, refused
    writes, a refused flush that may drop copies (Drops). Bitmaps{Written,WrittenFails,Log,LogFails}.cfg pass, the same
    counts by TLC; Known{DroppedWritten,TornWritten,TornLog,Restart}.cfg; 16 mutations, 87 in all, all caught. Invariants
    WrittenSound, Backed, LogSound, CopyLeft, Newest. FINDINGS 51 to 53, for K10i. Fixes tried on a copy of the model: log,
    one valid copy = all set AND a stripe write waits for both copies of its bit: passes everything (a far generation at the
    restart closes 52 alone, not a lost write); written, after a failed last flush dirty again and the copy just sent
    written first. Newest stays broken with the wait for both copies, as the generation still restarts: restate it then.
    53 reaches the older models too: ChunkSlice, Copies and Parity keep the cache of the device at a failed flush. K10h5 (the
    sync) has to let a failed flush drop writes, data and parity among them.
    The limit agreed 2026-12-16: a copy refused for good stops the flushes; what counts is that the data stays readable to be
    moved off. Left out: read only tables, the bitmap taken over (K10h6).
    K10h5 DONE 2026-12-16, `a0a8c8c`: model/Sync.tla, one stripe of 2 + 1, passes of the worker with syncs amid them.
    Sync{Order,New,Fails,Rewrites,Lost}.cfg pass, the same counts by TLC; Known{Rewritten,LostMember,DroppedData,
    DroppedParity}.cfg; 12 mutations, 99 in all, all caught. FINDINGS 54 (a write over a failed entry hides the failure from
    the flush, src/cache.c cache_mark_dirty against src/sync.c cache_complete_flushes), 55 (a stripe operation takes a lost
    write's old data by the trailing copy). FR13 is Partly until 54 is fixed. For K10i, run on copies of the model: 54, the
    pass remembers a failure; 55, a fresh chunk by its leading copy only AND a discard waits for the parity entries of its
    stripes, neither alone; the same two close the ack window without a crash (36 in part) at no cost. 53: marking the stripes
    after a failed flush LOSES data (drops the parity entry); open. Trap: the device must write its cache unasked (Destage),
    else a missing barrier goes unseen; the older models pass with it too, but do not have it. Left out: deferred parity (55
    through a catch-up is reasoned only), the tombstone.
    K10h6 DONE 2026-12-16, `5864e8c`: model/Table.tla EXTENDS Sync, adds suspend, the same table resumed, reload
    (take-over of the bitmap, D27), removal. Table{Clean,Fails,Resumes}.cfg pass, the same counts by TLC;
    KnownResumeSettle.cfg; 5 mutations, 104 in all, all caught. FINDINGS 56: lower_flushed is never cleared, so a table
    resumed after its own failed suspend settles by data not durable; fix in one line, cleared at each resume, passes (run).
    The barrier after a take-over (D27) protects nothing as long as the marks of the entries to zero are not taken over: if
    K10i hands them over (the TODO item on a failed suspend and discards), it is needed. Left out: a read only table after a
    failed suspend, which reads the old bitmap as a removal does.
  K10h7 AS AGREED 2026-12-16: tracepoints for the single writes of the two copies of the CRCs and of both copies of a block of
    a bitmap, the copy chosen at a resume, each flush of the lower device with its result, the suspend; traces checked
    against Copies.tla and Bitmaps.tla, each by a projection on one block; hand written ok-* and bad-* traces as the control;
    then not slow and farm.py trace. NOT against Sync.tla and Table.tla: K10i is likely to change the order of the sync. The
    events are to outlive that change.
    K10h7a DONE 2026-12-17, `e26f36c`: events BlockWrite, BlockDone, BitSet, BitClear, BlockTake, Flush, TakeOver;
    model/BitmapsTrace.tla; tlc.py projects on each bit of a block (--on stripes|bitmaps; at most 16 bits a block);
    farm.py trace takes test_bitmap.py and test_lower_errors.py too, on the bitmaps alone. Finding 57 (a gap in the tests).
    TRAP: the checks of traces ran the host out of memory beside the VMs [local]; run a big one under
    `systemd-run --user --scope -p MemoryMax=4G`.
    K10h7b DONE 2026-12-17, `6945c84`:
    tracepoints dcorr_copy and dcorr_entry, Suspend, group_slots in Resume (no change of logic in the driver);
    model/CopiesTrace.tla (one sector of one chunk, the CRCs in the events); tlc.py --on copies, at most 16 chunks a block;
    farm.py trace takes ten files (not test_lost_writes.py); marks Damaged (BlockDevice), Replaced (replays of test_crash.py,
    format_device); 18 hand written traces, 91 in all; findings 58, 59 (gaps in the tests) with a test for each:
    test_a_write_back_that_failed_leaves_the_trailing_copy, test_the_first_settle_of_a_table_flushes_first; 621 tests.
    RUNS of K10h7b: vm.sh check passed; not slow from fresh boots 1092 passed, 64 skipped, lockdep on everywhere, the driver
    unchanged since (the two new tests ran after it, alone, on both pools, passed, their traces taken); trace
    20261217-013709 492 taken, 2 refused (the mark of format_device, since fixed: test_corruption.py again, 112 taken,
    20261217-024828); six broken drivers, the table at the end of TESTS.md; the two no test caught, 20261217-025349-mutate,
    caught by the new tests, 20261217-040011-mutate.
    LIMIT known: after a write of the test to the lower device the trace is taken up again only at a load of both copies.
  K10h8 (agreed 2026-12-16), after K10h7 and before K10i, two parts:
    a. the two assumptions found wrong on the way go into the older models: the device writes its cache when it likes
       (Destage; run on copies of ChunkSlice, Copies and Bitmaps, all pass), a refused flush may drop what it held (53); into
       ChunkSlice.tla and Copies.tla, and for Parity.tla see whether they are needed. So the reviewer spends nothing on them.
    b. OUTSIDE REVIEW 6, of all the models (package by ~/dm-dcorr-review/build.py). Not "are they right", but: which
       assumptions are too strong and hide faults; whether the contract follows from the models one by one, joined by
       their interface guarantees, and what fault passes between them; which property no invariant checks. After the traces,
       as those find for free where a model and the driver differ; before K10i, as that chooses by these models.
    K10h8a DONE 2026-12-17, `d284494` (the user: into Parity.tla too, so that the review and the whole run have it; now only the
       quick cfgs and simulation). Destage in all the models, Dropping in all but Bitmaps (Drops). Parity takes Destage only
       under another write of the slot (M1 72M -> 100M states, 164M at any time), a dropped slot fails its CRC like a damaged
       one. Finding 60; KnownDroppedOld.cfg, KnownDroppedRebuild.cfg; mutation written-twice-without-a-flush, seen only with
       Destage. For K10i: the rule of 55 (fresh by the leading copy only) closes 60 without a crash, not with one: after a
       crash in the ack window, and by a resync of a chunk not settled, whose parity is then dropped (run). Runs, all
       passed: M1, M1d, R3, six Contract* whole, the rest of Parity simulated; slice, copies, bitmaps by tlx and TLC alike; 28
       known faults; 105 mutations; model/traces. No farm: the driver is unchanged. 
  [local]
       Our runs on it: ~/dm-dcorr-review/6-all-the-models/ours/. What came of it so far, NOT IN FINDINGS.md YET (to be 61 and
       on, in the commit of K10h8b):
       - NEW FAULT, found by us on its idea (the host restarts, the drive keeps power and its cache), 0 faults, confirmed in the
         code and run in the VM, below: discard of a chunk with an unsettled write (T older), its sync writes the clear of the bit into the
         cache of the drive, the host restarts, the new table reads the bit clear, and the first write back of the chunk does
         not flush (cache_prepare_street: settle is false for an unwritten entry, clears = synced_clears = 0); L takes the new CRC,
         then the power goes: the bit is set again, L new, T old, data between: IOERR. Fix: cache_flush_before_settle before
         the first write back of any chunk, one flush a table; with it the slice passes, up to three crashes (run).
       - Its HostCrash is no fault by itself: a bare drive too gives B after a restart and A after the loss of power.
         The contract needs a step of its own for a restart of the host (last = what the device holds, can stays).
       - Misdirected write onto a chunk not settled, with the very bytes of its version before: silent, 1 fault. Goes to the
         threat model, which says only "equals that of the sector hit".
       - True of the models, to be fixed: Parity's Synced sets the CRCs of every slot, the driver only of those written back
         or discarded; no model has two flushes from above, nor the status of a flush (StatusKept), nor a flush that lies.
       - Refuted by the code: one mask for a whole chunk (area->sectors is a mask by sectors), the status of a flush in
         sync.c, the choice between copies of one generation that differ (it warns, takes the leading).
       - THE NEW FAULT RUN IN THE VM 2026-12-17 (ours/test_review6.py, taken out of the tree; small pools): no flush before the
         leading copy, then EIO.
       - SECOND NEW FAULT, run in the VM: a table loaded --readonly writes to the lower device, the trailing copy at a settle after
         a read (with a flush) and the sectors rebuilt in place; nothing in cache.c, rebuild.c asks whether it may. The slice has
         Writable there. With the known fault of a read only table that marks no stripe, a wrong rebuild would be written in
         place (reasoned). Fix: no settle, no write in place.
       - MODEL FAULT, run: parity as a vector passes where an XOR gives the old data: a write of data lost, another member
         damaged, both changed by the same difference (ours/SyncXor*.tla); two independent faults, D49 point 3; the rule of 55
         closes it without a crash.
       - The other three of the four left are refuted: a read in flight (cache_read, cache_prepare_street), the last flush of a
         sync (sent), a good suspend after a failed one (run on Table.tla); a reload as read only after a failed suspend loses the
         new bits as a removal does: to be added to that item of TODO.md.
  [local]
       K10h8b DONE 2026-12-17, `445c7e3`, 61 to 65 in FINDINGS.md; what is NEXT: see "NOW" at the top of "Next".
  WHOLE RUNS, the user 2026-12-17: after K10i, for a night, not before; after K11 only what K11 changes, if the scrub
       leaves the steps of the cfgs there (a module of its own, or a constant that turns it off): to plan with K11.
  OUTSIDE REVIEW 7 (agreed 2026-12-16), smaller, amid K10i: the new order of the sync, or versions in the format, once it is in
    the model and in the draft of its decision, before it is in the driver.
  K10h3 the copies of the metadata (above); K10h4 the bitmaps; K10h5 the sync; K10h6 the change of the table (suspend, failed
    suspend, reload, removal, first resume, D27), INSTEAD of the superblock, which the driver never writes: point 3 of
    D48 to be corrected; K10h7 the traces, tracepoints for single writes and for the copy chosen, so that they outlive
    the order K10i picks; the only change of the driver: not slow + farm.py trace.
  Decided by the user 2026-12-16: a lost write stops being allowed once a flush acknowledged it (strict), not at the
    trailing copies as the threat model and TODO.md say now: one more fault of today's order, no crash needed; the docs
    are corrected with K10h1. Orders O1 to O4 write T before the ack, so K10i closes it.
  Found by reading: the guarantee of the copies in D48 ("accepts only a value the history allows") does not hold in a
    right driver: after a crash a read fixes b while the trailing copy accepts a until the settle. It must speak of the
    versions the data or the parity may give too; D48 to be corrected once the slice has tried the wording.
  Whole runs of M2, S2, S2d, Faults, Faultsd (about 8 h): the user says when, at the end of a session, for the night.
- THE RULE OF FAULTS, D49, `f83e217` (the user, 2026-12-16): 1 one fault + any crashes: nothing acknowledged lost, nothing wrong;
  2 two of one cause: no silent wrong data; 3 two independent: if cheap; 4 three and more: not looked for, if found by
  cost. For K10i: 36, 45 to 49 to be fixed; before the fix of 36 a model of a drive that ignores flushes, orders against
  versions in the format; two old limits fall short of point 1 (metadata block lost + crash; damage + crash), weigh
  again. For K10h4 to K10h6: the cfgs with at most two faults.
- K10h REDEFINED 2026-12-13 (the user: a step of its own for the models, with the other models planned, so that later
  steps stand on them, as the cycle model -> driver -> tests -> traces says): THE MODELS, D48, after T5. The fixes of
  the reviews move into K10i, after it. Present the plan first; parts, roughly:
  K10h1 the frame: Contract.tla of review 4 into model/ (renamed to our terms), a read from above in Parity.tla
    (cache, bit clear, lower read checked by a copy of its CRC, rebuild), NoSilent in every cfg; the acceptance by a
    CRC in Parity.tla taken as the interface guarantee of the copies (AcceptSound: a copy accepts only a value the
    history allows); the reviewer's BaseCheck results as the control (112 784 states on its cfg).
  K10h2 the model of the copies of the metadata and their CRCs: L and T written apart, settle, the tombstone, lost
    writes within the threat model; proves AcceptSound under the guarantees of the bitmaps and the sync.
  K10h3 the bitmaps: written chunks and dirty stripes, each block in two copies with generations, bitmap_blocks_choose
    at the first resume, read-only table; guarantees (a clear bit only where zeros are allowed; LogCovers restated).
  K10h4 the sync as a model of its own: the order in which the writes of every mechanism become durable, crashes, the
    flushes from above; guarantees the orders the others assume. O0 today; O4 and the versions as candidates later.
  K10h5 the superblock and the resume (moved from the step after K11).
  K10h6 slices: Copies.tla of review 4 adapted (one chunk), maybe one stripe; positive control: they find I-XI on O0.
  K10h7 traces: the projections of the new models (per chunk for a slice), new tracepoints where needed (a driver
    change, tracepoints only); the farm trace run.
  The models of the driver as it is reproduce the faults found: those cfgs fail until K10i, marked as expected,
  as the mutations are. MUTATIONS for each new model.
- K10i (after K10h): the fixes of reviews 1, 3, 4 on the models of K10h: tests in the VM that reproduce #1 and #3 first
  (dm-flakey drop_writes, crash point from dm-log-writes), then the choice O4 or versions in the format (paper count of
  flushes per sync, D47; fsync latency), the decision, the fix, the small ones (log one copy -> all set, ro marks,
  discard entries), D18 if the ambiguous range fails. The old K10h parts K10h1 (tests), K10h3 (fix A), K10h4 (small
  ones) go here; the old K10h2 (model of the copies) is the new K10h.
