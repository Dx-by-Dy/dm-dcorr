# K10i, the matrix of faults of the models

To come: the last work on the models in K10i. After every open finding is closed in the models
([the protocol and the format finished](K10i-sync-and-format.md)), after the FUA of a drive that has none and the price of D61, and before the
driver takes the new protocol.

## Agreed

2026-12-22, the user: the order is the findings closed in the models, then this matrix, then the driver, once there is some
confidence in the models.

**Before it: the faults by the path of a request** (the user, 2026-12-25). The list of faults below is what came to mind and what the papers tell. First a table that gives it a ground: each element a request goes through, how it may fail, and what the driver sees of that.

- The elements: the memory of the driver, the block layer, the controller, the cable, the firmware and the cache of the drive, the write to the medium, the medium, the power. No model of the signal: it would end in the same classes, and how often each comes is known from the field only.
- Each spoils a request in a few ways: drops it, does it twice, late, or in part, changes its data, its address or what it asks, answers for another one, answers wrongly, does not answer. Some two hundred cases, gone through by a small program; no TLA.
- What comes of each is put beside the faults the models and the emulated drive have. Not there today, by a first pass in the head, so to be checked: a write done in part and acknowledged with no crash (in the models only for the metadata, at a crash); a write repeated after a timeout that comes late, over a newer one a flush has acknowledged; the answers of two requests
  exchanged, one lost with no word and the other refused though done (in the models each by itself); a bad contact, tens of requests spoiled at once; a place spoiled as it was written (164).
- *What it gives beside the list*: one cause often makes two or three faults at once. These are the pairs that point 2 of [D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) asks for, "of one cause"; the matrix has every pair today and cannot tell which of them go together.
- The list serves the models, the emulated drive and [the bench of faults](B2-fault-bench.md) alike.

**Why.** The configurations are written by hand, each for a case somebody thought of. 102, 103 and 109 were within the models,
and no configuration asked for them; 91 hid 103, as a run stops at its first counterexample; and since D61 `SliceTwoLost*.cfg`
passed without losing what they were to lose (107).

**What.** Every single fault and every pair of faults, a configuration for each cell, made by a generator, not by hand:

| Axis | Values |
| --- | --- |
| Fault | a write lost, a write misdirected, damage, a copy that does not read, a request refused, a flush refused with its cache kept or dropped, a flush that lies, the cache lost with nothing told, a crash that harms what was durable, a write altered on its way to the drive, a read altered on its way back |
| Place | the data, the parity, each copy of the CRC, the log, the bitmap of written chunks with the table of generations, each flush of a sync and of a resume |
| Beside it | no crash, one, two, a restart of the host, a change of the table |
| Start | the chunk written, never written, discarded |

- **The outcome of a cell is the worst one**, of four: the data read; the data read, its protection weaker; a read that fails; the old
  data without an error. Beside it stands what [D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands)
  asks. Where they differ it is a finding, or a limit with its number.
- **A weaker protection is an outcome of its own**, not a pass (the user, 2026-12-22): else a case as 98 is not seen.
- **Two contracts to judge a pair by** (2026-12-25, the other session, for a restart of the host). `RamLost` of `Contract.tla` promises the value the device holds as soon as the table is up, the user's choice of 2026-12-17: the stricter, for the models. What the layer above can see is less, as nobody knows that value before a read:

  ```tla
  Unseen(h) == [h EXCEPT !.last = None, !.powered = @ \/ h.last # None, !.lost = None, !.open = FALSE, !.flush = None]
  ```

  in place of `RamLost(hist, given, below)` where a table opens. A pair that breaks by the first and holds by the second is a limit nobody can meet (76, and 169 without its rule); one that breaks by both is wrong data (167 without its rule).
