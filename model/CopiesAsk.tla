----------------------------- MODULE CopiesAsk -----------------------------
(* A publication takes nothing away: while one is under way, every chunk that *)
(* the device gives under the one before, by its data or by its parity, is    *)
(* given under the new one too, whatever of the cache a crash keeps. It needs *)
(* no crash, so it breaks early.                                              *)
EXTENDS Copies
GivenBy(l, t, d, c, p) ==
    LET es == {e \in {l, t} \ {Bad} : e.g >= p.tbl} IN
    es # {} /\ LET top == CHOOSE e \in es : \A x \in es : e.g >= x.g IN {d, env.par[c]} \cap InForce(top, p.tbl) # {}
PublishedGiven ==
    ram.pc = "bits" /\ ~ram.shut =>
        \A c \in env.held.bit \cap Coming(ram.hold).bit :
            \A l \in {dev["L"][c], vol["L"][c]} \ {None}, t \in {dev["T"][c], vol["T"][c]} \ {None}, d \in {dev["data"][c], vol["data"][c]} \ {None} :
                GivenBy(l, t, d, c, env.held) => GivenBy(l, t, d, c, Coming(ram.hold))
(* KeptAtRest of any chunk with one value the contract allows, as after a    *)
(* flush from above was acknowledged: while the device holds that value, a    *)
(* CRC accepts it.                                                            *)
KeptAcked ==
    Whole => \A c \in Chunks : OnDevice(c) /\ hist[c].can = {View("data", c)} => View("data", c) \in Held(c) \cup Crcs(ram, c)
=============================================================================
