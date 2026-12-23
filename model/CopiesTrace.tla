---------------------------- MODULE CopiesTrace ----------------------------
(***************************************************************************)
(* Trace validation of the driver against the copies as it keeps them      *)
(* today, CopiesDriver.tla (D40, D48): the                                 *)
(* writes of the two copies of a metadata block, the CRCs put into them,   *)
(* the data of a chunk sent and read to settle it, and what a load of the  *)
(* area found, as the tracepoints of the driver give them, are a behaviour *)
(* of the model if each event can be taken in order.                       *)
(*                                                                         *)
(* tools/tlc.py --trace projects the trace of a run on one sector of one   *)
(* chunk, as the driver writes and settles the CRCs of a chunk by sectors; *)
(* it is the only chunk of the model. A CRC is the number of the value it  *)
(* accepts, 0 for zeros and the tombstone (Empty). It writes the           *)
(* projection as module TraceData.                                         *)
(*                                                                         *)
(* The driver changes an entry in RAM and sends the block apart, and other *)
(* chunks of the block have it sent too, so the steps of the model that do *)
(* both at once are taken here in parts: Set, Write and Done. What a part  *)
(* asks for is what the model asks, by its own operators: Ready, SettleDue,*)
(* MayWrite, Trailing, Passes.                                             *)
(***************************************************************************)
EXTENDS CopiesDriver, Sequences, TraceData

CONSTANT Untold \* a CRC the trace has not told, in a block read while the bit of the chunk was clear

VARIABLES
    l,      \* the next event of the trace to take
    aside   \* what the steps taken in parts hold: see Aside
tracev == <<l, aside>>

C == 1

(* put: the CRC put into the trailing copy and not sent yet; sent: of each  *)
(* copy, the write in flight and how it ends, as a settle may write the     *)
(* trailing copy beside a write back in the leading one; lands: whether the *)
(* data sent lands; trailed: the trailing copy took the CRC in this sync;   *)
(* left: the copies of the block the driver may leave unwritten, as it said *)
(* so; read: the data just read to settle the chunk; flushed: the device has *)
(* flushed since the resume of the table; asked: it was told to, though it   *)
(* may have refused, and the table is shut then (D50); zeroed: the entry of  *)
(* the chunk was zeroed in this sync, as the mark stays until the last flush *)
(* succeeds and the next sync zeroes it again (D52).                        *)
Aside == [put |-> None, read |-> None, sent |-> [x \in Copy |-> None], lands |-> TRUE, trailed |-> FALSE,
          left |-> {}, flushed |-> FALSE, asked |-> FALSE, zeroed |-> FALSE]

Value(v) == IF v = 0 THEN Empty ELSE v
NoneSent == \A x \in Copy : aside.sent[x] = None
Loaded == ram.L[C] # None
NoJob == ram.job = None
At(steps) == IF NoJob THEN FALSE ELSE ram.job.step \in steps
Only(v) == [c \in Chunks |-> v]
Syncing == ram.pc = "copies"
ZeroDue == ram.zero # {} /\ ~aside.zeroed
NoMarks(r) == [r EXCEPT !.since = {}, !.failed = {}, !.zero = {}]

-----------------------------------------------------------------------------
(* A CRC put into the leading copy in RAM: by a write back, StartWriteBack; *)
(* or zeros, for a chunk marked, in a sync once the bitmap is durable,      *)
(* SyncZero.                                                                *)
SetLead(v) ==
    /\ v # Empty /\ Idle /\ NoJob /\ Loaded /\ Held # {} /\ Ready(C)
    /\ aside.flushed
    /\ ram' = [ram EXCEPT !.L[C] = v, !.cache[C] = v, !.job = [chunks |-> {C}, step |-> "lead"]]
    /\ hist' = [hist EXCEPT ![C] = Stored(@, v)]
    /\ UNCHANGED <<dev, vol, out, env, n, aside>>
SetZero(v) ==
    /\ v = Empty /\ Syncing /\ C \in ram.zero /\ ~aside.zeroed /\ Loaded /\ Held # {} /\ MayWrite("L", {})
    /\ ram' = [ram EXCEPT !.L[C] = Empty, !.since = @ \cup {C}, !.failed = @ \ {C}]
    /\ aside' = [aside EXCEPT !.trailed = FALSE, !.zeroed = TRUE]
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

