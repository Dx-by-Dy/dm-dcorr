# K10c, K10d. The rebuild with a discarded member

Done: `e51f78e`, `5ed93cb`, `e221893`, `c2c267f`, `cf55390`, `e371e3f`, `71d20de`, `2fac6e3`, `e9d0e92`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- The order after K10, AGREED on 2026-12-10:
  - K10c the read during a discard, committed as `e51f78e` on 2026-12-10, the stages (refactoring into correction) as `5ed93cb`: one hold of
    the lock in cache_discard_part (cache_clear_bits, cache_zero_cleared, cache_clear_parity instead of
    cache_clear_region); test_a_read_during_a_discard_never_returns_data_older_than_the_last_write (failed in 13 of 13
    runs before the fix), test_a_discard_has_a_stuck_stripe_tried_again (a gap the mutant stuck-kept showed). Farm: not
    slow 20261210-131048 524+1 / 479+46, lockdep on in all 6; trace 20261210-132757 all taken; mutate 20261210-133143 4
    of 5, the fifth caught since (20261210-135117); trace of test_parity.py 20261210-135715. 567 tests. docs/ru to catch up at the end of K10d: README, ARCHITECTURE, DECISIONS (D41, D43),
    DIAGRAMS, TESTS, TODO.
  - K10d the rebuild with a discarded member, the idea of the user (TODO.md): the model and the decision first, with
    every configuration but M2d checked whole (about 4.5 h), then the driver, its tests and the trace.
    K10d AGREED with the user on 2026-12-10, in three commits (K10d1, K10d2, K10d3 below).
    **The problem.** X discarded, Y of the same stripe damaged: until the resync the parity on the device encodes the old
    data of X, but the rebuild takes X as zeros, the value of Y fails its CRC and the stripe is stuck, though the data
    to rebuild Y is there (the item of TODO.md "A rebuild takes a discarded member as zeros").
    **The rebuild.** Only in a stripe marked for its resync, per sector, the value of Y taken only if both copies of its CRC
    agree (as now). Tries in order: (1) members with a clear bit as zeros, as now; (2) all of them among the unknowns, if
    the parities suffice (no search of subsets: the user agreed that a nearly empty stripe may fail); (3) read below:
    those their CRC accepts, or that have a tombstone, known with that data, the rest zeros. A wrong try is safe, the
    CRC of Y rejects it. A failed read of a discarded member below is no error: no counters, no guard, no log.
    **The tombstone** (from the user's question whether to zero the CRCs at a discard at all, D26). Zeroed CRCs keep a range
    whose bitmap block is lost in both copies from returning old data; but the old data of X is of use until the resync.
    So the sync that makes the clear durable writes into the entry of X zeros if the parity recomputed is durable or the
    stripe has no data left, else the tombstone, a special value that matches no data (as zeros, chance 2^-64), so D26
    stays. After the resync it is replaced by zeros; one left is safe, a later rebuild fails at worst. It matters where
    a sync comes before the resync (a barrier, crowded areas, as in a large fstrim; a plain flush resyncs first) and
    after a crash. The format changes, allowed until 1.0.0. Limit: try 3 needs the parity on the device caught up at the
    discard, as a discard drops the deltas of the parity entries; and a member deferred is an unknown, its data below is
    not what the parity on the device encodes.

    **K10d1, the model and D44. State on 2026-12-10, NOT committed, in the working tree:**
    - model/Parity.tla: constant Tomb; crc[d] = {Tomb} a tombstone, {} zeros; Rebuilds with the three tries (Solve,
      zeros, below), FromParity(d, Q, U, val), Cleared, FromNew with cleared deferred members as unknowns; nent kept in a
      marked stripe until its resync, its op or ResyncEmpty, for a rebuild alone (StartOp takes it only if ~resync);
      Recomputed, Zeroable, Synced(clean), the choice clean as a tombstone may stay; helper variable held and the
      invariant DiscardRebuild. ~resync alone is not "recomputed": a sync may come between OpCompute and the parity.
    - every .cfg and trace_files of tools/tlc.py: Tomb, DiscardRebuild. R2d.cfg: MaxWrites 2 -> 3, as try 2 needs it.
    - model/MUTATIONS: 37 (resync-from-new-data instead of discard-keeps-new-data; new discard-drops-new-data,
      discarded-not-unknown, discarded-not-read, no-tombstone, tombstone-dropped-early). 37 of 37 caught.
    - model/traces: 4 new (ok-rebuild-discarded, ok-rebuild-discarded-crash, ok-rebuild-deferred-marked,
      bad-rebuild-discarded-refused), 51 in all, 26 ok and 25 bad, all as expected.
    - 166 traces of the farm (20261210-132757, 20261210-135715) checked: 158 taken, 8 refused at OpReadDone, from exactly
      three tests whose stripe the driver leaves stuck: test_log.py::test_a_stuck_stripe_keeps_its_bit_and_a_new_table_
      tries_it_again, test_parity.py::test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written,
      test_parity.py::test_a_discard_has_a_stuck_stripe_tried_again. Expected until K10d2.
    - Whole on the final model already: M1 68,885,468 (76 s), M1d 290,403,107 (349 s). R2d before Zeroable 325,747,001
      (456 s), running again. All large ones simulated with 30,000 behaviours, passed.
    - THE LONG CHECK, started on 2026-12-10 about 15:00 as a background task: ~/.cache/dcorr-tla/k10d1/run.sh, from a copy
      of model/ and tools/ there (sha256 of Parity.tla begins 38a0df04), the results a line each in result.txt there
      ("done" at the end), the outputs in NAME.txt. Order: R2d, Live, Faults, Faultsd, S2, M2d and Sim simulated, S2d, M2,
      Lived (last, under MemoryMax=28G with --memory 24g: it took 26 GB before and has about 1.5 times the states now, it
      may die of memory: then simulate it and tell the user). States are about 1.5 times those before, so 7 to 9 hours.
      No VMs of the farm or of development meanwhile. If the host rebooted, run what result.txt lacks.
      STOPPED at 15:54 by Claude Code, the host low on memory, with R2d, Live and Faults passed. Continued at 16:29, agreed
      with the user, by rest.sh there as the user service dcorr-tla (MemoryMax=28G): Faultsd again, S2, M2d and Sim
      simulated, S2d, M2, Lived; lines appended to result.txt, "done" at the end. Do not start run.sh, it empties
      result.txt. State: `systemctl --user status dcorr-tla`; stop: `systemctl --user stop dcorr-tla`.
      Checkpoints off since 20:10 (`-checkpoint 0` in tools/tlc.py, with K10d1, and in the copy), agreed with the user: from
      M2 on; S2d still has them. One took 103 GB and 6 minutes, and M2 with them might not have fitted on the disk.
      At 21:02 S2d had 44 GB of the disk left and about 450M states to go, some 94 bytes each: the contents of its three
      checkpoints, 200 GB, freed by punching holes, the files and their sizes kept; the search does not read them, but it
      cannot be recovered from them. If S2d fails at its next checkpoint, run it again alone, after Lived.
      RESULTS (result.txt): R2d 342,297,325 483 s, Live 137,749,307 496 s, Faults 1,224,067,584 1354 s, Faultsd
      2,492,918,460 5234 s, S2 1,208,275,660 3200 s, S2d 2,730,650,793 9888 s, M2 3,141,129,098 8637 s, all passed;
      M2d 100,008 behaviours 55 s, Sim 200,004 312 s simulated, passed. Lived whole died of memory at 00:07 on 2026-12-11
      (64,604,322 distinct after 150 s, 26.6 GB of 28; Lived-whole-oom.txt): simulated instead, 200,004 behaviours by
      TLC in 339 s, passed (Lived-sim.txt), the
      user's choice. LIVED WHOLE once the user gives the host more memory (a later step, not K10d1).
    - The English docs are written on 2026-12-10: D44 and its table row, D26, D43, TODO, TESTS (the three refused tests),
      the glossary (Tombstone), DEPLOY but its results. LEFT, once the long check ended: in DEPLOY.md "Checking the
      model" the rows of the table (states, times, M1 and M1d too), the dates and "on the model of D43" -> D44, the paragraph
      "On 2026-12-10 a write of the log that succeeds" (its rows are all new then, so it can go), the memory of Lived, and
      R2d.cfg with three writes. Then git diff --check and a last reading of the diff.
    - DONE on 2026-12-11: DEPLOY "Checking the model" (results of 2026-12-10 on D44, rows, Lived simulated by TLC, no
      checkpoints, R2d three writes, the D43 paragraph gone), TODO "Two configurations are only simulated";
      git diff --check clean, check-docs --no-mermaid 0 problems.
    - Committed as `e221893` on 2026-12-11. NEXT: K10d2 (present its plan first). Lived whole later, on more memory. No farm run: the
      driver has not changed.

    **K10d2, the driver: the three tries** (explain the code first if it departs from this). STARTED 2026-12-11.
    The user's choices of 2026-12-11: (1) try 3 takes a sector of a cleared member if ONE copy of its CRC accepts it
    (cheaper; the CRC of Y checks anyway); (2) the new tests on a small stripe of their own format, c = 6, m = 2, more
    chances to find problems; (3) outside as small as possible, so the driver and the model differ as little as they can.
    As the model has it (Rebuilds, `below`): a cleared member whose CRCs are zeros in both copies is zeros in try 3; one
    with a CRC that accepts its data below is known with it; one whose CRC is not zeros and accepts nothing (damaged
    below, read failed, metadata lost) fails try 3 at that sector, not zeros. The trace cannot damage a cleared member
    (TraceDamage and Rebuild want bitRam), so a rebuild that fails for that is outside; to tell the user, with the option
    of letting Trace.tla damage a cleared slot instead.
    State on 2026-12-11, NOT committed: src/rebuild.c (cache_rebuild_take, cache_rebuild_cleared, cache_rebuild_chunk
    with the tries; outside of marked && entry gone; outside now: try 2 with others|deferred|cleared over m, try 3 with
    a member written since the sync not by the zeroing (lead CRC not zeros), a failure blocked by a cleared member
    when the unknowns fit the parities), cache_internal.h comment. Tests: test_rebuild.py 3 new (6 + 3 + 1 cases),
    the three stuck tests on m + 1 damaged. On the smallest pools try 3 fails (2 crowded flushes zero both copies before
    the op, checked): the variants needing it are normal_pools (NEEDS_BELOW) until K10d3, which must drop that mark.
    vm.sh check clean; vm.sh test 34 passed, -s 25 passed 9 skipped. Before the fix (HEAD rebuild.c in the VM copy):
    7 of the new fail; quietly[damaged|unreadable] pass there (for the mutant errors-counted); the deferred test failed
    only once the read was queued before the worker took the discard (else the resync of B came first).
    COMMITTED as `c2c267f` on 2026-12-11. Mutants in /tmp/k10d2/mut: no-try-2, no-try-3, try-3-both-copies, errors-counted, cleared-deferred-as-zeros.
    Farm, all done 2026-12-11, VMs stopped: not slow 20261211-111843 from fresh boots 535+1 / 485+51, lockdep on in all
    6; trace --reuse 20261211-113613 79+1 / 62+16 + 2 refused (quietly[damaged|unreadable] on the smallest, at Rebuild
    ok=false: crowded syncs zeroed the CRCs of X, the model has Tomb and takes X below); the three refused before are
    taken. mutate --reuse 20261211-114127: 5 of 5 caught on the ordinary pools; no-try-3, try-3-both-copies,
    errors-counted not caught on the smallest (try 3 impossible there until the tombstone).
    English docs done: ARCHITECTURE (Rebuild, glossary row), D44 "In the driver" and table, TODO, TESTS (577, 536, 51,
    rows, mutations, traces, not tested yet), README 577, DIAGRAMS "Behind the code since D44" above the rebuild.
    check-docs 0 problems, git diff --check clean. The user reviewed the diff on 2026-12-11 and asked for the commit.
    For K10d3: drop NEEDS_BELOW (normal_pools of the try-3 cases) and check they pass on the smallest; the
    quietly[damaged] trace stays refused even with the tombstone (the driver takes X below unchecked, the model cannot
    damage a cleared slot): ask the user, Trace.tla damaging a cleared slot before a failed Rebuild, or untraced.
    - src/rebuild.c, cache_rebuild_chunk: per sector, after the try as now, if marked: the clear data columns not deferred
      as unknowns, then their data below. They are read only if the first two tries failed, without counting errors
      (cache_rebuild_member counts and logs: a quiet variant); their metadata through metadata_copy_entries. A deferred own
      member (from_new): the cleared deferred members as unknowns, always enough parities (D <= m).
      cache_rebuild_sector takes erased[] and zero[]: the tries are other contents of both.
    - result->outside no longer for marked && entry (added in K10b2), the comments of rebuild.c and cache_internal.h with it;
      check that the others (written_any in a marked stripe, more erased than parities at different offsets) still hold.
    - The three tests above get a stuck stripe another way: m + 1 members damaged. New tests: Y rebuilt by a read and by a
      resync with one X discarded (tries 2 and 3 told apart by the number of clear members against m), several discarded,
      X damaged below too, a discarded member that fails to read counted nowhere, a deferred Y with X discarded. Each must
      fail on the driver before.
    - vm.sh check; farm run -m "not slow" from fresh boots, trace, mutate (no try 2, no try 3, one copy of the CRC
      enough, errors counted). Traces where a sync or a crash came before the resync may be refused until K10d3.
    **K10d2b, the choice of the parities** (the user's agreement of 2026-12-11, the first item, now removed, of "A rebuild fails in places where
    the information it can trust is enough" in TODO.md): cache_rebuild_sector takes the first parities not erased; the
    model (Solve) tries every Q. Try the choices of n of the parities not erased in turn, the CRC of the member deciding.
    No change of the model. A test that fails on the driver before: a marked stripe whose first parity is stale and
    passes its CRC by the trailing copy. Present the plan first.
    AGREED 2026-12-11: no bound on the choices (a bound, or modes of the driver, in TODO_OPTIMIZATION.md "Parity");
    in every stripe. State, NOT committed: cache_rebuild_sector solves with a given choice, cache_rebuild_take
    enumerates the choices (u8 arrays); test_a_stale_parity_that_passes_its_crc_is_passed_over[read|resync]
    (normal_pools, faulty_stack, first parity's writes fail): passes on the new driver, both fail on HEAD rebuild.c.
    Docs: ARCHITECTURE Rebuild, TODO item 1 removed (items renumbered 1-5), TODO_OPTIMIZATION, DIAGRAMS line, TESTS
    579 / 538 / 53, README. Mutant /tmp/k10d2b/mut/first-choice-only.patch. vm.sh check clean. Farm done, stopped:
    not slow 20261211-122930 fresh boots 537+1 / 485+53, lockdep on in all 6; trace 20261211-124655 81+1 / 62+18 + the
    same 2 refused (quietly[damaged|unreadable], smallest); mutate 20261211-125140 caught on the ordinary (2 of 33),
    skipped on the smallest. TESTS.md has them. COMMITTED as `cf55390` on 2026-12-11.
    **K10d3, the driver: the tombstone**, with items 1 (the leading copy decides, also for parity members) and 2 (each
    cleared member zeros / known / known unchecked with a tombstone / unknown, one try) of that TODO item, the model
    first for both. The user's choice of 2026-12-11: check the changes of the model quickly, the large configurations
    by simulation; the whole runs of every configuration after the presentation (about 2026-12-17), when convenient.
    Also: Trace.tla may damage a cleared slot before a failed Rebuild (quietly[damaged] stays refused otherwise).
    PROPOSED 2026-12-11, three commits: K10d3a the model (a variable for the value written back since the last sync
    in this table, Accept in a marked stripe by it or by both copies; the classifying try, and a fourth with the
    tombstones unknown if agreed; Trace.tla damaging a cleared slot; D45 the leading copy, D44 updated; quick checks:
    M1, M1d, R2d whole, the rest simulated, the mutations, model/traces and the farm traces); K10d3b the driver
    without a change of format (metadata_copy_entries tells which copy is left; the leading copy for a chunk written
    back since the sync; the classifying try; outside revisited; tests failing before); K10d3c the tombstone (format,
    metadata_zero_leads, zeros after the resync, NEEDS_BELOW dropped, syncs before the resync by barrier, crowded and
    crash, D26 kept, fstrim measured; docs/ru of K10c, 5ed93cb and K10d, check-docs).
    Found while planning: after a crash the leading copy may hold the CRC of data that never landed (a settle puts
    the trailing copy right only at some reads), so the leading copy alone decides only for a chunk written back
    since the last sync in this table. The leading copy for parity members dropped: K10d2b passes over a stale parity
    already, and the model has no CRCs of parity.
    AGREED 2026-12-11 (the user): (1) the leading copy decides only for a chunk written back since the last sync in this
    table; (2) no leading-copy rule for parity members; (3) a fourth try, the classification with the tombstones as
    unknowns; (4) no D45: written into D42 point 4 and D44, the documents are to be reshaped in T5 anyway; (5) the
    tombstones replaced by zeros after a resync by a stripe operation and after ResyncEmpty alike, with a note in
    TODO_OPTIMIZATION.md. Started K10d3a.
    K10d3a state 2026-12-11, NOT committed: Parity.tla `fresh` (set by DataDone ok, None at a failed write, a sync, a
    crash), Accept in a marked stripe crc = {r} or fresh = r, FreshRight; Rebuilds: Tombs, Damaged, tries 3 and 4
    (Solve(U \cup Damaged, below), Solve(U \cup Damaged \cup Tombs, below)); DiscardRebuild with Lost and Tombs;
    Trace.tla: Erased checked by ReadOf, TraceDamage of a cleared data slot (only those the event names); R3.cfg (3 + 2,
    no crash) new; MUTATIONS 41: discarded-not-unknown removed (covered by tries 3/4, not found any more), new
    damaged-below-known and tombstones-never-unknown (R3), fresh-kept-at-crash, fresh-at-failed-write (FreshRight);
    the texts with UNCHANGED crc updated. Traces 55: new ok-rebuild-marked-fresh (refused without fresh, checked),
    bad-rebuild-fresh-after-crash, ok-rebuild-discarded-damaged, bad-rebuild-discarded-damaged-refused.
    Whole: M1 70,445,218 80 s; M1d 297,168,961 380 s; R2d 346,835,285 511 s; R3 29,722,185 63 s. Mutations 41/41,
    traces 55 as expected. Running: Live whole, the others simulated, Lived by TLC simulated, the farm traces of
    20261211-124655 again. Docs: D42 point 4 and its model paragraph, D44 points 1, limits, model; DEPLOY left.
    The driver (K10d3b) must report a cleared member that failed below among the members of Rebuild/OpReadDone.
    Live whole 140,868,807 547 s; simulated 200,004 behaviours each: M2, S2, Faults, S2d, Faultsd, M2d, Sim, Lived (TLC);
    farm traces of 20261211-124655: 143 taken, the same 2 refused. COMMITTED as `e371e3f` on 2026-12-11. Now K10d3b.
    K10d3b PLAN presented 2026-12-11 (driver changes explained first, waiting for the agreement):
    - metadata_copy_entries: `single` becomes which copies are held (a mask), and a new `fresh`, the sectors of the
      chunk whose write back succeeded since the last flush (area->sectors; set only by an ok write back, so failed
      ones are out; zeroed chunks never have their bit set, so they do not reach the rebuild of their own).
    - cache_rebuild_take, marked stripe: lead accepts and (trail accepts or the sector fresh); with one copy left: the
      leading one and fresh takes, the trailing one alone never; unmarked as now (either copy).
    - the early -EIO + outside for marked && own_single goes: per sector as above; a failure with a copy lost stays
      outside (the model does not see the lost copy and may take by crc = {r}).
    - try 3 classifies: a cleared member at a sector is zeros (both CRCs zeros), known (a copy accepts), else an
      unknown (damaged, unreadable, metadata lost); the `blocked` failure goes; those unknown at a solved sector are
      named in result->others (the trace damages them, Damaged of the model) and so count in the outside of more
      unknowns than parities. Try 4 (tombstones unknown) comes with the tombstone in K10d3c.
    - outside of `marked && written_any` narrowed: only if a data member written back since the last sync has, at a
      sector solved, a leading CRC equal to the trailing one (the same data written again: one value for the driver,
      two for the model, whose trace gives each write its own); else the fresh rule would never reach the check.
    - tests: member rewritten while the first parity's write fails, then damaged itself (fresh takes it); the same with
      the trailing metadata block failed to write at a sync before (lead left); two discarded, one damaged below (try 3
      unknown); quietly[damaged|unreadable] now rebuilt on the ordinary pools, NEEDS_BELOW until K10d3c.
    AGREED 2026-12-11 and done, NOT committed: metadata.c/h (copies, fresh), read.c, parity.c, rebuild.c,
    cache_internal.h; tests: test_a_member_written_back_since_the_sync_is_rebuilt_by_its_leading_copy[kept|lost]
    (FaultyStack, normal_pools), DISCARDS "two-damaged", quietly all NEEDS_BELOW and rebuilt. vm.sh check clean;
    vm.sh test 37 passed, -s 20 passed 17 skipped; on the old driver (HEAD src in the VM copy, --no-sync) the 6 new or
    changed fail (EIO, or rebuilt 0 at the resync). Counts: 583, 542 not slow, 59 skipped on the smallest (to check
    against the farm). Mutants in /tmp/k10d3b/mut: no-fresh, copies-ignored, cleared-unknown-as-zeros (mutate), and
    again-ignored (trace --patch, should make [same] of the both-copies tests refused). Docs done: ARCHITECTURE,
    D42 Outside list, D44 In the driver, TODO (item list renumbered 1-4), TESTS, README, DIAGRAMS line. Farm: not slow
    --keep, then trace --reuse, mutate --reuse, trace --patch again-ignored, stop.
    Farm, all done, VMs stopped: not slow 20261211-144105 from fresh boots 541+1 / 483+59, lockdep on in all 6;
    trace --reuse 20261211-145835 85+1 / 62+24, none refused ([kept] is a checked Rebuild, [lost] Outside, the
    cleared damaged member named as members [2]); mutate 20261211-150347: 3 of 3 caught on the ordinary (no-fresh
    2, copies-ignored 1, cleared-unknown-as-zeros 4), no-fresh and cleared-unknown-as-zeros not on the smallest
    (tests skipped). again-ignored NOT caught by trace 20261211-150951: the [same] tests fail the parity writes and the
    model may have them landed; only a member written without parity in a stuck stripe with the same data would need
    it; kept as conservative, written in TESTS.md. COMMITTED as `71d20de` on 2026-12-11. Now K10d3c, its PLAN presented 2026-12-11, waiting for the agreement: (0) model, Synced chooses per data slot, not once per sync (a crash between the metadata writes of a sync, a failed block); (1) DCORR_METADATA_TOMBSTONE, a distinct constant per sector, v1 kept; (2) metadata_zero_leads asks the cache per zeroed chunk: zeros if its stripe is settled (not marked, no parity of new data) or has no data, else the tombstone; (3) a RAM bitmap of stripes that may hold one, set at the sync that writes one and at the load for the stripes of the log; each sync zeros the tombstones of those settled or empty, area by area, so resync, catch-up and ResyncEmpty alike; (4) rebuild: tombstone known unchecked at try 3, unknown at try 4; (5) tests: NEEDS_BELOW dropped, barrier / crowded / crash before the resync, tombstone gone after a resync and after ResyncEmpty, D26 with a tombstone; mutants; (6) measure fstrim and the hold of the lock with patches outside src; (7) commits: K10d3c1 model, K10d3c2 driver, K10d3c3 docs/ru + check-docs.
    AGREED 2026-12-11 (the user: yes to all three; the tombstone 0xC1A0DE5ADEADDA7A, the low half DEADDA7A the user's, the high
    half mine). K10d3c1 done, NOT committed: Synced(clean) with clean \in SUBSET Zeroing (the data slots clear, not
    zeros, of a stripe zeroable), MUTATIONS no-tombstone text, D44 "for each slot apart", DEPLOY counts. Whole: M1
    71,844,184 84 s; R3 29,722,185 62 s; M1d 302,948,797 378 s; R2d 351,847,711 522 s; Live 143,666,185 555 s.
    Mutations 40/40 caught, model/traces 55 as expected, farm traces of 20261211-145835 147 passed. Simulated 200,004
    behaviours each: M2, S2, Faults, S2d, Faultsd, M2d, Sim, Lived (TLC). COMMITTED as `2fac6e3` on 2026-12-11. Now K10d3c2, the driver.
    K10d3c2 done, NOT committed: dcorr-format.h DCORR_METADATA_TOMBSTONE; metadata.h/metadata_trail.c (metadata_tomb_fn,
    metadata_write_trails(mc, tomb, ctx), metadata_zero_leads asks per chunk, metadata_zero_tombs, metadata_crc_tomb);
    parity.c (cache_stripe_settled, cache_tomb, cache_zero_tombs, tombs set at cache_resync_logged); cache.c/
    cache_internal.h (cache->tombs); sync.c; rebuild.c (tombs sectors known unchecked at try 3, fourth try, outside with
    entombed). Tests: harness TOMBSTONE, slot_entries; test_rebuild: tombstone test [barrier|crowded|crash x two|
    one-damaged], tombstones gone with no data left, NEEDS_BELOW dropped (two-damaged stays normal_pools: a tombstone
    hides damage below, 3 unknowns for 2), quietly on both pools. vm.sh check clean. Old driver: 7 new fail ordinary,
    7 newly enabled fail smallest. Farm: not slow 20261211-221542 fresh 548+1 / 497+52, lockdep on in all 6 (the test
    changed after it, two discarded in the intact case, rerun by vm.sh, trace and mutate); trace 20261211-223420
    92+1 / 76+17, 20261211-231555 test_rebuild 44 / 34+10, none refused; mutate 20261211-223950 6 of 6 (tomb-checked
    ordinary not caught then), 20261211-230909 tomb-checked caught 3 / 7. Measured (VM, 30+2, 1 GiB groups, 1858 MiB
    then a whole discard + flush): before 1272 writes 66 MiB 0.75 s, after 2168 writes 120 MiB 2.28 s; lock hold
    max 0.31-0.75 ms, 42-45 ms total over 480 parts. Docs: ARCHITECTURE (glossary Tombstone, Pin, rebuild paragraph),
    D26/D44 rows, D44 In the driver, TODO, TODO_OPTIMIZATION numbers, TESTS, README 590, DIAGRAMS line. COMMITTED as `e9d0e92` on
    2026-12-11. K10d3c3 dropped on 2026-12-12: docs/ru moved to the end of T5; K10d DONE with `e9d0e92`.
    - dcorr-format.h: its value, an entry of 64 bytes; dcorrsetup if it prints entries. src/metadata_trail.c,
      metadata_zero_leads: zeros or the tombstone by the stripe of the chunk (recomputed and nothing of its parity
      pending, or no data left). After the resync the clear members with a tombstone are handed to metadata_zero; whether
      at ResyncEmpty too is a question of cost: areas of all the columns, the pool holds 32. rebuild.c takes it in try 3.
    - Tests: the three syncs before a resync (barrier, crowded, crash), D26 kept (the tests of a range read only), the
      tombstone gone after the resync. Measure a large fstrim: metadata writes, crowded flushes, time, before and after;
      also how long the lock is held at a discard since K10c, not measured then.
    - docs/ru for K10c, 5ed93cb (D41, stages) and K10d: moved to the end of T5 (2026-12-12); the items of TODO.md
      were closed in `e9d0e92` already.
