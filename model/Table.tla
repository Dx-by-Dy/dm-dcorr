------------------------------- MODULE Table -------------------------------
(***************************************************************************)
(* The model of the change of the table (D48): a suspend, also one whose   *)
(* sync fails, then the same table resumed, another in its place, which    *)
(* takes over all that the old one failed to write, its bitmap, its pin    *)
(* marks and its entries (D27, D52, D65), or a removal and a table created *)
(* later, as src/dm-dcorr.c, cache_suspend, metadata_drop and              *)
(* written_take_over are to do it.                                         *)
(*                                                                         *)
(* It takes the steps of Sync.tla as they are, so the stripe, the sync,    *)
(* the device and the faults are those; here is what of the RAM of the     *)
(* driver a change of the table keeps, hands over, reads again or forgets. *)
(* The device goes on through it, with what its cache holds.               *)
(***************************************************************************)
EXTENDS Sync

CONSTANTS
    Changes,        \* what follows a suspend: of "resume", "reload", "readonly", a reload as a table read only, "remove"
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
(* (D52); so do the CRCs of the parities, the new one and the one before,   *)
(* and the generations of their entries.                                     *)
Suspended ==
    /\ table = "ending" /\ Ended
    /\ ram' = [ram EXCEPT !.L = All(Empty), !.T = All(Empty),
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

(* What a suspend left only in the RAM of its table, as its sync failed or  *)
(* a write back did: the bitmap, the entries that failed, those kept until  *)
(* a flush covers them (D56), the pin marks. With none of it all that was   *)
(* written is durable.                                                      *)
Owes == ram.dirty \/ Dirty # {} \/ Kept \/ ram.since # {} \/ ram.zero # {} \/ ram.psince

