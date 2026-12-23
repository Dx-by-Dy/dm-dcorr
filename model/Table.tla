------------------------------- MODULE Table -------------------------------
(***************************************************************************)
(* The model of the change of the table (D48): a suspend, also one whose   *)
(* sync fails, then the same table resumed, another in its place, which    *)
(* takes over the bitmap and the pin marks the old one failed to write    *)
(* (D27, D52), or a removal and a table created later, as src/dm-dcorr.c,  *)
(* cache_suspend, metadata_drop and written_take_over are to do it.        *)
(*                                                                         *)
(* It takes the steps of Sync.tla as they are, so the stripe, the sync,    *)
(* the device and the faults are those; here is what of the RAM of the     *)
(* driver a change of the table keeps, hands over, reads again or forgets. *)
(* The device goes on through it, with what its cache holds.               *)
(***************************************************************************)
EXTENDS Sync

CONSTANTS
    Changes,        \* what follows a suspend: of "resume", "reload", "remove"
    MaxChanges

VARIABLES
    table,      \* "live"; "ending", the suspend writes back all there is; or "suspended"
    changes     \* how many suspends there were

tvars == <<vars, table, changes>>
Same == UNCHANGED <<table, changes>>

TInit == Init /\ table = "live" /\ changes = 0

-----------------------------------------------------------------------------
(* cache_suspend: no request from above is under way. The entries that      *)
(* failed are tried again; then, as for a flush from above, all that is     *)
(* dirty is written back, its parity, the resync and the catch-up of the    *)
(* stripe, and a sync ends it, whether it succeeds or not.                  *)
Suspend ==
    /\ table = "live" /\ Works /\ ~ram.taken /\ NoFlush /\ changes < MaxChanges
    /\ ram' = [ram EXCEPT !.taken = TRUE, !.broken = FALSE, !.due = Dirty, !.failed = {}, !.erred = FALSE,
                          !.ending = TRUE]
    /\ table' = "ending" /\ changes' = changes + 1
    /\ UNCHANGED <<dev, vol, n, hist>>

(* Its last sync is over, and the worker does nothing more. *)
Ended == Idle /\ ~ram.taken

(* metadata_drop: the CRCs in RAM are forgotten. The pin marks, which      *)
(* members and parity were written back since the last flush, whose write   *)
(* back failed and which entries wait to be zeroed, stay with the table     *)
(* after a sync that failed, as the bits, the mark of the stripe, the       *)
(* parity entry, the parity of new data and the entries that failed do      *)
(* (D52); so does what the parity written since the last flush has for its  *)
(* new CRC, which the device holds whatever the flush dropped.         *)
Suspended ==
    /\ table = "ending" /\ Ended
    /\ ram' = [ram EXCEPT !.parity = IF ram.psince THEN @ ELSE None, !.L = All(Empty), !.T = All(Empty),
                          !.ending = FALSE]
    /\ table' = "suspended"
    /\ UNCHANGED <<dev, vol, n, hist, changes>>

(* A table shut writes nothing at its suspend, and keeps what is its own. *)
SuspendShut ==
    /\ table = "live" /\ Idle /\ ram.shut /\ ram.own /\ NoFlush /\ changes < MaxChanges
    /\ ram' = [ram EXCEPT !.shut = FALSE]
    /\ table' = "suspended" /\ changes' = changes + 1
    /\ UNCHANGED <<dev, vol, n, hist>>

(* Each of the three below flushes the device first, see Opens. *)
RefusesNext == table = "suspended" /\ Refuses /\ Same

