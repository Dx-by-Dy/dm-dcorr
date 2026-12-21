---------------------------- MODULE BitmapsTrace ----------------------------
(***************************************************************************)
(* Trace validation of the driver against Bitmaps.tla (D40, D48): the     *)
(* writes of the copies of one block of a bitmap, the flushes of the lower *)
(* device and the copy taken at a resume, as the tracepoints of the driver *)
(* give them, are a behaviour of the model if each event can be taken in   *)
(* order.                                                                  *)
(*                                                                         *)
(* tools/tlc.py --trace projects the trace of a run on each block and each *)
(* bit of it that changed, the only bit of the model; a change of another  *)
(* bit only makes the block dirty (OtherSet, OtherClear). It writes the    *)
(* projection as module TraceData: Trace, the sequence of events. The      *)
(* events say what was done, not at which step of the sync: the step is    *)
(* for the checker to find.                                                *)
(*                                                                         *)
(* The stripes of the log are not written to here, as Trace.tla follows    *)
(* them: low stays as it is, and LogSound says nothing. Nor are the entries *)
(* of a discard zeroed, which is the work of the copies of the metadata.   *)
(***************************************************************************)
EXTENDS Bitmaps, Sequences, TraceData

VARIABLES
    l,      \* the next event of the trace to take
    sent    \* how the write of the sync in flight ends, "ok" or "fails", or None: BlockDone tells
tracev == <<l, sent>>

B == CHOOSE b \in Bits : TRUE

-----------------------------------------------------------------------------
(* A change of a bit in RAM. Of the bitmap of written chunks by the worker  *)
(* or the end of a write back, outside a sync; of the log before a write of *)
(* a stripe, with no write of the log in flight, or by the sync.            *)
Outside == Idle /\ (Kind = "log" => ram.second = None)
Changed(bits) == ram' = [ram EXCEPT !.bits = bits, !.dirty = TRUE]

SetBit ==
    /\ Outside /\ B \notin ram.bits /\ ~ram.ro
    /\ Changed(ram.bits \cup {B})
    /\ low' = IF Kind = "log" THEN low ELSE [low EXCEPT ![B].v = Data]
    /\ hist' = IF Kind = "log" THEN hist ELSE [hist EXCEPT ![B] = Stored(@, Data)]
    /\ UNCHANGED <<dev, vol, n>>

ClearBit ==
    /\ B \in ram.bits /\ ~ram.ro
    /\ IF Kind = "log" THEN ram.pc = "rest" /\ Changed(ram.bits \ {B}) /\ UNCHANGED hist
       ELSE /\ Outside
            /\ Changed(ram.bits \ {B})
            /\ hist' = [hist EXCEPT ![B] = Stored(@, Zero)]
    /\ UNCHANGED <<dev, vol, low, n>>

ChangeOther(clear) ==
    /\ IF Kind = "log" /\ clear THEN ram.pc = "rest" ELSE Outside
    /\ ~ram.ro /\ Changed(ram.bits)
    /\ UNCHANGED <<dev, vol, low, n, hist>>

-----------------------------------------------------------------------------
(* A flush of the lower device: that of the step the sync is at, or one the *)
(* block has no part in, as for other blocks.                               *)
Flush(ok) ==
    \/ SyncFlush1 \/ SyncFlush2 \/ SyncFlush3
    \/ /\ ram.pc \notin {"flush1", "flush2", "flush3"}
       /\ IF ok THEN FlushOk ELSE FlushFails("flush")
       /\ UNCHANGED <<ram, hist>>

(* The steps of the sync no event tells. A sync may start for other blocks, *)
(* and pass this one by; or end after the first copies, with no flush, as   *)
(* the write of another block failed, and the block is to be written again.  *)
Starts ==
    /\ Outside
    /\ ram' = [ram EXCEPT !.pc = "flush1"]
    /\ UNCHANGED <<dev, vol, low, n, hist>>
Passes ==
    \/ SyncBits /\ ~ram.dirty
    \/ SyncAck
    \/ SyncRestWritten /\ ~ram.pend
    \/ SyncRestLogOf({}) /\ ~ram.dirty
    \/ ram.pc = "flush2" /\ sent = None /\ GivesUp /\ UNCHANGED <<dev, vol, low, n>>

-----------------------------------------------------------------------------
Ended(ok) == n'.failures = IF ok THEN n.failures ELSE n.failures + 1
(* A copy that reached the device though its write failed matters only if a *)
(* later table reads a copy of its generation (TraceTaken): else it counts  *)
(* as not written, or thousands of refused writes would leave as many       *)
(* choices.                                                                 *)
Matters(new, old) ==
    \A i \in Copy : IF new[i] \in {old[i], None, Torn} THEN TRUE ELSE new[i].gen \in TraceTaken

(* A copy sent: the first of a set of the log, which LogSetDone ends; the   *)
(* second of the log, in flight in the model since the first ended; or one  *)
(* of the sync, whose end the model chooses here and BlockDone has to tell.  *)
Fresh(e) == e.copy = ram.first /\ e.generation = ram.gen + 1
Write(e) ==
    \/ LogSetOf({}) /\ ram.dirty /\ Fresh(e) /\ sent' = None
    \/ ram.second = e.copy /\ e.generation = ram.gen /\ sent = None /\ sent' = None /\ UNCHANGED vars
    \/ /\ sent = None
       /\ \/ SyncBits /\ ram.dirty /\ Fresh(e)
          \/ SyncRestLogOf({}) /\ ram.dirty /\ Fresh(e)
          \/ SyncRestWritten /\ ram.pend /\ e.copy = 3 - ram.first /\ e.generation = ram.gen
       /\ sent' = IF n'.failures = n.failures THEN "ok" ELSE "fails"
       /\ sent' = "ok" \/ Matters(vol', vol)

