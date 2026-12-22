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
(* the choice of the crash. A flush that fails may drop one of them. A     *)
(* restart of the host with the device powered keeps the cache of the      *)
(* device, and of the writes under way any may not have been sent.         *)
(* A write the device loses is said done and stays in its cache for reads, *)
(* a read back after a flush too, but never reaches the medium: the cache  *)
(* may let it go at any time, a crash does, a restart of the host does not *)
(* (n.cached). A drive that answers a read just flushed from its cache     *)
(* does so (RESEARCH.md, a read back after a flush, 2026-12-21).           *)
(* A flush may lie: say it succeeded and make nothing durable, its writes  *)
(* left in the cache, to land when the device likes or at the next good    *)
(* flush, or be dropped by a crash; one fault of its whole batch (the      *)
(* outside review of question 8, 2026-12-22). A write with FUA is honest.  *)
(* A write the device lost may land on another place when its cache lets   *)
(* it go, a misdirected write (the threat model): what it is there, Moved   *)
(* tells; a crash before drops it. One fault, the lost write it is, but     *)
(* damage too where it lands on the data or the parity (2026-12-22).        *)
(* A copy of the entries has a generation (D59), raised by each write of   *)
(* it; the block of the bitmap of written chunks carries the table of them, *)
(* published by its rule in every sync that wrote entries; a resume takes a  *)
(* copy below the table, or not its own, for stale: it accepts nothing.     *)
(* The generation is in every sector of a block of entries: a crash may     *)
(* tear a write of a copy at the border of a sector (the threat model), so   *)
(* the sector of X and the others, the header among them, land apart, and   *)
(* the sector of X is judged by its own (TornEntries, 2026-12-22).          *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Values,         \* what a write from above may write: model values
    Seed,           \* X at the start: Zero, never written, or a value, written and settled
    DeferMax,       \* D, 0 or 1
    Copies,         \* the copies of the block of the bitmap of written chunks in each of its two groups, 2 or 3
    Losses,         \* the places whose writes the device may lose: of "data", "L", "T", "W" (any copy of the bitmap of
                    \* written chunks), "G1", "G2"
    Failing,        \* the flushes that may fail: of "sync", those of a sync, and "open", those of a resume
    Lies,           \* the flushes that may lie, succeed with nothing made durable: of "flush1" to "flush3", those
                    \* of a sync, "open", the one of a resume before it reads, and "fix", the one after its writes
    Dropping,       \* the places one of whose writes a flush that fails may drop from the cache of the device
    Misdirect,      \* the places a write the device lost may land on instead, of "data", "par", "L", "T", "W", "G1", "G2"
    Placed,         \* whether a block of the bitmap of written chunks tells its place among the six in its header
    TornEntries,    \* whether a crash may tear a write of a copy of the entries by sectors
    Unread,         \* the copies that may not read at a resume: of "W", "G1", "G2"
    ReadOnly,       \* whether a table may be read only, D53: a set of BOOLEAN
    Flushes,        \* whether flushes come from above
    ReadsInSync,    \* whether reads come from above during a sync too, not only beside an idle worker
    MaxWrites, MaxCrashes, MaxRestarts, MaxLosses, MaxUnread, MaxDamage, MaxFailures, MaxLies,
    None, Empty, Bad, Garbage,  \* model values: nothing, a CRC no data has, damaged data, a wrong parity,
    Foreign                     \* and the entry of another chunk, which accepts no value of X

INSTANCE Contract

Zero == 0
(* The copies of the block of the bitmap of written chunks: two groups of   *)
(* Copies places, a generation in the one its parity tells (the rule of     *)
(* publication of the outside review of 2026-12-22).                        *)
WName == <<"W1", "W2", "W3", "W4", "W5", "W6">>
W(i) == WName[i]
Slots == 1..(2 * Copies)
WPlaces == {W(i) : i \in Slots}
Group(gen) == {W(i) : i \in IF gen % 2 = 1 THEN 1..Copies ELSE (Copies + 1)..(2 * Copies)}
Places == {"data", "par", "L", "T", "G1", "G2"} \cup WPlaces
(* A set of places of a configuration, "W" for every copy of that bitmap. *)
Expand(S) == (S \ {"W"}) \cup (IF "W" \in S THEN WPlaces ELSE {})

VARIABLES
    dev,    \* what each place holds durably: the data of X, its value in the parity, the CRC in the leading
            \* and the trailing copy as the value it accepts, and the copies of the block of each bitmap
    vol,    \* what the volatile cache of the device holds for each place, or None
    ram,    \* what the driver holds, see Start
    n,      \* how often each fault came; cached: of each place, a write the device lost that its cache still
            \* gives a read, or None
    hist    \* the history of the contract

vars == <<dev, vol, ram, n, hist>>

Block(gen, bit) == [gen |-> gen, bit |-> bit, lg |-> 0, tg |-> 0]
(* D59: a block of the bitmap of written chunks carries the table of the  *)
(* generations of the blocks of entries, published with it.                *)
TBlock(gen, bit, lg, tg) == [gen |-> gen, bit |-> bit, lg |-> lg, tg |-> tg]
(* A block of entries on the device: the CRC of X and the generation in its *)
(* sector, g, and the generation in the other sectors of the block, h, the   *)
(* header among them; a whole write gives both the same.                    *)
E(v, g) == [v |-> v, g |-> g, h |-> g]
(* A write of a copy torn at the border of the sector of X: the sector of X  *)
(* of one version, the others of the other.                                  *)
Torn(old, new) == {[v |-> new.v, g |-> new.g, h |-> old.h], [v |-> old.v, g |-> old.g, h |-> new.h]}
(* The largest generation a copy shows in any of its sectors, and the least. *)
Top(e) == IF e.g > e.h THEN e.g ELSE e.h
Low(e) == IF e.g < e.h THEN e.g ELSE e.h
(* The two marks of a cancel (D58), empty blocks of two kinds. *)
TMark == [gen |-> 0, bit |-> FALSE, lg |-> 0, tg |-> 0, mark |-> "T"]
EndMark == [gen |-> 0, bit |-> FALSE, lg |-> 0, tg |-> 0, mark |-> "End"]
Valid(b) == b \notin {Bad, TMark, EndMark}
G(i) == IF i = 1 THEN "G1" ELSE "G2"
Other(i) == 3 - i
(* What a read of a place gives: a write the device lost while its cache   *)
(* holds it, else what the cache holds, else the medium.                    *)
View(x) == IF n.cached[x] # None THEN n.cached[x] ELSE IF vol[x] # None THEN vol[x] ELSE dev[x]
NoVol == [x \in Places |-> None]

(* RAM after a resume that found this on the device. pc: what the worker is *)
(* at; "down" after a crash, "off" after a restart of the host. l, t: the    *)
(* copies of the CRC. w, g: the bit of X and of its stripe, with the         *)
(* generation of the block, the copy to write first and whether it is to be  *)
(* written. marked: the stripe waits for its resync, by the log also in a    *)
(* table read only (D53); stuck: it could not be recomputed. cache: the     *)
(* data of X to write back. disc: a discard waits.                           *)
(* since: written back since the last flush. zero: its entries wait to be    *)
(* zeroed. clears: a clear of the bitmap is not durable yet. pent: the       *)
(* parity entry, a change of X or its whole value.                           *)
(* psince: the parity written back since the last flush. new: the parity of  *)
(* new data. job: the write back under way. second: the copy of the log in   *)
(* flight with FUA. kept, pkept: the data and the parity written back since *)
(* the last good flush, the kept entries, or None; redo: a flush was refused *)
(* since, so the next sync writes them again first (D56).                    *)
(* wgood: the generation of the block of the bitmap of written chunks last  *)
(* published whole; wtop: the largest one the device may hold; wout: its    *)
(* copies that did not read at the resume.                                  *)
(* wrote: the table is read only, and wrote. shut: the                       *)
(* flushes of the resume were refused, so nothing is written until the next  *)
(* one; while the table is not up, that one of them was.                     *)
Start(l, t, w, g, ro, blocked) ==
    [pc |-> "idle", l |-> l, t |-> t, w |-> w, g |-> g, marked |-> g.bit, stuck |-> FALSE,
     cache |-> None, disc |-> FALSE, since |-> FALSE, zero |-> FALSE, clears |-> FALSE, pent |-> None, psince |-> FALSE,
     new |-> None, job |-> None, serving |-> FALSE, sent |-> {}, ro |-> ro, blocked |-> blocked,
     second |-> {}, wrote |-> FALSE, shut |-> FALSE, kept |-> None, pkept |-> None, redo |-> FALSE,
     wgood |-> w.gen, wtop |-> w.gen, wout |-> {}, wmarks |-> {}, lg |-> 0, tg |-> 0, lp |-> 0, tp |-> 0,
     edirty |-> FALSE, tbl |-> [lg |-> 0, tg |-> 0]]
Bit(gen, bit, first, dirty) == [gen |-> gen, bit |-> bit, first |-> first, dirty |-> dirty]

Init ==
    LET crc == IF Seed = Zero THEN Empty ELSE Seed
        w == Block(0, Seed # Zero)
        g == Block(0, FALSE) IN
    /\ dev = [x \in Places |-> CASE x \in {"data", "par"} -> Seed
                                 [] x \in {"L", "T"} -> E(crc, 0)
                                 [] x \in Group(0) -> w
                                 [] x \in WPlaces -> Bad
                                 [] OTHER -> g]
    /\ vol = NoVol
    /\ ram = Start(crc, crc, Bit(0, w.bit, 1, FALSE), Bit(0, FALSE, 1, FALSE), FALSE, FALSE)
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, losses |-> 0, unread |-> 0, damage |-> 0, failures |-> 0,
            lies |-> 0, acked |-> FALSE, cached |-> NoVol]
    /\ hist = NewHistory(Seed)

-----------------------------------------------------------------------------
(* Writes of the device. ws gives what is written where; fua the places     *)
(* written with FUA, durable at once. The device may lose one of them, and   *)
(* says it is done; its cache gives it to a read till it lets it go.        *)
Lost(ws) == {{}} \cup (IF n.losses < MaxLosses THEN {{x} : x \in DOMAIN ws \cap Expand(Losses)} ELSE {})
Cached(ws, lost) == [x \in Places |-> IF x \in lost THEN ws[x] ELSE IF x \in DOMAIN ws THEN None ELSE n.cached[x]]
Send(ws, fua, lost) ==
    LET kept == DOMAIN ws \ lost IN
    /\ dev' = [x \in Places |-> IF x \in kept \cap fua THEN ws[x] ELSE dev[x]]
    /\ vol' = [x \in Places |-> IF x \notin kept THEN vol[x] ELSE IF x \in fua THEN None ELSE ws[x]]
    /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost), !.cached = Cached(ws, lost)]
