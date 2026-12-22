# The protocol

The rules of the protocol of parity and of the log ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log)),
each as the TLA+ model `model/Parity.tla` states it and as the driver carries it out; the invariants of the model they
keep, with the contract on top, [NoSilent](#nosilent); and the counter-diagrams, each the story of a rule broken, up
to the damage. The terms are in the [glossary](ARCHITECTURE.md#glossary). `tools/check-docs.py` checks that each
excerpt of the model is found in it word for word, a line `\* ...` skipping the lines between two runs; that each
mutation named is in `model/MUTATIONS` with the invariant named; and that each function named exists in its file.

The stories here use one example, as [the configuration `M1.cfg`](../../model/cfg/parity/M1.cfg) of the model does: a stripe S
of 2 + 1, its data members A and B and its parity P.

## Rules

### The bit before the write

Before the first write back to a stripe whose bit is clear in the log of dirty stripes, of data or of parity, the
worker sets the bit in RAM, writes its block of the log with FUA and waits for it
([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 1). Reads may come first: the old data of a
read-modify-write is read before the bit is on the device, the write only after it. A block of the log has one write
at a time, and one whose write failed is written again by the next sync.

```tla
SetLog(st) ==
    /\ Worker /\ ~logKnown[st] /\ logIO = <<>>
    /\ \/ \E d \in DataOf(st) : dent[d] # None \/ (d \in disc /\ bitRam[d])
       \/ \E p \in ParOf(st) : pent[p] # None
       \/ op[st] # None
    /\ logRam' = [logRam EXCEPT ![st] = TRUE]
    /\ logIO' = Append(logIO, logRam')
```

`logKnown` is the bit the worker knows to be on the device ([LogKnownDurable](#logknowndurable)); the read of the
old data waits for it before the write:

```tla
       ELSE /\ logKnown[st]
            /\ job' = [job EXCEPT ![d].phase = "write", ![d].old = r]
```

- **Keeps:** [LogCovers](#logcovers), [LogKnownDurable](#logknowndurable), [LogFresh](#logfresh).
- **Broken by:** [`writeback-before-log`](../../model/MUTATIONS) (LogCovers), see [the
  counter-diagram](#the-write-back-before-the-log); [`two-log-writes`](../../model/MUTATIONS) (LogKnownDurable);
  [`log-failure-forgotten`](../../model/MUTATIONS) (LogFresh).
- **Tests of the driver** that a change of the driver breaking it failed ([Do the tests catch
  bugs?](TESTS.md#do-the-tests-catch-bugs)): [`test_log.py`](../../tests/test_log.py):
  `test_a_write_back_waits_for_the_bit_of_its_stripe_on_the_device`,
  `test_a_stripe_written_back_stays_dirty_in_the_log_until_a_flush`,
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`,
  `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram`; [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
  `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`.
- **In the driver:** `src/writeback.c`: `cache_write_back_chunks`, which calls `src/stripe_log.c`: `stripe_log_set`.
- **In the models since [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), not in the driver yet:** the write back waits for both copies of the write of its
  bit, not the first only, and a second copy refused has the block written again first; a block of the log with a copy
  invalid is taken with every bit set. Broken in the model of the bitmaps as in [LogSound](#the-bitmaps), and in the slice
  by [`slice-log-write-before-the-second-copy`](../../model/MUTATIONS) (NoSilent),
  [`slice-log-one-copy-as-it-is`](../../model/MUTATIONS) (NoSilent) and
  [`slice-log-one-copy-its-generation`](../../model/MUTATIONS) (NoSilent).

### The clear after the parity

The sync clears the bit of a stripe only once it waits for nothing: after the flush that made its parity written back
durable, and with nothing to recompute, no parity entry, no stripe operation, no dirty data entry and no deferred
member ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 8).

```tla
Clearable(st) == /\ logRam[st] /\ ~resync[st] /\ op[st] = None /\ NoPar(st)
                  /\ \A d \in DataOf(st) : dent[d] = None /\ ~(d \in disc /\ bitRam[d])
                  /\ nent[st] = None
```

- **Keeps:** [LogCovers](#logcovers).
- **Broken by:** [`clear-before-parity`](../../model/MUTATIONS) (LogCovers), see [the
  counter-diagram](#the-clear-before-the-parity); [`clear-before-bits`](../../model/MUTATIONS) (LogCovers);
  [`clear-deferred`](../../model/MUTATIONS) (LogCovers).
- **Tests of the driver:** [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
  `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`, and only on the smallest pools, whose crowded
  flushes come between the data of a stripe and its parity; [`test_log.py`](../../tests/test_log.py):
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`, for a stripe marked or stuck.
- **In the driver:** `src/parity.c`: `cache_clear_log`.

### The resync at the first resume

The first resume of every table marks for its resync each stripe whose bit is set in the log on the device, and the
worker recomputes them at once, without waiting for a flush
([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 9).

```tla
    /\ logRam' = logDur
    /\ logKnown' = logDur
\* ...
    /\ resync' = logDur
```

- **Keeps:** [AtRestConsistent](#atrestconsistent), as what LogCovers leaves to the log: a stripe whose bit is set may
  have a parity behind its data, and is recomputed before its parity is used as such.
- **Broken by:** [`no-resync-at-resume`](../../model/MUTATIONS) (AtRestConsistent): LogCovers is checked at the crash,
  before the resume, so it cannot see this rule.
- **Tests of the driver:** [`test_log.py`](../../tests/test_log.py):
  `test_the_first_resume_recomputes_the_stripes_dirty_in_the_log`,
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`, `test_a_block_of_the_log_with_a_copy_invalid`;
  [`test_crash.py`](../../tests/test_crash.py): `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`.
- **In the driver:** `src/parity.c`: `cache_resync_logged`.

### Parity entries from a pool of their own

A parity entry holds the delta of its parity, or a whole parity. Parity entries are a pool of their own, apart from
the entries of data, which writes from above never take. Before a write back of data the worker takes the entries
its stripe lacks, so its completion never waits for one; with none free, it writes back the dirty ones, which needs
no entry ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 2).

```tla
DataFree == DataEntries - DataUsed
ParFree == ParEntries - ParUsed
\* ...
Lacking(st) == {p \in ParOf(st) : pent[p] = None}
CanGetPar(st) == ParFree >= Cardinality(Lacking(st))
GetPar(st) == [p \in ParSlots |-> IF p \in Lacking(st) THEN EmptyD ELSE pent[p]]
```

- **Keeps:** no deadlock: a write back never waits for an entry only a write back could free.
- **Broken by:** [`parity-from-data-entries`](../../model/MUTATIONS) (deadlock).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_pool_of_one_stripe_serves_the_write_backs_of_many`, which hung on the smallest pools when the worker
  waited for the pool without writing the dirty entries back.
- **In the driver:** `src/parity.c`: `cache_parity_entry`, `cache_write_back_picked_parity`.

### Only verified old data

Read-modify-write builds its delta only on old data that passed its CRC, zeros without a read if its bit is clear;
old data that fails marks the stripe for its resync, and the write back goes by a stripe operation instead
([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 3).

```tla
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ dent' = [dent EXCEPT ![d].wb = FALSE]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ pent' = DropPar(st, job')
```

- **Keeps:** [NoGarbage](#nogarbage), [NoBadInParity](#nobadinparity).
- **Broken by:** [`unverified-old-data`](../../model/MUTATIONS) (NoGarbage), see [the
  counter-diagram](#the-delta-on-damaged-old-data).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_rewrite_over_old_data_that_fails_its_crc_recomputes_the_stripe`.
- **In the driver:** `src/parity.c`: `cache_write_back_rmw`.

### The delta after the write

The delta of a write of data is added to the parity entries only once the write succeeded, in its completion; a
write that fails adds nothing ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 3).

```tla
          /\ pent' = IF j.kind = "rmw" /\ ~resync[st]
                     THEN [p \in ParSlots |-> IF p \in ParOf(st)
                                              THEN AddDelta(pent[p], d[2], j.old, j.val)
                                              ELSE pent[p]]
                     ELSE pent
```

- **Keeps:** [NoGarbage](#nogarbage): a delta is never counted for data the device may not hold.
- **Broken by:** [`failure-without-resync`](../../model/MUTATIONS) (NoGarbage), with the rule below.
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py): `test_a_failed_write_of_data_drops_its_delta`.
- **In the driver:** `src/parity.c`: `cache_parity_settle`.

### The old parity verified

A parity entry that holds a whole parity is written as it is; one that holds a delta by read-modify-write of the
parity, its old value checked by its CRC, zeros if its bit is clear. Deltas that come meanwhile gather in the entry
for its next write back ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 4).

```tla
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![p] = None]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ pent' = DropPar(st, job')
            /\ guard' = TRUE
       ELSE /\ job' = [job EXCEPT ![p].phase = "write", ![p].val = Apply(r, job[p].snap)]
```

- **Keeps:** [NoGarbage](#nogarbage).
- **Broken by:** [`old-parity-unverified`](../../model/MUTATIONS) (NoGarbage).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed`; [`test_cost.py`](../../tests/test_cost.py):
  `test_a_rewrite_reads_its_old_data_and_the_old_parity_only`,
  `test_the_deltas_of_many_writes_go_into_one_write_of_each_parity`.
- **In the driver:** `src/parity.c`: `cache_write_back_parity`, `cache_finish_parity`.

### Recomputed, never repaired by a delta

When the device holds data or parity no delta can be built on, as a write back of data or of parity failed, or old
data or old parity failed its CRC, the stripe is marked for its resync, its parity entries drop what they hold, and a
stripe operation recomputes it. A delta is never retried ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log),
point 6).

```tla
DropPar(st, jb) ==
    [p \in ParSlots |-> IF p \in ParOf(st) /\ pent[p] # None
                        THEN IF jb[p] # None THEN EmptyD ELSE None
                        ELSE pent[p]]
\* ...
          /\ resync' = [resync EXCEPT ![st] = TRUE]
          /\ pent' = DropPar(st, job')
          /\ failures' = failures + 1
```

- **Keeps:** [NoGarbage](#nogarbage), [AtRestConsistent](#atrestconsistent).
- **Broken by:** [`failure-without-resync`](../../model/MUTATIONS) (NoGarbage).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush`,
  `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed`, `test_a_failed_write_of_data_drops_its_delta`.
- **In the driver:** `src/parity.c`: `cache_mark_resync`, `cache_finish_parity`.

### Alone on its stripe

The stripe operation computes the whole parity of a stripe from its data members: those dirty in the cache from
there, the others read and checked by their CRCs. Nothing else of the stripe is in flight meanwhile: it waits for
the write backs of the stripe, and they wait for it. The whole parity goes into the parity entries, then the members
taken from the cache are written back, and the parity with them
([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 5).

```tla
StartRMW(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
    /\ bitRam[d] \/ logKnown[st]
    /\ ~resync[st] /\ op[st] = None /\ nent[st] = None
\* ...
StartOp(st, D) ==
    /\ Worker /\ op[st] = None /\ ~InFlight(st) /\ ~stuck[st]
```

- **Keeps:** [OpDataRight](#opdataright), [NoGarbage](#nogarbage).
- **Broken by:** [`rmw-during-recompute`](../../model/MUTATIONS) (OpDataRight), see [the
  counter-diagram](#a-delta-during-a-recompute).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write`. A read-modify-write sent during a stripe
  operation of its stripe would be a step the model refuses in the trace of any test (D40).
- **In the driver:** `src/parity.c`: `cache_stripes_ready`, `cache_write_back_op`.

### Only verified members

A stripe operation computes the parity only from members that passed their CRCs. One that fails is rebuilt from the
parity on the device and written in place first, in a resync or a catch-up; else the stripe cannot be recomputed
(D37, point 5; [D42](DECISIONS.md#d42-the-rebuild-at-a-read), point 4).

```tla
       ELSE IF r = Bad
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ op' = [op EXCEPT ![st] = None]
```

- **Keeps:** [OpDataRight](#opdataright), [NoBadInParity](#nobadinparity).
- **Broken by:** [`unverified-member`](../../model/MUTATIONS) (OpDataRight).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
  [`test_rebuild.py`](../../tests/test_rebuild.py): `test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place`.
- **In the driver:** `src/parity.c`: `cache_stripe_compute`, `cache_member_valid`.

### A stripe that cannot be recomputed

A stripe whose member fails and cannot be rebuilt writes its data back without parity, keeps its bit set, and is
tried again after one of its members is written ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log),
point 7).

```tla
StartPlain(d) ==
    LET st == d[1] IN
    /\ Worker /\ resync[st] /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
```

- **Keeps:** no deadlock: the data of a stuck stripe still reaches the device.
- **Broken by:** [`stuck-blocks-data`](../../model/MUTATIONS) (deadlock), [`recompute-again`](../../model/MUTATIONS)
  (temporal), see [Liveness](#liveness).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
  [`test_defer.py`](../../tests/test_defer.py):
  `test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck`.
- **In the driver:** `src/parity.c`: `cache_write_back_plain`.

### At most D deferred members

A stripe holds at most D deferred members, D in force when the last was deferred; a group where an error was met goes
under guard, with D = 0, until the table is replaced ([D39](DECISIONS.md#d39-deferred-parity), points 1, 3 and 5).

```tla
DNow == IF guard THEN 0 ELSE dlim
\* ...
    /\ Cardinality(Deferred(st) \cup {i}) <= DNow
```

- **Keeps:** [DeferWithinD](#deferwithind), and with it the strict protection of [DeferTracked](#defertracked).
- **Broken by:** [`defer-over-d`](../../model/MUTATIONS) (DeferWithinD), [`defer-under-guard`](../../model/MUTATIONS)
  (DeferWithinD).
- **Tests of the driver:** [`test_defer.py`](../../tests/test_defer.py): `test_d_bounds_the_deferred_members_of_a_stripe`,
  `test_an_error_puts_its_group_under_guard_until_the_table_is_replaced`,
  `test_the_deferred_stripes_of_a_group_gone_under_guard_are_caught_up_first`,
  `test_a_lower_d_has_the_stripes_over_it_caught_up_first`.
- **In the driver:** `src/parity.c`: `cache_stripe_kind`, `cache_guarded`.

### The catch-up from the parity of new data

The catch-up reads the members not deferred, checked by their CRCs, and takes the deferred ones from the parity of new
data, without reading them. A stripe marked for its resync reads them all: what failed or was discarded since is not
in the parity of new data ([D39](DECISIONS.md#d39-deferred-parity), points 1 and 7).

```tla
                 got |-> [i \in DataIdx |->
                            IF <<st, i>> \in D THEN dent[<<st, i>>].v
                            ELSE IF i \in Deferred(st) /\ ~resync[st] THEN nent[st][i]
                            ELSE IF bitRam[<<st, i>>] THEN None ELSE Zero]]]
```

- **Keeps:** [OpDataRight](#opdataright).
- **Broken by:** [`catch-up-without-new-data`](../../model/MUTATIONS) (OpDataRight),
  [`resync-from-new-data`](../../model/MUTATIONS) (OpDataRight).
- **Tests of the driver:** [`test_defer.py`](../../tests/test_defer.py):
  `test_the_catch_up_takes_the_deferred_members_from_the_parity_of_new_data`,
  `test_a_failed_deferred_write_has_its_stripe_recomputed`, `test_a_discard_of_a_deferred_member_has_its_stripe_recomputed`.
- **In the driver:** `src/parity.c`: `cache_stripe_compute`.

### A deferred member read before it is written again

A member deferred already is read first when written again, checked by its CRC, so that its previous value is taken
out of the parity of new data; one that fails marks the stripe for its resync
([D39](DECISIONS.md#d39-deferred-parity), points 1 and 7).

```tla
            /\ nent' = IF nent[st] = None THEN nent
                       ELSE [nent EXCEPT ![st][d[2]] = IF r = nent[st][d[2]] THEN job[d].val ELSE Garbage]
```

- **Keeps:** [NewMatches](#newmatches).
- **Broken by:** [`rewrite-keeps-new-data`](../../model/MUTATIONS) (NewMatches).
- **Tests of the driver:** [`test_defer.py`](../../tests/test_defer.py):
  `test_a_member_deferred_already_is_read_before_it_changes_the_parity_of_new_data`,
  `test_a_deferred_member_that_fails_its_crc_when_read_again_has_its_stripe_recomputed`,
  `test_a_chunk_written_in_part_is_read_before_it_is_deferred`.
- **In the driver:** `src/parity.c`: `cache_write_back_defer`.

### Every deferred stripe caught up

A stripe with deferred members is caught up even with nothing to write back: no bound in time, but the worker runs it
when it has nothing else to do, at once while half the pool of the parity of new data is in use, and for every
stripe at a suspend ([D39](DECISIONS.md#d39-deferred-parity), point 6).

```tla
    /\ resync[st] \/ nent[st] # None \/ (D # {} /\ ~rmwOnly[st])
```

- **Keeps:** [Liveness](#liveness): the device settles, every bit of the log clear.
- **Broken by:** [`never-catch-up`](../../model/MUTATIONS) (temporal).
- **Tests of the driver:** [`test_defer.py`](../../tests/test_defer.py):
  `test_a_deferred_write_back_leaves_the_parity_to_the_catch_up` and the other tests that wait for a catch-up when the
  worker is idle, 9 in all.
- **In the driver:** `src/parity.c`: `cache_catch_up`.

### The rebuild waits for the parity

A rebuild at a read waits until nothing of the stripe is in flight and writes back its dirty parity entries first,
so that the parity on the device encodes the data there ([D42](DECISIONS.md#d42-the-rebuild-at-a-read)).

```tla
Rebuild(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] = None /\ job[d] = None /\ bitRam[d] /\ ReadOf(d) = Bad
    /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st) /\ PlaceFree
```

- **Keeps:** [RebuildRight](#rebuildright).
- **Broken by:** [`rebuild-with-pending-parity`](../../model/MUTATIONS) (RebuildRight), see [the
  counter-diagram](#a-rebuild-before-the-parity).
- **Tests of the driver:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_chunk_with_new_data_in_the_cache_is_rebuilt_after_its_write_back`.
- **In the driver:** `src/rebuild.c`: `cache_rebuild_ready`.

### A value only as its CRC accepts

A value rebuilt is taken only if the CRC of the member accepts it. In a stripe marked for its resync, whose parity may
be behind its data while the trailing copy still accepts the data before the last write, only if both copies do, or
the leading one for a sector written back since the last sync ([D42](DECISIONS.md#d42-the-rebuild-at-a-read),
[D44](DECISIONS.md#d44-the-rebuild-with-a-discarded-member)).

```tla
Accept(d, r) == r \in crc[d] /\ (resync[d[1]] => crc[d] = {r} \/ fresh[d] = r)
Rebuilt(d) == {r \in Rebuilds(d) : Accept(d, r)}
```

- **Keeps:** [NoSilent](#nosilent), [RebuildRight](#rebuildright), and with it
  [FR1](REQUIREMENTS.md#fr1-damaged-data-is-never-given-as-good); [FreshRight](#freshright): a sector counts as
  written back since the last sync only if its write succeeded, and no longer after a crash.
- **Broken by:** [`rebuild-unchecked`](../../model/MUTATIONS) (RebuildRight),
  [`rebuild-ambiguous-crc`](../../model/MUTATIONS) (RebuildRight), [`fresh-kept-at-crash`](../../model/MUTATIONS)
  (FreshRight), [`fresh-at-failed-write`](../../model/MUTATIONS) (FreshRight).
- **Tests of the driver:** [`test_corruption.py`](../../tests/test_corruption.py): `test_crc_corruption_fails_only_that_sector`
  and the other tests whose data and CRC disagree for good; [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_stripe_to_recompute_is_rebuilt_only_where_both_copies_of_the_crc_accept`,
  `test_a_member_written_back_since_the_sync_is_rebuilt_by_its_leading_copy`,
  `test_a_stripe_to_recompute_does_not_rebuild_a_chunk_with_a_copy_of_its_crc_lost`.
- **In the driver:** `src/rebuild.c`: `cache_rebuild_take`.

### The deferred members unknown

The parity on the device encodes the old data of the deferred members, so a member not deferred is solved with them
among its unknowns, within the strict protection m − D; a deferred member is solved from the parity of new data
([D42](DECISIONS.md#d42-the-rebuild-at-a-read), [D39](DECISIONS.md#d39-deferred-parity)).

```tla
        U == LostData(st) \cup Deferred(st)
\* ...
    IF d[2] \in Deferred(st) THEN {FromNew(d)}
    ELSE Solve(U, zeros)
```

- **Keeps:** [StrictRebuild](#strictrebuild).
- **Broken by:** [`rebuild-deferred-from-parity`](../../model/MUTATIONS) (StrictRebuild), see [the
  counter-diagram](#a-deferred-member-from-the-parity-on-the-device); [`deferred-not-erased`](../../model/MUTATIONS)
  (StrictRebuild).
- **Tests of the driver:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_deferred_member_is_rebuilt_from_the_parity_of_new_data`,
  `test_a_member_not_deferred_has_the_deferred_ones_among_its_unknowns`.
- **In the driver:** `src/rebuild.c`: `cache_rebuild_chunk`.

### The discarded members tried

In a stripe marked for its resync, the parity may still encode the data of members a discard cleared since. A sector
the first try does not rebuild is tried with all of them among the unknowns, then each by its entry, then with those
holding the tombstone among the unknowns too ([D44](DECISIONS.md#d44-the-rebuild-with-a-discarded-member)).

```tla
         \cup (IF resync[st]
               THEN Solve(U \cup C, zeros) \cup Solve(U \cup Damaged, below)
                    \cup Solve(U \cup Damaged \cup Tombs, below)
               ELSE {})
```

- **Keeps:** [DiscardRebuild](#discardrebuild).
- **Broken by:** [`discarded-not-read`](../../model/MUTATIONS) (DiscardRebuild),
  [`damaged-below-known`](../../model/MUTATIONS) (DiscardRebuild), [`tombstones-never-unknown`](../../model/MUTATIONS)
  (DiscardRebuild).
- **Tests of the driver:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes`, `test_a_discarded_member_is_read_quietly`,
  `test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`.
- **In the driver:** `src/rebuild.c`: `cache_rebuild_cleared`.

### A discard marks its stripe, after the log

A discard of a member written sets the bit of its stripe in the log on the device first, then clears the bit of the
member and marks its stripe for its resync, which takes the member as zeros; the copies of its CRC stay until the sync
that makes the clear durable ([D43](DECISIONS.md#d43-discard-and-write-zeroes-with-parity)).

```tla
    /\ bitRam[d] => logKnown[st]
    /\ disc' = disc \ {d}
    /\ dent' = [dent EXCEPT ![d] = None]
    /\ IF bitRam[d]
       THEN /\ bitRam' = [bitRam EXCEPT ![d] = FALSE]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
```

- **Keeps:** [LogCovers](#logcovers), [AtRestConsistent](#atrestconsistent), [CrcCovers](#crccovers),
  [DiscardRebuild](#discardrebuild).
- **Broken by:** [`discard-before-log`](../../model/MUTATIONS) (LogCovers), [`discard-unmarked`](../../model/MUTATIONS)
  (AtRestConsistent), [`discard-zeroes-crc`](../../model/MUTATIONS) (CrcCovers),
  [`discard-drops-new-data`](../../model/MUTATIONS) (DiscardRebuild).
- **Tests of the driver:** [`test_parity.py`](../../tests/test_parity.py):
  `test_a_discard_has_its_stripe_recomputed_at_the_next_write_back`,
  `test_a_discard_alone_has_its_stripe_recomputed_at_the_next_flush`; [`test_log.py`](../../tests/test_log.py):
  `test_a_discard_logs_the_stripes_of_the_members_written_alone`; [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows`.
- **In the driver:** `src/cache.c`: `cache_discard_part`.

### The tombstone until the parity follows

The sync that makes the clear of a discard durable gives the entry of the member the tombstone, not zeros, while the
parity of its stripe on the device may still encode its data; a later sync replaces it by zeros once the parity
recomputed is durable, or the stripe has no data left ([D44](DECISIONS.md#d44-the-rebuild-with-a-discarded-member)).

```tla
Recomputed(st) == ~resync[st] /\ op[st] = None /\ NoPar(st)
Zeroable(st) == Recomputed(st) \/ Cleared(st) = DataIdx
Zeroing == {d \in DataSlots : ~bitRam[d] /\ crc[d] # {} /\ Zeroable(d[1])}
Synced(clean) ==
    [d \in DataSlots |-> IF bitRam[d] THEN IF fresh[d] # None THEN {dur[d]} ELSE crc[d]
                         ELSE IF crc[d] = {} \/ d \in clean THEN {}
                         ELSE {Tomb}]
```

- **Keeps:** [DiscardRebuild](#discardrebuild).
- **Broken by:** [`no-tombstone`](../../model/MUTATIONS) (DiscardRebuild), see [the
  counter-diagram](#zeros-instead-of-the-tombstone); [`tombstone-dropped-early`](../../model/MUTATIONS)
  (DiscardRebuild).
- **Tests of the driver:** [`test_rebuild.py`](../../tests/test_rebuild.py):
  `test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`,
  `test_the_tombstones_go_once_the_stripe_has_no_data_left`.
- **In the driver:** `src/parity.c`: `cache_tomb`, `cache_zero_tombs`.

## Invariants

### NoSilent

No read from above succeeds with a value the contract with the layer above does not allow: the contract monitor
([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)). It is the one
invariant of `model/ParityContract.tla`, which takes the steps of `model/Parity.tla` with the reads, the flushes and the
FUA writes from above beside them; the history of the sector read is in `model/Contract.tla`.

```tla
Allowed(h) == IF h.last = None THEN h.can ELSE {v \in h.can : v = h.last \/ v = h.lost}
\* ...
Returned(h, v) ==
    [h EXCEPT !.wrong = @ \/ v \notin Allowed(h), !.can = IF h.last = None /\ ~h.powered THEN {v} ELSE @,
              !.last = IF h.powered THEN v ELSE @, !.powered = FALSE]
```

A loss of power leaves the sector with any value of `can`, and the first read after it settles which. A restart of the
host, or a table gone with what it had in RAM, leaves what the device holds, its cache included, and makes nothing
durable: a loss of power later may still give any value of `can`, as of a bare drive. `model/Parity.tla` has no such step,
the slice and the models of the copies, the bitmaps, the sync and the change of the table do.

```tla
PowerLost(h) == [h EXCEPT !.last = None, !.powered = FALSE, !.lost = None, !.flush = None]
\* ...
RamLost(h, v) ==
    [h EXCEPT !.last = IF @ = None THEN None ELSE v, !.powered = @ \/ (h.last # None /\ v = None),
              !.lost = None, !.flush = None]
```

- **Kept by:** all the rules together, and by what the model takes of its neighbours: no write is lost, the copies of a
  CRC are one set, the bitmaps have one copy. The faults known between the mechanisms are outside it, see [Integrity and
  durability](TODO.md#integrity-and-durability).
- **Broken by:** [`read-past-the-cache`](../../model/MUTATIONS) (NoSilent),
  [`read-past-the-bit`](../../model/MUTATIONS) (NoSilent), [`read-unchecked`](../../model/MUTATIONS) (NoSilent),
  [`flush-before-bits`](../../model/MUTATIONS) (NoSilent), [`flush-before-write-back`](../../model/MUTATIONS) (NoSilent),
  [`flush-ignores-failure`](../../model/MUTATIONS) (NoSilent). Of the history itself:
  [`ram-lost-makes-durable`](../../model/MUTATIONS) (CopiesSound), on the slice.

### NoGarbage

No parity is ever updated by a delta it does not belong to: on the device, in its entry or in a write in flight.

```tla
NoGarbage ==
    /\ \A p \in ParSlots :
         /\ dur[p] # Garbage /\ vol[p] # Garbage /\ pent[p] # Garbage
         /\ job[p] # None => job[p].val # Garbage /\ job[p].snap # Garbage
```

- **Kept by:** [Only verified old data](#only-verified-old-data), [The delta after the
  write](#the-delta-after-the-write), [The old parity verified](#the-old-parity-verified), [Recomputed, never repaired
  by a delta](#recomputed-never-repaired-by-a-delta).
- **Broken by:** [`unverified-old-data`](../../model/MUTATIONS) (NoGarbage),
  [`failure-without-resync`](../../model/MUTATIONS) (NoGarbage),
  [`old-parity-unverified`](../../model/MUTATIONS) (NoGarbage).
- **Tests of the driver:** those of [`test_parity.py`](../../tests/test_parity.py), which compute the parity of the
  data on the device in Python and compare it with the parity there.

### NoBadInParity

A parity is computed only from data that passed its CRC.

```tla
NoBadInParity ==
    \A p \in ParSlots :
        /\ ~HasBad(dur[p]) /\ ~HasBad(vol[p])
        /\ pent[p] \notin {None, Garbage} /\ pent[p].kind = "full" => ~HasBad(pent[p].v)
        /\ job[p] # None => ~HasBad(job[p].val)
```

- **Kept by:** [Only verified old data](#only-verified-old-data), [Only verified members](#only-verified-members).
- **Broken by:** [`compute-from-a-second-read`](../../model/MUTATIONS) (NoBadInParity). Other mutations that let damaged
  data into the parity break NoGarbage or OpDataRight first.

### AtRestConsistent

A stripe with nothing pending, not marked, with no stripe operation, nothing in flight and no parity entry, has the
parity of its data, so a member lost can be rebuilt from the others.

```tla
AtRest(st) == ~resync[st] /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st) /\ nent[st] = None
AtRestConsistent ==
    Up => \A st \in Stripes : AtRest(st) => Consistent(st, bitRam, [s \in Slots |-> View(s)])
```

- **Kept by:** all the rules of parity together.
- **Broken by:** [`discard-unmarked`](../../model/MUTATIONS) (AtRestConsistent),
  [`resync-empty-written`](../../model/MUTATIONS) (AtRestConsistent),
  [`no-resync-at-resume`](../../model/MUTATIONS) (AtRestConsistent).
- **Tests of the driver:** those of [`test_parity.py`](../../tests/test_parity.py) and
  [`test_log.py`](../../tests/test_log.py) that compare the parity with the data on the device after a flush.

### OpDataRight

While a stripe operation runs, each member it has taken holds the data the device or the cache holds for it, so the
parity it computes is that of the stripe.

```tla
OpDataRight ==
    Up => \A st \in Stripes : op[st] # None =>
        \A i \in DataIdx : LET g == op[st].got[i] IN
            g = None \/ <<st, i>> \in op[st].D \/ g = Want(<<st, i>>)
```

- **Kept by:** [Alone on its stripe](#alone-on-its-stripe), [Only verified members](#only-verified-members), [The
  catch-up from the parity of new data](#the-catch-up-from-the-parity-of-new-data).
- **Broken by:** [`rmw-during-recompute`](../../model/MUTATIONS) (OpDataRight),
  [`unverified-member`](../../model/MUTATIONS) (OpDataRight), [`catch-up-without-new-data`](../../model/MUTATIONS)
  (OpDataRight), [`resync-from-new-data`](../../model/MUTATIONS) (OpDataRight).

### DeferWithinD

No stripe holds more deferred members than the D in force when the last of them was deferred: none at all after an
error.

```tla
DeferWithinD == \A st \in Stripes : Cardinality(Deferred(st)) <= dcap[st]
```

- **Kept by:** [At most D deferred members](#at-most-d-deferred-members).
- **Broken by:** [`defer-over-d`](../../model/MUTATIONS) (DeferWithinD), [`defer-under-guard`](../../model/MUTATIONS)
  (DeferWithinD).

### DeferTracked

Strict protection: in a stripe with nothing but deferred writes pending, every data member that differs from what its
parity encodes is deferred, so the others keep m − D.

```tla
DeferTracked ==
    Up => \A st \in Stripes : OnlyDeferred(st) =>
        LET data == DataView(st, bitRam, [s \in Slots |-> View(s)]) IN
        \A p \in ParOf(st) :
            LET par == ParView(p, bitRam, [s \in Slots |-> View(s)]) IN
            par # Garbage /\ {i \in DataIdx : par[i] # data[i]} \subseteq Deferred(st)
```

- **Kept by:** [At most D deferred members](#at-most-d-deferred-members) and the rules of read-modify-write.
- **Broken by:** [`discard-left-to-catch-up`](../../model/MUTATIONS) (DeferTracked).

### NewMatches

The protection of new data: the parity of new data holds what was written to each deferred member, even if the device
has lost it since.

```tla
NewMatches ==
    Up => \A st \in Stripes : nent[st] # None /\ ~resync[st] =>
        \A i \in Deferred(st) : nent[st][i] = Written(<<st, i>>)
```

- **Kept by:** [A deferred member read before it is written again](#a-deferred-member-read-before-it-is-written-again).
- **Broken by:** [`rewrite-keeps-new-data`](../../model/MUTATIONS) (NewMatches).

### Liveness

Under the fairness of the worker and of the device, every write back ends, and once writes from above stop the
device settles, every entry written back and every bit of the log clear but those of stripes that cannot be
recomputed. Checked by `Live.cfg`, and with deferred parity by `Lived.cfg`, which TLC only simulates until a host
with more memory checks it whole.

```tla
WritebackEnds ==
    \A d \in DataSlots : (dent[d] # None /\ dent[d].wb) ~> (dent[d] = None \/ ~dent[d].wb)
Settles == <>[]Quiet
```

- **Kept by:** [A stripe that cannot be recomputed](#a-stripe-that-cannot-be-recomputed), [Every deferred stripe
  caught up](#every-deferred-stripe-caught-up).
- **Broken by:** [`recompute-again`](../../model/MUTATIONS) (temporal), [`never-catch-up`](../../model/MUTATIONS)
  (temporal); no deadlock: [`parity-from-data-entries`](../../model/MUTATIONS) (deadlock),
  [`stuck-blocks-data`](../../model/MUTATIONS) (deadlock).

### RebuildRight

A value rebuilt at a read, which it writes in place, is the data of the member.

```tla
RebuildRight ==
    Up => \A d \in DataSlots : job[d] # None /\ job[d].kind = "repair" => job[d].val = View(d)
```

- **Kept by:** [The rebuild waits for the parity](#the-rebuild-waits-for-the-parity), [A value only as its CRC
  accepts](#a-value-only-as-its-crc-accepts).
- **Broken by:** [`rebuild-with-pending-parity`](../../model/MUTATIONS) (RebuildRight),
  [`rebuild-unchecked`](../../model/MUTATIONS) (RebuildRight), [`rebuild-ambiguous-crc`](../../model/MUTATIONS)
  (RebuildRight).

### StrictRebuild

Strict protection: a lost data member of a stripe with nothing pending but deferred writes is rebuilt, as long as its
erasures, the lost parities and the deferred members are at most m; a deferred member always, from the parity of new
data.

```tla
StrictRebuild ==
    Up => \A d \in DataSlots :
        LET st == d[1] IN
        (/\ bitRam[d] /\ ReadOf(d) = Bad /\ ~resync[st]
         /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
         /\ WithinProtection(d)) => View(d) \in Rebuilt(d)
```

- **Kept by:** [The deferred members unknown](#the-deferred-members-unknown).
- **Broken by:** [`rebuild-deferred-from-parity`](../../model/MUTATIONS) (StrictRebuild),
  [`deferred-not-erased`](../../model/MUTATIONS) (StrictRebuild).

### DiscardRebuild

The rebuild with a discarded member: in a stripe that met nothing but discards since it was at rest, or had only
deferred writes pending, a lost data member whose copies of the CRC agree is rebuilt, also after a sync or a crash,
as long as the parities suffice for the unknowns of one of the tries.

```tla
DiscardRebuild ==
    Up => \A d \in DataSlots :
        LET st == d[1]
            U == LostData(st) \cup Deferred(st)
            C == Cleared(st) \ U
            Lost == {j \in C : j \in held[st] /\ ReadOf(<<st, j>>) = Bad}
            Tombs == {j \in C : crc[<<st, j>>] = {Tomb}}
            good == Cardinality(GoodPar(st)) IN
        (/\ bitRam[d] /\ ReadOf(d) = Bad /\ crc[d] = {View(d)}
         /\ resync[st] /\ held[st] # None
         /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
         /\ \/ d[2] \in Deferred(st)
            \/ Cardinality(U \cup C) <= good
            \/ /\ \A j \in C \ held[st] : crc[<<st, j>>] = {}
               /\ \/ Lost \cap Tombs = {} /\ Cardinality(U \cup Lost) <= good
                  \/ Cardinality(U \cup Lost \cup Tombs) <= good)
        => View(d) \in Rebuilt(d)
```

- **Kept by:** [The discarded members tried](#the-discarded-members-tried), [The tombstone until the parity
  follows](#the-tombstone-until-the-parity-follows), [A discard marks its stripe, after the
  log](#a-discard-marks-its-stripe-after-the-log).
- **Broken by:** [`discarded-not-read`](../../model/MUTATIONS) (DiscardRebuild),
  [`damaged-below-known`](../../model/MUTATIONS) (DiscardRebuild), [`tombstones-never-unknown`](../../model/MUTATIONS)
  (DiscardRebuild), [`no-tombstone`](../../model/MUTATIONS) (DiscardRebuild),
  [`tombstone-dropped-early`](../../model/MUTATIONS) (DiscardRebuild), [`discard-drops-new-data`](../../model/MUTATIONS)
  (DiscardRebuild).

### CrcCovers

The copies of the CRC of a member accept its data, but while a write to it is in flight; a member whose bit is clear
reads as zeros unchecked.

```tla
CrcCovers == Up => \A d \in DataSlots : job[d] = None /\ bitRam[d] => View(d) \in crc[d]
```

- **Kept by:** [A discard marks its stripe, after the log](#a-discard-marks-its-stripe-after-the-log).
- **Broken by:** [`discard-zeroes-crc`](../../model/MUTATIONS) (CrcCovers), and
  [`written-twice-without-a-flush`](../../model/MUTATIONS) (CrcCovers), which only a device that writes its cache when it
  likes shows.

### FreshRight

A data member written back since the last sync holds that value, which lets the leading copy of its CRC decide a
rebuild in a stripe marked.

```tla
FreshRight == Up => \A d \in DataSlots : fresh[d] # None => fresh[d] = View(d)
```

- **Kept by:** [A value only as its CRC accepts](#a-value-only-as-its-crc-accepts).
- **Broken by:** [`fresh-kept-at-crash`](../../model/MUTATIONS) (FreshRight),
  [`fresh-at-failed-write`](../../model/MUTATIONS) (FreshRight).

### LogFresh

With no write of the log in flight and none failed since the last that succeeded, the device holds the log of RAM.

```tla
LogFresh == Up /\ logIO = <<>> /\ ~logStale => logDur = logRam
```

- **Kept by:** [The bit before the write](#the-bit-before-the-write).
- **Broken by:** [`log-failure-forgotten`](../../model/MUTATIONS) (LogFresh).

### LogCovers

After a crash, each stripe whose bit is clear in the log on the device has the parity of its data there: the log
covers every other stripe.

```tla
LogCovers ==
    mode = "down" => \A st \in Stripes : ~logDur[st] => Consistent(st, bitDur, dur)
```

- **Kept by:** [The bit before the write](#the-bit-before-the-write), [The clear after the
  parity](#the-clear-after-the-parity).
- **Broken by:** [`clear-before-parity`](../../model/MUTATIONS) (LogCovers),
  [`clear-before-bits`](../../model/MUTATIONS) (LogCovers), [`writeback-before-log`](../../model/MUTATIONS) (LogCovers),
  [`defer-before-log`](../../model/MUTATIONS) (LogCovers), [`clear-deferred`](../../model/MUTATIONS) (LogCovers),
  [`op-write-before-log`](../../model/MUTATIONS) (LogCovers), [`sync-bits-fail-goes-on`](../../model/MUTATIONS)
  (LogCovers), [`par-send-during-sync`](../../model/MUTATIONS) (LogCovers),
  [`discard-before-log`](../../model/MUTATIONS) (LogCovers).
- **Tests of the driver** that check it at every point of a run: [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
  `test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows`, which replay the writes of a run one by
  one and check each stripe clear in the log there.

### LogKnownDurable

The worker relies on a bit of the log only once it is on the device.

```tla
LogKnownDurable == Up => \A st \in Stripes : logKnown[st] => logDur[st]
```

- **Kept by:** [The bit before the write](#the-bit-before-the-write).
- **Broken by:** [`two-log-writes`](../../model/MUTATIONS) (LogKnownDurable).

## Counter-diagrams

### A rebuild before the parity

The rule [The rebuild waits for the parity](#the-rebuild-waits-for-the-parity) broken: a rebuild of A does not wait
for the parity entry of S. Mutation [`rebuild-with-pending-parity`](../../model/MUTATIONS), which breaks RebuildRight.

```mermaid
sequenceDiagram
    participant Up as From above
    participant W as Worker
    participant Low as Lower device
    Note over Low: A0, B, P of A0 and B, synced
    Up->>W: write A1 over A0
    W->>Low: A1 written, its leading CRC with it
    Note over W: P waits in its entry
    Note over Low: A1 damaged
    Up->>W: read A
    W->>Low: A rebuilt from B and P at once
    Note over W,Low: broken: P still encodes A0
    Note over W: A0 passes the trailing copy of its CRC
    W-->>Up: A0, the old data, as good
```

The damage: the read gets the data before the last write as good data, which breaks
[FR1](REQUIREMENTS.md#fr1-damaged-data-is-never-given-as-good). With the rule, the worker writes P back first, and
the rebuild gives A1.

### A deferred member from the parity on the device

The rule [The deferred members unknown](#the-deferred-members-unknown) broken: a deferred member is rebuilt from the
parity on the device. Mutation [`rebuild-deferred-from-parity`](../../model/MUTATIONS), which breaks StrictRebuild.

```mermaid
sequenceDiagram
    participant Up as From above
    participant W as Worker
    participant Low as Lower device
    Note over Low: A0, B, P of A0 and B
    Up->>W: write A1 over A0
    W->>Low: A1 written alone, deferred
    Note over W: the parity of new data holds A1
    Note over Low: A1 damaged
    Up->>W: read A
    W->>Low: A rebuilt from B and P
    Note over W,Low: broken: P encodes A0
    alt before the next sync
        Note over W: A0 passes the trailing copy
        W-->>Up: A0, the old data, as good
    else after it
        Note over W: both copies reject A0
        W-->>Up: EIO
    end
```

The damage: before the next sync the read gets the old data as good, which breaks
[FR1](REQUIREMENTS.md#fr1-damaged-data-is-never-given-as-good); after it A is lost, though a deferred member is
always within reach of the parity of new data. With the rule, A is solved from the parity of new data and is A1.

### Zeros instead of the tombstone

The rule [The tombstone until the parity follows](#the-tombstone-until-the-parity-follows) broken: the sync that makes
the clear of a discard durable zeroes the entry of the member though its stripe is not recomputed. Mutation
[`no-tombstone`](../../model/MUTATIONS), which breaks DiscardRebuild.

```mermaid
sequenceDiagram
    participant Up as From above
    participant W as Worker
    participant Low as Lower device
    Note over Low: A, B0, P of A and B0, synced
    Up->>W: discard B
    W->>Low: bit of S set in the log, B cleared, S marked
    Note over W: a sync of crowded areas, before the resync
    W->>Low: zeros in the entry of B
    Note over W,Low: broken: P still encodes B0
    Note over Low: A damaged
    Up->>W: read A
    W->>Low: try 1, B as zeros: rejected
    W->>Low: try 2, B unknown: two unknowns, one parity
    W->>Low: try 3, B by its entry: zeros, rejected
    W-->>Up: EIO
```

The damage: A lost, though B0 is still below and P encodes it. With the rule, the entry of B holds the tombstone,
try 3 takes B0 unchecked, and A is rebuilt. The resync that would recompute S meets the same damaged A and leaves S
stuck.

### A delta during a recompute

The rule [Alone on its stripe](#alone-on-its-stripe) broken: a read-modify-write of B runs while a stripe operation
recomputes S. Mutation [`rmw-during-recompute`](../../model/MUTATIONS), which breaks OpDataRight.

```mermaid
sequenceDiagram
    participant Up as From above
    participant W as Worker
    participant Low as Lower device
    Note over W: S marked, a stripe operation starts
    W->>Low: read B0 for the recompute
    Up->>W: write B1 over B0
    W->>Low: read-modify-write of B: B1 written
    Note over W,Low: broken: S is under its operation
    W->>Low: P computed from A and B0, written
    Note over W: the delta of B lost under the whole parity
    Note over Low: P encodes B0, B holds B1, S clear at the sync
    Note over Low: A damaged later
    Up->>W: read A
    W->>Low: A rebuilt from B1 and P
    Note over W: fails the CRC of A
    W-->>Up: EIO
```

The damage: A lost within the redundancy of S, and P wrong with nothing to mark S. Only the order of the steps is
wrong: no test of the driver is known to catch it by what it finds at its end; the model does, and the trace of a
test that met this order would be refused by it (D40).

### The delta on damaged old data

The rule [Only verified old data](#only-verified-old-data) broken: read-modify-write takes old data that failed its
CRC for its delta. Mutation [`unverified-old-data`](../../model/MUTATIONS), which breaks NoGarbage.

```mermaid
sequenceDiagram
    participant Up as From above
    participant W as Worker
    participant Low as Lower device
    Note over Low: A0 decays to X
    Up->>W: write A1 over A0
    W->>Low: read old A: X
    Note over W: X fails its CRC, taken all the same
    W->>Low: A1 written
    W->>Low: P plus X plus A1 written
    Note over Low: P encodes neither A0 nor A1
    Note over Low: B damaged later
    Up->>W: read B
    W->>Low: B rebuilt from A1 and P
    Note over W: fails the CRC of B
    W-->>Up: EIO
```

The damage: B lost within the redundancy of S, as in [the clear before the parity](#the-clear-before-the-parity),
and no sync or flush puts P right, as S is not marked: P stays wrong until a stripe operation recomputes S for
another reason. With the rule, X marks S, and a stripe operation computes P from A1 in the cache and B read.

### The clear before the parity

The rule [The clear after the parity](#the-clear-after-the-parity) broken: the sync clears the bit of S while the
parity entry of P still waits for its write back. Mutation [`clear-before-parity`](../../model/MUTATIONS), which
breaks LogCovers.

```mermaid
sequenceDiagram
    participant Up as From above
    participant W as Worker
    participant Low as Lower device
    Up->>W: write A1 over A0
    W->>Low: bit of S set, log with FUA
    W->>Low: A1 written, P waits in its entry
    Up->>W: flush
    W->>Low: bit of S cleared
    Note over W,Low: broken: P is still pending
    Note over Low: crash: A1, P of A0 and B, S clear
    W->>W: resume: S not marked, no resync
    Note over Low: B damaged later
    Up->>W: read B
    W->>Low: B rebuilt from A1 and P
    Note over W: fails the CRC of B
    W-->>Up: EIO
```

The damage: B is lost though one member lost is within the redundancy of S. No wrong data is given, as the CRC of B
rejects the value rebuilt ([FR1](REQUIREMENTS.md#fr1-damaged-data-is-never-given-as-good) holds), but
[FR5](REQUIREMENTS.md#fr5-damaged-data-is-rebuilt) and [FR11](REQUIREMENTS.md#fr11-a-crash-leaves-no-protection-wrong)
do not. The tests of the rule above catch it on the smallest pools only; on the ordinary ones no sync comes between
the data of a stripe and its parity.

### The write back before the log

The rule [The bit before the write](#the-bit-before-the-write) broken: the worker sends the write back of A once the
bit of S is set in RAM, before the write of the log completes. Mutation
[`writeback-before-log`](../../model/MUTATIONS), which breaks LogCovers.

```mermaid
sequenceDiagram
    participant Up as From above
    participant W as Worker
    participant Low as Lower device
    Up->>W: write A1 over A0
    W->>Low: bit of S set, log sent
    W->>Low: A1 sent at once
    Note over W,Low: broken: the log is not on the device
    Note over Low: crash: A1 kept, the log lost, S clear
    W->>W: resume: S not marked, no resync
    Note over Low: B damaged later
    Up->>W: read B
    W->>Low: B rebuilt from A1 and P of A0
    Note over W: fails the CRC of B
    W-->>Up: EIO
```

The damage is that of [the clear before the parity](#the-clear-before-the-parity): B lost within the redundancy. The
lower device may complete the writes in any order and keep any of them at a crash, so the write of A1 may survive
the write of the log sent before it.

## The slice of one chunk

`model/ChunkSlice.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) takes one chunk through all the mechanisms
at once: the cache, the two copies of its CRC, the two bitmaps with two copies of each block, the parity and the order of
the sync. Besides [NoSilent](#nosilent) it keeps the invariants below, the last three the interface guarantees the
models of the mechanisms are to start from. The faults it finds in the driver as it is are its known faults, in
[DEPLOY](DEPLOY.md#checking-the-model).

```tla
Sound == n.losses = 0 /\ n.unread = 0 /\ n.damage = 0 /\ n.lies = 0
Available == Sound /\ Below => DataPasses
```

Available: with no damage, no lost write, no flush that lied and no copy of a bitmap unread, a read that goes to the device passes its CRC.
Broken by [`data-before-lead`](../../model/MUTATIONS) (Available), [`no-barrier`](../../model/MUTATIONS) (Available), [`no-settle`](../../model/MUTATIONS) (Available),
[`trail-before-data`](../../model/MUTATIONS) (Available), [`bits-before-data`](../../model/MUTATIONS) (Available),
[`zeroed-before-the-clear`](../../model/MUTATIONS) (Available), [`resume-without-a-flush`](../../model/MUTATIONS) (Available) and
[`shut-table-writes`](../../model/MUTATIONS) (Available).

```tla
OneFault == n.losses + n.unread + n.failures + n.lies <= 1 /\ n.damage = 0
AckedAvailable ==
    Idle /\ ram.pent = None /\ n.acked /\ OneFault /\ Below /\ ram.kept = None => DataPasses \/ Rebuilds
```

AckedAvailable, since 2026-12-22: once a flush from above has acknowledged data of X (`n.acked`, a ghost), with one fault
and any crashes X passes or is rebuilt, point 1 of [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands); damage
is left to the rebuild, as with the parity deferred it is beyond the protection (D39). Four known faults break it, each one
lost write and a crash, a read failing but never wrong data: `KnownAckedLostTrail.cfg` (83), `KnownAckedLostData.cfg` (91),
`KnownAckedLostLead.cfg` (92), `KnownAckedLostLeadNew.cfg` (93); three more, a lying flush and a crash, since 2026-12-22:
`KnownLieAckedOld.cfg` (96), `KnownLieData.cfg` (as 91 to 93), `KnownLieOpen.cfg` (97); ten configurations of the slice that lose a write leave it out
until they are decided ([TODO](TODO.md#integrity-and-durability)).

```tla
               ls == View("L").g < c.lg \/ View("L").v = Foreign
               ts == View("T").g < c.tg \/ View("T").v = Foreign
               dl == IF ls THEN Foreign ELSE View("L").v
               dt == IF ts THEN Foreign ELSE View("T").v
```

The generations of the entries, since
[D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks),
2026-12-22, in the slice only: a copy of the entries is a CRC with a generation (`E`), raised by each write of that copy; the
block of the bitmap of written chunks carries their table (`TBlock`), published in every sync that wrote entries
(`edirty`); a resume takes a copy below the table, or not its own, for stale, accepting nothing. Two writes of one write back
lost then give no wrong data (`SliceTwoLostNew.cfg`, `SliceTwoLostOld.cfg`, 76). The generation is in every sector of a block
of entries, and `g` above is that of the sector of X: a crash may tear a write of a copy by sectors (`TornEntries`, `Torn`,
`NeighborEntries`), and a header current over an old sector would accept the old data (`SliceTornEntriesNew.cfg`,
`SliceTornEntriesOld.cfg`, 101). RAM writes a copy next above every generation its sectors show (`lg`, `tg`) and publishes for
it the least of those not stale (`lp`, `tp`), so that a crash alone fails no read (`SliceTornCrashesNew.cfg`,
`SliceTornCrashesOld.cfg`). Broken by [`stale-copy-trusted`](../../model/MUTATIONS) (NoSilent),
[`table-not-published`](../../model/MUTATIONS) (NoSilent), [`generation-per-block`](../../model/MUTATIONS) (NoSilent), the
generation in the header only, and [`table-of-the-largest-sector`](../../model/MUTATIONS) (Available).

```tla
CopiesSound ==
    Below => /\ DataPasses => View("data") \in Allowed(hist)
             /\ ram.pent = None /\ Taken => Solved \in Allowed(hist)
```

CopiesSound: of the versions of the chunk the device can still give, in its place or by its parity, a read takes only
one the contract allows. Broken by [`marked-takes-the-trailing-copy`](../../model/MUTATIONS) (CopiesSound) and
[`shut-table-opened-as-it-is`](../../model/MUTATIONS) (CopiesSound).

```tla
WrittenSound == Up /\ ram.cache = None /\ ~ram.w.bit => Zero \in Allowed(hist)
```

WrittenSound: a bit clear in the bitmap of written chunks only where the contract allows zeros. Broken by
[`publish-in-place`](../../model/MUTATIONS) (WrittenSound) and [`mend-not-flushed`](../../model/MUTATIONS) (WrittenSound).
`bit-not-written`, the first write back not marking the block of that bitmap to be written, was dropped with
[D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks):
the slice carries the table of the generations in that block and publishes it at every sync that wrote entries, which a first
write back always is, so the block goes whatever its mark; in the format they are two blocks, and the rule stays.

```tla
LogSound ==
    Up /\ ~ram.g.bit /\ ram.pent = None /\ View("data") # Bad /\ View("par") # Bad =>
        View("par") = IF ram.w.bit THEN View("data") ELSE Zero
```

LogSound: a stripe with its bit clear in the log has the parity of its data, unless the data or the parity is damaged.
Broken by [`log-cleared-early`](../../model/MUTATIONS) (LogSound) and [`delta-on-damaged-parity`](../../model/MUTATIONS)
(LogSound), a delta onto a parity that fails its CRC, which marks the stripe instead. [`older-copy-chosen`](../../model/MUTATIONS) (NoSilent), the
leading copy of a block taken whatever the generations, needs a write of the log lost since [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block): with a write back
waiting for both copies of its bit, the older copy left by a crash between them holds every bit a write back needs.

```tla
ReadOnlyKept == ~ram.wrote
```

ReadOnlyKept: a table read only leaves the device as it is ([D53](DECISIONS.md#d53-a-table-read-only-writes-nothing-to-the-lower-device)). Broken by
[`slice-read-only-settles`](../../model/MUTATIONS) (ReadOnlyKept) and [`slice-read-only-rebuilds-in-place`](../../model/MUTATIONS)
(ReadOnlyKept).

```tla
    [pc |-> "idle", l |-> l, t |-> t, w |-> w, g |-> g, marked |-> g.bit, stuck |-> FALSE,
\* ...
    /\ IF ram.shut \/ ram.ro THEN UNCHANGED <<dev, vol, n, ram>>
\* ...
    /\ Idle /\ SettleDue /\ ~ram.shut /\ ~ram.ro
```

A table read only marks the stripe by the log in RAM, though it cannot resync it, so that a rebuild there takes the rule of a
stripe marked; it settles nothing, and gives what it rebuilds to the read alone ([D53](DECISIONS.md#d53-a-table-read-only-writes-nothing-to-the-lower-device)). Keeps NoSilent after a crash and
damage, or a lost write of the trailing copy, and ReadOnlyKept. Broken by [`slice-read-only-marks-nothing`](../../model/MUTATIONS)
(NoSilent) and the two above. In the driver: `src/sync.c`: `cache_writes_nothing`; `src/writeback.c`: `cache_settle_reads`;
`src/parity.c`: `cache_resync_logged`; `src/rebuild.c`: `cache_rebuild_chunk`; `src/dm-dcorr.c`: `dcorr_map`. Tests of the
driver: [`test_read_only.py`](../../tests/test_read_only.py).

## The copies of the metadata

`model/Copies.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) is the model of the copies:
two chunks of one metadata block, its leading and its trailing copy, the area in RAM, the write back, the settle and the
sync that writes the trailing copies. The bitmaps, the log, the parity and the order of the sync are their interface
guarantees. Besides [NoSilent](#nosilent) it keeps the invariants below, each within the faults its configurations
allow; where the driver as it is breaks them are its known faults, in [DEPLOY](DEPLOY.md#checking-the-model).

```tla
CopiesSound ==
    \A c \in Chunks : Below(c) =>
        /\ Passes(c) => View("data", c) \in Allowed(hist[c])
        /\ ~Passes(c) => Rebuilt(c) \subseteq Allowed(hist[c])
```

CopiesSound, as in the slice: of the versions of a chunk the device can still give, a read takes only one the contract
allows, though the parity of a stripe marked may give any value here. Broken by [`marked-chunk-by-the-trailing-copy`](../../model/MUTATIONS) (CopiesSound),
[`settle-takes-the-block`](../../model/MUTATIONS) (CopiesSound) and [`copies-trail-not-zeroed`](../../model/MUTATIONS) (CopiesSound), see
[the order of D54](#the-trailing-copies-before-the-ack-and-the-publication-of-the-bitmap). The zeroing of the entries of a
chunk discarded is not needed here, and no mutation shows it: its leading copy, fresh, accepts only the data of the next write
back ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)), and a first write back zeroes the trailing
one ([D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back)); it stays for a range read only after both copies of its block of the bitmap are lost.

```tla
OnDevice(c) == {View("L", c), View("T", c)}
Whole == n.losses = 0 /\ n.damage = 0
Kept == Whole => \A c \in Chunks : Below(c) => View("data", c) \in OnDevice(c) \cup {ram[x][c] : x \in Held}
```

Kept: with no lost write and no damage, a chunk is never left without a CRC of its data: a copy on the device, though it
may not read now, or RAM has it. Broken by [`block-from-ram-unchecked`](../../model/MUTATIONS) (Kept), [`data-after-a-refused-lead`](../../model/MUTATIONS) (Kept),
[`sync-takes-the-block`](../../model/MUTATIONS) (Kept), [`failed-chunk-takes-the-trail`](../../model/MUTATIONS) (Kept),
[`pins-lost-after-a-failed-flush`](../../model/MUTATIONS) (Kept), [`pinned-area-dropped`](../../model/MUTATIONS) (Kept),
[`resume-without-a-flush-copies`](../../model/MUTATIONS) (Kept) and [`no-barrier-after-a-clear`](../../model/MUTATIONS) (Kept).

```tla
Served == Whole /\ n.unread = 0 /\ Idle => \A c \in Chunks : Below(c) /\ View("data", c) \in OnDevice(c) => Passes(c)
```

Served: with every copy readable too, a read does not fail while a copy on the device accepts the data, once the worker
has tried it again. No mutation breaks it alone: `KnownRefusedCopy.cfg`, the driver as it is, does.

## The bitmaps

`model/Bitmaps.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) is the model of the bitmaps:
one block of the bitmap of written chunks, or of the bitmap of dirty stripes, the log, in two copies with generations, each
written in its own order, and the choice of a copy at the first resume. A crash may tear a copy under way. The copies of
the metadata, the parity and the order of the sync are their interface guarantees. Besides [NoSilent](#nosilent) it keeps
the invariants below; where the driver as it is breaks them are its known faults, in
[DEPLOY](DEPLOY.md#checking-the-model).

```tla
WrittenSound ==
    Kind = "written" /\ Up => \A b \in Bits \ ram.cache :
        IF b \in ram.bits THEN Gives(b) = Data => Data \in Allowed(hist[b]) ELSE Zero \in Allowed(hist[b])
```

WrittenSound: a bit clear in the bitmap of written chunks only where the contract allows zeros, and one set only where it
allows the data its chunk still gives. Broken by [`ack-after-a-refused-flush`](../../model/MUTATIONS) (WrittenSound) and
[`generation-not-raised`](../../model/MUTATIONS) (WrittenSound).

```tla
Backed == Kind = "written" /\ Up /\ ~ram.ro => \A b \in ram.bits \ ram.cache : Gives(b) = Data
```

Backed: a bit set has data a read can take. Broken by [`bits-before-the-flush`](../../model/MUTATIONS) (Backed).

```tla
LogSound ==
    Kind = "log" /\ Up => \A b \in Bits : /\ low[b].d # "safe" => b \in ram.bits
                                          /\ low[b].d = "cut" => b \in ram.marked
```

LogSound: a stripe whose parity may not be that of its data has its bit set, and waits for its resync if a crash cut it.
Broken by [`write-before-the-log`](../../model/MUTATIONS) (LogSound), [`refused-log-taken`](../../model/MUTATIONS) (LogSound),
[`log-not-written-again`](../../model/MUTATIONS) (LogSound), [`log-cleared-before-parity`](../../model/MUTATIONS) (LogSound),
[`log-cleared-before-the-resync`](../../model/MUTATIONS) (LogSound), [`log-cleared-before-the-flush`](../../model/MUTATIONS) (LogSound),
[`older-log-chosen`](../../model/MUTATIONS) (LogSound), on a write of the log lost, as in the slice. Two mutations were
dropped with [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), as no configuration finds them since: a copy refused written first at the next change of the block
(`refused-trail-not-first`), which the bitmap of written chunks no longer needed since [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), and a table shut opened as it is
(`shut-log-opened-as-it-is`), for the log; a block with a copy invalid set whole, they guard nothing there. The rules of
[D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block) are broken by
[`log-write-before-the-second-copy`](../../model/MUTATIONS) (LogSound), a write back after the first copy of its bit only,
[`log-refused-second-taken`](../../model/MUTATIONS) (LogSound), [`log-one-copy-as-it-is`](../../model/MUTATIONS) (LogSound) and
[`log-one-copy-its-generation`](../../model/MUTATIONS) (LogSound).

```tla
NoFault == n.failures = 0 /\ n.losses = 0 /\ n.unread = 0
CopyLeft == NoFault => \E i \in Copy : dev[i] # Torn
```

CopyLeft: crashes alone never leave a block without a valid copy. Broken by
[`resume-without-a-flush-log`](../../model/MUTATIONS) (CopyLeft) and [`log-copies-at-once`](../../model/MUTATIONS) (CopyLeft).

```tla
Newest == Up /\ ~ram.ro /\ ~ram.shut /\ ~ram.dirty => \A i \in Copy : Valid(dev[i]) => dev[i].gen <= ram.gen
```

Newest: once the block in RAM has been written, no valid copy on the device, neither torn nor a mark of a cancel (D58), has a
larger generation, which the next resume would take for the newer one; not in a table shut, which writes nothing and opens
again as a new one (D57). Broken by [`log-none-from-zero`](../../model/MUTATIONS) (Newest): a block of the log with no valid copy started from
generation 0, as the driver does today (52), which `BitmapsLogUnread.cfg` finds.

## The order of the sync

`model/Sync.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) is the model of the sync:
one stripe of two data members and a parity, the passes of the worker for a flush from above, with syncs of barriers and of
crowded areas amid them, and the order in which the writes of every mechanism become durable. The bitmaps and the copies of the
metadata are their interface guarantees; the parity is known by the members it encodes, so that a wrong one shows, and a
rebuild gives what the XOR of a parity and the other members gives, so that a wrong value of it shows too, by
[`sync-rebuild-unchecked`](../../model/MUTATIONS) (NoSilent). One member may be deferred, D = m = 1
([D39](DECISIONS.md#d39-deferred-parity)), with its parity of new data, the catch-up, and the rebuild of that member from it,
without the guard of a group after an error. Besides [NoSilent](#nosilent) it keeps the
invariants below, the first four on what is durable, so whatever a crash leaves; where the driver as it is breaks them are
its known faults, in [DEPLOY](DEPLOY.md#checking-the-model).

```tla
Durable(c) == IF dev.W[c] THEN dev.data[c] ELSE Zero
FlushKept == \A c \in Chunks : Durable(c) \in hist[c].can
```

FlushKept: what is durable is never older than what an acknowledged flush from above covered. Broken by
[`sync-failed-acknowledged`](../../model/MUTATIONS) (FlushKept) and [`sync-given-up-acknowledged`](../../model/MUTATIONS) (FlushKept); the
kept entries of [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them), with a refused flush that drops the data, by [`sync-kept-data-not-written-again`](../../model/MUTATIONS) (FlushKept) and
[`sync-kept-taken-by-a-write`](../../model/MUTATIONS) (FlushKept).

```tla
TrailAfterData == \A c \in Chunks : dev.W[c] /\ dev.L[c] = dev.T[c] => dev.data[c] = dev.T[c]
CrcKept == \A c \in Chunks : dev.W[c] => dev.data[c] \in {dev.L[c], dev.T[c]}
```

TrailAfterData: the trailing copy of a CRC follows the data it accepts. Broken by
[`sync-without-the-first-flush`](../../model/MUTATIONS) (TrailAfterData), [`sync-without-the-second-flush`](../../model/MUTATIONS) (TrailAfterData),
[`sync-trails-with-the-leads`](../../model/MUTATIONS) (TrailAfterData), [`sync-entries-with-the-bits`](../../model/MUTATIONS) (TrailAfterData),
[`sync-pins-lost`](../../model/MUTATIONS) (TrailAfterData), [`resume-without-a-flush-sync`](../../model/MUTATIONS) (TrailAfterData) and [`sync-failed-data-trailed`](../../model/MUTATIONS) (TrailAfterData). CrcKept: under a bit set one of
the copies accepts the data below. Broken by [`sync-no-barrier`](../../model/MUTATIONS) (CrcKept) and
[`sync-no-barrier-after-a-clear`](../../model/MUTATIONS) (CrcKept).

```tla
ClearAfterParity == ~dev.G => \A c \in Chunks : dev.par[c] = Durable(c)
```

ClearAfterParity: a stripe whose bit is clear in the log has the parity of its data, so not one with a member deferred.
Broken by [`sync-log-before-the-parity`](../../model/MUTATIONS) (ClearAfterParity), [`sync-log-of-a-marked-stripe`](../../model/MUTATIONS) (ClearAfterParity)
and [`sync-log-of-a-deferred-stripe`](../../model/MUTATIONS) (ClearAfterParity); with a refused flush that drops the parity,
by [`sync-kept-not-written-again`](../../model/MUTATIONS) (ClearAfterParity), [`sync-kept-parity-not-written-again`](../../model/MUTATIONS) (ClearAfterParity) and
[`sync-let-go-unmarked`](../../model/MUTATIONS) (ClearAfterParity) ([D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them)).

```tla
Given == Idle /\ ram.pent = None /\ ~n.exposed => \A c \in Chunks : Below(c) => Passes(c) \/ Rebuilds(c)
\* ...
AckedGiven ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) /\ Cardinality(hist[c].can) = 1 => Passes(c) \/ Rebuilds(c)
```

Given: with no write lost, a member read from the device passes its CRC or is rebuilt. AckedGiven: with one lost too, for a
member whose last value a flush acknowledged. Neither asks it of a member hit by a fault while another was deferred, beyond
the protection of m - D, none here (`n.exposed`). Broken by [`sync-discard-drops-the-parity-entry`](../../model/MUTATIONS) (AckedGiven) and
[`sync-mark-drops-the-parity-of-new-data`](../../model/MUTATIONS) (AckedGiven); `KnownLetGo.cfg`, the kept entries let go after
refused flushes, breaks the second, a limit of [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them).

```tla
StatusKept == ~ram.misled
```

StatusKept: a flush from above completes with an error while an entry it covers has failed, also where the data refused is
what was there before, which no value read tells. Broken by [`sync-status-not-told`](../../model/MUTATIONS) (StatusKept).

```tla
    /\ LET ok == ram.failed = {} /\ ~ram.erred IN
```

A pass for a flush from above remembers that an entry failed to write back, whatever comes over the entry before the pass
ends: a write from above makes the entry dirty and no longer failed, but the flush still completes with an error. Keeps
FlushKept. Broken by [`sync-rewrite-hides-the-failure`](../../model/MUTATIONS) (FlushKept). In the driver: `src/writeback.c`:
`cache_finish_entry`, `cache_worker` (`cache->erred`); `src/sync.c`: `cache_complete_flushes`. Tests of the driver:
[`test_flush_errors.py`](../../tests/test_flush_errors.py).

A flush of the lower device that succeeds with nothing made durable, `Lying`, is one fault of its whole batch since
2026-12-22: its writes stay in the cache of the device, for the next good flush or a crash. The driver does not stand one
as the flush before the ack, the first one or that of a resume after a restart of the host, so those are known faults
(`KnownSyncLieSilent.cfg`, `KnownSyncLieData.cfg`, `KnownSyncLieOpen.cfg`); as the last flush it breaks nothing
(`SyncLieLast.cfg`): see [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) and the same in the slice.

A write the device lost may land on another place when its cache lets it go, `Misdirect`, since 2026-12-22: on the data of
another member it is damage, on the parity a parity that encodes nothing (`SyncMisdirected.cfg`). The slice, the copies and
the bitmaps have it too; of the copies, a block of entries landing on its other copy is a known fault (99).

### A fresh chunk by its leading copy only

```tla
Fresh(c) == c \in ram.since \ ram.unsure
Accepts(c) == (IF Fresh(c) THEN {ram.L[c]} ELSE {ram.L[c], ram.T[c]}) \ {Empty}
Passes(c) == Data(c) \in Accepts(c)
```

A fresh chunk, written back since the last sync with a write back that did not fail, passes by its leading copy alone, in a
read from above, as a member of a stripe operation, as the old data of read-modify-write, and in a rebuild in a stripe not
marked ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)): the trailing copy may still accept the data before a write the drive lost or a refused flush dropped. Keeps
NoSilent and AckedGiven. A parity written since the last sync is fresh too, for a rebuild, so `ParityGood` takes it by its
leading copy alone. Broken by [`sync-fresh-passes-by-either-copy`](../../model/MUTATIONS) (AckedGiven), as a member of a
stripe operation, and [`sync-fresh-rebuilt-by-either-copy`](../../model/MUTATIONS) (NoSilent), the parity and the value taken
together, as either alone stands one fault; in the slice by [`slice-fresh-rebuilt-by-either-copy`](../../model/MUTATIONS)
(NoSilent). Since [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) the rule guards nothing in a read from above in the models, as the trailing copy holds the new
CRC before the ack: no configuration of the slice or of the model of the copies finds it taken out of a read. In the driver: `src/read.c`: `lower_read_check`; `src/parity.c`:
`cache_member_mismatches`; `src/rebuild.c`: `cache_rebuild_member`, `cache_rebuild_take`. Tests of the driver:
[`test_fresh.py`](../../tests/test_fresh.py), [`test_lost_writes.py`](../../tests/test_lost_writes.py):
`test_lost_data_of_a_rewrite_is_rebuilt_at_once`.

### A discard after the parity entries

```tla
Discard(c) ==
    /\ Discards /\ Works /\ ~ram.taken /\ n.writes < MaxWrites /\ (c \in ram.bit => Known /\ ram.pent = None)
```

A discard of a member written marks its stripe, and the mark drops the deltas of its parity entries, the only place the new
data of a member whose write the drive lost may still be: so it waits until they are written back ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)). The parity of new
data of a member deferred stays until the resync. Keeps AckedGiven. Broken by [`sync-discard-drops-the-parity-entry`](../../model/MUTATIONS) (AckedGiven),
and the parity of new data by [`sync-mark-drops-the-parity-of-new-data`](../../model/MUTATIONS) (AckedGiven). In the driver:
`src/cache.c`: `cache_discard_parity`. Tests of the driver: [`test_fresh.py`](../../tests/test_fresh.py):
`test_a_lost_write_beside_a_discard_of_another_member`, `test_a_lost_deferred_write_beside_a_discard_of_another_member`.

### The pin marks until the last flush

```tla
Ready(c) ==
    /\ c \notin ram.since \cup ram.zero /\ (c \in ram.bit \/ ~ram.clears) /\ ~SettleDue(c)
\* ...
       /\ ram' = [ram EXCEPT !.pc = IF sent THEN "flush3" ELSE "idle", !.L = L, !.T = T,
                             !.since = IF sent THEN @ ELSE {}, !.unsure = IF sent THEN @ ELSE {},
                             !.zero = IF sent THEN @ ELSE {}, !.psince = sent /\ @, !.relog = clear, !.log = @ /\ ~Clearable]
```

A sync takes the pin marks off only once its last flush succeeds ([D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)): refused, the trailing copies and the zeroed entries
of its last batch may not be on the device, so the chunks stay written since the last flush, fresh, and the next sync writes
the batch again; a chunk whose entries wait to be zeroed takes the barrier too, so that they are not zeroed over a write back
after the discard. Broken by [`sync-zeroed-without-a-barrier`](../../model/MUTATIONS) (TrailAfterData), and in the slice by
[`slice-zeroed-without-a-barrier`](../../model/MUTATIONS) (Available). Since [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) the trailing copies are durable
before the last batch, which holds only the entries of the chunks discarded and the clear of the log: the marks kept to the
last flush guard nothing more in the models, no configuration of the slice, the copies, the sync or the change of the table
finds them taken off before it, and their mutations were dropped. In the driver: `src/metadata_trail.c`:
`metadata_write_trails`, `metadata_unpin_synced`, `metadata_zero_leads`, `metadata_written_since_flush`; `src/sync.c`:
`cache_sync`. Tests of the driver: [`test_pin_marks.py`](../../tests/test_pin_marks.py).

### The trailing copies before the ack, and the publication of the bitmap

```tla
NewGen(r) == LET g == r.wtop + 1 IN IF g % 2 # r.wgood % 2 THEN g ELSE g + 1
Publish(r, tp) == [x \in Group(NewGen(r)) |-> TBlock(NewGen(r), r.w.bit, r.lp, tp)]
\* ...
Mend(r) ==
    LET b == TBlock(r.w.gen, r.w.bit, r.tbl.lg, r.tbl.tg)
        same == {x \in Group(r.w.gen) : x \in r.wout \/ View(x) # b} IN
    [x \in same |-> b]
\* ...
Cancels(r) == (r.wout \cup r.wmarks) \ Group(r.w.gen)
```

The order of [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), in the models since 2026-12-21 and not in the driver: the trailing copies of the chunks written
back go with the bitmap of written chunks, before the flushes from above complete; a first write back zeroes the trailing
copy beside the leading one. The read backs of D54 do not reach the medium where the drive answers from its cache, and since
2026-12-22 the device of the models keeps a write it lost in its cache for reads: they guarded nothing, and their mutations
were dropped. In their place the bitmap of written chunks is published by
[D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups),
since 2026-12-22: six places a block in two groups of three, a sync writing the block with a new generation into the group that
does not hold the one last published whole (`Publish`), the same group again after a refusal (`NewGen`), then a flush, then the
ack; a resume takes the largest generation read, writes it over the places of its group that do not read as it and cancels the
places of the other group that did not read (`Mend`), then a flush, before it serves. In the slice it keeps NoSilent with one
lost write, a copy torn or unread, or a refused flush, and any two crashes, and with two copies unread at one resume. Broken by
[`trail-after-the-ack`](../../model/MUTATIONS) (NoSilent),
[`publish-in-place`](../../model/MUTATIONS) (WrittenSound), [`resume-takes-any-copy`](../../model/MUTATIONS) (Available),
[`resume-without-the-fix`](../../model/MUTATIONS) (NoSilent), [`mend-not-flushed`](../../model/MUTATIONS) (WrittenSound); in the
model of the bitmaps by [`refused-into-the-other-group`](../../model/MUTATIONS) (NoSilent),
[`mend-leaves-unread`](../../model/MUTATIONS) (Newest) and [`no-cancel`](../../model/MUTATIONS) (Newest); in the model of the copies
by [`copies-trail-not-zeroed`](../../model/MUTATIONS) (CopiesSound). A cancel is two writes with FUA in turn since
[D58](DECISIONS.md#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end), 2026-12-22: each place of the other group
that did not read, or shows the mark T, gets T, then End, each waited for (`Cancels`), so a copy unread and one write of its
cancel lost leave no larger generation (`BitmapsWrittenUnreadLost.cfg`, a known fault until then). Broken by
[`cancel-without-the-end`](../../model/MUTATIONS) (Newest) and [`cancel-mark-not-redone`](../../model/MUTATIONS) (Newest).
## The change of the table

`model/Table.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) is the model of the change of
the table: the steps of `model/Sync.tla` as they are, and a suspend, also one whose sync fails, then the same table resumed,
a reload, which takes over the bitmap the old table failed to write
([D27](DECISIONS.md#d27-a-reload-takes-the-bitmap-the-old-table-failed-to-write)), or a removal and a table created later.
It keeps the invariants of [the order of the sync](#the-order-of-the-sync) through all of them. Broken by
[`table-bitmap-not-taken-over`](../../model/MUTATIONS) (NoSilent), [`table-bitmap-not-written`](../../model/MUTATIONS) (TrailAfterData),
[`table-log-not-read`](../../model/MUTATIONS) (ClearAfterParity) and [`table-resumed-without-a-flush`](../../model/MUTATIONS) (TrailAfterData). Given holds of a live
table only, as a suspended one has no CRC in RAM: `TGiven`.
A table flushes the device at its resume before it reads anything, or, with that flush refused, is shut until the next resume
([D50](DECISIONS.md#d50-a-table-flushes-the-lower-device-before-it-reads-anything)). In the driver: `src/sync.c`: `cache_open`;
`src/dm-dcorr.c`: `dcorr_preresume`. Tests of the driver: [`test_resume.py`](../../tests/test_resume.py).

```tla
Opens(r) ==
    \/ ram' = [r EXCEPT !.shut = FALSE, !.own = TRUE] /\ FlushOk("open")
    \/ ram.shut /\ ram' = [r EXCEPT !.shut = TRUE] /\ UNCHANGED <<dev, vol, n>>
```

```tla
PinMarks(r) == [r EXCEPT !.since = ram.since, !.unsure = ram.unsure, !.zero = ram.zero, !.psince = ram.psince,
                         !.parity = ram.parity, !.own = @ \/ ram.since # {} \/ ram.zero # {} \/ ram.psince]
```

A suspend whose sync failed keeps the pin marks, though it drops the CRCs; the same table resumed holds them, and a reload hands
them to the new table as the bitmap ([D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)), which holds them as its own, also if its resume is refused: a member written back
since the last flush stays fresh, and the next sync writes its trailing copy. A removal loses them, which the model counts as
an entry lost with the table. Keeps NoSilent where a refused flush of the suspend dropped a write, with no crash. Broken by
[`table-suspend-forgets-the-pin-marks`](../../model/MUTATIONS) (NoSilent), [`table-suspend-forgets-the-written-back`](../../model/MUTATIONS) (NoSilent),
[`table-suspend-forgets-the-failed`](../../model/MUTATIONS) (TGiven), [`table-pin-marks-not-handed-over`](../../model/MUTATIONS) (NoSilent) and
[`table-removal-keeps-the-history`](../../model/MUTATIONS) (NoSilent); in the model of the copies by
[`copies-pin-marks-not-handed-over`](../../model/MUTATIONS) and [`copies-pin-marks-not-held`](../../model/MUTATIONS) (CopiesSound). The mark of the parity and those of the entries to zero have no positive
control, see D52. In the driver: `src/cache.c`: `cache_suspend`; `src/metadata_trail.c`: `metadata_keep_marks`,
`metadata_take_kept_locked`, `metadata_load_kept`, `metadata_take_marks_over`; `src/dm-dcorr.c`: `dcorr_take_bitmap`,
`dcorr_preresume`, `dcorr_dtr`. Tests of the driver: [`test_pin_marks.py`](../../tests/test_pin_marks.py).

No mutation shows that the barrier of D27 is needed, a first write back of a chunk with its bit clear waiting for a sync after a
bitmap was taken over: it is there for the entries of a discard to be zeroed first, and the new table does not zero them.

```tla
Clean == table = "suspended" /\ n.failures = 0 =>
    /\ Dirty = {} /\ ~ram.dirty /\ ram.pent = None /\ ram.defer = None
    /\ dev.W = [c \in Chunks |-> c \in ram.bit] /\ (dev.G => ram.stuck)
    /\ n.crashes = 0 /\ n.restarts = 0 => \A c \in ram.bit : dev.L[c] = dev.T[c]
```

Clean: after a suspend with nothing refused, all the next table needs is durable on the device, and no member is left
deferred, as a suspend catches every stripe up. Broken by [`table-suspend-without-a-sync`](../../model/MUTATIONS) (Clean) and
[`sync-suspend-without-the-catch-up`](../../model/MUTATIONS) (Clean).
