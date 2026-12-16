------------------------------- MODULE Table -------------------------------
(***************************************************************************)
(* The model of the change of the table (D48): a suspend, also one whose   *)
(* sync fails, then the same table resumed, another in its place, which    *)
(* takes over the bitmap the old one failed to write (D27), or a removal   *)
(* and a table created later, as src/dm-dcorr.c, cache_suspend,            *)
(* metadata_drop and written_take_over do it today.                        *)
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
(* dirty is written back, its parity and the resync of the stripe, and a    *)
(* sync ends it, whether it succeeds or not.                                *)
Suspend ==
    /\ table = "live" /\ Idle /\ ~ram.taken /\ NoFlush /\ changes < MaxChanges
    /\ ram' = [ram EXCEPT !.taken = TRUE, !.broken = FALSE, !.due = Dirty, !.failed = {}]
    /\ table' = "ending" /\ changes' = changes + 1
    /\ UNCHANGED <<dev, vol, n, hist>>

(* Its last sync is over, and the worker does nothing more. *)
Ended == Idle /\ ~ram.taken

(* metadata_unpin_all and metadata_drop: which members were written back    *)
(* since the last flush, and which entries wait to be zeroed, is forgotten, *)
(* and the CRCs in RAM are. The bits, the marks of the stripe, the parity   *)
(* entry and the entries that failed stay with the table.                   *)
Suspended ==
    /\ table = "ending" /\ Ended
    /\ ram' = [ram EXCEPT !.since = {}, !.unsure = {}, !.zero = {}, !.psince = FALSE, !.parity = None,
                          !.L = All(Empty), !.T = All(Empty)]
    /\ table' = "suspended"
    /\ UNCHANGED <<dev, vol, n, hist, changes>>

(* What a read gives of the device, its cache included. *)
Reads(x) == [c \in Chunks |-> IF vol[x][c] # None THEN vol[x][c] ELSE dev[x][c]]
ReadLog == IF vol.G # None THEN vol.G ELSE dev.G

(* The same table again: the CRCs are read again, the rest is in RAM. *)
ResumeSame ==
    /\ table = "suspended" /\ "resume" \in Changes
    /\ ram' = [ram EXCEPT !.L = Reads("L"), !.T = Reads("T")]
    /\ table' = "live"
    /\ UNCHANGED <<dev, vol, n, hist, changes>>

(* The entries that failed to write back are lost with the table, which the *)
(* kernel log tells; with the bitmap not written and not taken over, so is  *)
(* what was first written or discarded since the last good sync. No power   *)
(* is lost, so what the next table gives becomes the last value, and is no  *)
(* more durable than it was; it has to be one a crash could have left.      *)
Forgets(S, L, T, bit) ==
    [c \in Chunks |->
        IF c \notin S THEN hist[c]
        ELSE LET v == IF c \notin bit THEN Zero ELSE IF Data(c) \in {L[c], T[c]} THEN Data(c) ELSE None IN
             [hist[c] EXCEPT !.last = v, !.lost = None, !.wrong = @ \/ v \notin hist[c].can \cup {None}]]

(* Another table in its place: it takes the bitmap of the old one if that   *)
(* has a block to write, with its clears not durable, and else reads it;    *)
(* the log it always reads, and marks the stripe by it.                     *)
ReadBits == {c \in Chunks : Reads("W")[c]}
Reload ==
    /\ table = "suspended" /\ "reload" \in Changes
    /\ LET bit == IF ram.dirty THEN ram.bit ELSE ReadBits IN
       /\ ram' = [Start(Reads("L"), Reads("T"), bit, ReadLog) EXCEPT !.dirty = ram.dirty, !.clears = ram.dirty]
       /\ hist' = Forgets(Dirty, Reads("L"), Reads("T"), bit)
    /\ table' = "live"
    /\ UNCHANGED <<dev, vol, n, changes>>

(* A removal, and a table created later with no crash between. *)
Remove ==
    /\ table = "suspended" /\ "remove" \in Changes
    /\ ram' = Start(Reads("L"), Reads("T"), ReadBits, ReadLog)
    /\ hist' = Forgets(IF ram.dirty THEN Chunks ELSE Dirty, Reads("L"), Reads("T"), ReadBits)
    /\ table' = "live"
    /\ UNCHANGED <<dev, vol, n, changes>>

-----------------------------------------------------------------------------
(* The steps of Sync.tla: those of the layer above only on a live table,    *)
(* those of the worker also while a suspend waits for them.                 *)
Above ==
    \/ FlushAbove
    \/ \E c \in Chunks : ReadAbove(c) \/ RebuildAbove(c) \/ Discard(c) \/ (\E v \in Values : WriteAbove(c, v))
Worker ==
    \/ \E c \in Chunks : Settle(c) \/ WriteBack(c)
    \/ SetLog \/ FlushFirst \/ ParityWrite \/ Resync
    \/ SyncStart \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3

TNext ==
    \/ table = "live" /\ (Above \/ TakeFlush \/ Resume) /\ Same
    \/ (table = "live" \/ (table = "ending" /\ ~Ended)) /\ Worker /\ Same
    \/ Destage /\ Same
    \/ Crash /\ table' = "live" /\ UNCHANGED changes
    \/ Suspend \/ Suspended \/ ResumeSame \/ Reload \/ Remove
    \/ UNCHANGED tvars

-----------------------------------------------------------------------------
(* Besides the invariants of Sync.tla, of a live table. While it is         *)
(* suspended RAM has no CRC, and no read comes.                             *)
TGiven == table = "live" => Given

(* After a suspend whose sync was not refused nothing is left to the next   *)
(* table but what is on the device: all is written back, the bitmap and the *)
(* log are on the medium, only a stripe that cannot be recomputed keeps its *)
(* bit, and the copies of a CRC agree, but where a crash left them apart.   *)
Clean == table = "suspended" /\ n.failures = 0 =>
    /\ Dirty = {} /\ ~ram.dirty /\ ram.pent = None
    /\ dev.W = [c \in Chunks |-> c \in ram.bit] /\ (dev.G => ram.stuck)
    /\ n.crashes = 0 => \A c \in ram.bit : dev.L[c] = dev.T[c]
=============================================================================
