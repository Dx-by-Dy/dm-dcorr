----------------------------- MODULE SyncKnown -----------------------------
(* What RAM takes for good is good by what is durable: a parity on the       *)
(* device that RAM accepts by a CRC the next table would not have is given    *)
(* now and lost with a crash. Asked at rest, with nothing in the cache of the *)
(* device and no write lost still given by it.                                *)
EXTENDS SyncGiven
AtPeace == ram.pc = "idle" /\ ~ram.shut /\ vol = NoVol /\ n.cached.par = Each(None) /\ n.cached.data = All(None)
KnownParity == AtPeace => \A i \in Rows : ram.pbit[i] /\ ParityGood(i) /\ dev.PB[i] => dev.par[i] \in InForce(dev.F[i], dev.XF[i])
KnownMember == AtPeace => \A c \in ram.bit : Passes(c) /\ dev.W[c] => dev.data[c] \in InForce(dev.E[c], dev.X[c])
=============================================================================