Done(e) ==
    \/ LogSetDone /\ Ended(e.ok) /\ (e.ok \/ Matters(dev', dev)) /\ UNCHANGED sent
    \/ ram.second = e.copy /\ LogSecondDone /\ Ended(e.ok) /\ (e.ok \/ Matters(dev', dev)) /\ UNCHANGED sent
    \/ sent = (IF e.ok THEN "ok" ELSE "fails") /\ sent' = None /\ UNCHANGED vars

-----------------------------------------------------------------------------
(* The first resume of another table. A copy the driver read as valid is    *)
(* one the model has, of its generation; one not valid is torn, or does not *)
(* read. A table that may not write has no block to write. altered: the     *)
(* test changed the copies itself before, so they are what the table read,  *)
(* whatever the bit in each, and only the choice between them is checked.   *)
(* asked: the table told the device to flush before it read (D50).          *)
Invalid == 0
Generation(i, e) == IF i = 1 THEN e.lead ELSE e.trail
ChosenBy(valid, e) ==
    IF e.writable THEN Chosen(valid)
    ELSE [Chosen(valid) EXCEPT !.dirty = FALSE, !.ro = TRUE, !.first = IF valid = {1} THEN 2 ELSE 1]
Take(e) ==
    LET valid == {i \in Copy : Generation(i, e) # Invalid} IN
    /\ ram.pc = "down" /\ e.asked
    /\ \A i \in valid : dev[i] # Torn /\ dev[i].gen = Generation(i, e)
    /\ ram' = ChosenBy(valid, e)
    /\ ram'.gen = e.generation /\ ram'.first = e.first /\ ram'.dirty = e.dirty
    /\ Kind = "log" /\ e.writable => (B \in ram'.bits) = e.bit
    /\ UNCHANGED <<dev, vol, low, n, hist>>
Alter(e) ==
    /\ ram.pc = "down"
    /\ \E bits \in [Copy -> SUBSET Bits] :
         dev' = [i \in Copy |-> IF Generation(i, e) = Invalid THEN Torn ELSE Block(Generation(i, e), bits[i])]
    /\ UNCHANGED <<vol, low, ram, n, hist>>

(* Another table takes over the bitmap of written chunks of this one, with  *)
(* what it has still to write.                                              *)
TakeOver == Idle /\ UNCHANGED vars

Step ==
    LET e == Trace[l] IN
    CASE e.e = "BitSet"     -> SetBit /\ UNCHANGED sent
      [] e.e = "BitClear"   -> ClearBit /\ UNCHANGED sent
      [] e.e = "OtherSet"   -> ChangeOther(FALSE) /\ UNCHANGED sent
      [] e.e = "OtherClear" -> ChangeOther(TRUE) /\ UNCHANGED sent
      [] e.e = "Flush"      -> Flush(e.ok) /\ Ended(e.ok) /\ sent = None /\ UNCHANGED sent
      [] e.e = "BlockWrite" -> Write(e)
      [] e.e = "BlockDone"  -> Done(e)
      [] e.e = "Crash"      -> Crash /\ sent' = None
      [] e.e = "Altered"    -> Alter(e) /\ UNCHANGED sent
      [] e.e = "BlockTake"  -> Take(e) /\ UNCHANGED sent
      [] e.e = "TakeOver"   -> TakeOver /\ UNCHANGED sent
      [] OTHER              -> FALSE

(* Register 1 holds the most events taken in any behaviour, see Trace.tla. *)
(* A trace starts where a table took two copies of one generation, TraceGen, *)
(* with the bit set or not.                                                 *)
TraceInit ==
    LET bits == IF TraceBit THEN {B} ELSE {} IN
    /\ dev = [i \in Copy |-> Block(TraceGen, bits)]
    /\ vol = NoVol
    /\ low = [b \in Bits |-> [d |-> IF Kind = "log" THEN "safe" ELSE IF TraceBit THEN Data ELSE None, v |-> Zero]]
    /\ ram = [Start(TraceGen, bits, 1, FALSE, FALSE) EXCEPT !.marked = {}]
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, failures |-> 0, losses |-> 0, unread |-> 0, cached |-> NoVol]
    /\ hist = [b \in Bits |-> NewHistory(IF TraceBit THEN Data ELSE Zero)]
    /\ l = 1 /\ sent = None /\ TLCSet(1, 0)

TraceNext ==
    \/ /\ l <= Len(Trace)
       /\ Step
       /\ l' = l + 1
       /\ IF l > TLCGet(1) THEN TLCSet(1, l) /\ PrintT(<<"taken", l>>) ELSE TRUE
    \/ (Starts \/ Passes) /\ UNCHANGED tracev

(* Violated once the whole trace is taken: the verdict that it passed. *)
TraceLeft == l <= Len(Trace)
=============================================================================
