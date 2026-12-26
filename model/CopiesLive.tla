----------------------------- MODULE CopiesLive -----------------------------
(* Whether the copies, Copies.tla, come to rest: once the layer above writes *)
(* no more, and no more faults come, all is written back, every generation   *)
(* is published, no block waits to be written again, the entries of every    *)
(* chunk discarded are zeroed and every stripe is resynced. A rule that      *)
(* makes a write back wait, or a sync hold a block back, breaks no invariant *)
(* if it waits for ever.                                                     *)
EXTENDS Copies

(* Nothing is left to do, but a flush from above, as the next one may always *)
(* come. A chunk whose data no CRC takes, and no parity gives, keeps its     *)
(* stripe marked.                                                            *)
Quiet ==
    /\ Idle /\ ram.job = None /\ Drained /\ ~ram.redo
    /\ ~ram.clears /\ ram.since = {} /\ ram.zero = {} /\ ~Dirty /\ ram.pub = ram.tbl
    /\ \A c \in ram.marked : c \in ram.bit /\ ~Passes(c)

(* A first flush of a sync that does not hold the block back: it goes on to  *)
(* publish what was written, or all of that is published already.             *)
Lets ==
    \/ ram'.pc = "bits" /\ ~ram'.hold
    \/ ram'.pc = "zero" /\ env.pubs = {Pub(ram.bit, ram.pub)}

(* The worker leaves nothing that it could do again and again undone, what   *)
(* has begun goes on, a table that is down resumes; and the parity of        *)
(* another chunk of the block does not hold it back at every sync.           *)
Fair ==
    /\ \A c \in Chunks : SF_vars(SettleData(c)) /\ SF_vars(Resync(c)) /\ SF_vars(Discard(c)) /\ SF_vars(Repair(c)) /\ SF_vars(RebuildAbove(c))
    /\ \A S \in (SUBSET Chunks) \ {{}} : SF_vars(StartWriteBack(S))
    /\ SF_vars(SyncFlush /\ Lets) /\ SF_vars(SyncStart)
    /\ WF_vars(SettlePair \/ LeadWrite \/ TrailWrite \/ PairFlush \/ PairWrite \/ PairAgain \/ DataWrite)
    /\ WF_vars(SyncRedo \/ SyncFlush \/ SyncBits \/ SyncZero \/ SyncLast)
    /\ WF_vars(Resume)
LiveSpec == Init /\ [][Next]_vars /\ Fair
ComesToRest == []<>(~Up \/ ram.shut \/ ~Known \/ Quiet)
=============================================================================
