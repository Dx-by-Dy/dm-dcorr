-------------------------------- MODULE Sync --------------------------------
(***************************************************************************)
(* The model of the sync (D48): the order in which the writes of every     *)
(* mechanism become durable, as src/sync.c and the worker of               *)
(* src/writeback.c run it today, over one stripe of data members and a     *)
(* parity. The slice has one chunk, so what one member does to another is  *)
(* here: a pass of the worker for a flush from above, with syncs of        *)
(* barriers and of crowded areas amid it, the parity of the stripe written *)
(* after its data, and a stripe operation that reads the other members     *)
(* between two syncs.                                                      *)
(*                                                                         *)
(* The neighbours are their guarantees:                                    *)
(* - the bitmaps: a bit is on the device once its first copy is, the bit   *)
(*   of a stripe before the first write to it (W, G);                      *)
(* - the copies: the leading one before the data, the trailing one after   *)
(*   a flush has made the data durable, a settle before a write back (L, T);*)
(* - the parity: a delta on an old parity that its CRC accepts, or whole   *)
(*   from members that pass theirs; the parity is the members it encodes.  *)
(* No parity is deferred, and the tombstone counts as zeros.               *)
(*                                                                         *)
(* A write without FUA completes into the volatile cache of the device,    *)
(* vol; a flush makes all of them durable, the device any of them when it  *)
(* likes, and a crash keeps any of them. A write back is one step, the     *)
(* leading copy with FUA and then the data: a crash that keeps the first   *)
(* alone is a crash between the two.                                       *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Chunks,         \* the data members of the stripe
    Values,         \* what a write from above may write: model values
    Old,            \* the value of the members written and settled at the start
    Written,        \* those members
    Failing,        \* the requests that may fail: of "data", "flush", and "last", the last flush of a sync
    Dropping,       \* what a flush that fails may drop from the cache of the device, one: of "data", "par", "T"
    Losing,         \* the writes the device may lose: of "data", "par"
    Discards,       \* whether discards come from above
    Flushes,        \* whether flushes do
    Rewrites,       \* whether a write comes over an entry that failed before its pass has completed the flush
    MaxWrites, MaxCrashes, MaxFailures, MaxLosses,
    None, Empty, Garbage    \* model values: nothing, a CRC no data has, a member a wrong parity encodes

INSTANCE Contract

Zero == 0

VARIABLES
    dev,    \* what is durable: of each member its data, the CRC in L and T as the value it accepts and its bit W;
            \* the parity, as the value of each member it encodes; the bit G of the stripe in the log
    vol,    \* what the volatile cache of the device holds over it, or None
    ram,    \* what the driver holds, see Start
    n,      \* how often each fault came
    hist    \* the history of the contract, of each member

vars == <<dev, vol, ram, n, hist>>

All(x) == [c \in Chunks |-> x]
NoVol == [data |-> All(None), L |-> All(None), T |-> All(None), W |-> All(None), par |-> None, G |-> None]
Data(c) == IF vol.data[c] # None THEN vol.data[c] ELSE dev.data[c]
Par == IF vol.par # None THEN vol.par ELSE dev.par

(* pc: what the sync is at; "down" after a crash. bit: the members whose bit *)
(* is set, dirty: their block is to be written. log: the bit of the stripe,  *)
(* relog: its block is to be written. marked, stuck: the stripe waits for    *)
(* its resync, or cannot be recomputed. cache: the data to write back.       *)
(* since: the members written back since the last flush, unsure: of them     *)
(* those whose write back failed. zero: those whose entries a sync has to    *)
(* zero; clears: a clear is not durable yet. pent: the parity entry, see     *)
(* Delta. parity: what the last write of the parity wrote, or None, psince:  *)
(* since the last flush. flushed: the device has flushed since the table was *)
(* created. taken: the pass of the worker has a flush from above, due: the   *)
(* members it has still to write back, failed: those that failed; broken: a  *)
(* sync amid it failed, so that it ends with what is left undone.            *)
(* serving: the sync completes that flush.                                   *)
Start(L, T, bit, log) ==
    [pc |-> "idle", L |-> L, T |-> T, bit |-> bit, dirty |-> FALSE, log |-> log, relog |-> FALSE, marked |-> log,
     stuck |-> FALSE, cache |-> All(None), since |-> {}, unsure |-> {}, zero |-> {}, clears |-> FALSE,
     pent |-> None, parity |-> None, psince |-> FALSE, flushed |-> FALSE, taken |-> FALSE, broken |-> FALSE, due |-> {},
     failed |-> {}, serving |-> FALSE]

Init ==
    LET value == [c \in Chunks |-> IF c \in Written THEN Old ELSE Zero]
        crc == [c \in Chunks |-> IF c \in Written THEN Old ELSE Empty] IN
    /\ dev = [data |-> value, L |-> crc, T |-> crc, W |-> [c \in Chunks |-> c \in Written], par |-> value, G |-> FALSE]
    /\ vol = NoVol
    /\ ram = Start(crc, crc, Written, FALSE)
    /\ n = [writes |-> 0, crashes |-> 0, failures |-> 0, losses |-> 0]
    /\ hist = [c \in Chunks |-> NewHistory(value[c])]

-----------------------------------------------------------------------------
Up == ram.pc # "down"
Idle == ram.pc = "idle"
Known == ram.log /\ ~ram.relog

(* How a write ends: "ok"; "lost", which the driver takes for ok; "fails". *)
Ends(x) == {"ok"} \cup (IF x \in Losing /\ n.losses < MaxLosses THEN {"lost"} ELSE {})
                  \cup (IF x \in Failing /\ n.failures < MaxFailures THEN {"fails"} ELSE {})
Count(end) == CASE end = "ok" -> n
                [] end = "lost" -> [n EXCEPT !.losses = @ + 1]
                [] end = "fails" -> [n EXCEPT !.failures = @ + 1]

Over(new, old) == [c \in Chunks |-> IF new[c] # None THEN new[c] ELSE old[c]]
FlushOk ==
    /\ dev' = [data |-> Over(vol.data, dev.data), L |-> Over(vol.L, dev.L), T |-> Over(vol.T, dev.T),
               W |-> Over(vol.W, dev.W), par |-> Par, G |-> IF vol.G # None THEN vol.G ELSE dev.G]
    /\ vol' = NoVol
    /\ UNCHANGED n

(* The device writes some of its cache to the medium unasked, so that a     *)
(* write over one not flushed may leave the first, the second or neither.   *)
Destage ==
    /\ \/ \E c \in Chunks, x \in {"data", "L", "T"} :
            vol[x][c] # None /\ dev' = [dev EXCEPT ![x][c] = vol[x][c]] /\ vol' = [vol EXCEPT ![x][c] = None]
       \/ vol.W # All(None) /\ dev' = [dev EXCEPT !.W = vol.W] /\ vol' = [vol EXCEPT !.W = All(None)]
       \/ \E x \in {"par", "G"} :
            vol[x] # None /\ dev' = [dev EXCEPT ![x] = vol[x]] /\ vol' = [vol EXCEPT ![x] = None]
    /\ UNCHANGED <<ram, n, hist>>

(* What a read gave before a write of c the device lost or dropped. *)
Before(c, value) == IF c \in Written \/ dev.W[c] THEN value ELSE Zero

(* A flush that fails may drop one write from the cache of the device, and  *)
(* the next flush then succeeds without it. h: the history to go on from.   *)
FlushFails(which, h) ==
    /\ which \in Failing /\ n.failures < MaxFailures
    /\ n' = [n EXCEPT !.failures = @ + 1]
    /\ UNCHANGED dev
    /\ \/ vol' = vol /\ hist' = h
       \/ "par" \in Dropping /\ vol.par # None /\ vol' = [vol EXCEPT !.par = None] /\ hist' = h
       \/ "T" \in Dropping /\ \E c \in Chunks : vol.T[c] # None /\ vol' = [vol EXCEPT !.T[c] = None] /\ hist' = h
       \/ "data" \in Dropping /\ \E c \in Chunks :
            /\ vol.data[c] # None
            /\ vol' = [vol EXCEPT !.data[c] = None]
            /\ hist' = [h EXCEPT ![c] = WriteLost(@, Before(c, dev.data[c]))]

-----------------------------------------------------------------------------
(* Data read passes if either copy of its CRC accepts it, also that of a    *)
(* member written back since the last flush (cache_member_mismatches).       *)
Passes(c) == Data(c) \in {ram.L[c], ram.T[c]} \ {Empty}
Fresh(c) == c \in ram.since \ ram.unsure

(* The rebuild of c from the parity, the other members known: the parity    *)
(* has to encode them as they read, a discarded one as zeros or as its data *)
(* below (D44); the value as the rule of the stripe takes it (D42, point 4). *)
Others(c) ==
    \A d \in Chunks \ {c} : IF d \in ram.bit THEN Passes(d) /\ Par[d] = Data(d) ELSE Par[d] \in {Zero, Data(d)}
Takes(v, c) ==
    IF ram.marked THEN v = ram.L[c] /\ v # Empty /\ (Fresh(c) \/ v = ram.T[c]) ELSE v \in {ram.L[c], ram.T[c]} \ {Empty}
Rebuilds(c) == Others(c) /\ Par[c] # Garbage /\ Takes(Par[c], c)

(* A member as a stripe operation takes it. *)
Member(c) ==
    IF c \notin ram.bit THEN Zero ELSE IF Passes(c) THEN Data(c) ELSE IF Rebuilds(c) THEN Par[c] ELSE None

-----------------------------------------------------------------------------
(* From above. An entry the pass has picked takes no write until it is      *)
(* written back. One over an entry that failed makes it dirty, no longer    *)
(* failed (cache_mark_dirty).                                               *)
WriteAbove(c, v) ==
    /\ Up /\ c \notin ram.due /\ n.writes < MaxWrites
    /\ Rewrites \/ ~ram.taken \/ c \notin ram.failed
    /\ ram' = [ram EXCEPT !.cache[c] = v, !.failed = @ \ {c}]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = [hist EXCEPT ![c] = Stored(@, v)]
    /\ UNCHANGED <<dev, vol>>

NoFlush == \A c \in Chunks : hist[c].flush = None
FlushAbove ==
    /\ Flushes /\ Up /\ NoFlush
    /\ hist' = [c \in Chunks |-> FlushSubmitted(hist[c])]
    /\ UNCHANGED <<dev, vol, ram, n>>

ReadAbove(c) ==
    /\ Up
    /\ \E v \in Values \cup {Zero, Old} :
         /\ IF ram.cache[c] # None THEN v = ram.cache[c]
            ELSE IF c \notin ram.bit THEN v = Zero ELSE Passes(c) /\ v = Data(c)
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
    /\ UNCHANGED <<dev, vol, ram, n>>

RebuildAbove(c) ==
    /\ Idle /\ ram.pent = None /\ ram.cache[c] = None /\ c \in ram.bit /\ ~Passes(c) /\ Rebuilds(c)
    /\ hist' = [hist EXCEPT ![c] = Returned(@, Par[c])]
    /\ vol' = [vol EXCEPT !.data[c] = Par[c]]
    /\ UNCHANGED <<dev, ram, n>>

-----------------------------------------------------------------------------
(* The worker. A pass for a flush from above takes it with all that is      *)
(* dirty then, the entries that failed before among them.                   *)
Dirty == {c \in Chunks : ram.cache[c] # None}
TakeFlush ==
    /\ Idle /\ ~ram.taken /\ ~NoFlush
    /\ ram' = [ram EXCEPT !.taken = TRUE, !.broken = FALSE, !.due = Dirty, !.failed = {}]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* The bit of the stripe, before the first write to it. *)
SetLog ==
    /\ Idle /\ ~Known /\ (Dirty # {} \/ (Discards /\ n.writes < MaxWrites))
    /\ dev' = [dev EXCEPT !.G = TRUE]
    /\ vol' = [vol EXCEPT !.G = None]
    /\ ram' = [ram EXCEPT !.log = TRUE, !.relog = FALSE]
    /\ UNCHANGED <<n, hist>>

(* The first settle of a table flushes before it; a settle itself, FUA. *)
FlushFirst ==
    /\ Idle /\ ~ram.flushed /\ ram.bit # {}
    /\ FlushOk
    /\ ram' = [ram EXCEPT !.flushed = TRUE]
    /\ UNCHANGED hist
SettleDue(c) == c \in ram.bit \ ram.since /\ ram.L[c] # ram.T[c] /\ ram.L[c] # Empty /\ Data(c) = ram.L[c]
Settle(c) ==
    /\ Idle /\ ram.flushed /\ SettleDue(c)
    /\ dev' = [dev EXCEPT !.T[c] = ram.L[c]]
    /\ vol' = [vol EXCEPT !.T[c] = None]
    /\ ram' = [ram EXCEPT !.T[c] = ram.L[c]]
    /\ UNCHANGED <<n, hist>>

(* The parity entry: whole, the parity of the members in new; or the deltas *)
(* of the members in of, each from old to new.                              *)
Entry(whole, of, old, new) == [whole |-> whole, of |-> of, old |-> old, new |-> new]
Delta(p, c, old, new) ==
    IF p = None THEN Entry(FALSE, {c}, [All(None) EXCEPT ![c] = old], [All(None) EXCEPT ![c] = new])
    ELSE IF c \notin p.of THEN [p EXCEPT !.of = @ \cup {c}, !.old[c] = old, !.new[c] = new]
    ELSE [p EXCEPT !.new[c] = IF @ = old THEN new ELSE Garbage]
Marks(r) == [r EXCEPT !.marked = TRUE, !.pent = None]

(* A write back waits for a sync, the barrier, if its chunk was written     *)
(* back since the last flush, or its bit is clear while a clear is not      *)
(* durable; and for the settle.                                             *)
Ready(c) ==
    /\ c \notin ram.since /\ (c \in ram.bit \/ ~ram.clears) /\ ~SettleDue(c)
    /\ c \in ram.bit => ram.flushed

(* By a stripe operation in a stripe marked, which reads the others, or     *)
(* without parity in one stuck or left stale; else by read-modify-write,    *)
(* its old data verified, or its stripe marked instead.                     *)
WriteBack(c) ==
    /\ Idle /\ ram.cache[c] # None /\ c \notin ram.failed /\ Known /\ Ready(c)
    /\ LET v == ram.cache[c]
           old == IF c \in ram.bit THEN Data(c) ELSE Zero
           whole == [d \in Chunks |-> IF d = c THEN v ELSE Member(d)]
           stale == ram.marked /\ (ram.stuck \/ \E d \in Chunks : whole[d] = None)
           pent == IF ~ram.marked THEN Delta(ram.pent, c, old, v) ELSE IF stale THEN None
                   ELSE Entry(TRUE, Chunks, All(None), whole) IN
       IF ~ram.marked /\ c \in ram.bit /\ ~Passes(c)
       THEN ram' = Marks(ram) /\ UNCHANGED <<dev, vol, n, hist>>
       ELSE \E end \in Ends("data") :
              /\ dev' = [dev EXCEPT !.L[c] = v]
              /\ \/ end # "lost" /\ vol' = [vol EXCEPT !.L[c] = None, !.data[c] = v]
                 \/ end # "ok" /\ vol' = [vol EXCEPT !.L[c] = None]
              /\ ram' = IF end = "fails"
                        THEN [Marks(ram) EXCEPT !.L[c] = v, !.since = @ \cup {c}, !.unsure = @ \cup {c},
                                                !.due = @ \ {c}, !.failed = @ \cup {c}]
                        ELSE [ram EXCEPT !.L[c] = v, !.since = @ \cup {c}, !.due = @ \ {c}, !.cache[c] = None,
                                         !.bit = @ \cup {c}, !.dirty = @ \/ c \notin ram.bit, !.pent = pent,
                                         !.marked = stale, !.stuck = FALSE]
              /\ hist' = IF end = "lost" THEN [hist EXCEPT ![c] = WriteLost(@, old)] ELSE hist
              /\ n' = Count(end)

(* The parity entry written back, with a barrier of its own; a delta on the *)
(* old parity, if its CRC accepts it.                                       *)
ParityWrite ==
    /\ Idle /\ ram.pent # None /\ ~ram.psince
    /\ IF ~ram.pent.whole /\ ram.parity # None /\ Par # ram.parity
       THEN ram' = Marks(ram) /\ UNCHANGED <<vol, n>>
       ELSE LET new == [c \in Chunks |-> IF c \notin ram.pent.of THEN Par[c]
                                         ELSE IF ram.pent.whole \/ Par[c] = ram.pent.old[c] THEN ram.pent.new[c]
                                         ELSE Garbage] IN
            \E end \in Ends("par") :
              /\ vol' = IF end = "lost" THEN vol ELSE [vol EXCEPT !.par = new]
              /\ ram' = [ram EXCEPT !.pent = None, !.parity = new, !.psince = TRUE]
              /\ n' = Count(end)
    /\ UNCHANGED <<dev, hist>>

(* The resync of the stripe marked: every member read and verified, or      *)
(* rebuilt and written in place, or the stripe is stuck.                    *)
Resync ==
    /\ Idle /\ ram.marked /\ ~ram.stuck
    /\ LET whole == [c \in Chunks |-> Member(c)] IN
       IF \E c \in Chunks : whole[c] = None
       THEN ram' = [ram EXCEPT !.stuck = TRUE] /\ UNCHANGED vol
       ELSE /\ ram' = [ram EXCEPT !.marked = FALSE, !.pent = Entry(TRUE, Chunks, All(None), whole)]
            /\ vol' = [vol EXCEPT !.data = [c \in Chunks |-> IF c \in ram.bit /\ ~Passes(c) THEN whole[c] ELSE @[c]]]
    /\ UNCHANGED <<dev, n, hist>>

(* A discard, before a pass takes its flush: after the log, the     *)
(* entry of the cache dropped, the bit clear, the stripe marked, the        *)
(* entries left for the next sync.                                          *)
Discard(c) ==
    /\ Discards /\ Idle /\ ~ram.taken /\ n.writes < MaxWrites /\ (c \in ram.bit => Known)
    /\ ram' = IF c \in ram.bit
              THEN [Marks(ram) EXCEPT !.cache[c] = None, !.failed = @ \ {c}, !.bit = @ \ {c}, !.dirty = TRUE,
                                      !.zero = @ \cup {c}, !.clears = TRUE, !.stuck = FALSE]
              ELSE [ram EXCEPT !.cache[c] = None, !.failed = @ \ {c}]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = [hist EXCEPT ![c] = Stored(@, Zero)]
    /\ UNCHANGED <<dev, vol>>

-----------------------------------------------------------------------------
(* The sync, cache_sync: of a barrier or of crowded areas at any point of a *)
(* pass, or the last one of a pass, after its parity and its resync, which  *)
(* completes the flush from above.                                          *)
Answer(ok) == IF ram.serving THEN [c \in Chunks |-> Completed(hist[c], ok)] ELSE hist
Clearable == ram.log /\ ~ram.marked /\ ram.pent = None /\ Dirty = {}
SyncDue == ram.since # {} \/ ram.zero # {} \/ ram.dirty \/ ram.psince \/ ram.relog \/ Clearable \/ vol # NoVol

SyncStart ==
    /\ Idle
    /\ LET serving == ram.taken /\ ram.due = {} /\ (ram.broken \/ (ram.pent = None /\ (ram.marked => ram.stuck))) IN
       /\ serving \/ SyncDue
       /\ ram' = [ram EXCEPT !.pc = "flush1", !.serving = serving]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* A sync that fails amid a pass ends its write backs: the entries left are *)
(* given up, and the flush from above fails for them.                       *)
GivesUp == ram' = [ram EXCEPT !.pc = "idle", !.serving = FALSE, !.taken = @ /\ ~ram.serving, !.broken = TRUE,
                              !.failed = @ \cup ram.due, !.due = {}]

SyncFlush1 ==
    /\ ram.pc = "flush1"
    /\ \/ FlushOk /\ ram' = [ram EXCEPT !.pc = "bits", !.flushed = TRUE] /\ UNCHANGED hist
       \/ FlushFails("flush", Answer(FALSE)) /\ GivesUp

SyncBits ==
    /\ ram.pc = "bits"
    /\ IF ram.dirty
       THEN /\ vol' = [vol EXCEPT !.W = [c \in Chunks |-> c \in ram.bit]]
            /\ ram' = [ram EXCEPT !.pc = "flush2"]
       ELSE ram' = [ram EXCEPT !.pc = "ack"] /\ UNCHANGED vol
    /\ UNCHANGED <<dev, n, hist>>

SyncFlush2 ==
    /\ ram.pc = "flush2"
    /\ \/ FlushOk /\ ram' = [ram EXCEPT !.pc = "ack", !.dirty = FALSE] /\ UNCHANGED hist
       \/ FlushFails("flush", Answer(FALSE)) /\ GivesUp

SyncAck ==
    /\ ram.pc = "ack"
    /\ hist' = Answer(ram.failed = {})
    /\ ram' = [ram EXCEPT !.pc = "rest", !.taken = @ /\ ~ram.serving, !.serving = FALSE, !.clears = FALSE]
    /\ UNCHANGED <<dev, vol, n>>

(* The trailing copies of the members written back, the entries of those    *)
(* discarded, and the clear of the log, in one batch.                       *)
SyncRest ==
    /\ ram.pc = "rest"
    /\ LET trails == {c \in ram.since : Fresh(c)} \ ram.zero
           T == [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE IF c \in trails THEN ram.L[c] ELSE ram.T[c]]
           L == [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE ram.L[c]]
           clear == Clearable \/ ram.relog
           sent == trails # {} \/ ram.zero # {} \/ clear IN
       /\ vol' = [vol EXCEPT !.T = [c \in Chunks |-> IF c \in trails \cup ram.zero THEN T[c] ELSE @[c]],
                             !.L = [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE @[c]],
                             !.G = IF clear THEN ram.log /\ ~Clearable ELSE @]
       /\ ram' = [ram EXCEPT !.pc = IF sent THEN "flush3" ELSE "idle", !.L = L, !.T = T, !.since = {}, !.unsure = {},
                             !.zero = {}, !.psince = FALSE, !.relog = clear, !.log = @ /\ ~Clearable]
       /\ hist' = IF sent THEN hist ELSE [c \in Chunks |-> SyncEnded(hist[c])]
    /\ UNCHANGED <<dev, n>>

SyncFlush3 ==
    /\ ram.pc = "flush3"
    /\ LET ended == [c \in Chunks |-> SyncEnded(hist[c])] IN
       \/ FlushOk /\ ram' = [ram EXCEPT !.pc = "idle", !.relog = FALSE] /\ hist' = ended
       \/ FlushFails("last", ended) /\ ram' = [ram EXCEPT !.pc = "idle"]

-----------------------------------------------------------------------------
(* Faults. *)
Some(old, new, kept) == [c \in Chunks |-> IF c \in kept /\ new[c] # None THEN new[c] ELSE old[c]]
In(x) == {c \in Chunks : vol[x][c] # None}
Crash ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ \E d \in SUBSET In("data"), l \in SUBSET In("L"), t \in SUBSET In("T"), w, p, g \in BOOLEAN :
         dev' = [data |-> Some(dev.data, vol.data, d), L |-> Some(dev.L, vol.L, l), T |-> Some(dev.T, vol.T, t),
                 W |-> IF w THEN Over(vol.W, dev.W) ELSE dev.W, par |-> IF p THEN Par ELSE dev.par,
                 G |-> IF g /\ vol.G # None THEN vol.G ELSE dev.G]
    /\ vol' = NoVol
    /\ ram' = [Start(All(Empty), All(Empty), {}, FALSE) EXCEPT !.pc = "down"]
    /\ n' = [n EXCEPT !.crashes = @ + 1]
    /\ hist' = [c \in Chunks |-> PowerLost(hist[c])]

Resume ==
    /\ ram.pc = "down"
    /\ ram' = Start(dev.L, dev.T, {c \in Chunks : dev.W[c]}, dev.G)
    /\ UNCHANGED <<dev, vol, n, hist>>

-----------------------------------------------------------------------------
(* Once nothing is left to do, the state repeats: no deadlock. *)
Next ==
    \/ \E c \in Chunks : \/ \E v \in Values : WriteAbove(c, v)
                         \/ ReadAbove(c) \/ RebuildAbove(c) \/ Settle(c) \/ WriteBack(c) \/ Discard(c)
    \/ FlushAbove \/ TakeFlush \/ SetLog \/ FlushFirst \/ ParityWrite \/ Resync
    \/ SyncStart \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3
    \/ Destage \/ Crash \/ Resume
    \/ UNCHANGED vars

-----------------------------------------------------------------------------
(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == \A c \in Chunks : NoSilentIn(hist[c])

(* The order the sync promises the others, on what is durable, so whatever  *)
(* a crash leaves:                                                          *)
(* - the flush from above: what is durable is never older than what it      *)
(*   covered;                                                               *)
(* - the copies: under a bit set one of them accepts the data below, and    *)
(*   both do where they are equal; so entries are zeroed under a clear bit; *)
(* - the log: a stripe whose bit is clear has the parity of its data.       *)
Durable(c) == IF dev.W[c] THEN dev.data[c] ELSE Zero
FlushKept == \A c \in Chunks : Durable(c) \in hist[c].can
TrailAfterData == \A c \in Chunks : dev.W[c] /\ dev.L[c] = dev.T[c] => dev.data[c] = dev.T[c]
CrcKept == \A c \in Chunks : dev.W[c] => dev.data[c] \in {dev.L[c], dev.T[c]}
ClearAfterParity == ~dev.G => \A c \in Chunks : dev.par[c] = Durable(c)

(* A read of a member fails for good only if its stripe is beyond repair:   *)
(* it passes, or is rebuilt once the parity entry is written back.          *)
Below(c) == Up /\ ram.cache[c] = None /\ c \in ram.bit
Given == Idle /\ ram.pent = None => \A c \in Chunks : Below(c) => Passes(c) \/ Rebuilds(c)

(* The same of a member whose last value a flush from above acknowledged.   *)
AckedGiven ==
    Idle /\ ram.pent = None => \A c \in Chunks : Below(c) /\ Cardinality(hist[c].can) = 1 => Passes(c) \/ Rebuilds(c)
=============================================================================
