----------------------------- MODULE SliceGiven -----------------------------
(* What the slice, ChunkSlice.tla, does not ask with a fault: AckedAvailable *)
(* asks only once a flush from above has covered a write of the run, and the *)
(* data of the start, durable since before it, is none.                      *)
EXTENDS ChunkSlice

(* X is given, whatever a flush has covered: the data of the start, or what  *)
(* was written since, by its data or by a parity. For D = 0: with the parity  *)
(* of X deferred it asks more than is promised, as m - D members lost are     *)
(* given back, none with one parity (D39).                                    *)
OneGiven == Idle /\ ram.pent = None /\ OneFault /\ Below /\ ram.kept = None => DataPasses \/ Rebuilds
(* The same but for 91, see AckedUnlessBlind.                                *)
OneGivenBut91 == n.blind \/ OneGiven
(* At the level strict one flush that lies leaves no data without a CRC      *)
(* either, as none goes after a pair on the word of one flush (D60).         *)
LiedAvailable == n.losses = 0 /\ n.unread = 0 /\ n.damage = 0 /\ Below => DataPasses
(* With two parities a write that goes astray onto one of them takes two     *)
(* places, its own and the parity, and the other parity gives X (163). With  *)
(* no crash: of a stripe one caught being written a damaged member is not     *)
(* always rebuilt (point 4 of D42).                                           *)
AstrayGiven == Idle /\ ram.pent = None /\ n.losses <= 1 /\ Below /\ ram.kept = None => DataPasses \/ Rebuilds
=============================================================================
