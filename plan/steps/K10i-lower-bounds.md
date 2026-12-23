# K10i, what cannot be better: the sources

The sources named from memory in [the matrix of faults](K10i-fault-matrix.md#agreed), under "What cannot be better", found and read in the
night of 2026-12-23: what each proves, under which assumptions, and whether it carries over to one driver over one drive. Nothing was run.
Nothing of it is in [RESEARCH.md](../../docs/en/RESEARCH.md) yet; what would go there is said at each.

**Marks.** *Read whole*; *read in part*, with the part; *abstract only*; *not found*. *Ours* marks our own reasoning, which no source says.

**What the driver is, in their words** (ours). One process that never lies and that forgets all it has in RAM at a crash, and one store that
keeps blocks: it may lose, keep back or give back an older block, but makes up nothing a CRC accepts. The driver after a crash is a new
process: all it learns of the one before, it learns from the store. There is no second store, and nobody else to ask.

## 1. Fork consistency, and a store gone back to an older state

- D. Mazières, D. Shasha, *Building secure file systems out of Byzantine storage*, PODC 2002, as
  [NYU TR2002-826](https://cs.nyu.edu/media/publications/TR2002-826.pdf). **Read whole.**
- J. Li, M. Krohn, D. Mazières, D. Shasha, *Secure Untrusted Data Repository (SUNDR)*, OSDI 2004
  ([PDF](https://css.csail.mit.edu/6.858/2020/readings/sundr.pdf)). **Read in part**: 3 to 3.2, the note on waiting in 3.4, 9.

**What is proved.** Of the first: a set of operations is fork consistent if they have a partial order in which each client's own are ordered and
all below any one are totally ordered (the protocol correctness theorem, 4.1); and three protocols have it "whether or not the server
obeys the protocol" (4.2 to 4.4). So a server that hides one change of a user from another can never again show either the changes of the
other without being seen.

**What is not proved.** That nothing stronger is possible. SUNDR says it, "Fork consistency is the strongest notion of integrity possible
without on-line trusted parties" (3.2), and gives the reason in three sentences: A writes and goes off line, B comes and cannot tell a server
that dropped the write from an A that never wrote. That is a pair of histories, as ours of 81, but no theorem.

**The assumptions.** Signatures nobody forges and a hash with no collisions; several clients, who may meet; and, said in passing in the
introduction of the first, "a small amount of persistent storage" of each client, to remember the last version it signed.

**Does it carry over?** The way of proof does, the protocol does not (ours):

- With its RAM the driver is a client with a memory of its own: whatever older block the drive gives back, RAM can tell. That is the ground of
  the fresh chunk (D51), the kept entries (D56) and the table of generations in RAM.
- After a crash it is a client that lost that memory. If the drive gives back, whole, an image it could have had after an earlier crash with
  no fault, the resume does what it would have done then, and what was acknowledged since is gone with no sign. No format on that drive and
  no rule helps. It takes a memory off the drive, the "trusted party" of the source.
- What the drive can do in part is another matter: once one block survives that tells of the newer state, the older ones beside it can be told.
  So the use of generations is to turn "gone back in part" into "seen", never "gone back whole".

**For RESEARCH.md**: the definition of fork consistency in a sentence, the pair of SUNDR 3.2, and the two points on what RAM changes.

## 2. What a process has to be told: Chandy and Misra, Halpern and Moses

- K. M. Chandy, J. Misra, *How processes learn*, PODC 1985
  ([PDF](https://authors.library.caltech.edu/92258/1/p204-chandy.pdf)). **Read whole**, through a poor text layer; the proof of theorem 1 is
  left out in the paper itself. The version in Distributed Computing 1(1), 1986, which the paper names as the full one, **not found** free.
- J. Y. Halpern, Y. Moses, *Knowledge and common knowledge in a distributed environment*, as
  [arXiv cs/0006009](https://arxiv.org/pdf/cs/0006009). **Read in part**: 4, the view-based definition in 6, 7, and 8 to theorem 8.

**What is proved.** Chandy and Misra: a process *knows* a fact if the fact holds in every computation the process cannot tell from this one
(4.1). If it did not know a fact local to others and later does, there is a chain of messages from them to it in between, and its last step is
something it receives (theorem 5, how knowledge is gained); losing knowledge takes a chain the other way (theorem 6). Halpern and Moses: where
messages may be lost, or their delay has no bound, nothing becomes common knowledge that would not be so with no message received (theorems 5
and 7), so two generals can never agree to attack together (corollary 6).

**The assumptions.** Messages alone carry anything; a process knows by its whole computation so far, so it **never forgets**: there is no crash
that takes its memory. Halpern and Moses have a weaker *view*, a function of the history, under which a crash could be put in.

**Do they prove that a link "durable before" is needed? In part** (ours, from theorem 5):

- *The wait for the drive is needed.* That A is on the medium is a fact local to the drive. The driver comes to know it only by something
  it receives from the drive, sent after it became so: the end of a flush or of a write with FUA. An ack that has to be true needs that knowledge,
  so it comes after that answer. No cleverness spares the wait, only a weaker promise does.
- *The link between two writes, A durable before B is sent, is not proved needed.* Nobody acts at the moment B lands. The one who acts is the
  resume, on seeing B, and it needs to know A then, that is, A has to hold in every history that leaves this image. If B may land without A, there
  is a history where it does not, so either the link stays, or something else in the image tells the two apart, or the resume does what is
  right in both. This is question 2 of the plan word for word, and the definition of knowledge is its proof: a pair of histories with one
  image and no act right in both is what "does not know" means.
- *Common knowledge is not needed*, so the theorems of Halpern and Moses take nothing from us. No two parties have to act at once here; one level
  is enough, the driver knows that the drive has it.
- *A lie is outside.* Knowledge is of what is true. A flush that lies makes the answer of the drive say nothing, and then theorem 5 says that
  nobody can know: which is why no driver closes a drive that always lies.

**For RESEARCH.md**: the definition of knowing by histories that cannot be told apart, theorem 5 for the wait before an ack, and that common
knowledge does not come into it. It gives the search for pairs its name and its place.

## 3. The least number of durable writes for a write and for a read

- N. Cohen, R. Guerraoui, I. Zablotchi, *The inherent cost of remembering consistently*, SPAA 2018, as the
  [report of EPFL](https://infoscience.epfl.ch/record/232484/files/spaa-techrep.pdf?version=1). **Read in part**: 1 to 3, the end of 5, 6
  whole, 7, 8; not the listings of the construction.
- R. Guerraoui, R. Levy, *Robust emulations of shared memory in a crash-recovery model*, ICDCS 2004
  ([PDF](https://infoscience.epfl.ch/record/83824/files/paper.pdf?version=1)). **Read in part**: I to IV with the proofs of both theorems, the
  second algorithm, the first of the measurements; not the proof of the algorithm to its end. It is the paper RESEARCH.md cites with its bounds
  not read. The [thesis of Levy](https://infoscience.epfl.ch/items/e7415266-cef6-445f-aa09-78889951ac73?ln=en) not looked at.

**What Cohen et al. prove.** For any lock-free object that survives a crash of the whole system there is an execution where n processes update at
once and each needs a persistent fence of its own (theorem 6.3); and a construction needs no more than one for an update and none for a read
(theorem 5.1). The fence there is our flush: writes before it are durable once it ends, in any order among them. The part that is about several
processes says that one cannot lean on another that may be stopped. The part for one process they call trivial: with no fence before the
answer, a crash after it leaves what was there before.

**What Guerraoui and Levy prove.** Logs that go in parallel count once, so their measure, *causal logs*, is the length of the chain, as ours is
of flushes. A write needs two in some run if a write cut by a crash has to be over before the next of the same process (theorem 1), one if it may
overlap it. **A read needs one** (theorem 2): three runs, a reader that forgets at a crash and logged nothing before it answered may give the
new value, then the old. Their logs are honest and none is lost; channels may lose messages, and a
  majority of the processes comes back.

**Does it carry over?**

- *One flush before the ack is the least, for any order and any format.* The trivial half of Cohen et al. holds for us as it stands. The other
  half, no more than one, holds with an honest drive for whoever writes anew each time in a record that checks itself, a log. We have two at a
  first write back and three at a rewrite (the pair, the data, the table), counted from D61. So what we pay over the least is the price of
  writing in place and of finding a lost write, not of crash consistency (ours).
- *Theorem 2 is the rule of our reads after a crash, and carries over nearly word for word.* One process is enough: the reader before the crash and
  after it. Where the image allows two versions, a read that gives one of them and leaves the image as it is can be followed by a crash and a
  read that gives the other, unless the choice is fixed by the image alone. So one of two is needed: a rule that gives the same from the
  same image, whatever the drive drops, or something durable before the answer. That is point 5 of D61 (94), point 4 of D54 (79, 82) and the
  old rule of the settle. It says that these three are not to be got rid of, only paid at another moment.
- *Theorem 1 does not.* Its proof needs others who read while the writer recovers, and no bound on delays; the driver finishes its resume
  before it serves.
- *Faults are not in it.* Neither has a lost log or a fence that lies, so neither says how many copies, only how long the chain.

**For RESEARCH.md**: in place of the "[to check]" there, theorems 1 and 2 with their numbers, and that the bounds are of a chain, with honest
logs; and the one flush of Cohen et al. as the least, beside our two and three.

## 4. How many copies, when a copy may go back to an older state

- J.-P. Martin, L. Alvisi, M. Dahlin, *Minimal Byzantine storage*, DISC 2002, as
  [UT Austin TR-02-38](https://www.cs.utexas.edu/ftp/techreports/tr02-38.pdf). **Read in part**: 1, 2, 4, 5, 6.1, 6.4, A.2.
- S. Keshavarzi, G. Chockler, A. Gotsman, *TEE is not a healer: rollback-resistant reliable storage*, DISC 2025
  ([extended version](https://arxiv.org/pdf/2505.18648)). Not in the list, found on the way, and the nearest to us. **Read in part**: 1 to 3,
  the statements of 4, the proofs of the lower bounds.

**What is proved.** Martin et al.: with f servers that may do anything, no live protocol has even the weakest kind of read with 3f servers, so
3f + 1 are needed (theorem 2), signed data or not; 2f + 1 if the writer need not know when its write is done (theorem 4). The faulty servers of
the proof do one thing only, they answer from a state they were in before (lemma 5). Signatures catch a lie "as long as they don't lie by
replaying some older value" (5). Keshavarzi et al. have just that fault, a replica that restarts with an older version of its state: with at
most k faulty, r of them rolled back, and b good ones that restart, n ≥ 2k + min(b, r) + 1 replicas, and no fewer (theorem 1). The proof puts
two runs together so that a read after the write sees what a read before it saw.

**The assumptions.** The network is asynchronous: who does not answer cannot be told from who is slow, so one goes on without k of them. The
replicas fail apart from each other.

**What is left on one drive** (ours).

- *The counts are not ours.* A read of a drive ends, with the block or an error, so all copies are asked and nobody is left out. Then f + 1 copies
  with a generation in each are enough against f stale ones, the largest wins, and f + u + 1 if u more do not read. No fewer do: with f copies, all
  may be stale, and that is the image of before.
- *What carries over is that fault and the proof.* A lost write is a replica rolled back; a CRC is their signature, and helps no more against it.
- *Copies on one drive do not fail apart*, which the count takes for granted. All copies that rest on one flush are one replica against a flush that
  lies or is refused. So the count is of flushes: against one lie the copies of a claim need two batches with a flush after each, and that is
  the split of 96. No format spares it where the last batch holds all that is new, see the end of this file.

**For RESEARCH.md**: the model of Keshavarzi et al. with theorem 1, in place of "f Byzantine ones 3f + 1", which is about another thing; f + 1 for
copies all of which are read, as ours; and that a copy counts once for each flush it does not share.

## 5. Are two chunks and two or three crashes enough?

- E. A. Emerson, K. S. Namjoshi, *Reasoning about rings*, POPL 1995, and *On reasoning about rings*, IJFCS 14(4), 2003: **not found** free. Its
  theorem is taken from a [thesis that restates it](https://arxiv.org/pdf/1808.09430) (theorem 32 there).
- E. A. Emerson, V. Kahlon, *Reducing model checking of the many to the few*, CADE 2000, as
  [UT Austin TR-00-03](https://www.cs.utexas.edu/ftp/techreports/tr00-03.pdf). **Read in part**: 1, 2, the statements of 4 and 5, 7.
- R. Lotan, E. Frenkel, S. Shoham, *Proving cutoff bounds for safety properties in first-order logic*, 2024
  ([arXiv](https://arxiv.org/pdf/2408.10685)). **Read in part**: 1, 2, the start of 3.
- On crashes: H. Chen et al., *Using Crash Hoare Logic for certifying the FSCQ file system*, SOSP 2015
  ([PDF](https://pdos.csail.mit.edu/papers/fscq:sosp15.pdf)), 4.2 and 4.3; T. Chajed et al., *Verifying concurrent, crash-safe systems with
  Perennial*, SOSP 2019 ([PDF](https://pdos.csail.mit.edu/papers/perennial:sosp19.pdf)), the part on recovery; J. Mohan et al., *Finding
  crash-consistency bugs with bounded black-box crash testing*, OSDI 2018 ([arXiv](https://arxiv.org/pdf/1810.02904)), the bounds and the limits.
  **Read in part**, these places only.

**What is proved.** A cutoff is a size such that what holds up to it holds for every size. Rings that pass a token with no value in it: 2 processes
for a property of one, 4 for one of any two. Processes that look at each other through guards all "some other is in" or all "every other is in":
about as many as the process has states, and fewer for a safety property. In general there is none, the question is undecidable. Lotan et al.
give the way for any one system: show that a bad run with n > k has a bad run with one less, the one left out chosen by a formula.

**Does it carry over?** No theorem fits as it stands: chunks meet in a block written whole and in a flush, not in a token or a guard. But both
halves of the question have a way (ours, not tried):

- *Chunks.* The property is of one chunk. Put in place of all the others one neighbour that may write the block at any moment, at any step of its
  own, and be cut there. If the chunk is safe beside it, it is safe beside any number, as whatever many do, this one may do. `Neighbor`,
  `NeighborEntries` and `NeighborSync` of the slice are such a neighbour, but bound: idle worker, nothing in the cache of the drive. So the
  question is not two chunks or three, but whether that neighbour may do all a real one does.
- *Crashes.* No cutoff speaks of them, as a crash is no process. Two ways. The one of FSCQ and Perennial: what a crash may leave is a condition
  that recovery needs and keeps, also when cut itself; then any number is safe, by one step of proof. And one for a checker: after a crash the
  RAM is gone, so the state is the image, the history of the contract and the faults left. If the third crash leaves no such state that the
  first two did not, no later one will, and three are enough, for good, within the writes allowed between two crashes. The generations have
  to be renumbered by their order, or no two states are ever the same.
- *What was seen.* Mohan et al.: 24 of 26 known crash bugs of file systems need three operations or fewer, and all a crash after an fsync. That
  is a count, no proof, and they leave out what is our case, a crash amid an operation.

**For RESEARCH.md**: cutoffs in a sentence with "undecidable in general", the condition recovery keeps, and the test by the states after a crash.

## 6. The parity a small write has to change, and what m parities can put right

- M. Blaum, J. Bruck, A. Vardy, *MDS array codes with independent parity symbols*, IEEE Trans. Inf. Theory 42(2), 1996
  ([PDF](https://authors.library.caltech.edu/9155/1/BLAieeetit96.pdf)). **Read in part**: the abstract, 1, IV.
- V. Guruswami, A. Rudra, M. Sudan, *Essential coding theory*, a [draft of the book](https://cse.buffalo.edu/faculty/atri/courses/coding-theory/book/web-coding-book.pdf).
  **Read in part**: 1.4, exercise 1.8, 4.3.
- M. Blaum, R. Roth, *On lowest density MDS codes*, 1999: **abstract only**.

**What is proved.** An MDS code has the largest distance there can be for its room, d = m + 1 with m parities (the Singleton bound, theorem 4.3.1).
From it both answers:

- *Any change of one data member changes all m parities* (IV, called trivial there). Else two words of the code would differ in m places or fewer. Counted in
  bits it is worse: with two data members or more, a change of one bit changes more than m bits of parity on average (proposition 4.3).
- *With the places known m losses are put right, and no more; with s known and e not known, 2e + s ≤ m.* So with m = 1 a wrong member that nobody
  points at is seen but cannot be named; with m = 2 one can.

**Does it carry over?** Whole, as arithmetic, with no word about crashes or drives.

- *1 + m writes for a small write is the least* of any code that stands m losses, sooner or later; deferred parity (D39) puts m of them off and spares
  only those that a later write to the stripe covers.
- *The place is what the CRCs give.* A member that fails its CRC is a known place. A member or a parity that is old and passes an old CRC is an
  unknown one, and costs two. So a generation that tells it stale is worth a parity.
- *The CRC does more than the bound allows a code alone*, as it checks the value after the rebuild: the tries of D44 name a wrong member at the
  cost of a try each. The bound is of the code; with the CRC beside it the limit is that of 34.

**For RESEARCH.md** or `docs/en/ECC.md`: 2e + s ≤ m with the place of a stale member, for the scrub (K11); that 1 + m is the least.

## 7. The least number of flushes: what else there is

No theorem was found that gives the fewest flushes for an order of writes with faults. What is near:

- V. Chidambaram et al., *Consistency without ordering* (NoFS), FAST 2012 ([PDF](https://research.cs.wisc.edu/adsl/Publications/nofs-fast12.pdf)). **Read
  in part**: 2, 3, 4.4, 6. A file system with no ordering point at all: each block tells whom it belongs to, and with a time in it also which
  version, checked at a read; proved in a logic of its own, the proof in a report not looked at. What it pays: nothing is promised durable, and its
  bitmaps are not kept but found again by a scan.
- V. Chidambaram et al., *Optimistic crash consistency* (OptFS), SOSP 2013 ([PDF](https://research.cs.wisc.edu/adsl/Publications/optfs-sosp13.pdf)). **Read in
  part**: 4.1 to 4.3.5. A checksum over a transaction takes the place of the flush before its commit. But a block may be used again only after the
  drive has told that its freeing is durable: what was overwritten in place cannot be brought back, "even if there is a checksum mismatch" (4.3.5).
- G. Coccimiglio, T. Brown, S. Ravi, *The fence complexity of persistent sets*, 2023 ([arXiv](https://arxiv.org/pdf/2309.05230)). **Abstract and the
  statements**: if a write cut by a crash may not come to light later, a read has to flush too (theorem 2). The same as theorem 2 of
  Guerraoui and Levy, found another way.
- S. Amaro et al., *Bentō: optimizing persistent memory programs*, 2026 ([arXiv](https://arxiv.org/pdf/2603.01889)). **Abstract, 1 in part and the
  end**: the "minimum set of persistency constraints" of a program is named there as work to come, to be sought by trying with an oracle that tells
  whether the program is safe. So the search of the plan, a link taken out and a pair looked for, is not known to be done.

**What follows for us** (ours, a guess that the search can test): NoFS and OptFS cut the links that our table calls *intent* and *publication*, as a
reader can tell a word without its thing. They do not cut a *replacement* in place: the reader sees that the old is gone and has nothing to go to.
So of the longest chain, a link of replacement goes only if the old is kept beside the new, as D61 does with the CRC before; the others may go by a
witness, if one is on the drive and does not rest on the same flush.

**For RESEARCH.md**: OptFS with the place on reuse, NoFS with its price, and the guess marked as ours. The line "IRON file systems [to check]"
there can point to OptFS 4, which cites that paper for the transactional checksum; it was not read here either.

## The two histories of finding 81

The first worked proof that no rule can do better: two histories with one image, and nothing a resume may answer is right in both. From the
outside review of 2026-12-21, which found them with a model checker; written out here from its traces and gone through by hand, not run again.

**The protocol** is that of K10i on that day, before D54 as it was chosen: two copies of the block of the bitmap of written chunks, W1 and W2, written in
turn with a flush after each; the zeroing of the leading copy in the batch of W1, before the ack; the trailing copy after it; and a resume that
writes what it decided, W1 and the zeroed entries, **in one batch**.

**What is written below.** D the data of chunk X, P the parity as the value of X it encodes, L and T its two copies of the CRC as the value they accept, `-`
if empty. W1 and W2 as generation and bit of X, G1 and G2 the same of the log. All is what the *medium* holds after the step. X holds the value A
at the start, written and settled.

*History 1, the data is due.*

| Step | D | P | L | T | W1 | W2 | G1, G2 | The contract allows |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0. The start | A | A | A | A | 0, set | 0, set | 0, clear | A |
| 1. X discarded: the log set, the parity made 0, L zeroed with W1, W2, then T, the log cleared | A | 0 | - | - | 1, clear | 1, clear | 2, clear | A or 0 |
| 2. A write of A to X, its parity deferred: the log set, L, the data | A | 0 | A | - | 1, clear | 1, clear | 3, set | A or 0 |
| 3. A sync: a flush, W1 and T, a flush | A | 0 | A | A | 2, set | 1, clear | 3, set | A or 0 |
| 4. W2 with generation 2: **the drive loses it** and says it is done; a flush; the ack of a flush from above | A | 0 | A | A | 2, set | 1, clear | 3, set | **A** |
| 5. Another chunk of the block changes: W1 is written, and a crash tears it | A | 0 | A | A | torn | 1, clear | 3, set | **A** |

*History 2, zeros are due.*

| Step | D | P | L | T | W1 | W2 | G1, G2 | The contract allows |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0. The start | A | A | A | A | 0, set | 0, set | 0, clear | A |
| 1. A write of the same A to X, with its parity and a sync: no bit changes; the log set and cleared | A | A | A | A | 0, set | 0, set | 2, clear | A |
| 2. X discarded: the log set, the parity made 0 | A | 0 | A | A | 0, set | 0, set | 3, set | A or 0 |
| 3. A sync: L zeroed with W1, **the drive loses the zeroing** and says it is done; a flush; W2; a flush; the ack | A | 0 | A | A | 1, clear | 1, clear | 3, set | **0** |
| 4. A crash before T is zeroed | A | 0 | A | A | 1, clear | 1, clear | 3, set | **0** |
| 5. A resume reads both copies clear and decides zeros; it writes W1 with generation 2 and zeroes L and T in one batch; a crash tears W1 and drops the rest | A | 0 | A | A | torn | 1, clear | 3, set | **0** |

**The two last rows are one image**, generations and parity included. The first allows A alone, the second 0 alone. Each has one lost write, and crashes.
So of what a resume may do on this image, giving A is wrong data in history 2, giving 0 is wrong data in history 1, and failing the read breaks
point 1 of [D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) in both. An error is the best there is.

**What the proof says, and what it does not:**

- No rule for *what to take* helps, whatever it compares: all a resume can read is the same.
- It is of one format and one order. A third thing that the two would have left different ends it: in history 1 that the write of W2 was seen to
  be lost, in history 2 that the zeroing was; or the last good copy left alone, which D57 does, so that step 5 of history 1 tears no copy that was
  needed.
- **It leans on the resume of that day.** Step 5 of history 2 needs W1 and the zeroing in one batch. A resume that made the zeroing durable first, and
  only then wrote W1, would not reach this image with one lost write, as far as could be seen by hand. So the words of finding 81, "no rule of a
  resume tells them apart", hold for the image; for every *order* of a resume they are not shown. Nothing hangs on it today, as D57 took another way.
- For the search of the plan: a history has to carry the steps of earlier resumes, so a rule taken out changes the histories too. The pair stays a proof
  only against rules that act the same until the image.

**A second pair, by hand, for 96** (ours, from the text of D61 and the slice, not run). *History a*: X holds A, acknowledged long ago; the log is set for
a write to another member of the stripe, and a crash comes before anything of it is sent. *History b*: X holds A, acknowledged; X is discarded, the log
set; the flush before the ack lies, zeros are acknowledged, and a crash drops the whole publication and the zeroed entries. The medium holds the same:
the data A, both copies of its CRC, its bit set, the table of before, the bit of the log set. The first allows A alone, the second 0 alone. So **with all of the
publication under one flush no format and no rule closes the half of 96 with a discard**; the second flush of `strict`, or something durable with FUA
before the ack, is needed. For the other half, a first write back, no such pair was found: there the pair of CRCs and the data are durable by the
first flush, and the image still tells of them.

**Added on 2026-12-23, in the day.** For the half of 96 with a first write back there is a pair too: the write alone, and the write with a discard after it, each acknowledged under
the lie. The model checker gave both, with one image ([the step](K10i-sync-and-format.md#96-with-a-first-write-back-no-way-without-a-flush-more-2026-12-23)).