(* Into the trailing copy: by a settle, or by the sync. *)
SetTrail(v) ==
    /\ Loaded /\ v = ram.L[C] /\ aside.put = None
    /\ \/ Idle /\ SettleDue(C) /\ aside.flushed /\ aside.read = v
       \/ Syncing /\ C \in Trailing /\ ~ZeroDue
    /\ aside' = [aside EXCEPT !.put = v, !.read = None]
    /\ UNCHANGED vars

-----------------------------------------------------------------------------
(* A copy of the block sent from RAM. With FUA, the leading one by a write  *)
(* back, of this chunk or of another one of the block, and the trailing one *)
(* by a settle; without, both by the sync. How it ends is chosen here, and  *)
(* Done has to tell it.                                                     *)
Sends(x, entries, fua) ==
    /\ aside.sent[x] = None
    /\ \E end \in Ends(x) :
         /\ BlockWritten(x, entries, fua, end)
         /\ aside' = [aside EXCEPT !.sent[x] = [fua |-> fua, entries |-> entries, ok |-> end = "ok"],
                                   !.put = IF x = "T" THEN None ELSE @]
         /\ n' = Count(BlockCached(x, entries, end), end)
    /\ UNCHANGED <<ram, env, hist>>

Trail == IF aside.put = None THEN ram.T ELSE Only(aside.put)
Write(x, fua) ==
    /\ Loaded
    /\ IF x = "L"
       THEN /\ Sends("L", ram.L, fua)
            /\ IF fua THEN Idle /\ Held # {} /\ MayWrite("L", Under) /\ (NoJob \/ At({"lead"}))
               ELSE Syncing /\ ~ZeroDue /\ MayWrite("L", {})
       ELSE /\ Sends("T", Trail, fua)
            /\ IF fua THEN Idle /\ MayWrite("T", IF aside.put = None THEN {} ELSE {C})
               ELSE Syncing /\ MayWrite("T", {}) /\ (C \in Trailing /\ ~aside.trailed => aside.put # None)

Done(x, ok) ==
    LET s == aside.sent[x]
        end == IF ok THEN "ok" ELSE "fails" IN
    /\ s # None /\ s.ok = ok
    /\ ram' = IF x = "L" /\ s.fua
              THEN IF C \in Under THEN [ram EXCEPT !.job.step = IF ok THEN "data" ELSE "failed"] ELSE ram
              ELSE IF x = "L" THEN Marks(ram, "L", end)
              ELSE Marks([ram EXCEPT !.T = s.entries], "T", end)
    /\ aside' = [aside EXCEPT !.sent[x] = None,
                              !.trailed = @ \/ (x = "T" /\ ~s.fua /\ C \in Trailing /\ s.entries[C] = ram.L[C])]
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

(* The driver says it leaves a block of a copy unwritten, as the copy does  *)
(* not read and a chunk matches only it.                                    *)
Refused(x) ==
    /\ Loaded /\ x \in ram.filled
    /\ aside' = [aside EXCEPT !.left = @ \cup {x}, !.put = IF x = "T" THEN None ELSE @,
                              !.zeroed = @ \/ (x = "L" /\ Syncing)]
    /\ UNCHANGED <<dev, vol, out, ram, env, n, hist>>

-----------------------------------------------------------------------------
(* The data of the chunk sent, only once its CRC is durable, and the end of *)
(* the write back, DataWrite. One that failed before it sent anything, as   *)
(* both copies failed, ends at once. mine: whether it wrote this sector.    *)
SendData ==
    /\ At({"data"})
    /\ \E lands \in BOOLEAN :
         /\ vol' = IF lands THEN [vol EXCEPT !["data"][C] = ram.cache[C]] ELSE vol
         /\ aside' = [aside EXCEPT !.lands = lands]
    /\ ram' = [ram EXCEPT !.job.step = "sent"]
    /\ UNCHANGED <<dev, out, env, n, hist>>

Repairs(r) == [r EXCEPT !.bad = @ \ {"L"}, !.filled = @ \ {"L"}]
EndData(ok, mine) ==
    /\ \/ /\ mine /\ ok /\ At({"sent"}) /\ aside.lands
          /\ ram' = Repairs([ram EXCEPT !.job = None, !.since = @ \cup {C}, !.cache = NoBlock])
       \/ /\ mine /\ ~ok /\ (NoJob \/ At({"sent", "failed"}))
          /\ ram' = [Fails(ram, {C}) EXCEPT !.marked = {}]
       \/ /\ ~mine
          /\ ram' = IF ok THEN Repairs(ram) ELSE [ram EXCEPT !.failed = @ \cup {C}]
    /\ aside' = [aside EXCEPT !.lands = TRUE]
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>
OtherEnds == Loaded /\ ram' = Repairs(ram) /\ UNCHANGED <<dev, vol, out, env, n, hist, aside>>

