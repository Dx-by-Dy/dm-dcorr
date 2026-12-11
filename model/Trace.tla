------------------------------- MODULE Trace --------------------------------
(***************************************************************************)
(* Trace validation of the driver against Parity.tla, decision D40 of      *)
(* docs/en/DECISIONS.md: a trace of the events of the protocol, emitted by *)
(* the tracepoints of the driver during a run, is a behaviour of the model *)
(* if each event can be taken as the step of its action, in order.         *)
(*                                                                         *)
(* tools/tlc.py --trace projects the trace of a run on each stripe apart,  *)
(* the events of the other stripes that touch it kept as the steps below  *)
(* the model of one stripe has no action for, and writes the projection   *)
(* as module TraceData: TraceD, the D of the first table, and Trace, the   *)
(* sequence of events, each a record whose field e names the action and    *)
(* whose other fields are its parameters and what the driver saw: m the    *)
(* member, 1 to K data and K + 1 to K + M parity, v the value of a write,  *)
(* the number of the write in the projection, ok whether a read passed its *)
(* CRC or a write or flush succeeded, read whether a write back reads      *)
(* first, or a rebuild read the stripe, members the other members a        *)
(* rebuild found erased, at Rebuild and at OpReadDone. The state of the    *)
(* device the driver does not see, what a crash kept, whether a failed     *)
(* write landed, is left to TLC, which follows every choice.               *)
(*                                                                         *)
(* The pools are not bounded in a projection, which sees one stripe of     *)
(* them: the configuration makes them larger than any trace needs.        *)
(***************************************************************************)
EXTENDS Parity, TraceData

VARIABLE l      \* the next event of the trace to take

S == CHOOSE st \in Stripes : TRUE
Slot(m) == <<S, m>>

