------------------------------ MODULE SyncLive ------------------------------
(* Whether the sync, Sync.tla, comes to an end: once the layer above writes  *)
(* no more, and no more faults come, all is written back, every parity is     *)
(* written, nothing is held back and the bit of the stripe is clear. A rule   *)
(* that makes a write back wait, a sync hold a generation back or the bit of  *)
(* a stripe stay (103, 154, 98, D66) breaks no invariant if it waits for      *)
(* ever.                                                                      *)
EXTENDS Sync

(* Nothing is left to do, but an entry that failed, which the next flush     *)
(* from above tries again, with the bit of its stripe, and a stripe that      *)
(* cannot be recomputed.                                                      *)
Quiet ==
    /\ Idle /\ Dirty \subseteq ram.failed /\ ram.pent = None /\ ram.defer = None /\ ram.since = {} /\ ram.zero = {} /\ ~ram.redo
    /\ ram.marked => ram.stuck
    /\ ram.log => ram.marked \/ Dirty # {}

(* The worker leaves nothing that it could do again and again undone, a sync  *)
(* that has begun goes on, a table that is down resumes; and another stripe   *)
(* of the block of the entries of the parities does not hold it back at       *)
(* every sync.                                                                *)
Fair ==
    /\ \A c \in Chunks : SF_vars(Settle(c)) /\ SF_vars(Repair(c)) /\ SF_vars(Mend(c)) /\ SF_vars(WriteBack(c))
    /\ \A S \in (SUBSET Chunks) \ {{}} : SF_vars(WriteBatch(S))
    /\ SF_vars(SetLog) /\ SF_vars(ParityWrite) /\ SF_vars(Resync) /\ SF_vars(CatchUp)
    /\ SF_vars(SyncBits /\ (ram'.fq = ram.fp \/ ram.fp = ram.ft))
    /\ WF_vars(SyncStart) /\ WF_vars(SyncRedo \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3)
    /\ WF_vars(Resume)
LiveSpec == Init /\ [][Next]_vars /\ Fair
ComesToRest == []<>(~Up \/ ram.shut \/ Quiet)

(* With no fault nothing is noted as failed: no flush from above ends with   *)
(* an error, after which a file system goes read only, nothing is written    *)
(* again, no stripe is given up. An error breaks no promise, so no other      *)
(* question sees a needless one.                                              *)
NoFalseError ==
    n.failures = 0 /\ n.lies = 0 /\ n.losses = 0 /\ n.damage = 0 =>
        /\ ~ram.erred /\ ~ram.broken /\ ~ram.missed /\ ~ram.redo /\ ~ram.again /\ ~ram.stuck /\ ~ram.shut
        /\ ram.failed = {} /\ ram.unsure = {}
=============================================================================
