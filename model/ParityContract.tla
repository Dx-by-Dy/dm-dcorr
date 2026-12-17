--------------------------- MODULE ParityContract ---------------------------
(***************************************************************************)
(* The protocol of parity and of the log, Parity.tla, under the contract   *)
(* monitor (D48): its steps as they are, with the reads, the flushes and   *)
(* the FUA writes from above it has none of, and the history of one sector *)
(* beside them.                                                            *)
(*                                                                         *)
(* The neighbours are those of Parity.tla, good ones: no write is lost,    *)
(* the copies of a CRC are one set, the bitmaps have one copy. So the      *)
(* faults between the mechanisms are not here but in the slice models.     *)
(*                                                                         *)
(* One flush or FUA write from above is under way at a time.               *)
(***************************************************************************)
EXTENDS Parity
INSTANCE Contract

VARIABLES
    watched,    \* the data member whose sector the history is of
    hist,       \* its history, see Contract.tla
    serving     \* the sync under way completes the flush from above

cvars == <<vars, watched, hist, serving>>

CInit ==
    /\ Init
    /\ watched \in DataSlots
    /\ hist = NewHistory(Zero)
    /\ serving = FALSE

Same == UNCHANGED <<watched, hist>>
History(h) == /\ hist' = h /\ UNCHANGED watched
HistoryOf(d, h) == History(IF d = watched THEN h ELSE hist)

(* A write from above, and a discard once the worker clears its bit, change *)
(* the sector; the write may be FUA.                                       *)
WriteAbove(d, v) ==
    /\ Write(d, v)
    /\ \/ HistoryOf(d, Stored(hist, v))
       \/ /\ hist.flush = None
          /\ History(IF d = watched THEN FuaSubmitted(hist, v) ELSE FuaElsewhere(hist))

DiscardAbove(d) ==
    /\ Discard(d)
    /\ \/ HistoryOf(d, Stored(hist, Zero))
       \/ /\ hist.flush = None
          /\ History(IF d = watched THEN FuaSubmitted(hist, Zero) ELSE FuaElsewhere(hist))

FlushAbove ==
    /\ Up /\ hist.flush = None
    /\ History(FlushSubmitted(hist))
    /\ UNCHANGED vars

(* The sync that completes the flush comes once everything is written back; *)
(* any sync before that leaves it waiting. The flush completes after the    *)
(* bitmap of written chunks is on the device, before the rest of the sync,  *)
(* with an error if the flush of the lower device or the bitmap failed.     *)
Drained ==
    /\ disc = {} /\ logIO = <<>>
    /\ \A s \in Slots : job[s] = None
    /\ \A st \in Stripes : op[st] = None /\ NoPar(st)
    /\ \A d \in DataSlots : dent[d] = None

SyncForFlush ==
    /\ hist.flush # None /\ Drained
    /\ SyncFlush
    /\ serving' = (syncPhase' = "bits")
    /\ History(IF serving' THEN hist ELSE Completed(hist, FALSE))

SyncBitsAbove ==
    /\ SyncBits
    /\ History(IF serving THEN Completed(hist, syncPhase' = "clear") ELSE hist)
    /\ serving' = FALSE

SyncRest ==
    /\ SyncClear \/ SyncLog
    /\ History(IF syncPhase' = "idle" THEN SyncEnded(hist) ELSE hist)

CrashAbove == Crash /\ History(PowerLost(hist)) /\ serving' = FALSE

(* A read from above: from the cache; zeros if the bit is clear; else from *)
(* the device, taken if a copy of its CRC accepts it, and not while the    *)
(* chunk is written. One that fails its CRC is rebuilt, and given the      *)
(* value as the rebuild writes it in place.                                *)
ReadAbove(d) ==
    /\ Up
    /\ IF dent[d] # None THEN HistoryOf(d, Returned(hist, dent[d].v))
       ELSE IF ~bitRam[d] THEN HistoryOf(d, Returned(hist, Zero))
       ELSE /\ job[d] = None /\ ReadOf(d) # Bad /\ ReadOf(d) \in crc[d]
            /\ HistoryOf(d, Returned(hist, ReadOf(d)))
    /\ UNCHANGED vars

RebuildAbove(d) == Rebuild(d) /\ HistoryOf(d, Returned(hist, job'[d].val))

(* The steps the layer above does not see. They are named one by one, not *)
(* as Sys: a step of those above taken without its history would go       *)
(* unseen.                                                                *)
Unseen ==
    \/ CrashSlot \/ Recover \/ SyncStart \/ Done
    \/ \E s \in Slots : Damage(s) \/ Destage(s)
    \/ \E n \in 0..DeferMax : SetD(n)
    \/ \E st \in Stripes : SetLog(st) \/ OpCompute(st) \/ OpEnd(st) \/ ResyncEmpty(st) \/ MarkResync(st)
                           \/ (\E D \in SUBSET DataOf(st) : StartOp(st, D))
    \/ \E i \in 1..Len(logIO) : LogDone(i)
    \/ \E p \in ParSlots : StartParity(p) \/ ParSend(p) \/ ParRead(p) \/ ParDone(p)
    \/ \E d \in DataSlots : StartRMW(d) \/ RmwRead(d) \/ DataDone(d) \/ StartPlain(d)
                            \/ OpRead(d) \/ OpReadDone(d) \/ OpWrite(d)
                            \/ StartDefer(d) \/ DeferRead(d) \/ RepairDone(d)
                            \/ DiscardReq(d) \/ DiscardFails(d)

CNext ==
    \/ CrashAbove \/ SyncForFlush \/ SyncBitsAbove
    \/ /\ \/ FlushAbove \/ SyncRest
          \/ \E d \in DataSlots : \/ \E v \in Values \cup {Zero} : WriteAbove(d, v)
                                  \/ DiscardAbove(d) \/ ReadAbove(d) \/ RebuildAbove(d)
          \/ Unseen /\ Same
       /\ UNCHANGED serving

(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == NoSilentIn(hist)
=============================================================================