(* A flush of the lower device, and the end of writes with FUA in flight. *)
Landed(S) == [x \in Places |-> IF x \in S /\ vol[x] # None THEN vol[x] ELSE dev[x]]
Flushed ==
    /\ dev' = Landed(Places \ ram.second)
    /\ vol' = [x \in Places |-> IF x \in ram.second THEN vol[x] ELSE None]
    /\ UNCHANGED n
(* Whether a flush of a sync or of a resume, which, may lie, and a flush    *)
(* that succeeds or says so: lying, it leaves the device as it was.         *)
CanLie(which) == {FALSE} \cup (IF which \in Lies /\ n.lies < MaxLies THEN {TRUE} ELSE {})
Lied(lie) == IF lie THEN 1 ELSE 0
Flush(which) ==
    \E lie \in CanLie(which) :
        IF lie THEN /\ n' = [n EXCEPT !.lies = @ + 1] /\ UNCHANGED <<dev, vol>>
        ELSE Flushed

Up == ram.pc \notin {"down", "off"}

(* What a write meant for x is at y, where it lands misdirected: a block   *)
(* of entries has no header, so it is the entry of X at the other copy, and  *)
(* that of another chunk anywhere else; a block of a bitmap tells its role   *)
(* (D18), so it is invalid at the other bitmap, and at another place of its  *)
(* own if it tells its place too; data or metadata on the data or the       *)
(* parity fail their CRC, as damage (Bad).                                  *)
Entries == {"L", "T"}
Moved(x, v, y) ==
    CASE y = "data" -> Bad
      [] y = "par" -> Bad
      [] y \in Entries -> E(Foreign, 0)
      [] y \in WPlaces -> IF x \in WPlaces /\ ~Placed THEN v ELSE Bad
      [] OTHER -> Bad

(* The device writes some of its cache to the medium unasked. The copy of   *)
(* the log in flight with FUA ends by LogSecond. Or it lets a write it lost *)
(* go from its cache, and a read gives what is below again; or the write    *)
(* lands on another place instead, below what the cache holds for it or     *)
(* over it.                                                                 *)
Destage ==
    /\ Up
    /\ \/ /\ \E x \in Places \ ram.second :
               vol[x] # None /\ dev' = [dev EXCEPT ![x] = vol[x]] /\ vol' = [vol EXCEPT ![x] = None]
          /\ UNCHANGED n
       \/ /\ \E x \in Places : n.cached[x] # None /\ n' = [n EXCEPT !.cached[x] = None]
          /\ UNCHANGED <<dev, vol>>
       \/ \E x \in Places, y \in Expand(Misdirect) :
            /\ n.cached[x] # None /\ y # x
            /\ n' = [n EXCEPT !.cached[x] = None, !.damage = @ + (IF y \in {"data", "par"} THEN 1 ELSE 0)]
            /\ \/ dev' = [dev EXCEPT ![y] = Moved(x, n.cached[x], y)] /\ UNCHANGED vol
               \/ vol' = [vol EXCEPT ![y] = Moved(x, n.cached[x], y)] /\ UNCHANGED dev
    /\ UNCHANGED <<ram, hist>>

(* What a read gave before the write of X still in the cache of the device: *)
(* zeros, whatever lies below, if its bit was clear, which is durable then. *)
Newest(S) == CHOOSE b \in S : \A c \in S : b.gen >= c.gen
Newer == LET S == {dev[x] : x \in WPlaces} \ {Bad, TMark, EndMark} IN IF S = {} THEN Block(0, FALSE) ELSE Newest(S)
Before == IF Newer.bit THEN dev["data"] ELSE Zero

(* A flush that fails leaves the cache of the device as it was, or without  *)
(* any of the writes of the places in Dropping, as a drive may drop its     *)
(* whole cache (74), and the next flush then succeeds without them. h: the  *)
(* history to go on from.                                                   *)
FlushFails(which, h) ==
    /\ which \in Failing /\ n.failures < MaxFailures /\ n' = [n EXCEPT !.failures = @ + 1]
    /\ UNCHANGED dev
    /\ \E D \in SUBSET {x \in Expand(Dropping) : vol[x] # None} :
         /\ vol' = [x \in Places |-> IF x \in D THEN None ELSE vol[x]]
         /\ hist' = IF "data" \in D THEN WriteLost(h, Before) ELSE h

Idle == ram.pc = "idle"
Writable == ~ram.ro /\ ~ram.blocked /\ ~ram.shut
Writing == ram.pc \in {"log", "lead", "data"}

-----------------------------------------------------------------------------
(* A value read from the device, or rebuilt, passes if either copy of its   *)
(* CRC accepts it; when X is fresh, written back since the last flush, only *)
(* the leading copy, which holds the CRC of what the device holds, as the   *)
(* trailing one may accept the data before a write the device lost or      *)
(* dropped (lower_read_check, cache_member_mismatches, cache_rebuild_take). *)
Passes(v) == IF ram.since THEN v = ram.l /\ v # Empty ELSE v \in {ram.l, ram.t} \ {Empty}

(* The rebuild of X, with no parity entry pending: from the parity of new    *)
(* data while X is deferred, else from the parity. In a stripe marked the    *)
(* leading copy has to accept it, and the trailing one too or X to have been *)
(* written back since the last flush (D42, point 4).                         *)
Solved == IF ram.new # None THEN ram.new ELSE View("par")
Taken == IF ram.marked THEN Solved = ram.l /\ ram.l # Empty /\ (Solved = ram.t \/ ram.since) ELSE Passes(Solved)
DataPasses == Passes(View("data"))
Rebuilds == ram.pent = None /\ ram.w.bit /\ ~DataPasses /\ Taken

-----------------------------------------------------------------------------
(* From above. A write goes into the cache, unless X is under write back. *)
(* A resume writing what it fixed serves nothing yet. *)
Fixing == ram.pc \in {"fix", "fixT", "fixE", "fix2"}
WriteAbove(v) ==
    /\ Up /\ ~Fixing /\ Writable /\ ~Writing /\ n.writes < MaxWrites
    /\ ram' = [ram EXCEPT !.cache = v]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = Stored(hist, v)
    /\ UNCHANGED <<dev, vol>>

DiscardAbove ==
    /\ Up /\ ~Fixing /\ Writable /\ ~ram.disc /\ n.writes < MaxWrites
    /\ ram' = [ram EXCEPT !.disc = TRUE]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ UNCHANGED <<dev, vol, hist>>

FlushAbove ==
    /\ Flushes /\ Up /\ ~Fixing /\ hist.flush = None
    /\ hist' = FlushSubmitted(hist)
    /\ UNCHANGED <<dev, vol, ram, n>>

ReadAbove ==
    /\ Up /\ ~Fixing /\ (ReadsInSync \/ Idle)
    /\ \/ ram.cache # None /\ hist' = Returned(hist, ram.cache)
       \/ ram.cache = None /\ ~ram.w.bit /\ hist' = Returned(hist, Zero)
       \/ ram.cache = None /\ ram.w.bit /\ ram.kept # None /\ hist' = Returned(hist, ram.kept)
       \/ ram.cache = None /\ ram.w.bit /\ ram.kept = None /\ DataPasses /\ hist' = Returned(hist, View("data"))
    /\ UNCHANGED <<dev, vol, ram, n>>

(* A read that fails its CRC is rebuilt by the worker, and the value written *)
(* in place, with no CRC and no bit, but not by a table read only or shut,   *)
(* which give the value and write nothing (D53).                             *)
RebuildAbove ==
    /\ Idle /\ ram.cache = None /\ Rebuilds
    /\ hist' = Returned(hist, Solved)
    /\ IF ram.shut \/ ram.ro THEN UNCHANGED <<dev, vol, n, ram>>
       ELSE /\ \E lost \in Lost([data |-> Solved]) : Send([data |-> Solved], {}, lost)
            /\ ram' = [ram EXCEPT !.wrote = ram.ro]

-----------------------------------------------------------------------------
(* The worker. *)

(* Before the first write to the stripe, or a discard of X written: the bit  *)
(* goes to one copy of its block with FUA, waited for, then to the other     *)
(* with FUA, which the write back, the next change of the block and the sync *)
(* wait for (D55). A bit set in a block still to be written, or in one copy  *)
(* only, is not known to be durable.                                         *)
Known == ram.g.bit /\ ~ram.g.dirty /\ ram.second = {}
LogDue == Idle /\ Writable /\ ~Known /\ ram.second = {} /\ (ram.cache # None \/ (ram.disc /\ ram.w.bit))
SetLog ==
    /\ LogDue
    /\ LET first == G(ram.g.first)
           second == G(Other(ram.g.first))
           b == Block(ram.g.gen + 1, TRUE)
           ws == [x \in {first, second} |-> b] IN
       \E lost \in Lost(ws) :
         /\ Send(ws, {first}, lost)
         /\ ram' = [ram EXCEPT !.g = Bit(b.gen, TRUE, 1, FALSE), !.second = {second} \ lost]
    /\ UNCHANGED hist

(* The write of the other copy of the log ends. *)
LogSecond ==
    /\ Up /\ ram.second # {}
    /\ dev' = Landed(ram.second)
    /\ vol' = [x \in Places |-> IF x \in ram.second THEN None ELSE vol[x]]
    /\ ram' = [ram EXCEPT !.second = {}]
    /\ UNCHANGED <<n, hist>>

(* X read whose copies differ and whose data only the leading one accepts:   *)
(* the trailing one gets that CRC with FUA, before a write back of X or      *)
(* after a read, but not by a table read only or shut (D53).                 *)
SettleDue == ram.w.bit /\ ~ram.since /\ ram.l # ram.t /\ ram.l # Empty /\ View("data") = ram.l
SettleVal == ram.l
Settle ==
    /\ Idle /\ SettleDue /\ ~ram.shut /\ ~ram.ro
    /\ \E lost \in Lost([T |-> E(SettleVal, ram.tg + 1)]) : Send([T |-> E(SettleVal, ram.tg + 1)], {"T"}, lost)
    /\ ram' = [ram EXCEPT !.t = SettleVal, !.tg = @ + 1, !.tp = ram.tg + 1, !.edirty = TRUE, !.wrote = ram.ro]
    /\ UNCHANGED hist

(* A write back waits for a sync if X was written since the last flush, or   *)
(* its entries wait to be zeroed, or if its bit is clear while a clear is   *)
(* not durable (the barrier). Both marks stay until the last flush of a     *)
(* sync succeeds (D52).                                                     *)
NoBarrier == ~ram.since /\ ~ram.zero /\ (ram.w.bit \/ ~ram.clears)

(* The stripe cannot be updated by a delta: it is marked for its resync, and *)
(* the parity entry drops what it holds.                                     *)
Marked(r) == [r EXCEPT !.marked = TRUE, !.pent = None]

(* The write back of X: by a stripe operation if the stripe is marked, with  *)
(* its parity deferred, or by read-modify-write, the old data read first and *)
(* verified. old: the value the delta, or the parity of new data, starts at.  *)
StartWriteBack(kind) ==
    /\ Idle /\ Writable /\ ram.cache # None /\ Known /\ NoBarrier /\ ~SettleDue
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
(* A first write back, its bit clear, has the trailing copy zeroed with FUA *)
(* beside the leading one, as a trailing copy left by a sync a crash cut may *)
(* accept data a read gave as zeros (D54).                                  *)
LeadWrite ==
    /\ ram.pc = "lead"
    /\ LET ws == IF ram.w.bit \/ ram.t = Empty THEN [L |-> E(ram.job.val, ram.lg + 1)]
                 ELSE [L |-> E(ram.job.val, ram.lg + 1), T |-> E(Empty, ram.tg + 1)] IN
       /\ \E lost \in Lost(ws) : Send(ws, DOMAIN ws, lost)
       /\ ram' = [ram EXCEPT !.l = ram.job.val, !.t = IF ram.w.bit THEN @ ELSE Empty, !.pc = "data",
                             !.lg = @ + 1, !.tg = IF "T" \in DOMAIN ws THEN @ + 1 ELSE @,
                             !.lp = ram.lg + 1, !.tp = IF "T" \in DOMAIN ws THEN ram.tg + 1 ELSE @, !.edirty = TRUE]
    /\ UNCHANGED hist

AddDelta(p, old, val) ==
    IF p = None THEN [whole |-> FALSE, old |-> old, val |-> val]
    ELSE IF p.val = old THEN [p EXCEPT !.val = val] ELSE [p EXCEPT !.val = Garbage]

DataWrite ==
    /\ ram.pc = "data"
    /\ \E lost \in Lost([data |-> ram.job.val]) :
         /\ Send([data |-> ram.job.val], {}, lost)
         /\ hist' = IF lost = {} THEN hist ELSE WriteLost(hist, IF ram.w.bit THEN View("data") ELSE Zero)
    /\ ram' = [ram EXCEPT !.pc = "idle", !.job = None, !.cache = None, !.since = TRUE, !.stuck = FALSE, !.kept = ram.job.val,
                          !.w = IF @.bit THEN @ ELSE [@ EXCEPT !.bit = TRUE, !.dirty = TRUE],
                          !.pent = IF ram.job.kind = "rmw" THEN AddDelta(@, ram.job.old, ram.job.val) ELSE @]

(* The write back of the parity entry, whole or by read-modify-write of the *)
(* parity; with a barrier of its own. A stripe operation writes it beside    *)
(* the data. A parity that fails its CRC, damaged (Bad), takes no delta: the *)
(* stripe is marked for its resync instead.                                  *)
ParityWrite ==
    /\ ram.pent # None /\ ram.g.bit /\ Writable /\ ~ram.psince
    /\ Idle \/ (ram.pc \in {"lead", "data"} /\ ram.job.kind = "op")
    /\ IF ~ram.pent.whole /\ View("par") = Bad
       THEN ram' = Marked(ram) /\ UNCHANGED vol
       ELSE LET p == IF ram.pent.whole \/ View("par") = ram.pent.old THEN ram.pent.val ELSE Garbage IN
            /\ vol' = [vol EXCEPT !["par"] = p]
            /\ ram' = [ram EXCEPT !.pent = None, !.psince = TRUE, !.pkept = p]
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
    /\ Idle /\ Writable /\ ram.disc /\ (ram.w.bit => Known)
    /\ ram' = IF ram.w.bit
              THEN [Marked(ram) EXCEPT !.disc = FALSE, !.cache = None, !.stuck = FALSE, !.zero = TRUE, !.clears = TRUE,
                                       !.w = [@ EXCEPT !.bit = FALSE, !.dirty = TRUE], !.kept = None]
              ELSE [ram EXCEPT !.disc = FALSE, !.cache = None, !.kept = None]
    /\ hist' = Stored(hist, Zero)
    /\ UNCHANGED <<dev, vol, n>>

-----------------------------------------------------------------------------
(* The sync, src/sync.c: flush; the first copy of the bitmap of written       *)
(* chunks; flush; the flushes from above completed; the trailing copy of the *)
(* CRC, the zeroed entries, the second copy of that bitmap and the first of  *)
(* the log cleared; flush; the second copy of the log. X stays written      *)
(* since the last flush, and its entries to be zeroed, until that last      *)
(* flush succeeds (D52).                                                    *)
Drained == ram.cache = None /\ ~ram.disc /\ ram.pent = None /\ (ram.marked => ram.stuck)
Clearable == ram.g.bit /\ ~ram.marked /\ ram.pent = None /\ ram.new = None /\ ram.cache = None
             /\ ~(ram.disc /\ ram.w.bit)
SyncDue == ram.since \/ ram.zero \/ ram.w.dirty \/ ram.edirty \/ ram.g.dirty \/ Clearable \/ vol # NoVol

Failed(h) == IF ram.serving THEN Completed(h, FALSE) ELSE h

SyncStart ==
    /\ Idle /\ Writable /\ ram.second = {}
    /\ SyncDue \/ hist.flush # None \/ ram.redo
    /\ ram' = [ram EXCEPT !.pc = IF ram.redo THEN "redo" ELSE "flush1", !.serving = hist.flush # None /\ Drained]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* After a flush refused, the kept entries written again, the same data and *)
(* parity, before the first flush (D56). A good flush lets them go.         *)
Refused(r) == [r EXCEPT !.redo = ram.kept # None \/ ram.pkept # None]
Released(r) == [r EXCEPT !.kept = None, !.pkept = None]
SyncRedo ==
    /\ ram.pc = "redo"
    /\ vol' = [vol EXCEPT !["data"] = IF ram.kept # None THEN ram.kept ELSE @,
                          !["par"] = IF ram.pkept # None THEN ram.pkept ELSE @]
    /\ ram' = [ram EXCEPT !.pc = "flush1", !.redo = FALSE]
    /\ n' = [n EXCEPT !.cached = [@ EXCEPT !["data"] = IF ram.kept # None THEN None ELSE @,
                                         !["par"] = IF ram.pkept # None THEN None ELSE @]]
    /\ UNCHANGED <<dev, hist>>

SyncFlush1 ==
    /\ ram.pc = "flush1"
    /\ \/ /\ Flush("flush1")
          /\ ram' = [Released(ram) EXCEPT !.pc = "bits", !.psince = FALSE]
          /\ UNCHANGED hist
       \/ /\ FlushFails("sync", Failed(hist))
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE]

(* The rule of publication: the block of the bitmap of written chunks goes *)
(* with a new generation into every place of the group that does not hold  *)
(* the one last published whole, beside the trailing copy of the CRC, before *)
(* the ack; the other group is left as it is. The new generation is above   *)
(* any the device may hold, of the other parity than the last published     *)
(* whole, so after a refused flush it goes into the same group again.       *)
NewGen(r) == LET g == r.wtop + 1 IN IF g % 2 # r.wgood % 2 THEN g ELSE g + 1
Publish(r, tp) == [x \in Group(NewGen(r)) |-> TBlock(NewGen(r), r.w.bit, r.lp, tp)]
SyncBits ==
    /\ ram.pc = "bits"
    /\ LET trails == ~ram.zero /\ ram.since
           tg == IF trails THEN ram.tg + 1 ELSE ram.tg
           tp == IF trails THEN tg ELSE ram.tp
           trail == IF trails THEN [x \in {"T"} |-> E(ram.l, tg)] ELSE <<>>
           pub == ram.w.dirty \/ ram.edirty \/ trails
           bits == IF pub THEN Publish(ram, tp) ELSE <<>>
           ws == [x \in DOMAIN trail \cup DOMAIN bits |-> IF x \in DOMAIN trail THEN trail[x] ELSE bits[x]] IN
       IF DOMAIN ws # {}
       THEN /\ \E lost \in Lost(ws) : Send(ws, {}, lost)
            /\ ram' = [ram EXCEPT !.pc = "flush2", !.w.gen = IF pub THEN NewGen(ram) ELSE @,
                                  !.wtop = IF pub THEN NewGen(ram) ELSE @,
                                  !.sent = IF pub THEN {"W"} ELSE {}, !.tg = tg, !.tp = tp, !.edirty = FALSE,
                                  !.w.dirty = IF pub THEN TRUE ELSE @,
                                  !.t = IF trails THEN ram.l ELSE @]
       ELSE ram' = [ram EXCEPT !.pc = "ack"] /\ UNCHANGED <<dev, vol, n>>
    /\ UNCHANGED hist

