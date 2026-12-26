--------------------------- MODULE SyncLostBeside ---------------------------
(* What is left of 91 with two parities: the device has lost a write that a  *)
(* sync has published, so the parities alone give the chunk, and nobody has  *)
(* seen it, as the cache of the device still gives the data. Then the chunk  *)
(* is rewritten with another of its stripe, or discarded beside a write, and *)
(* a crash leaves one parity from before and one from after, with the data   *)
(* of the other chunk gone over: more unknowns than parities, so no rule of  *)
(* a rebuild gives it, and its read fails.                                   *)
EXTENDS SyncGiven

(* The short way to it: nothing of the cache is written unasked, the first   *)
(* write is the one lost, the others come once a sync has published it, and  *)
(* the crash after all of them.                                              *)
LostThenBeside ==
    /\ ~Destage
    /\ n'.losses > n.losses => n.writes = 1
    /\ n.writes = 1 /\ n'.writes = 2 => n.losses = 1 /\ ram.pc = "idle" /\ ram.since = {} /\ ram.pent = None
    /\ n'.crashes > n.crashes => n.writes = MaxWrites /\ n.losses = 1
=============================================================================