(* The data read to settle the chunk: what the device holds; or damage, a   *)
(* value no CRC was ever of, or no read; and after damage what a rebuild    *)
(* may have put there, a value a copy accepts.                              *)
Holds(v) == dev' = [dev EXCEPT !["data"][C] = v] /\ vol' = [vol EXCEPT !["data"][C] = None]
ReadData(ok, v, known) ==
    /\ Idle /\ Loaded /\ C \notin ram.since /\ aside.flushed
    /\ LET below == View("data", C) IN
       \/ ok /\ v = below /\ UNCHANGED <<dev, vol>>
       \/ ok /\ ~known /\ Holds(Bad)
       \/ ok /\ below = Bad /\ v \in {Entry("L", C), Entry("T", C)} /\ Holds(v)
       \/ ~ok /\ Holds(Bad)
    /\ aside' = [aside EXCEPT !.read = IF ok THEN v ELSE None]
    /\ UNCHANGED <<out, ram, env, n, hist>>

-----------------------------------------------------------------------------
(* The bitmap of written chunks and the discard, Discard in parts; no bit   *)
(* changes amid a sync. A tombstone may be marked there, to be replaced.    *)
SetBit(on) ==
    /\ Idle
    /\ ram' = IF on THEN [ram EXCEPT !.bit = {C}]
              ELSE [ram EXCEPT !.bit = {}, !.clears = TRUE, !.cache = NoBlock]
    /\ hist' = IF on THEN hist ELSE [hist EXCEPT ![C] = Stored(@, Zero)]
    /\ UNCHANGED <<dev, vol, out, env, n, aside>>
MarkZero ==
    /\ C \notin ram.bit /\ NoJob /\ Loaded
    /\ ram' = [ram EXCEPT !.zero = {C}]
    /\ UNCHANGED <<dev, vol, out, env, n, hist, aside>>

-----------------------------------------------------------------------------
(* The area read, Load: what each copy that read holds is what the device   *)
(* has, or is learnt now. Not before the flush of the resume. An area read  *)
(* again keeps the pin marks a suspend kept or a table handed over (D52);   *)
(* one pinned is not dropped, but in a table shut, not flushed since its   *)
(* resume, which pins nothing.                                              *)
Found(x, v) == View(x, C) \in {v, Untold}
Learn(x, v) == [dev EXCEPT ![x][C] = IF vol[x][C] = None THEN v ELSE @]
LoadAs(readable, set, lead, trail) ==
    /\ ram.pc # "down" /\ NoJob /\ (Loaded => (~aside.flushed \/ (ram.since = {} /\ ram.zero = {}))) /\ aside.asked
    /\ readable = {} \/ set = (C \in ram.bit)
    /\ set /\ "L" \in readable => Found("L", lead)
    /\ set /\ "T" \in readable => Found("T", trail)
    /\ dev' = [dev EXCEPT !["L"][C] = IF set /\ "L" \in readable /\ View("L", C) = Untold THEN lead ELSE @,
                          !["T"][C] = IF set /\ "T" \in readable /\ View("T", C) = Untold THEN trail ELSE @]
    /\ out' = Copy \ readable
    /\ LET now(x) == Only(IF vol[x][C] # None /\ vol[x][C] # Untold THEN vol[x][C] ELSE dev'[x][C]) IN
       ram' = [ram EXCEPT !.L = IF "L" \in readable THEN now("L") ELSE IF "T" \in readable THEN now("T") ELSE Only(Untold),
                          !.T = IF "T" \in readable THEN now("T") ELSE IF "L" \in readable THEN now("L") ELSE Only(Untold),
                          !.bad = Copy \ readable,
                          !.filled = IF Cardinality(readable) = 1 THEN Copy \ readable ELSE {},
                          !.failed = IF Loaded /\ aside.flushed THEN {} ELSE @]
    /\ aside' = [Aside EXCEPT !.flushed = aside.flushed, !.asked = TRUE]
    /\ UNCHANGED <<vol, env, n, hist>>

