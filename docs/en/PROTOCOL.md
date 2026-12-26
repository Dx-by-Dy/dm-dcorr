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
  by [`slice-log-write-before-the-second-copy`](../../model/MUTATIONS) (LogSound) and
  [`slice-log-one-copy-as-it-is`](../../model/MUTATIONS) (LogSound).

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

In a stripe marked for its resync, the parity may still encode the data of a member a discard cleared, or zeros for it if the stripe was recomputed since; its entry does not tell
which. A sector the first try does not rebuild is tried with all the members cleared among the unknowns, then with each one that was written once as zeros or by its data below, in every
choice of them, one with a tombstone also as an unknown ([D44](DECISIONS.md#d44-the-rebuild-with-a-discarded-member), [D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways)).

```tla
         \cup (IF resync[st]
               THEN Solve(U \cup C, zeros)
                    \cup UNION {UNION {Solve(U \cup (B \cap Damaged) \cup N, below(B)) : N \in SUBSET (B \cap Tombs)} :
                                   B \in SUBSET Once}
               ELSE {})
```

- **Keeps:** [DiscardRebuild](#discardrebuild).
- **Broken by:** [`discarded-not-read`](../../model/MUTATIONS) (DiscardRebuild),
  [`damaged-below-known`](../../model/MUTATIONS) (DiscardRebuild), [`tombstones-never-unknown`](../../model/MUTATIONS)
  (DiscardRebuild), [`discarded-by-its-entry-alone`](../../model/MUTATIONS) (DiscardRebuild, finding 35),
  [`tombstones-unknown-together`](../../model/MUTATIONS) (DiscardRebuild).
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
              !.last = IF h.powered \/ h.open THEN v ELSE @, !.powered = FALSE,
              !.lost = IF h.open THEN None ELSE @, !.open = FALSE]
```

A loss of power leaves the sector with any value of `can`, and the first read after it settles which. A restart of the
host, or a table gone with what it had in RAM, leaves what the device holds, its cache included, and makes nothing
durable: a loss of power later may still give any value of `can`, as of a bare drive. `model/Parity.tla` has no such step,
the slice and the models of the copies, the bitmaps, the sync and the change of the table do.

```tla
PowerLost(h) == [h EXCEPT !.last = None, !.powered = FALSE, !.lost = None, !.open = FALSE, !.flush = None]
\* ...
RamLost(h, v, b) ==
    LET open == h.last # None /\ v # None /\ b \notin {None, v} IN
    [h EXCEPT !.last = IF @ = None THEN None ELSE v, !.powered = @ \/ (h.last # None /\ v = None),
              !.lost = IF open THEN b ELSE None, !.open = open, !.flush = None]
```

After a restart of the host over a write the drive lost and still gives from its cache, either value may come first, `open`: the
first read settles which, and the other is wrong from there on.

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
as long as the parities suffice for what is lost of what they encode: the erasures, the deferred members and those discarded since with their data below damaged. Not where a crash undid a
discard after the resync that took it as zeros, which point 8 of [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) closes, not in this model. Until
[D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways) it left out an old tombstone too, and one that hides damage.

```tla
DiscardRebuild ==
    Up => \A d \in DataSlots :
        LET st == d[1]
            U == LostData(st) \cup Deferred(st)
            C == Cleared(st) \ U
            Lost == {j \in C : j \in held[st] /\ ReadOf(<<st, j>>) = Bad}
            good == Cardinality(GoodPar(st)) IN
        (/\ bitRam[d] /\ ReadOf(d) = Bad /\ crc[d] = {View(d)}
         /\ resync[st] /\ held[st] # None /\ (\A j \in DataIdx : bitRam[<<st, j>>] => j \in held[st])
         /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
         /\ d[2] \in Deferred(st) \/ Cardinality(U \cup Lost) <= good)
        => View(d) \in Rebuilt(d)
```

- **Kept by:** [The discarded members tried](#the-discarded-members-tried), [The tombstone until the parity
  follows](#the-tombstone-until-the-parity-follows), [A discard marks its stripe, after the
  log](#a-discard-marks-its-stripe-after-the-log).
- **Broken by:** [`discarded-not-read`](../../model/MUTATIONS) (DiscardRebuild),
  [`damaged-below-known`](../../model/MUTATIONS) (DiscardRebuild), [`tombstones-never-unknown`](../../model/MUTATIONS)
  (DiscardRebuild), [`discarded-by-its-entry-alone`](../../model/MUTATIONS) (DiscardRebuild), [`tombstones-unknown-together`](../../model/MUTATIONS)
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
Broken by [`no-barrier`](../../model/MUTATIONS) (Available), [`bits-before-data`](../../model/MUTATIONS) (Available),
[`zeroed-before-the-clear`](../../model/MUTATIONS) (Available), [`first-pair-not-written-again`](../../model/MUTATIONS) (Available) and
[`shut-table-writes`](../../model/MUTATIONS) (Available).

```tla
OneFault == n.losses + n.unread + n.failures + n.lies <= 1 /\ n.damage = 0
AckedAvailable ==
    Idle /\ ram.pent = None /\ n.acked /\ OneFault /\ Below /\ ram.kept = None => DataPasses \/ Rebuilds
```

AckedAvailable, since 2026-12-22: once a flush from above has acknowledged data of X (`n.acked`, a ghost), with one fault
and any crashes X passes or is rebuilt, point 1 of [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands); damage
is left to the rebuild, as with the parity deferred it is beyond the protection (D39). Of the four known faults that broke it
that day by one lost write and a crash, [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) closed three (83, 92, 93: `SliceAckedLostTrail.cfg`, `SliceAckedLostLead.cfg`,
`SliceAckedLostLeadNew.cfg`) and that of a resume whose flush lies (97, `SliceLieOpen.cfg`). `KnownAckedLostData.cfg` still
does, what is left of 91; so do a lying flush before the ack and a crash, `KnownLieAckedOld.cfg` (96) and `KnownLieData.cfg`.
Each is a read that fails, never wrong data ([TODO](TODO.md#integrity-and-durability)).

```tla
AckedUnlessBlind == n.blind \/ AckedAvailable
\* ...
Stranded ==
    /\ Idle /\ ram.pent = None /\ n.acked /\ OneFault /\ Below /\ ram.kept = None
    /\ ram.l = ram.t /\ ~DataPasses /\ ram.l \notin Solves
NotStranded == ~Stranded
```

Both ask only once a flush from above has covered a write of the run, so not of the data there before it, after a discard of it (135): `model/SliceGiven.tla`, over this model, asks that too, since 2026-12-24, by OneGiven and OneGivenBut91.
AckedUnlessBlind: the same but for what is left of 91, a rewrite begun while the drive still gave from its cache the data of a
write it had lost (`n.blind`, a ghost), so that nothing showed the loss. NotStranded: a chunk with one CRC in force is never left
with neither its data nor its parity passing it, as then no rule of a read helps, only the order of the writes. Broken by
[`settle-trusts-the-cache`](../../model/MUTATIONS) (NotStranded), [`sync-takes-a-held-chunk`](../../model/MUTATIONS) (NotStranded),
[`operation-parity-before-the-pair`](../../model/MUTATIONS) (NotStranded), [`resync-before-the-clear`](../../model/MUTATIONS) (NotStranded) and
[`resume-without-a-flush`](../../model/MUTATIONS) (NotStranded): the data a settle reads after a restart of the host is only in the cache of the
drive, and the settle's own write of it is lost. AckedUnlessBlind is broken by [`old-data-not-rebuilt-first`](../../model/MUTATIONS) (AckedUnlessBlind) and
[`write-back-before-the-settle`](../../model/MUTATIONS) (AckedUnlessBlind).

```tla
E(v, o, u, g) == [v |-> v, o |-> o, u |-> u, g |-> g, h |-> g]
\* ...
SettleDue == Unsettled /\ (DataPasses \/ Rebuilds)
\* ...
Settles == Idle /\ SettleDue /\ ~ram.shut /\ ~ram.ro
\* ...
    /\ \E lost \in Lost([data |-> SettleVal]) : Send([data |-> SettleVal], {"data"}, lost)
\* ...
Pair(e) == [x \in Entries |-> e]
\* ...
    /\ \E lost \in Lost(PairWs) : Send(PairWs, IF ram.w.bit THEN Entries ELSE {}, lost)
```

The entries since [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), in the models since 2026-12-22 and not in the driver: both copies of an entry are written at once, the
pair, before the data, and are the same: the new CRC `v`, the CRC in force before it `o`, a mark `u` and the generation `g`. A
rewrite sends them with FUA, or, in a stripe at rest, with none and a flush (D68, below); a first write back elsewhere, its bit clear, with its data and no FUA. The CRC before stays in force while `g`
is above the table of the generations or `u` is set. A chunk with two in force is settled first, before a read of it returns,
before a resync and before a write back over it: the data that tells which one is right is written again in place with FUA, then
the pair with its CRC alone. So a read waits for it: [`read-before-the-settle`](../../model/MUTATIONS) (NoSilent), and a CRC before that never goes
out of force gives the old data back: [`crc-before-never-out-of-force`](../../model/MUTATIONS) (NoSilent). Each part of the pair has its own:
[`pair-without-fua`](../../model/MUTATIONS) (Available), the pair of a stripe not at rest sent with its data, [`pair-without-the-crc-before`](../../model/MUTATIONS) (Available),
[`both-crcs-not-marked`](../../model/MUTATIONS) (Available), the block written for a neighbour without the mark, and
[`one-copy-before-the-data`](../../model/MUTATIONS) (AckedAvailable), the order before D61.

The pair in a stripe at rest, since [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), 2026-12-24, in the models and not in the driver:

```tla
AtRest ==
    /\ ram.job.kind = "rmw" /\ ram.pent = None /\ ~ram.psince /\ \A x \in Pars : View(x) = ram.job.old
\* ...
Shown == IF Leading THEN View("L") = PairWs["L"] ELSE IF Split THEN View("T") = PairWs["T"] ELSE \E x \in Entries : View(x) = PairWs[x]
```

Nothing of the stripe has been written since the last sync, no parity waits, and the parities are read and good. Then the pair goes with no FUA, as those of many chunks and of their parities go at once, and a flush for all of them; one copy is read back (`Shown`), as the drive may have lost its cache (121), and
goes again once where neither shows it; and only then the data. So a crash alone leaves no data without a CRC: Available, above, holds here as with FUA. Broken by [`data-before-the-pair`](../../model/MUTATIONS) (Available), no flush between the two. That the parities are read and pass their CRCs first is for their content, which the slice does not
have: see ParityOfData in [the sync](#every-pair-before-any-data).

At the level `strict` (`Split`) each copy of the pair has a flush of its own, the parity of any write back but a deferred one waits for a flush over its data, and the publication goes in two halves:

```tla
LiedAvailable == n.losses = 0 /\ n.unread = 0 /\ n.damage = 0 /\ Below => DataPasses
```

LiedAvailable: no data is without a CRC there after a flush that lies either, any one of a write back, of a sync or of a resume (`SliceGivenSplitAnyLie.cfg`). Broken by [`split-without-its-flush`](../../model/MUTATIONS) (LiedAvailable), both copies under one flush. The parity with the data under one flush breaks NotStranded, [`split-parity-not-held`](../../model/MUTATIONS) (NotStranded);
the publication under one, NoSilent, [`split-publication-in-one`](../../model/MUTATIONS) (NoSilent): a first write acknowledged reads as zeros after a crash (96). Two of the three places go before the first flush: with one there, its write lost and the second flush lying leave nothing (168, `SliceSplitLieLostPlace.cfg`), [`split-one-place-first`](../../model/MUTATIONS) (WrittenSound). And each copy of the pair is read back after its own flush (169, `SliceSplitLostCopyCacheLost.cfg`): [`split-one-copy-read-back`](../../model/MUTATIONS) (CopiesSound) reads one after both, as below `strict`. The data and the parities are read back there too after the first flush of a sync (point 2 of [D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack), 165; `SliceGivenSplitCacheLost.cfg`), broken by [`strict-does-not-read-the-data-back`](../../model/MUTATIONS) (OneGivenBut91).

```tla
AstrayGiven == Idle /\ ram.pent = None /\ n.losses <= 1 /\ Below /\ ram.kept = None => DataPasses \/ Rebuilds
```

AstrayGiven, since 2026-12-25: with two parities a write that goes astray onto one of them takes two places, and the other parity gives the data (163, `SliceGivenBatchMisdirected.cfg`): [`bad-parity-drops-the-change`](../../model/MUTATIONS) (AstrayGiven) drops the change for the good one too.

The generations of the entries, since
[D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks),
2026-12-22, in every model that has the entries since [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), one for the pair: raised by each write of the block; the
block of the bitmap of written chunks carries their table (`TBlock`), published in every sync that wrote entries
(`edirty`); a resume takes a copy below the table, or not its own, for stale, accepting nothing, and the newer of the others
decides alone. Two writes of one write back
lost then give no wrong data (`SliceTwoLostNew.cfg`, `SliceTwoLostOld.cfg`, 76), but where the host restarts before the publication and nobody reads the chunk before the next flush (`KnownTwoLostRestart.cfg`, a limit). The generation is in every sector of a block
of entries, and `g` above is that of the sector of X: a crash may tear a write of a copy by sectors (`TornEntries`, `Torn`,
`NeighborEntries`), and a header current over an old sector would accept the old data (`SliceTornEntriesNew.cfg`,
`SliceTornEntriesOld.cfg`, 101). RAM writes the pair next above every generation the sectors of either copy show (`eg`) and
publishes for it the least of those of a copy (`ep`), so that a crash alone fails no read (`SliceTornCrashesNew.cfg`,
`SliceTornCrashesOld.cfg`). Broken by [`stale-copy-trusted`](../../model/MUTATIONS) (NoSilent),
[`table-not-published`](../../model/MUTATIONS) (NoSilent), [`generation-per-block`](../../model/MUTATIONS) (NoSilent), the
generation in the header only, and [`table-of-the-largest-sector`](../../model/MUTATIONS) (Available).

```tla
Emulated == (Failing \cup Lies) \cap {"pair", "data", "log", "cancel", "other"} # {}
\* ...
Refused(r) == [r EXCEPT !.redo = r.kept # None \/ r.pkept # None \/ r.loose, !.missed = FALSE]
\* ...
AfterFua(r) == Refused(r)
```

The FUA of a drive that has none, since 2026-12-23: a write and a flush of the whole cache, which may be refused or lie
([RESEARCH.md](RESEARCH.md#what-linux-does-with-fua-and-with-a-drive-that-restarts-2026-12-23)). Refused, it fails the write and may drop writes of others that
had ended well, so any write with FUA that fails counts as a refused flush, whatever it was for: the next sync writes the kept
entries again (`SliceFuaRefusedOld.cfg`, `SliceFuaRefusedNew.cfg`, `SliceFuaCancel.cfg`, 112). Broken by
[`refused-fua-not-a-flush`](../../model/MUTATIONS) (AckedAvailable). A rewrite whose pair was refused is given up till after a sync, its
stripe marked, its chunk with two CRCs in force and not fresh, and the generation of that pair not published: the next sync writes the
block again first, with a new generation and the mark that both CRCs of this chunk count, and publishes that one. It does the same where
the write back of a neighbour in the block failed (`NeighborFails`, `SliceNeighborRefused.cfg`), as the entries of the others written since
would keep both CRCs in force on the device after RAM has settled them (`SettledBelow`, 152). Broken by
[`refused-pair-fresh`](../../model/MUTATIONS) (AckedAvailable), [`refused-block-without-the-mark`](../../model/MUTATIONS) (OneGiven),
[`failed-block-not-written-again`](../../model/MUTATIONS) (NoSilent; `SliceNeighborRefusedLost.cfg`) and, for the log, [`refused-log-taken-fua`](../../model/MUTATIONS) (LogSound). A lie of that flush is made good by the flush of the next write with FUA
(`SliceFuaLie.cfg`), but after the pair, where data without FUA comes next (`KnownFuaLiePair.cfg`, 114; no wrong data,
`SliceFuaLiePair.cfg`). By [D62](DECISIONS.md#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again).

```tla
IsThere == \E x \in Group(ram.w.gen) : View(x) = TBlock(ram.w.gen, PubBit(ram), PubEg(ram))
```

The cache lost while the table runs, `CacheLost`, with the next flush good: one place of the publication is read back after its flush, before
the ack, the next of its group if that one does not show the block, and the block published again if none does ([D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack)), so no wrong data comes of it (`SliceCacheLostOld.cfg`, `SliceCacheLostNew.cfg`, 115).
A resume reads back one of the places it has written, before the table serves (`FixShown`, point 3 of D63, 167): the place it took the block from may be a write the drive has lost, and with the cache gone nothing is left of the publication (`SliceMendCacheLostNew.cfg`, `SliceMendCacheLostOld.cfg`).
Broken by [`resume-publication-not-read-back`](../../model/MUTATIONS) (WrittenSound), by [`resume-reads-back-a-place-it-has-not-written`](../../model/MUTATIONS) (WrittenSound, `SliceMendCacheLostUnread.cfg`), as a place that was good before says nothing of those written, and in the bitmaps by [`bitmap-resume-not-read-back`](../../model/MUTATIONS) (WrittenSound, `BitmapsRestartCacheLost.cfg`) and, not there twice and served all the same, by [`bitmap-resume-lost-twice-serves`](../../model/MUTATIONS) (WrittenSound, `BitmapsRestartCacheLostAgain.cfg`). A block counts at a resume only at a place of the group its generation tells (170, `BitmapsStrayPublication.cfg`): [`bitmap-stray-block-counts`](../../model/MUTATIONS) (WrittenSound) takes one gone astray, of a publication that never was whole. The log needs no such read: a stripe is written to only once both copies of its bit have gone with FUA, so one of them is on the medium, and nothing waits for what a resume writes of it.
Broken by [`publication-not-read-back`](../../model/MUTATIONS) (WrittenSound), in the bitmaps by [`bitmap-not-read-back`](../../model/MUTATIONS) (WrittenSound,
`BitmapsCacheLost.cfg`) and in the sync by [`sync-publication-not-read-back`](../../model/MUTATIONS) (NoSilent, `SyncCacheLost.cfg`). Published again and not there again, the sync fails as by a
refused flush, so that no flush from above waits for ever (117; `SliceCacheLostTwice.cfg`, `SyncCacheLostTwice.cfg`): broken by
[`publication-lost-twice-acknowledged`](../../model/MUTATIONS) (WrittenSound), [`bitmap-lost-twice-acknowledged`](../../model/MUTATIONS) (WrittenSound) and
[`sync-publication-lost-twice-acknowledged`](../../model/MUTATIONS) (NoSilent). The bits and the table
are one block of the header ([D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header)): as two, which a crash may part, the cache lost twice, or two flushes that lie, gave the data of before a discard (118; `SyncLieTwice.cfg`), as
[`bits-and-table-in-two-blocks`](../../model/MUTATIONS) (NoSilent) does, by two flushes that lie; the cache lost twice no longer shows it, as the entries zeroed are read back too since D68. Before the first flush of a sync the
cache lost still loses data the sync acknowledges, a read failing (`KnownCacheLost.cfg`), a limit below the level `strict`.

```tla
CopiesSound ==
    Below => /\ DataPasses => View("data") \in Allowed(hist)
             /\ ram.pent = None => Takes \subseteq Allowed(hist)
```

CopiesSound: of the versions of the chunk the device can still give, in its place or by its parity, a read takes only
one the contract allows. Broken by [`shut-table-opened-as-it-is`](../../model/MUTATIONS) (CopiesSound) and
[`resume-takes-any-copy`](../../model/MUTATIONS) (CopiesSound), and by
[`marked-takes-the-crc-before`](../../model/MUTATIONS) (CopiesSound), a rebuild in a stripe marked that takes a value either CRC in force accepts,
point 4 of D42 eased (105).

```tla
WrittenSound == Up /\ ram.cache = None /\ ~ram.w.bit => Zero \in Allowed(hist)
```

WrittenSound: a bit clear in the bitmap of written chunks only where the contract allows zeros. Broken by
[`publish-in-place`](../../model/MUTATIONS) (WrittenSound), [`mend-not-flushed`](../../model/MUTATIONS) (WrittenSound) and [`resume-publication-not-read-back`](../../model/MUTATIONS) (WrittenSound).
`bit-not-written`, the first write back not marking the block of that bitmap to be written, was dropped with
[D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks):
the slice carries the table of the generations in that block and publishes it at every sync that wrote entries, which a first
write back always is, so the block goes whatever its mark; the format has them in one block too since [D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header).

```tla
LogSound ==
    Up /\ ~ram.g.bit /\ ram.pent = None /\ View("data") # Bad =>
        \A x \in Pars : View(x) \in {Bad, IF ram.w.bit THEN View("data") ELSE Zero}
```

LogSound: a stripe with its bit clear in the log has the parity of its data, unless the data or the parity is damaged.
Broken by [`log-cleared-early`](../../model/MUTATIONS) (LogSound) and [`delta-on-damaged-parity`](../../model/MUTATIONS)
(LogSound), a delta onto a parity that fails its CRC, which marks the stripe instead. [`older-copy-chosen`](../../model/MUTATIONS) (LogSound), the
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
    /\ IF ram.shut \/ ram.ro THEN UNCHANGED <<dev, vol, n>> /\ ram' = Given(Solved)
\* ...
Settles == Idle /\ SettleDue /\ ~ram.shut /\ ~ram.ro
```

A table read only marks the stripe by the log in RAM, though it cannot resync it, so that a rebuild there takes the rule of a
stripe marked; it settles nothing, and gives what it rebuilds to the read alone ([D53](DECISIONS.md#d53-a-table-read-only-writes-nothing-to-the-lower-device)). Keeps NoSilent after a crash and
damage, or a lost write of the trailing copy, and ReadOnlyKept. Broken by [`slice-read-only-marks-nothing`](../../model/MUTATIONS)
(NoSilent) and the two above. In the driver: `src/sync.c`: `cache_writes_nothing`; `src/writeback.c`: `cache_settle_reads`;
`src/parity.c`: `cache_resync_logged`; `src/rebuild.c`: `cache_rebuild_chunk`; `src/dm-dcorr.c`: `dcorr_map`. Tests of the
driver: [`test_read_only.py`](../../tests/test_read_only.py).

## The copies of the metadata

`model/Copies.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) is the model of the copies:
two chunks of one metadata block, its two copies, the area in RAM, the write back, the settle and the
sync that publishes the generation of the block ([D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), in the models only). The bitmaps, the log, the parity and the order of the sync are their interface
guarantees. Besides [NoSilent](#nosilent) it keeps the invariants below, each within the faults its configurations
allow. The bits and the table are one publication here since 2026-12-24, as they are one block of the header ([D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header)). Its two known faults, one flush that lies over a pair, are in [DEPLOY](DEPLOY.md#checking-the-model).

```tla
CopiesSound ==
    \A c \in Chunks : OnDevice(c) =>
        /\ Passes(c) => View("data", c) \in Allowed(hist[c])
        /\ ~Passes(c) => Rebuilt(c) \subseteq Allowed(hist[c])
```

CopiesSound, as in the slice: of the versions of a chunk the device can still give, a read takes only one the contract
allows, though the parity of a stripe marked may give any value here. Broken by [`marked-chunk-by-the-crc-before`](../../model/MUTATIONS) (CopiesSound),
[`dropped-pair-not-told`](../../model/MUTATIONS) (CopiesSound), the pair of a first write back dropped by a refused flush and an older entry read in
its place (106, `CopiesDroppedPair.cfg`), and by the pin marks lost, as the chunk is then no longer fresh and the CRC before accepts the data a lost
write left: [`pins-lost-after-a-failed-flush`](../../model/MUTATIONS) (CopiesSound) and [`pinned-area-dropped`](../../model/MUTATIONS) (CopiesSound).

A copy says which version is in force only if it cannot be the older one. In a stripe marked, where the parity may be of the data before, a rebuild takes nothing by one copy alone: [`copies-older-copy-alone-in-a-stripe-marked`](../../model/MUTATIONS) (CopiesSound, `CopiesOlderAlone.cfg`); a copy that did not read, or an entry damaged in one, counts as missing for that: [`copies-unread-copy-not-counted-bad`](../../model/MUTATIONS) (CopiesSound), [`copies-damaged-entry-not-counted-bad`](../../model/MUTATIONS) (CopiesSound). The next generation is counted on from a copy that does not read too, by the bound its bitmap gives (D55): [`copies-generation-of-an-unread-copy-not-counted`](../../model/MUTATIONS) (CopiesSound).
The CRC before of a rewrite is that of data one of the two in force accepts, not of whatever lies there: [`copies-crc-before-of-any-data`](../../model/MUTATIONS) (CopiesSound); and the entry of the chunk written back does not carry the mark by which both its CRCs would stay in force: [`copies-chunk-written-carries-the-mark`](../../model/MUTATIONS) (CopiesSound).
What a table shut gave a read holds until the chunk is written again (94), [`copies-shut-table-forgets-what-it-gave`](../../model/MUTATIONS) (CopiesSound), and no longer, [`copies-given-value-stays-for-the-next-write`](../../model/MUTATIONS) (CopiesSound); and no sync completes a flush from above before such a chunk is settled (157): [`copies-flush-before-the-settle-of-a-value-given`](../../model/MUTATIONS) (CopiesSound, `CopiesShutLostCrash.cfg`). Nor one that could not write a block it owes: [`copies-acknowledged-with-the-block-not-written`](../../model/MUTATIONS) (CopiesSound), [`copies-block-missed-twice-acknowledged`](../../model/MUTATIONS) (NoSilent, `CopiesCacheTwiceNew.cfg`).

```tla
InForce(e, table) == {e.v} \cup (IF e.g > table \/ e.u THEN {e.o} ELSE {})
\* ...
Decides(c, S, table) ==
    LET es == {e \in {View(x, c) : x \in S} \ {Bad} : e.g >= table} IN
    IF es = {} THEN One(Empty, 0) ELSE CHOOSE e \in es : \A d \in es : e.g >= d.g
\* ...
Held(c) == {v \in Versions : \A p \in env.pubs : v \in InForce(Decides(c, Copy, p.tbl), p.tbl)}
Whole == n.damage = 0 /\ (n.losses = 0 \/ (n.losses = 1 /\ "data" \notin Losing))
Kept == Whole => \A c \in Chunks : OnDevice(c) => View("data", c) \in Held(c) \cup Crcs(ram, c)
```

Kept: with no damage and at most one write of a copy lost, a chunk is never left without a CRC of its data: the entry a resume
would take, once both copies read, has it, or RAM does. Broken by [`block-without-the-mark`](../../model/MUTATIONS) (Kept), the block written for a
neighbour while this chunk has two CRCs in force; [`one-copy-of-the-pair`](../../model/MUTATIONS) (Kept);
[`data-after-a-refused-pair`](../../model/MUTATIONS) (Kept); [`failed-write-back-published`](../../model/MUTATIONS) (Kept); [`no-barrier-after-a-clear`](../../model/MUTATIONS) (Kept); and
[`given-value-in-the-block`](../../model/MUTATIONS) (Kept): what a table shut gave a read rules that read alone, and the block, written for the
neighbours too, keeps both CRCs of the entry (111). After a refused flush a block last written with no FUA is written again
before its generation is published, whatever it was written for, as its neighbours would read stale (`CopiesZeroRefused.cfg`, 116):
[`dropped-block-published`](../../model/MUTATIONS) (Kept). The next table is told that it has to be (`CopiesReload.cfg`):
[`loose-not-handed-over`](../../model/MUTATIONS) (KeptOld). The same after a write with FUA that failed, elsewhere too (`CopiesFuaRefusedNew.cfg`,
`CopiesFuaRefusedOld.cfg`, 112): [`copies-refused-fua-not-a-flush`](../../model/MUTATIONS) (Kept), with the read back of D68 taken out too, which finds such a pair gone as well; and of a pair with a copy refused the other
counts only once written again alone (113): [`pair-taken-by-one-copy`](../../model/MUTATIONS) (Kept).
A generation is published only once a copy that was written has it, also of a settle and of the entries zeroed: [`copies-settle-taken-by-neither-published`](../../model/MUTATIONS) (Kept), [`copies-zeroed-block-taken-by-neither-published`](../../model/MUTATIONS) (Kept), [`copies-owed-block-taken-for-written`](../../model/MUTATIONS) (Kept). A block is written only as it is known: [`copies-unread-block-taken-for-empty`](../../model/MUTATIONS) (Kept), [`copies-written-back-with-the-block-unread`](../../model/MUTATIONS) (Kept); the zeros go to the entries of the chunks discarded alone: [`copies-neighbours-zeroed`](../../model/MUTATIONS) (Kept).
A chunk is not written back twice with no flush between: [`copies-written-back-twice-before-a-flush`](../../model/MUTATIONS) (Kept); and with two CRCs left in force that no settle could take, the CRC before is that of the data there: [`copies-crc-before-of-a-value-given`](../../model/MUTATIONS) (Kept). It leaves out the data a refused flush drops, which the driver keeps in RAM
([D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them)) and this model
does not.

```tla
KeptOld == Whole => \A c \in Written : OnDevice(c) /\ View("data", c) = Old => Old \in Held(c) \cup Crcs(ram, c)
```

KeptOld: the same of a chunk whose data nobody has written since the start, also where a suspend failed and another table took over. That one takes the kept entries too
([D65](DECISIONS.md#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write)), but this model has none, so here it lets go of what was written since the last good flush, which breaks Kept: more
than the driver may do, so what holds here holds. A block owed after a refused flush stays so until a flush covers it, over a change of the table too: [`copies-refused-flush-forgotten`](../../model/MUTATIONS) (KeptOld), [`copies-owed-block-not-waited-for`](../../model/MUTATIONS) (KeptOld), [`copies-owed-block-not-handed-over`](../../model/MUTATIONS) (KeptOld); and the table after a shut one takes over its bitmap: [`copies-shut-table-taken-for-new`](../../model/MUTATIONS) (KeptOld).

```tla
Served == Whole /\ n.unread = 0 /\ Idle => \A c \in Chunks : OnDevice(c) /\ View("data", c) \in Held(c) => Passes(c)
```

Served: with every copy readable too, a read does not fail while a copy on the device accepts the data, once the worker
has tried it again. No mutation breaks it alone.

```tla
SettledBelow ==
    Whole /\ n.unread = 0 /\ Idle /\ ram.job = None /\ ~ram.shut /\ ~ram.redo =>
        \A c \in ram.bit \ ram.since : ram.new[c] = ram.old[c] /\ ram.new[c] # None /\ ram.gave[c] = None =>
            \A p \in env.pubs : InForce(Decides(c, Copy, p.tbl), p.tbl) \subseteq {ram.new[c]}
```

SettledBelow, as MembersBelow of [the sync](#every-pair-before-any-data): where RAM has one CRC of a chunk and owes the block no write, no other is in force on the device. So the next sync writes a block again before anything else whose write back failed (152), [`copies-failed-block-not-written-again`](../../model/MUTATIONS) (SettledBelow, `CopiesBesideRefused.cfg`); a block that neither copy took with its zeroed entries stays owed after the last flush (158), [`copies-owed-block-forgotten-by-the-last-flush`](../../model/MUTATIONS) (SettledBelow); and a table shut writes nothing (D50), [`copies-shut-table-writes`](../../model/MUTATIONS) (SettledBelow).

What is written to chunks at rest goes by [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush): both copies of the block with no FUA, a flush, one copy read back, and only then the data.

```tla
AtRest(S) == ~ByFua /\ S \cap ram.marked = {} /\ \A c \in S \cap ram.bit : Passes(c)
\* ...
IsBlock == ~ram.loose \/ \E x \in Copy \ out : \A c \in Chunks : View(x, c) # Bad /\ View(x, c).g = ram.gen
\* ...
                    ELSE IF ~Half /\ LastThere THEN [ram EXCEPT !.job.step = "data", !.loose = FALSE, !.missed = FALSE]
                    ELSE IF ~ram.missed THEN [ram EXCEPT !.job.step = "lead", !.missed = TRUE]
                    ELSE Fails(Refused(ram), Under)
```

With no flush between them a crash keeps the data and drops the pair: [`copies-data-before-the-flush`](../../model/MUTATIONS) (Kept). In a stripe marked the pair goes with FUA as in D61 (`fua`), and at rest too where `ByFua` says so; without it the same comes of it: [`copies-marked-pair-without-fua`](../../model/MUTATIONS) (Kept, `CopiesPairMarked.cfg`), [`copies-pair-without-fua`](../../model/MUTATIONS) (Kept). A block that neither copy shows after its flush goes again, once, then the write back is given up; the flush taken at its word leaves the whole block stale after one loss of the cache,
its other chunks too (121): [`copies-pair-not-read-back`](../../model/MUTATIONS) (KeptAtRest). At the level `strict` each copy is read back after its own flush, one refused or unread left out (169, `CopiesSplitCacheLostRestart.cfg`): [`copies-split-one-copy-read-back`](../../model/MUTATIONS) (CopiesSound). In a stripe marked a first write back still goes with no FUA and no flush of its own, and its block is read back after the first flush of the sync, before the table takes its generation (point 5): [`block-not-read-back`](../../model/MUTATIONS) (KeptAtRest). The entries of chunks discarded are zeroed so in every stripe,
at the end of a sync, and read back after its last flush; not there, the next sync writes the block again before its first one. Where the write of one copy is refused the write back goes on with the other, and the next write of the block mends the first (`CopiesRefusedCopy.cfg`, `CopiesRefusedBoth.cfg`, `CopiesSplitRefusedCopy.cfg`).

```tla
KeptAtRest ==
    Whole => \A c \in Written : OnDevice(c) /\ hist[c].can = {Old} /\ View("data", c) = Old => Old \in Held(c) \cup Crcs(ram, c)
```

KeptAtRest: Kept of a chunk nobody has written, whatever befalls a write of its neighbour. Kept is what a loss of the cache may break, as the data of the neighbour is lost with it (115). A block that went with no FUA is read back before its generation is published (121), also one with zeroed entries, and one that is not there twice fails the write back or the sync (117): [`copies-published-without-reading-back`](../../model/MUTATIONS) (KeptAtRest, `CopiesCacheMarked.cfg`), [`copies-zeroed-not-read-back`](../../model/MUTATIONS) (KeptAtRest), [`copies-pair-missed-twice-goes-on`](../../model/MUTATIONS) (KeptAtRest).

At the level `strict` each copy of the pair has its flush (`Split`), and the parity of any write back waits for one after the data, so that two flushes stand between the data and the table that puts the CRC before out of force: any one flush may lie (`CopiesSplitBatchLie.cfg`, `CopiesSplitLie*.cfg`). Broken by
[`copies-split-without-its-flush`](../../model/MUTATIONS) (Kept), the two copies under one flush; [`copies-split-parity-does-not-wait`](../../model/MUTATIONS) (Kept), one flush alone after the data; and [`copies-published-while-the-parity-waits`](../../model/MUTATIONS) (Kept), the sync that covers the data publishing its
generation at once. Below that level one flush that lies over the pair leaves a chunk with no CRC (114, `KnownCopiesLieLead.cfg`), and one over a first write back in a stripe marked makes the entries of its neighbours stale (121, `KnownCopiesLieFirst.cfg`); neither gives wrong data (`CopiesBatchLieLead.cfg`, `CopiesLieCrashes.cfg`). At `strict` a pair neither copy of which was taken sends no data, [`copies-split-taken-by-neither-copy`](../../model/MUTATIONS) (Kept); a flush refused between the two copies uses the generation up, [`copies-split-generation-used-twice`](../../model/MUTATIONS) (NoTie), as two blocks of one generation that differ cannot be told apart; and a flush from above waits for the parity as the publication does, [`copies-served-while-the-parity-waits`](../../model/MUTATIONS) (NoSilent).

```tla
PublishedGiven ==
    ram.pc = "bits" /\ ~ram.shut =>
        \A c \in env.held.bit \cap Coming(ram.hold).bit :
            \A l \in {dev["L"][c], vol["L"][c]} \ {None}, t \in {dev["T"][c], vol["T"][c]} \ {None}, d \in {dev["data"][c], vol["data"][c]} \ {None} :
                GivenBy(l, t, d, c, env.held) => GivenBy(l, t, d, c, Coming(ram.hold))
\* ...
KeptAcked ==
    Whole => \A c \in Chunks : OnDevice(c) /\ hist[c].can = {View("data", c)} => View("data", c) \in Held(c) \cup Crcs(ram, c)
```

`model/CopiesAsk.tla` asks two questions more, in seven configurations of their own, `CopiesAsk*.cfg`, so that no control breaks one of them first. PublishedGiven, as that of the sync: a publication takes no chunk away that what is durable gives, [`copies-publication-takes-away`](../../model/MUTATIONS) (PublishedGiven). KeptAcked: KeptAtRest of any chunk with one value the contract allows, as after a flush from above was acknowledged, [`copies-pinned-area-read-again`](../../model/MUTATIONS) (KeptAcked), an area with chunks written since the last flush read again from the device with its marks kept.

Whether the copies come to rest is asked in `model/CopiesLive.tla` (`ComesToRest`, `CopiesRests*.cfg`): once nothing more comes from above, every generation is published, no block waits to be written again and every stripe is resynced. A block that only waits to be written again makes a sync due (156): [`copies-owed-block-makes-no-sync-due`](../../model/MUTATIONS) (temporal, `CopiesRestsFua.cfg`).

The flush of a resume (D50) is held by the slice and the sync: here its want shows nowhere, as the parity of this model cannot
tell a chunk that nothing gives any more.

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
Newest == Up /\ ~ram.ro /\ ~ram.shut /\ ~ram.dirty => \A i \in Copy : Valid(dev[i]) /\ (Kind = "written" => i \in Group(dev[i].gen)) => dev[i].gen <= ram.gen
```

Newest: once the block in RAM has been written, no valid copy on the device, neither torn nor a mark of a cancel (D58), has a
larger generation, which the next resume would take for the newer one; not in a table shut, which writes nothing and opens
again as a new one (D57). Broken by [`log-none-from-zero`](../../model/MUTATIONS) (Newest): a block of the log with no valid copy started from
generation 0, as the driver does today (52), which `BitmapsLogUnread.cfg` finds.

## The order of the sync

`model/Sync.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) is the model of the sync:
one stripe of two data members and a parity, or two since D68, the passes of the worker for a flush from above, with syncs of barriers and of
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
[`sync-kept-taken-by-a-write`](../../model/MUTATIONS) (FlushKept), and where a write with FUA fails, of the stripe or of another
(`SyncFuaRefused.cfg`, 112), by [`sync-refused-fua-not-a-flush`](../../model/MUTATIONS) (FlushKept).

```tla
CrcsOf(c) == InForce(dev.E[c], dev.X[c])
\* ...
OutAfterData == \A c \in Chunks : dev.W[c] /\ Cardinality(CrcsOf(c)) = 1 => dev.data[c] \in CrcsOf(c)
CrcKept == \A c \in Chunks : dev.W[c] => dev.data[c] \in CrcsOf(c)
```

OutAfterData: the CRC before goes out of force only once the data the new one accepts is durable, so where one is left alone it
accepts what is below; until D61 this was TrailAfterData, of the trailing copy. Broken by
[`sync-without-the-first-flush`](../../model/MUTATIONS) (OutAfterData), [`sync-without-the-crc-before`](../../model/MUTATIONS) (OutAfterData),
[`sync-pair-without-fua`](../../model/MUTATIONS) (OutAfterData), the pair of a stripe not at rest sent with its data,
[`sync-failed-write-back-published`](../../model/MUTATIONS) (OutAfterData), the same in a write back with every pair first, [`sync-failed-in-a-batch-published`](../../model/MUTATIONS) (OutAfterData), [`sync-no-barrier`](../../model/MUTATIONS) (CrcKept) and
[`sync-no-barrier-after-a-clear`](../../model/MUTATIONS) (OutAfterData), [`sync-settle-writes-no-data`](../../model/MUTATIONS) (OutAfterData),
a settle that writes the pair with its CRC alone but not the data again, and [`sync-generation-forgotten-at-a-resume`](../../model/MUTATIONS) (OutAfterData). CrcKept: under a bit set one of the CRCs in force accepts the data below.
Broken by [`sync-entries-with-the-bits`](../../model/MUTATIONS) (CrcKept). The second flush, before the ack, keeps FlushKept:
[`sync-without-the-second-flush`](../../model/MUTATIONS) (FlushKept).

```tla
ClearAfterParity == ~dev.G => \A c \in Chunks, i \in Rows : dev.par[i][c] = Durable(c)
```

ClearAfterParity: a stripe whose bit is clear in the log has the parity of its data, so not one with a member deferred.
Broken by [`sync-log-before-the-parity`](../../model/MUTATIONS) (ClearAfterParity), [`sync-log-of-a-marked-stripe`](../../model/MUTATIONS) (ClearAfterParity)
and [`sync-log-of-a-deferred-stripe`](../../model/MUTATIONS) (ClearAfterParity); with a refused flush that drops the parity,
by [`sync-kept-not-written-again`](../../model/MUTATIONS) (ClearAfterParity), [`sync-kept-parity-not-written-again`](../../model/MUTATIONS) (ClearAfterParity) and
[`sync-let-go-unmarked`](../../model/MUTATIONS) (ClearAfterParity) ([D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them));
and after a restart of the host whose flush at the resume lied, as the cache of the drive alone may hold the bit that was read, by [`sync-log-read-from-the-cache-trusted`](../../model/MUTATIONS) (ClearAfterParity).

```tla
NotSettled(d) == SettleDue(d) \/ d \in ram.unsure \/ Mends(d)
Unsettled(c) == \E d \in Chunks \ {c} : NotSettled(d)
```

It needs too that no parity is computed from data the drive may still drop. A write refused may be in the cache of the drive all the same, with no kept entry of it, so a stripe operation
that reads the members, the resync among them, waits for a sync while a write back of one has failed since the last one, and then for its settle
([D66](DECISIONS.md#d66-a-stripe-operation-waits-for-a-sync-after-a-write-back-that-failed), 120). Broken by [`sync-resync-after-a-failed-write-back`](../../model/MUTATIONS) (ClearAfterParity) and
[`sync-operation-after-a-failed-write-back`](../../model/MUTATIONS) (ClearAfterParity); a member with two CRCs in force that it takes before the settle, by [`sync-operation-reads-an-unsettled-member`](../../model/MUTATIONS) (ParityRight). A parity whose own write was refused marks its stripe: [`sync-refused-parity-not-marked`](../../model/MUTATIONS) (ClearAfterParity).

```tla
Given == Idle /\ ram.pent = None /\ ~n.exposed => \A c \in Chunks : Below(c) => Passes(c) \/ Rebuilds(c)
\* ...
AckedGiven ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) /\ Cardinality(hist[c].can) = 1 => Passes(c) \/ Rebuilds(c)
```

Given: with no write lost, a member read from the device passes its CRC or is rebuilt. AckedGiven: with one lost too, for a
member whose last value a flush acknowledged. Given holds too with a lost write and a restart of the host where nothing is
deferred, by the flush of the resume: [`resume-without-a-flush-sync`](../../model/MUTATIONS) (Given); and with that flush lying, as a clear read at a
resume does not count as durable until the first sync and a write back waits for the settle:
[`sync-clear-read-trusted`](../../model/MUTATIONS) (Given) and [`sync-write-back-before-the-settle`](../../model/MUTATIONS) (Given). Neither asks it of a member hit by a fault while another was deferred, beyond
the protection of m - D, none here (`n.exposed`). A deferred member that fails its CRC is taken from the parity of new data, as the one on the device encodes its old data: [`sync-deferred-member-from-the-parity-on-the-device`](../../model/MUTATIONS) (Given). AckedGiven is broken by [`sync-discard-drops-the-parity-entry`](../../model/MUTATIONS) (AckedGiven) and
[`sync-mark-drops-the-parity-of-new-data`](../../model/MUTATIONS) (AckedGiven); `KnownLetGo.cfg`, the kept entries let go after
refused flushes, breaks the second, a limit of [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them).

A table shut writes nothing, so it settles nothing, and keeps in RAM which version of a member with two CRCs in force it gave (94): [`sync-shut-table-forgets-what-it-gave`](../../model/MUTATIONS) (NoSilent).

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
FlushKept. Broken by [`sync-rewrite-hides-the-failure`](../../model/MUTATIONS) (FlushKept), and for a member the pass gave up after a refused
flush by [`sync-given-up-hidden-by-a-rewrite`](../../model/MUTATIONS) (FlushKept; `SyncOverGivenUp.cfg`, 122). In the driver: `src/writeback.c`:
`cache_finish_entry`, `cache_worker` (`cache->erred`); `src/sync.c`: `cache_complete_flushes`. Tests of the driver:
[`test_flush_errors.py`](../../tests/test_flush_errors.py).

A flush of the lower device that succeeds with nothing made durable, `Lying`, is one fault of its whole batch since
2026-12-22: its writes stay in the cache of the device, for the next good flush or a crash. The driver does not stand one
as the first flush of a sync or the one before the ack, so those are known faults (`KnownSyncLieData.cfg`,
`KnownSyncLieSilent.cfg`), but at the level `strict`, where it takes both flushes of one publication (`KnownSyncSplitLieTwice.cfg`); as that of a resume after a restart of the host it breaks nothing since D61 (`SyncLieOpen.cfg`), nor as
the last flush (`SyncLieLast.cfg`): see [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) and the same in the slice.

A write the device lost may land on another place when its cache lets it go, `Misdirect`, since 2026-12-22: on the data of
another member it is damage, on the parity a parity that encodes nothing (`SyncMisdirected.cfg`). The slice, the copies and
the bitmaps have it too; of the copies, a block of entries landing on its other copy was a known fault (99) until D61 made the two the same.

### A fresh chunk by its new CRC only

```tla
Fresh(c) == c \in ram.since \ ram.unsure
Accepts(c) == (IF Fresh(c) THEN {ram.L[c]} ELSE {ram.L[c], ram.T[c]}) \ {Empty}
Passes(c) == Data(c) \in Accepts(c)
```

A fresh chunk, written back since the last sync with a write back that did not fail, passes by its new CRC alone, in a
read from above, as a member of a stripe operation, as the old data of read-modify-write, and in a rebuild in a stripe not
marked ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)): the CRC before may still accept the data before a write the drive lost or a refused flush dropped. Keeps
NoSilent and AckedGiven. A parity written since the last sync is fresh too, for a rebuild, so `ParityGood` takes it by its
new CRC alone. Broken by [`sync-fresh-passes-by-either-copy`](../../model/MUTATIONS) (NoSilent), by [`sync-pins-lost`](../../model/MUTATIONS) (NoSilent), a refused flush
that makes the sync forget which members are fresh, and [`sync-fresh-rebuilt-by-either-copy`](../../model/MUTATIONS) (NoSilent), the parity and the value taken
together, as either alone stands one fault; in the slice by [`slice-fresh-rebuilt-by-either-copy`](../../model/MUTATIONS)
(NoSilent). In the driver: `src/read.c`: `lower_read_check`; `src/parity.c`:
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
data of a member deferred stays until the resync. In a stripe left by a crash a discard waits for no resync, as a rebuild there tries the member discarded too (144), see [every pair before any data](#every-pair-before-any-data). Keeps AckedGiven. Broken by [`sync-discard-drops-the-parity-entry`](../../model/MUTATIONS) (AckedGiven),
and the parity of new data by [`sync-mark-drops-the-parity-of-new-data`](../../model/MUTATIONS) (AckedGiven). In the driver:
`src/cache.c`: `cache_discard_parity`. Tests of the driver: [`test_fresh.py`](../../tests/test_fresh.py):
`test_a_lost_write_beside_a_discard_of_another_member`, `test_a_lost_deferred_write_beside_a_discard_of_another_member`.

### The pin marks until the last flush

```tla
Ready(c) == c \notin ram.since \cup ram.zero /\ (c \in ram.bit \/ ~ram.clears) /\ ~SettleDue(c)
\* ...
                             !.since = IF sent THEN @ ELSE Holds, !.unsure = IF sent THEN @ ELSE {},
                             !.zero = IF sent THEN @ ELSE {}, !.psince = sent /\ @, !.relog = clear, !.log = @ /\ ~Clearable]
```

A sync takes the pin marks off only once its last flush succeeds ([D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)): refused, the zeroed entries
of its last batch may not be on the device, so the chunks stay written since the last flush, fresh, and the next sync writes
the batch again; a chunk whose entries wait to be zeroed takes the barrier too, so that they are not zeroed over a write back
after the discard. Broken by [`sync-zeroed-without-a-barrier`](../../model/MUTATIONS) (CrcKept), and in the slice by
[`slice-zeroed-without-a-barrier`](../../model/MUTATIONS) (Available). Since [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) the last batch holds only the entries of the chunks discarded and the clear of the log: the marks kept to the
last flush guard nothing more in the models, no configuration of the slice, the copies, the sync or the change of the table
finds them taken off before it, and their mutations were dropped. In the driver: `src/metadata_trail.c`:
`metadata_write_trails`, `metadata_unpin_synced`, `metadata_zero_leads`, `metadata_written_since_flush`; `src/sync.c`:
`cache_sync`. Tests of the driver: [`test_pin_marks.py`](../../tests/test_pin_marks.py).

### The publication of the bitmap before the ack

```tla
NewGen(r) == LET g == r.wtop + 1 IN IF g % 2 # r.wgood % 2 THEN g ELSE g + 1
\* ...
Publish(r) == [x \in Group(NewGen(r)) |-> TBlock(NewGen(r), PubBit(r), PubEg(r))]
\* ...
Mend(r) ==
    LET b == TBlock(r.w.gen, r.w.bit, r.tbl)
        same == {x \in Group(r.w.gen) : x \in r.wout \/ View(x) # b} IN
    [x \in same |-> b]
\* ...
Cancels(r) == (r.wout \cup r.wmarks) \ Group(r.w.gen)
```

The order of [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), in the models since 2026-12-21 and not in the driver: the bitmap of written chunks is published
before the flushes from above complete. The trailing copies went with it until [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) put both copies before the data; what goes
with it now is the table of the generations. The read backs of D54 do not reach the medium where the drive answers from its cache, and since
2026-12-22 the device of the models keeps a write it lost in its cache for reads: they guarded nothing, and their mutations
were dropped. In their place the bitmap of written chunks is published by
[D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups),
since 2026-12-22: six places a block in two groups of three, a sync writing the block with a new generation into the group that
does not hold the one last published whole (`Publish`), the same group again after a refusal (`NewGen`), then a flush, then the
ack; a resume takes the largest generation read, writes it over the places of its group that do not read as it and cancels the
places of the other group that did not read (`Mend`), then a flush and one place read back, before it serves. In the slice it keeps NoSilent with one
lost write, a copy torn or unread, or a refused flush, and any two crashes, and with two copies unread at one resume. Broken by
[`table-not-published`](../../model/MUTATIONS) (NoSilent),
[`publish-in-place`](../../model/MUTATIONS) (WrittenSound), [`resume-takes-any-copy`](../../model/MUTATIONS) (CopiesSound),
[`resume-without-the-fix`](../../model/MUTATIONS) (NoSilent), [`mend-not-flushed`](../../model/MUTATIONS) (WrittenSound); in the
model of the bitmaps by [`refused-into-the-other-group`](../../model/MUTATIONS) (NoSilent),
[`mend-leaves-unread`](../../model/MUTATIONS) (Newest) and [`no-cancel`](../../model/MUTATIONS) (Newest). A cancel is two writes with FUA in turn since
[D58](DECISIONS.md#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end), 2026-12-22: each place of the other group
that did not read, or shows the mark T, gets T, then End, each waited for (`Cancels`), so a copy unread and one write of its
cancel lost leave no larger generation (`BitmapsWrittenUnreadLost.cfg`, a known fault until then). Broken by
[`cancel-without-the-end`](../../model/MUTATIONS) (Newest) and [`cancel-mark-not-redone`](../../model/MUTATIONS) (Newest).

### Every pair before any data

Since [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), 2026-12-24, in the models and not in the driver, for a stripe at rest, with one parity or two (`Rows`), each with its entry:

```tla
AtRest == ~ram.marked /\ ram.since = {} /\ ram.defer = None /\ ram.pent = None /\ ~ram.psince /\ \A i \in Rows : ParityGood(i)
```

In a stripe marked the parities on the device may be of the data before the crash, and with a member deferred they encode its old data, so new ones computed from them would be of nothing: [`sync-marked-taken-for-at-rest`](../../model/MUTATIONS) (ParityOfData) and [`sync-deferred-taken-for-at-rest`](../../model/MUTATIONS) (ParityOfData), see below. What is written to a stripe at rest, one member or more, first writes among them, goes in one step of the model (`WriteBatch`): the pairs of the members and of the parities, a flush, one copy of each block read back, then the data; the parities wait in RAM as those of any write back do, their entries ahead of them. So the CRC of a member is on the device before
its data, and OutAfterData and CrcKept, above, hold after any crash, with two parities as with one. [`sync-pairs-not-read-back`](../../model/MUTATIONS) (OutAfterData) leaves the read back out: the drive had lost its cache before the flush (121). At the level `strict` the first flush of a sync has the data and the parities read back too (point 2 of [D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack)), [`sync-strict-does-not-read-the-data-back`](../../model/MUTATIONS) (PublishedGiven). [`sync-cuts-a-write-back`](../../model/MUTATIONS) (OutAfterData) lets a sync in between the pairs and the data: it publishes their generation, and the CRC of the data
that is there goes out of force.

```tla
ParityKept == ram.pc = "down" => \A i \in Rows : ~dev.PB[i] \/ dev.par[i] \in InForce(dev.F[i], dev.XF[i])
```

ParityKept: with no fault, no crash leaves a parity with no CRC in force that accepts it, the first or, asked since the evening of 2026-12-24, a later one. RAM notes the CRC before that it wrote, as the block may be written again for another stripe before a flush covers the parity, [`sync-crc-before-of-a-parity-not-noted`](../../model/MUTATIONS) (ParityKept), and that generation waits while a parity entry of the stripe does, [`sync-parity-published-while-its-entry-waits`](../../model/MUTATIONS) (ParityKept). In a stripe not at rest its pair goes before it with FUA: [`sync-parity-pair-without-fua`](../../model/MUTATIONS) (ParityKept). A pair of a parity written over one that no flush has covered breaks it, [`sync-second-write-back-over-loose-parities`](../../model/MUTATIONS) (ParityKept), as a crash may drop the parity its CRC before is of; a block the drive let go for another stripe is read back before it counts as durable, [`sync-block-of-another-stripe-not-read-back`](../../model/MUTATIONS) (ParityKept); and so does a generation published while the parities are in RAM only,
[`sync-parities-in-ram-keep-one-crc`](../../model/MUTATIONS) (ParityKept). [`sync-batch-generation-published-early`](../../model/MUTATIONS) (PublishedGiven, and AckedGivenBut91 a crash later) is the same with a write of a member lost, which the parities on the device then no longer give. Where another member is written before the parities are, their entries go again, with the CRC of the parity on the device as the one before, not that of one never written, as that parity is read first (`There`, below).
A sync amid a pass leaves the generation of a member whose parity is in RAM only as it was too (`Holds`, 103): [`sync-member-published-while-its-parity-waits`](../../model/MUTATIONS) (GivenBut91), with its write lost; and that of every member written since the last sync while a parity entry of the stripe waits, also of one whose own parity is written, as the parity on the device is of the stripe no more (154): [`sync-member-published-while-another-parity-waits`](../../model/MUTATIONS) (GivenBut91). The bit of a first write waits with it, [`sync-first-write-published-while-a-parity-waits`](../../model/MUTATIONS) (GivenBut91), and a rebuild then tries a member discarded by its data below too, not as zeros alone (D67): [`sync-discarded-member-taken-for-zeros`](../../model/MUTATIONS) (GivenBut91).

```tla
MembersBelow ==
    Rests => \A c \in ram.bit \ ram.since : ram.L[c] = ram.T[c] /\ ram.L[c] # Empty /\ vol.E[c] = None => CrcsOf(c) \subseteq {ram.L[c]}
ParitiesBelow ==
    Rests /\ ~ram.psince /\ ~ram.ahead /\ ram.pent = None => \A i \in Rows :
        ram.pbit[i] /\ ram.fg[i] = ram.ft[i] /\ ram.parity[i] = ram.before[i] /\ ram.parity[i] \notin {None, Empty} /\ vol.F[i] = None /\ vol.XF[i] = None =>
            InForce(dev.F[i], dev.XF[i]) \subseteq {ram.parity[i]}
```

MembersBelow and ParitiesBelow: what RAM holds for settled is so on the device. Where it has one CRC of a member, or of a parity, and owes no write, no other is in force there, so no later table and no crash brings back data, or a parity, that RAM has let go of (150, 152). A write refused may have reached the medium all the same: [`sync-refused-in-a-batch-taken-for-fresh`](../../model/MUTATIONS) (MembersBelow).

```tla
PublishedGiven ==
    ram.pc = "flush2" /\ ~ram.shut =>
        \A c \in Chunks : dev.W[c] /\ PubW[c] /\ ImageGives(c, dev.W, dev.X, dev.XF, dev.PB) =>
            \A f \in {dev.XF, ram.fq}, b \in {dev.PB, ram.pq} : ImageGives(c, PubW, PubX, f, b)
```

PublishedGiven: a publication takes nothing away. A member that what is durable gives before it, by its data or by the parities, as many members as unknowns as there are parities good, is given after it too, whichever of the blocks published a crash keeps (`ImageGives`). So a CRC goes out of force only once the data it is of is needed no more: 103 and 154 as one question, which needs no crash to break: [`sync-publication-takes-a-member-away`](../../model/MUTATIONS) (PublishedGiven). It sees too what no other question does, a chunk whose old data only a parity entry in RAM can give, while its new data waits in the cache: such an entry is written before a write back goes over the damaged data (162), [`sync-old-data-bad-drops-the-parity-in-ram`](../../model/MUTATIONS) (PublishedGiven).
Every configuration of the sync and of the change of the table asks it since 2026-12-24 where no flush lies, at the level `strict` also where one does. Not asked where a limit lies: a deferred member whose write is lost or whose data is damaged ([D39](DECISIONS.md#d39-deferred-parity), point 4), and kept entries let go after refused flushes ([D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them)).

```tla
StuckForCause == Idle /\ ~ram.shut /\ ram.stuck => \E c \in ram.bit : Member(c) = None \/ SettleDue(c) \/ c \in ram.unsure
```

StuckForCause: a stripe is given up, its bit left in the log for good, only while a member of it cannot be had, by its data nor by a rebuild, or is not settled yet (159, point 7 of [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log)). Broken by [`sync-given-up-not-tried-after-the-redo`](../../model/MUTATIONS) (StuckForCause), [`sync-given-up-not-tried-after-the-parity`](../../model/MUTATIONS) (StuckForCause), [`sync-given-up-not-tried-once-marked-again`](../../model/MUTATIONS) (StuckForCause), [`sync-given-up-with-a-member-deferred`](../../model/MUTATIONS) (StuckForCause),
[`sync-catch-up-gives-the-stripe-up`](../../model/MUTATIONS) (StuckForCause) and [`sync-refused-pairs-taken-for-written`](../../model/MUTATIONS) (StuckForCause); in the change of the table by [`table-resume-leaves-a-stripe-given-up`](../../model/MUTATIONS) (TStuckForCause).

```tla
Quiet ==
    /\ Idle /\ Dirty \subseteq ram.failed /\ ram.pent = None /\ ram.defer = None /\ ram.since = {} /\ ram.zero = {} /\ ~ram.redo
    /\ ram.marked => ram.stuck
    /\ ram.log => ram.marked \/ Dirty # {}
```

```tla
ComesToRest == []<>(~Up \/ ram.shut \/ Quiet)
```

ComesToRest, in `model/SyncLive.tla`: once nothing more comes from above, all is written back, no parity waits, nothing is held back and the bit of the stripe is clear, with one fault of each kind and a crash too. A rule that makes a write back wait, a sync hold a generation back or a bit stay breaks no invariant if it waits for ever, so no other question sees it. The driver must see to it that the worker leaves none of its steps undone for ever, and that another stripe of a block of entries of parities does
not hold it back at every sync. Broken by [`sync-published-generation-forgotten`](../../model/MUTATIONS) (temporal) and [`sync-damaged-parity-stops-a-whole-one`](../../model/MUTATIONS) (temporal). `SuspendEnds`, in `model/TableLive.tla`, asks the same of a suspend, also with requests refused: [`suspend-waits-for-a-catch-up-for-ever`](../../model/MUTATIONS) (temporal). AckedGivenBut91: AckedGiven but for what is left of 91.

```tla
NoFalseError ==
    n.failures = 0 /\ n.lies = 0 /\ n.losses = 0 /\ n.damage = 0 =>
        /\ ~ram.erred /\ ~ram.broken /\ ~ram.missed /\ ~ram.redo /\ ~ram.again /\ ~ram.stuck /\ ~ram.shut
        /\ ram.failed = {} /\ ram.unsure = {}
```

```tla
AtPeace == ram.pc = "idle" /\ ~ram.shut /\ vol = NoVol /\ n.cached.par = Each(None) /\ n.cached.data = All(None)
KnownParity == AtPeace => \A i \in Rows : ram.pbit[i] /\ ParityGood(i) /\ dev.PB[i] => dev.par[i] \in InForce(dev.F[i], dev.XF[i])
KnownMember == AtPeace => \A c \in ram.bit : Passes(c) /\ dev.W[c] => dev.data[c] \in InForce(dev.E[c], dev.X[c])
```

KnownParity and KnownMember, in `model/SyncKnown.tla` over this model, since 2026-12-25: what RAM takes for good is good by what is durable, at rest, with nothing in the cache of the drive and no lost write still given by it. Else a chunk or a parity is given now and lost with the next crash, and no question of the table that runs sees it: so a control of 138 had passed whole (`SyncTrust*.cfg`; every configuration of the sync once, for 40 s each, none broken).
Broken by [`sync-ram-trusts-a-parity-with-no-crc`](../../model/MUTATIONS) (KnownParity) and [`sync-ram-keeps-the-crc-before`](../../model/MUTATIONS) (KnownMember).

NoFalseError, in `model/SyncLive.tla` too: with no fault nothing is noted as failed, through crashes and restarts too, so no flush from above ends with an error, after which a file system goes read only, and no stripe is given up. An error breaks no promise, so no other question sees a needless one. The publication read back is compared with what was published, not with what RAM has now, where the bit of a first write is held back (103): [`sync-publication-compared-with-the-bits-in-ram`](../../model/MUTATIONS) (NoFalseError).

```tla
GivenOrKept ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) => ram.kept[c] # None \/ Passes(c) \/ Rebuilds(c)
```

AckedGiven and AckedGivenBut91 ask only of a member with one value the contract allows, and one whose rewrite a crash has cut has two, the old and the new: a loss there they do not see (135). So `model/SyncGiven.tla`, over the model of the sync,
asks it of every member, since 2026-12-24: GivenOrKept, the old value or the new is given, by a kept entry too, after a refused write or flush; GivenBut91, the same but for 91, after a write of the data lost.

```tla
ParityOfData == \A i \in Rows : ram.parity[i] \notin {None, Empty} => \A c \in Chunks : ram.parity[i][c] # Garbage
```

ParityOfData: RAM never has the CRC of a parity computed from a wrong one, which is why the parities are read and verified before their pairs go. Broken by [`sync-batch-over-unread-parity`](../../model/MUTATIONS) (ParityOfData). And `ParityRight`: in a stripe that waits for nothing it is the parity of the data RAM has the CRCs of.
Every configuration of the sync and of the change of the table that is no known fault asks both, since 2026-12-24. Once a flush has covered a parity RAM has its new CRC alone, also while the generation of its block is held back (150): [`sync-held-parity-by-the-crc-before`](../../model/MUTATIONS) (ParityRight), and the same table resumed does not read it again, [`table-held-parity-read-again`](../../model/MUTATIONS) (ParityOfData).

```tla
There(i) == IF Par(i) \in ParityCrcs(i) THEN Par(i) ELSE ram.parity[i]
NewF(i) == P(NewPar(i), There(i), ram.fg[i] + 1)
```

The CRC before in the pair of a parity is that of the parity on the device. After a crash, a restart of the host or a refused write RAM has two CRCs of it, and the newer may be of one that never came there, so the parity is read first, by a resync too (151): [`sync-pair-over-a-parity-that-never-came`](../../model/MUTATIONS) (ParityKept).

What follows is of every order, that of D61 too. A crash may keep the parities of a write back and drop its data, or the other way round. So a rebuild in a stripe marked tries every other member as an unknown, as far as there are parities: one that passes its CRC, [`sync-member-written-taken-for-known`](../../model/MUTATIONS) (AckedGivenBut91), and one whose bit is clear,
as its first write may be in the parities (144), [`sync-clear-bit-taken-for-known`](../../model/MUTATIONS) (GivenBut91). And a stripe operation writes a member it has rebuilt in place first (`Mends`): [`sync-member-not-mended-first`](../../model/MUTATIONS) (ClearAfterParity).

The entries of the parities of 56 stripes lie in one block with one generation, and it is written for another stripe at any time (`Shared`, `NeighborF`):

```tla
BothInForce(i) == ~ram.psince /\ ram.parity[i] # ram.before[i] /\ (ram.ahead \/ ram.marked \/ ram.pent # None)
```

While this holds, the CRC before of the parity stays in force, by the mark of [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) in the format: after a crash it may be the one that accepts the parity on the device, and that parity all that gives a member whose write the drive has lost (138). Broken by
[`sync-stripe-waiting-keeps-one-crc`](../../model/MUTATIONS) (ParityKept). While a parity of another stripe is in RAM only a sync leaves the generation of the block as it was (`ram.fq`), and the bit of this stripe in the log (`Clearable`, 98): with nothing else to publish that sync has no second flush, and where the first one lied the new parity is in the cache of the drive alone, [`sync-log-cleared-while-the-generation-waits`](../../model/MUTATIONS) (ClearAfterParity).
The block written for another stripe with no FUA is read back before its generation is published, [`sync-parity-block-not-read-back`](../../model/MUTATIONS) (ParityKept), and goes again after a refused flush, [`sync-parity-block-not-written-again`](../../model/MUTATIONS) (ParityKept): the drive may have lost it, and the entries of all 56 parities would be stale (121, 112). The bits of the parity slots do not wait (143):

```tla
             pq == IF ram.again \/ ram.half THEN ram.pq ELSE ram.pbit IN
```

Held back, they would be clear on the device after an ack, and the next table would take the parities for zeros: [`sync-parity-bits-held-back`](../../model/MUTATIONS) (AckedGivenBut91).
A change goes on every parity whose old value is good, each with its pair, and only then is the stripe marked for one that is bad (163, point 6 of [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log)): a write gone astray onto a parity takes two places, and the other parity gives the member as long as it follows the stripe, [`sync-bad-parity-drops-the-change-of-a-good-one`](../../model/MUTATIONS) (GivenBut91).

At the level `strict` it takes two flushes that lie to leave the pairs in the cache, the parity of any write back but a deferred one waits for a flush after its data, [`sync-split-parity-does-not-wait`](../../model/MUTATIONS) (OutAfterData), and the publication goes in two halves, [`sync-split-publication-in-one`](../../model/MUTATIONS) (CrcKept).

## The change of the table

`model/Table.tla` ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)) is the model of the change of
the table: the steps of `model/Sync.tla` as they are, and a suspend, also one whose sync fails, then the same table resumed,
a reload, also as a table read only, which takes over all that the old table failed to write
([D27](DECISIONS.md#d27-a-reload-takes-the-bitmap-the-old-table-failed-to-write), [D65](DECISIONS.md#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write)), or a removal and a table created later.
It keeps the invariants of [the order of the sync](#the-order-of-the-sync) through all of them. Broken by
[`table-bitmap-not-taken-over`](../../model/MUTATIONS) (NoSilent), [`table-bitmap-not-written`](../../model/MUTATIONS) (FlushKept)
and [`table-log-not-read`](../../model/MUTATIONS) (ClearAfterParity). Given holds of a live
table only, as a suspended one has no CRC in RAM: `TGiven`; where a refused flush may drop what was written back, a read takes the kept entry: `TServed`.

```tla
TServed ==
    table = "live" /\ Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) => ram.kept[c] # None \/ Passes(c) \/ Rebuilds(c)
```

A table flushes the device at its resume before it reads anything, or, with that flush refused, is shut until the next resume
([D50](DECISIONS.md#d50-a-table-flushes-the-lower-device-before-it-reads-anything)). In the driver: `src/sync.c`: `cache_open`;
`src/dm-dcorr.c`: `dcorr_preresume`. Tests of the driver: [`test_resume.py`](../../tests/test_resume.py).

```tla
Opens(r) ==
    \/ ram' = [r EXCEPT !.shut = FALSE, !.own = TRUE] /\ FlushOk("open")
    \/ ram.shut /\ ram' = [r EXCEPT !.shut = TRUE] /\ UNCHANGED <<dev, vol, n>>
```

```tla
Owes == ram.dirty \/ Dirty # {} \/ Kept \/ ram.since # {} \/ ram.zero # {} \/ ram.psince
```

```tla
Crcs(read) == [c \in Chunks |-> IF ~Gone(c) THEN read[c] ELSE IF ram.kept[c] # None THEN ram.kept[c] ELSE Empty]
```

```tla
TakesOver(r) ==
    [r EXCEPT !.L = Crcs(@), !.T = Crcs(@), !.loose = ram.loose, !.pbit = ram.pbit,
              !.since = ram.since, !.unsure = ram.unsure, !.zero = ram.zero, !.psince = ram.psince,
              !.parity = IF ram.psince THEN ram.parity ELSE @, !.before = IF ram.psince THEN ram.before ELSE @,
              !.fg = [i \in Rows |-> Max(ram.fg[i], @[i])], !.fp = IF ram.psince THEN ram.fp ELSE @,
              !.first = ram.first \cap r.bit,
              !.ep = [c \in Chunks |-> Max(ram.ep[c], @[c])], !.eg = [c \in Chunks |-> Max(ram.eg[c], @[c])],
              !.cache = ram.cache, !.failed = ram.failed, !.kept = ram.kept, !.pkept = ram.pkept, !.redo = ram.redo,
              !.own = @ \/ Owes]
NextTable == TakesOver(IF ram.dirty THEN [Opened EXCEPT !.bit = ram.bit, !.dirty = TRUE, !.clears = TRUE] ELSE Opened)
```

What the old table owes, `Owes`, is what a suspend that failed left only in its RAM. A reload takes over all of it
([D65](DECISIONS.md#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write)), so its step leaves the history of the contract as it was: from above a
reload is no other than the same table resumed. The pin marks a suspend whose sync failed keeps, though it drops the CRCs ([D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)): a
member written back since the last flush stays fresh, and the next sync publishes its generation. The entries that failed to write back, still failed: a read gets their data, and the
next flush from above or suspend tries them again. The kept entries, with `redo`, by which the next sync writes them again before its first flush. The next table holds it all as its own,
also if its resume is refused. The entry of a member that went with no FUA and was not read back since, first written back in a stripe not at rest or zeroed, was dropped by the refused flush where it is below its generation: its CRC comes from the data kept
(`Crcs`, 106).
The parity in RAM is not handed over, as the log marks the stripe; the bits of the parity slots are, with the bitmap (143). Broken by [`table-failed-not-handed-over`](../../model/MUTATIONS) (NoSilent, finding 75),
[`table-kept-not-handed-over`](../../model/MUTATIONS) (TServed), [`table-refusal-not-handed-over`](../../model/MUTATIONS) (OutAfterData) and
[`table-crc-not-of-the-kept-entry`](../../model/MUTATIONS) (CrcKept).

```tla
ReloadReadOnly ==
    /\ table = "suspended" /\ "readonly" \in Changes
    /\ ram' = [NextTable EXCEPT !.shut = TRUE, !.own = TRUE] /\ FlushOk("open")
    /\ table' = "live"
    /\ UNCHANGED <<hist, changes>>
FlushPassed ==
    /\ Idle /\ ram.shut /\ ~NoFlush
    /\ IF ram.own /\ ~Owes THEN FlushOk("open") ELSE UNCHANGED <<dev, vol, n>>
    /\ hist' = [c \in Chunks |-> Completed(hist[c], ram.own /\ ~Owes)]
    /\ UNCHANGED ram
```

A table read only takes the same, and as one shut writes nothing ([D53](DECISIONS.md#d53-a-table-read-only-writes-nothing-to-the-lower-device)); the next table takes it from there. A flush from
above fails while it owes anything, and else goes to the device as it is. Broken by [`table-read-only-takes-nothing`](../../model/MUTATIONS) (NoSilent) and
[`table-read-only-passes-every-flush`](../../model/MUTATIONS) (FlushKept); a table that writes nothing and forgets at its suspend what it took over, by
[`table-shut-forgets-what-it-took`](../../model/MUTATIONS) (NoSilent).

A removal loses all of it, which the kernel log tells and the model counts as lost, a limit: without that count
[`table-removal-keeps-the-history`](../../model/MUTATIONS) breaks NoSilent.

The pin marks are broken by [`table-suspend-forgets-the-pin-marks`](../../model/MUTATIONS) (PublishedGiven, and NoSilent a crash later), [`table-suspend-forgets-the-written-back`](../../model/MUTATIONS) (NoSilent),
[`table-suspend-forgets-the-failed`](../../model/MUTATIONS) (OutAfterData, with three refusals) and [`table-pin-marks-not-handed-over`](../../model/MUTATIONS) (NoSilent); in the model of the copies by
[`copies-pin-marks-not-handed-over`](../../model/MUTATIONS) and [`copies-pin-marks-not-held`](../../model/MUTATIONS) (CopiesSound). The mark of the parity and those of the entries to zero have no positive
control, see D52. In the driver: `src/cache.c`: `cache_suspend`; `src/metadata_trail.c`: `metadata_keep_marks`,
`metadata_take_kept_locked`, `metadata_load_kept`, `metadata_take_marks_over`; `src/dm-dcorr.c`: `dcorr_take_bitmap`,
`dcorr_preresume`, `dcorr_dtr`. Tests of the driver: [`test_pin_marks.py`](../../tests/test_pin_marks.py).

No mutation shows that the barrier of D27 is needed, a first write back of a chunk with its bit clear waiting for a sync after a
bitmap was taken over: it is there for the entries of a discard to be zeroed first, and the new table does not zero them.

```tla
Clean == table = "suspended" /\ n.failures = 0 =>
    /\ ~Owes /\ ram.pent = None /\ ram.defer = None
    /\ dev.W = [c \in Chunks |-> c \in ram.bit] /\ (dev.G => ram.stuck)
    /\ n.crashes = 0 /\ n.restarts = 0 => \A c \in ram.bit : Cardinality(CrcsOf(c)) = 1
```

Clean: after a suspend with nothing refused, all the next table needs is durable on the device, it has nothing to take over, and no member is left
deferred, as a suspend catches every stripe up. Broken by [`table-suspend-without-a-sync`](../../model/MUTATIONS) (Clean) and
[`sync-suspend-without-the-catch-up`](../../model/MUTATIONS) (Clean) and [`suspend-leaves-a-stripe-uncaught`](../../model/MUTATIONS) (Clean).
