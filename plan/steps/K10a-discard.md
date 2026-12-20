# K10a, K10b. Discard and write zeroes

Done: `4710e49`, `77863db`, `ac5134b`, `70eabcb`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K10 discard and write zeroes with parity. Plan agreed 2026-12-09 (the user's answers; K10 starts in a new
  session, read this item and the Traps first):
  - K10a the model and D43 "Discard and write zeroes with parity" (en only, ru at the end of K10). Discard(d) of a
    whole chunk in model/Parity.tla (write zeroes the same action, its partial ends are writes): enabled with no
    write back in flight (the driver waits, cache_discard_bios: cache_wait_until !cache_peek_writing); drops dent[d],
    clears bitRam[d], marks resync[st] and clears stuck[st] (cache_clear_region), the parity entries of the stripe
    drop what they hold, a deferred member leaves the parity of new data and the stripe is recomputed with it as
    zero (test_a_discard_of_a_deferred_member_has_its_stripe_recomputed). bitDur follows by the sync (bitDur' =
    bitRam in SyncBits already); a crash before it keeps the old data and its CRCs, as D20 and D26 say (the entries
    are zeroed at the sync: model the CRC side as the model has crc). A cleared member is a known zero at a
    rebuild, not an erasure (rebuild.c:481 already reads a member discarded meanwhile as zeros). ResyncEmpty exists.
    Invariants take a cleared member as Zero (ReadAt already does). Mutations in model/MUTATIONS: discard unmarked,
    delta kept in a parity entry, deferred member taken from P_new after its discard, a zero taken before the clear
    is durable. Own traces: ok-discard, ok-discard-deferred, bad-discard-unmarked, bad-discard-delta-kept. Checks
    (the user's choice): every configuration whole with tlx (~3 h; M2 63 min, S2d 42, Faultsd 23, Lived 21 with
    --memory 24g, S2 17, Faults 11), Sim and M2d simulated as always; then DEPLOY rows all of the new model and drop
    the note of 2026-12-09 that the rows are mixed. Present the model change and D43 before writing the driver.
  K10a state (2026-12-09): the hole found before writing the model: a discard marks the stripe but does not set its
  bit in the log, so a sync before the resync (crowded flush of the discard, sync of a first write back after it)
  makes the clear durable and a crash leaves the stripe unprotected (LogCovers). The user chose (a): the log bit set
  and waited for before the clear; a failed log write fails the discard with EIO, clears nothing of that stripe.
  Model: disc (in ctlv), DiscardReq (Env, counted in MaxWrites), Discard (Worker, no job and no op anywhere, needs
  logKnown for a member written; drops dent, clears bitRam, marks, unsticks, DropPar, nent None), DiscardFails
  (logStale), SetLog for a stripe with a discard of a written member waiting, Clearable leaves such a stripe, Quiet
  needs disc = {}; crc Init {} and Synced {} for bit clear (bitRam, not bitDur: with bitDur clear-before-bits and
  sync-bits-fail-goes-on were caught by CrcCovers first), CrcCovers only for bitRam. M1 whole 48,032,133 48 s;
  31 of 31 mutations caught (4 new: discard-unmarked AtRestConsistent, discard-before-log LogCovers,
  discard-keeps-new-data OpDataRight M1d, discard-zeroes-crc CrcCovers); discard-keeps-delta is equivalent (passes
  M1: a marked stripe starts no parity write back and its op replaces the entries), so no such mutation and no
  bad-discard-delta-kept trace. The 38 own traces as before. Own traces of discard moved to K10b with the events,
  the projection and the Trace.tla step (they need the driver's events): ok-discard, ok-discard-deferred,
  bad-discard-unmarked, bad-discard-before-log. D43 written, D33 last point and index row, TODO_OPTIMIZATION two
  items, TODO item of the hole. Full check: 9 whole passed (/tmp/k10a-tlc.txt, DEPLOY rows updated: M1, M1d, R2d,
  Live, Faults, S2, Faultsd, S2d, M2); the run was killed for low memory as Lived started (the dev VM was up, swap
  full): stop the VMs before whole checks. Sim, M2d simulated and Lived whole rerun (/tmp/k10a-tlc2.txt): passed;
  DEPLOY table and text all of the model of D43, 31 mutations in 33 s. K10a committed as `4710e49`
  on 2026-12-10, with D40, DEPLOY, TODO and TESTS saying that only the events of discard are missing. The Russian
  versions have yet to catch up on all of K10a: DECISIONS (D43, D33, D40), DEPLOY, TODO, TODO_OPTIMIZATION, TESTS.
  K10b also: the driver sets the log bit in cache_discard_bios before clearing (stripe_log_set per stripe of a set
  bit), EIO on a failed log write; a test failing on the old code (discard, sync, crash before resync, parity of
  the stripe checked); events for the request of a discard (the model needs disc before SetLog) and its fail.
  K10b1 state (2026-12-10): agreed (stop at the first failed write of the log, two commits, events from the worker)
  and written: cache_discard_part, written_find, stripe_log_set with a mask, stripe_log_block_left. 4 new cases
  (test_log.py 3, test_crash.py 1), 562 tests; test_a_discard_writes_no_data_below now expects 2 writes of the log;
  test_a_reload_after_a_failed_suspend[discarded] takes a crowded flush for the barrier on the smallest pools (the new
  table now finds the stripe in the log). 6 of 6 mutants caught (20261210-092113-mutate). First not slow run
  20261210-090413: only that test failed; again after its change, 20261210-095341: passed, see its summary.txt. Committed as `77863db`.
  docs/ru to catch up on K10b1 too: README, ARCHITECTURE, DECISIONS, DIAGRAMS, TESTS, TODO.
  dm-dust and dm-log-writes have no write zeroes: zeroout over them comes as ordinary writes.
  K10b2 state (2026-12-10), committed as `70eabcb`, the model fix before it as `ac5134b`: agreed with variant A (Outside) and a step of Trace.tla alone; events, Trace.tla
  (DiscardGivenUp), 7 new own traces (45), 2 new cases in test_rebuild.py (564 tests), docs en and ru done but the
  results of the runs in TESTS, check-docs 0 problems. Farm: not slow 20261210-103845 522+1 / 479+44, lockdep on;
  mutate 20261210-110020 2 of 2 (no-mark 12 of 71, new-parity-ignored-once-marked 2 of 71, both pools); traced mutants:
  no-log 20261210-110851 12 refused at Discard, no-mark 20261210-111353 2 refused at StartRMW, no-outside
  20261210-111837 4 refused at Rebuild and OpReadDone. trace 20261210-105552: 68+1 / 57+11 and ONE REFUSED on the
  smallest, test_a_discard_whose_write_of_the_log_fails_clears_nothing_more at SyncClear: the model keeps logStale after
  a later write of the log succeeds, until a sync writes it; the driver's block is no longer dirty. Not of discard.
  Proposed as a step of its own before the commit of K10b2: LogDone that succeeds with the bits of RAM ends logStale in
  Parity.tla (tried on a copy: the trace passes). AGREED and done, variant A of the checks: LogDone, invariant LogFresh in every
  cfg and in trace_files, mutation log-failure-forgotten (32 of 32 caught), traces ok-log-written-again and
  bad-log-not-written-again; whole M1 46,844,807, M1d 194,207,846, R2d, Live 93,677,483, Faults 622,403,859, the others
  simulated, all passed; the 126 traces of 20261210-105552 rechecked, all taken. Two commits, done: K10 is
  done. Next change of Parity.tla: the rebuild with a discarded member (TODO.md, the idea of the user), to be
  placed before or at the start of K11, or what the scrub needs; the whole checks then, for both.
  K10b2, found from reading before its start, settled since: (1) the model gives up the parity of new data at a discard
  (nent None), the driver keeps its entry until the resync, and cache_rebuild_chunk uses it in a marked stripe too:
  with a deferred member X discarded and a member Y not deferred damaged, the driver solves Y with X unknown, the
  model has no value there, so a Rebuild taken would be refused. The same since K9c2 after a failed write back.
  Ignoring the entry would lose Y. Proposed: the value is Outside, a test of it, the gap of the model in TODO.
  (2) a write of the log that fails for stripe B fails the discard of stripe A of the same part whose bit was known:
  DiscardFails of Parity.tla wants ~logKnown. Proposed: a step of Trace.tla alone, as RebuildFails, changing disc only.
  trace_files: MaxWrites must count DiscardReq too.
  K10b as agreed: K10b1 the fix and its tests, K10b2 the events, the trace and docs/ru.
  Fix: in cache_discard_bios, per part of a region within one block of the log, stripe_log_set for the stripes of
  the set bits before cache_drop_range and cache_clear_region (no sync between, so the bit cannot be cleared);
  stripe_log_set takes a mask, not a run, so one FUA write per part and no LogSet for stripes not touched (the model
  refuses it); after a failed write of the log the discard stops. Events from the worker, not from dcorr_map: DiscardReq before the log,
  Discard under the lock with the clear and the mark, DiscardFails; none for a chunk never written without an entry.
  - K10b the driver: trace event Discard (src/trace.h, emitted in cache_clear_region for each member whose bit was
    cleared, under the lock with the mark), its projection in tools/tlc.py (STRIPE_EVENTS and the fields), the step
    in model/Trace.tla; remove @pytest.mark.untraced from the 7 discard tests (test_parity.py 174, 225, 316, 473,
    490; test_defer.py 626; test_log.py 169) and the K10 notes of D40 and DEPLOY; farm trace (with --keep/--reuse
    for the series); traced mutants (no mark, delta kept) refused. A divergence found goes to a step of its own.
  - The discard of empty parity slots on the lower device (D33, last point): not done, the user's choice of
    2026-12-09: into docs/en/TODO_OPTIMIZATION.md (by its rules) and D33 marked so in K10a: data discards are not
    passed down (D20), a parity discard is safe only after the sync that made the clear of its bits durable, and the
    gain is a trim of m/(k+m) of the space.
  - Docs: K10 is a top-level step, so its last commit brings docs/ru up to date and runs tools/check-docs.py.