(* What the driver saw of a read, a write and the job it started. *)
Reads(s, ok) == (ReadOf(s) # Bad) = ok
Fails(ok) == failures' = IF ok THEN failures ELSE failures + 1
Phase(s, read) == job'[s].phase = IF read THEN "read" ELSE "write"

(* The steps of the other stripes that touch this one. A bit of another *)
(* stripe set in the same block of the log writes the block with the bit *)
(* of this stripe as it is in RAM.                                       *)
LogOther ==
    /\ Worker /\ logIO = <<>>
    /\ logIO' = Append(logIO, logRam)
    /\ UNCHANGED <<diskv, logRam, logDur, logKnown, logStale, cachev, defv, ctlv, dctl, cntv>>

(* An error of the group of this stripe met elsewhere puts it under guard. *)
GuardOther ==
    /\ Up
    /\ guard' = TRUE
    /\ UNCHANGED <<diskv, logv, cachev, defv, ctlv, dlim, cntv>>

(* Damage the driver does not see, taken only just before a read that    *)
(* fails its CRC: the slot is damaged on the medium, as if the device had *)
(* written its cache back before, which it may do at any time. So may be  *)
(* a data member whose bit is clear, whose data below a rebuild read.      *)
TraceDamage(s) ==
    /\ Up /\ damages < MaxDamage /\ (bitRam[s] \/ IsData(s)) /\ ReadOf(s) # Bad
    /\ dur' = [dur EXCEPT ![s] = View(s)]
    /\ vol' = [vol EXCEPT ![s] = None]
    /\ bad' = [bad EXCEPT ![s] = TRUE]
    /\ damages' = damages + 1
    /\ UNCHANGED <<crc, fresh, bitRam, bitDur, logv, cachev, defv, ctlv, dctl,
                   writes, crashes, failures, dchanges>>

(* What a rebuild found erased: the member read and the other members of *)
(* the event, which the model must have damaged; it may have more, damaged *)
(* where the driver did not solve. A member whose bit is clear among them  *)
(* failed its read or its CRC below, read for its data the parity may      *)
(* still encode.                                                           *)
Erased(e) == {Slot(e.m)} \cup {Slot(x) : x \in e.members}

FailedRead(s) ==
    /\ l <= Len(Trace)
    /\ \/ /\ Trace[l].e \in {"RmwRead", "DeferRead", "ParRead", "OpReadDone"}
          /\ ~Trace[l].ok /\ Slot(Trace[l].m) = s
       \/ Trace[l].e = "Rebuild" /\ s \in Erased(Trace[l])
       \/ Trace[l].e = "OpReadDone" /\ Trace[l].read /\ s \in Erased(Trace[l])

(* A rebuild that read the stripe and took no value: when it could, the   *)
(* model has none either. The read fails, which changes only the guard.    *)
RebuildFails(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] = None /\ job[d] = None
    /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
    /\ Rebuilt(d) = {}
    /\ guard' = TRUE
    /\ UNCHANGED <<diskv, logv, cachev, defv, ctlv, dlim, cntv>>

(* A rebuild refused before it reads: a chunk whose entry is in the       *)
(* cache, which failed to write back. The read fails.                      *)
RebuildRefused(d) ==
    /\ Up /\ dent[d] # None
    /\ UNCHANGED vars

(* A discard given up as the write of the log failed: its request goes, and *)
(* nothing else changes. The write is of a block: the bit of this stripe   *)
(* may be on the device already, and that of another stripe of the discard *)
(* fail, so unlike DiscardFails this does not ask for a bit not known.     *)
DiscardGivenUp(d) ==
    /\ Worker /\ d \in disc /\ logStale /\ logIO = <<>>
    /\ disc' = disc \ {d}
    /\ UNCHANGED <<diskv, logv, cachev, defv, syncPhase, mode, crashLeft, dctl, cntv>>

(* The read of a member by a stripe operation: one that failed and that   *)
(* the operation rebuilt from the stripe, the members found erased damaged *)
(* in the model, as the step that writes it in place, or that it could not *)
(* rebuild, only where the model has no value either.                      *)
OpReadDoneAs(d, e) ==
    IF ~e.read THEN Reads(d, e.ok) /\ OpReadDone(d) /\ job'[d] = None
    ELSE /\ \A s \in Erased(e) : ReadOf(s) = Bad
         /\ IF e.ok THEN OpReadDone(d) /\ job'[d] # None
            ELSE Rebuilt(d) = {} /\ OpReadDone(d)

(* The step of the event l. *)
Step ==
    LET e == Trace[l] IN
    CASE e.e = "Write"       -> Write(Slot(e.m), e.v)
      [] e.e = "SetD"        -> SetD(e.d)
      [] e.e = "Crash"       -> Crash
      [] e.e = "Recover"     -> logDur[S] = e.resync /\ Recover
      [] e.e = "Guard"       -> GuardOther
      [] e.e = "SetLog"      -> SetLog(S)
      [] e.e = "LogOther"    -> LogOther
      [] e.e = "LogDone"     -> Len(logIO) = 1 /\ LogDone(1) /\ Fails(e.ok)
      [] e.e = "StartRMW"    -> StartRMW(Slot(e.m)) /\ Phase(Slot(e.m), e.read)
      [] e.e = "RmwRead"     -> Reads(Slot(e.m), e.ok) /\ RmwRead(Slot(e.m))
      [] e.e = "DataDone"    -> DataDone(Slot(e.m)) /\ Fails(e.ok)
      [] e.e = "StartPlain"  -> StartPlain(Slot(e.m))
      [] e.e = "StartDefer"  -> StartDefer(Slot(e.m)) /\ Phase(Slot(e.m), e.read)
      [] e.e = "DeferRead"   -> Reads(Slot(e.m), e.ok) /\ DeferRead(Slot(e.m))
      [] e.e = "StartParity" -> StartParity(Slot(e.m)) /\ Phase(Slot(e.m), e.read)
      [] e.e = "ParRead"     -> Reads(Slot(e.m), e.ok) /\ ParRead(Slot(e.m))
      [] e.e = "ParDone"     -> ParDone(Slot(e.m)) /\ Fails(e.ok)
      [] e.e = "StartOp"     -> StartOp(S, {Slot(m) : m \in e.members})
      [] e.e = "OpRead"      -> OpRead(Slot(e.m))
      [] e.e = "OpReadDone"  -> OpReadDoneAs(Slot(e.m), e)
      [] e.e = "OpCompute"   -> OpCompute(S)
      [] e.e = "OpWrite"     -> OpWrite(Slot(e.m))
      [] e.e = "OpEnd"       -> OpEnd(S)
      [] e.e = "ResyncEmpty" -> ResyncEmpty(S)
      [] e.e = "MarkResync"  -> MarkResync(S)
      [] e.e = "Rebuild"     -> IF ~e.read THEN ReadAt(Slot(e.m)) = Bad /\ RebuildRefused(Slot(e.m))
                                ELSE /\ \A s \in Erased(e) : ReadOf(s) = Bad
                                     /\ IF e.ok THEN Rebuild(Slot(e.m)) ELSE RebuildFails(Slot(e.m))
      [] e.e = "RepairDone"  -> RepairDone(Slot(e.m)) /\ Fails(e.ok)
      [] e.e = "DiscardReq"  -> DiscardReq(Slot(e.m))
      [] e.e = "Discard"     -> Discard(Slot(e.m))
      [] e.e = "DiscardFails" -> DiscardGivenUp(Slot(e.m))
      [] e.e = "SyncStart"   -> SyncFlush /\ Fails(e.ok)
      [] e.e = "SyncBits"    -> SyncBits /\ Fails(e.ok)
      [] e.e = "SyncClear"   -> (S \in Clearing) = e.clear /\ SyncClearAs(e.write)
      [] e.e = "SyncLog"     -> SyncLog
      [] OTHER               -> FALSE

(* Register 1 holds the most events taken in any behaviour, printed as it *)
(* grows, so that tools/tlc.py can name the first event the model refuses. *)
TraceInit ==
    /\ Init
    /\ dlim = TraceD
    /\ l = 1
    /\ TLCSet(1, 0)

(* Besides the events, the steps the driver does not emit: what a crash   *)
(* kept, the send of a write back of parity taken before, and a damage.   *)
TraceNext ==
    \/ /\ l <= Len(Trace)
       /\ Step
       /\ l' = l + 1
       /\ IF l > TLCGet(1) THEN TLCSet(1, l) /\ PrintT(<<"taken", l>>) ELSE TRUE
    \/ CrashSlot /\ UNCHANGED l
    \/ \E p \in ParSlots : ParSend(p) /\ UNCHANGED l
    \/ \E s \in Slots : FailedRead(s) /\ TraceDamage(s) /\ UNCHANGED l

(* Violated once the whole trace is taken: the verdict that it passed. *)
TraceLeft == l <= Len(Trace)

=============================================================================