(* ReadAgain. *)
Again(x, set, v) ==
    /\ Loaded /\ x \in ram.filled
    /\ set = (C \in ram.bit) /\ (set => Found(x, v))
    /\ dev' = IF set /\ View(x, C) = Untold THEN Learn(x, v) ELSE dev
    /\ out' = out \ {x}
    /\ ram' = [ram EXCEPT ![x] = Only(IF set THEN v ELSE View(x, C)), !.bad = @ \ {x}, !.filled = @ \ {x}]
    /\ UNCHANGED <<vol, env, n, hist, aside>>

-----------------------------------------------------------------------------
(* A flush of the lower device: the one the sync is at, or one of another   *)
(* reason, as at a resume, when data in flight may be left out. *)
Durable == env' = [env EXCEPT !.bits = Only({C \in ram.bit})]
Flush(ok) ==
    /\ ram.pc # "down" /\ (~Idle => NoneSent)
    /\ \/ ok /\ FlushOk
       \/ ok /\ At({"sent"}) /\ UNCHANGED <<dev, vol, n>>
       \/ ~ok /\ FlushFails("flush", hist)
    /\ CASE ram.pc = "flush" /\ ok -> /\ ram' = [ram EXCEPT !.pc = "bits"]
                                      /\ env' = [env EXCEPT !.bits[C] = @ \cup {C \in ram.bit}]
         [] ram.pc = "bits" /\ ok  -> ram' = [ram EXCEPT !.pc = "copies", !.clears = FALSE] /\ Durable
         [] ram.pc = "idle" /\ ok  -> UNCHANGED <<ram, env>>
         [] ram.pc = "last"        -> /\ ram' = IF ok THEN NoMarks([ram EXCEPT !.pc = "idle"]) ELSE [ram EXCEPT !.pc = "idle"]
                                      /\ UNCHANGED env
         [] OTHER                  -> ~ok /\ ram.pc # "copies" /\ ram' = [ram EXCEPT !.pc = "idle"] /\ UNCHANGED env
    /\ aside' = [aside EXCEPT !.flushed = @ \/ (ok /\ ram.pc \in {"flush", "idle"}), !.asked = TRUE]
    /\ UNCHANGED <<out, hist>>

(* The steps of the sync no event tells: its start; the bitmap with nothing *)
(* of this chunk to write, or a write of it that failed; and the copies     *)
(* over, once the CRCs of the sync are in both, or the driver said it       *)
(* leaves the block; the last flush, with nothing to make durable, after   *)
(* which the pin marks go, as after one that succeeds (D52).               *)
Silent ==
    /\ NoneSent /\ aside.put = None
    /\ \/ /\ Idle /\ NoJob /\ ram' = [ram EXCEPT !.pc = "flush"] /\ UNCHANGED <<env, aside>>
       \/ /\ ram.pc = "bits" /\ env.bits[C] = {C \in ram.bit}
          /\ ram' = [ram EXCEPT !.pc = "copies", !.clears = FALSE] /\ UNCHANGED <<env, aside>>
       \/ /\ ram.pc = "bits" /\ ram' = [ram EXCEPT !.pc = "idle"] /\ UNCHANGED <<env, aside>>
       \/ /\ Syncing /\ (~ZeroDue \/ (Loaded /\ Held = {}))
          /\ Trailing = {} \/ aside.trailed \/ "T" \in aside.left
          /\ ram' = [ram EXCEPT !.pc = "last"]
          /\ aside' = [aside EXCEPT !.trailed = FALSE, !.left = {}, !.zeroed = FALSE]
          /\ UNCHANGED env
       \/ /\ ram.pc = "last" /\ vol = NoVol /\ ram' = NoMarks([ram EXCEPT !.pc = "idle"]) /\ UNCHANGED <<env, aside>>
    /\ UNCHANGED <<dev, vol, out, n, hist, l>>

-----------------------------------------------------------------------------
(* The change of the table. A suspend drops the area, after a sync, or     *)
(* keeping its pin marks if that failed (D52). The next table starts after  *)
(* a crash, or takes over the bitmap or the marks of the old one, Reload.   *)
Forgets(r) == [r EXCEPT !.L = NoBlock, !.T = NoBlock, !.bad = {}, !.filled = {}]
Suspend(ok) ==
    /\ Idle /\ NoJob /\ (ok => ram.since = {} /\ ram.zero = {})
    /\ ram' = Forgets(ram)
    /\ aside' = Aside
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>
Crashes ==
    /\ \E kept \in SUBSET DOMAIN dev :
         dev' = [x \in DOMAIN dev |-> IF x \in kept /\ vol[x][C] # None THEN vol[x] ELSE dev[x]]
    /\ vol' = NoVol
    /\ ram' = [Start({}, {}, FALSE) EXCEPT !.pc = "down"]
    /\ hist' = [hist EXCEPT ![C] = PowerLost(@)]
    /\ aside' = Aside
    /\ UNCHANGED <<out, env, n>>
