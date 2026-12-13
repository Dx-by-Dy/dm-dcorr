# The protocol

The rules of the protocol of parity and of the log ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log)),
each as the TLA+ model `model/Parity.tla` states it and as the driver carries it out; the invariants of the model
they keep; and the counter-diagrams, each the story of a rule broken, up to the damage. The terms are in the
[glossary](ARCHITECTURE.md#glossary). `tools/check-docs.py` checks that each excerpt of the model is found in it word
for word, that each mutation named is in `model/MUTATIONS` with the invariant named, and that each function named
exists in its file.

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
```

```tla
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

## Invariants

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