- **Pairs of different causes are counted too**, though D49 does not ask for them (the user, 2026-12-22: it depends on the fault, but
  rather yes, at least to know of them). They are shown, not taken for errors by themselves; which of them is to be closed is decided
  fault by fault. Pairs of one cause are judged by point 2 of D49. One is known already (2026-12-23, run in a copy of the slice): the cache lost with
  one place of three of a publication on the medium, which then does not read at a resume, gives zeros for data acknowledged
  ([D63](../../docs/en/DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack)); all three places read back would close it, three reads for one.

**What makes it worth believing:**

- each cell checks that its fault was reached, else it says nothing (107);
- a cell that breaks is either a limit, by then [taken anew](K10i-limits.md) and named in it, or a finding;
- each answer is kept by the key of its text, as `tools/tlc.py` keeps them, and asked again once the text has changed: of the pairs of D49 877 were found to be of an earlier text only once the table was written (2026-12-26);
- each outcome is checked by itself, and a known finding is left out by name, so that one does not hide another (91 and 103);
- controls: mutations of the model must change the outcome of the cells they should.

**The mechanisms nobody needs any more** (the user, 2026-12-22; with the price of each step, the same table is what [`optimize`](K10j-reliability-levels.md) is chosen by). A decision may have closed one finding, and a later one closed it again,
so that the first guards nothing. The matrix shows it: each mechanism is taken out of the model, and the matrix is run without it.

- The list is made from the decisions, point by point, not from `model/MUTATIONS`, which has only what somebody thought to break.
- A mechanism without which no cell gets worse is a candidate to go. Before it goes: whether the matrix lacks the cell it was made
  for, by its finding; whether it is there for the cost or for the driver, not for a fault.
- What gets worse without it is written beside it: a single fault, a pair of one cause, or only a pair of different causes. The last is
  weighed by its price.
- Two mechanisms may cover each other: without either nothing breaks, without both it does. So they are taken out one after another,
  each on what is left, not each alone from the whole; which of the two stays is chosen by the price.
- What goes, goes from the model, the decision (a line that it is replaced, and by what) and the mutations, before the driver.

Candidates seen already, none checked: the entries zeroed after a discard, as D61 writes the pair before the bit is set again; the
rule that a rebuild in a stripe marked needs both copies of the block good (`ram.bad` in `Copies.tla`), as both hold the same.

Two looked redundant on 2026-12-22 and 23 and are not, each by a mutation run on a configuration without the fault it is for:

- *The flush of a resume (D50).* Without it `SliceRestart.cfg` passes since the rule of 109, but `SliceStrandedRestart.cfg` does not:
  after a restart of the host the settle writes again data that is only in the cache of the drive; that write lost and a crash leave the
  data before it under two copies with the new CRC, a read error by one fault. The sync passed too, as its settle could not lose a
  write (110); it can now, and `SyncLostRestart.cfg` finds it. The model of the copies does not
  show the need: its mutation was caught before the fix of 111, by that error and not for want of the flush, and is gone; its parity is
  too simple to tell a chunk that nothing gives any more. So the slice and the sync hold this flush, and the matrix is not to count it as
  spare in the copies.
- *The chunks kept fresh after a refused flush (D52).* Without them `CopiesFails.cfg` passes since D61, as the settle covers it; with a
  write of the data lost and the flush refused a read gives the old data with no error. `CopiesLostFails.cfg`, new, has both, and
  `SyncLostFails.cfg` the same of the sync.

So a mutation passed says nothing until it has run on every configuration, those with the other faults too: only then is a mechanism a
candidate.

**Three faults the models have not** (the user, 2026-12-22):

- *A write that harms its neighbours.* On a drive with physical sectors of 4 KiB and logical ones of 512 bytes, a write of one sector
  rewrites seven others, and a crash amid it may harm them all. In the models damage is a rare fault of its own; here an ordinary crash
  brings it. A cell: a crash with damage in the 4 KiB being written, the neighbours in a block of entries among them. The answer
  may be only to write whole physical sectors.
