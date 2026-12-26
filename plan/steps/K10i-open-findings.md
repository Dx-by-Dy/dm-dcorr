# K10i, the open findings, in a tree of their own

Done from 2026-12-23 to 2026-12-26 in a second tree, branch `research-open` from `610a88b`, beside the main one. It was for what is left of 91, then the format, 34, 40, 39
and 77 with the six places of a publication. The format was not begun: out of 91 came another order of a rewrite (R4, then [order
A](#order-a-every-pair-before-the-data-2026-12-24), D68), and that and its proof took the time. A model was tried in a copy each time. What is proposed is named R1, R2 and
so on; what came over has its number of the main tree beside it.

## Agreed

2026-12-23, the user: 91 first, as one of its ways takes bits of an entry, whose width the format settles; and no hurry. For 91:

- the limit is what both lean to: the drive has to lose the data, still give it from its cache, and a crash has to come in that moment;
- two histories as the proof that no rule closes it, as for 96, asked of the model checker and not only reasoned;
- a third CRC in the entry checked all the same, in case it is wanted one day.

The same day, the user: if the witness goes into the format, what else could rest on it, above all whether it spares syncs
([below](#what-else-could-rest-on-the-witness-2026-12-23)).

2026-12-24, the user: R4 makes the protocol better on the whole and is taken as the basis; how much it changes was asked with it ([below](#how-much-it-changes)). What was
found that day, [the lost cache](#a-lost-cache-and-r4-2026-12-24), came after that word, and goes back to the user.

Later the same day the first half of R4 broke in five more ways, four of them on a chunk that a crash had left with no CRC. The main tree then proposed [order
A](#order-a-every-pair-before-the-data-2026-12-24): the waits and the price of the first half, with every pair before the data, so that no crash leaves such a chunk. Both
sessions proposed it in place of the first half, and the second half set aside. The same day, by the word of the main tree, the user took order A in place of the first
half; the main tree writes it into D68 and the models.

Not asked for and not run: the old data written once more in place with FUA before the pair, see [the ways](#the-ways).

## Where it stands, 2026-12-26, 16:19

The work of this tree on the protocol is through. [Order A](#order-a-every-pair-before-the-data-2026-12-24) is D68 of the main tree, with every rule found on the way, 137
to 171 of its findings, and the limit 172; it went over with the commit of D68. All paths below are under `~/.cache/dcorr-tla/variants-91` on the host where it was done.

**Checked here**: the copies of the metadata, 110 configurations and 60 controls; one fault in every situation, of the sync and of the table (`bu/GN`, 354) and of the slice
with every question, with blocks torn by sectors and without (`bu/SS`, `bu/TS`, 112 each); every two faults, [the table](#the-pairs-of-faults-2026-12-25). What ran whole
and what only did not break in its time is told there and in the documents of the main tree, by configuration.

**Left**, and not to be taken for done:

- The pairs with two writes: of the slice 127 of 392 asked, of the sync 122 of 676, each cut at 120 to 300 seconds of the processor and 1 or 2 GB. Two broke, by two lies
  over the two halves of one publication (96), at `strict`. The pairs of the copies on two chunks were asked at random alone, 20 seconds each and with no write astray,
  which proves little: 125 with a crash, 1 broken, by the kept entries which that model has not (D65), and 165 with a restart of the host, 11 broken, all by 76 under the
  contract of the models. What was not asked is kept in `logs/held_two_writes.txt`, a line a run for `pool.sh`; it was stopped for the commit on 2026-12-26, and nothing of
  this tree runs since.
- What the sweep of the slice leaves is not judged: every condition of the model taken out by itself, the first pass alone. Of the sweep of the copies 11 shares of the 30
  of its last two passes are not run: their tree was deleted here by mistake; each of these conditions had been judged by hand.
- What waits for the next change of the models, and 91: [To bring over](#to-bring-over).

**Only written down**, not to be taken up until the user says so (their word to the main tree, for both, 2026-12-24, 18:50: close the current protocol, begin nothing new):
the bit of the log under the same flush as the pairs (`mk_logflush.py`, written, not run: it needs both CRCs of a parity to stay in force after a resume in a stripe the log
does not mark, too, and below `strict` one lying flush then leaves a stripe with no valid parity that nobody resyncs); reads after a crash that do not wait for the settle,
with the mark of 157; what is left of the runs of [R2](#r2-the-loss-witness) and [R3](#r3-a-third-crc-in-force-in-place-of-the-barrier).

## What is left of 91

X holds A. B is written over it, the drive loses the data of B and says it is done, and its cache still gives B to a read. A flush from above acknowledges B. C is written
over X: the write back reads the old data, gets B from the cache, and nothing shows the loss. Its pair is durable, <C, B before>, and a crash comes before its data. The
medium has A, which no CRC accepts any more, and B is in the parity alone. The stripe is marked, so point 4 of [D42](../../docs/en/DECISIONS.md#d42-the-rebuild-at-a-read)
does not take a value by the CRC before, and a read fails: `KnownAckedLostData.cfg`, one lost write and a crash.

### Three histories, one image

A, B and C as above. The columns say what the *medium* holds after the step: D the data of X, P the value of X the parity encodes, the pair with its generation, W the
generation of the block of the bitmap of written chunks and that of the entries in its table. The bit of the stripe is set in both copies of the log from step 1 on.

*History 1, a write is lost.*

| Step | D | P | Pair | W | The contract allows |
| --- | --- | --- | --- | --- | --- |
| 0. The start | A | A | <A, A before>, 0 | 0, 0 | A |
| 1. B written: the log, the pair, the data, which **the drive loses** and still gives from its cache, the parity | A | A | <B, A before>, 1 | 0, 0 | A or B |
| 2. A sync: a flush, the publication, a flush, the ack | A | B | <B, A before>, 1 | 1, 1 | **B** |
| 3. C written: the old data read, B from the cache; the pair; a crash before the data | A | B | <C, B before>, 2 | 1, 1 | B or C |

*History 2, nothing is lost, the data is damaged.*

| Step | D | P | Pair | W | The contract allows |
| --- | --- | --- | --- | --- | --- |
| 1, 2. The same, and the data of B lands | B | B | <B, A before>, 1 | 1, 1 | **B** |
| 3. C written: the old data read, B; the pair; the data; a crash before the parity | C | B | <C, B before>, 2 | 1, 1 | B or C |
| 4. A table read only gives C to a read, and writes nothing | C | B | the same | 1, 1 | **C** |
| 5. The data of X is damaged, silently: bytes no CRC accepts | A | B | the same | 1, 1 | **C** |
| 6. A crash | A | B | the same | 1, 1 | **C** |

*History 3, with no table read only.* Steps 1 and 2 as in history 2; the pair of C, its data in the cache of the drive; the host restarts, and the drive keeps its power, so
from then on a read gives C. The flush of the resume makes C durable, and the data is damaged before X is settled. The same image under the same RAM of the table, and the
contract allows **C** alone.

**The last rows are one image**, the parity, the log and every generation included. The bytes in D are the same too: a damage may leave any, and whatever it left, the layer
above may once have written the same as A. The checker was asked for just this image with each obligation, and gave each history ([runs](#runs)), also where B is the first
write of the chunk.

**What it proves:**

- C is nowhere, so a read can give B or fail. B is right in history 1 and wrong data in 2 and 3. So no rule by which a resume, a read, a rebuild or a settle chooses does
  better than an error, with the format and the order as they are.
- Nor does a rule by what the driver saw earlier: till the crash, or the restart of the host, of step 3 the drive gives it the same answers in all three. Only something
  else on the drive or another order of the writes tells them apart.
- It is a limit we have already. [REQUIREMENTS.md](../../docs/en/REQUIREMENTS.md#where-data-is-lost-all-the-same) states it for damage in a stripe written at a crash,
  before its resync; 91 is the same image, the damage there from before and hidden by the cache of the drive.

**What it rests on**: a table that gives a chunk it cannot settle, read only ([D53](../../docs/en/DECISIONS.md#d53-a-table-read-only-writes-nothing-to-the-lower-device)) or
shut ([D50](../../docs/en/DECISIONS.md#d50-a-table-flushes-the-lower-device-before-it-reads-anything)), and the contract of a restart of the host, by which what the drive
gives then stays (the choice of 2026-12-17). With neither, only tables that may write and two crashes, the image of history 2 is not reached: `Control91Wrong.cfg`, run
whole, 19,479,361 states.

### For damage there is no way at all

Reasoned, not run; it says why the limit of REQUIREMENTS stands, and that no other place of the parity or number of copies would lift it, as long as some table gives a
chunk and writes nothing.

Take any format and any order of the writes of a rewrite. The writes land one by one, so there is a chain of images a crash may leave, from all old to all new, each
differing from the next in one place. On each a table that writes nothing has to give a value, as nothing is broken yet: the old one on the first, the new one on the last,
so somewhere the old on one image and the new on the next. Let the crash leave either of these two, the value be given, and then the one place they differ in be damaged.
That is one image, and only the old value is right in one history, only the new one in the other. Today that place is the data of X itself.

A lost write is another matter: a place that holds an older version can be told from a damaged one, if something on the drive knows that version. That is the way below.

## The ways

| Way | Closes | Price | Checked |
| --- | --- | --- | --- |
| R1, a limit below `strict` | nothing | nothing | the histories above |
| R2, the loss witness: a third, short CRC in the entry | all but a loss of the first write of a chunk, and but for the two histories with two parities below | 16 bits a chunk; no write, no flush, no read | in a copy of the slice, below |
| The old data written once more in place with FUA, before the pair | all but the discard of the histories below (reasoned) | a write with FUA and a wait more for each rewrite, so for `strict` alone | not run |

**91 is wider with two parities, 2026-12-25, 14:20**, found and run by the main tree (`SyncLostBeside.tla`, `KnownLostBeside.cfg`, `KnownLostBesideDiscard.cfg`, each in 20
to 40 thousand states with a constraint; the breadth came to it after 17,081,786). One write of chunk 1 is lost and published by a sync, so the parities alone give it, and
the cache of the drive hides it. One lost write and one crash then lose acknowledged data, a read that fails, no wrong data:

- 1 and 2 of its stripe are rewritten together, and the crash keeps the data of 2 and one parity of the two: one new, one old. Nothing gives 1, neither its new value nor
  the one acknowledged.
- 1 is discarded beside a write of 2: the parities count it as zeros before the clear of its bit is durable, and the crash undoes the discard.

Point 4 of D42 eased would not close these, nor the witness: it tells that a write was lost, and the value is nowhere any more. The parities durable before the data goes
over the old would, with m ≥ 2 (reasoned): the way weighed for 164 as well, so both are looked at together, after the commit of D68.

A read with FUA, past the cache of the drive, would show the loss, but Linux does not let one through
([RESEARCH.md](../../docs/en/RESEARCH.md#a-read-back-after-a-flush-measured-2026-12-21)).

**How likely it is**, by what D49 assumes, 0.03% of HDDs a year with a lost write, 10 crashes a year, 5 s from a write back to the flush after it: at most 5 × 10⁻¹⁰ a year
for a drive, taking every lost write to be written over while the cache still has it. A sector that does not read comes some 10⁷ times as often. What it costs then is a
read error of one chunk, never wrong data.

## R2, the loss witness

Checked in case it is wanted; not chosen. A term to propose with it: **loss witness**, the CRC, shortened, of what the slot of a chunk holds if its last write back was
lost. It accepts no data, unlike the CRC before.

**The rule.**

1. An entry has the new CRC, the CRC before and the loss witness, the version before the CRC before. Once the publication takes the CRC before out of force, that CRC
   becomes the witness: in RAM at the sync, and at a resume from the entry read.
2. In a stripe marked, a chunk with two CRCs in force whose data is what its witness tells takes a value rebuilt by either of the two. Such data shows that the write of the
   CRC before was lost and that the new data never came, so no table has given either of them from the device.
3. A block written for a neighbour keeps the witness of the chunk. A settle leaves none. The zeroing of a discard keeps the version discarded as the witness, as the slot
   still holds it: the first write after a discard then has one too.

**What it does not close.** The write lost is the first of its chunk: what the slot held before was never read, so there is no witness, and the read fails as today
(`W91First.cfg`). The damage of history 2 and 3 stays an error, as it should.

**What it makes worse.**

- *A sector that by itself goes back to the version of two write backs before* passes for the witness, and B is given after C, wrong data (the mutation
  `a-sector-goes-back-two`). No model has such a fault. Its like one version back is open today, as the CRC before accepts that data (`a-sector-goes-back-one`, on the slice
  as it is). Whether a drive does so is a question for the matrix.
- *A chance match*: of damage in that window, one in 65,536 passes a witness of 16 bits for the whole chunk, and then B may be given where C was. That is as the CRC before
  does today for each damaged sector.

**The room**, on paper; the widths are the user's to decide with 34. A sector of entries has 504 bytes beside its generation and its place
([D59](../../docs/en/DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks)). The main tree counted the
same day, with D67, that a rebuild tries many values a sector, and that a new CRC of 48 bits then keeps no rebuild at 10⁻¹⁵ a chunk, where 64 do. So:

| New and before, bits a sector | Third CRC | Chunks a sector, a block | Of the device, both copies | Left for a chunk |
| --- | --- | --- | --- | --- |
| 64 + 16 | none | 6, 48 | 4.17% | 32 bits |
| 64 + 16 | the witness, 16 bits a chunk | 6, 48 | 4.17% | 16 bits |
| 64 + 16 | in force, 16 bits a sector (R3) | 5, 40 | 5.00% | 32 bits |
| 48 + 16 | the witness, 16 bits a chunk | 7, 56 | 3.57% | 48 bits |
| 48 + 16 | in force, 16 bits a sector (R3) | 6, 48 | 4.17% | 32 bits |

With 64 bits the witness costs no room: 48 chunks a block are needed without it too, and 16 bits a chunk are left for the mark of D61 and else. One witness for a chunk is
enough where the slot is read whole: a hash of the eight CRCs before, compared with the same hash of the data read. It then says nothing where a crash tore the new data
inside the chunk, which is an error, as today.

**If it is ever wanted**, still to do: the copies, the sync and the change of the table, and the fault of a sector gone back to an older version, if the matrix takes it.

## What else could rest on the witness, 2026-12-23

Asked by the user the same day: if the witness goes into the format, what else could rest on it, above all whether it spares syncs. Looked at every flush and every write
with FUA of the protocol of D50 to D64; the two places where it comes in were tried in copies of the slice.

**What a witness tells, and what not.** It tells that a write never came. It does not tell why: a crash cut it, or the drive lost it. The flushes before an ack are there
for that second question alone, as after a crash a write not acknowledged may read as the old data, and one acknowledged may not. So no witness takes their place by itself.
It may take the place of a flush that only bounds how many versions can lie below (R3), or of one where something else tells the two cases apart, as the parities can (R4).

**Where the flushes are**, counted on 2026-12-13 with the driver of that day on a drive with no FUA, where each write with FUA is a flush too and several may share one
(`tools/write-cost.py`; 30 + 2, groups of 1 GiB):

| Cause | Rewrites of 4 KiB at random, 65,536, D = 0 | A rewrite in a row, 2 GiB, D = m |
| --- | --- | --- |
| Flushes in all | 241,317 | 9,986 |
| The CRC before the parity, FUA | 115,698 | 2,820 |
| The log, FUA | 82,052 | 566 |
| The CRC before the data, FUA | 60,311 | 4,228 |
| Syncs of crowded areas, two or three flushes each | 9,389 | 0 |
| Barriers, as many each | 0 | 1,268 |

The syncs of crowded areas go with [D61](../../docs/en/DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it): an area was pinned until a
sync wrote its trailing copies, which no sync does any more. What is left is nearly all writes with FUA, before the data, the parity and the first write to a clean stripe.

| Flush or FUA | What it is for | Does the witness spare it |
| --- | --- | --- |
| The barrier, a sync before a chunk is written back again | two CRCs, so no more than two versions below | yes, as a CRC in force: R3 |
| The pair before the data of a rewrite | no data below without its CRC | in part: R4 |
| The flush between the parity and the publication | the CRC before goes out of force only once the new data is sure | yes, with the parities: R4 |
| The flush before the ack | the ack is true | no |
| The two copies of the log before the first write to a clean stripe | the resync finds the stripe | no: a witness is found only by reading the entry |
| The second flush of `strict` before the ack (96) | a lie of the last flush | no, see [below](#seen-on-the-way) |
| A flush at a resume, FUA of a settle and of a repair | what is read is durable | no, and they are rare |

### R3, a third CRC in force in place of the barrier

**The rule.** While X is written back for the second time since the last publication, the third CRC of its entry is not the witness but the version before both, and in
force as the CRC before is, till the publication; a mark tells the two uses apart. So three versions may lie below, and only the third write back in a row waits for a sync.
The parity is written back as often as it comes.

**What it gives.** Of a row of write backs of one slot every third waits for a sync, not every second: half of the 1,150 to 1,310 barriers for 2 GiB in a row at 30 + 2 with
D = m, and of the 350 or fewer at D = 0. Under writes at random there were no barriers, as the syncs of crowded areas came first, one for 7 writes. Without those two writes
meet in one of the 17,476 stripes of 2 GiB about once in 165, and three once in 1,130 (simulated); but the pool of parity entries, once they are kept till a flush
([D56](../../docs/en/DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them)), asks for one every 512 stripes anyway.

**What it costs.**

- A CRC that accepts data has to be there for each sector, as a crash may tear a chunk: 16 bits a sector against 16 a chunk, so 40 chunks a block in place of 48, 5.00% of
  the device in place of 4.17% ([the room](#r2-the-loss-witness)).
- The slot serves one use at a time: while it is in force, 91 is open again for that chunk (`BarLostAckedThree.cfg`).

**Not worth its room**: the same is to be had with no bits. The barriers counted are those of parity slots, as each chunk of data was written once, and a parity needs none:
its stripe is in the log while it is written, so a crash has it recomputed, whichever version lies below. Tried in the model of the sync, with the two CRCs of the parity
told apart ([runs](#runs)). What it gives up is a part of a limit we have, damage in a stripe written at a crash. A chunk of data may wait dirty in the cache till the next
flush, as the user chose for it on 2026-11-15 ([TODO_OPTIMIZATION.md](../../docs/en/TODO_OPTIMIZATION.md#write-back-and-flushes)).

### R4, the pair of a rewrite with no FUA, its parities with the publication

Once the publication takes the CRC before out of force, that CRC, which D61 leaves in the entry, is itself the witness of the last write back. An order can rest on it.

**The rule**, for the rewrite of a chunk whose old data every parity on the device encodes, with m ≥ 2:

1. The pair and the data go at once, with no FUA, and with them the pairs of the parities, whose CRCs are known once the change is. The parities themselves are held back
   until a flush has covered all that. A mark in the entry of the chunk tells that it went this way.
2. A sync: a flush; the parities and the publication in one batch; a flush; the ack.
3. After a crash a chunk whose data no CRC accepts is rebuilt from the parities, which still encode the old data, by the CRC in force, as today.
4. New: the entry has the mark, the last publication took its CRC before out of force, and the data is what that CRC tells. Then the last write never came. If one parity
   gives the new data, that is taken. If every parity gives the old, the old data stands: an ack needs the parities durable, so there was none. Such a chunk is settled
   before a read of it returns.
5. "The last publication": the generation of the entry is above that in the table of the publication before, which
   [D57](../../docs/en/DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups) leaves untouched in the other
   group. What an older one took out of force was acknowledged, and point 4 is not for it. So a chunk in doubt is settled before its block of the bitmap is published again:
   after a crash the first sync waits for that.
6. Till that sync no other member of the stripe is written. A rebuild of another member tries the one written also as an unknown, and each parity by either of its CRCs, as
   the CRC of the member lost decides.
7. What a repair in place finds below it may be left as the loss witness of R2: a crash alone now leaves data with no CRC, and the write that repairs it, lost, would be 91
   again. Only for 91: with 91 a limit the point falls away, and the third CRC with it ([the second half in the models](#the-second-half-in-the-models-2026-12-24)).
8. The bit of the stripe leaves the log only once two flushes have succeeded since its parities were written, so at the next sync. Else a lie of the flush before the ack,
   with that clear on the medium already, leaves a stripe that looks clean with old parities, and damage of the chunk after it would give the old data (`S3Lie2.cfg` found
   it).

9. What went with no FUA is read back before anything rests on it: after the first flush one copy of each block of entries of the batch, before the publication has its
   generation; after the second, beside the place of the publication ([D63](../../docs/en/DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack)), the
   parities of the batch. What is not there is written again with all that is kept, as after a refused flush. Added on 2026-12-24, [below](#a-lost-cache-and-r4-2026-12-24).

The pairs of the parities may not wait for the second batch: a crash that keeps the publication and drops one leaves its whole block of entries stale, the image of 116.
Reasoned, as no model here gives the parity an entry.

**The case point 4 is for**, found by the model checker with that point taken out: B is written over A, the drive loses the data of B, the first flush is good, a crash
keeps the publication and drops the parities of its batch. A was acknowledged and is whole, in the data and in both parities, and nothing accepts it. It is the image of
finding 103, which D61 answers by waiting for the parity.

**What it gives.** The waits before the ack of a small rewrite, the log left out:

| Order | Waits |
| --- | --- |
| D61: the pair with FUA, the pairs of the parities with FUA, a flush, the publication and a flush | 4 |
| Point 1 alone: a flush, the parities and a flush, the publication and a flush | 3 |
| R4: a flush, the parities with the publication and a flush | 2 |

Without the parities that is the order D61 has for a first write, which was [measured](../../docs/en/RESEARCH.md#the-price-of-d61-and-of-the-read-back-measured-2026-12-23):
2.5 ms to the ack on the NVMe drive against 6.1 for a rewrite, 5.4 with 32 at once against 2.5; on the HDD 33 against 33, and 410 against 486 with 32, as there the way of
the head counts, not the flushes. The FUA of the parities, in none of those numbers, goes too. Under a stream of small rewrites no write back has a FUA left but that of the
log. It closes 114 where it applies.

**What it does not cover**, and then the order of D61 stays: m = 1; a stripe with a member deferred; and a stripe with several members to write at once, as a rewrite in a
row past an interleave unit has, 512 KiB by default (up to that it is in each stripe once), where one flush for a batch of pairs is the way
([TODO_OPTIMIZATION.md](../../docs/en/TODO_OPTIMIZATION.md#write-back-and-flushes)). By point 6 a second write to a stripe forces a sync: under writes at random over 2 GiB
at 30 + 2, about one in 170, by the odds of two of them meeting in one of its 17,476 stripes.

**What it gives up**, never wrong data:

- The first flush lies and a crash comes before the second ends. The pair is gone and the table may be there: then the whole block of entries is stale, 56 chunks, those
  nobody wrote among them (`RestLie.cfg`). D61 loses the chunks being written there (`KnownLieData.cfg`), and a whole block at a first write back only (`PlainRestLie.cfg`).
  A rule of the resume keeps the chunks at rest, tried [below](#a-lost-cache-and-r4-2026-12-24).
- The flush before the ack lies over the parities, and the next rewrite of the chunk rests on them (`S3Lie2Lost.cfg`). At `strict` the pair goes with no FUA only once two
  flushes have succeeded since the parities were written, and then a lie of that flush loses nothing (`S3Lie2Strict.cfg`).
- Nothing in the damage a stripe stands at a crash, which I had here as a price: from the write of the data to that of the parities these encode the old data in D61 too, so
  the chunk written is an unknown there as well, and two more members damaged are three unknowns for two parities in either order (reasoned, after the review of the main
  tree).

After a crash the first sync waits for the settles of point 5, and the stripes of the last two syncs are recomputed, not of the last one.

**Not checked.** The neighbours in a block of entries beyond the three steps the slice has for them; the change of the table, which has to hand over that parities are held
back; the entries of the parities; its price with the parities, on a drive.

**Taken further, not run**: the pair, the data, the parities and the publication in one batch under one flush, the least there can be ([the
sources](K10i-lower-bounds.md#3-the-least-number-of-durable-writes-for-a-write-and-for-a-read)). Data that agrees with every parity and is not what the witness tells would
then have to be taken with no CRC of its own, the form that finding 100 refuted for want of a witness kept through a discard. One lie of that one flush gives the old data
after an ack, with no error, where R4 stands it. So for `optimize` at most.

### A lost cache and R4, 2026-12-24

Looked at again when the user leaned to R4 as the basis. Two things the first round had not run:

1. **R5, a finding: a block of entries has 56 chunks.** With R4 the pair is in the cache of the drive alone till the first flush. The cache lost there with nothing told
   (115), the flush succeeds, the table takes the new generation, and the block below is stale: a read of all its chunks fails, also of those nobody has written for years
   (`RestCache.cfg`). D61 has the same today, at a first write back (`PlainRestCache.cfg`): so it is one of the design as it stands, to get its number in the main tree. 116
   is its kin, there the drive tells. R4 without a remedy makes it that of every rewrite.
2. **The cache lost twice** gives the old data with no error: first with the data of the write, then with the parities of the second batch, a place of the publication on
   the medium by then. Point 4 finds the old data in every parity and lets it stand, though a flush had acknowledged the new (`S3CacheTwice.cfg`). Two faults of one cause,
   against point 2 of [D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands), which D61 stands (`SyncCacheLostTwice.cfg`, whole, with a chunk
   written before; `PlainCacheTwice.cfg` here).

**Point 9 closes both.** The read back is no blind one here: the cache is gone, so what is read comes from the medium (D63). The chunks at rest stay (`RestCacheBack.cfg`),
the cache lost twice gives nothing wrong (`RestCacheTwiceBack.cfg`), and with one loss of it R4 now loses nothing at all, also of the chunk written: what the first batch
lost, the parities of the second give (`RestOwnCacheBack.cfg`). D61 loses there what a flush acknowledged, 115, a limit below `strict` (`RestOwn61Cache.cfg`). The price:
for a small rewrite at m = 2 three blocks of entries and two parities read back beside the one place read today, in two rounds, each beside the other reads of its round.
Not measured.

**A lying first flush** no read back sees, as the cache answers. A rule of the resume was tried for it (`former`): of a block whose copies are both behind the table, but
not behind the table of the publication before, an entry still counts for a chunk that publication had, if its data passes and a parity gives the same. Then the chunks at
rest stay (`ForRestLie.cfg`). It costs nothing in ordinary work. Whether it is wanted: a lie is not what `balanced` guards against.

**R6, a limit: both flushes of one sync lying** gives the old data with no error, in D61 as in both halves of R4 together (`PlainLieTwice.cfg`, `S3LieTwice.cfg`): the
medium is then as a crash right before that sync leaves it, so nothing on it can tell. Not with the first half alone, which has a flush more between the pair and the ack.
It is a part of finding 134 of the main tree, which ran every pair of twelve faults with one write and a crash, asking for wrong data only: 75 of 78 pairs give none in D61,
76 of 78 with the first half, 89 of 91 with it at `strict`. Each that breaks has the last flush of a sync lying: with the write of the data lost or the cache lost in every
order, with the first flush lying too in D61 alone. The models have no split of the publication (96), which should close it at `strict` (reasoned).

### How much it changes

Measured by definitions, comments left out, on 2026-12-24 at 02:07. The scale is D61 when it came (dbb040d): 139 lines of 506 in the slice, 20 definitions new and 36
changed of 120.

| Model | The first half with its form for `strict`: lines written, definitions new, changed | The second on top of it |
| --- | --- | --- |
| The slice, with two parities | 85 of 631; 19; 28 of 158 | 48; 4; 26 |
| The sync, with two parities and their entries | 178 of 496; 29; 43 of 134 | 56; 5; 28 |
| The copies, with the lost cache and the lying flush as faults | 83 of 496; 21; 16 of 122 | 81; 13; 31 |
| The change of the table | 13 of 96; 3; 5 of 26 | 2; 0; 2 |

About two thirds of the lines of the sync are the second parity and the entries of both, which that model did not have.

The two halves:

- **The first**: the pair, the data and the pairs of the parities with no FUA; a flush; the parities; a flush; the publication; a flush. Three waits, not four. It takes
  points 1, 3, 6 and 9 of the rule, no bit of the format, and has no point 4, so none of what that brings (`nofua`). 91 stays, a limit as today.
- **The second**: the parities with the publication. Two waits. It takes points 2, 4, 5 and 8, the mark and the table of the publication before.

What it touches, by the decisions:

| Decision | What changes |
| --- | --- |
| D61 | points 1, 6 and 7 for a rewrite R4 covers; point 5 has a second reason to settle. The rest stays, and its order stays whole for m = 1, a stripe marked, one with a member deferred, and several members at once |
| D42, D67 | the member written is tried as an unknown too; a value for a chunk in doubt by the parities |
| D55 | the bit of a stripe leaves the log one sync later; closes 98 |
| D57, D59 | a resume reads the table of the publication before, which it has read already, for point 5 |
| D62 | the block written again before its generation is published: now for rewrites too |
| D63 | point 9; at `strict` its point 2 has the parities in the second batch |
| D65 | point 2 for a rewrite too: a pair that went with no FUA may be dropped by the refused flush of a suspend, and the next table takes its CRC from the kept entry (the review; `table-pair-of-a-rewrite-not-handed-over`). The parities held back are not handed over, as the stripe is in the log |
| The format | the first half nothing; the second a mark, one bit a chunk. The 16 bits of the witness only if 91 is to be closed too (R2) |

What there is to do in the models, estimated from the same count of D61 (113 lines of the sync, 222 of the copies, 12 of the change of the table): the sync most, as it has
one parity and R4 needs two; the copies less, as a pair with no FUA is there for a first write back; of the bitmaps and the change of the table little. The driver has none
of D54 to D67 yet, so R4 is written in place of a part of D61, not over it.

### The first half in the models, 2026-12-24

The user's word: R4 as the basis, the first half checked and then the second, in `model/` of this tree. The order, for a rewrite in a stripe at rest with m = 2 and no
parity deferred:

1. The old data and both parities are read and verified, and the new parities computed. So their CRCs are known, with a CRC that is not linear too (34).
2. In one batch, no FUA: the pair of the chunk, its data, the pairs of the parities.
3. A flush. One copy of each block of entries of that batch is read back. What is not there goes again with all that is kept, once, and then the sync fails.
4. The parities; a flush; the publication, with the generations of the parities too; a flush; the ack.

And the rules that go with it. The one in bold a run found, the others were reasoned as the text was written, and each has its control:

- Till the flush of step 3 no other member of the stripe is written. One written after it goes in the order of D61, and the entries that went ahead of the parities are
  written again with them, as they are of no parity that will be.
- The generation of the entries of the parities is not published while the parities wait: it would take the CRC that accepts them out of force, and a member whose write was
  lost could not be rebuilt after a crash.
- **After a crash a member whose data no CRC accepts is rebuilt and written in place before another member of its stripe is written.** Else a second crash between that
  member and the parities leaves neither. The slice, with one chunk, could not show it.
- In a stripe marked a rebuild tries the members that pass their CRCs as unknowns too, as far as the parities go. That closes a limit of today at m = 2: a write of one
  member lost, and a crash that caught another one written.
- Entries zeroed after a discard are read back after the last flush, so that a sync leaves no block behind that nobody has looked at, neither to its next one nor to the
  next table.
- The pair of a rewrite is handed over to the next table as that of a first write back is, and so is the wait: until its first flush the next table writes neither another
  member nor the parities anew (123, found by the model of the change of the table with the second half, where one refused flush is enough). In the first half it takes two,
  as the sync that covers a batch never serves the suspend; without the CRC of the pair handed over two refusals then give wrong data with no error,
  `TableBatchRefusedTwice.cfg` of the main tree.

It takes nothing from the format. Between the pair and the table that tells of it there are two flushes, so a lie of the first does not cost the neighbours their entries,
as it does with the second half.

**Its size** was told too small, 20 lines of the slice: the table [above](#how-much-it-changes) has what it is.

The main tree found one control that no configuration could catch, `sync-batch-beside-another`: AckedGiven asks only of a member with one value allowed, while one whose
rewrite a crash has cut has two, the old and the new. Where neither a write of data is lost nor a flush refused Given asks of every member, and it is asked there now, in
six of the configurations. With a write of the data lost the gap was the same, and wider: the control of the main rule of the second half passed whole in the sync. So
`model/SyncGiven.tla` extends the model of the sync with what it could not ask: every member given but for 91, every member given by a kept entry too, and no CRC in RAM of
a parity of nothing, the control of reading the parities first (`sync-batch-over-unread-parity`). The slice had a gap of the same kind: AckedAvailable asks only once a
flush has covered a write of the run, so never for the data of the start, durable since before it. `model/SliceGiven.tla` asks always. It found the discard over a chunk in
doubt in the second half within 14 seconds.

### Three writes, 2026-12-24

Found at 11:05, when the loss witness was looked at again: not one of the 107 configurations of the first half had more than two writes or discards, nor a table read only
beside a lost write, and those of the sync with a fault had either no discards or one member written. So a discard, a first write and a rewrite in a batch was in none of
them, nor a discard of a member that a crash had cut. The drafts of the evening before had both planned (`S3Three.cfg`, `S3LostThree.cfg`, `S3LostReadOnly.cfg`); they were
dropped when the rule went over to `model/`. "Checked whole", as this session told the user at 07:50, was so for two writes only.

- **A hole in the first half.** `SyncGivenThreeWritesDamage.cfg` breaks `Given` at 788,380 states: a member is rewritten in a batch, a parity is damaged, a crash keeps the
  data and drops the pair; the member is discarded, which ends the wait for its repair; the other one is written; a second crash has the first back, as the clear of its bit
  was not durable, and there are two to solve for with one good parity. A read fails of data that a flush had acknowledged, by one fault and two crashes, against point 1 of
  D49; never wrong data. With nothing damaged `SyncBatchThreeWrites.cfg` breaks `OutAfterData` at 78,319. The order of D61 has it not: there the pair goes first with FUA,
  so no crash leaves such a member (reasoned). The rule is in point 6 [below](#r4-as-two-decisions-2026-12-24), the same as for a chunk in doubt in the second half.
- **A question too strong.** `Restored`, on which `OutAfterData` and `CrcKept` stand, took a discarded member for zeros only, where a rebuild tries its data below too
  (D67). It broke falsely with two written members and a discard, which no configuration of the batch had.
- **The model of the table had no repair of a member.** Its `Worker` did not have `Mend`, so once a crash had cut a batch it stood still as soon as something waited for
  that repair, and showed it as no failure. `TableBatchClean.cfg`, `TableBatchHandedOver.cfg` and `TableBatchRefusedTwice.cfg` have a crash each and are to run again;
  `TableBatchReadOnlyCrash.cfg` is new.
- **Which other act takes from RAM what is waited for**, by reading, asked by the main tree. The wait for a repair is no mark: it is read off the device, so a reload, a
  removal or a restart cannot drop it, only the bit could, by a discard. A stripe let go after refused flushes drops the wait for the pair of its batch (`held`), and if the
  flush after that is refused too another member may be written beside it: the fourth refusal, past what is owed, but in the driver the member had better wait for a sync
  there as after a failed write. A write from above over the member waits for its repair by itself. In the driver alone: the pool of parity entries, whose held ones can no
  longer be written back to free it, so with all of them held a sync has to start; write zeroes over whole chunks, which is a discard; D changed while the table runs; a
  reload to another level.
- **The block that the parities share: D68 by its letter loses data with no fault (138).** Found at 11:41, asked by the main tree where else the entry of a parity may say
  something else than the parity below. The model of the sync gives the entry of each parity a block of its own; in the format 56 parities of 56 stripes have one, with one
  generation. One write, one crash: the crash keeps the data of a batch and the pairs of its parities and drops the pair of the member, which now only the parities give, by
  their CRC before, in force as the generation of their block is above the table. Another stripe with its parities in the same block is written, the block goes with the
  next generation, a sync publishes it, and the CRC before is out of force for all 56. The parities pass nothing, and the old data of the member, acknowledged by a flush,
  is gone. In a copy of the main tree's model with that one step added (`mk_neighbor.py`, `bu/nb`) `Given` breaks at 7,824 states within a second. D61 has the same step and
  loses nothing by it, as there the pair goes first. *The rule*: a parity whose stripe the table found in the log keeps both its CRCs in force until the resync has written
  it, whoever its block is written for; by the mark of D61, which the entries of chunks have for just this. Holding the generation of the block back would do too, but its
  55 other stripes would keep their bits in the log as long. So mended, with no fault: one write and a crash pass whole, 146,699 states, with a flush from above and both
  values 938,081; two writes or discards and a crash, and two writes and two crashes, are not broken in 280 s, 3,064,421 and 2,795,639, not whole. The main tree has the
  step in its model, `Shared`, with `SyncShared*.cfg`, and two things more: both CRCs stay in force in every stripe marked, one marked by a refused write of the data among
  them; and a sync may leave the generation of that block as it was, for a parity of another stripe in RAM only, and then the bit of our stripe stays in the log (98). The
  second half does without the mark: it takes a parity by its CRC before also out of force. With the generation published over our parities no read is lost, 637,917 states
  whole; with the mark `SyncJointShared.cfg` passes whole, 908,146.
- The main tree makes a grid of every situation with every single fault, and every older configuration again with the batch on, at both levels, so that what an older one
  has, three writes, tables read only, restarts, meets the batch without either of us choosing the cases. What no older one has either is counted by pairs of conditions: of
  the sync above all two crashes with two members written, which is why neither 124 nor this hole could be seen there before.

### A repair that the drive loses, 2026-12-24

Found at 12:01, by asking of each step what its model takes for sure: a repair in place could not be lost in the model of the sync, where a settle can, and in the copies a
repair too. One lost write and two crashes then lose data that a flush had acknowledged (`LostRepairTwo.cfg`, `GivenBut91` at 16,088 states):

1. a member is rewritten in a batch; a crash keeps its data and the new pair of one parity, and drops the rest;
2. it is repaired in place, and the drive loses that write and serves it from its cache; nothing can show that;
3. another member of the stripe is written, and the pairs of the parities go again, with the newest CRC that RAM has as the CRC before: that of a parity which was never on
   the device;
4. a second crash drops the new parities and the repair. The parity below has no CRC now, and one parity is left for two members.

In the order of D61 nothing hangs on such a write, as the member is settled to the new value, which lies on the medium already. So the rule is owed: **the CRC before in the
pair of a parity is that of the parity on the device**, told by reading it where two are in force. The main tree had found it an hour before by the question of the member
at rest and had put it aside with that question. It costs two reads for a stripe that is resynced or written after a crash. The script is `mk_lostrepair.py`, the copies
`bu/lr`, `bu/lrp` with the rule, `bu/lrall` where any write in place may be lost.

### Order A: every pair before the data, 2026-12-24

Asked by the main tree at 12:10: is there a reason for the data to go with the pair? **There is none at three waits.** The data went there because R4 was drawn for two.
When it was cut into halves the first half kept that batch, and nobody asked whether three waits still need it. They do not:

1. the pairs of the chunk and of its parities, both copies of each block, a flush, one copy of each block read back;
2. the data and the parities, in no order, a flush;
3. the publication, a flush, the ack.

It has the waits and the writes of the first half. But the pair is durable before the data, always, so no crash leaves a chunk without a CRC, and nothing hangs on the
parities, their entries, the CRC before in them, the generation and the bits of their block, or a repair: 124, 137, 138, 141 and the bit of a parity slot have no place to
happen. It holds with one parity too, and for several members of a stripe at once.

What the first half has and it has not: after one loss of the cache, or a lie of the flush over the data, the parities still give the data, as they go after it. Here both
are under one flush, as in D61 today. A read back of both after that flush would tell the lost cache.

- **With FUA on the pairs** it is D61 with one wait less and nothing given up. **With one flush for a batch**, faster on the NVMe drive, a lie of that flush costs what 114
  does, on every drive and not only on those with no FUA; so it is with the first half.
- **At `strict`** it is six waits by our count, where the first half has five and D61 seven. The five rest on the parities after one lie, and bring the rules for after a
  crash back.
- **The second half on it**: the data, the parities and the publication under one flush, two waits. But then every crash may leave old data under a new table, not only one
  with a lost write, and what decides rests on the parities again.
- What has to stay as in D61: the pairs, the flush, the data and the parities are one write back, which no sync cuts, else a publication takes the old CRC out of force over
  old data; and a parity written since the last flush is not written again before one.

**In the model.** The main tree made it from the text of the first half (`variants-r4-orderA/model`), with none of the rules for after a crash; from here came, as patches
over it (`orderA-members.patch`, `orderA-crash.patch`, `orderA-strict.patch`; the makers `mk_A3.py`, `mk_A4.py`, the copy `bu/A4`):

- one write back for any set of members of a stripe at rest, a first write among them or not; a stripe that is not at rest goes the way of D61;
- a crash amid the pairs, some on the device and some not, which no text had: the step made them durable all at once;
- a restart of the host amid it, and amid the write of the parities, one sent and the other not;
- `strict`: the parities wait for the flush over the data, six waits by our count.

With one write the clean text and the one before it give the same 11,509 states.

| Control: the order without | Caught |
| --- | --- |
| the read back after the flush over the pairs (121) | `OutAfterData`, 62 states |
| the write back in one piece: a sync takes the new CRC into the table before the data | `OutAfterData`, 18 |
| the wait of the parities at `strict`, one flush lying | `OutAfterData`, 13,036 |
| the wait for a flush before a second batch over the same parities | `ParityKept`, 859 |
| both CRCs of a parity in force while it waits, its block written for another stripe (the other half of 138) | `ParityKept`, 28,423 |

`ParityKept` is new: the first crash leaves every parity with a CRC in force that accepts it. It needs no fault to be seen, where the questions about the data need one; the
same control on `SyncShared.cfg` was not caught, 674,200 states whole.

**What is owed by the order, and what by two parities whatever the order.** On the way more rules were needed: 138 whole; the bits of the parity slots by slot (143); and in
a rebuild of a stripe marked every other member tried as an unknown, one with a clear bit too (144, "U"), which makes 137 needless. To tell whose they are, D61 with two
parities was made of the same text, no stripe ever at rest, so that every write goes its way. One rule at a time taken out of both, a write of the data lost, `GivenBut91`
(`mk_A5.py`):

| The rule taken out | Order A | D61, two parities |
| --- | --- | --- |
| both CRCs of a parity in force while its stripe is marked (138) | 54,237 states | 83,347 |
| a member with a clear bit as an unknown (144) | 24 steps, at random | 11,603 |
| a member that passes as an unknown (point 7) | 18 steps, at random | 18 steps, at random |
| the bits of the parity slots, held back with their block (143) | 17 steps, at random | 16 steps, at random |

Both orders break in each, so all four are owed by two parities and not by order A; 143 with one parity too, by a run of the main tree. The first two were found on narrowed
walks, `SyncNarrow.tla`: the lost write first and acknowledged, the crash after the second write. **By name order A owes two things beside D61: the read back (121), where
the pairs go with no FUA, and that no sync cuts the write back.**

**Order A beside D61, question by question**, both with two parities and all these rules in, of the one text of the second round (`variants-r4-orderA2/model`, `mk_A6.py`).
Walks at random: one member never written, two writes or discards, two crashes, one fault; 15 seconds for each question and order, 600 to 3,500 histories a second. A cell
is "A / D61", the steps of the history that broke it; "-" where nothing broke.

| | `NoSilent` | `StatusKept` | `FlushKept` | `AckedGiven` | `GivenBut91` | `OutAfterData` | `CrcKept` | `ClearAfterParity` | `ParityKept` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no fault | - | - | - | - | - | - | - | - | - |
| a write of the data lost | - | - | 27 / 23 | - | - | 25 / 27 | 25 / 27 | 24 / 24 | - |
| a write of a parity lost | - | - | - | - | - | - | - | 24 / 25 | 15 / 15 |
| a chunk damaged | - | - | 5 / 5 | 13 / - | 13 / 18 | 5 / 5 | 5 / 5 | 5 / 5 | 12 / 12 |
| a parity damaged | - | - | - | - | - | - | - | 12 / 12 | 12 / 12 |
| a request refused | - | - | - | - | - | - | - | - | 16 / 10 |
| a flush lies | - | - | - | - | 17 / 16 | 11 / 24 | 11 / 24 | - | 11 / 15 |
| the cache lost | - | - | 27 / 27 | 26 / 20 | 13 / 13 | 25 / 25 | 25 / 25 | 24 / 23 | 12 / 23 |
| a write misdirected | - | - | 24 / 17 | - / 27 | 21 / 26 | 24 / 17 | 24 / 17 | 24 / 30 | 9 / 9 |

Two cells differ. A chunk damaged, `AckedGiven`: order A broke in 13 steps and D61 not in 15 seconds; it is the limit of the requirements again, a chunk damaged in the
stripe a crash has just cut, and in a smaller model both break, A at 2,755 states and D61 at 2,457 (`NDamage.cfg`). A write misdirected, `AckedGiven`: D61 broke in 27 steps
and A not in 65 seconds, which was not followed further. **So nothing was found that D61 keeps and order A loses.** A walk at random that breaks nothing proves nothing by
itself; it is here to find a difference, and the whole runs are for the rest.

**Three members** (60 seconds each, both orders): nothing broke with no fault and two crashes; with a write of the data lost, one crash or two, one member never written,
the block of the entries shared; with a chunk damaged; with a parity damaged or lost. With a fault of the data no more than one member was written between two flushes
there, as the other case is a limit of the requirements already, "Damage in a stripe written at a crash, before its resync": two members under way at the crash and a third
one lost. Narrowed to it both orders break, A at 20,927 states and D61 at 17,845 (`NWide.cfg`). One write back for several members makes it no worse: D61 gathers their
changes in one parity entry as well.


**One more write and one more crash.** All 98 configurations of the sync and of the change of the table, each with one more of both, at random, 30 seconds each
(`mk_A7.py`). One broke, and not by order A: `SyncLostRestart.cfg`, `Given`, 19 steps, the same history in both orders. It has one parity with no entry, so every write
there goes the way of D61, and with two writes the question is too strong: two members under way at the crash, one of them lost. Of a refused flush over the pairs these
walks say little: 35 of the 98 refuse a flush, but that text refused the one over the pairs under a word of its own (`fua`), which 4 of the 98 name. In the table above all
nine configurations of the row "a request refused" name it.

**The copies of the metadata in the order of A.** Written here (`mk_copiesA.py`, the copy `bu/CA`, the patch `orderA-copies.patch` over `model/Copies.tla`), asked for by
the main tree at 13:09:

- a write back of chunks at rest: both copies of the block with no FUA, a flush, one copy read back, once more if it is not there, then given up; only then the data. At
  `strict` a flush after each copy. In a stripe marked the pair goes with FUA, as in D61; and with `ByFua` everywhere, should a level ever want that;
- what the batch of the first half needed is out, with what the parities gave a chunk with no CRC: `Kept` is asked again, no chunk is ever left with no CRC of its data;
- the bits and the table of the generations are one publication (D64), of which a crash leaves the one or the other whole. Until now they were chosen apart, and four breaks
  of the grid in the morning were of that alone. A refused flush may drop the publication too;
- at `strict` a discard waits for the parity that waits for its flush, and the sync holds the block meanwhile, in a stripe marked too. So my module `CopiesGiven.tla` has
  nothing of its own left but the value open after a restart, and nothing broke without that.

**A known limit is gone with it, where the stripe is at rest.** A first flush of a sync that lies, with a crash, cost chunks nobody had written (121,
`KnownCopiesLieFirst.cfg`), as the pair of a first write back lay in the cache under that flush. It has a flush of its own now, and the same question passes whole
(`CopiesLieFirst.cfg`, 93,204 states). In a stripe that a crash has marked a first write back still goes with no flush of its own, and there the limit stays:
`KnownCopiesLieFirst.cfg` asks it with a second crash and breaks `KeptAtRest`. A pair of a stripe marked under the same flush as all the others would end that too. A lie of
the flush over the pair itself leaves the chunk being written with no CRC, and its neighbours with theirs (114, `KnownCopiesLieLead.cfg`, `CopiesBatchLieLead.cfg`).

| Configurations | Whole, with their states | Not whole, not broken in the time they had | Not run |
| --- | --- | --- | --- |
| In the new order: `CopiesBatch*`, `CopiesLieFirst` | CacheLost 1,303,348; FuaRefused 32,012,544; FuaRefusedNew 9,390,545; Lie 323,880; LieLead 764,728; LostCopy 1,891,400; LostData 1,134,505; New 321,746; Old 181,617; Refused 2,447,106; Reload 4,710,265; Restart 625,999; ThreeWrites 15,414,299; Unread 373,536; LieFirst 86,244 | - | - |
| The level `strict`: `CopiesSplit*` | BatchLie 415,160; CacheLost 594,472; CacheLostRestart 103,500; Lie 109,671; LieCrashes 6,813,917; LieDiscards 36,413,228; LieNew 3,792,019; LieRestart 8,533,723; LostCopy 1,625,628; New 238,176; Refused 1,769,722; RefusedCopy 3,952,267; RestartLostCopy 31,615,184; RestartMisdirected 137,719,853 | - | - |
| Whether they come to rest: `CopiesRests*` | no fault 124,456; Both 189,524; Cache 71,574; Damage 58,206; Fua 82,355; Lies 26,943; Lost 67,103; One 34,305; Refused 157,154; Restart 58,378; Strict 154,065; StrictNew 2,606; Unread 90,248 | - | - |
| Situations the main set did not reach | BothCrashes 34,374; BothData 4,351,392; BothStrict 469,207; BothZeroTwo 339,357; CacheMarked 379,084; CacheTwiceNew 395,923; DiscardsTwo 213,647; FlushStrict 822,568; FlushZero 256,365; LostThree 464,651; OlderDamage 124,261; OlderTwo 216,536; Open 530,817; OpenDataUnread 1,902,545; OpenFlush 1,704,877; RedoReload 1,390,155; RestartLost 369,472; ShutLost 4,152; ShutLostCrash 20,699; UnreadBoth 105,774 | - | - |
| Known faults | LieFirst, breaks `KeptAtRest` as expected; LieLead, breaks `Kept` as expected | - | - |
| Small ones for a control | BesideRefused 31,978; DroppedPair 69,724; LostBesideRefused 146,322; OlderAlone 18,675; OpeningOne 850,574; PairLostTwice 1,908,954; UnreadRefused 177,589; ZeroLost 35,683 | - | - |
| The older ones, now in the new order too | AskBoth 472,851; AskCache 472,567; AskFua 228,011; AskLostCopy 55,877; AskRestart 58,378; AskStrict 653,289; AskTwo 213,647; CacheLost 3,195,307; Damage 19,935,517; Fails 19,997,453; FuaRefusedNew 9,463,564; FuaRefusedOld 5,790,023; LastFlush 5,433,626; LieCrashes 640,881; Lost 5,918,405; LostAck 6,497,941; LostCopy 6,102,558; LostDiscard 731,864; LostFails 9,952; LostNew 821,669; MisdirectedData 15,293,752; MisdirectedLead 8,952,369; MisdirectedTrail 8,952,369; New 173,434,875; OldEntries 304,746; OneCopy 865,509; Opening 7,644,406; PairMarked 535,136; Refused 16,074,749; RefusedBoth 3,689,457; RefusedCopy 2,828,534; Reload 3,103,071; Restart 117,098,780; ShutDamage 105,524; Two 39,716,248; Unread 2,758,448; UnreadLead 2,577,908; ZeroRefused 2,662,650 | - | - |

110 of the 110 are whole, or break as they should. Of the 60 controls 60 are caught on the last text.

**The copies gone through once more, 2026-12-24, 17:00.** The main tree had found two errors of the model of the sync by reading: a flush refused where hardly any
configuration allowed it (145), and a flush the driver does not make, which hid what a missing rule would have cost (146). Both questions asked of the copies found one
each:

- *Flushes too many.* The sync of the copies always flushed three times. `cache_sync` flushes a second time only where it has published something and a last time only where
  it has sent something. So after a sync that holds the block back for a parity still in RAM, every one of a write back at `strict`, or that finds nothing new, the model
  made durable what the drive may still drop, and a first flush that lied was put right by the next. So since D48, in the order of D61 too; the slice, the sync and the
  bitmaps leave these flushes out. Now the copies do as well (`mk_copiesB.py`). All 62 configurations again, a minute each: nothing broke (147).
- *A fault no configuration allowed.* A write with FUA was refused only where the pairs go with FUA at rest too (`ByFua`), where none waits for a flush; and one elsewhere
  only while nothing of our block was under way. A pair dropped while it waits for its flush could not come up. It can now, in `CopiesBatchFuaRefused.cfg` and
  `CopiesBatchFuaRefusedNew.cfg` (148).

**Every condition of the module has its control, or another model has it.** Three were added first: a chunk written back twice before a flush, a pair that is missed twice,
the block with zeroed entries not read back. Of seven more that showed none, four have one now: the flush from above completed while the parity waits; the entry being
written with the mark that both CRCs count; a rebuild in a stripe marked by a block of which one copy alone reads (point 4 of D42), which takes three faults to show, two
refused writes of one copy and the other unread; the generation of an unread copy not counted (D55), which gives wrong data after two faults of one bad area. Three belong
to other models and are held there: a discard waits for the parity entry (`sync-discard-drops-the-parity-entry`), a resync for the clear (`resync-before-the-clear`), a
write back for the repair of its old data (`old-data-not-rebuilt-first`).

**What RAM holds for settled and the device does not, 2026-12-24, 17:30.** Asked of the model of the sync by reading, then of the copies. It gave two errors of the
protocol, both in the order of D61 as well:

- *A parity whose block is held back* (150). A sync that leaves the generation of the block of the parities as it was, as the parity of another stripe is in RAM only, ended
  with both CRCs of ours still in RAM, though it had been written and flushed. If the drive has lost that write, the old parity passes by the CRC before, and the next one
  is computed from it: a parity of nothing with a good CRC, which nothing finds again. One lost write: `ParityOfData` at 12,721 states with one parity, 47,557 with two;
  without the shared block whole. No acknowledged data is lost by it alone. The rule, the main tree's, shorter than the one tried here (`parityfresh.patch`): once the first
  flush of a sync has covered a parity, RAM has its new CRC alone, published or not.
- *A write of the block that failed* (152). Two chunks of one block. The drive loses the write of the data of the first, generation 1; the block goes for the second with
  generation 2, and the write of its data is refused, so 2 is not published (D61, point 10). The next sync publishes 1, and RAM takes the first for settled; on the device
  its entry has generation 2, above the table, with both CRCs in force. The block is loaded again, and **the old data is read with no error**; no crash is needed. One lost
  write and one refused, two faults of a dying drive, against point 2 of D49. `CopiesSound` within a second at random, 107,561 states in breadth. The rule: the next sync
  writes such a block again before its first flush, with a new generation and the mark for the chunks in doubt, and publishes that one. New, as two copies of one generation
  must never differ: which of them a load takes would be chance. Asked of the slice (`SameNewest`, `SameEntries`, 148 configurations, 10 seconds each at random), that
  showed one such tie, after refused writes, `SliceBatchRefusedTwice.cfg`; in the copies there is none (`NoTie`). The question that shows it with one fault is
  `SettledBelow`: where RAM has one CRC of a chunk and owes no write of its block, a load takes no other. Without the rule 24,101 states; with it whole, 31,978
  (`CopiesBesideRefused.cfg`), and with the lost write 146,322 (`CopiesLostBesideRefused.cfg`). It is asked now wherever `Kept` is.

The main tree found a third beside them (151): after a crash RAM knows two CRCs of a parity and not which of the two is there, and the resync gave the newer as the one
before. A parity that never came then left the one on the device with none. With two parities, one lost write and a restart of the host it loses acknowledged data. The CRC
before is that of the parity read.

*The question turned round*, what does the model know that no table can, gave an error of the model of the sync (153). A table opened after a restart of the host knew that
the publication of the one before lay in the cache of the drive only, and published it again, with a flush the driver does not make. Without that knowledge 13
configurations with a restart: none broke, 3 of them whole (11,536, 296,308 and 419,163 states), 10 in 40 seconds each.

The same of the stripe: `MembersBelow` and `ParitiesBelow` ask of the chunks and of the parities what `SettledBelow` asks of the copies. All 136 configurations of the sync
and of the change of the table, 10 seconds each at random: none broke. The grid (`bu/GR`) asks them wherever its fault leaves them true, with `ParityRight`, that a parity
RAM has at rest is the one of the chunks it has, and `SettledLoad` of the slice.

What that grid does not say: with one parity and a write of the data lost it asks nowhere whether acknowledged data is still given, and with two parities it has two members
only. So it passed by 154, found by the main tree in its sweep of the sync the same evening: a sync of a barrier published a member whose parity was written, though another
member of the stripe had been written since and that parity was in RAM only. One lost write and a crash, and nothing gives the acknowledged data. In the order of D61 as
well.

**The grid again, 2026-12-25, 02:00**, on the text after 154 to 161 (`bu/GN`), with the question that was missing: every member given but for 91, the crash or the restart
only before the end of the sync after the lost write. With the rule of before 154 put back it breaks in every situation with one parity and two writes, after 1 to 16
seconds; with two parities and three members a walk at random did not find it in 25 seconds, in breadth it took 7, so those go in breadth. Two questions of the main tree
broke in it by themselves: one judged a discarded member by the bitmap of before (161), one took a restart for no crash.

With the first of them corrected a loss came up (162, of the protocol, in the order of D61 as well): *a good parity thrown away*. X at rest, Y never written, both to be
written. The data of X is damaged. Y goes in a batch, and its parity, whole and right, waits in RAM. The write back of X finds that its old data fails its CRC, marks the
stripe and drops the parity that waits; the resync finds X beyond repair, as the parity on the device has Y as zeros; a sync publishes the bit of Y, and a crash takes the
acknowledged data of X. One damage and a crash; 7,491 states. The rule: such a write back waits until the parity that waits is written, and X is rebuilt from it first.
Whole with it, 125,614 states, and the sync still comes to rest.

With two parities the same family has a second one (163, of the protocol): *one bad parity takes the change from the good one*. The data of X goes astray onto the first
parity: one fault, two places. Y is written, and its change waits in RAM for both parities. The first fails its CRC, so the stripe is marked and the whole entry dropped,
for the good one too; that one now has the old Y, whose data is overwritten, and X is given by nothing. The smallest has two writes and no crash, 34,383 states. The rule:
the change goes to the parities that are good, and the stripe is marked for the bad ones, which the resync computes anew; only with all of them bad is it dropped. Whole
with it, 56,488 states. The main tree made it exact: after a flush refused the next sync sends again only the parities that were written, as the content of a bad one is not
in RAM (its `SyncGivenMisdirectedParity.cfg`, 37,472 states). There is no third such place: while a stripe is marked or has a deferred member no entry waits, a discard and
the catch-up wait for it, and the other marks are of a write or a flush refused, with the data in its place.

The question itself was too strict once more there (161): it took every parity that its CRC accepts, where a rebuild needs only as many as it has unknowns, those of one and
the same data.

**One fault of the slice, every question at once, 2026-12-25, 03:40** (`bu/SS`, `sweep/questions.py`): fourteen kinds of faults and none, two writes or discards, X written
before or never, below `strict` and at it, with a restart of the host and without; the crash and the restart only once the fault has come. 112 configurations, in breadth,
100 of them whole. Every question of the slice is asked of each; one that breaks is noted and taken out, and the rest asked on. What broke, and why:

| Question | With | Why |
| --- | --- | --- |
| `Available` | a flush or a FUA refused | it is asked of a table with no fault; the kept entries give the data (D56) |
| `LogSound` | the data or the parity lost, a flush that lies, the cache lost | the slice has no CRC of the parity, which is what tells that one is not of its data; the sync has it, and there `ClearAfterParity` holds with one lie at `strict` |
| `OneGivenBut91`, `NotStranded`, `AckedUnlessBlind` | a write misdirected | one parity, two places taken: a limit |
| the same three | the cache lost, below `strict` | a limit of that level (`KnownCacheLost.cfg`) |
| the same three | the cache lost, at `strict` | the models have no read back of what was written (D63, point 2), see below |
| `NoSilent`, `CopiesSound` | a write misdirected and a restart of the host | an error of the model (166): a copy of the entries landing on the other one was made the entry of another chunk, against its own comment and `Copies.tla`; with the step right two of the eight configurations are whole and six not broken in 300 seconds, those two that broke at more than twice or nearly twice the states |

**The same with a block of entries torn by sectors, 2026-12-25, 13:05** (`bu/TS`). A crash that comes as a block is written leaves some of its sectors new and some old,
with no fault of the drive. The slice asked for that with no fault and with a lost write alone, and the grid above had it off. The same 112 configurations with it on, on
the text with every rule but that of 170: 99 whole, the largest of 9,089,384 states, 13 not broken at 0.7 to 9.1 million, none broken; the questions of each are those left
above. The model of the copies tears a block by chunks at every crash, with every fault.

**`strict` without point 2 of D63 loses acknowledged data with the cache** (165, of the models). Two members go in a batch, the drive loses its cache, the next flush
succeeds, the parity with both new is written and a flush from above acknowledged: one parity gives one member, not two. `AckedGiven` of the sync, 55,401 states; the
configurations of `strict` that ask it have one write each. The read back is decided for `strict` and was not in the models. With it in copies of both (`bu/GV`, `bu/SV`;
`IsPair`, at `Split` only) the slice is whole, four of four, and of eight configurations of the sync four are whole and four not broken in 300 seconds. The two lines are in
the main tree's sync since 04:33, before its whole run; the slice there gets them with the next change of its text.

**Two lies at `strict`, each two by themselves** (`bu/GQ`, `LStr*`): the cache lost, or a flush that lies, over the pairs, the first of a sync, between the halves of the
publication, the second, the last, in all 21 pairs, one parity, one write or discard, a crash, without a restart of the host and with one: 42 configurations, 40 whole. One
pair gives wrong data, in both: the two flushes over the two halves of one publication, after a discard. Nothing of that publication is on the medium then, so no order of
writes helps; `strict` stands one lie ([D60](../../docs/en/DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees)).

**The pairs of the slice, 2026-12-25, 06:00** (`bu/SQ`, `mk_slice_pairs.py`: fourteen kinds, one write in breadth). They have an error of the protocol, two faults and wrong
data with no error, at every level (167): *what a resume writes of a publication is not read back*. X is written for the first time; of the three places of its publication
the drive loses the write of one but gives it from its cache, and the host restarts before the other two are sent. The flush of the resume does nothing for the lost one;
the resume reads it, takes its generation and writes the other two
([D57](../../docs/en/DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups), point 3). The drive loses its
cache, the flush of the resume succeeds, the table serves. A flush from above is acknowledged, a crash comes, and X is zeros, or with a discard the data before it.
[D63](../../docs/en/DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack) reads a publication back in a sync alone.

| | Without | With a read back at the resume (`bu/SZ`) |
| --- | --- | --- |
| A first write, below `strict` | `NoSilent`, 203,040 states | whole, 507,941 |
| A discard | 365,044 | whole, 2,727,588 |
| A first write, at `strict` | 150,712 | whole, 416,016 |
| A discard, at `strict` | 157,291 | whole, 2,578,327 |

The rule: a resume reads back one of the places it has written of each block, after its flush and before the table serves; not there, they go again, once; not there again,
it opens again as after a refused flush. One read of 4 KiB for each block a resume had to mend. In the main tree since 06:30, in D63 as its point 3 and in point 3 of D57,
and in the text of the slice.

The same in the model of the bitmaps (`bu/BN`): a write of the publication lost, a restart of the host and the cache lost break `WrittenSound` at 20,623 states without the
rule and are whole with it, 22,859, with two writes 962,829, with the cache lost twice 41,517. **The log does not need it**: whole without, with two writes (356,345) and
with three writes and two crashes (4,013,957), as a stripe is written to only once both copies of its bit have gone with FUA. Its device had the error of 160 as well, which
one lost write of the log and a restart showed (`Newest`, 1,375).

*One of the places it has written, not any of the block.* As first worded the rule took any place of the group, and that is no better than no read where one was good
before: a crash tears a publication and leaves the first place, the resume writes the other two, the cache goes, the read back finds the first; that one does not read
later, and a first write acknowledged is zeros. At `strict` with a second crash 840,780 states, whole with a place the resume wrote (1,594,823).

**At `strict` two places of a publication go before the first flush, and one after** (168). The models had one place, a flush, then two. The write of the first one lost, or
that place unread or overwritten later, beside one lie of the second flush, leaves nothing of the publication (`BStrNewC*`, 14,298, 89,329 and 339,195 states). With two
before and one after, any one of these beside any one lie leaves a place, and so does the cache lost with a place then unread, which D63 has as a limit below `strict`. No
write more and no flush. The smallest, a write of a place lost and a lie: 6,881 states with one place first, whole with two, 20,404.

**At `strict` each copy of a pair is read back after its own flush** (169). The two copies go in turn there, each with a flush, and one was read back, after the second. The
cache is lost before the first flush and takes the leading copy; the trailing one is written, lost by the drive and still given by its cache, so the read back finds it, and
the pair is nowhere. A restart of the host, a flush from above acknowledged, a crash: the old data with no error. A lost write and a lost cache, 71,897 states in the slice,
and in the copies 4,136 on one chunk. Below `strict` both copies are in the cache together, and the same two faults are whole there (974,794): `strict` was the weaker. The
leading copy alone read back is not enough, as the trailing one gone with the cache leaves one on the medium, and a write that goes astray onto it ends it (4,824,875). With
each read back after its own flush: whole in the slice, 790,247, and in the copies, 103,500 (`CopiesSplitCacheLostRestart.cfg`); one read more for each block of entries of
a write back.

*For the format*: whether a block of that bitmap tells its place among the six is decided nowhere, and the models have both. Where a block at another place of its group
does not count (`Placed = TRUE`), one write that goes astray there takes two places of the three, and a second fault the last: zeros for a first write acknowledged
(2,192,394 states with another such write, 1,902,979 with a place unread). Counted wherever it lies, it takes one: whole with a place unread (4,057,774), not broken in 300
seconds with two such writes (7,349,487). So a block is to say which it is, not where it lies, and its CRC is not to have the address of its place in the seed.

*Known limits met again*: the cache lost with one of the three places on the medium, and that one then unread or overwritten (D63); below `strict` a flush that lies over
the publication of a discard (96) and, with a second fault, over that of a rewrite (134).

**The text of the copies is the one of 2026-12-25, 01:35, and at `strict` of 07:48, with 169** (the copy `bu/CN`: `mk_copiesC.py`, `mk_copiesD.py`, `mk_copiesE.py`,
`mk_copiesF.py`). **Every result of the copies from before is of an older text and does not count**; the table above is of this one. The pairs, the sweep and the grid of
single faults below are of the text of 17:45, which has four lines less (156, 157, 158, 160).

**Two faults together**, which no configuration but three had, asked for wrong data alone, which D49 forbids for two faults of one cause. Every pair of eleven kinds, below
`strict` and at it. On one chunk, two writes and a crash, in breadth (`mk_copies_pairs.py`): 126, 106 whole, 19 not broken in 30 seconds and not whole, one broken. One
chunk could not show 152. On two chunks of one block, three writes and a crash, with the rule of 152, at random, 15 seconds each: 126, 1 broken. The one that breaks breaks
in both, by the model and not by the protocol: the flush over the pair lies, then a flush refused at a suspend drops the pair, and the next table takes the CRC before and,
from a stale parity, the old data. The driver gives the new data there from the kept entries it hands over (D65), which this model does not have.

The same pairs with a restart of the host beside, asked for by the main tree: 126, 6 broken. Those that break do so in one history: neither copy of a pair came to the
medium, both lost, or one lost and one refused, while the cache of the drive still gives the lost one. The next table takes it from there, a flush is acknowledged with
nothing to publish, the power goes, and the old data is there with the CRC before. That is the limit 76 of D49, two writes of one write back that never came; D49 says that
since D59 it ends in a read error, which a restart of the host before the publication undoes. A reader does not see it: after the restart no read returns the new value
before the settle has written the pair again with FUA, so none has it first and the old one later.

**A sweep.** What showed no control was looked for by eye, which misses things. So a script (`sweep/sweep.py`) takes out every condition, branch, update of the RAM and part
of a set of the driver's part of the module, one at a time, 519 of them, and asks the small configurations: 519 of 519 asked in the first pass, 157 caught, 348 left, 14
that do not parse. What it leaves goes to a second pass over the larger ones, and then to judgement by hand.

A sweep has to show first that it catches what is known to break. The first list of configurations for this one caught 20 of the 32 controls of the copies, so what it left
said little. The list now is made of the configurations that the controls name: 29 in its first pass, and the other three, which take 22 to 74 seconds, belong to the
second. The small configurations made for the slice caught 26 of its 49; its list is now made the same way.

*What the first pass left of the copies, 348 of 519*, judged one by one from the text of the module (`sweep/judged_copies.py`, each with its reason): 36 stop the program
counter or go round, 76 only take behaviour away or have the driver write or wait once more, 37 are implied by another condition, 64 belong to the history, to the stand-in
for the parity or to a fault, 2 have their control. 133 are a rule or look like one. For these there are small configurations of situations the main set never reaches
(`CopiesAim*`, `mk_copies_aim.py`): both copies of the block not reading at once, which none allowed; a table shut that hands on what it took over; both copies refused at a
settle, at a sync and at `strict`; three writes beside a lost one; a refused flush that drops the data the shut table gave. The module as it is passes them, whole but for
five of the largest, which are not broken in 90 to 200 seconds.

Asked on those, 32 of the 133 break in the first round. So these rules had no control until now, and have one: with neither copy of the block read nothing is written; a
copy that did not read counts as bad; the block owed after a refused flush, handed over to the next table too; no read before the settle; the CRC before of a rewrite only
one of the two in force, else data long out of date passes after a crash with no error; no generation published that neither copy took; no flush acknowledged by a sync that
could not write its block; at `strict` a new generation after a flush refused between the two copies; what a table shut took over and gave. What is left went to a second
round, longer, and a third, with a configuration made for each rule still without a control.

**Two errors came up in those configurations, of the module as it is, 2026-12-25, 01:00.**

- *A flush acknowledged before the settle of what a table shut gave* (157, protocol, in the order of D61 as well). One write; the drive loses it, and its cache still gives
  it. The host restarts, the drive keeps its power, the flush of the resume is refused: the table is shut, and a read gets the new data. The next table takes over which
  version was given. A flush from above comes, there is nothing to publish, and the first sync completes it before the chunk is settled. A crash: both CRCs are in force on
  the device, the medium has the old data, and **it is read with no error**. One lost write and one refused flush, two faults of a dying drive, against point 2 of D49.
  `CopiesSound` at 17,078 states. The rule: no flush from above is completed while a chunk waits for its settle whose version a table shut, or read only, gave a read. RAM
  has these marks. Whole with it, 20,699 states. The models of the sync and of the slice do not show it, as they open a table after a shut one as after a restart, where the
  contract forgets what a read had.
- *An owed block forgotten by the last flush* (158, of the model of the copies). A sync zeroes the entries of a discarded chunk, neither copy takes the write, the block is
  owed (152), and the last flush of the same sync takes that back. If one of the refused writes landed all the same, both CRCs of the neighbours stay in force.
  `SettledBelow` at 142,980 states, two refused writes; wrong data would take a lost one beside.
- *A lost write hid a newer one* (160, of the device in the models of the copies and of the slice). A write the device lost, which its cache still gives, was not replaced
  there by the write under way at a restart of the host, so a read gave the older until the cache let it go. A false alarm showed it, `CopiesSplitRestartLostCopy.cfg`,
  `SettledBelow` at 309,952 states. It allowed histories no drive has and left none out, as the cache may let a lost write go at any moment; so runs that were whole stand.

*Seen on the way, only written down.* With the rule of 157 a read of a chunk with two CRCs in force need not wait for its settle in the copies: RAM keeps which version it
gave, as a table shut does, and the flush from above waits instead (371,989 states whole without the wait). The control for that wait stays in the slice, which has no such
mark (`read-before-the-settle`). It would let the reads after a crash return at once; whether it is worth a rule is for later.

*Whether the copies come to rest.* No invariant sees a rule that waits for ever. The main tree asked that of the sync the same evening, and the same was then asked of the
copies (`CopiesLive.tla`: with fairness for the worker all is written back, published and resynced again and again; thirteen small configurations). Two did not come to
rest: in the model of the copies a sync was not due for a block that only waits to be written again, where the models of the sync and of the slice have it (156, an error of
the model; no data at risk). With that condition all thirteen do.

**Symmetry.** 18 configurations, the 17 large ones among them, take the two values for one another, and the two chunks where both start alike: up to four times fewer
states. What it needs: nothing in the module may tell them apart. The questions do not; the one place that could is the choice between two copies of one generation that
differ, in `Decides`, which loading a block uses, so all of them, and `Kept` and `Served` besides. That there are none is asked in each (`NoTie`). Compared: five
configurations with it and without, the same verdict; and all 31 controls, with it in every configuration they name: 31 of 31 caught, by the same question as without.

**The bit of a parity slot.** A clear bit in the bitmap of written chunks means a parity of zeros (D32), and no model had these bits. Found here for the first half: a
stripe is written for the first time, the sync holds the block of its parities back for another stripe, so their bits stay clear on the device; the flush is acknowledged;
the chunk is rewritten in a batch, a crash cuts it, and the next table takes both parities for zeros. One crash, no fault: `ParityBit.cfg`, `Given` at 35,626 states (142).
**The main tree found the wide form, which every order owes, D61 with it**: with the data of the first write lost by the device nothing gives it after the crash, though the
flush was acknowledged (143; 180,650 states in order A, 255,028 in that of D61). Its rule: the bits of the parity slots go by slot, as soon as a flush has covered the
parity, whatever becomes of the generation of their block. An entry above the table does no harm, as both its CRCs count then.

### The pairs of faults, 2026-12-25

[D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) lets two faults of one cause lose data, never give wrong data with no error. So each two
kinds of faults, and each kind twice, are asked for wrong data: sixteen kinds in the slice (`mk_slice_pairs.py`, `mk_lying_pairs.py`), fourteen in the sync, there also for
a flush acknowledged that failed (`mk_sync_pairs.py`), thirteen over a change of the table (`mk_table_pairs.py`), seven in the bitmaps (`mk_bitmap_pairs.py`), twelve in the
copies (`mk_copies_pairs.py`). With two writes a crash or a restart of the host comes only once a fault has, as those before it are of one fault (`FaultFirst`). Counted is
the last answer of each configuration, on the text of 2026-12-26 with every rule up to 169, and that of 170 in the bitmaps. None rests on an earlier one. Of which text an
answer is, the key tells under which `tools/tlc.py` keeps it, the code without its comments (`by_text.py`), and not the hour it ran at: until that night some nine hundred
of them were of an earlier text, 60 of the slice at `strict` from before 169 among them, and this file said they were not. Asked again, 885 by then, none gave another
verdict: 62 that had never ended are whole, one that had not ended breaks, by 76, below.

| What | Pairs | Whole | Not broken in its time | Broken | By |
| --- | --- | --- | --- | --- | --- |
| The slice, one write or discard, below `strict` | 512 | 405 | 50 | 57 | one flush lying over the publication of a first write (96); the last flush of a sync lying beside a second fault (134); the cache lost with one place of the publication on the medium, that one then unread or overwritten (D63); a restart of the host leaves a write in the cache of the drive, the flush of the resume lies, then the cache or the next flush loses it; neither copy of a pair on the medium after a restart of the host, by the strict contract (76) |
| The same at `strict` | 512 | 448 | 52 | 12 | two lies over the two halves of one publication (96); a restart of the host leaves a write in the cache of the drive, the flush of the resume lies, then the cache or the next flush loses it |
| The slice at `strict`, each two lies | 112 | 108 | 0 | 4 | two lies over the two halves of one publication (96) |
| The slice, two writes, below `strict` | 196, 0 asked | 0 | 0 | 0 |  |
| The same at `strict` | 196, 127 asked | 60 | 65 | 2 | two lies over the two halves of one publication (96) |
| The sync, one parity, one write or discard, below `strict` | 194 | 170 | 9 | 15 | the last flush of a sync lying beside a second fault (134); a restart of the host leaves a write in the cache of the drive, the flush of the resume lies, then the cache or the next flush loses it |
| The same at `strict` | 194 | 168 | 16 | 10 | two lies over the two halves of one publication (96); a restart of the host leaves a write in the cache of the drive, the flush of the resume lies, then the cache or the next flush loses it |
| The sync at `strict`, each two lies | 42 | 40 | 0 | 2 | two lies over the two halves of one publication (96) |
| The sync, two parities, one write or discard, a restart of the host | 104 | 17 | 78 | 9 | the last flush of a sync lying beside a second fault (134); a restart of the host leaves a write in the cache of the drive, the flush of the resume lies, then the cache or the next flush loses it |
| The sync, one parity, two writes, below `strict` | 169, 4 asked | 3 | 1 | 0 |  |
| The same at `strict` | 169, 117 asked | 49 | 68 | 0 |  |
| The sync, two parities, two writes | 169, 1 asked | 0 | 1 | 0 |  |
| A change of the table, one parity, one write or discard, below `strict` | 91 | 86 | 0 | 5 | the last flush of a sync lying beside a second fault (134) |
| The same at `strict` | 91 | 91 | 0 | 0 |  |
| The bitmap of written chunks, two writes | 56 | 47 | 4 | 5 | the cache lost with one place of the publication on the medium, that one then unread or overwritten (D63); a place unread whose lost write lands on another place before its cancel |
| The same, one chunk, three writes | 56 | 51 | 2 | 3 | the cache lost with one place of the publication on the medium, that one then unread or overwritten (D63); a place unread whose lost write lands on another place before its cancel |
| The log, two writes | 56 | 50 | 0 | 6 | both copies of one change of the log lost (89) |
| The log, three writes, two crashes, but for 89 | 50 | 48 | 2 | 0 |  |
| The copies, one chunk, two writes | 150 | 149 | 0 | 1 | the model: a reload takes over no kept entries there (D65) |
| The same with a restart of the host | 150 | 57 | 76 | 17 | neither copy of a pair on the medium (76), and 171; the model: a reload takes over no kept entries there (D65) |
| The same, those with a write lost or astray, by what a reader sees | 66 | 29 | 29 | 8 | neither copy of a pair on the medium (76), and 171 |

One that is not whole broke nothing in the 120 to 300 seconds it had, and no more is said of it. Those at random say little: a walk of 25 seconds finds few of the known
errors that take two faults, where one write in breadth finds all eight of them that give wrong data or acknowledge a flush that failed (`bu/QM`, `bu/QN`). Left out by a
constraint, as known: neither copy of one pair on the medium, both lost or one lost and the other refused, with a restart of the host (76). A stop over the memory of a run,
1 or 2 GB, counts as not broken. What they gave: 166, of the model, and 167 to 172, of the protocol; before them, those of the copies 152 and 157.

**A lie of a resume, and of an emulated FUA, 2026-12-25, 09:40.** The fourteen kinds had neither, and the main set asks each by itself alone. Beside every other kind
(`mk_lying_pairs.py`, 240 in the slice, 63 in the sync) two pairs at `strict` give the old data with no error: a restart of the host leaves the data of a write back in the
cache of the drive, the flush of the resume lies, and then the first flush of the next sync lies too (76,169 states), or the cache is lost (64,540). With nothing to publish
these flushes are all that stand between that data and an ack. The pairs that break by the two halves of one publication are whole with that one history left out
(`NotBothHalves`), all eight.

**What a reader can see of it.** After a restart of the host the contract of the models has a read give what the drive holds, its cache included, the user's choice of
2026-12-17 (`RamLost`). It is stricter than what the layer above can tell: which value the drive holds nobody knows before a read, and a read of a chunk with both its CRCs
in force waits for its settle, whose data and pair go with FUA. So a value lost before the first read is one that the restart might have lost as well. With one fault
everything holds by the strict contract all the same. For two there is a second one in a copy, in which a value counts from the first read on (`Unseen`, `bu/SO`):

| Two faults and a restart of the host, `strict` | By `RamLost` | From the first read on |
| --- | --- | --- |
| The flush of a resume and the first of the next sync lie | 76,169 states | whole, 366,956 |
| The flush of a resume lies, the cache is lost | 64,540 | whole, 899,749 |
| 169 without its rule: a copy lost, the cache lost | 71,897 | whole, 859,071 |
| 169 without its rule: a copy lost, a FUA of another chunk refused | 141,535 | whole, 1,190,003 |
| 167 without its rule: a place of a first publication lost, the cache lost | 150,712 | `NoSilent`, 163,605 |
| The same below `strict`; and with a discard | 203,040; 365,044 | `NoSilent`, 277,352; 553,838 |
| 167 with any place of the group read back: a place unread, the cache lost | 507,161 | `NoSilent`, 521,627 |

By it nothing is left of 76 with a restart of the host either: both copies of a pair lost, 589,982 states, one lost and a FUA refused, 1,262,820, whole at `strict` with no
constraint, where the main tree had it by reasoning. Of all 38 pairs at `strict` with a restart that broke by `RamLost`, or were left out as known, 23 are whole and 15,
each with a write astray, not broken at 3 to 7 million states.

There is another road to 76, found in the night of 2026-12-26 with more memory (`BOneOldRAstrayRefusedFua`, below `strict`, `NoSilent` at 5,681,115 states). The write of
the second copy of the log goes astray, still given by the cache of the drive. A rewrite sends both copies of its pair; a FUA of another chunk is refused and drops the
trailing one; the leading one is durable, the data goes, the host restarts. The next flush from above has nothing to publish and is acknowledged; then the stray write lands
on the leading copy, and a crash leaves the old CRC alone in force. By `RamLost` it is the old data after an ack. Nobody has read the chunk since the restart, so a reader
cannot tell. Asked by itself, a write of the log astray onto a copy of the pair and that refused FUA alone (`bu/SQx`, `bu/SOx`): 209,830 states by `RamLost`; by what a
reader sees whole, 1,377,441; at `strict`, where the data goes only once both copies are durable, whole by both, 1,195,916 and 1,340,736.

So 167 is wrong data for a reader too, and 168 needs no restart. 169 is not: without its rule a pair that was read back is nowhere on the medium, which after two faults may
cost a read, not give a wrong one. Its rule stays, one read at `strict` alone, as without it that level kept less than the one below it.

**Below `strict` a reader can see one of them** (172; `bu/SO`, 44 pairs with a restart that broke by `RamLost` or were left out as known: 21 whole, 15 not broken, 8 broken,
of these six by it, one by 96 and one by 134 alone). A first write or a discard is published, all three places of it still in the cache of the drive as the host restarts.
The flush of the resume lies. A read gives what was published, and then that publication is lost: with the cache (111,527 states for a first write, 126,969 for a discard),
under a next flush that lies (51,455; 58,247, asked by itself in `bu/SOx`), or as a flush (129,836; 173,181) or a FUA of another chunk (153,809; 206,589) is refused. The
next flush from above finds nothing to publish and is acknowledged, and after a crash the chunk is as it was before. It is 96 with the flush of the resume in the place of
that of the sync, and it takes a second fault; a limit below `strict`, as 96 is. At `strict` these are whole. Were it wanted, the first sync after a resume could publish
the bitmap once more (reasoned).

The sync asks these pairs below `strict` of a rewrite alone, as with a discard the lie breaks there by itself. By a reader (`bu/GU`), one parity: the cache lost, a flush or
a FUA refused whole, 465,911, 865,502 and 801,254 states; the next flush lying as well is 134 (45,498). With two parities the first three are not broken at 1.8 to 2.1
million, the last breaks (209,545). At `strict`, with discards, two broke by the model alone: it has a publication as one entry, so a restart amid its first half leaves no
place that the resume would have to write and to flush, as the slice has. Without that history (`NotAmidHalf`) six of seven are whole, the largest of 1,472,699 states, one
not broken at 924,817.

**Over a change of the table, 2026-12-25, 13:45** (`bu/TQ`, `mk_table_pairs.py`): every two of thirteen kinds, and each twice, one parity, one write or discard, a resume, a
reload, a table read only or a removal at any moment, and a crash once a fault has come. At `strict` all 91 whole, the largest of 2,654,452 states. Below it 86 of 91; the
five that break have the last flush lying beside a second fault, 134 (8,920 to 41,909 states); with that flush lying they ask a rewrite alone, for the reason above.

**A block of the bitmap at a place of the other group, 2026-12-25, 10:30** (170, of the protocol). The bitmaps had no pairs at all; now every two of seven kinds, of the
bitmap of written chunks and of the log (`mk_bitmap_pairs.py`, `bu/BQ`, 112). One of them gives zeros for data a flush had acknowledged, at every level, by what a reader
sees too:

1. Publication 2 goes into places 4 to 6. The drive loses the write of 6 and gives it from its cache.
2. Publication 3 begins, into places 1 to 3. One of its writes goes astray onto place 6, below what the cache gives for it, and the host restarts before the others are
   sent.
3. The resume reads 2 in all three places of its group and takes it. The data is read, a flush from above is acknowledged; there is nothing to publish.
4. A crash. The cache is gone, place 6 shows block 3, the largest generation, of a publication that never was, and the resume takes it: a chunk that 3 had cleared is zeros.

The rule, in point 3 of [D57](../../docs/en/DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups): *a block
counts only at a place of the group its generation tells*, as by point 1 one read elsewhere has gone astray. No write, no read, nothing in the format. One chunk and two
writes or discards, `BitmapsStrayPublication.cfg`: `WrittenSound` at 1,951,344 states without it, whole with it, 2,143,824. It belongs to a block that says which it is and
not where it lies, see *for the format* above: one that tells its place would be invalid there, but then takes two places of its own group with one stray write.

Beside it, two faults of two causes: a place does not read at a resume, and the write of a newer publication that the drive holds for it lands on another place of that
group before the cancel (`WrittenSound`, 3,013,057 states, with the rule too). A limit in the main tree for now, and cheap to close, tried in a copy (`bu/BI`): with a place
of the other group unread, or showing the mark T, *the cancel goes to every place of that group, after the flush of the resume and its read back*. Four writes more at such
a resume alone. Before the flush, as [D58](../../docs/en/DECISIONS.md#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end) has the cancel, it takes the last
whole publication before the new one is on the medium, and a place unread beside a write of a copy lost breaks, which holds today (1,466,219). One chunk and one write or
discard, `BitmapsStrayUnread.cfg`: `Newest` at 84,701 states without it, whole with it, 264,334; the other pairs with a place unread as before, all but that of D63 whole.

**A write astray beside every other fault of the copies, 2026-12-25, 11:45.** The pairs of the copies had no such kind, and with a restart of the host they had been asked
at random alone. Now one chunk, two writes, in breadth (`bu/CY`, `D*` with a restart, judged by what a reader sees, `bu/CU`). Two histories break, at both levels:

- One copy of a pair is lost, and the repair of the data in place goes astray over the other copy (1,041,226 states at `strict`, 2,074,805 below it). The medium has the old
  data, a copy that takes it and an invalid one, the very image of a crash amid the first rewrite, where the old data is right. *A limit*, as 76: no rule tells the two
  apart. Without that history the pair is whole with a crash alone (3,272,641; 3,337,918).
- (171) The write of a copy lands on the data, and the other copy does not read for a while at a resume (1,505,434; 2,725,505). A read gives the old data by the copy that
  reads; then the other reads again, is the newer, and the next read gives a version nobody acknowledged: the answer changes with no write. Needs a restart of the host and
  a crash beside the two faults. A rule for it, tried in a copy (`bu/CZ`): *in a stripe marked, a chunk known by one copy alone, as the other did not read, is in doubt*, so
  its first read waits for the settle, which writes both copies anew; not broken at 8.4 and 8.2 million states.

**What waits for the next change of the models**, that of 164 and 91, by the word of the main tree of 11:50: the rule of 170 in the slice (it is in the bitmaps), the cancel
of the whole other group (`bu/BI`), the rule of 171 (`bu/CZ`). Both copies stay as they are till then. Until the commit of D68 nothing else goes into the texts but for what
breaks with one fault, or gives a reader wrong data after a flush was acknowledged; the rest is written down here with its counts.

### The grid, 2026-12-24

The main tree's: every situation with every single fault, in the slice, the sync and the copies, in the order of D61, with the batch and at `strict`; what each asks follows
what is promised with that fault. The same for the second half, 176 configurations, in `~/.cache/dcorr-tla/variants-91/h2-1158`.

In the copies at `strict` it broke in eleven places, and in none by the protocol; each history was read by both trees. The model has no kept entries, so data that a refused
flush drops is gone there. It chose the bits and the table of a publication each by itself, where one block has both (D64). And it took for settled what a read had not
settled yet, where a copy of the block was lost and served from the cache. `model/CopiesGiven.tla` has these exact, with the operators put in by name, so that no result of
the older configurations is lost. On the way two more came up where the model lets in more than the protocol: a discard between a first write back and the flush over it,
which in the protocol waits for the parity entry (D51), and that at `strict` for the flush; and a generation published at once for a chunk written back in a stripe marked,
though its parity is in RAM only. The first would be a hole if the discard had not to wait: a block of 56 entries lost to one lying flush.

### The second half in the models, 2026-12-24

On top of the first half, a switch in a copy (`h2`): the parities of a batch go with the publication, in place of a flush of their own. Two waits before the ack. In the
four models; not in `model/`, as it is an option.

- **It needs no third CRC.** The witness of point 4 is the CRC before that D61 has in the entry. The third CRC was there for point 7 alone, a repair in place that the drive
  loses, and that is 91 in another dress, a limit by R1. So the format gives one mark a chunk, and R2 is a question of 91 only.
- A parity is taken by its CRC before too where the table took that out of force, as a crash may keep the table and drop the parity; what it gives a member the CRC of the
  member decides. RAM keeps that CRC before **until the parity is written again**, not until the next publication: found by the model of the sync, with a write of one
  member lost and a crash over another.
- **A discard drops the parity entry of a batch, and the mark that it waits has to go with it**: else the parity the resync makes next is taken for the one held back and
  lost. The old copy `s3` had this and could not show it, as 27 of its 30 configurations left discards out (the review of the main tree asked for them).

### R4 as two decisions, 2026-12-24

Kept as the record of the morning: the user has since taken [order A](#order-a-every-pair-before-the-data-2026-12-24) in place of the first half, and the second is set
aside. The rules for after a crash that the first half needed are not needed there.

The user asked here for the first half to be checked and then the second, and at 01:35 told the main tree that the two trees may choose the rules and describe them in the
report. So the first half is the decision proposed, and the second is run to its end too and stands beside it as an option with its price. *The pair* is both copies of a
block of entries; *the batch* is what is below.

**The first half: a rewrite in one batch, its parities after a flush.** In place of points 1, 6 and 7 of D61 for the rewrites it covers.

*Why a choice was needed.* A rewrite in the order of D61 waits four times before the ack: for its pair with FUA, for the pairs of its parities with FUA, for the flush of
the data and the parities, for that of the publication. On a drive with no FUA the first two are flushes too, and one that lies there leaves data with no CRC (114). But
with two parities the old data is on the device twice more while the chunk is written, so data that a crash leaves with no CRC can be rebuilt. Then the pair needs no FUA.

1. *Where.* m ≥ 2; the bit of the chunk is set; its stripe is in the log, not marked and has no member deferred; nothing of the stripe has been written since the last sync,
   and no parity entry of it waits. The old data and the m old parities are read before the batch and pass their CRCs. Everywhere else the order of D61 stays. Why: every
   parity has to give the old data, and durably. With m = 1 a crash and one fault of the parity would leave nothing (point 1 of D49). The parities are read before, not
   after, as the CRCs of the new ones go with the pair, and a CRC that is not linear is known only once the parity is computed (34).
2. *The batch*, with no FUA and in no order: the pair of the chunk, its data, the pairs of the m parities. The CRC before in the entries of the parities is that of the
   parities on the device. Why the pairs of the parities go here: later they would cost a wait of their own, or go beside the parities, where a crash may drop them and keep
   the table: then a whole block of entries is stale (116).
3. *Till a flush has covered the batch*, and point 4 has passed, neither a parity nor another member of the stripe is written. What waits for that flush and has no sync to
   wait for starts one. A suspend whose flush is refused hands the wait to the next table, which then computes no parity of that stripe anew either, with the CRC of the
   chunk from its kept entry (point 2 of D65). Why: a crash may keep the data and drop its pair. With a parity written too, the old data would be nowhere
   (`batch-parity-not-held`). With another member written, two members would have to be solved for before anything has failed (`sync-batch-beside-another`; 123).
4. *After that flush* one copy of each block of entries written with no FUA is read back, the other if the first does not show it. This holds for the pair of a first write
   back too, and for entries zeroed after a discard after their flush. What is not there goes again, with all that is kept, once; missing again, the sync fails as by a
   refused flush (117). Why: 121. The table would make a block that never came stale, with every chunk in it, those nobody has written for years among them. The read back
   is no blind one, as in D63: a drive that lost its cache reads from the medium.
5. *Then the parities*, whole in RAM since point 1; then a flush, the publication with the generations of the chunk and of the parities, and the last flush. Neither
   generation is published while the parities are in RAM only (point 6 of D61, now for the entries of the parities too), and as the entries of 56 parities share one block
   with one generation, a sync leaves that block as it was while any of them waits. **The bit of a stripe leaves the log only in a sync that has published the generation of
   its parities**, so a block held keeps the bits of its stripes: else one flush alone is over the parity before that clear, and a lie of it leaves a stripe clean in the
   log with a parity behind its data (98). With this rule 98 needs no flush of its own: `SyncBatchLieParity.cfg` passes whole, 7,681,416 states, run by the main tree (the
   held block reasoned, as the model has none for parities). The model of the sync gives each parity a block of its own, the copies have the rule for the chunks of a block.
   Another member written between the flush of point 3 and the parities goes in the order of D61, adds its change to them, and their pairs go again before them. Why:
   published early the table takes the CRC that accepts the parities on the device out of force, and a member whose write was lost cannot be rebuilt
   (`sync-batch-generation-published-early`, `batch-published-before-its-parity`).
6. *After a crash* a member whose data no CRC accepts, and the parities give, is written again in place with FUA before another member of its stripe is written. And in a
   stripe the table found in the log at its resume a discard waits for the resync, unless that cannot be done (137). Why: 124. Else a second crash, between the write of
   that other member and the parities, leaves two members to solve for with no fault to spare. So the first write to another member of such a stripe waits after a crash,
   not the first sync. If the drive refuses that write for good, the write back that waits for it has to fail as one refused itself, and with it the flush from above. No
   model asks this, as faults are counted there and run out. Why before a discard too, found on the 24th at 11:10 ([three writes](#three-writes-2026-12-24)): the discard
   takes the bit from RAM only, and the wait for the repair with it. Another member is then written, a crash comes before the clear of the bit is durable, and there are two
   to solve for. *Not taken*: the discard at once, and a write to another member of a stripe marked waiting until the clear of the bit is durable. It would have every mixed
   load of writes and discards pay a barrier, not only a crash; the resync runs right after a crash in any case. *Nor* three rules more, which would have a member at rest
   and damaged given beside one caught by the crash: they reach only as far as one member is written since the parities were last durable. With three members, two of them
   written, one parity new on the device and the other old, the third is lost whatever the order (71,320 states, one crash). That is the limit of REQUIREMENTS, damage in a
   stripe written at a crash, before its resync, and stays one; the main tree has the question and the rules in its TODO for the matrix.
7. *A rebuild in a stripe marked* tries members that pass their CRC as unknowns too, as far as there are parities. All of them: that the generation of a member is above the
   table does not tell which are new beside old parities. One settled after a crash is published by the next sync while its stripe still waits for the resync, and a second
   crash finds it below the table with the parities as they were (reasoned). Why: a crash between the data of one member and its parities leaves new data that passes,
   beside parities of the old. Taken for known, it spoils the rebuild of another member whose write was lost (`sync-member-written-taken-for-known`). The same with the
   order of D61, a limit of today that goes at m ≥ 2.

**At `strict` the batch goes in two parts.** One copy of each of its blocks of entries, a flush; the data and the other copies, a flush; then point 4 and the rest. And the
parity of every write back waits for a flush after its data, whatever way it goes. This in place of the pair in turn of D60, for the rewrites the first half covers.

- *Why*: one flush lies over the batch, the parities follow, a crash keeps them and the data and drops the pair, and the version acknowledged is nowhere
  (`KnownBatchLie.cfg`, a limit below `strict`). With two parts the second flush covers both, or one copy of the pair was there before the data went
  (`split-without-its-flush`). The wait of the parities keeps two flushes between any data and the table that tells of it (`split-parity-not-held`,
  `copies-split-parity-does-not-wait`), so that also the block at rest beside a first write back stands one lie, which `KnownCopiesLieFirst.cfg` loses.
- *With one parity too*: only a lie, or a lost write of that one copy, leaves the data with no CRC, and the old parity is still there for it. So this order could stand in
  for D61 at m = 1 at every level: four waits, as D61 has there, and 114 closed. Its price at m = 1 is not measured.
- *Not taken*: the first flush sent twice. It passes the same lie at the same cost, but the user turned two flushes in a row down on 2026-12-22. The two parts are the main
  tree's idea, and they give more: a crash alone never leaves data with no CRC.
- *The pair in turn* stays at `strict` for what keeps the order of D61. With the parity deferred, D > 0, one lie still costs what a first write back wrote.

*What it closes*: 121, 123, 124; for the rewrites it covers 114, and the read error of 115, as with one loss of the cache nothing is lost. *What it does not*: 91; 96 and
98, the lying flush; any of it at m = 1.

*What it costs*: nothing in the format. A read of 4 KiB for each block of entries of the batch. The parities are read before the data goes, not at their write back. A
parity entry stays in RAM for one flush longer, and the kept entries (D56) are needed at every level, as point 4 writes again from them. A second member of the stripe may
have to wait for a flush.

*Not taken*:
- D61 as it is: one wait more, and 114 stays open below `strict`.
- The batch at m = 1 too: a crash and one fault lose data that a flush had acknowledged.
- No read back: 121, by one fault, against point 1 of D49.
- The publication right after the first flush, the parities later: one flush alone stands between the pair and the table, and data lost while its parity is in RAM only is
  gone (103).
- All in one batch under one flush: one lie gives the old data after an ack with no error. Reasoned, not run.
- The parities beside the publication: the second half.

**The second half: those parities beside the publication.** On top of the first; what changes:

1. After the first flush and the read back the parities go in one batch with the publication, the generations of their entries in it. One mark in the entry of the chunk
   tells that it went so.
2. After the second flush the parities are read back with the place of the publication. What is not there goes again, once. Why: with the cache lost twice the old data
   would stand after an ack, with no error (`joint-parities-not-read-back`).
3. A chunk is *in doubt* after a crash if its stripe is in the log, its entry has the mark, and the last publication, not one before it, took its CRC before out of force.
   If its data passes the new CRC it is good. If only the CRC before accepts it, a parity that gives the new data has it rebuilt; if every parity gives the old data, that
   stands, as an ack needs the parities; else the read fails. Why: the crash may keep the table and drop the parities, and with the write of the data lost too nothing would
   accept what is there (`joint-no-stand`).
4. A chunk in doubt is settled before a read of it returns, before its block of entries is written for another chunk, before its block of the header is published again,
   before a stripe operation takes it, and before it is discarded. **All the chunks in doubt of one block are settled together**, the data of each in place first, then one
   write of the pair. Why: each of these writes over what tells the doubt, and so does the pair of the first chunk settled, for the others of its block
   (`copies-joint-settled-one-by-one`). A sync writes many chunks of one block, so several in doubt at once is the common case. Settled one by one, a single lost write and
   one crash lose data acknowledged as soon as the block is read again. A discard takes the bit of the chunk from RAM only: the block written for a neighbour then takes its
   doubt from the device, and a crash before the clear of the bit is durable has the bit set again over old data that nothing accepts (`joint-discard-over-a-doubt`). A
   settle the drive refuses for good must fail the sync that waits for it: the publication may not go without it, and a flush from above may not wait for ever (reasoned;
   the same is open for the settle of D61).
5. A parity is taken for a rebuild by its CRC before too where that is out of force, and RAM keeps it until the parity is written again.
6. The bit of the stripe leaves the log once two flushes have succeeded since its parities were written; a suspend does a sync more for it. This closes 98 for these
   stripes.
7. A discard drops the parities held back, with their mark.

Two waits. One bit a chunk in the format, a read more for each parity. **What it gives up against the first half**: one flush alone stands between the pair and the table,
so one that lies, with a crash before the next, costs all 56 chunks of a block; and both flushes of a sync lying give the old data with no error, as in D61, where the first
half has a flush more between them (run by the main tree). So it is an option for `optimize`: `strict` has the first half with its batch in two parts, `balanced` the first
half. Measured by the main tree, one rewrite and 32 come to their ack 30% and 21% sooner than with the first half on the NVMe drive, 512 no sooner, and nothing is gained on
the HDD.

### The price, 2026-12-24

Measured by the main tree on the drives of the host, with no driver, at two parities, to the ack of a flush from above; the old data and the parities read included, the log
left out. In ms, medians:

| Rewrites and a flush | NVMe: D61 | the first half | both halves | HDD: D61 | the first half | both halves |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 14.4 | 7.2 | 5.1 | 126 | 105 | 115 |
| 32 | 15.4 | 9.1 | 7.2 | 2044 | 1890 | 1875 |
| 512 | 127 | 32.3 | 33.2 | 28,970 | 25,500 | 29,430 |

The reads back of the blocks of entries take 0.11, 0.40 and 4.9 ms of it on the NVMe drive. On the HDD, with 17 rounds, a difference under a tenth says little.

`strict` on the NVMe drive, everything written read back and the publication split, two runs:

| Rewrites and a flush | D61, the pair at once | D61, the pair in turn | The first half, its batch in two parts |
| --- | --- | --- | --- |
| 1 | 10.0; 15.0 | 18.9; 27.5 | 6.8; 12.9 |
| 32 | 11.6; 17.6 | 19.0; 33.4 | 8.4; 15.7 |
| 512 | 47; 142 | 121; 265 | 40; 48 |

The yardstick for the second half was set before its numbers were known: worth its rules if one rewrite or 32 come to their ack a fifth sooner than with the first half, on
either drive. On the NVMe drive they do, 30% and 21%; on the HDD not.

**Order A**, measured by the main tree on the NVMe drive alone, two runs each, the median to the ack in ms:

| Parities, rewrites and a flush | D61 | The first half | A, one flush for the pairs | A, all pairs at once with FUA |
| --- | --- | --- | --- | --- |
| 2: 1 | 14.9; 15.0 | 7.7; 7.7 | 7.8; 7.7 | 10.1; 10.2 |
| 2: 32 | 20.9; 20.5 | 9.7; 9.8 | 9.8; 9.8 | 15.4; 15.3 |
| 2: 512 | 148; 150 | 42.4; 38.9 | 41.9; 39.0 | 113; 117 |
| 1: 1 | 10.1; 14.9 | none | 4.2; 7.7 | 6.6; 10.0 |
| 1: 32 | 11.4; 20.4 | none | 5.1; 9.1 | 8.7; 15.7 |
| 1: 512 | 53; 125 | none | 19.8; 25.1 | 35; 105 |

With one flush order A is the first half to a hundredth, and gives one parity the same. With FUA it takes a sixth to a third off D61 and gives up nothing. The two runs with
one parity are 1.5 to 3 times apart, the reason not known; the order of the ways is the same in both. Measured since, in the night of 2026-12-25
([D68](../../docs/en/DECISIONS.md)), with two parities, D61 and order A in ms: at `strict` on the NVMe drive 27 and 15.2 for one rewrite, 35 and 18 for 32, 268 and 52 for
512; there on the HDD no difference for one and a fifth less for 32 and 512; below `strict` on the HDD 9 to 15% less for 32 and 512, and nothing sure for one.

### Seen on the way

None of these rests on the witness.

- **The second flush of `strict` before the ack (96) guards a rewrite against a pair of faults only.** Of a rewrite the data is durable by the first flush and its CRC is in
  force whether the publication came or not, so one lie of the last flush does nothing (`PlainLie2.cfg`); of a first write or a discard it gives wrong data. But with the
  data lost too, the publication dropped puts the CRC before in force again, and the old data reads after an ack with no error, in D61 as in R4 (run by the main tree,
  `variants-r4-review`). Two faults with no cause in common, point 3 of D49: for the matrix, and to be weighed before `strict` leaves that flush out for rewrites.
- **The bit of a stripe one sync longer in the log closes 98 with no flush more.** The first flush of a sync lies over a parity, the clear of the log lands, the parity does
  not: a stripe clean with a parity behind its data. With the bit cleared only once two flushes have succeeded since the parity was written, the second makes good what the
  first lied about: `KnownLieParity.cfg` passes (`lag`), and with one flush it breaks as today. Then `strict` needs no flush between the parity and the clear of the log,
  which D60 has for it, and every level has 98 closed. The price: a crash has the stripes of the last two syncs recomputed, not of the last one.
- **The log by region, not by stripe.** Since D61 an entry above the table tells that its chunk was written since the last publication. So a bit of the log could stand for
  a region, set once and cleared late, and a resume would read the entries of the regions marked to find the stripes. That takes most of the writes with FUA of the log, a
  third of those above.
- **The member written tried as an unknown.** With m ≥ 2 a stripe written at one member when a crash came can still give back another one lost, both solved for at once, as
  the CRC of the one lost tells whether its value is right. The driver takes a member that passes its CRC for known, and the read fails, a limit of
  [REQUIREMENTS.md](../../docs/en/REQUIREMENTS.md#where-data-is-lost-all-the-same). Tried in the stripe model in the order of D61 too: with that try every member reads
  after one lost write (`StripeD61.cfg`), without it not (`StripeD61Known.cfg`). It is a few values more to try, beside those of D67.

## Runs

All by `tools/tlc.py` of the copies, one at a time on 3 cores beside the main tree, 2026-12-23 and 24. This tree has a minute for a run: nine went longer on the 23rd and
the 24th, 275 s at most, with no word asked of the user; from 00:10 of the 24th each was stopped after a minute, and since 00:22, by the word of the user, those of R4 after
five; what did not end by then is not whole. The copies, the scripts that make them from the slice, their configurations, their controls and the outputs are in
`~/.cache/dcorr-tla/variants-91`. `story.py` prints a counterexample as what changes in each step. Numbers are distinct states; whole unless said.

**The first half in the models of this tree** (`model/`, 2026-12-24, on the text of the main tree with D65 to D67). Run by both trees, whole but where told; each result is
of the text as it is now, by `tools/tlc.py --status`, but those of the sync and of the table: they are of the text before the rule of 137 ([three
writes](#three-writes-2026-12-24)). For the sync they stand by reasoning, as that rule only takes steps away; for the table they do not, as its model had no repair of a
member and has it since:

| Model | What | Result |
| --- | --- | --- |
| The sync, two members, two parities with their entries (`SyncBatch*.cfg`) | no fault, a chunk never written and discards, a restart, a write of the data or of a parity lost, a parity or a member damaged, a write or a flush refused, the cache lost once and twice, a lying flush | 16 pass whole, the largest of 28,559,257 states; not broken, not whole: `SyncBatchParityRefused`; without the rule of 137 broken: `SyncBatchThreeWrites` |
| The same with the stronger questions (`SyncGiven*.cfg`) | a write of the data lost, with two members and with three, and at `strict`; a write or a flush refused; a parity damaged | 7 pass whole, the largest of 23,241,954 states; not broken, not whole: `SyncGivenThreeWrites`; without the rule of 137 broken: `SyncGivenThreeWritesDamage`; 3 not run |
| The change of the table (`TableBatch*.cfg`) | a suspend, then a resume, a reload or a table read only between; a flush refused | 4 pass whole, the largest of 66,685,540 states; 1 not run |
| The copies, two chunks of one block (`CopiesBatch*.cfg`, `CopiesCacheLost.cfg`) | no fault, a restart, a copy or the data lost, a flush refused, a copy unread, the cache lost, the first flush lying | 11 pass whole, the largest of 27,768,351 states; not broken, not whole: `CopiesBatchThreeWrites`; 1 give the known fault they are for |
| The slice, one chunk through all (`SliceBatch*.cfg`) | the faults of `S3*.cfg`, with discards in all but one; that one, `SliceBatchCacheLostGiven.cfg` of the main tree, asks that one loss of the cache loses nothing of a batch, with no crash before it | 22 pass whole, the largest of 77,330,335 states |
| The slice and `strict` with the stronger question (`SliceGiven*.cfg`) | the configurations above with one fault: X is given, the data of the start too | 21 pass whole, the largest of 36,190,952 states |
| The level `strict`: the slice, one parity but where told (`SliceSplit*.cfg`), the sync with two parities and with one (`SyncSplit*.cfg`), the copies (`CopiesSplit*.cfg`); and what `balanced` gives up (`KnownBatchLie.cfg`) | the same faults; the flush between the parts, the first of a sync or the one before the ack lying | 30 pass whole, the largest of 6,373,773 states; not broken, not whole: `SyncSplitLieTwice`; 1 give the known fault they are for |
| Every other configuration of these models, a minute each | as before, with one parity and the order of D61 | 144 pass whole, the largest of 371,006,128 states; not broken, not whole: `CopiesGivenLieNew`, `CopiesGivenRestartLostCopy`, `CopiesGivenRestartMisdirected`, `CopiesRestart`; 16 give the known fault they are for |

Controls: `block-not-read-back` `KeptAtRest`; `batch-published-before-its-parity` `KeptAtRest`; `sync-batch-parity-not-held` `OutAfterData`; `sync-batch-over-unread-parity`
`ParityOfData`; `sync-batch-beside-another` `Given`; `sync-batch-not-mended-first` `OutAfterData`; `sync-split-publication-in-one` `CrcKept`;
`sync-batch-generation-published-early` `AckedGivenBut91`; `sync-member-written-taken-for-known` `AckedGivenBut91`; `table-pair-of-a-rewrite-not-handed-over` `NoSilent`;
`table-wait-of-a-batch-not-handed-over` `OutAfterData`; `split-parity-not-held` `NotStranded`; `split-without-its-flush` `NotStranded`; `copies-split-parity-does-not-wait`
`KeptAtRest`; `copies-split-without-its-flush` `KeptOrGiven`; `sync-split-parity-does-not-wait` `OutAfterData`; `resync-before-the-pair-is-covered` `KeptOrGiven`;
`batch-parity-not-held` `Readable`; `batch-over-parity-in-flight` `Readable`; `batch-pair-not-written-again` `NotStranded`; `sync-given-up-hidden-by-a-rewrite` `FlushKept`.
21 of the 25 new ones are caught, and 189 of the 190 there were before; not so: `sync-without-the-second-flush`: MISSED, CrcKept.

**The second half in the models** (`h2`), up to five minutes each:

| Model | What | Result |
| --- | --- | --- |
| The sync (`SyncJoint*.cfg`) | as `SyncBatch*.cfg`, without the restart; two writes lost; each flush lying by itself | 14 pass whole, the largest of 39,690,877 states; not broken, not whole: `SyncJointSharedLie`, `SyncJointDamage`, `SyncJointDamageParity`, `SyncJointLie2`, `SyncJointRestart`; 2 not run |
| The slice (`SliceJoint*.cfg`) | as `SliceBatch*.cfg`, discards in all; the flush before the ack lying, with none | 19 pass whole, the largest of 23,120,656 states; not broken, not whole: `SliceGivenJointLostReadOnly`, `SliceGivenJointLostThree`, `SliceJointThree`; 4 not run |
| The copies (`CopiesJoint*.cfg`) | as `CopiesBatch*.cfg`; both chunks of a block in doubt, with two crashes | 5 pass whole, the largest of 16,536,667 states; not broken, not whole: `CopiesJointLostCopy`, `CopiesJointReload`; 1 give the known fault they are for; 4 not run |
| The change of the table (`TableJoint*.cfg`) | as `TableBatch*.cfg` | 2 pass whole, the largest of 4,538,852 states; not broken, not whole: `TableJointHandedOver`, `TableJointRefusedTwice` |

Controls: `joint-no-stand` `NotStranded`; `joint-stand-by-any-parity` `CopiesSound`; `joint-parities-not-read-back` `CopiesSound`; `joint-not-settled-first`
`OneGivenBut91`; `joint-neighbour-over-a-doubt` `NotStranded`; `joint-discard-over-a-doubt` `OneGivenBut91`; `joint-log-after-one-flush` `CopiesSound`;
`copies-joint-settled-one-by-one` `KeptJoint`; `copies-joint-block-written-over-a-doubt` `KeptJoint`; `sync-joint-no-stand` `GivenBut91`; `sync-joint-stand-by-any-parity`
`NoSilent`; `sync-joint-parity-by-the-new-crc-alone` `AckedGivenBut91`; `sync-joint-parities-not-read-back` `NoSilent`.

**The histories** (`pair`, the slice as it is with the image asked for). Each asks that the image with its obligation is not reached, so a violation is the history:

| Configuration | What | Found, distinct states by then |
| --- | --- | --- |
| `Known91DueOld.cfg` | history 1, before the next resume | 92,827 |
| `Known91WrongOld.cfg` | history 2, the same | 127,432 |
| `Known91DueUpOld.cfg` | history 1, under the table that opens after it | 119,346 |
| `Known91WrongUpOld.cfg` | history 3, the same | 162,721 |
| `Known91DueNew.cfg`, `Known91WrongNew.cfg`, `Known91DueUpNew.cfg`, `Known91WrongUpNew.cfg` | the four again, B the first write of the chunk | 69,742; 1,353,354; 91,629; 78,890 |

**R2, the witness** (`kept`):

| Configuration | What | Result |
| --- | --- | --- |
| `W91Old.cfg` | one write of the data lost, a crash | passes, 1,558,186 |
| `W91Three.cfg` | the same with three writes or discards, one of them of a neighbour in the block of entries | not broken in 300 s, 6,975,606, not whole |
| `W91Restart.cfg`, `W91Crashes.cfg`, `W91Torn.cfg` | with a restart of the host; with two crashes; with the pair torn by sectors | not run; not run; passes, 2,452,039 |
| `W91Defer.cfg` | with the parity deferred: no wrong data | passes, 2,687,844 |
| `W91DamageReadOnly.cfg`, `W91DamageRestart.cfg` | histories 2 and 3 by themselves, the damage of 105 | passes, 276,740; passes, 461,817 |
| `W91First.cfg` | the first write of the chunk lost | fails a read, as it should |
| The configurations of the slice where the rule can act, 36 of 84, a minute each | a data write lost or dropped, or a flush that lies | 0 pass whole, 0 not broken in a minute, 0 give the known fault they are for; 36 not run |

Controls, each part of the rule taken away: the publication leaves an older witness (`witness-not-moved-on`: `AckedAvailable`); a resume does not take the CRC before for it
(`resume-forgets-the-crc-before`: not run); a block written for a neighbour drops it (`neighbour-drops-the-witness`: not broken in 300 s, 6,248,463, not whole); point 4 of
D42 eased with no witness, the damage after a table read only (`witness-not-asked-read-only`: `CopiesSound`); the same after a restart of the host
(`witness-not-asked-restart`: `CopiesSound`); the witness taken for a CRC in force (`witness-accepts-data`: `CopiesSound`); what it lets pass taken by the CRC before alone
(`witness-with-the-crc-before-alone`: `AckedAvailable`).

**R3, the third CRC in force** (`barrier`):

| Configuration | What | Result |
| --- | --- | --- |
| `BarNew.cfg`, `BarCrash.cfg`, `BarCrashes.cfg`, `BarThree.cfg` | no fault: the chunk never written; a crash; two; three writes | passes, 346,068; passes, 620,191; not run; not run |
| `BarRestart.cfg`, `BarReadOnly.cfg`, `BarTorn.cfg`, `BarDefer.cfg` | a restart of the host; tables read only; the pair torn by sectors; the parity deferred | not run; not run; passes, 1,073,562; not run |
| `BarLostData.cfg`, `BarLostAcked.cfg`, `BarLostPair.cfg`, `BarLostBits.cfg` | one write lost: of the data; the same as 91 asks it; of a copy of the pair; of the publication | passes, 1,646,302; passes, 1,646,302; passes, 2,849,088; passes, 3,087,223 |
| `BarRefused.cfg` | a flush of a sync refused | passes, 5,004,954 |
| `BarDamageReadOnly.cfg`, `BarDamageRestart.cfg` | histories 2 and 3 by themselves | not run; passes, 495,047 |
| `BarLostAckedThree.cfg` | one write of the data lost, three writes of X: 91 open while the third CRC is in force | breaks `AckedAvailable`, as told above |

Controls: no barrier with two CRCs (`two-crcs-no-barrier`: `Available`); the third left in force by the publication (`third-stays-in-force`: not run); taken by a resume
whatever the table says (`third-below-the-table`: not run); a fourth version let in (`no-barrier-at-the-third`: not run); dropped by a block written for a neighbour
(`neighbour-drops-the-third`: not run).

**R4, the parities with the publication** (`s3`, the slice with two parities and a constant that leaves discards out):

| Configuration | What | Result |
| --- | --- | --- |
| `S3Crash.cfg`, `S3New.cfg`, `S3Torn.cfg`, `S3Defer.cfg` | no fault, a crash; the chunk never written; the pair torn; the parity deferred | passes, 1,051,005; passes, 544,991; passes, 566,248; passes, 867,594 |
| `S3LostData.cfg` | one write of the data lost | passes, 2,803,250 |
| `S3LostPair.cfg`, `S3LostParity.cfg`, `S3LostBits.cfg` | one of a copy of the pair, of a parity, of the publication | passes, 2,096,257; passes, 1,464,658; passes, 2,318,774 |
| `S3LostTwo.cfg` | any two of the data, the parities and the copies of the pair: never wrong data | not broken in 60 s, 411,939, not whole |
| `S3LostRestart.cfg` | one write of the data lost, a restart of the host and a crash | passes, 14,729,110 |
| `S3DeferLost.cfg` | one write of the data lost, the parity deferred: never wrong data | passes, 3,041,830 |
| `S3Refused.cfg` | a flush of a sync refused, which drops any of the cache | passes, 2,207,350 |
| `S3DamageReadOnly.cfg`, `S3DamageRestart.cfg` | the data damaged after a read gave it: never wrong data | passes, 194,812; passes, 495,716 |
| `S3Lie1.cfg`, `S3Lie2.cfg`, `S3CacheLost.cfg` | the first flush lies, the second does, the cache is lost: never wrong data | passes, 1,610,445; passes, 1,304,027; passes, 5,790,343 |
| `S3Lie2Strict.cfg`, `S3Lie2Lost.cfg` | the second flush lies: at `strict` nothing is lost; below it a read may fail | passes, 1,309,835; breaks `AckedAvailable`, as expected |
| `S3LieOpen.cfg` | the flush of a resume lies after a restart of the host | passes, 8,544,674 |
| `S3FuaRefused.cfg` | the flush of an emulated FUA refused, of this chunk or another | passes, 2,335,849 |
| `S3NewLost.cfg`, `S3LostThree.cfg` | one write of the data lost: the chunk never written, no wrong data; three writes | passes, 1,291,975; not run |
| `S3Crashes.cfg`, `S3Restart.cfg`, `S3ReadOnly.cfg`, `S3LostReadOnly.cfg`, `S3Three.cfg` | two crashes; a restart; tables read only; those with a write lost; three writes | not run; not run; not run; not run; not run |

Controls: point 4 taken out (`s3-no-cut`: `NotStranded`); one parity that agrees enough (`s3-cut-by-any-parity`: `CopiesSound`); one parity in the stripe (`s3-one-parity`:
`CopiesSound`); no mark in the entry, the parity deferred (`s3-no-mark`: `CopiesSound`); the parities not held back (`s3-parity-not-held-back`: `Readable`); the bit of the
stripe cleared after one flush (`s3-lag-of-one-flush`: `CopiesSound`); a chunk in doubt not settled before the next publication (`s3-doubt-over-a-publication`:
`NotStranded`); nor before a read of it returns (`s3-not-settled`: `CopiesSound`); a repair that leaves no witness (`s3-repair-leaves-no-witness`: `AckedAvailable`).

**The lost cache and point 9** (`rest`, R4 with a pair of a neighbour written with no FUA, which may be lost beside X at rest; `restplain`, the slice as it is with the
same; `former`, with the rule of the resume):

| Configuration | What | Result |
| --- | --- | --- |
| `PlainRestCache.cfg`, `PlainRestLie.cfg` | D61, a first write back of a neighbour, the cache lost or the first flush lying: X at rest | breaks `AtRest`, as expected; breaks `AtRest`, as expected |
| `RestCache.cfg`, `RestLie.cfg` | the same with any rewrite of a neighbour, R4 without point 9 | breaks `AtRest`, as expected; breaks `AtRest`, as expected |
| `RestCacheBack.cfg`, `RestLieBack.cfg` | with point 9: the cache lost; the flush lying, which no read back sees | passes, 28,425; breaks `AtRest`, as expected |
| `RestOwn61Cache.cfg`, `RestOwnCache.cfg`, `RestOwnCacheBack.cfg` | X rewritten, the cache lost: in the order of D61; of R4; of R4 with point 9 | breaks `AckedAvailable`, as expected; breaks `AckedAvailable`, as expected; passes, 3,696,799 |
| `S3CacheTwice.cfg`, `RestCacheTwiceBack.cfg`, `PlainCacheTwice.cfg` | the cache lost twice: R4 without point 9; with it; D61 | breaks `CopiesSound`; passes, 30,252,958; not broken in 25 s, 367,697, not whole |
| `S3LieTwice.cfg`, `PlainLieTwice.cfg` | both flushes of a sync lie: R4; D61 | breaks `CopiesSound`; breaks `CopiesSound` |
| `RBCrash.cfg`, `RBLostData.cfg`, `RBLostPair.cfg`, `RBLostParity.cfg`, `RBLostBits.cfg` | R4 with point 9 whole: no fault; one write lost of the data, a copy, a parity, the publication | passes, 449,580; passes, 1,366,722; passes, 2,332,073; passes, 1,802,750; passes, 2,318,774 |
| `RBRefused.cfg`, `RBRefusedTwice.cfg`, `RBLostTwo.cfg` | one flush refused; two; two writes lost: never wrong data | passes, 2,903,947; passes, 8,899,509; not run |
| `RBCache.cfg`, `RBLie1.cfg`, `RBLie2.cfg` | the cache lost, the first flush lying, the second: never wrong data | passes, 5,163,154; passes, 1,610,445; passes, 1,304,027 |
| `ForRestLie.cfg`, `ForRestCache.cfg` | the rule of the resume: X at rest, the first flush lying; the cache lost | passes, 11,771; passes, 28,425 |
| `ForCrash.cfg`, `ForLie1.cfg`, `ForLostTwo.cfg`, `ForLieDiscard.cfg`, `ForCacheDiscard.cfg` | that rule elsewhere, 118 with its discards last | not run; not run; not run; not run; not run |

**The stripe** (`stripe`, a model of its own: two members and two parities over GF(4), one copy of an entry for both, a recovery in one step), one member at a time:

| Configuration | What | Result |
| --- | --- | --- |
| `StripeOneFour.cfg` | four writes, three crashes, one write lost of the data or a parity: every member reads, and rightly | passes, 709,417 |
| `StripeOneFourTwoLost.cfg` | the same with two lost: never wrong data | passes, 1,736,752 |
| `StripeOneEntries.cfg` | both copies of a pair lost: never wrong data | passes, 103,286 |

Controls. A member does not read: without point 4 (`StripeOneNoWitness.cfg`); with the member written never tried as an unknown (`StripeOneKnown.cfg`). Old data with two
writes lost: one parity that agrees is enough (`StripeOneAnyParity.cfg`); point 4 asked whenever the chunk was published (`StripeOneAnyTime.cfg`), or while no other member
is under way, in place of point 5 (`StripeOneQuiet.cfg`); two members at once (`StripeTwoSilent.cfg`).

**The steps on the way**: point 1 of R4 alone (`nofua`): 12 configurations pass whole, 1 not broken in the time given, 114 with D = 0 among them (`NofLiePair.cfg`); 91
stays, as there is no third CRC (`NofLostAcked.cfg`). The parity with no barrier in the model of the sync (`parfree`): 8 configurations of the sync pass whole, 7 not broken
in a minute, and a parity that neither of its CRCs accepts is reached (`KnownParityNoCrc.cfg`). The bit of the log kept for a second good flush, on the slice as it is
(`lag`): 98, `KnownLieParity.cfg`, passes, 1,846,503; 0 other configurations pass whole; control: one flush (`lag-of-one-flush`: `LogSound`). The slice as it is, the flush
before the ack lying, rewrites alone (`PlainLie2.cfg`): passes, 472,084; the same for a first write gives zeros, 96.

## To bring over

All else of this file is in the main tree with the commit of D68: order A with every rule found on the way, to 171 of its findings; the copies of the metadata, their
configurations and controls; the pairs of faults, in D49. Nothing of the models of this branch goes over by git: they are the text of before order A.

What is still to come goes with 164, the next step (`plan/steps/K10i-model-gaps.md` of the main tree):

- **91.** Its state in [FINDINGS.md](../../docs/en/FINDINGS.md); whether it stays a limit (R1) or is closed, by [the ways](#the-ways) above, together with 164: the parities
  durable before the data goes over the old would close the two histories with two parities as well (reasoned). With it the reason of point 4 of D42 in
  [DECISIONS.md](../../docs/en/DECISIONS.md), which is these histories and not 105 alone; the item of the lost write the drive still gives from its cache in
  [TODO.md](../../docs/en/TODO.md#integrity-and-durability); in [REQUIREMENTS.md](../../docs/en/REQUIREMENTS.md#where-data-is-lost-all-the-same) the lost write beside the
  damage in a stripe written at a crash.
- **The rules that wait for the next change of the models**: 170 in the slice, the cancel of the whole other group (`bu/BI`), 171 (`bu/CZ`).
- [The matrix](K10i-fault-matrix.md#agreed): the histories of 91 as a third positive control of the search for pairs, beside 81 and 96; the pairs of faults here, which it
  need not ask again for the protocol (`mk_*_pairs.py`), and the contract by which to judge a pair with a restart of the host (`Unseen`, `bu/SO`).
- R3 as an option turned down, if the user agrees; the parity with no barrier in [TODO_OPTIMIZATION.md](../../docs/en/TODO_OPTIMIZATION.md#write-back-and-flushes). The
  second half of R4 as it was built on the first stays in `~/.cache/dcorr-tla/variants-91/h2`.

## Open questions

- 91: a limit at every level, or closed with 164.
- R2: whether the witness goes into the format. Only 91 rests on it, and not all of it since the two histories with two parities. With a new CRC of 64 bits it takes no
  room.
- Whether the format keeps a bit of a chunk free for an order with two waits, once wanted. The second half had its mark there. On order A it would have to be thought out
  anew: every crash could leave old data under a new table.
- A write that something waits for and the drive refuses every time: the settle of D61, and the repair of a member before the parity is computed (point 4 of D42). The
  user's word to the main tree, 2026-12-24, 02:20: past two refusals no guarantee is owed ([D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands)),
  only the wait has to end. So what waits fails as one refused itself, stays in RAM, the flush from above gets its error, and reads go on. Reasoned, in the TODO of the main
  tree for the driver; no model asks it.
- Whether the limit of two chunks of a stripe under way at a crash, with a third one lost, can be moved: for the matrix.
