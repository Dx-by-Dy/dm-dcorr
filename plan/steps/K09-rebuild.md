# K9. The rebuild at a read

Done: `c22cb8b`, `0740534`, `e6b700b`, `9efb92e`, `5251a52`, `863ba57`, `58c02f6`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K9 agreed 2026-12-07 (the user took every recommendation): K9a the model and D42 first (erasures, Rebuild at
  a read, invariants: a rebuilt value that passes its CRC is the last written; at rest with at most m - D erasures
  the rebuild succeeds; a deferred member from the parity of new data while RAM lives; mutations; trace events);
  K9b the driver, a data member of a stripe without deferred members, CRC mismatch and read error, by the worker as
  a stripe operation, written in place by a job of the worker without parity and without the log bit, counters
  rebuilt (sectors) and rebuild_failed in dmsetup status; K9c deferred members (as extra erasures, 1 + D <= m; the
  deferred one from the parity of new data), a dirty stripe after a crash (tried and checked by CRC, D32), an
  erasure met by a stripe operation rebuilt instead of stale; full run. Erasures counted per sector offset in the
  chunk, up to m each. Written in place after a read error too. Metadata lost in both copies: EIO until K11 (no
  rebuild without the check of its CRC). New terms: erasure (стирание), rebuild (восстановление).
  K9a state (2026-12-07): model/Parity.tla gains crc (the values the two copies of the CRC of a data slot accept:
  added at DataDone and at CrashSlot for a write in flight, set to {dur} when a sync ends, SyncLog or SyncClear
  without a write), ReadAt, LostData, GoodPar, FromParity (deferred members unknown), FromNew, Rebuilds, Accept (in
  crc, and the only value in crc if resync), Rebuilt; Rebuild(d) at a read (Worker, dent None, op None, nothing in
  flight, NoPar; resync allowed) with a repair job; RepairDone; OpReadDone of a forced op may rebuild (a choice,
  so the driver may still give up). Invariants CrcCovers, RebuildRight, OpDataRight, StrictRebuild in every cfg.
  R2d.cfg (2 + 2, D up to 1, 2 writes, a crash, 2 damages): 10.9M, 59 s; with 3 writes, a crash and a failure it was
  as large as M2. 5 new mutations (27): rebuild-with-pending-parity, rebuild-deferred-from-parity (StrictRebuild
  first), deferred-not-erased (R2d), rebuild-unchecked, rebuild-ambiguous-crc; unverified-member and
  rmw-during-recompute now expect OpDataRight, found first. M1 41.0M 185 s. Docs: D42 en/ru with index row, D33 point
  and D39 note, glossary erasure/rebuild en/ru, TODO (Correction, recovery path, the metadata block item, Models),
  DEPLOY intro. First whole set: traces ok, M1 41.0M, M1d 171M 827 s, R2d, Sim, Faults 663M 3171 s, S2 622M 4873 s
  passed, M2 M2d simulated; but Live and Lived failed Settles (a loop: the forced op rebuilt a damaged member into
  got only, the member stayed bad, the next RMW met it and marked resync again, without end), and
  catch-up-without-new-data was found by OpDataRight first. Fix: OpReadDone of the rebuild writes the member in
  place at once (repair job, the op waits for it before OpCompute); the mutation expects OpDataRight; D42 en/ru
  point 4, the OpDataRight note and the loop in Why. Live, Lived simulated 40000 each: pass.
  Second whole set on the fixed model (2026-12-07, stopped at 16:22 for the shutdown of the host): traces 22 as
  expected; all 27 mutations caught as expected; simulated 100008 behaviours to depth 300: M2 169 s, M2d 170 s,
  Live 187 s, Lived 185 s, all passed; whole: R2d 10,890,138 distinct 57 s, M1 41,123,534 183 s, M1d 171,651,401
  828 s, Sim 200004 behaviours 1233 s, Faults 664,128,684 3157 s, all passed. S2 stopped at 327.8M distinct (37.6M
  on queue; the first set, before the fix, passed it at 622,056,285 in 4873 s); Faultsd and S2d not run (Faultsd
  of the first set reached 990M with no error). Next: run S2, Faultsd, S2d whole (`tools/tlc.py S2.cfg Faultsd.cfg
  S2d.cfg`, hours; S2d may need to be simulated like M2d if the host cannot stay up), then DEPLOY rows (R2d row,
  all numbers, 27 mutations), check-docs, report K9a for the diff review.
  Third set, on tlx (2026-12-08, after T3): traces 22 as expected (4 s); 27 of 27 mutations caught (23 s); whole:
  R2d 10,890,138 15 s, M1 41,123,534 44 s, M1d 171,651,401 204 s, Live 82,242,895 280 s, Faults 664,128,684 688 s,
  S2 621,108,819 1041 s, Faultsd 1,343,226,828 1379 s, S2d 1,445,083,801 2533 s, M2 1,908,801,415 3773 s; Sim
  200,004 behaviours 177 s, M2d 100,008 simulated 23 s; all passed. Lived ran out of the default -maxmem of tlx (half
  the RAM, 15.8 GB) in its liveness check, so tools/tlc.py gained --memory (-maxmem of tlx, -Xmx of TLC): with
  --memory 24g it passed, 343,286,110 in 1243 s, max RSS 25.8 GB. DEPLOY en/ru: the table on the model of D42 with
  an R2d row and only the tlx column (the TLC times were of the model before D42; TLC gets new ones at the end of
  the stage), 27 mutations, the --memory example and the note on Lived. check-docs 0 problems. Committed as `c22cb8b`.
