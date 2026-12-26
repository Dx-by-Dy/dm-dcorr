----------------------------- MODULE SyncGiven -----------------------------
(* What the model of the sync, Sync.tla, does not ask of its members with a *)
(* fault. Given there is false where a kept entry gives the read, and       *)
(* AckedGiven asks only of a member with one value the contract allows,     *)
(* where one whose rewrite a crash has cut has two, the old and the new.    *)
EXTENDS Sync

(* Every member is given, the old value or the new, by its data, by the     *)
(* parities or by its kept entry (D56).                                     *)
GivenOrKept ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) => ram.kept[c] # None \/ Passes(c) \/ Rebuilds(c)
(* The same but for 91, see AckedGivenBut91.                                *)
GivenBut91 ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) =>
            \/ ram.kept[c] # None \/ Passes(c) \/ Rebuilds(c)
            \/ Two(c) /\ ram.marked /\ Solved(c) \cap {ram.L[c], ram.T[c]} # {}
(* With two parities: a member at rest, whose entry nobody has written since  *)
(* the start, is given, whatever came to the others of its stripe, with one  *)
(* fault and any crashes; so is one whose discard a crash has undone. It is   *)
(* asked where data is damaged, where GivenOrKept would be too much: new data *)
(* damaged before its parity is written is a limit (REQUIREMENTS).            *)
RestGiven ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Written : Below(c) /\ hist[c].can = {Old} /\ dev.E[c].g = 0 /\ vol.E[c] = None =>
            Passes(c) \/ Rebuilds(c)
(* With no fault, no crash, the first or a later one, leaves a parity with no *)
(* CRC in force that accepts it (138, 151); one never written counts as       *)
(* zeros by its bit.                                                          *)
ParityKept == ram.pc = "down" => \A i \in Rows : ~dev.PB[i] \/ dev.par[i] \in InForce(dev.F[i], dev.XF[i])

(* Fewer steps, for a history that lies deep, as an ACTION_CONSTRAINT: what   *)
(* breaks with them breaks without. The device writes nothing of its cache    *)
(* unasked, and the block of the parities is written for another stripe, or   *)
(* held back for it, only after a crash.                                      *)
OthersAfterTheCrash ==
    /\ ~Destage
    /\ NeighborF => n.crashes > 0
    /\ ram.pc = "bits" /\ n.crashes = 0 /\ ~ram.again /\ ~ram.half =>
        /\ ram'.pc = "flush2" => ram'.fq = ram.fp
        /\ ram'.pc = "ack" => ram.fp = ram.ft
(* And for one that needs a restart of the host and then the power gone      *)
(* (151): nothing of the cache is written unasked, the restart comes before   *)
(* the crash, the second write once the first is over, and only a write of    *)
(* the first is lost.                                                         *)
RestartFirst ==
    /\ ~Destage
    /\ n'.crashes > n.crashes => n.restarts = 1
    /\ n'.writes = 2 /\ n.writes = 1 => ram.pc = "idle" /\ ram.since = {} /\ ram.pent = None /\ ~ram.log /\ vol = NoVol
    /\ n'.losses > n.losses => n.writes = 1
(* And for the write of a member lost beside another of its stripe (154): the *)
(* crash comes before the sync after the lost write has ended. Later the lost *)
(* write is as damage in a stripe written at a crash, before its resync, a     *)
(* limit (REQUIREMENTS): with one parity nothing gives that member then.       *)
CrashInWindow == n'.crashes > n.crashes => \E c \in Chunks : hist[c].lost # None
(* The same with three members and two parities, where three unknowns are too  *)
(* many: all three are written from above first, the first alone goes in the   *)
(* batch and is the one lost, nobody reads, and nothing is written unasked.   *)
ThreeInWindow ==
    /\ ~Destage /\ CrashInWindow
    /\ ram'.log /\ ~ram.log => n.writes = MaxWrites
    /\ n'.losses > n.losses => Cardinality({c \in Chunks : ram'.cache[c] # None}) = 2
    /\ hist' # hist => n' # n \/ ram'.pc # ram.pc
=============================================================================