SyncFlush2 ==
    /\ ram.pc = "flush2"
    /\ \/ /\ Flush("flush2")
          /\ ram' = [Released(ram) EXCEPT !.pc = "ack", !.psince = FALSE, !.since = ram.zero /\ @, !.sent = {},
                                           !.w.dirty = IF "W" \in ram.sent THEN FALSE ELSE @,
                                           !.wgood = IF "W" \in ram.sent THEN ram.w.gen ELSE @]
          /\ hist' = IF ram.zero THEN hist ELSE SyncEnded(hist)
       \/ /\ FlushFails("sync", Failed(hist))
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE, !.sent = {}]

SyncAck ==
    /\ ram.pc = "ack"
    /\ hist' = IF ram.serving THEN Completed(hist, TRUE) ELSE hist
    /\ ram' = [ram EXCEPT !.pc = "rest", !.serving = FALSE, !.clears = FALSE]
    /\ n' = [n EXCEPT !.acked = @ \/ (ram.serving /\ hist.flush # None /\ hist.flush.covers # None)]
    /\ UNCHANGED <<dev, vol>>

SyncRest ==
    /\ ram.pc = "rest"
    /\ LET clear == Clearable \/ ram.g.dirty
           gbit == ram.g.bit /\ ~Clearable
           places == (IF ram.zero THEN {"L", "T"} ELSE {})
                     \cup (IF clear THEN {G(ram.g.first)} ELSE {})
           ws == [x \in places |-> CASE x = "L" -> E(Empty, ram.lg + 1)
                                     [] x = "T" -> E(Empty, ram.tg + 1)
                                     [] OTHER -> Block(ram.g.gen + 1, gbit)] IN
       /\ \E lost \in Lost(ws) : Send(ws, {}, lost)
       /\ ram' = [ram EXCEPT
            !.pc = IF places = {} THEN "idle" ELSE "flush3",
            !.l = IF ram.zero THEN Empty ELSE @,
            !.t = IF ram.zero THEN Empty ELSE @,
            !.lg = IF ram.zero THEN @ + 1 ELSE @,
            !.tg = IF ram.zero THEN @ + 1 ELSE @,
            !.lp = IF ram.zero THEN ram.lg + 1 ELSE @,
            !.tp = IF ram.zero THEN ram.tg + 1 ELSE @,
            !.edirty = @ \/ ram.zero,
            !.since = ram.zero /\ @, !.zero = places # {} /\ @,
            !.g = IF clear THEN Bit(@.gen + 1, gbit, @.first, FALSE) ELSE @,
            !.sent = IF clear THEN {"G"} ELSE {}]
       /\ hist' = IF places = {} THEN SyncEnded(hist) ELSE hist

