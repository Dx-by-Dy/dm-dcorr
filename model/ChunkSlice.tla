----------------------------- MODULE ChunkSlice -----------------------------
(***************************************************************************)
(* A slice model (D48): one chunk of data, X, through all the mechanisms   *)
(* at once, as src/ does it today: its entry in the cache, the two copies  *)
(* of its CRC, its bit in the bitmap of written chunks and that of its     *)
(* stripe in the log, each block in two copies with generations, the       *)
(* parity and the order of the sync; with the faults of the threat model:  *)
(* crashes, writes the device lost, copies of a bitmap that do not read at *)
(* a resume, damage and failed flushes. The contract monitor is beside it. *)
(*                                                                         *)
(* The other data members of the stripe are written, hold zeros and are    *)
(* sound, so a parity is told by the value of X it encodes, and solves for *)
(* X alone. The parity has no CRC, bit or lost write of its own here; the  *)
(* tombstone counts as zeros, as neither accepts data; of failures only    *)
(* that of a flush is here. Parity.tla has what this leaves out.           *)
(*                                                                         *)
(* A write to the device completes into its volatile cache, vol; a flush   *)
(* makes all of them durable, the device any of them when it likes, and a  *)
(* crash keeps any of them. So the writes of one batch of the driver are   *)
(* one step: which of them were sent, done or on the medium at a crash is  *)
(* the choice of the crash. A flush that fails may drop one of them.       *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Values,         \* what a write from above may write: model values
    Seed,           \* X at the start: Zero, never written, or a value, written and settled
    DeferMax,       \* D, 0 or 1
    Losses,         \* the places whose writes the device may lose: of "data", "L", "T", "W1", "W2", "G1", "G2"
    Dropping,       \* the places one of whose writes a flush that fails may drop from the cache of the device
    Unread,         \* the copies that may not read at a resume: of "W1", "W2", "G1", "G2"
    ReadOnly,       \* whether a table may be read only: a set of BOOLEAN
    Flushes,        \* whether flushes come from above
    ReadsInSync,    \* whether reads come from above during a sync too, not only beside an idle worker
    MaxWrites, MaxCrashes, MaxLosses, MaxUnread, MaxDamage, MaxFailures,
    None, Empty, Bad, Garbage   \* model values: nothing, a CRC no data has, damaged data, a wrong parity

INSTANCE Contract

Zero == 0
Places == {"data", "par", "L", "T", "W1", "W2", "G1", "G2"}

VARIABLES
    dev,    \* what each place holds durably: the data of X, its value in the parity, the CRC in the leading
            \* and the trailing copy as the value it accepts, and the copies of the block of each bitmap
    vol,    \* what the volatile cache of the device holds for each place, or None
    ram,    \* what the driver holds, see Start
    n,      \* how often each fault came
    hist    \* the history of the contract

vars == <<dev, vol, ram, n, hist>>

Block(gen, bit) == [gen |-> gen, bit |-> bit]
W(i) == IF i = 1 THEN "W1" ELSE "W2"
G(i) == IF i = 1 THEN "G1" ELSE "G2"
Other(i) == 3 - i
View(x) == IF vol[x] # None THEN vol[x] ELSE dev[x]
NoVol == [x \in Places |-> None]

(* RAM after a resume that found this on the device. pc: what the worker is *)
(* at; "down" after a crash. l, t: the copies of the CRC. w, g: the bit of X *)
(* and of its stripe, with the generation of the block, the copy to write    *)
(* first and whether it is to be written. marked: the stripe waits for its   *)
(* resync; stuck: it could not be recomputed. cache: the data of X to write  *)
(* back. disc: a discard waits. since: written back since the last flush.    *)
(* zero: its entries wait to be zeroed. clears: a clear of the bitmap is not *)
(* durable yet. pent: the parity entry, a change of X or its whole value.    *)
(* psince: the parity written back since the last flush. new: the parity of  *)
(* new data. job: the write back under way.                                  *)
Start(l, t, w, g, ro, blocked) ==
    [pc |-> "idle", l |-> l, t |-> t, w |-> w, g |-> g, marked |-> g.bit /\ ~ro, stuck |-> FALSE,
     cache |-> None, disc |-> FALSE, since |-> FALSE, zero |-> FALSE, clears |-> FALSE, pent |-> None, psince |-> FALSE,
     new |-> None, job |-> None, serving |-> FALSE, sent |-> {}, ro |-> ro, blocked |-> blocked]
Bit(gen, bit, first, dirty) == [gen |-> gen, bit |-> bit, first |-> first, dirty |-> dirty]

Init ==
    LET crc == IF Seed = Zero THEN Empty ELSE Seed
        w == Block(0, Seed # Zero)
        g == Block(0, FALSE) IN
    /\ dev = [x \in Places |-> CASE x \in {"data", "par"} -> Seed
                                 [] x \in {"L", "T"} -> crc
                                 [] x \in {"W1", "W2"} -> w
                                 [] OTHER -> g]
    /\ vol = NoVol
    /\ ram = Start(crc, crc, Bit(0, w.bit, 1, FALSE), Bit(0, FALSE, 1, FALSE), FALSE, FALSE)
    /\ n = [writes |-> 0, crashes |-> 0, losses |-> 0, unread |-> 0, damage |-> 0, failures |-> 0]
    /\ hist = NewHistory(Seed)

-----------------------------------------------------------------------------
(* Writes of the device. ws gives what is written where; fua the places     *)
(* written with FUA, durable at once. The device may lose one of them, and   *)
(* says it is done.                                                         *)
Lost(ws) == {{}} \cup (IF n.losses < MaxLosses THEN {{x} : x \in DOMAIN ws \cap Losses} ELSE {})
Send(ws, fua, lost) ==
    LET kept == DOMAIN ws \ lost IN
    /\ dev' = [x \in Places |-> IF x \in kept \cap fua THEN ws[x] ELSE dev[x]]
    /\ vol' = [x \in Places |-> IF x \notin kept THEN vol[x] ELSE IF x \in fua THEN None ELSE ws[x]]
    /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost)]
