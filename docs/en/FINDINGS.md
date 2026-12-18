# Findings

The errors found in the protocol, in its model, in the driver and in what checks them: what each did or would have
done, what found it, and whether another way of checking would have. The terms are in the
[glossary](ARCHITECTURE.md#glossary), the ways of checking in [TESTS.md](TESTS.md), [PROTOCOL.md](PROTOCOL.md) and
[DEPLOY.md](DEPLOY.md#checking-the-model).

The table that counts starts on 2026-12-03 with the model (`49ff948`): before it the ways cannot be compared, as the
model could find nothing. [Before the model](#before-the-model) keeps the errors from before, a part of them only.

## How it is kept

- A finding has one cause, and counts once, under the way that found it first. Differences found in one reading and
  closed by one change are one finding.
- It keeps its number for good; a new one goes at the end of the table, as it comes, also one fixed before the commit of
  its step.
- **Where** the error was: in the protocol, as designed; in the driver; in the model, where the driver was right; in
  the trace, the events the driver tells; in the tests, a gap; in the format.
- **The model** is in or out: whether what went wrong was within the bounds of the models that existed on that day, with
  the reason where not. A finding is not judged again as a new model widens them.
- **Another way** ends in (run) where a run showed it, in (reasoned) where it is our reasoning; **not known** where
  nobody tried; **no code yet** where the model had it before the driver was written, so no other way could.
- An error a new model is built to reproduce is its positive control, no finding of it.
- Left out: errors of a test alone that hid nothing of the driver, as a count expected wrongly or a race of its own;
  errors of the tools, as two of the model checkers (a simulation of TLC that hangs, tlx#190).

Gathered on 2026-12-15 from every commit message since `49ff948`, the plan of the work, the decisions, the tables of
[TESTS.md](TESTS.md#do-the-tests-catch-bugs), the answers of the reviews, and the records of the sessions searched by
word. An error fixed on the way and written nowhere is not here, so the counts are lower bounds.

## What found them

68 findings since 2026-12-03. The ways did not all exist at once: a way can be compared with another only over the
findings made since both did.

| Way | There since | Findings | In the model | Out of it | Numbers |
| --- | --- | --- | --- | --- | --- |
| A review by an outside model, given the documents and the model | 2026-12-12 | 13 | 6 | 7 | 34 to 41, 43, 63, 64, 66, 67 |
| Reading the driver beside the model | 2026-12-03 | 14 | 10 | 4 | 13, 14, 23 to 25, 29 to 31, 51 to 53, 55, 56, 62 |
| The trace of a test, checked against the model | 2026-12-06 | 7 | 4 | 0 | 15 to 18, 20, 22, 26 |
| A test of the driver, under the debug kernel with KASAN and lockdep | Before the model | 6 | 1 | 5 | 6 to 9, 12, 21 |
| The model checker on `model/Parity.tla`, whole or by simulation, with its own invariants | 2026-12-03 | 6 | 6 | 0 | 1 to 4, 11, 19 |
| The model of the copies of the metadata, `model/Copies.tla` | 2026-12-16 | 4 | 4 | 0 | 46 to 49 |
| A mutation of the driver that no test caught | Before the model | 6 | 5 | 1 | 10, 28, 32, 57 to 59 |
| Drawing the diagrams and the chain from requirement to test | 2026-12-13 | 2 | 1 | 1 | 42, 44 |
| The slice model of one chunk, `model/ChunkSlice.tla` | 2026-12-16 | 4 | 2 | 2 | 45, 60, 61, 68 |
| A mutation of a model that the model checker did not find | 2026-12-03 | 1 | 1 | 0 | 50 |
| The same tests on the smallest pools, where the ordinary ones pass | Before the model | 1 | 0 | 1 | 5 |
| The model checker on `model/Parity.tla` under the contract monitor, `model/ParityContract.tla` | 2026-12-16 | 0 | 0 | 0 | None |
| The model of the sync, `model/Sync.tla` | 2026-12-16 | 1 | 0 | 1 | 54 |
| The model of the bitmaps, `model/Bitmaps.tla` | 2026-12-16 | 1 | 0 | 1 | 65 |
| The model of the change of the table, `model/Table.tla` | 2026-12-16 | 0 | 0 | 0 | None |
| The trace of a test, checked against the model of the bitmaps, `model/BitmapsTrace.tla` | 2026-12-16 | 0 | 0 | 0 | None |
| The trace of a test, checked against the model of the copies of the metadata, `model/CopiesTrace.tla` | 2026-12-17 | 0 | 0 | 0 | None |
| Reading the driver or the protocol by itself | Before the model | 1 | 0 | 1 | 27 |
| Counting what a write costs below against the paper | 2026-12-12 | 1 | 0 | 1 | 33 |

40 are within the bounds of the models, 25 out of them; the other 3 are of the trace itself.

| Where the error was | Findings | Numbers |
| --- | --- | --- |
| The driver alone | 30 | 5 to 9, 12, 14, 20, 21, 23, 27, 29, 33, 38, 39, 44 to 49, 51, 52, 54, 56, 61, 62, 65 to 67 |
| The protocol | 13 | 1 to 4, 11, 19, 34 to 37, 53, 60, 68 |
| The model, the driver right | 11 | 13, 18, 22, 24, 26, 31, 41, 42, 50, 63, 64 |
| The tests, a gap | 6 | 10, 28, 32, 57 to 59 |
| The events of the trace | 3 | 15 to 17 |
| The protocol and the driver alike | 3 | 25, 30, 55 |
| The format | 2 | 40, 43 |

What the table does not show, so no share of it is the worth of a way:

- **The order of the work.** The model is checked before the code, so what it finds never reaches the tests: whether
  they would have found it is not known.
- **The effort.** The tests ran many times a day, the outside reviews came six times.
- **The same error before each way.** That takes an experiment: a set of broken drivers, chosen before it, each given to
  the tests, to the traces and, as a mutation, to the model. The broken drivers traced so far are positive controls of
  the traces, chosen to be refused: of one that sends a street before the bits of the log, 2 runs of 66 failed, and the
  traces of the 64 others were refused ([TESTS.md](TESTS.md#do-the-tests-catch-bugs)).

## Since the model

The dates are of 2026.

| Number | Day | Where | What it was, and what it did | Found by | The model | Another way | Closed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 12-03 | Protocol | A failed write of a clear left the bit of a stripe on the device for good: recomputed after every crash | The model checker | In | No code yet | `49ff948`, [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log) |
| 2 | 12-03 | Protocol | A sync cleared the bit of a stripe whose data was about to be written back: a worker that synced between the two never wrote it back | The model checker | In | No code yet; seen by the check of liveness alone (run) | `49ff948`, D37 |
| 3 | 12-03 | Protocol | After a failure a stripe held one parity entry of two, and a write back, which took them only all at once, waited for good | The model checker | In | No code yet; the whole checks of the smaller configurations passed, the simulation of 3 + 2 found it (run) | `49ff948`, D37 |
| 4 | 12-03 | Protocol | A read could end after its stripe operation was given up, which the draft did not foresee | The model checker | In | No code yet | `49ff948`, D37, point 5 |
| 5 | 12-03 | Driver | The thresholds that wake the worker counted the entries held back for parity: with m = 6 never reached, writes stood still | The smallest pools | Out: pools and time | The ordinary pools passed (run) | `b9afa8f`, before its commit |
| 6 | 12-03 | Driver | A batch cut short did not end at the border of a metadata block, so its streets went one after another; written twice, in two steps. Cost only | A test | Out: cost | Not known | `b9afa8f`, `c6ae1bb`, before their commits |
| 7 | 12-03 | Driver | New parity entries had no whole mask: their deltas were zeroed, and the parity slots held zeros | A test | Out: the bytes of a chunk | Not known | `c6ae1bb`, before its commit |
| 8 | 12-03 | Driver | `dirty` in the status left the parity entries out, so a wait for the write backs ended early | A test | Out: the status | Not known | `c6ae1bb`, before its commit |
| 9 | 12-03 | Driver | A suspend did not wait for the resync: metadata dropped under its jobs, or the pass with the resync cancelled | A test | Out: no suspend in it | The warnings of the kernel showed it, not a wrong result (run) | `c9a0aed`, before its commit |
| 10 | 12-05 | Tests | A block of the log invalid in both copies, made read only instead of written again, passed every test | A mutation | Out: the copies of a block | The tests passed (run), until one checked the message whole | `b91dace` |
| 11 | 12-05 | Protocol | A deferred member was read for its rewrite after a failure of another had dropped the parity of new data it goes into | The model checker | In | No code yet; the other configurations passed, `M2d.cfg` found it (run) | `b6182c4`, [D39](DECISIONS.md#d39-deferred-parity) |
| 12 | 12-05 | Driver | A catch-up that met a bad member left its stripe stuck but not marked: the next write back would go by read-modify-write over a parity behind its data | A test | In | The tests of the step before passed with it (run); the model had it right, but no trace was checked yet | `f7a0d41`; in the tree since `7dad707` |
| 13 | 12-06 | Model | The model forbade six things the driver does, rightly: reads before the bit of the log, a sync amid a stripe operation, the parity of one written with its data, the bits of an empty stripe cleared, a write back given up before its job, a failed write of the bitmap | Reading against the model | In | The tests passed, rightly (run) | `8f966b1`, D37, points 1, 5, 6, 8 |
| 14 | 12-06 | Driver | A stripe operation took in neighbours that could go by read-modify-write, and met their bad members: a stripe left stale that need not be | Reading against the model | In | The tests passed (run); a test written for it fails on the ordinary pools (run) | `39e6a58`, [D40](DECISIONS.md#d40-trace-validation-of-the-driver-against-the-model) |
| 15 | 12-06 | Trace | The driver told of the guard before the failed read of a deferred member that caused it | A trace | — | The tests passed, rightly (run) | `39e6a58`, before its commit |
| 16 | 12-06 | Trace | It told of the write back of a parity as it was sent, not as its entry was taken, after which new deltas wait | A trace | — | The tests passed, rightly (run) | `f752f14`, D40 |
| 17 | 12-06 | Trace | It told of a bit set in the log again though the bit was durable, as its block was dirty from another stripe | A trace | — | The tests passed, rightly (run) | `f752f14`, D40 |
| 18 | 12-06 | Model | The model let no sync run between the take of a parity entry and its write, as the driver does. Allowing it carelessly broke LogCovers (run) | A trace | In | The tests passed, rightly (run) | `f752f14`, D37, point 8 |
| 19 | 12-07 | Protocol | A stripe operation rebuilt a member without writing it in place: the next write back met it again and marked the stripe, without end | The model checker | In | No code yet; every invariant held, only liveness broke (run) | `c22cb8b`, [D42](DECISIONS.md#d42-the-rebuild-at-a-read) |
| 20 | 12-08 | Driver | After the parity of one column failed to write, that of the next was still written, in a stripe marked already. No wrong data known from it | A trace | In | Its test passed (run) | `863ba57`, D40 |
| 21 | 12-09 | Driver | A write in place went from the first sector rebuilt to the last, over one between them neither read nor checked | A test | Out: whole chunks only | Not known | `863ba57`, before its commit |
| 22 | 12-09 | Model | The model wanted a stripe stuck at the start of a write back without parity; the driver takes it while stuck and may send it just after | A trace | In | The tests passed, rightly; the ordinary pools never met it (run) | `58c02f6`, D40 |
| 23 | 12-09 | Driver | A discard did not set the bit of its stripe in the log: after a sync and a crash the parity still encoded the old data of a member that reads as zeros, and nothing recomputed it. The protection of the stripe lost, unseen | Reading against the model | In | The tests passed (run); the mutation `discard-before-log` breaks LogCovers (run); no trace had a discard yet | `77863db`, [D43](DECISIONS.md#d43-discard-and-write-zeroes-with-parity) |
| 24 | 12-10 | Model | For a discard the model gave up the parity of new data the driver still rebuilds from, and let no failed write of the log stop a stripe whose bit was durable | Reading against the model | In | The tests passed, rightly (run) | `70eabcb`, D43, [D44](DECISIONS.md#d44-the-rebuild-with-a-discarded-member) |
| 25 | 12-10 | Protocol, driver | A rebuild counted a discarded member as zeros while the parity still encoded its data: another member, damaged, was lost though all it takes to rebuild it was there. First seen for a deferred member; the user saw that it holds for any | Reading against the model | In | The tests, the model and the traces passed (run): the model did the same and no invariant asked for more; confirmed by a test of the log | `c2c267f`, `e9d0e92`, D44 |
| 26 | 12-10 | Model | The model kept a failed write of the log in mind after a later one had succeeded; the driver forgets it, rightly | A trace | In | The tests passed, rightly; the whole checks passed too (run) | `ac5134b` |
| 27 | 12-10 | Driver | A discard dropped the entries of its chunks and cleared their bits under two holds of the lock: a read between them got data older than the last write, until the discard ended | Reading | Out: no read from above | The tests and the traces passed, as such a read has no event (run); a test written for it failed in 13 runs of 13 (run) | `e51f78e` |
| 28 | 12-10 | Tests | Nothing tested that a discard has a stuck stripe tried again | A mutation | In | The tests passed on the mutant (run) | `e51f78e` |
| 29 | 12-11 | Driver | A rebuild solved with the first parities only: one behind its data that passed its own CRC failed the read, though another would have served | Reading against the model | In | The tests passed (run); the model tries every choice, so a trace that met it would be refused (reasoned) | `cf55390` |
| 30 | 12-11 | Protocol, driver | In a marked stripe both copies of the CRC had to accept a value, also where the leading one alone is sure: a member written back since the last sync failed, though determined | Reading against the model | In | The tests, the model and the traces passed (run): the model did the same | `e371e3f`, `71d20de`, D42, point 4 |
| 31 | 12-11 | Model | The model put the tombstone or zeros once for a whole sync; a crash between the writes of the metadata may leave some of each | Reading against the model | In | Not known | `2fac6e3`, D44 |
| 32 | 12-11 | Tests | A rebuild that checks a discarded member with a tombstone by its CRC, and so refuses it, passed on the ordinary pools | A mutation | In | The smallest pools caught it (run); a second discarded member in the test, both | `e9d0e92` |
| 33 | 12-13 | Driver | The worker took a column far ahead of the others: at 4 + 2 a write in a row cost 3.1 times its data, not the 1.55 of the paper. Cost only | Counting the cost | Out: cost | The model, the tests and the traces passed (run) | `f24f185`, [D47](DECISIONS.md#d47-what-a-mechanism-costs-is-tested-the-benchmark-only-measures) |
| 34 | 12-12 | Protocol | The CRC is linear: a wrong value of a rebuild passes for certain where it differs from the right one by a pattern whose CRC is zero | An outside review | Out: its CRC is ideal | The arithmetic checked by us (run) | Open: D44; another CRC is weighed in stage 2 |
| 35 | 12-12 | Protocol | A tombstone left from a resync before: the rebuild of another member takes data the parity no longer encodes, and fails | An outside review | In | The model passed (run): the limit is written in D44, its invariant asks for no more | Open: [Correction](TODO.md#correction) |
| 36 | 12-13 | Protocol | The flushes from above are completed before the trailing copies: a lost write and a crash there give data older than a flush, without an error, or have the resync write it over the new | An outside review | Out: no write is lost, one set of CRCs | Replayed in the model checker, with the model changed for it (run); not on the driver | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 37 | 12-13 | Protocol | Of a block of a bitmap with one valid copy, that one is taken though it may be the older: data flushed reads as zeros, data discarded as it was, or a stripe is not marked | An outside review | Out: one copy of each bitmap | Found in the slice model of the review (run); not on the driver | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 38 | 12-13 | Driver | A table that may not write marks no stripe of the log: after a crash a rebuild may take an old value | An outside review | Out: no such table | A doubt of the review, confirmed by reading (reasoned) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 39 | 12-13 | Driver | A discard leaves the entries of a chunk whose bit is clear: after a crash, with the bitmap lost in both copies, old data may read instead of zeros | An outside review | In | The model zeroes them, the driver does not, and no event tells, so the traces passed (run) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 40 | 12-13 | Format | The last group may be short, its members about 4 MiB apart, not 32: a burst over 8 MiB takes more than m of them | An outside review | Out: the layout | Not known | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 41 | 12-13 | Model | The model had no read from above, so it never checked the contract with the layer above | An outside review | In | Not a mutation: there was nothing to break (reasoned) | `model/ParityContract.tla` (2026-12-16), [D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them) |
| 42 | 12-13 | Model | No mutation breaks the resync at the first resume, the check of the old parity, NoBadInParity or DeferTracked alone: not shown that the model would see them broken | Drawing the documents | In | Not known | A mutation for each in `model/MUTATIONS` (2026-12-16); all were seen |
| 43 | 12-14 | Format | The distance asked between the two copies of the metadata lacked a factor m: for m = 2, half of what protects them as the stripe is protected | An outside review | Out: the layout | Not known | `0e66739`, D46, for stage 2 |
| 44 | 12-15 | Driver | Lockdep does not see that a wait for an entry under write back waits for the worker too. No deadlock known | Drawing the documents | Out: the locks | Its positive controls try other waits (reasoned) | Open: [Testing](TODO.md#testing) |
| 45 | 12-16 | Driver | The last flush of a sync fails: the trailing copies may not be on the device, but count as written, so the next write back of a chunk takes no barrier; a crash in it leaves data no copy of the CRC accepts, also data a flush acknowledged. A read error, no wrong data; E9 was the same for the first flush | The slice model, after a doubt while its sync was written from the code | In | Not `model/Parity.tla`, whose trailing copies are written at once (reasoned); no test fails that flush alone (reasoned) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 46 | 12-16 | Driver | A chunk is written back with only one copy of its CRC on the device, the other refused by the drive or unread: a crash in that write back leaves data no copy accepts, also data a flush acknowledged. A read error, no wrong data | The model of the copies | In | Not the slice, which has no refused write (reasoned); no test has a crash after a refused write (reasoned) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 47 | 12-16 | Driver | A refused write of a metadata block takes its copy in RAM out of use, though RAM holds its CRCs: a chunk only that copy accepts, as after a crash, fails its reads until the area is read again; with both copies refused all 64 chunks of the block do | The model of the copies | In | No test reads after a crash and a refused write of metadata (reasoned) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 48 | 12-16 | Driver | With both copies of a block failed, a settle takes the copies swapped and writes the wrong CRC into the trailing one: data a read had returned fails, or a newer write that never was acknowledged takes its place | The model of the copies | In | Not known | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 49 | 12-16 | Driver | A crash after the clear of a discard is durable and before its entries are zeroed leaves them for good, as nothing zeroes them after a resume: when the data of the next write back is lost, the data discarded reads again, after zeros were read | The model of the copies | In | The slice finds it too, once its configuration has a discard, a write and no flush from above (run) | Open: [Integrity and durability](TODO.md#integrity-and-durability); closed in the models by [D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only) on 2026-12-18 where the crash comes before the write back that is lost, the driver to follow |
| 50 | 12-16 | Model | After a lost first write of a chunk discarded, the slice let a read give the data discarded, not only the zeros it gave before | A mutation of the model of the copies not found | In | The slice passed (run) | The step that found it, in both models |
| 51 | 12-16 | Driver | The last flush of a sync fails and the drive drops the second copy of a block of the bitmap of written chunks: the block is not written again, the next change goes over the only good copy, and a crash that tears it has data a flush acknowledged read as zeros, without an error | Reading, while the model of the bitmaps was planned | Out: a failed flush drops nothing, a block is never torn | The model of the bitmaps reproduces it (run); no test fails that flush alone (reasoned) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 52 | 12-16 | Driver | A block of the log invalid in both copies starts its generation at 0: a copy unread only for a while comes back as the newer, and after a crash a stripe written to is not marked. Its protection lost, unseen | Reading, a doubt while the slice was written | In | The slice stops at 37, shorter, first (reasoned); the model of the bitmaps reproduces it, also with one copy unread and the other torn (run) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 53 | 12-16 | Protocol | A failed flush is taken to leave its writes in the cache of the drive, which may drop them and let the next flush succeed: data so lost is rebuilt unless its parity was still in RAM at a crash, a parity so lost leaves its stripe clean and unprotected | Reading, and the manuals of drives, while the model of the bitmaps was written | Out: a failed flush drops nothing | Not known | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 54 | 12-16 | Driver | A write back fails, and a write from above over its entry before the pass ends takes it off the count of failed ones: the flush from above is acknowledged with its data only in RAM, and a crash loses it | The model of the sync | Out: a flush completes only once everything is written back | No test writes to a failed chunk while a flush waits (reasoned) | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 55 | 12-16 | Protocol, driver | A stripe operation accepts a member written back since the last sync by its trailing copy too: when the drive lost that write, the parity is computed from the old data, over the only one with the new, and what a flush then acknowledges is lost, with no crash | Reading, while the model of the sync was planned | Out: no lost write beside another member | The model of the sync reproduces it (run); no test of lost writes has a discard or a resync before the sync (reasoned) | Closed in the models by [D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only) on 2026-12-18, the driver to follow: [Integrity and durability](TODO.md#integrity-and-durability) |
| 56 | 12-16 | Driver | The sync of a suspend fails and the same table is resumed: it has forgotten which chunks are not durable yet, and does not flush before its first settle, so the trailing copy takes the CRC of data still in the cache of the drive; after a crash no copy accepts the data below, acknowledged by a flush. A read error, no wrong data | Reading, as the model of the change of the table was planned | Out: no table resumed after a failed suspend | That model reproduces it (run); run in the VM on 2026-12-18, `EIO` after a loss of power | By D50 on 2026-12-18; `test_the_same_table_after_a_suspend_that_failed` |
| 57 | 12-16 | Tests | No test changed a block of a bitmap after its trailing copy was refused: a driver that then writes the leading copy first, over the only good one, passed every test | A mutation, traced as a positive control of the traces of the bitmaps | In | The traces passed too (run), as no test came there; with the test added it is the only one of 619 that fails, and its trace is refused (run) | `test_a_copy_that_failed_to_write_is_written_first_with_the_next_change`, in the step that found it |
| 58 | 12-17 | Tests | No test looked at the trailing copy after a write back that failed: a driver that puts the CRCs of the refused data there too, so that after a crash neither copy accepts the old data below, passed every test | A mutation, traced as a positive control of the traces of the copies of the metadata | In | The traces refuse it, 11 of 142 (run), at the same moment | `test_a_write_back_that_failed_leaves_the_trailing_copy`, in the step that found it |
| 59 | 12-17 | Tests | No test asked for the flush before the first settle of a table: a driver without it, which puts into the trailing copy the CRC of data that may be only in the cache of the drive, passed every test | A mutation, traced as a positive control of the traces of the copies of the metadata | In | The traces refuse it, 25 of 142 (run), at the same moment | `test_the_first_settle_of_a_table_flushes_first`, in the step that found it |
| 60 | 12-17 | Protocol | Finding 53 took data a refused flush dropped to be always found by its CRC. Until the next sync the trailing copy accepts the value before: the data dropped reads as the old in the ack window, after a flush covered the new, without an error; the parity dropped and the data then damaged, the old data is rebuilt, without an error | The slice, once its refused flush may drop a write | In: the model of the sync drops a write too, but no configuration asked it for `NoSilent` | No test drops a write at a refused flush (reasoned) | Closed in the models where there is no crash by [D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only) on 2026-12-18, the driver to follow; with a crash open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 61 | 12-17 | Driver | The first write back of a chunk by a table flushes before it only if the bit of the chunk is set. After a restart of the host, or a removal after a suspend that failed to sync, the clear of a discard may be only in the cache of the drive: the write back goes over the leading copy, a loss of power brings the old bit back, and no copy of the CRC accepts the data, also data a flush acknowledged. A read error, no wrong data | The slice, with a restart of the host in it, an idea of an outside review | Out: no restart of the host with the drive powered | Run in the VM: no flush before the leading copy, then `EIO`; the models of the copies, of the sync and of the change of the table find it too (run) | By D50 on 2026-12-18; `test_a_discard_in_the_cache_at_a_restart` |
| 62 | 12-17 | Driver | A table that may not write writes to the lower device: the trailing copy at a settle after a read, and the sectors rebuilt, in place | Reading, beside the slice, for an answer to an outside review | In: the slice had it as it should be, not as it is | Run in the VM: both writes seen; no test looks at the writes of such a table | Open: [Integrity and durability](TODO.md#integrity-and-durability) |
| 63 | 12-17 | Model | The parity was the vector of the members it encodes, and a rebuild took a value only where the others were what it encodes. The arithmetic gives a value all the same: a write of one member lost and another one damaged, both changed by the same difference, give the old data of the damaged one, without an error | An outside review | In | No mutation: the models passed (run) | The XOR in `model/Sync.tla`, in the step that found it; the fault of the driver it showed is closed in the models where there is no crash by [D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only) on 2026-12-18, the driver to follow: [Integrity and durability](TODO.md#integrity-and-durability) |
| 64 | 12-17 | Model | A sync in `model/Parity.tla` made the two copies of the CRC one for every chunk, the driver does so only for those written back or discarded since the last sync: after a crash the older value stays accepted until a settle, which the model did not show | An outside review | In | The traces passed (run), as no event tells | In the step that found it; `M1.cfg`, `M1d.cfg` and `R3.cfg` pass whole without it (run) |
| 65 | 12-17 | Driver | A table sets a bit of the log with no flush before it. After a restart of the host one copy of the block may be only in the cache of the drive: the write of the other, torn by a loss of power, leaves the old copy alone, and a stripe written to before the restart is not marked. Its protection lost, unseen; or both copies torn, and the whole block is recomputed | The model of the bitmaps, with a restart of the host in it | Out: no restart of the host with the drive powered | The slice does not tear a block (reasoned); no test has such a restart (reasoned) | By D50 on 2026-12-18; the flush at every resume, before the log is read: `test_a_resume_flushes_before_it_reads` |
| 66 | 12-17 | Driver | The sync of a suspend is refused and the drive drops the data with it: the suspend forgets which chunks were written back since the last flush, so no later sync writes their trailing copies. The old data passes by the trailing copy for good: the next table, or the same one resumed, acknowledges a flush and then reads the old data, without an error, with no crash | An outside review, by a run of its own on `model/Table.tla` | In: the model drops a write at a refused flush, but no configuration of the change of the table asked for it | The fix planned for 56 does not close it (run); no test drops a write at a refused flush (reasoned) | Open: [Integrity and durability](TODO.md#integrity-and-durability); `KnownForgotten.cfg` |
| 67 | 12-17 | Driver | The first flush of a table is refused and drops a copy the table has read already, the trailing copy of a CRC or a copy of the bitmap; the next one succeeds, and RAM keeps what was read: the write back goes on with no settle, and after a loss of power no copy of the CRC accepts the data, also data a flush acknowledged. A read error, no wrong data | An outside review, by a run of its own on a slice | Out: the first flush of a table never failed there | The fix planned for 61 and 65 does not close it (run); run in the VM on 2026-12-18, `EIO` after a loss of power | By D50 on 2026-12-18; `test_a_flush_refused_drops_what_the_table_read` |
| 68 | 12-17 | Protocol | D50 as first agreed: a table whose flush of the resume was refused reads, and reads the bitmaps again once a later flush succeeds. One refused in between may drop the clear of a discard the table has read: the chunk reads as zeros, then as its old data, without an error and with no loss of power | The slice, before any code | Out: no flush of a resume | No code yet | By the table shut until the next resume, in the step that found it |

## Before the model

A part only, not counted above: from the review of the sources of 2026-11-17, whole, and from the list of problems of
2026-11-09 and the history of git, the main ones. The tests of 2026-11-17 passed with everything that review found; a
test was written for each but E16, and failed before the fix.

| Number | What it was, and what it did | Found by | Closed |
| --- | --- | --- | --- |
| E1 | The parts of a request read after the last of them was queued, when they may have completed and been freed: freed memory read | KASAN, under a short load of `fio` | `75142a5` |
| E2 | The lock of a chunk taken by one work and released by another: lockdep turned off, and the device hung under load | Lockdep | `a328b4d` |
| E3 | A flush never reached the lower device: data acknowledged as durable was lost at a power cut | Reading, confirmed by a run | `8a6a143` |
| E4 | A chunk zeroed with its metadata passed its CRC, as did one copied elsewhere with it: wrong data read as good | Reading, confirmed by a run | `ea644a1`, [D19](DECISIONS.md#d19-the-seed-salt-logical-sector-data) |
| E5 | Data and its CRC written by two requests in no order: after a crash good data failed its CRC | Reading | `3e8d601`, [D10](DECISIONS.md#d10-the-two-copies-of-the-metadata-are-the-two-crcs) |
| E6 | A failed allocation lost the request: it never completed | Reading, confirmed by fault injection | `4a73a2f`, `b11ffbd` |
| E7 | Nothing bounded the requests in flight: 2475 MiB of memory under a load that took 1179 MiB below | Reading, confirmed by a measurement | `7384fc6` |
| E8 | Of two valid copies of a block of the bitmap the older stayed on the device: with the newer lost later, chunks written between the two read as zeros, without an error | Reading, the review of 2026-11-17 | `df18907` |
| E9 | After a failed flush the chunks written back before it were forgotten: the next write back took no barrier and could settle by data not durable | Reading, the review of 2026-11-17 | `3a08f98` |
| E10 | A chunk whose data matched only the leading copy after a restart was not settled until its next write back: the old data, put back by the drive, passed for ever | Reading, the review of 2026-11-17 | `4a75b10` |
| E11 | A metadata block that failed in one copy was filled from the other and written over it: the only CRC that matched a chunk was lost, and the chunk with it | Reading, the review of 2026-11-17 | `f4fb3bb` |
| E12 | With group 0 damaged, the image of a superblock stored as data won over the true copy: the device was refused | Reading, the review of 2026-11-17 | `d637eee`, [D24](DECISIONS.md#d24-the-probe-starts-from-the-largest-size-of-a-group) |
| E13 | Two devices over one lower device: each overwrote the bitmap of the other, and chunks read as zeros | Reading, the review of 2026-11-17 | `d637eee`, [D25](DECISIONS.md#d25-one-device-of-the-driver-per-format) |
| E14 | A chunk zeroed in a range then read only gave back its old data, without an error | Reading, the review of 2026-11-17 | `3434e9f`, [D26](DECISIONS.md#d26-a-discard-zeroes-the-metadata-of-its-written-chunks) |
| E15 | The rate limit of a message was shared by all devices: one that failed hid the first errors of another | Reading, the review of 2026-11-17 | `3e00a89` |
| E16 | A sync could write a block of the bitmap while the last completion was setting a bit in it: the bit missed, or a block whose CRC fails | Reading, the review of 2026-11-17 | `007c904` |
| E17 | After a suspend whose sync failed, the next table read the bitmap of the device: chunks written since read as zeros, discarded ones as their old data | Reading, the review of 2026-11-17 | `03922db`, [D27](DECISIONS.md#d27-a-reload-takes-the-bitmap-the-old-table-failed-to-write) |
| E18 | The bitmap was read in the constructor, while the table it replaced still wrote: the bits set meanwhile were missed, and their chunks read as zeros | `test_table_reload_under_load`, on 2026-11-16 | `765cc6b`, [D18](DECISIONS.md#d18-a-bitmap-of-written-chunks) |
| E19 | With one metadata area, the area left pinned after the last write back kept a read of another region waiting for ever. Only a build of such pools hangs | The smallest pools, their first run, on 2026-12-01 | `8afecc2`, a `static_assert` |
| E20 | The pages of a write could change between its CRC and its write: good data failed its CRC later | Reading, 2026-11-09 | `2b04bad`, the copy in the cache |
| E21 | The sector of metadata was written with a tail never cleared: memory of the kernel could reach the disk | Reading, 2026-11-09 | `b11ffbd` |
| E22 | A target that does not start at sector 0 used wrong sectors | Reading, confirmed by a test, 2026-11-09 | `4a73a2f` |
