# K10i, the findings of the protocol by kind

Step 1 of [the matrix of faults](K10i-fault-matrix.md#the-steps-proposed): the guess that the rules of the protocol are of three kinds, tried
on the 42 findings of the row "The protocol" of [FINDINGS.md](../../docs/en/FINDINGS.md#what-found-them). Done in the night of 2026-12-23,
from the texts, the decisions and the models; nothing was run. To be read by the user.

## What the words mean

Written before any finding was sorted. One meaning was widened midway, that of *shared*, see there.

**What is sorted** is not the story of the finding but the rule whose lack it showed. Take its history, the faults and the crashes as given,
and go through it again under the rules as the fix left them: the first step at which the driver does otherwise gives the kind. Where the
finding is open, the fix its text names is taken; where it names none, the rule the text says is missing.

**Kind**, by what the driver does otherwise at that step:

- *order*: it holds back a write, or an answer to the layer above, till something else is durable. A crash between the two would leave a
  wrong image of the drive, or the answer would have promised one.
- *duty*: it still has in RAM something the drive may lack, which it had let go before; so it writes it again, waits for it, or hands it to
  the next table.
- *choice*: the drive and RAM hold the same, and it takes another version, refuses what it took, or takes what it refused: at a read, a
  rebuild, a stripe operation or a resume. What is written only to be chosen by, a generation or a mark, belongs to the choice: its witness.
- *does not fit*: none of the three, with the reason.

**Form**, of an order only, "A durable before B", told by what B is:

- *intent*: B does a thing, A tells of it: the CRC of the data before the data, the bit of the log before a write to the stripe.
- *publication*: B tells that a thing is so, A makes it so: a bit set or cleared, the clear of the log, the table of generations, the ack, the
  value given to a read. This is wider than the term Publication of the [glossary](../../docs/en/ARCHITECTURE.md#glossary), which is one case
  of it.
- *replacement*: B takes a version away or out of force, A makes what takes its place whole: a CRC alone in force, a copy of a block written
  over the last good one, a parity written over when it was the last to give the data.

One write may do two of these. Then the form is that for whose sake the fix holds it back, by the examples of the plan.

**Invariant**, by what is met at the end of the history, under the rules of choice of that day:

- *claims*: the drive, or an answer given, stands for more than there is, and nobody is told: a read gives what the contract does not allow,
  or a stripe passes for clean though its parity is not that of its data.
- *none left*: nothing those rules accept gives a version the contract allows, so the read fails.
- *both*: it has histories of each.
- *neither*: no image and no answer is wrong; work, time or progress is lost.

**Shared**: the thing two parties both write or both rest on, so that the harm goes from one to the other: two mechanisms, or one acting for
two chunks, for two copies of one thing, or in two tables. Had each its own, the history would not be. A block, a flush, a stripe, a field in
RAM, or something else by its name; of two the first is the main one. *None*: one party and the faults of the drive are enough.

The meaning was widened at 96, after thirty rows: it had no "two copies of one thing", though 96, a flush under every copy of a publication, is
the example of the plan. The column was then gone through again from the first row; no row changed.

**?** after a word: not sure. The other reading is in the last column.

## The findings

| Finding | Kind | Form | Invariant | Shared | Closed by | Why |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | duty | | neither | none | D37, point 1: a block of the log whose write failed is written again by the next sync | RAM took the bit for clear and forgot that the write had failed, while the drive still had it set. The drive claimed less than there was, so only work was lost |
| 2 | does not fit | | neither | a stripe | D37, point 8: a sync leaves the bit of a stripe that has a dirty entry | The bit set for a write back and cleared by the sync, in turn, without end. Each is right by itself, and the image of the drive is right at every moment: a rule of progress |
| 3 | does not fit | | neither | a field in RAM | D37, point 2: the worker takes only the parity entries the stripe lacks | A write back waited for a state that could not come: a failure had dropped the parity entries of the stripe but for the one being written. A rule of progress |
| 4 | does not fit | | neither? | a field in RAM | D37, point 5: a read that ends after its operation was given up is dropped | A step under way outlived what it was for. The text does not tell what it would have done |
| 11 | does not fit | | neither? | a field in RAM | D39, point 7: the write goes on, as its stripe is recomputed anyway | As 4: a member was being read for its rewrite when the failure of another dropped the parity of new data it was to go into |
| 19 | duty? | | neither | a stripe | D42, point 4: a stripe operation writes the value it rebuilt in place | The right value was in RAM, the drive had the damaged one, and the operation let it go; the next read-modify-write met the damage and marked the stripe again, without end. But it is a repair that is owed, not something "not durable yet", and only progress was lost, so it may not fit either |
| 34 | choice | | claims | a stripe | open: another CRC, weighed with the format | The witness says less than it is taken for: a linear CRC passes a wrong value for certain where the CRC of the difference is zero. The wrong value comes from a parity that still encodes another member, discarded, or another version |
| 35 | choice | | none left | a stripe | open: RAM knows that the stripe was settled since the tombstone was put ([TODO](../../docs/en/TODO.md#correction)) | The rebuild took the data below a tombstone as still in the parity, which a resync had taken out: a witness gone stale. A discard of a third member had marked the stripe again |
| 36 | order | publication | claims | none | D54, point 1; since D61 both copies go before the data | The ack told that the old data was gone, while the trailing copy still accepted it |
| 37 | order | publication | claims | none | D54, then D57, for the bitmap of written chunks; D55 for the log | The ack rested on a claim that only one copy held: that copy unread, the older was taken for the newest. It shows as a wrong choice at the resume. For the log it is a write back that rested on one copy of its bit, an intent |
| 53 | duty | | both | a flush | D56: the data and the parity stay in RAM till a flush that succeeds covers them | After a refused flush the next good one was taken to cover all that went before, though the drive may have dropped it. The data, its parity and the clear of the log all rest on it |
| 60 | choice? | | claims | none | D51 where there is no crash, D54, point 1, with one | The trailing copy accepted the value before a write the drive had dropped; a chunk known to be fresh is accepted by its leading copy only. Its half with a crash is the order of 36 |
| 68 | choice? | | claims | a field in RAM | D50, point 3: such a table is shut till the next resume | The table read the bitmap again after it had served reads by the first reading, and took what the drive had now over what it had given. It may be read as a publication: a value given before what it rests on was durable |
| 74 | duty | | none left | a flush | D56 | As 53: the data and both its parities, all its redundancy, rested on one flush, and one refusal took them all |
| 75 | duty | | claims | a field in RAM | open | The chunks that failed to write are owed to the drive, and the table that owes them goes: it hands over the bitmap and the pin marks, not the data. The next flush from above is acknowledged without it |
| 76 | choice | | claims | none | D59: a copy below the table is stale and accepts nothing, so the read fails | Every order was kept as far as the driver could see; the copy left behind accepted the old data, as nothing told it from a current one. The witness was missing |
| 77 | choice? | | claims | a block | open; in the models a resume with no copy read opens again (D57, point 3) | With no valid copy of its block the range is read as written (D18), by an entry that a first write back cut short had left under a clear bit, after zeros had been read. The tear comes with a change of another chunk of the block. It may be read as an order: the entries under a clear bit zeroed before zeros are given |
| 78 | choice | | none left | none? | the rule dropped before its commit | The rule refused what was right: one valid copy is also what a crash leaves that tears the copy being written. A block may be called shared, as the change of one chunk takes the reads of its whole range |
| 79 | order | publication | claims | a field in RAM | D54, point 4: a resume serves only once what it decided is durable | Reads were given by bits that only RAM held, and the next resume decided otherwise |
| 80 | choice | | claims | a block | the rule dropped; the bit comes from the copies of the bitmap alone (D54, point 4) | The bits were taken from the entries, a witness that one lost write of its own makes false. It was asked because a change of another chunk had torn a copy of the block |
| 81 | order | replacement | claims | a block | D57, point 2: the group last published whole is left as it is (D54 had a read back for it, found blind on 2026-12-22) | The next change of the block went over its one good copy, as the write of the other had been lost unseen. The finding is the proof that no choice at a resume can help, though it shows as one |
| 82 | order | publication | claims | a field in RAM | D54, point 4 | As 79 with one fault: the flush of the writes of a resume refused, reads given by what it decided, then a crash |
| 83 | order | replacement | none left | none | D61, points 1 and 2: the CRC before stays beside the new one in both copies, in force till the table is published | The rewrite put its CRC over the leading copy, the only one that still accepted the data on the medium, as the write of the trailing one had been lost |
| 88 | order? | intent | claims | none | D55, point 1: a second copy refused leaves the block to be written again before the write back | The write back went with its bit in neither copy: one refused and counted as done, the other lost. It may be read as a duty as well: the copy refused is owed, and was forgotten |
| 89 | choice? | | claims | none | a limit, written into D55 | As 76: both writes of the bit were lost with the order kept as far as the driver could see, and nothing tells the old block from a current one. No fix is named, so the kind is by its likeness to 76 |
| 90 | duty | | none left | a field in RAM | D56, point 1: a write over a kept entry goes into an entry of its own | What RAM kept till a flush covers it was gone once a write from above took its entry of the cache |
| 91 | order | replacement | none left | a stripe | in part by D61, points 8 and 9; the rest open | Only the parity still gave the data acknowledged, and the rewrite took the CRC that accepts it out of force; with a discard, the parity itself was made anew before the clear of the bit was durable. What refuses the value then is a choice, point 4 of D42 |
| 92 | order | intent | none left | none | D61, point 1: the pair before the data | The data went over the old in place with its CRC nowhere on the drive, as the one write that told of it had been lost |
| 93 | order | publication | none left | a flush | D61, point 4: the bit only once the pair and the data are durable | The bit that says "written" and the trailing copy rested on one flush, and the leading copy had been lost: a crash kept the bit and dropped the only CRC of the data |
| 94 | order | publication | claims | the cache of the drive | D61, point 5: a read of a chunk with two CRCs in force waits for its settle | A read gave a value that only the cache of the drive held, of a write lost before the restart of the host; then the old data passed by the trailing copy |
| 96 | order | publication | both | a flush | open; the publication split under two flushes, at `strict` only (D60) | The ack rested on a publication whose every copy, and the trailing copies with them, rested on one flush: one lie takes them all |
| 97 | order | replacement | none left | the cache of the drive | D61, point 5: a settle writes the data again in place with FUA, then the pair | The settle put the CRC of data that only the cache of the drive held in place of the one that accepted the data on the medium |
| 98 | order | publication | claims | none? | open; a flush between the parity and the clear of the log, at `strict` only (D60) | The clear of the log tells that the parity is durable, and in a sync with nothing to publish one flush alone stands between the two: it lied. That flush may be called shared, as the ack rests on it too |
| 100 | choice | | claims | a stripe, a flush | the rule left out of D59 before its commit | The data and the parity agreeing was taken for a sign that both are current, and both were of before a discard whose resync had not run. The copy read stale with nothing lost, as it rested on one flush with the table |
| 101 | choice | | claims | a block | D59, point 1: a generation in every sector | The witness, one generation for the eight sectors of a block, said less than it was taken for: a write of the copy for a neighbour, torn, brought it without the sector of the chunk |
| 102 | order | replacement | none left | the cache of the drive | D61, point 5 | As 97, with a lost write in place of the lie |
| 103 | order | replacement | none left | a stripe | D61, point 6: the sync of a barrier leaves the CRC before in force while the parity is only in RAM | The sync took the CRC before out of force while the new data was sure nowhere: its write lost, its parity in RAM. The version acknowledged was whole, in the data and in the parity, and nothing accepted it |
| 104 | order | intent? | none left | a stripe | D61, point 7: the parity goes once the pair of its chunk is durable | The parity of the new version landed with no CRC of it on the drive. By what it destroyed it is a replacement: that parity was the last to give the version acknowledged |
| 105 | choice | | claims | a stripe | the easing dropped before its commit: point 4 of D42 stays | A rebuild in a stripe marked took a value by a CRC that says only that it was right once: the parity may be of the data before, and a table shut had given the new |
| 106 | choice? | | claims | a field in RAM | D61, point 4: the generation to publish is handed over with the pin marks, and an entry below it is stale | The pin marks told the next table to go by the leading copy, which held while that copy went with FUA; the pair of a first write back goes with none, and a refused flush had dropped it. It may be read as a duty: the pair was owed, and the table that owed it was gone |
| 109 | order | replacement | none left | the cache of the drive | D61, point 5, a settle before a write back too; point 11, a clear read at a resume is not durable till the first sync | A write back took the CRC that the data in the cache passes for the one before, and so put that of the data on the medium out of force. Its second half, the clear of a bit known only from the cache, is a duty |
| 111 | order | replacement | none left | a block | D61, point 5: what was given rules the read alone, the block keeps both CRCs | The settle of a neighbour wrote the block of entries, and took out of both copies the CRC of the data the drive still had |

### The protocol and the driver alike

The row "The protocol and the driver alike" of FINDINGS.md, three more, by the same words. They are not in the counts below.

| Finding | Kind | Form | Invariant | Shared | Closed by | Why |
| --- | --- | --- | --- | --- | --- | --- |
| 25 | choice | | none left | a stripe | D44: a discarded member tried as zeros, as an unknown, and by its entry | A rebuild counted a discarded member as zeros while the parity still encoded its data, and so refused what was right |
| 30 | choice | | none left | a stripe | D42, point 4, as of 2026-12-11: the leading copy alone for a member written back since the last sync | The rule asked both copies of the CRC in a stripe marked, also where the leading one alone is sure, and so refused what was right |
| 55 | choice | | none left | a stripe | D51 | A stripe operation took the data before for that of the member, by its trailing copy, and wrote the parity of it over the only one with the new. It shows as a replacement |

## Sorted again

Ten, one drawn from each tenth of the list by a random generator with a fixed seed, **before** any was sorted: 1, 11, 36, 68, 78, 88, 90, 97,
100, 106. Sorted again after part 2, a quarter of an hour later by the clock, from their rows in FINDINGS.md alone.

| What | The same |
| --- | --- |
| The kind | 9 of 10 |
| The form, of the orders | 2 of 3 |
| The invariant | 10 of 10 |
| The thing shared | 9 of 10 |
| All of it | 8 of 10 |

The two that differ: **88** came out as a duty, as a refused write was forgotten just as in 1; **78** as a block shared. Both rows are left as they
were first written, with a `?` put on them. It is a weak test: the same reader, who had seen the first rows in the same session. That 1 and 88
fall apart, though the driver errs alike in both, shows where the split is thin: a write refused and forgotten is a duty let go, and an order broken
if something waited for it.

## The counts

Counted by a script from the table above, of the 42; 25, 30 and 55 are left out.

| Kind | Findings | Not sure | Numbers |
| --- | --- | --- | --- |
| order | 19 | 88 | 36, 37, 79, 81 to 83, 88, 91 to 94, 96 to 98, 102 to 104, 109, 111 |
| choice | 13 | 60, 68, 77, 89, 106 | 34, 35, 60, 68, 76 to 78, 80, 89, 100, 101, 105, 106 |
| duty | 6 | 19 | 1, 19, 53, 74, 75, 90 |
| does not fit | 4 | | 2, 3, 4, 11 |

| Form of an order | Findings | claims | none left | both |
| --- | --- | --- | --- | --- |
| publication | 8 | 36, 37, 79, 82, 94, 98 | 93 | 96 |
| replacement | 8 | 81 | 83, 91, 97, 102, 103, 109, 111 | |
| intent | 3 | 88 | 92, 104 | |

| Shared | Findings | Numbers |
| --- | --- | --- |
| a stripe | 9 | 2, 19, 34, 35, 91, 100, 103 to 105; and 25, 30, 55 of the driver alike |
| a field in RAM | 9 | 3, 4, 11, 68, 75, 79, 82, 90, 106 |
| a flush | 5 | 53, 74, 93, 96, 100 |
| a block | 5 | 77, 80, 81, 101, 111 |
| the cache of the drive | 4 | 94, 97, 102, 109 |
| none | 11 | 1, 36, 37, 60, 76, 78, 83, 88, 89, 92, 98 |

100 counts at two. By invariant: *claims* 20, *none left* 14, *both* 2 (53, 96), *neither* 6 (1 to 4, 11, 19).

## The first pairs of the matrix

31 of the 42 need two parties at one thing. The pairs that meet there, those with the most findings first; the models are by reading them, not
by a run.

| Shared | The pair | Findings | Where both are modelled |
| --- | --- | --- | --- |
| the cache of the drive | what the table before a restart of the host left there, and the first read, settle or write back of the next | 94, 97, 102, 109 | the slice, `Copies.tla`, `Sync.tla` |
| a stripe | the discard of one member, and what is rebuilt or recomputed in its stripe | 34, 35, 100, with 25 and 55 | the tombstone in `Parity.tla` only, which has no lost write; `Sync.tla` takes it as zeros |
| a block of a bitmap | a write of one chunk lost or cut, and the next change of the block for another | 77, 80, 81 | `Bitmaps.tla`, the slice |
| a flush | the publication, and the entries it rests on or is compared with | 93, 96, 100 | the slice, `Sync.tla` |
| a field in RAM | what a resume read or decided, and the reads of a shut table | 68, 79, 82 | the slice, `Bitmaps.tla` |
| a field in RAM | a failure that gives something up, and a step under way that rests on it | 3, 4, 11 | `Parity.tla` |
| a flush | the data, its parity and the clear of the log | 53, 74 | `Sync.tla`, the slice |
| a field in RAM | the change of the table, and what the old one owes to the drive | 75, 106 | `Table.tla`, `Copies.tla` |
| a block of entries | what is not settled of one chunk, and a write of the block for a neighbour | 101, 111 | `Copies.tla`, the slice |
| a stripe | the last holder of a version, the parity, and a write that takes its CRC or itself away | 91, 103, 104 | the slice; 104 there only |
| a stripe | a rebuild in a stripe marked, and a table shut or a chunk just written back | 105, with 30 | the slice, `Copies.tla` |
| others, one finding each | a write from above over a kept entry (90); the set and the clear of a bit of the log (2); a stripe operation and a read-modify-write (19) | 2, 19, 90 | `Sync.tla` for 90, `Parity.tla` for the others |

Two gaps seen on the way, for the generator: no configuration of `Table.tla` loses a write (`MaxLosses = 0` in all eight), so a lost write
beside a change of the table is run nowhere in it; and a lost write beside a tombstone is in no model at all.

## Whether the kinds hold

By the rule of the plan, "most fit: the forms stay". 38 of 42 fit, 31 of them with the kind sure. So the kinds and the forms can become
columns of the table of the mechanisms. What the sorting adds:

- **A kind is missing: progress.** The four that do not fit are no scatter. In 2 and 3 a step waits, or is undone, without end; in 4 and 11 a
  step under way outlives what it was for. They live in RAM alone, no image of the drive is wrong, and all came from the model checker on
  `Parity.tla`. 1 and 19 stand near: they fit as duties, but break no invariant either. Proposed as a fourth kind, "every step begun ends, and
  what it rests on is there till then". The matrix would not see it: its outcomes are what a read gives. Its place is the item "Whether the
  protection comes back".
- **The invariants do not go one to one with the forms.** A replacement mostly ends in *none left* and a publication in *claims*, but 81, 93,
  92 and 104 do not. What decides is whether anything below checks the claim: a false bit of a bitmap or of the log is silent, as nothing
  checks it; a CRC of data that is not there gives an error; an old CRC over its own old data is silent again.
- **A choice has no form, but it has a witness**, and in 8 of the 13 the witness was at fault: missing (76, 89), gone stale (35), or saying
  less than it was taken for (34, 80, 100, 101, 106). So a choice in the table of the mechanisms wants a column "its witness, and what one
  fault does to it".
- **A fifth thing is shared: the cache of the drive**, between the table before a restart of the host and the next one.
- **Orders were closed where choices showed.** 37 and 81 show as a wrong choice at a resume and closed by an order.

Not to be read out of it: the findings are those we happened to find, so a form with few, as the intent with three, is not a safe one. The
split of an order into forms is the weakest part: one write in place does two or three things at once, and 104, 97 and 102 could be argued
otherwise. And one reader sorted them, who also wrote the meanings.