(* A flush of the lower device, and the end of writes with FUA in flight. *)
Landed(S) == [x \in Places |-> IF x \in S /\ vol[x] # None THEN vol[x] ELSE dev[x]]
Flushed == dev' = Landed(Places) /\ vol' = NoVol /\ UNCHANGED n

(* The device writes some of its cache to the medium unasked. The copies of *)
(* the log in it are in flight with FUA, see LogSecond, or wait for flush3. *)
Destage ==
    /\ ram.pc # "down"
    /\ \E x \in Places \ {"G1", "G2"} :
         vol[x] # None /\ dev' = [dev EXCEPT ![x] = vol[x]] /\ vol' = [vol EXCEPT ![x] = None]
    /\ UNCHANGED <<ram, n, hist>>

(* What a read gave before the write of X still in the cache of the device: *)
(* zeros, whatever lies below, if its bit was clear, which is durable then. *)
Before == IF (IF dev["W2"].gen > dev["W1"].gen THEN dev["W2"] ELSE dev["W1"]).bit THEN dev["data"] ELSE Zero

(* A flush that fails leaves the cache of the device as it was, or without  *)
(* one write, and the next flush then succeeds without it. h: the history   *)
(* to go on from.                                                           *)
FlushFails(h) ==
    /\ n.failures < MaxFailures /\ n' = [n EXCEPT !.failures = @ + 1]
    /\ UNCHANGED dev
    /\ \/ vol' = vol /\ hist' = h
       \/ \E x \in Dropping :
            /\ vol[x] # None /\ vol' = [vol EXCEPT ![x] = None]
            /\ hist' = IF x = "data" THEN WriteLost(h, Before) ELSE h

Idle == ram.pc = "idle"
Writable == ~ram.ro /\ ~ram.blocked
Writing == ram.pc \in {"log", "lead", "data"}

-----------------------------------------------------------------------------
(* Data read from the device passes if either copy of its CRC accepts it. *)
Passes(v) == v \in {ram.l, ram.t} \ {Empty}
DataPasses == Passes(View("data"))

(* The rebuild of X, with no parity entry pending: from the parity of new    *)
(* data while X is deferred, else from the parity. In a stripe marked the    *)
(* leading copy has to accept it, and the trailing one too or X to have been *)
(* written back since the last flush (D42, point 4).                         *)
Solved == IF ram.new # None THEN ram.new ELSE View("par")
Taken == IF ram.marked THEN Solved = ram.l /\ ram.l # Empty /\ (Solved = ram.t \/ ram.since) ELSE Passes(Solved)
Rebuilds == ram.pent = None /\ ram.w.bit /\ ~DataPasses /\ Taken

-----------------------------------------------------------------------------
(* From above. A write goes into the cache, unless X is under write back. *)
WriteAbove(v) ==
    /\ ram.pc # "down" /\ Writable /\ ~Writing /\ n.writes < MaxWrites
    /\ ram' = [ram EXCEPT !.cache = v]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = Stored(hist, v)
    /\ UNCHANGED <<dev, vol>>

DiscardAbove ==
    /\ ram.pc # "down" /\ Writable /\ ~ram.disc /\ n.writes < MaxWrites
    /\ ram' = [ram EXCEPT !.disc = TRUE]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ UNCHANGED <<dev, vol, hist>>

FlushAbove ==
    /\ Flushes /\ ram.pc # "down" /\ hist.flush = None
    /\ hist' = FlushSubmitted(hist)
    /\ UNCHANGED <<dev, vol, ram, n>>

ReadAbove ==
    /\ ram.pc # "down" /\ (ReadsInSync \/ Idle)
    /\ \/ ram.cache # None /\ hist' = Returned(hist, ram.cache)
       \/ ram.cache = None /\ ~ram.w.bit /\ hist' = Returned(hist, Zero)
       \/ ram.cache = None /\ ram.w.bit /\ DataPasses /\ hist' = Returned(hist, View("data"))
    /\ UNCHANGED <<dev, vol, ram, n>>

(* A read that fails its CRC is rebuilt by the worker, and the value written *)
(* in place, with no CRC and no bit; a table that may not write only gives   *)
(* it to the read.                                                           *)
RebuildAbove ==
    /\ Idle /\ ram.cache = None /\ Rebuilds
    /\ hist' = Returned(hist, Solved)
    /\ IF Writable
       THEN \E lost \in Lost([data |-> Solved]) : Send([data |-> Solved], {}, lost)
       ELSE UNCHANGED <<dev, vol, n>>
    /\ UNCHANGED ram

-----------------------------------------------------------------------------
(* The worker. *)

(* Before the first write to the stripe, or a discard of X written: the bit  *)
(* goes to one copy of its block with FUA, waited for, then to the other     *)
(* with FUA, which only the next change of the block and the sync wait for.  *)
SetLog ==
    /\ Idle /\ Writable /\ ~ram.g.bit
    /\ ram.cache # None \/ (ram.disc /\ ram.w.bit)
    /\ LET first == G(ram.g.first)
           second == G(Other(ram.g.first))
           b == Block(ram.g.gen + 1, TRUE)
           ws == [x \in {first, second} |-> b] IN
       /\ vol["G1"] = None /\ vol["G2"] = None
       /\ \E lost \in Lost(ws) : Send(ws, {first}, lost)
       /\ ram' = [ram EXCEPT !.g = Bit(b.gen, TRUE, 1, FALSE)]
    /\ UNCHANGED hist

(* The writes of the other copies of the log end. *)
LogSecond ==
    /\ ram.pc # "down" /\ (vol["G1"] # None \/ vol["G2"] # None)
    /\ ram.pc \notin {"flush3"}
    /\ dev' = Landed({"G1", "G2"})
    /\ vol' = [vol EXCEPT !["G1"] = None, !["G2"] = None]
    /\ UNCHANGED <<ram, n, hist>>

(* X read whose copies differ and whose data only the leading one accepts:   *)
(* the trailing one gets that CRC with FUA, before a write back of X or      *)
(* after a read.                                                             *)
SettleDue == ram.w.bit /\ ~ram.since /\ ram.l # ram.t /\ ram.l # Empty /\ View("data") = ram.l
Settle ==
    /\ Idle /\ Writable /\ SettleDue
    /\ \E lost \in Lost([T |-> ram.l]) : Send([T |-> ram.l], {"T"}, lost)
    /\ ram' = [ram EXCEPT !.t = ram.l]
    /\ UNCHANGED hist

(* A write back waits for a sync if X was written since the last flush, or   *)
(* if its bit is clear while a clear is not durable (the barrier).            *)
NoBarrier == ~ram.since /\ (ram.w.bit \/ ~ram.clears)

(* The stripe cannot be updated by a delta: it is marked for its resync, and *)
(* the parity entry drops what it holds.                                     *)
Marked(r) == [r EXCEPT !.marked = TRUE, !.pent = None]

(* The write back of X: by a stripe operation if the stripe is marked, with  *)
(* its parity deferred, or by read-modify-write, the old data read first and *)
(* verified. old: the value the delta, or the parity of new data, starts at.  *)
StartWriteBack(kind) ==
    /\ Idle /\ Writable /\ ram.cache # None /\ ram.g.bit /\ NoBarrier /\ ~SettleDue
    /\ CASE kind = "op" -> ram.marked
         [] kind = "defer" -> ~ram.marked /\ DeferMax > 0 /\ ram.pent = None
         [] kind = "rmw" -> ~ram.marked /\ ram.new = None
    /\ LET reads == ram.w.bit /\ (kind = "rmw" \/ (kind = "defer" /\ ram.new # None))
           old == IF reads THEN View("data") ELSE Zero IN
       ram' = IF reads /\ ~DataPasses THEN Marked(ram)
              ELSE [ram EXCEPT !.pc = "lead",
                               !.job = [kind |-> kind, old |-> old, val |-> ram.cache],
                               !.marked = IF kind = "op" THEN FALSE ELSE @,
                               !.pent = IF kind = "op" THEN [whole |-> TRUE, old |-> Zero, val |-> ram.cache] ELSE @,
                               !.new = CASE kind = "op" -> None
                                         [] kind = "rmw" -> None
                                         [] kind = "defer" -> IF ram.new = None \/ ram.new = old THEN ram.cache
                                                              ELSE Garbage]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* The leading copy of the CRC with FUA, then the data. *)
LeadWrite ==
    /\ ram.pc = "lead"
    /\ \E lost \in Lost([L |-> ram.job.val]) : Send([L |-> ram.job.val], {"L"}, lost)
    /\ ram' = [ram EXCEPT !.l = ram.job.val, !.pc = "data"]
    /\ UNCHANGED hist

AddDelta(p, old, val) ==
    IF p = None THEN [whole |-> FALSE, old |-> old, val |-> val]
    ELSE IF p.val = old THEN [p EXCEPT !.val = val] ELSE [p EXCEPT !.val = Garbage]

DataWrite ==
    /\ ram.pc = "data"
    /\ \E lost \in Lost([data |-> ram.job.val]) :
         /\ Send([data |-> ram.job.val], {}, lost)
         /\ hist' = IF lost = {} THEN hist ELSE WriteLost(hist, IF ram.w.bit THEN View("data") ELSE Zero)
    /\ ram' = [ram EXCEPT !.pc = "idle", !.job = None, !.cache = None, !.since = TRUE, !.stuck = FALSE,
                          !.w = IF @.bit THEN @ ELSE [@ EXCEPT !.bit = TRUE, !.dirty = TRUE],
                          !.pent = IF ram.job.kind = "rmw" THEN AddDelta(@, ram.job.old, ram.job.val) ELSE @]

(* The write back of the parity entry, whole or by read-modify-write of the *)
(* parity; with a barrier of its own. A stripe operation writes it beside    *)
(* the data.                                                                 *)
ParityWrite ==
    /\ ram.pent # None /\ ram.g.bit /\ Writable /\ ~ram.psince
    /\ Idle \/ (ram.pc \in {"lead", "data"} /\ ram.job.kind = "op")
    /\ vol' = [vol EXCEPT !["par"] = IF ram.pent.whole \/ View("par") = ram.pent.old THEN ram.pent.val ELSE Garbage]
    /\ ram' = [ram EXCEPT !.pent = None, !.psince = TRUE]
    /\ UNCHANGED <<dev, n, hist>>

(* The resync: X read and verified, or zeros with its bit clear, or rebuilt  *)
(* and written in place; else the stripe is stuck until X is written.        *)
Resync ==
    /\ Idle /\ Writable /\ ram.marked /\ ~ram.stuck
    /\ LET whole(v) == [ram EXCEPT !.marked = FALSE, !.new = None,
                                  !.pent = [whole |-> TRUE, old |-> Zero, val |-> v]] IN
       IF ~ram.w.bit THEN ram' = whole(Zero) /\ UNCHANGED <<dev, vol, n>>
       ELSE IF DataPasses THEN ram' = whole(View("data")) /\ UNCHANGED <<dev, vol, n>>
       ELSE IF Rebuilds
       THEN /\ ram' = whole(Solved)
            /\ \E lost \in Lost([data |-> Solved]) : Send([data |-> Solved], {}, lost)
       ELSE ram' = [ram EXCEPT !.stuck = TRUE] /\ UNCHANGED <<dev, vol, n>>
    /\ UNCHANGED hist

(* The catch-up of a deferred X, from the parity of new data. *)
CatchUp ==
    /\ Idle /\ Writable /\ ram.new # None /\ ~ram.marked
    /\ ram' = [ram EXCEPT !.pent = [whole |-> TRUE, old |-> Zero, val |-> ram.new], !.new = None]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* A discard drops the entry of the cache; of X written it clears the bit in *)
(* RAM, marks the stripe and has the next sync zero both entries.             *)
Discard ==
    /\ Idle /\ Writable /\ ram.disc /\ (ram.w.bit => ram.g.bit)
    /\ ram' = IF ram.w.bit
              THEN [Marked(ram) EXCEPT !.disc = FALSE, !.cache = None, !.stuck = FALSE, !.zero = TRUE, !.clears = TRUE,
                                       !.w = [@ EXCEPT !.bit = FALSE, !.dirty = TRUE]]
              ELSE [ram EXCEPT !.disc = FALSE, !.cache = None]
    /\ hist' = Stored(hist, Zero)
    /\ UNCHANGED <<dev, vol, n>>

-----------------------------------------------------------------------------
(* The sync, src/sync.c: flush; the first copy of the bitmap of written       *)
(* chunks; flush; the flushes from above completed; the trailing copy of the *)
(* CRC, the zeroed entries, the second copy of that bitmap and the first of  *)
(* the log cleared; flush; the second copy of the log.                       *)
Drained == ram.cache = None /\ ~ram.disc /\ ram.pent = None /\ (ram.marked => ram.stuck)
Clearable == ram.g.bit /\ ~ram.marked /\ ram.pent = None /\ ram.new = None /\ ram.cache = None
             /\ ~(ram.disc /\ ram.w.bit)
SyncDue == ram.since \/ ram.zero \/ ram.w.dirty \/ ram.g.dirty \/ Clearable \/ vol # NoVol

Failed(h) == IF ram.serving THEN Completed(h, FALSE) ELSE h

SyncStart ==
    /\ Idle /\ Writable /\ vol["G1"] = None /\ vol["G2"] = None
    /\ SyncDue \/ hist.flush # None
    /\ ram' = [ram EXCEPT !.pc = "flush1", !.serving = hist.flush # None /\ Drained]
    /\ UNCHANGED <<dev, vol, n, hist>>

SyncFlush1 ==
    /\ ram.pc = "flush1"
    /\ \/ /\ Flushed
          /\ ram' = [ram EXCEPT !.pc = "bits", !.psince = FALSE]
          /\ UNCHANGED hist
       \/ /\ FlushFails(Failed(hist))
          /\ ram' = [ram EXCEPT !.pc = "idle", !.serving = FALSE]

SyncBits ==
    /\ ram.pc = "bits"
    /\ IF ram.w.dirty
       THEN LET first == W(ram.w.first)
                ws == [x \in {first} |-> Block(ram.w.gen + 1, ram.w.bit)] IN
            /\ \E lost \in Lost(ws) : Send(ws, {}, lost)
            /\ ram' = [ram EXCEPT !.pc = "flush2", !.w.gen = @ + 1]
       ELSE ram' = [ram EXCEPT !.pc = "ack"] /\ UNCHANGED <<dev, vol, n>>
    /\ UNCHANGED hist

SyncFlush2 ==
    /\ ram.pc = "flush2"
    /\ \/ /\ Flushed
          /\ ram' = [ram EXCEPT !.pc = "ack", !.sent = {"W"}, !.psince = FALSE]
          /\ UNCHANGED hist
       \/ /\ FlushFails(Failed(hist))
          /\ ram' = [ram EXCEPT !.pc = "idle", !.serving = FALSE]

SyncAck ==
    /\ ram.pc = "ack"
    /\ hist' = IF ram.serving THEN Completed(hist, TRUE) ELSE hist
    /\ ram' = [ram EXCEPT !.pc = "rest", !.serving = FALSE, !.clears = FALSE]
    /\ UNCHANGED <<dev, vol, n>>

SyncRest ==
    /\ ram.pc = "rest"
    /\ LET clear == Clearable \/ ram.g.dirty
           gbit == ram.g.bit /\ ~Clearable
           places == (IF ram.zero THEN {"L", "T"} ELSE IF ram.since THEN {"T"} ELSE {})
                     \cup (IF "W" \in ram.sent THEN {W(Other(ram.w.first))} ELSE {})
                     \cup (IF clear THEN {G(ram.g.first)} ELSE {})
           ws == [x \in places |-> CASE x \in {"L", "T"} -> IF ram.zero THEN Empty ELSE ram.l
                                     [] x \in {"W1", "W2"} -> Block(ram.w.gen, ram.w.bit)
                                     [] OTHER -> Block(ram.g.gen + 1, gbit)] IN
       /\ \E lost \in Lost(ws) : Send(ws, {}, lost)
       /\ ram' = [ram EXCEPT
            !.pc = IF places = {} THEN "idle" ELSE "flush3",
            !.l = IF ram.zero THEN Empty ELSE @,
            !.t = IF ram.zero THEN Empty ELSE IF ram.since THEN ram.l ELSE @,
            !.since = FALSE, !.zero = FALSE,
            !.w = IF "W" \in ram.sent THEN Bit(@.gen, @.bit, 1, FALSE) ELSE @,
            !.g = IF clear THEN Bit(@.gen + 1, gbit, @.first, FALSE) ELSE @,
            !.sent = IF clear THEN {"G"} ELSE {}]
       /\ hist' = IF places = {} THEN SyncEnded(hist) ELSE hist