- K9b agreed 2026-12-08 (the user took every recommendation): K9b1 the solver in gf.c (per sector offset, up to m
  unknowns, inverse of the Cauchy submatrix), a read with an erasure (CRC mismatch: the sectors that failed; read
  error: the whole range) handed to the worker, rebuilt as a stripe operation (nothing in flight, no parity entry
  pending; a stripe with deferred members or marked for resync gives EIO until K9c), the other members and the
  parities read and checked by CRC, the value taken if either copy of the CRC accepts it, written in place by a job
  of the worker without parity and log bit; an erasure still an error (counted, first error event, guard); counters
  rebuilt (sectors) and rebuild_failed (reads); only the range the read asked is rebuilt (the rest until its read or
  the scrub of K11); tests (EIO -> data within m, new cases, farm.py mutate controls); docs; not-slow farm run.
  K9b2: tracepoints of Rebuild and RepairDone, Trace.tla, farm.py trace on the new tests.
  K9b1 state (2026-12-08): src/rebuild.c (cache_queue_rebuild from lower_read_complete on read_failed or
  mismatched, cache_rebuild_reads at the start of each worker pass after the settles; ready = no job on the stripe,
  dirty parity written back, refused if marked, deferred, or the chunk's entry FAILED, LATER if the chunk has an
  entry; every member re-read into stripe_pages, erasures in the read's range, others counted; gf_invert per offset;
  CRC check of either copy; lower_read_fill; write in place by a synchronous bio of the worker, D42 point 5 reworded
  from "a job" to "a write of the worker of its own, not a job of the cache"); gf_mul, gf_invert; counters rebuilt,
  rebuild_failed (43 in status); tests: test_rebuild.py (10), test_corruption (+8, without_parity helper, renames
  *_is_rebuilt), test_lower_errors (+3; the crash-before-data case restores the old parity too), test_lost_writes
  (lost data now rebuilt; the blind-spot test moved to group 1: a read before the recreate rebuilds the new data in
  place from the RAM CRC and then the old CRCs on the device fail it for good, to report to the user), test_cache,
  test_defer (read_rebuilt). Mutants (run 20261208-174415-mutate): 5 of 5 caught (marked-stripe only on the ordinary
  pools, its test is normal_pools). Docs en/ru: README, ARCHITECTURE (Rebuild section, threat model, read path,
  errors, status 42-43, memory, sync, file map), DIAGRAMS (read path, new rebuild diagram, lost writes), TESTS
  (548/507/41), TODO, D42 index row and point 5; check-docs 0 problems. Farm not slow (run 20261208-181534): ordinary 506 passed 1 skipped, smallest 466 passed 41
  skipped, lockdep on in all 6 VMs. Committed as `0740534`.
  K9b2 agreed 2026-12-08 as presented: events Rebuild (m, read = read the stripe or refused before, ok = took a
  value, members = the other members erased at the offsets solved, parity included) and RepairDone (m, ok); Outside
  for a lost CRC of the member read and for a value taken with more members erased than parities (per-offset beyond
  the per-member model); no event when nothing is erased at the re-read or the crowded flush fails. Trace.tla:
  FailedRead covers Rebuild's members; ok -> Rebuild(d) with each member found erased Bad; read & ~ok -> RebuildFails
  (preconditions of Rebuild, Rebuilt(d) = {}); ~read -> RebuildRefused (resync, deferred or dent); RepairDone with
  Fails(ok). Trace.cfg gains CrcCovers, RebuildRight, OpDataRight, StrictRebuild. model/traces 28 (13 ok, 15 bad),
  9 s. farm.py TRACE_TESTS + test_rebuild.py. Runs: trace 20261208-190114 (46 passed 1 skipped / 39 passed 8
  skipped, none refused); --patch marked-stripe-rebuilt: its test fails, trace unchecked; with the test made to pass
  (20261208-192112) refused at its Rebuild, 18 others taken. The tail of a trace run is the check of the two large
  traces of test_parity on the smallest pools (116 and 300 stripes, ~2 s each, one stripe at a time): a possible
  later step, the projections of one trace spread over the free slots. Docs en/ru: D40 (events, Outside, the bad
  traces), D42 (Its trace, index row), ARCHITECTURE (Rebuild), DEPLOY (28 traces, trace tests), TESTS, TODO.
  Not-slow farm run 20261208-192632: 506 passed 1 skipped / 466 passed 41 skipped, lockdep on in all 6 VMs. Committed
  as `e6b700b`.