SyncFlush3 ==
    /\ ram.pc = "flush3"
    /\ \/ LET second == G(Other(ram.g.first))
              ws == IF "G" \in ram.sent THEN [x \in {second} |-> Block(ram.g.gen, ram.g.bit)] ELSE <<>> IN
          /\ \E lost \in Lost(ws), lie \in CanLie("flush3") :
               /\ dev' = IF lie THEN dev ELSE Landed(Places)
               /\ vol' = [x \in Places |-> IF x \in DOMAIN ws \ lost THEN ws[x] ELSE IF lie THEN vol[x] ELSE None]
               /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost), !.cached = Cached(ws, lost), !.lies = @ + Lied(lie)]
               /\ ram' = [Released(ram) EXCEPT !.pc = "idle", !.sent = {}, !.psince = FALSE, !.since = FALSE, !.zero = FALSE,
                                     !.second = DOMAIN ws \ lost,
                                     !.g = IF "G" \in ram.sent THEN [@ EXCEPT !.first = 1] ELSE @]
          /\ hist' = SyncEnded(hist)
       \/ /\ FlushFails("sync", SyncEnded(hist))
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.sent = {},
                                         !.g = IF "G" \in ram.sent THEN [@ EXCEPT !.dirty = TRUE] ELSE @]

