----------------------------- MODULE TableLive -----------------------------
(* Whether a suspend, Table.tla, comes to an end, whether its writes succeed *)
(* or not: it waits for the write backs, the parity, the resync and the      *)
(* catch-up of the stripe and for a sync, and a rule that keeps one of them   *)
(* waiting for ever breaks no invariant.                                      *)
EXTENDS Table

(* As in SyncLive.tla, of the steps of a table live or ending. *)
TFair ==
    /\ \A c \in Chunks : SF_tvars(Settle(c) /\ Same) /\ SF_tvars(Repair(c) /\ Same) /\ SF_tvars(Mend(c) /\ Same) /\ SF_tvars(WriteBack(c) /\ Same)
    /\ \A S \in (SUBSET Chunks) \ {{}} : SF_tvars(WriteBatch(S) /\ Same)
    /\ SF_tvars(SetLog /\ Same) /\ SF_tvars(ParityWrite /\ Same) /\ SF_tvars(Resync /\ Same) /\ SF_tvars(CatchUp /\ Same)
    /\ SF_tvars(SyncBits /\ (ram'.fq = ram.fp \/ ram.fp = ram.ft) /\ Same)
    /\ WF_tvars(SyncStart /\ Same) /\ WF_tvars((SyncRedo \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3) /\ Same)
    /\ WF_tvars(Suspended)
TLiveSpec == TInit /\ [][TNext]_tvars /\ TFair
SuspendEnds == [](table = "ending" => <>(table # "ending"))
=============================================================================
