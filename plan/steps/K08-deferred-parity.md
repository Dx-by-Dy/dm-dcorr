# K8. Deferred parity and the traces

Done: `b6182c4`, `18954f5`, `7dad707`, `f7a0d41`, `aecaf93`, `8f966b1`, `39e6a58`, `f752f14`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K8 deferred parity, in three steps (the user's choices of 2026-12-05). The stripe cache of D35 is not built
  without an objective reason (a measurement): the data columns hold the logical sectors in order, so the members of
  a stripe lie G/c apart (32 MiB at 1 GiB, c = 32); a sequential write dirties one member per stripe, and at 30+2 in
  a cache of 64 MiB a full stripe or a reconstruct-write that reads less (k - w < w + m) almost never happens (ECC.md
  "A full stripe is never written at once"). The resync taking members from the cache stays in TODO_OPTIMIZATION.
  Deferred parity (new term): up to D data members of a stripe written without updating its parity, the stripe's bit
  kept set in the log, the parity of their new data (new term) kept in RAM in a pool of its own, caught up later by a
  stripe operation that reads the k - w other members and takes the deferred ones from that parity. The user's
  choices: D from 0 to m inclusive, set at run time (a table parameter and dmsetup message, not the format), a lowered
  D has the stripes over it caught up first; two terms, strict protection (m - D for the data already in the stripe;
  the new data protected by the parity of new data while RAM lives, after a crash only detected) and eventual
  protection (m, once caught up); the pool of the parity of new data of its own, its size configurable; when it is
  full new writes go as with D = 0 (read-modify-write), so a long write does not blow the pool up; at the first
  errors the group switches to D = 0, strict protection rises to m (in RAM until the next resume, my default); no
  strict bound in time: the background catch-up goes oldest first. Cost: during the write 1 write instead of 1 + m
  reads and 1 + m writes; in total less I/O only when w > k / (2 + m) (narrow stripes: 4+2 at w >= 2, 4+4 at w = 1);
  at 30+2 the work moves to idle time but grows about tenfold, so D = 0 there. Threats: deferral weakens the
  protection of new data against threats at the moment of writing (lost and misdirected writes, an SSD page failing
  soon after), not against decay at rest; a lost write at a power fault takes RAM with it.
  - K8a done: `b6182c4` (2026-12-05), the model and the decision. State: model/Parity.tla extended as agreed (constants
    DeferMax, NewEntries, MaxDChanges; variables nent, dcap, dlim, guard, dchanges; SetD, StartDefer, DeferRead; the
    catch-up is StartOp taking the deferred members from nent, forced, nent freed at OpCompute, dropped by a failed
    deferred write, a CRC failure of a rewrite read and a stuck stripe; no RMW on a deferred stripe; any error sets
    guard, reset at Recover; Clearable, AtRest and Quiet exclude nent; NoJobBut, DNow, Deferred, NewFree; invariants
    DeferWithinD, DeferTracked (strict protection of old data), NewMatches (protection of new data), as state
    invariants with dcap instead of action properties). Old configs with DeferMax 0: M1, M2, S2, Faults, Live pass;
    M1 has 4,593,318 states, exactly 4,334,106 as before with guard never set. New configs: M1d passed 19.2M 73 s,
    S2d passed 62.5M 322 s, Faultsd passed 75.5M 244 s, Lived passed 38.4M 4987 s, M2d found a hole of the model
    (DeferRead of a member while a failed write of another had dropped nent: the write now goes on, nent left None)
    and then passed 1,031.6M 5203 s, Sim passed 200,004 behaviours 1016 s. MUTATIONS: 4 old ones updated to the new
    text, 7 new (defer-over-d, defer-under-guard, defer-before-log, clear-deferred, catch-up-without-new-data,
    rewrite-keeps-new-data, never-catch-up); 18 of 18 caught (rewrite-keeps-new-data updated to the new DeferRead,
    never-catch-up expects temporal, not deadlock, on Lived). Old configs again (guard changed their counts): M1 4.59M
    18 s, M2 112.2M 462 s, S2 26.7M 139 s, Faults 37.0M 123 s, Live 9.19M 528 s; M1d 19.2M 72 s. Docs done: D39 en and ru (7 points, cost table, threats, model, the M2d hole), index, D35
    "Postponed", D37 link, glossary (deferred parity, parity of new data, catch-up — a fifth term, strict protection,
    eventual protection; stripe cache and stripe operation rows), TODO, ECC, README, TODO_OPTIMIZATION (resync from
    the cache postponed; a metadata area per member, 32 areas = c at 30+2); check-docs clean. DEPLOY "Checking
    the model" done (11 configurations, 18 mutations). Waiting for the user's review of the diff, then the commit.
  - K8b [full] the code of deferred parity. Plan proposed on 2026-12-05, questions open (see below), in three
    commits:
    - K8b1 the interface, no change of behaviour: the first optional arguments of the table (dm style, a count
      then pairs: `defer_parity <D>`, `new_parity_mb <N>`), the first `.message` (`defer_parity <D>`), D and the
      pool size in the status line, checks (D <= m, size limits), docs of the interface; tests of the arguments,
      the message and a reload. State (2026-12-05): done, waiting for the user's review. dm-dcorr.c gains
      dcorr_read_options (dm_read_arg_group, last value of a name taken), the check D <= m after the superblock,
      dcorr_message, the table line with the arguments that differ from their defaults (D as now), target version
      1.1.0; dcorr_ctx gains defer_parity (READ_ONCE/WRITE_ONCE) and new_parity_mb (DCORR_NEW_PARITY_MB 8, max
      1024). test_target.py 14 -> 30 tests, 508 in all. vm.sh check clean; 5 mutants on the farm, each caught;
      not slow on the farm: 466 passed, 1 skipped on the ordinary pools, 430 passed, 37 skipped on the smallest,
      lockdep on in every VM. Docs: Interface (table line, message, parity_entries added to the module
      parameters), TESTS, README, D39 status, TODO (the pool resized at run time later; 27 -> 35 counters).
      Committed as `18954f5` (`6eb200c` before the amend of its message).
    - K8b2 the deferred write and the catch-up: the pool of the parity of new data (entries of m pages, a lookup
      by stripe, a list by age), a fourth kind of batch CACHE_BATCH_DEFER in cache_stripe_kind (not marked, not
      stuck, no parity entries held, no job but deferred ones, |deferred + i| <= D in force, a free entry); the
      write of the data alone, P_new += a_ij * new from the page of the entry; a rewrite or a partial chunk reads
      the chunk first, checked by its CRC; the sync skips deferred stripes (Clearable); the catch-up as
      cache_write_back_op with the deferred columns taken from P_new instead of read, freeing it at the compute;
      its trigger; counters; tests by the parity on the lower device computed in Python (D38): before the
      catch-up it encodes the old values of the deferred members, after it the new ones; the pool full falls back
      to read-modify-write; a crash with deferred stripes is recomputed at the resume.
      State (2026-12-05): code done, src/new_parity.c (the pool, worker-only, no lock; entries of m pages, a tree by
      stripe, a list by age), CACHE_BATCH_DEFER and cache_write_back_defer in parity.c, the catch-up in
      cache_write_back_op/cache_stripe_compute (parity starts from P_new, deferred columns skipped, a deferred own
      column read whole and cancelled), cache_catch_up (CROWDED in the picked loop, IDLE or ALL after the flushes),
      the sync keeps the bits of stripes in the pool; a marked stripe's entry is stale, ignored and freed by the op
      or the resync (no drop in cache_mark_resync, so completions never touch the pool); the pool allocated at the
      first D > 0 (ctr or message, cache_defer_enable, smp_store_release). Counters 36-40: deferred_chunks,
      defer_reads, catch_ups, new_parity_full, deferred_stripes. tests/test_defer.py, 10 tests, pass in the VM; the
      catch-up of stripe A held by dm-delay on a member (5 s). Docs en/ru done (ARCHITECTURE, TESTS, README, TODO,
      D39 status). Farm mutate: 9 of 9 caught (run 20261205-115113-mutate). Not slow on the farm (20261205-120230): ordinary 476 passed, 1 skipped; smallest 439 passed, 38 skipped; lockdep on in all 6 VMs. Committed as `7dad707` at the user's word.
    - K8b3 errors and the guard: a failed deferred write, a previous value that fails its CRC, a stuck stripe and a
      discard drop P_new and mark the stripe; a bitmap of groups in RAM at D = 0 after their first error, their
      deferred stripes caught up first; a lowered D catches up the stripes over it first; tests with the injected
      errors of test_lower_errors.py; mutations by farm.py mutate; the full run.
      Plan proposed on 2026-12-05 after the commit of K8b2. Found in the code: the failed deferred write, the bad
      previous value, the stuck stripe and the discard already mark the stripe in K8b2 (its entry stale, freed by
      the op or the resync), so they need tests, not code. Every counted error goes through dcorr_error(ti), about
      17 calls. The guard: dcorr_error gains the slot (or none), sets a bit of the group in a bitmap of groups in RAM
      (set_bit, from completions; allocated with the pool, kept until the table goes); cache_stripe_kind defers
      nothing in a guarded group. Catch-up first: a flag set by the guard of a new group and by the message that
      lowers D; the worker then walks the used list of the pool and catches up at once the stripes of guarded groups
      and those over D, before the oldest-first rule. Counter 41 guarded_groups. Defaults proposed: a metadata or log
      error counts on the group of its area; an error without a slot (a failed flush) guards all groups. Tests: each
      error path with D = 1 (parity right on the lower device after the resync), the guard (RMW in the guarded group,
      deferral in another, kept over a suspend and resume, gone with a new table), a lowered D. D39 point 5 still says
      "until the next resume of the table": to become "until the table is replaced" (the user's default 5; the
      model resets guard at Recover, a crash, so it agrees). Docs: ARCHITECTURE
      (the guard), Interface (41 counters), D39 status "in the code", TESTS, TODO.
      The user agreed on 2026-12-05 ("Согласен со всем, делай K8b3"): the defaults and the term "group under guard".
      State (2026-12-05): code done. dcorr_error(ti, group) with DCORR_ALL_GROUPS (22 calls: slot, region or bitmap
      block, flush = all); dc->guarded (bitmap_zalloc at ctr, every table, not only with the pool), dc->catch_up_first
      (bit 0, set after the guard bit / by the message that lowers D, xchg); cache_guarded in cache_stripe_kind;
      cache_catch_up split into cache_catch_up_from; cache_catch_up_first walks the pool by stripe
      (new_parity_next) for entries over D or guarded; the worker runs it after the picked parity, before the picked
      data. Counter 41 guarded_groups. Bug of K8b2 found by the tests: a catch-up of an unmarked stripe that met a bad
      member set stuck without the resync bit (the model sets both): now marked. A test of K8b2 changed:
      [D lowered] now catches B up first, then RMW (rmw_chunks 1), so the cancel path is covered by a new test (a
      damaged chunk written in part puts group 1 under guard in the same pass). test_defer.py 10 -> 18 tests, 526 in
      all; Busy thread (group 0, every 3rd stripe 20..59, 50 ms) for the two tests of the catch-up first,
      normal_pools. vm.sh check clean; 17 tests passed in the VM, the timing ones 5 times. Docs en/ru: ARCHITECTURE
      (glossary row, stuck row, Deferred parity paragraph, Errors, message, 41 counters), D39 point 5 reworded and
      the model note, index status, TODO, TESTS, README.
      Farm mutate: 13 of 13 K8b3 mutants caught on both pools (20261205-150135-mutate); it showed two races of the
      tests on the smallest pools (the failed write: the crowded sync fails before the resync of the flush, so the
      stripe may still be marked; the discard: deferred_stripes read right after the discard), fixed by checking
      (deferred, resync) in ((0, 0), (1, 1)) and catch_ups grew by 1. Then all 22 mutants (13 + the 9 of K8b2,
      regenerated) against the final 18 tests on the ordinary pools: 22 of 22 caught (20261205-153142-mutate);
      no-cancel caught by the new test. Smallest pools in the VM: 15 passed, 3 skipped. Full farm run
      (20261205-155308, 1699 s): ordinary 525 passed, 1 skipped; smallest 486 passed, 40 skipped; no failure;
      lockdep on in all 6 VMs. Committed as `f7a0d41` on 2026-12-06.
  - The user's answers of 2026-12-05: every default below taken; resizing the pool at run time put into TODO.md
    for later. Defaults (were questions): 1. the pool: its size only a table argument, or
     a message too [argument only]; allocated at the constructor even at D = 0, or at the first D > 0 [first D > 0,
     kept until the table goes]; default size [8 MiB]. 2. default D [0]. 3. when the catch-up runs [when the worker
     has nothing else to write back, the oldest batch first; at once once the pool is half full; all at a suspend;
     not at a flush]. 4. a partial chunk [deferred after a read of the chunk, still saving m reads and m writes].
     5. the guard [any error counted on a slot of the group; until the table is replaced, not reset by a resume
     of the same table]. 6. three commits as above [yes].
  - K8c trace validation (moved here from K6 by the user on 2026-12-03, after the code of deferred parity by the
    user's choice of 2026-12-05): the debug build emits the events of the protocol of D37 and D39 (tracepoints), the
    trace of a run in the VM is copied to the host, and TLC checks that it is a behaviour of the model.
    The user agreed on 2026-12-06: 1. tracepoints in every build, off by default (not the debug build only);
    2. the cheap variant first, the trace projected on each stripe apart, the pools unbounded in the
    configuration of the trace, widened later if needed; 3. a command of its own, `farm.py trace`, for the tests
    of parity; 4. three steps, a commit each: K8c1 the model side (D40, model/Trace.tla, `tools/tlc.py --trace`,
    hand-written traces, right and broken), K8c2 the tracepoints and the fixture with a positive control, K8c3
    the farm [full].
    K8c1 state (2026-12-06): D40 written (en, ru) with the events, the raw trace format, the projection, the tables
    followed one at a time, the values as numbers of writes, the silent steps (CrashSlot, a damage only just before
    a read that fails its CRC, vol written to dur first); glossary term "Trace" / "Трасса". Parity.tla: SyncStart =
    SyncDue /\ SyncFlush, SyncClear = SyncClearAs(Clearing # {} \/ logStale), header "until the table is replaced";
    MUTATIONS clear-before-bits adapted; M1, S2, Faults, M1d match the old state counts. model/Trace.tla: TraceInit,
    TraceNext, LogOther, GuardOther, TraceDamage, invariant TraceLeft (violated = passed), register 1 + PrintT for the
    first refused event. tools/tlc.py: --trace FILE..., --traces (model/traces: ok-* pass, bad-* fail at the line in
    the "fails" field of their first Note line); the simulation option --traces renamed --behaviours. 14 traces (6 ok,
    8 bad), generated by a script kept outside the tree, all as expected. Docs: DEPLOY (en, ru), TODO (en, ru).
    tools/tlc.py M1 S2 Faults M1d S2d Faultsd: passed, the state counts of the table; --mutations: 18 of 18 caught.
    check-docs 0 problems. Not run again: M2, M2d, Live, Lived, Sim (the change is a split of definitions, the
    counts above show it). Committed as `aecaf93` on 2026-12-06.
  - K8c2, agreed by the user on 2026-12-06 ("Со всем согласен"; point 4: the driver changes, not the model). The
    events of a write back that succeeds are emitted at the submit of its job, after stripe_log_set; a failure at the
    moment the code finds it; completions in cache_finish_entry; OpEnd is put in by the projection. K8c2a, the model:
    1. reads before the bit of the log: logKnown only before a write goes in flight (StartRMW/StartDefer without a
    read, RmwRead/DeferRead ok, OpWrite, StartParity, StartPlain), not StartOp/OpRead; 2. SyncFlush with stripe
    operations going, no job in flight; 3. StartParity once the operation is computed (phase write); 5. ResyncEmpty:
    a stripe to resync whose data bits are all clear has the bits of its parity cleared; 6. MarkResync: a write back
    given up before its job marks its stripe, bounded by the failures; 7. event Outside (D40): reads of partial chunks
    and of the deferred member an operation writes again, when they fail, end the check of the stripe; 8. SyncBits
    may fail: back to idle, guard, bitDur old or new. New mutations, new traces in model/traces, D37 and D40 (en, ru).
    The long configurations (M2, M2d, Live, Lived) run whole at the end of K8 (the user); in K8c2a they are simulated
    with a bounded number of behaviours, as Sim. K8c2b, the driver: point 4, RMW and stripe operations no longer in
    one batch (cache_batch_class), so no operation by choice, with a test failing on the old code; the tracepoints;
    the fixture; a mutant of the driver as the positive control of the check.
    K8c2a state: Parity.tla changed (SetLog also for a parity entry or an operation; StartRMW/StartDefer need the
    log only without a read, RmwRead/DeferRead ok need it; StartOp without it, OpWrite with it; StartParity in an
    operation's phase write, an IF, as TLC evaluates both sides of a \/ in an action; SyncFlush without the ops
    condition; SyncBits may fail; ResyncEmpty; MarkResync bounded by CanFail and counted as a failure, only for a
    stripe with an operation, or not marked with a dirty data entry or a parity entry: with guard instead of
    CanFail, M1 went to 60M states). M1 4.6M -> 16.1M states. MUTATIONS: writeback-before-log and defer-before-log
    adapted, 3 new (op-write-before-log, resync-empty-written, sync-bits-fail-goes-on). Trace.tla: ResyncEmpty,
    MarkResync, SyncBits ok. tlc.py: OpEnd put in by the projection, Outside ends a stripe, SyncBits ok, d_now fixed
    after a Recover with SetD, --simulate. 22 traces (11 ok, 11 bad) as expected. D37 points 1, 5, 6, 8 and D40
    (en, ru), DEPLOY counts. Do not stop TLC with pkill (denied): TaskStop of the background task; a stopped run
    leaves its directory in ~/.cache/dcorr-tla/runs (8 GB), removed by hand.
    Trap: a TLC simulation keeps a function constructor assigned to a variable lazy, and a later action condition
    f[x] on it evaluates its body in the new state, where f is itself: StackOverflowError in a worker, and TLC
    hangs at 0% CPU. Hit by ResyncEmpty's bitRam'; fixed by TLCEval([...]); tlc.py now kills TLC on "Exception in
    thread". Results of 2026-12-06: M1 16.1M, M1d 67M, S2 276M, Faults 190M, S2d 646M, Faultsd 385M passed;
    M2, M2d, Live, Lived simulated 100k behaviours, Sim 200k, passed; 21 of 21 mutations caught (3 needed their
    text updated); 22 traces as expected; DEPLOY table updated, check-docs 0. K8c2a committed as 8f966b1. K8c2b started 2026-12-06.
    K8c2b state (2026-12-06, uncommitted): cache_batch_class gone, a batch is of one kind; new test
    test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write (mutant of the old code caught on the
    ordinary pools, run 20261206-115136-mutate; the smallest pools hold one stripe a batch). Tracepoints in
    src/trace.h (dcorr_stripe, dcorr_log, dcorr_table, key=value), CREATE_TRACE_POINTS in dm-dcorr.c, -I$(src)/src;
    dc->trace_id from a module counter; entries carry trace_start/trace_read/trace_state (cache_trace_start at the
    submit after stripe_log_set, cache_trace_end in cache_finish_entry/parity; MarkResync only if newly marked or an
    op write); op events after cache_stripe_compute from cache->op_trace; sync: SyncStart, SyncBits, LogClear,
    LogWrite, SyncClear, LogDone (stripe_log_trace_flushed), SyncLog. Fixture protocol_trace with --trace-dir
    (tracefs instance dcorr, global clock, lost events fail), trace_mark("Crash") in the copy test of test_defer.
    tlc.py: log blocks numbered per group. Checked: 2 traces pass (one write back, the crash of test_defer), the stuck
    test refused at StartPlain as its discard is untraced (expected, K10); mutant street-before-log: test passes,
    trace refused at StartRMW (VM: vm.sh sync, then cat the patched file into ~/corrdm, test --no-sync; the VM has
    no patch). Trap: the VM has no `patch`. Not slow on the farm with the fix alone: 485+1, 446+40.
    Traces of test_defer.py and test_log.py (26): 22 pass. The deferred member failing its CRC was refused at
    StartDefer after the Guard its error emitted: fixed, cache_write_back_defer reports the error (dcorr_error via
    cache_member_report, split from cache_member_valid) after the failed-read events; now passes. Refused as
    expected: 2 with discards (StartPlain, K10), 2 that set the log on the device behind the driver (Recover,
    set_logged / both copies invalid). The session crashed (143) once mid-run: farm.py stop cleans the VMs of the
    second host. Farm not slow on the final code (run 20261206-124523): 485+1, 446+40, lockdep on. Committed as `39e6a58`.
    K8c3, agreed 2026-12-06: farm.py trace (default test_parity, test_defer, test_log; marker untraced for discard
    and for the log changed behind the driver; TLC on the host, 4 at once; outcome refused; --patch for the positive
    control; no durations, latest untouched), then the full run, then M2, M2d, Live, Lived whole, one commit.
    K8c3 state: farm.py Trace written; first run 20261206-131011-trace: the host ran out of memory (4 TLC with the
    default heap, 8 GB each; it killed vm1's qemu and two services of the user, back up); TRACE_HEAP 1g in tlc.py
    (1 s a projection instead of 16 s, 22 own traces as expected); tlc.py --trace exits 2 when TLC gives no verdict
    and the farm calls that error, not refused. Markers untraced: 7 discard tests, 2 log tests. Real refusals, both
    of the emission, waiting for the user's agreement (driver): F1 StartParity emitted at the submit, though the entry
    is taken (CACHE_WRITING, deltas go to pending) at cache_pick_parity/cache_take_for_street: refused in
    test_old_parity_that_fails_its_crc (StartParity m10 after ParRead m9 failed) and the smallest crash test of
    test_defer (SyncClear clear=false, as the model put the late delta into the earlier snapshot); F2 LogSet emitted
    for a stripe whose bit is durable when its block is dirty from other stripes: refused in
    test_long_writes_cross_columns (SetLog with logKnown).
    F1 and F2 agreed and written (cache_trace_parity_taken in cache_pick_parity and cache_take_for_street; the read
    of a started write back pending in trace_read, its failure emitted at the end; LogSet only for a bit newly set;
    CACHE_TRACE_REPORTED gone). vm.sh check clean. Run 20261206-140506-trace: 33 refused, nearly all at SyncStart:
    the crowded flush (cache_write_back_parity) runs between the take of a parity entry and its I/O, and the model
    forbids SyncFlush with any job. A copy of the model with SyncFlush ignoring parity jobs broke LogCovers in M1
    (ParDone during the sync, SyncBits wrote a bit of parity still in the volatile cache). A copy with ParSend (a job
    of parity taken, then sent by the worker; ParRead/ParDone need it sent; SyncFlush and Outcomes ignore unsent
    ones; Trace.tla takes ParSend silently): M1 passed 24.3M states, 22 own traces as expected, all 65 traces of
    run 2 passed. Waits for the user's agreement (model change). Also: the D lowered case of
    test_a_member_deferred_already_is_read_before_it_changes_the_parity_of_new_data raced (the counters read once
    deferred_stripes is 0, before the RMW of the member); fixed in the test by waiting for rmw_chunks.
    ParSend agreed and in the model (Parity.tla: sent field, ParSend, Sent(s) in Outcomes and SyncFlush; Trace.tla
    silent ParSend; mutation par-send-during-sync caught, LogCovers); D37 point 8 and D40 point 5 (en, ru). TODO:
    section "Models of the protocols" (the user agreed; joining the models after the optimization stage, the user's
    choice). Run 20261206-155149-trace: 36+1 and 30+7, every trace taken, lockdep on. Control
    20261206-160941-trace (--patch write-back-before-log): 2 failed (test_a_failed_write_of_the_log...), the 64
    others passed with their traces refused (61 StartRMW, 3 StartDefer). Full run 20261206-162212: ordinary 526
    passed, 1 skipped; smallest 487 passed, 40 skipped; lockdep on in all 6. TLC with ParSend, all passed: M1 24.3M
    105 s, M1d 100.6M 419 s, S2 381.6M 2388 s, Faults 292.6M 1219 s, S2d 886.8M 5634 s, Faultsd 590.5M 2625 s, Sim
    200,004 behaviours 1010 s; 22 of 22 mutations caught; own traces as expected; DEPLOY tables updated (en, ru).
    Whole on 2026-12-06/07: M2 passed 1,284,819,038 in 7316 s; M2d stopped by the user's choice (host to be
    switched off) after 10 h at depth 38, 4.82G distinct, 645M on the queue, 240 GB of states; Live, Lived not
    reached. The user's choice of 2026-12-07: the four stay simulated, checked whole once at the end of the
    correction stage (TODO Models of the protocols, Stages 1; DEPLOY sentence). Simulated again with ParSend
    (tmp/tlc-sim.txt): all four passed, 100,008 behaviours, 146-161 s, the DEPLOY rows hold. check-docs 0
    problems. Committed as f752f14.
    The order of the stages agreed by the user on 2026-12-06: D41 (en, ru), TODO Stages rewritten (correction,
    refactoring, the requirements that change the format or a hot path, baseline, optimization, models joined, the
    other requirements, release).