- K9c agreed 2026-12-08 (the user took every recommendation): three steps, each with its tracepoints, the trace check,
  mutants and a not-slow run. K9c1 deferred members at a read: a member not deferred with the deferred ones as
  unknowns (m - D), a deferred one from the parity of new data (trusted, as the catch-up does); K9c2 a stripe to
  recompute, the value taken only if both copies of the CRC (METADATA_LEAD and METADATA_TRAIL) accept it, refused
  with one copy lost (EIO until the scrub of K11); K9c3 the rebuild in the stripe operations (resync, catch-up),
  written in place before the parity is computed, RMW still falls back, OpReadDone gains rebuilt and members; then
  the full run of K9 (farm run and trace). Also fix the glossary row Rebuild ("not in the code yet") in K9c1.
  K9c1 state (2026-12-08): rebuild.c: no refusal for deferred members; from_new = own deferred: the parity pages
  are the pool entry's pages copied, only deferred members read, the others zeros; else deferred columns not read
  and erased at every offset; Outside if !from_new and hweight(others | deferred) + 1 > m. parity.c:
  cache_catch_up_due IDLE also needs list_empty(&cache->rebuilds), so that the read goes before the catch-up of its
  stripe (a driver change beyond the plan, reported). Trace.tla RebuildRefused without Deferred. model/traces +3
  (ok-rebuild-deferred, bad-rebuild-deferred-refused, bad-rebuild-deferred-known): 31, 14 ok 17 bad, 6 s. Tests:
  test_rebuild.py +3 (held fixture of test_defer: not-deferred member with 1 or 2 lost, deferred member with 2 others
  lost), 551 / 510. Mutants in /tmp/k9c1-mutants (deferred-from-device-parity, deferred-taken-as-read,
  catch-up-before-rebuild, deferred-refused). Docs en/ru: ARCHITECTURE (purpose, glossary Rebuild, threats, catch-up,
  Rebuild section), DECISIONS (D40 bad traces, D42 index row and Its trace), DIAGRAMS (rebuild), TESTS, DEPLOY (31
  traces), TODO, README (551); check-docs 0 problems. Runs: farm test_rebuild + test_defer 20261208-195843 (31 / 27 + 4
  skipped); mutate 20261208-200427 4 of 4 caught on both pools; trace 20261208-201144 (49 + 1 / 42 + 8, none
  refused); traced control 20261208-202536 (deferred-refused with the deferred test made to pass: 2 refused at
  Rebuild read=false on each pool); not slow 20261208-203332 (509 + 1 / 469 + 41, lockdep on in all 6). Committed as
  `9efb92e`.
  K9c2 state (2026-12-08): rebuild.c: no refusal for a marked stripe; cache_rebuild_ready goes on after a failed
  write back of parity (the sync failure marks the stripe, its entries hold nothing); marked read under the lock after
  the crowded flush; in a marked stripe a value only if both copies accept it (lead && trail); own copy lost in one
  copy (metadata_copy_entries gains bool *single, NULL for read.c and parity.c) and an erasure: Outside + EIO; Outside
  instead of Rebuild ok when marked and the chunk written back since the last sync (`written`), as the projection gives
  each Write a fresh value (the first try compared the copies: the [same] trace was refused). Trace.tla
  RebuildRefused = dent only. Traces: ok-rebuild-refused became bad-rebuild-marked-refused (fails 11), new
  ok-rebuild-marked-fails: 32, 14 ok 18 bad, 8 s. Tests: the marked test parametrized [same|new] (renamed
  test_a_stripe_to_recompute_is_rebuilt_only_where_both_copies_of_the_crc_accept), new dm-dust test
  test_a_stripe_to_recompute_does_not_rebuild_a_chunk_with_a_copy_of_its_crc_lost[read|lost] (writes of the LAST parity
  fail, count 100: dm-dust takes at most 255); 554 / 513. Runs: functional 20261208-211558 + 20261208-212159; mutate
  20261208-215418 3 of 3 (marked-either-copy only ordinary, its test normal_pools); trace 20261208-214945 (rebuild) and
  20261208-220610 (all: 52+1 / 44+9, none refused); traced control 20261208-220033 (marked refused: 6 refused at
  Rebuild read=false); not slow 20261208-222001 (512+1 / 471+42, lockdep on in all 6). check-docs 0 problems.
  FOUND, for the user to decide (pre-existing, stripe operations): a stripe operation takes the entries of all its
  parities at once (WRITING) and writes them in streets by column; when the street of the first column fails,
  cache_mark_resync skips WRITING entries, so the next column of the marked stripe is still written (StartParity after
  ParDone ok=false), which the model refuses (StartParity needs ~resync; ParDone fail drops pent). Seen with the
  first parity failing in dm-dust in the resync of a suspend (trace 20261208-213220). The K9c2 test fails the last
  column instead. Options: the driver gives up the entries of stripes marked meanwhile before a street, or the model
  lets an op write a parity it took. The user chose the first (2026-12-08), in K9c3. K9c2 committed as `5251a52`.
  K9c3 state (2026-12-09): rebuild.c: cache_rebuild_chunk (shared core: solve, check, write in place; result
  rebuilt/others/outside/repaired; Outside on success now when marked and ANY data member read was written since the
  last sync, not only own) and cache_rebuild (read path) on it; cache_trace_erased in cache_internal.h. parity.c:
  cache_stripe_add (accumulate a member) and cache_op_rebuild; cache_stripe_compute rebuilds a lost member after the
  column read has gone into the other stripes (pages reused), own column rest sectors rebuilt too but Outside; a
  cancel (deferred member written again) failing stays stale+Outside. op_trace gains rebuilt, unrepaired,
  others[CACHE_OP_REBUILDS + 1] (2 per stripe, more -> Outside). OpReadDone read=1 ok=1 members + RepairDone, or
  read=1 ok=0 members. Option 1: before each parity column, under the lock, stripes marked meanwhile `gone`
  (cache_put_parity, no event) and the others get StartParity then (cache_trace_parity_taken). Messages of member
  report say what follows (CACHE_MEMBER_MARKED/REBUILT/STALE). Trace.tla OpReadDoneAs (read/ok, job' decides the
  branch, Rebuilt = {} for a failure), FailedRead for OpReadDone read; tlc.py and conftest OpReadDone fields
  m read ok members; ok-guard trace updated. Tests: test_rebuild +3 (resync [same|new] on faulty_stack via
  marked_stripe helper; catch-up rebuild in place), test_defer stuck test now two members (renamed
  test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck), test_parity +1 dust test
  (lead metadata unreadable + neighbour parity damaged -> street dropped in the worker; TRAP: job submit and end go
  through io_wq, so a device failure can end after the next street: only a worker-side drop is deterministic; TRAP:
  dm-dust fails each 512-byte block of a bio apart, fail all 8 sectors of a chunk). 558 tests. Runs: functional
  20261208-233646 (rest passed), dust test 20261208-235018 passed both; mutate 20261208-235412-mutate 4 of 4
  (op-marked-ignored only ordinary, normal_pools). Mutants /tmp/k9c3-mutants, traced controls /tmp/k9c3-traced.
  Trace 20261209-000824 (56+1 / 45+1 refused+11): the refused one FOUND, pre-existing, for the user: two members of a
  stuck stripe written again: the second's plain write back kind is taken while stuck (batch_ready, ops_only), the
  first's DataDone unsticks, then the second is sent and StartPlain emitted; the model's StartPlain needs stuck. Test
  now writes them one at a time with a flush each (trace 20261209-002552 passes both). Options: emit StartPlain when
  the kind is taken, under the lock (a stuck stripe is marked, so its bit is known), or the model lets a plain write
  back taken while stuck start later. Traced controls: op-no-rebuild 20261209-002947 refused at OpReadDone read ok=0
  both pools; op-marked-parity-written 20261209-003457 refused at StartParity m=32 both. model/traces +5 (ok-op-rebuild,
  ok-op-rebuild-fails, ok-op-parity-started, bad-op-rebuild-refused, bad-op-parity-after-mark): 37, 17 ok 20 bad, 13 s.
  Not slow 20261209-004017: 1 failed on both, test_failed_write_is_reported[data of one sector]: the write in place
  went first..last over the gap of ~mask (sector 3, not read) and took the dust write failure; fixed, written run by
  run; test_lower_errors.py 20261209-010414 all passed; op-not-in-place regenerated, 20261209-011137-mutate caught.
  Not slow 20261209-011901: 516+1 / 473+44, lockdep on in all 6. vm.sh check clean, check-docs 0. Waiting for the
  diff review. Committed as `863ba57` (2026-12-09).
  K9c4 (2026-12-09): option 1 (StartPlain emitted under the lock as the kind is taken) was tried and refused by the
  trace on the smallest pools (20261209-120827-trace): a crowded flush (SyncStart) comes between the kind and the
  street, and the model's SyncFlush wants every job Sent; only parity jobs have taken/sent. The user chose A: the
  model's StartPlain wants resync[st] instead of stuck[st]; the driver stays as in 863ba57. New own trace
  ok-plain-after-unstuck (fails at line 36, the second StartPlain, on the old model): 38, 18 ok 20 bad, 9 s.
  test_defer stuck test writes both members before one flush again. The user's choice for the model checks of this
  step: whole only the configurations under 300 s, the others simulated (the model changes again in K10): whole M1
  45,103,563 48 s, R2d 11,136,646 15 s, M1d 187,058,067 225 s, Live 90,202,953 244 s; simulated 200,004 each M2 42 s,
  S2 62 s, Faults 39 s, S2d 64 s, Faultsd 47 s, Lived 369 s (TLC, #190), Sim 177 s, M2d 100,008 23 s; 27 of 27
  mutations caught (/tmp/k9c4-tlc.txt). Farm trace 20261209-124215-trace: 56+1 / 46+11, the smallest has the race
  (StartPlain m=4 after DataDone m=3) and passes. No not slow (driver unchanged, the user's rule).
  tlx (2026-12-09): tlaplus-x/tlx#190 closed by PR #192 (47f9a36, main), no release after v0.2.1 yet. Built main
  (~/.cache/dcorr-tla/src/tlx, target/release/tlx): the #190 example passes (v0.2.1 fails); Live.cfg and Lived.cfg
  simulated 24,000 behaviours to depth 300 each, passed in 15 s (v0.2.1 refuses at once). Only Live and Lived have
  PROPERTIES; they are checked whole by tlx already, TLC only simulates them. Once a release has the fix: bump
  TLX_VERSION and the SHA-256s in tools/tlc.py, drop the TLC fallback for simulated configurations with properties,
  requalify (every cfg, mutations, traces equal), DEPLOY.
  [local]
- K9 [full] the rebuild at a read (with deferred parity, the user's note of 2026-12-05: how to tell whether a
  member that differs from the parity holds new data or old: the deferred members of a stripe in RAM, the parity of
  new data, and after a crash, with RAM lost, the log bit only): up to m erasures (read errors, CRC mismatches, metadata lost in both copies), checked
  by the CRC of the lost member, written in place through the cache, counters and the event; tests that expect EIO
  now expect the data, with more than m erasures still EIO.