SyncFlush3 ==
    /\ ram.pc = "flush3"
    /\ \/ LET second == G(Other(ram.g.first))
              ws == IF "G" \in ram.sent THEN [x \in {second} |-> Block(ram.g.gen, ram.g.bit)] ELSE <<>> IN
          /\ \E lost \in Lost(ws) :
               /\ dev' = Landed(Places)
               /\ vol' = [x \in Places |-> IF x \in DOMAIN ws \ lost THEN ws[x] ELSE None]
               /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost)]
          /\ ram' = [ram EXCEPT !.pc = "idle", !.sent = {}, !.psince = FALSE,
                                !.g = IF "G" \in ram.sent THEN [@ EXCEPT !.first = 1] ELSE @]
          /\ hist' = SyncEnded(hist)
       \/ /\ FlushFails(SyncEnded(hist))
          /\ ram' = [ram EXCEPT !.pc = "idle", !.sent = {},
                                !.g = IF "G" \in ram.sent THEN [@ EXCEPT !.dirty = TRUE] ELSE @]

-----------------------------------------------------------------------------
(* Faults. *)
Damage ==
    /\ ram.pc # "down" /\ n.damage < MaxDamage /\ ram.w.bit /\ vol["data"] = None /\ dev["data"] # Bad
    /\ dev' = [dev EXCEPT !["data"] = Bad]
    /\ n' = [n EXCEPT !.damage = @ + 1]
    /\ UNCHANGED <<vol, ram, hist>>