Resumes ==
    /\ ram.pc = "down"
    /\ \E set \in env.bits[C] :
         /\ ram' = Start(IF set THEN {C} ELSE {}, {}, FALSE)
         /\ env' = [env EXCEPT !.bits = Only({set})]
    /\ UNCHANGED <<dev, vol, out, n, hist, aside>>
TakesOver ==
    /\ Idle /\ NoJob
    /\ ram' = [Start(ram.bit, {}, env.bits[C] # {C \in ram.bit}) EXCEPT !.since = ram.since, !.failed = ram.failed,
                                                                       !.zero = ram.zero]
    /\ aside' = Aside
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

Step ==
    LET e == Trace[l] IN
    CASE e.e = "Set"       -> IF e.copy = "L" THEN SetLead(Value(e.v)) \/ SetZero(Value(e.v)) ELSE SetTrail(Value(e.v))
      [] e.e = "Write"     -> Write(e.copy, e.fua)
      [] e.e = "Done"      -> Done(e.copy, e.ok)
      [] e.e = "Refused"   -> Refused(e.copy)
      [] e.e = "Data"      -> SendData
      [] e.e = "End"       -> EndData(e.ok, e.mine)
      [] e.e = "OtherEnds" -> OtherEnds
      [] e.e = "Read"      -> ReadData(e.ok, Value(e.v), e.known)
      [] e.e = "BitSet"    -> SetBit(TRUE)
      [] e.e = "BitClear"  -> SetBit(FALSE)
      [] e.e = "ZeroMark"  -> MarkZero
      [] e.e = "Load"      -> LoadAs(e.readable, e.bit, Value(e.lead), Value(e.trail))
      [] e.e = "Again"     -> Again(e.copy, e.bit, Value(e.v))
      [] e.e = "Flush"     -> Flush(e.ok)
      [] e.e = "Suspend"   -> Suspend(e.ok)
      [] e.e = "Crash"     -> Crashes
      [] e.e = "Resume"    -> Resumes
      [] e.e = "TakeOver"  -> TakesOver
      [] OTHER             -> FALSE

(* A trace starts where a table has just read the block in both copies, the *)
(* data of the chunk accepted by one of them, and the bit durable or not;   *)
(* amid a sync too, which reads the block to replace a tombstone there.     *)
TraceInit ==
    LET lead == IF TraceBit THEN Value(TraceLead) ELSE Untold
        trail == IF TraceBit THEN Value(TraceTrail) ELSE Untold IN
    /\ \E data \in IF TraceBit THEN {lead, trail} ELSE {Zero} :
         /\ dev = [data |-> Only(data), L |-> Only(lead), T |-> Only(trail)]
         /\ hist = Only(NewHistory(data))
    /\ vol = NoVol /\ out = {}
    /\ \E pc \in {"idle", "copies"} :
         ram = [Start(IF TraceBit THEN {C} ELSE {}, {}, FALSE) EXCEPT !.pc = pc, !.L = Only(lead), !.T = Only(trail)]
    /\ \E bits \in {{TraceBit}, BOOLEAN} : env = [bits |-> Only(bits), clean |-> {C}, par |-> Only(Zero), held |-> {}]
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, losses |-> 0, failures |-> 0, unread |-> 0, damage |-> 0, cached |-> NoVol]
    /\ l = 1 /\ aside = [Aside EXCEPT !.flushed = TraceFlushed, !.asked = TRUE] /\ TLCSet(1, 0)

(* Register 1 holds the most events taken in any behaviour, see Trace.tla. *)
TraceNext ==
    \/ /\ l <= Len(Trace)
       /\ Step
       /\ l' = l + 1
       /\ IF l > TLCGet(1) THEN TLCSet(1, l) /\ PrintT(<<"taken", l>>) ELSE TRUE
    \/ Silent

(* A read from above takes only a value the history allows, CopiesSound of  *)
(* the model without its rebuild, which the trace does not tell.            *)
ReadSound == Below(C) /\ Loaded /\ Passes(C) => View("data", C) \in Allowed(hist[C])

(* Violated once the whole trace is taken: the verdict that it passed. *)
TraceLeft == l <= Len(Trace)
=============================================================================