(* The entry of a member that went with no FUA and was not read back since,  *)
(* of one first written back in a stripe not at rest or of one zeroed, a     *)
(* refused flush may have dropped, and what is below may be of the data      *)
(* before a discard (106): older than what RAM wrote last it accepts nothing. *)
(* The data is there still, kept (D56), and the CRC is taken from it, by the *)
(* same table and by the one that takes it over (D65).                       *)
Gone(c) == c \in ram.loose /\ Of("E", c).g < ram.eg[c]
Crcs(read) == [c \in Chunks |-> IF ~Gone(c) THEN read[c] ELSE IF ram.kept[c] # None THEN ram.kept[c] ELSE Empty]

(* The same table again: the CRCs are read again, the rest is in RAM, the   *)
(* pin marks with it, so a member written back since the last flush is      *)
(* still fresh, and its CRC before goes out of force by the next sync. The  *)
(* CRCs of the parities are read again too, but where RAM knows them: one    *)
(* written since, or whose generation the table has not yet (150).           *)
(* A stripe given up is tried again, as by the next table: a member that     *)
(* failed both its CRCs may be rebuilt by those read now (159).              *)
InRam == ram.psince \/ ram.ahead \/ ram.fp # ram.ft
ResumeSame ==
    /\ table = "suspended" /\ "resume" \in Changes
    /\ Opens([ram EXCEPT !.L = Crcs(NewCrcs(ram.tbl)), !.T = Crcs(OldCrcs(ram.tbl)), !.stuck = FALSE,
                          !.parity = [i \in Rows |-> IF InRam \/ ~ram.pbit[i] THEN @[i] ELSE NewOf(Of("F", i), ram.ft[i])],
                          !.before = [i \in Rows |-> IF InRam \/ ~ram.pbit[i] THEN @[i] ELSE OldOf(Of("F", i), ram.ft[i])]])
    /\ table' = "live"
    /\ UNCHANGED <<hist, changes>>

(* Another table in its place takes over what the old one owes, so that     *)
(* from above a reload is no other than the same table resumed (D65): the   *)
(* bitmap, if it has a block to write, with its clears not durable (D27),   *)
(* and else reads it; the pin marks with the generations to publish (D52);  *)
(* the entries that failed to write back, still failed, which the next      *)
(* flush from above or suspend tries again; and the kept entries, with the  *)
(* mark that a flush was refused since, by which the next sync writes them  *)
(* again (D56). It holds them as its own, which a resume refused does not   *)
(* make it forget. The parity in RAM, of the stripe or of new data, it does *)
(* not take: it reads the log, whose bit was durable before the first write *)
(* to the stripe, marks the stripe by it, and computes its parity anew; so   *)
(* it does with a parity whose entry went ahead of it (D68), and that entry  *)
(* needs no other write, as its generation was never to be published. The    *)
(* bits of the parity slots are of the bitmap, so it takes them (143).        *)
TakesOver(r) ==
    [r EXCEPT !.L = Crcs(@), !.T = Crcs(@), !.loose = ram.loose, !.pbit = ram.pbit,
              !.since = ram.since, !.unsure = ram.unsure, !.zero = ram.zero, !.psince = ram.psince,
              !.parity = IF ram.psince THEN ram.parity ELSE @, !.before = IF ram.psince THEN ram.before ELSE @,
              !.fg = [i \in Rows |-> Max(ram.fg[i], @[i])], !.fp = IF ram.psince THEN ram.fp ELSE @,
              !.first = ram.first \cap r.bit,
              !.ep = [c \in Chunks |-> Max(ram.ep[c], @[c])], !.eg = [c \in Chunks |-> Max(ram.eg[c], @[c])],
              !.cache = ram.cache, !.failed = ram.failed, !.kept = ram.kept, !.pkept = ram.pkept, !.redo = ram.redo,
              !.own = @ \/ Owes]
NextTable == TakesOver(IF ram.dirty THEN [Opened EXCEPT !.bit = ram.bit, !.dirty = TRUE, !.clears = TRUE] ELSE Opened)
Reload ==
    /\ table = "suspended" /\ "reload" \in Changes
    /\ Opens(NextTable)
    /\ table' = "live"
    /\ UNCHANGED <<hist, changes>>

(* Another table read only takes the same, and writes nothing, as a table   *)
(* shut does (D53): reads get what it holds, and the next table takes it    *)
(* from it. A flush from above goes to the device as it is, or fails while  *)
(* the table owes anything, as nothing makes that durable (D65). A table    *)
(* shut by its resume fails every one (D50), which is as if none had come.  *)
ReloadReadOnly ==
    /\ table = "suspended" /\ "readonly" \in Changes
    /\ ram' = [NextTable EXCEPT !.shut = TRUE, !.own = TRUE] /\ FlushOk("open")
    /\ table' = "live"
    /\ UNCHANGED <<hist, changes>>
FlushPassed ==
    /\ Idle /\ ram.shut /\ ~NoFlush
    /\ IF ram.own /\ ~Owes THEN FlushOk("open") ELSE UNCHANGED <<dev, vol, n>>
    /\ hist' = [c \in Chunks |-> Completed(hist[c], ram.own /\ ~Owes)]
    /\ UNCHANGED ram

(* A removal, and a table created later with no crash between: no table is  *)
(* there to take over what the old one owes, and the kernel log tells what  *)
(* is lost, a limit. The entries that failed; what was written back or      *)
(* discarded since the last flush, as the pin marks and the kept entries    *)
(* go; and with the bitmap not written, what was first written or discarded *)
(* since the last good sync. No power is lost, see RamLost.                 *)
Forgets(S, L, T, bit) ==
    [c \in Chunks |-> IF c \in S THEN RamLost(hist[c], Gives(L, T, bit, c), GivesBelow(L, T, bit, c)) ELSE hist[c]]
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
    \/ \E c \in Chunks : ReadAbove(c) \/ RebuildAbove(c) \/ Discard(c) \/ (\E v \in Values(c) : WriteAbove(c, v))
Worker ==
    \/ \E c \in Chunks : Settle(c) \/ Repair(c) \/ Mend(c) \/ WriteBack(c) \/ InPlaceRefused(c) \/ SettleRefused(c)
    \/ SetLog \/ SetLogRefused \/ OtherRefused \/ ParityWrite \/ (\E S \in (SUBSET Chunks) \ {{}} : WriteBatch(S)) \/ ParityRefused \/ Resync \/ CatchUp
    \/ SyncStart \/ SyncRedo \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3 \/ NeighborF
(* Those of the device, which goes on whatever becomes of the table.        *)
Device == Destage \/ CacheLost \/ Misdirected \/ DamageParity \/ \E c \in Chunks : Damage(c)

TNext ==
    \/ table = "live" /\ (Above \/ TakeFlush \/ FlushPassed \/ Resume \/ ResumeRefused \/ Reopen) /\ Same
    \/ (table = "live" \/ (table = "ending" /\ ~Ended)) /\ Worker /\ Same
    \/ Device /\ Same
    \/ (Crash \/ IF table # "live" /\ Ended THEN HostRestartWith({vol}) ELSE HostRestart)
       /\ table' = "live" /\ UNCHANGED changes
    \/ Suspend \/ SuspendShut \/ RefusesNext \/ Suspended \/ ResumeSame \/ Reload \/ ReloadReadOnly \/ Remove
    \/ UNCHANGED tvars

-----------------------------------------------------------------------------
(* Besides the invariants of Sync.tla, of a live table. While it is         *)
(* suspended RAM has no CRC, and no read comes.                             *)
TGiven == table = "live" => Given
TParityRight == table = "live" => ParityRight
TMembersBelow == table = "live" => MembersBelow
TParitiesBelow == table = "live" => ParitiesBelow
TStuckForCause == table = "live" => StuckForCause

(* The same where a refused flush may have dropped what was written back: a *)
(* read takes the kept entry (D56), also of the table before (D65).         *)
TServed ==
    table = "live" /\ Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) => ram.kept[c] # None \/ Passes(c) \/ Rebuilds(c)

(* After a suspend whose sync was not refused nothing is left to the next   *)
(* table but what is on the device, and nothing to take over: all is written *)
(* back, the bitmap and the log are on the medium, only a stripe that       *)
(* cannot be recomputed keeps its bit, and one CRC is in force, but where a *)
(* crash left two.                                                          *)
Clean == table = "suspended" /\ n.failures = 0 =>
    /\ ~Owes /\ ram.pent = None /\ ram.defer = None
    /\ dev.W = [c \in Chunks |-> c \in ram.bit] /\ (dev.G => ram.stuck)
    /\ n.crashes = 0 /\ n.restarts = 0 => \A c \in ram.bit : Cardinality(CrcsOf(c)) = 1
=============================================================================