-----------------------------------------------------------------------------
(* Faults. *)
Damage ==
    /\ Up /\ n.damage < MaxDamage /\ ram.w.bit /\ vol["data"] = None /\ dev["data"] # Bad
    /\ dev' = [dev EXCEPT !["data"] = Bad]
    /\ n' = [n EXCEPT !.damage = @ + 1]
    /\ UNCHANGED <<vol, ram, hist>>

Off(pc) == [Start(Empty, Empty, Bit(0, FALSE, 1, FALSE), Bit(0, FALSE, 1, FALSE), FALSE, FALSE) EXCEPT !.pc = pc]
(* A crash keeps any of the writes in flight, and may tear a copy of the    *)
(* bitmap among them: Bad; and a copy of the entries by sectors.            *)
TornOf(x) == IF TornEntries /\ vol[x] # None THEN Torn(dev[x], vol[x]) ELSE {}
Crash ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ \E S \in SUBSET {x \in Places : vol[x] # None},
         R \in SUBSET {x \in WPlaces : vol[x] # None},
         tl \in {None} \cup TornOf("L"), tt \in {None} \cup TornOf("T") :
         dev' = [x \in Places |-> CASE x \in R \ S -> Bad
                                    [] x = "L" /\ tl # None -> tl
                                    [] x = "T" /\ tt # None -> tt
                                    [] OTHER -> Landed(S)[x]]
    /\ vol' = NoVol
    /\ ram' = Off("down")
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = PowerLost(hist)

(* A change of another chunk of the same block, published by the same rule, *)
(* and a crash amid it: each place of its group torn, new, or as it was; X *)
(* keeps its bit in each.                                                   *)
Neighbor ==
    /\ Idle /\ Writable /\ vol = NoVol /\ ~ram.w.dirty /\ n.crashes < MaxCrashes
    /\ \E new \in SUBSET Group(NewGen(ram)), torn \in SUBSET Group(NewGen(ram)) :
         /\ new \cap torn = {} /\ new \cup torn # {}
         /\ dev' = [x \in Places |-> IF x \in new THEN TBlock(NewGen(ram), ram.w.bit, ram.lp, ram.tp) ELSE IF x \in torn THEN Bad ELSE dev[x]]
    /\ UNCHANGED vol
    /\ ram' = Off("down")
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = PowerLost(hist)

(* A write of a copy of the block of entries for another chunk, from RAM:   *)
(* the leading one with FUA at its write back, or the trailing one in a sync *)
(* or at its settle; and a crash amid it, the copy whole or torn by sectors; *)
(* the sector of X carries what RAM has for X.                              *)
NeighborEntries ==
    /\ TornEntries /\ Idle /\ Writable /\ vol = NoVol /\ n.crashes < MaxCrashes
    /\ \E x \in Entries :
         LET new == IF x = "L" THEN E(ram.l, ram.lg + 1) ELSE E(ram.t, ram.tg + 1) IN
         \E e \in {new} \cup Torn(dev[x], new) : dev' = [dev EXCEPT ![x] = e]
    /\ UNCHANGED vol
    /\ ram' = Off("down")
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = PowerLost(hist)

(* The host restarts, the device keeps its power and its cache. Of the      *)
(* writes under way, the last of a sync or the second copy of the log, any  *)
(* may not have been sent; and one with FUA may have come no further than   *)
(* the cache of the device (taken). What a read gives then, Resume tells.   *)
UnderFua ==
    {<<>>} \cup (IF ram.pc = "lead" THEN {[x \in {"L"} |-> E(ram.job.val, ram.lg + 1)]} ELSE {})
           \cup (IF LogDue THEN {[x \in {G(ram.g.first)} |-> Block(ram.g.gen + 1, TRUE)]} ELSE {})
           \cup (IF Idle /\ SettleDue /\ ~ram.shut THEN {[x \in {"T"} |-> E(SettleVal, ram.tg + 1)]} ELSE {})
HostRestart ==
    /\ Up /\ n.restarts < MaxRestarts
    /\ \E unsent \in SUBSET (IF ram.pc \in {"flush2", "flush3"} THEN {x \in Places : vol[x] # None} ELSE ram.second),
          taken \in UnderFua :
         vol' = [x \in Places |-> IF x \in DOMAIN taken THEN taken[x] ELSE IF x \in unsent THEN None ELSE vol[x]]
    /\ ram' = Off("off")
    /\ n' = [n EXCEPT !.restarts = @ + 1]
    /\ UNCHANGED <<dev, hist>>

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
(* Of the log (D55): a copy not read or invalid, and the bit is taken as    *)
(* set, the block written again, with a generation above any the copy not   *)
(* read could hold, which the driver takes from the clock.                  *)
Gen(c) == IF c = Bad THEN 0 ELSE c.gen
LogChosen(c1, c2, out, ro) ==
    IF out = {} THEN Chosen(c1, c2, out, ro)
    ELSE Bit(IF Gen(c2) > Gen(c1) THEN Gen(c2) ELSE Gen(c1), TRUE, IF out = {2} THEN 2 ELSE 1, ~ro)

(* A table at its resume flushes the device before it reads anything, so    *)
(* what it reads is durable (D50). Refused, the flush is sent again; after   *)
(* some refusals, any number here, the table is shut: it reads, marks the    *)
(* stripe by the log, and writes nothing.                                    *)
(* The bitmap of written chunks takes the block of the largest generation  *)
(* among the copies read, even of one, and before the table serves writes  *)
(* it, with its generation, into each place of its group that does not read *)
(* as it, as one that did not read may hide a refused publication of a      *)
(* larger generation, leaving those that match; and a block that            *)
(* never passes into each place of the other group that did not read, as   *)
(* it may hide a larger generation (a cancel, D58: T then End with FUA, and  *)
(* again where T is read). With no copy read the resume                     *)
(* opens again; a table shut opens only with nothing to write, as it cannot. *)
(* A copy of the entries below the table, or not its own, is stale (D59),  *)
(* by the generation in the sector of X. RAM writes a copy next above every *)
(* generation its sectors show (lg, tg), and publishes for it the least of   *)
(* those of its sectors not stale (lp, tp), as a crash may have torn it: the *)
(* largest would make a sector a torn write did not reach stale.             *)
Opened(shut, lie) ==
    \E out \in SUBSET Expand(Unread), ro \in ReadOnly :
        /\ n.unread + Cardinality(out) <= MaxUnread
        /\ LET valid == {x \in WPlaces \ out : Valid(View(x))}
               c == Newest({View(x) : x \in valid})
               unread == out \cap WPlaces # {}
               marks == {x \in WPlaces \ Group(c.gen) : View(x) = TMark}
               fix == unread \/ marks # {} \/ \E x \in Group(c.gen) : View(x) # c
               w == Bit(c.gen, c.bit, 1, fix /\ ~ro)
               gout == {i \in {1, 2} : G(i) \in out \/ View(G(i)) = Bad}
               g == LogChosen(View("G1"), View("G2"), gout, ro)
               ls == View("L").g < c.lg \/ View("L").v = Foreign
               ts == View("T").g < c.tg \/ View("T").v = Foreign
               dl == IF ls THEN Foreign ELSE View("L").v
               dt == IF ts THEN Foreign ELSE View("T").v
               dd == View("data")
               given == IF ~c.bit THEN Zero ELSE IF dd \in {dl, dt} \ {Empty} THEN dd ELSE None IN
           /\ valid # {}
           /\ shut => ~w.dirty
           /\ ram' = [Start(dl, dt, w, g, ro, FALSE)
                      EXCEPT !.shut = shut, !.pc = IF w.dirty /\ ~shut THEN "fix" ELSE "idle",
                             !.wout = out \cap WPlaces, !.wmarks = marks,
                             !.lg = IF Top(View("L")) > c.lg THEN Top(View("L")) ELSE c.lg,
                             !.tg = IF Top(View("T")) > c.tg THEN Top(View("T")) ELSE c.tg,
                             !.lp = IF Low(View("L")) > c.lg THEN Low(View("L")) ELSE c.lg,
                             !.tp = IF Low(View("T")) > c.tg THEN Low(View("T")) ELSE c.tg,
                             !.tbl = [lg |-> c.lg, tg |-> c.tg]]
           /\ hist' = IF ram.pc = "off" THEN RamLost(hist, given) ELSE hist
        /\ n' = [n EXCEPT !.unread = @ + Cardinality(out), !.lies = @ + Lied(lie)]
Resume ==
    /\ ~Up
    /\ \E lie \in CanLie("open") :
         /\ Opened(FALSE, lie)
         /\ IF lie THEN UNCHANGED <<dev, vol>> ELSE dev' = Landed(Places) /\ vol' = NoVol
(* The writes of a resume, and their flush. A refused flush opens it again. *)
Mend(r) ==
    LET b == TBlock(r.w.gen, r.w.bit, r.tbl.lg, r.tbl.tg)
        same == {x \in Group(r.w.gen) : x \in r.wout \/ View(x) # b} IN
    [x \in same |-> b]
(* A cancel (D58): each place of the other group that did not read, or     *)
(* shows the mark T, gets T with FUA, then End with FUA, each waited for; a *)
(* place still showing T at the next resume gets both again.                *)
Cancels(r) == (r.wout \cup r.wmarks) \ Group(r.w.gen)
FixWrite ==
    \/ /\ ram.pc = "fix"
       /\ \E lost \in Lost(Mend(ram)) : Send(Mend(ram), {}, lost)
       /\ ram' = [ram EXCEPT !.pc = IF Cancels(ram) # {} THEN "fixT" ELSE "fix2"]
       /\ UNCHANGED hist
    \/ /\ ram.pc \in {"fixT", "fixE"}
       /\ LET ws == [x \in Cancels(ram) |-> IF ram.pc = "fixT" THEN TMark ELSE EndMark] IN
            \E lost \in Lost(ws) : Send(ws, DOMAIN ws, lost)
       /\ ram' = [ram EXCEPT !.pc = IF ram.pc = "fixT" THEN "fixE" ELSE "fix2"]
       /\ UNCHANGED hist
    \/ /\ ram.pc = "fix2"
       /\ \/ Flush("fix") /\ ram' = [ram EXCEPT !.pc = "idle", !.w.dirty = FALSE, !.wgood = ram.w.gen] /\ UNCHANGED hist
          \/ FlushFails("open", hist) /\ ram' = Off("down")
ResumeRefused == ~Up /\ FlushFails("open", hist) /\ ram' = [ram EXCEPT !.shut = TRUE]
ResumeShut == ~Up /\ ram.shut /\ Opened(TRUE, FALSE) /\ UNCHANGED <<dev, vol>>
(* The next resume of a table shut opens it as a new one: it has changed     *)
(* nothing, and what it read may be dropped by now.                          *)
Reopen == Up /\ ram.shut /\ ram' = Off("off") /\ UNCHANGED <<dev, vol, n, hist>>

-----------------------------------------------------------------------------
(* Once nothing is left to do, the state repeats: no deadlock. *)
Next ==
    \/ \E v \in Values : WriteAbove(v)
    \/ DiscardAbove \/ FlushAbove \/ ReadAbove \/ RebuildAbove
    \/ SyncRedo \/ SetLog \/ LogSecond \/ Settle \/ LeadWrite \/ DataWrite
    \/ ParityWrite \/ Resync \/ CatchUp \/ Discard
    \/ \E kind \in {"op", "defer", "rmw"} : StartWriteBack(kind)
    \/ SyncStart \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3
    \/ Neighbor \/ NeighborEntries
    \/ Destage \/ Damage \/ Crash \/ HostRestart \/ Resume \/ FixWrite \/ ResumeRefused \/ ResumeShut \/ Reopen
    \/ UNCHANGED vars

-----------------------------------------------------------------------------
(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == NoSilentIn(hist)

(* Whether a read from above goes to the device now. *)
Below == Up /\ ram.cache = None /\ ram.w.bit

(* A table read only leaves the device as it is (D53). *)
ReadOnlyKept == ~ram.wrote

(* X fails no read but for damage, a lost write, a lying flush or a copy of *)
(* a bitmap that did not read: a copy of its CRC accepts what the device     *)
(* holds.                                                                   *)
Sound == n.losses = 0 /\ n.unread = 0 /\ n.damage = 0 /\ n.lies = 0
Available == Sound /\ Below => DataPasses

(* Once a flush from above has acknowledged data of X, X fails no read with *)
(* one fault and any crashes, point 1 of D49: it passes or is rebuilt, or a *)
(* kept entry gives it (D56). Damage is left to the rebuild, as with the    *)
(* parity deferred it is beyond the protection (D39). n.acked, a ghost:     *)
(* such an ack came. Since 2026-12-22.                                      *)
OneFault == n.losses + n.unread + n.failures + n.lies <= 1 /\ n.damage = 0
AckedAvailable ==
    Idle /\ ram.pent = None /\ n.acked /\ OneFault /\ Below /\ ram.kept = None => DataPasses \/ Rebuilds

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
WrittenSound == Up /\ ram.cache = None /\ ~ram.w.bit => Zero \in Allowed(hist)

(* The log: a stripe with its bit clear has the parity of its data. *)
LogSound ==
    Up /\ ~ram.g.bit /\ ram.pent = None /\ View("data") # Bad /\ View("par") # Bad =>
        View("par") = IF ram.w.bit THEN View("data") ELSE Zero
=============================================================================