- *A crash that harms what was durable*, as an SSD of the laboratory whose third did not read after power faults
  ([RESEARCH.md](../../docs/en/RESEARCH.md#power-faults)). Damage or a sector not read, of one cause with the crash, so judged by point 2 of D49.
- *The path from the RAM of the host to the cache of the drive*: the controller, the cable, a USB bridge.

| On the path | What the models see | New |
| --- | --- | --- |
| A write altered | damage, but at the moment of the write, and perhaps of several writes of one batch: both copies, the data and the parity have one cause | the pair damaged at once |
| A read altered, the medium good | a value that fails its CRC once and passes the next time | yes: nothing in the models reads wrong once |
| The address altered | a misdirected write; a misdirected read, caught by the seed of the CRC, which has the place in it | the read |
| The link reset | the cache may be lost: [before the matrix](K10i-sync-and-format.md#before-the-matrix-the-fua-of-a-drive-that-has-none-and-the-price-of-d61-the-user-2026-12-22) | taken there |

  A SATA link checks each frame by a CRC of its own and sends it again, so a bad cable should mostly give errors, delays and resets, and
  seldom altered data; the memory of a controller or of a bridge has no such check that we know of. To be looked up, with
  the rates, for `docs/en/RESEARCH.md`. The danger of a read altered once is what is written because of it: a copy taken for bad at a resume and
  written over, good data "repaired". A likely rule: before anything is written for a read that failed its CRC, it is read again.
  What is altered in RAM before the CRC is taken stays out, as `docs/en/REQUIREMENTS.md` has it.

**What else the models can say** (proposed and agreed, 2026-12-22):

- *Mutations made by a program.* Those of `model/MUTATIONS` break what somebody thought of. Each condition of each action is taken out in
  turn, and all configurations run: if none sees it, either the condition guards nothing or a configuration is missing. It feeds the list
  above and the map below.
- *Whether the bounds are enough.* 109 needed three writes and was not seen with two. For each mutation, the least number of writes,
  crashes and restarts that catches it: if many need the most the models have, the bounds are too small, and go one up, simulated if
  not whole.
- *Whether the protection comes back.* The models check mostly that nothing goes wrong. Here: after the last fault the marks are
  cleared, the parity is caught up, both copies are good again, and no read waits for a settle for ever, also when the drive refuses
  writes for good. The rules of progress, the fourth kind below, are checked here and are no outcome of a cell, as those say what a read
  gives (the user, 2026-12-23): every step begun ends, and what it rests on is there till then.
- *What we take for granted of a drive.* Written down one by one, each weakened alone, to see what breaks: a sector is written whole, a
  flush covers every write completed before it, a write in flight harms no other sector. The FUA, the first of them, is
  taken [before the matrix](K10i-sync-and-format.md#before-the-matrix-the-fua-of-a-drive-that-has-none-and-the-price-of-d61-the-user-2026-12-22).
  The result is a list of what the driver asks of a drive, for `docs/en/REQUIREMENTS.md`.
- *On paper:* two CRCs in force accept wrong data about twice as often as one: counted with the choice of the function (34).
- *How long the settles of a crash take*: how many chunks may have two CRCs in force at once, and what the first reads wait. A
  bound from the protocol and the size of the cache, and the time from the measurement of D61.

**The map of the mechanisms** (the user, 2026-12-22). Once the matrix is done, the mechanisms are put in order, to see where one can do
the work of two. Taking them out one after another finds what guards nothing; it does not find two mechanisms that are both needed,
yet could be one. The map is for those. A row for each mechanism:

| Column | What it says |
| --- | --- |
| What it makes sure of | one property, in words common to all: a write is durable; a write comes after another; a copy is the newest; a value is the right one; a failure is remembered; a stripe is not protected |
| When it acts | a write back, a first write back, a discard, a sync, a resume, a read, a rebuild |
| What it rests on | the flush, the FUA, the mark, the generation, the table, the mechanism it needs before it |
| Kind and shared | its kind and form, and what it shares with others: a block, a flush, a stripe, a field in RAM, the cache of the drive |
| Witness | of a choice only: what it chooses by, and what one fault does to it: missing, gone stale, or saying less than it is taken for |
| Cells | those that get worse without it, from the matrix |
| Price | flushes, writes, waits, RAM, room in the format, code |
| From | its decision and its findings |
| Without it | the shortest history of its mutation, a step a line: RAM, the cache of the drive, the medium, what a read gives |
| Where | its lines of the TLA+, the mutation, the configuration that catches it |
| The least | the least it can cost, or the best it can give, and the proof: the two histories, or a theorem; or "not known" |

The map is a reference table too, for ourselves first (the user, 2026-12-23): the models change faster than one can follow. So it is made
here and not left for T7, which lays it out for others ([the models explained](T7-site.md#the-models-explained-the-user-2026-12-23)). The
table has a row for each mechanism, and a link to its history below. One row is written whole first and read by the user, then the rest.

Read by the property, not by the decision. Worth a look, each a question and not an answer:

- two mechanisms with the same property at the same moment: does one of them do for both;
- the same property reached in different ways at different moments: does one way do everywhere;
- the cells of one all among those of another: is the smaller needed;
- one that is there only for another: does it go with it;
- several, each for one cell: is there one rule that covers them all, though none of today's does.

A replacement is a change of the protocol: tried in a copy of the models, the matrix run again on it, no cell worse, its price
compared. The user chooses. Each is tried alone, then those chosen together.

**The kinds of the rules, tried on the findings** (the user, 2026-12-23: one of the first steps of the matrix). A guess to be tested: the
rules of the protocol are of three kinds. Tested the same night, see "What came of it" below: a fourth one, progress, was missing.

| Kind | Forms | Examples |
| --- | --- | --- |
| An order on the drive, "A durable before B" | *intent*, told before it is done; *claim*, told once it is a fact; *replacement*, the old gone once the new is durable | the pair before the data, the log before a write; the bit after the data, the clear of the log after the parity, the ack after the flush; the CRC before out of force, the second copy of a block, the entries zeroed after the clear of the bit |
| A duty kept in RAM until a flush succeeds | one form, "not durable yet" | the pin marks, the entries to zero, the clears not durable, the kept entries (D56) |
| A choice at a read or a resume | which copy, which CRC; no form, but a witness, what it chooses by | the generations, the table, the mark, the CRC itself |
| Progress, "every step begun ends, and what it rests on is there till then" | none | a sync leaves the bit of a stripe with a dirty entry (2); a read that ends after its operation was given up is dropped (4) |

Behind the orders there are two invariants: the drive never claims more than there is, and one good version is always left. Proofs made for
a form add up only where two mechanisms do not touch the same thing: 111 a block shared with a neighbour, 96 a flush shared by all copies
of a publication, 103 a stripe whose parity is still in RAM. So each mechanism also gets the list of what it shares: a block, a flush, a
stripe, a field in RAM, or the cache of the drive, which the table before a restart of the host and the next one share (94, 97, 102, 109).

*The test.* The findings of the protocol, 42 on this day, are put by hand under a kind, a form and the thing shared, by their text and their
fix; one that fits nowhere is written down as such and not pressed in. Read as follows:

- most fit: the forms stay, and become columns of the table of the mechanisms;
- several do not: a form is missing, or the split is wrong, and it is dropped if no better one comes out;
- the things shared, with the number of findings at each: the pairs of mechanisms at the same thing are the first pairs of the matrix.

The findings are those we happened to find, so a form with few is not a safe one. If it holds: one duty in RAM in place of several fields
(which flush each waits for; a refused one does not count), with what a pin mark says of the CRC kept apart; and a form proven once in
TLA+, each mechanism a refinement of it, with the pairs that share something checked by themselves.

*What came of it*, in the night of 2026-12-23 (`K10i-findings-by-kind.md`): 38 of the 42 fit, 19 of them an order, 13 a choice, 6 a duty, 31
with the kind sure. So the kinds and the forms stay and become columns of the map. Decided by the user the same day, from
`K10i-night-questions.md`:

- the form told once it is a fact is called *claim*. The night's table has it as *publication*, a word the
  [glossary](../../docs/en/ARCHITECTURE.md#glossary) keeps for the block of the bitmap of written chunks written into the other group. The same
  table calls one of its invariants *claims*, so in the map the two invariants go by their sentences above, not by that word;
- *progress* is a fourth kind, for 2, 3, 4 and 11, checked with the protection that comes back, not as an outcome of a cell;
- the cache of the drive is a fifth thing shared, and a choice has a column for its witness, which was at fault in 8 of the 13.

The first pairs of the matrix are in the same file, by the thing they share. What the night adds for the generator is in
`K10i-night-questions.md`, "For the matrix": no configuration of `Table.tla` loses a write, and no model has a lost write beside a tombstone.

**What cannot be better** (the user, 2026-12-23: a proof for a part of the cells at least, if only for the order chosen). The matrix says
what is not closed; this says what no rule can close, and where we pay more than the least. Three questions, from the easiest:

1. *Can another rule of the resume do better, the order and the format as they are?* What a resume does depends on the image of the
   drive alone. So the states after a crash are put in groups with the same image, and in each group the values the contract allows for
   a chunk are intersected. No value left: an error is the best there is, and two of the histories are the proof. A value left: a better
   rule may be there, and the cell is a question again. The same for a decision before a crash, the groups then by all the driver has
   seen: its RAM and the answers of the drive.
2. *Is each link of the order needed?* A link is taken out and the same search made. A pair found: with this content on the drive and these
   faults the link is needed, whatever the resume does. None: it may go by detection, and a flush with it. With every link of the longest
   chain proven, Mirsky's theorem gives the fewest rounds of flushes, and not only for the order we happened to choose.

   The first link to ask it of (the user, 2026-12-23): **the flush between the two copies of a pair**, by which `strict` closes 114, the lie of the flush of
   an emulated FUA. Is there no way without that flush more? One to try first, reasoned and not run: the parity of a rewrite held back until the first
   flush of the sync is good, which makes the pair good too, then written with the publication, before the flush of the ack. If the pair is dropped
   the old parity then still gives the old data under the old CRC, with no flush more. It says nothing where the parity was deferred, as there is no parity of
   the old data to hold.
   *Tried for a rewrite at m ≥ 2 on 2026-12-24, in the models*: it can be had by that way, [R4](K10i-sync-and-format.md#r4-a-rewrite-in-one-batch-2026-12-24), five waits in place of seven, but a crash may then leave data with no CRC, and it hangs on the parities and on all that tells of them; it was dropped the same day
   for [D68](../../docs/en/DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), each pair before its data, with six waits at `strict`, the flush between the two copies among them. The proof that none of the six can go is still to be made here.

3. *Is the format the limit?* The pair says what a third witness would have to tell apart: the bits it costs, or that it has to live off
   the drive, as when the whole drive goes back to an older state of its own.

A pair is a proof whatever the bounds of the model, provided the model allows nothing the drive or the driver could not do. No pair
within the bounds proves nothing. A positive control: finding 81, whose two histories are known, has to come out of the search, with the
order of the sync and the resume of that day: its second history needs a resume that writes the block of the bitmap and the zeroed entries in
one batch, so the pair proves nothing of a resume with another order of its writes (the text of 81 narrowed on 2026-12-23). A second one, on the protocol as it is: 96 with
a first write back, whose two histories the slice gave on 2026-12-23 ([the step](K10i-sync-and-format.md#96-with-a-first-write-back-no-way-without-a-flush-more-2026-12-23)).
By reasoning, not by search: the parity a small write has to change (the least of an MDS code), and what `m` parities can correct with
the places known and not known (the Singleton bound).

The sources were named from memory, to be read before anything goes into [RESEARCH.md](../../docs/en/RESEARCH.md): fork consistency
(SUNDR), Chandy and Misra on how processes learn, Cohen, Guerraoui and Zablotchi on the cost of remembering consistently, cutoff
theorems. Read in the night of 2026-12-23 as far as they were found, some whole and some in part (`K10i-lower-bounds.md` says it of each);
nothing of them is in RESEARCH.md yet. CAP and the impossibility of consensus are not of use as they are: one driver decides, and the drive only keeps; what carries
over is their way of proof, two histories that cannot be told apart.

**How likely a cell is** (the user, 2026-12-22): an estimate for each cell from the rates of its first causes in the papers, so that
what is closed, and at what price, is weighed by how often it comes, not only by how bad it is.

- *The rates there are*, shares of drives a year, from the
  [summary of RESEARCH.md](../../docs/en/RESEARCH.md#summary-in-percent): a sector that does not read, about 1.5 to 3% of HDDs in their
  first year and 5 to 22% of SSDs; silent corruption, about 0.04 to 0.5% of HDDs; writes lost or misdirected, about 0.005 to 0.03%
  of HDDs, both in one figure.
- *The rates there are not, as far as RESEARCH.md goes*: a flush that lies, a refused flush that drops the cache, lost writes of SSDs,
  and how often a home machine loses its power or restarts. Looked for in the papers first; what is not found is a parameter with a range,
  marked as assumed, never a number made up.
- *A rate of a drive is not that of a cell.* The cell is the rate, times the share of the place among the writes or the blocks, times
  the chance that the crash, or the second fault, comes in the window where it matters. The windows come from the models, as the steps
  between which the cell breaks, and their length from the driver: from below a millisecond, the two writes of a pair, to the time till
  a chunk is written again.
- *Two columns, not one number* (the user, 2026-12-22): how long the window is open, and how likely the fault is. The window comes first,
  as it is the easier: it needs no paper, only the models and measurements of ours. By what closes it: the end of a request; the next
  flush; the next sync; the next read, write or resume of the chunk; the scrub; nothing. Beside it how often it opens: at every write
  back, at a first one, after a discard, a crash or a restart. The classes come before any number; the lengths of the first three are
  measured on an NVMe drive and an HDD.
- *A window nothing closes* is told apart whatever its likelihood: the fault waits there for the second one for as long as the drive lives.
- *Pairs are not a product.* Faults of one drive come together: after an uncorrectable error of an SSD the chance of another in the next
  month is nearly 30%, against 2% in a month at random. For a pair of one cause the conditional rate is taken where a paper has it, else
  a range from independent to certain.
- *The result is an order of magnitude* with its range, for one drive a year, and what it rests on. The populations are data centres of
  years ago, not home disks. A cell with wrong data is never let go for its number alone: point 1 of D49 stands whatever the
  estimate is.

**Bounds.** No model holds everything: the slice is the ground, the neighbours of a block are in `Copies.tla`, the stripe in `Sync.tla`,
the change of the table in `Table.tla`, the bitmaps in `Bitmaps.tla`. A cell names the model that checked it. A pair too large is cut to
two writes or simulated, and is marked so. It proves the protocol, not the driver.

## The steps, proposed

1. The findings of the protocol put by kind, form and thing shared: the test of the kinds, and the first pairs. Done in the night of
   2026-12-23, before its turn, as it needs no model.
2. The outcomes as invariants, and the check that a fault was reached.
3. The generator, and the single faults in the slice. They give the time of a cell.
4. With that time: how many pairs are run whole, and which are cut or simulated. The user decides.
5. The pairs in the slice, then what only the other models hold.
6. The mechanisms taken out one after another, with the mutations made by a program, and what guards nothing removed; the bounds, the
   protection that comes back, and what is taken for granted of a drive.
7. The windows of each cell not read or read wrong, then the rates: what the papers have, the ranges for what they have not, and the estimate.
8. The matrix as a table in the documents, with the numbers of the findings and of the limits, and the estimates.
9. The map of the mechanisms, the reference table with its histories, and the replacements it shows: tried, run through the matrix, chosen by the user; what is chosen goes into
   the models and the decisions, and the matrix is run again.
10. What cannot be better: the search for pairs of histories, on the cells that stay open first, then on the links of the longest chain of
   flushes. Before the driver, as a link that may go changes the protocol.
11. After the driver: the same cells on the emulated drive, compared with the models
   ([faults in the recovery and under load](K10i-enumeration-more.md)).

## With a larger host (the user, 2026-12-25)

If there is one by then, the order of the steps stays and their depth changes. Till then the generator and the single faults; the parts before the matrix rest on decisions and not on the count.

- *The matrix whole*, with no cell cut to five minutes, and the mechanisms taken out one after another with the pairs too, not with the single faults alone.
- *Larger bounds*: three chunks of a stripe where there are two, two writes in a pair, two parities everywhere, two chunks in the copies by search and not at random; and what is simulated today, seven configurations of the parity and two of the slice, whole.
- *What was narrowed to end at all on the two hosts*, 2026-12-25 and 26, back to either of two values at each write: `SyncRestart.cfg` (past 324 million states), `SyncOrder.cfg` (past 105 million, with more on its queue than that one had then), `TableBatchRefusedTwice.cfg` with its two refused flushes anywhere and not in the suspend alone (past 343 million), and those of three writes, `SyncBatchThreeWrites.cfg`, `SyncGivenThreeWrites.cfg`, `SyncThreeWritesLost.cfg` and `SyncGivenThreeWritesDamage.cfg`. The last one is not whole even so: 220 million states, not broken, with 56 million on its queue and growing, so more than a billion.
- *What it does not give*: a write or a fault more makes the states several times as many, so ten times the host is one or two such steps, not a proof for every size.
- The speed of the driver is still measured on a host as its users have ([B1](B1-baseline.md)).

## Open questions

- Which pairs of different causes are to be closed: asked once their outcomes are known.
- Whether the matrix is run again whole at each change of the protocol, or its single faults only.
- How often a home machine loses its power or restarts, and how much it writes a day: what the user takes as typical, if no paper has it.

## Expected

The guess of 2026-12-22 was about a hundred cells of single faults and some hundreds of pairs. Counted anew on 2026-12-25 by the pairs asked for D49 ([the table](../../docs/en/DECISIONS.md#the-pairs-of-faults-asked-2026-12-25)), at the same grain: a kind of fault, whose place the model chooses, and not a configuration for each place.

- *What a cell takes*, one worker, 2,724 configurations: 2,082 went whole in 25 s in the middle, 37 on average, 340,000 states; 168 broke, in 15; 474, one in six, had not broken in 158 s on average, at 1.7 million states in the middle, and need longer.
- *What is there already*: 2,370 configurations of pairs, one write and one crash, asked for wrong data alone. Single faults are asked every question by the 503 of the tree, with two and three writes.
- *What the matrix adds*, an estimate: some 2,000 configurations, 4,400 in all, as the kinds go from 16 to about 20 (a place spoiled, a write altered on its way, a read altered, a write that comes late; pairs from 136 to 210), and two parities come in the sync, the slice and the change of the table; and to all of them the outcomes nobody asked a pair for, a read that fails and a protection weaker, with the check that both faults were reached.
  With a third more for those run again without a known finding some 5,700 runs: about 130 hours of one worker with 5 minutes at most for each, about 540 with half an hour for those that need it, so 7 to 30 hours on the two machines (20 threads).
- *The mechanisms taken out one after another* are more: the decisions the models carry have 106 points, by the single faults alone some 21,000 short runs, 175 hours of one worker, 10 on the two machines; the pairs only for what the single faults do not miss.
