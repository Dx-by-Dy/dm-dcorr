# The protocol

The rules of the protocol of parity and of the log ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log)),
each as the TLA+ model `model/Parity.tla` states it and as the driver carries it out; the invariants of the model
they keep; and the counter-diagrams, each the story of a rule broken, up to the damage. The terms are in the
[glossary](ARCHITECTURE.md#glossary). `tools/check-docs.py` checks that each excerpt of the model is found in it word
for word, a line `\* ...` skipping the lines between two runs; that each mutation named is in `model/MUTATIONS` with
the invariant named; and that each function named exists in its file.

The stories here use one example, as [the configuration `M1.cfg`](../../model/M1.cfg) of the model does: a stripe S
of 2 + 1, its data members A and B and its parity P.

## Rules

### The bit before the write

Before the first write back to a stripe whose bit is clear in the log of dirty stripes, of data or of parity, the
worker sets the bit in RAM, writes its block of the log with FUA and waits for it
([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), point 1). Reads may come first: the old data of a
read-modify-write is read before the bit is on the device, the write only after it.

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

- **Keeps:** [LogCovers](#logcovers).
- **Broken by:** [`writeback-before-log`](../../model/MUTATIONS) (LogCovers), see [the counter-diagram](#the-write-back-before-the-log).
- **Tests of the driver** that a change of the driver breaking it failed ([Do the tests catch
  bugs?](TESTS.md#do-the-tests-catch-bugs)): [`test_log.py`](../../tests/test_log.py):
  `test_a_write_back_waits_for_the_bit_of_its_stripe_on_the_device`,
  `test_a_stripe_written_back_stays_dirty_in_the_log_until_a_flush`,
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`,
  `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram`; [`test_crash.py`](../../tests/test_crash.py):
  `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
  `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`.
- **In the driver:** `src/writeback.c`: `cache_write_back_chunks`, which calls `src/stripe_log.c`: `stripe_log_set`.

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

- **Keeps:** what LogCovers leaves to the log: a stripe whose bit is set may have a parity behind its data, and is
  recomputed before its parity is used as such.
- **Broken by:** no mutation of the model yet. LogCovers is checked at the crash, before the resume, so it cannot
  see this rule; the mutations of the driver did, below.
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

- **Keeps:** [NoBadInParity](#nobadinparity), [NoGarbage](#nogarbage).
- **Broken by:** no mutation of the model yet.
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

## Invariants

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
  [`failure-without-resync`](../../model/MUTATIONS) (NoGarbage).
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

- **Kept by:** [Only verified old data](#only-verified-old-data), [The old parity verified](#the-old-parity-verified).
- **Broken by:** no mutation of the model on its own: those that let damaged data into the parity break NoGarbage or
  OpDataRight first.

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
  [`resync-empty-written`](../../model/MUTATIONS) (AtRestConsistent).
- **Tests of the driver:** those of [`test_parity.py`](../../tests/test_parity.py) and
  [`test_log.py`](../../tests/test_log.py) that compare the parity with the data on the device after a flush.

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

- **Broken by:** [`two-log-writes`](../../model/MUTATIONS) (LogKnownDurable).

## Counter-diagrams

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