(* The entry of a member first written back went with no FUA, so a refused  *)
(* flush may have dropped it, and what is below may be of the data before a *)
(* discard (106): below the generation to publish it accepts nothing. The   *)
(* same table has the data still, kept (D56), and takes the CRC from it.     *)
Gone(c) == c \in ram.first /\ Reads("E")[c].g < ram.ep[c]
Left(crcs) == [c \in Chunks |-> IF Gone(c) THEN Empty ELSE crcs[c]]
Mine(crcs) == [c \in Chunks |-> IF Gone(c) /\ ram.kept[c] # None THEN ram.kept[c] ELSE Left(crcs)[c]]

(* The same table again: the CRCs are read again, the rest is in RAM, the   *)
(* pin marks with it, so a member written back since the last flush is      *)
(* still fresh, and its CRC before goes out of force by the next sync.      *)
ResumeSame ==
    /\ table = "suspended" /\ "resume" \in Changes
    /\ Opens([ram EXCEPT !.L = Mine(NewCrcs(ram.tbl)), !.T = Mine(OldCrcs(ram.tbl))])
    /\ table' = "live"
    /\ UNCHANGED <<hist, changes>>

(* The entries that failed to write back are lost with the table, which the *)
(* kernel log tells; with the bitmap not written and not taken over, so is  *)
(* what was first written or discarded since the last good sync. No power   *)
(* is lost, see RamLost.                                                    *)
Forgets(S, L, T, bit) ==
    [c \in Chunks |-> IF c \in S THEN RamLost(hist[c], Gives(L, T, bit, c), GivesBelow(L, T, bit, c)) ELSE hist[c]]

(* Another table in its place: it takes the bitmap of the old one if that   *)
(* has a block to write, with its clears not durable, and else reads it;    *)
(* the log it always reads, and marks the stripe by it. It takes the pin    *)
(* marks of the old one too (D52), empty but after a sync that failed, and  *)
(* holds them as its own, which a resume refused does not make it forget;   *)
(* so what it gives a read of a member fresh by them only the new CRC       *)
(* decides. With them go the generations to publish.                        *)
PinMarks(r) == [r EXCEPT !.L = Left(@), !.T = Left(@), !.since = ram.since, !.unsure = ram.unsure, !.zero = ram.zero, !.psince = ram.psince,
                         !.parity = ram.parity, !.first = ram.first \cap r.bit,
                         !.ep = [c \in Chunks |-> Max(ram.ep[c], @[c])], !.eg = [c \in Chunks |-> Max(ram.eg[c], @[c])], !.own = @ \/ ram.since # {} \/ ram.zero # {} \/ ram.psince]
Reload ==
    /\ table = "suspended" /\ "reload" \in Changes
    /\ LET bit == IF ram.dirty THEN ram.bit ELSE ReadBits IN
       /\ Opens(PinMarks(
            IF ram.dirty THEN [Opened EXCEPT !.bit = bit, !.dirty = TRUE, !.clears = TRUE, !.own = TRUE] ELSE Opened))
       /\ hist' = Forgets(Dirty, Left(Opened.L), [c \in Chunks |-> IF Fresh(c) THEN Empty ELSE Opened.T[c]], bit)
    /\ table' = "live"
    /\ UNCHANGED changes

(* A removal, and a table created later with no crash between. The pin     *)
(* marks go with the old table as its bitmap does, which the kernel log     *)
(* tells: what was written back or discarded since the last flush is lost   *)
(* as an entry that failed is.                                              *)
Remove ==
    /\ table = "suspended" /\ "remove" \in Changes
    /\ Opens(Opened)
    /\ hist' = Forgets(IF ram.dirty THEN Chunks ELSE Dirty \cup ram.since \cup ram.zero, Opened.L, Opened.T, ReadBits)
    /\ table' = "live"
    /\ UNCHANGED changes

-----------------------------------------------------------------------------
(* The steps of Sync.tla: those of the layer above only on a live table,    *)
(* those of the worker also while a suspend waits for them.                 *)
Above ==
    \/ FlushAbove
    \/ \E c \in Chunks : ReadAbove(c) \/ RebuildAbove(c) \/ Discard(c) \/ (\E v \in Values : WriteAbove(c, v))
Worker ==
    \/ \E c \in Chunks : Settle(c) \/ Repair(c) \/ WriteBack(c) \/ InPlaceRefused(c) \/ SettleRefused(c)
    \/ SetLog \/ SetLogRefused \/ OtherRefused \/ ParityWrite \/ Resync \/ CatchUp
    \/ SyncStart \/ SyncRedo \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3

TNext ==
    \/ table = "live" /\ (Above \/ TakeFlush \/ Resume \/ ResumeRefused \/ Reopen) /\ Same
    \/ (table = "live" \/ (table = "ending" /\ ~Ended)) /\ Worker /\ Same
    \/ (Destage \/ CacheLost) /\ Same
    \/ (Crash \/ IF table # "live" /\ Ended THEN HostRestartWith({vol}) ELSE HostRestart)
       /\ table' = "live" /\ UNCHANGED changes
    \/ Suspend \/ SuspendShut \/ RefusesNext \/ Suspended \/ ResumeSame \/ Reload \/ Remove
    \/ UNCHANGED tvars

-----------------------------------------------------------------------------
(* Besides the invariants of Sync.tla, of a live table. While it is         *)
(* suspended RAM has no CRC, and no read comes.                             *)
TGiven == table = "live" => Given

(* After a suspend whose sync was not refused nothing is left to the next   *)
(* table but what is on the device: all is written back, the bitmap and the *)
(* log are on the medium, only a stripe that cannot be recomputed keeps its *)
(* bit, and one CRC is in force, but where a crash left two.                *)
Clean == table = "suspended" /\ n.failures = 0 =>
    /\ Dirty = {} /\ ~ram.dirty /\ ram.pent = None /\ ram.defer = None
    /\ dev.W = [c \in Chunks |-> c \in ram.bit] /\ (dev.G => ram.stuck)
    /\ n.crashes = 0 /\ n.restarts = 0 => \A c \in ram.bit : Cardinality(CrcsOf(c)) = 1
=============================================================================