Crash ==
    /\ ram.pc # "down" /\ n.crashes < MaxCrashes
    /\ \E S \in SUBSET {x \in Places : vol[x] # None} : dev' = Landed(S)
    /\ vol' = NoVol
    /\ ram' = [Start(Empty, Empty, Bit(0, FALSE, 1, FALSE), Bit(0, FALSE, 1, FALSE), FALSE, FALSE) EXCEPT !.pc = "down"]
    /\ n' = [n EXCEPT !.crashes = @ + 1]
    /\ hist' = PowerLost(hist)

(* The choice of a copy of a block at the first resume, bitmap_blocks_choose: *)
(* of two the one of the larger generation, the leading one if they are equal, *)
(* the older to be written first; one alone as it is, the other to be written  *)
(* first; none: every bit set.                                                 *)
Chosen(c1, c2, out, ro) ==
    LET one == 1 \notin out
        two == 2 \notin out IN
    IF one /\ two
    THEN IF c2.gen > c1.gen THEN Bit(c2.gen, c2.bit, 1, ~ro)
         ELSE Bit(c1.gen, c1.bit, IF c2.gen < c1.gen /\ ~ro THEN 2 ELSE 1, c2.gen < c1.gen /\ ~ro)
    ELSE IF one THEN Bit(c1.gen, c1.bit, 2, ~ro)
    ELSE IF two THEN Bit(c2.gen, c2.bit, 1, ~ro)
    ELSE Bit(0, TRUE, 1, ~ro)

Resume ==
    /\ ram.pc = "down"
    /\ \E out \in SUBSET Unread, ro \in ReadOnly :
         /\ n.unread + Cardinality(out) <= MaxUnread
         /\ LET wout == {i \in {1, 2} : W(i) \in out}
                gout == {i \in {1, 2} : G(i) \in out}
                blocked == wout = {1, 2}
                w == Chosen(dev["W1"], dev["W2"], wout, ro \/ blocked)
                g == Chosen(dev["G1"], dev["G2"], gout, ro) IN
            ram' = Start(dev["L"], dev["T"], w, g, ro, blocked)
         /\ n' = [n EXCEPT !.unread = @ + Cardinality(out)]
    /\ UNCHANGED <<dev, vol, hist>>

-----------------------------------------------------------------------------
(* Once nothing is left to do, the state repeats: no deadlock. *)
Next ==
    \/ \E v \in Values : WriteAbove(v)
    \/ DiscardAbove \/ FlushAbove \/ ReadAbove \/ RebuildAbove
    \/ SetLog \/ LogSecond \/ Settle \/ LeadWrite \/ DataWrite \/ ParityWrite \/ Resync \/ CatchUp \/ Discard
    \/ \E kind \in {"op", "defer", "rmw"} : StartWriteBack(kind)
    \/ SyncStart \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3
    \/ Destage \/ Damage \/ Crash \/ Resume
    \/ UNCHANGED vars

-----------------------------------------------------------------------------
(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == NoSilentIn(hist)

(* Whether a read from above goes to the device now. *)
Below == ram.pc # "down" /\ ram.cache = None /\ ram.w.bit

(* X fails no read but for damage, a lost write or a copy of a bitmap that   *)
(* did not read: a copy of its CRC accepts what the device holds.            *)
Sound == n.losses = 0 /\ n.unread = 0 /\ n.damage = 0
Available == Sound /\ Below => DataPasses

(* The guarantees of the mechanisms to each other (D48), tried here at once  *)
(* before each gets a model of its own.                                      *)

(* The copies of the CRC: of the versions of X the device can still give, in *)
(* its place or by its parity, a read takes only one the contract allows. A  *)
(* copy may accept another, as the trailing one after a crash until the      *)
(* settle, but then nothing gives it.                                        *)
CopiesSound ==
    Below => /\ DataPasses => View("data") \in Allowed(hist)
             /\ ram.pent = None /\ Taken => Solved \in Allowed(hist)
(* As D48 first had it: a copy accepts only what the contract allows. *)
CopiesAllowed == Below => {ram.l, ram.t} \ {Empty} \subseteq hist.can

(* The bitmap of written chunks: a clear bit only where zeros are allowed. *)
WrittenSound == ram.pc # "down" /\ ram.cache = None /\ ~ram.w.bit => Zero \in Allowed(hist)

(* The log: a stripe with its bit clear has the parity of its data. *)
LogSound ==
    ram.pc # "down" /\ ~ram.g.bit /\ ram.pent = None /\ View("data") # Bad =>
        View("par") = IF ram.w.bit THEN View("data") ELSE Zero
=============================================================================
