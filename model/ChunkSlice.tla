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
(* Both copies of the entries are written before the data (D61), the pair: *)
(* at once, with FUA, each with the new CRC of X and the one in force       *)
(* before, and with one generation, raised by each write of the pair; the   *)
(* data goes once both are durable. The block of the bitmap of written      *)
(* chunks carries the table of these generations (D59), published by its    *)
(* rule in every sync that wrote entries, which takes the CRC before out of *)
(* force. At a resume a copy below the table, or not its own, is stale and  *)
(* accepts nothing; of the others the newer decides alone. A first write    *)
(* back, its bit clear, sends the pair and the data in one batch, with no   *)
(* FUA: the bit is published after the flush that makes them durable.       *)
(* Where the stripe is at rest the pair goes with no FUA, as the pairs of   *)
(* many chunks and of their parities go at once: a flush for all of them,   *)
(* one copy of each read back, as the device may have lost its cache, and   *)
(* then the data and the parities, in no order (D68).                       *)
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
    Losses,         \* the places whose writes the device may lose: of "data", "par", "par2", "L", "T", "W" (any copy of
                    \* the bitmap of written chunks), "G1", "G2"
    Failing,        \* the flushes that may fail: of "sync", those of a sync, "open", those of a resume, and those of an
                    \* emulated FUA, see FuaOf: "pair", "data", "log", "cancel", and "other", of another chunk; and
                    \* "neighbor", which is no flush: the data of a neighbour in the block, see NeighborFails
    Lies,           \* the flushes that may lie, succeed with nothing made durable: of "flush1" to "flush3", those
                    \* of a sync, "open", the one of a resume before it reads, "fix", the one after its writes, and
                    \* "pair", "data", "log", "cancel", those of an emulated FUA; and "cache", which is no flush: the
                    \* device loses its cache while the table runs, and tells nobody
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
(* The parities of the stripe: one, m = 1, or the two that a configuration  *)
(* puts in its place, m = 2; each gives X by itself.                        *)
Pars == {"par"}
TwoPars == {"par", "par2"}
(* The level strict (D60): each copy of a pair that goes with no FUA has a    *)
(* flush of its own; the parity of any write back goes only once a flush has  *)
(* covered its data; and the publication goes in two halves, see SyncBits.    *)
(* One flush that lies leaves nothing in the cache then that something rests  *)
(* on.                                                                        *)
Split == FALSE
Yes == TRUE
(* For a configuration with no discard, in place of DiscardAbove.            *)
Never == FALSE
Places == {"data", "L", "T", "G1", "G2"} \cup Pars \cup WPlaces
(* A set of places of a configuration, "W" for every copy of that bitmap. *)
Expand(S) == (S \ {"W"}) \cup (IF "W" \in S THEN WPlaces ELSE {})

VARIABLES
    dev,    \* what each place holds durably: the data of X, its value in the parity, the entry of X in the
            \* leading and the trailing copy, see E, and the copies of the block of each bitmap
    vol,    \* what the volatile cache of the device holds for each place, or None
    ram,    \* what the driver holds, see Start
    n,      \* how often each fault came; cached: of each place, a write the device lost that its cache still
            \* gives a read, or None; acked, blind: ghosts, see AckedAvailable and AckedUnlessBlind
    hist    \* the history of the contract

vars == <<dev, vol, ram, n, hist>>

Block(gen, bit) == [gen |-> gen, bit |-> bit, eg |-> 0]
(* A block of the bitmap of written chunks carries the generations of the  *)
(* blocks of entries of its chunks too, their table (D59, D64); here that  *)
(* of the block of X, eg, one for its two copies (D61).                    *)
TBlock(gen, bit, eg) == [gen |-> gen, bit |-> bit, eg |-> eg]
(* A block of entries on the device: in the sector of X its CRC, v, the one *)
(* in force before it, o, and the generation, g; and the generation in the  *)
(* other sectors of the block, h, the header among them; a whole write      *)
(* gives both the same. o counts while g is above the table, or while u      *)
(* says so: a block written for another chunk before X is settled.          *)
E(v, o, u, g) == [v |-> v, o |-> o, u |-> u, g |-> g, h |-> g]
One(v, g) == E(v, v, FALSE, g)
(* A write of a copy torn at the border of the sector of X: the sector of X  *)
(* of one version, the others of the other.                                  *)
Torn(old, new) == {[new EXCEPT !.h = old.h], [old EXCEPT !.h = new.h]}
(* The largest generation a copy shows in any of its sectors. *)
Top(e) == IF e.g > e.h THEN e.g ELSE e.h
(* The two marks of a cancel (D58), empty blocks of two kinds. *)
TMark == [gen |-> 0, bit |-> FALSE, eg |-> 0, mark |-> "T"]
EndMark == [gen |-> 0, bit |-> FALSE, eg |-> 0, mark |-> "End"]
Valid(b) == b \notin {Bad, TMark, EndMark}
G(i) == IF i = 1 THEN "G1" ELSE "G2"
Other(i) == 3 - i
(* What a read of a place gives: a write the device lost while its cache   *)
(* holds it, else what the cache holds, else the medium.                    *)
View(x) == IF n.cached[x] # None THEN n.cached[x] ELSE IF vol[x] # None THEN vol[x] ELSE dev[x]
NoVol == [x \in Places |-> None]

(* RAM after a resume that found this on the device. pc: what the worker is *)
(* at; "down" after a crash, "off" after a restart of the host. l: the CRC   *)
(* of X; t: the one in force before it, the same once X is settled and its   *)
(* write back synced. w, g: the bit of X and of its stripe, with the         *)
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
(* eg: the generation of the pair last written, above every one a copy may  *)
(* show; ep: the one a publication gives the table; edirty: entries were    *)
(* written since the last one; tbl: the one the table on the device has.    *)
(* first: X was first written back since the last good sync. unsure: the     *)
(* pair of the last write back failed, so either CRC may be that of the      *)
(* data, and X is not fresh. loose: the block of entries was last written    *)
(* with no FUA, and neither copy has been read back after a flush (D62, D68). *)
(* owed: a write of the block that raised its generation failed, for X or a  *)
(* neighbour, so the next sync writes it again (152).                         *)
(* held: at strict, the parity waits for a flush over the data of X. missed:  *)
(* the pair was not there after its flush, or after the first of this sync,   *)
(* and went again. again: the block was published again in this sync, as no   *)
(* place showed it. half: its first half is on the device, at strict.         *)
(* wrote: the table is read only, and wrote. shut: the                       *)
(* flushes of the resume were refused, so nothing is written until the next  *)
(* one; while the table is not up, that one of them was.                     *)
Start(l, t, w, g, ro, blocked) ==
    [pc |-> "idle", l |-> l, t |-> t, w |-> w, g |-> g, marked |-> g.bit, stuck |-> FALSE,
     cache |-> None, disc |-> FALSE, since |-> FALSE, zero |-> FALSE, clears |-> FALSE, pent |-> None, psince |-> FALSE,
     new |-> None, job |-> None, serving |-> FALSE, sent |-> {}, ro |-> ro, blocked |-> blocked,
     second |-> {}, wrote |-> FALSE, shut |-> FALSE, kept |-> None, pkept |-> None, redo |-> FALSE,
     wgood |-> w.gen, wtop |-> w.gen, wout |-> {}, wmarks |-> {}, eg |-> 0, ep |-> 0,
     edirty |-> FALSE, tbl |-> 0, first |-> FALSE, unsure |-> FALSE, loose |-> FALSE, owed |-> FALSE, held |-> FALSE, missed |-> FALSE,
     again |-> FALSE, half |-> FALSE]
Bit(gen, bit, first, dirty) == [gen |-> gen, bit |-> bit, first |-> first, dirty |-> dirty]

Init ==
    LET crc == IF Seed = Zero THEN Empty ELSE Seed
        w == Block(0, Seed # Zero)
        g == Block(0, FALSE) IN
    /\ dev = [x \in Places |-> CASE x \in {"data"} \cup Pars -> Seed
                                 [] x \in {"L", "T"} -> One(crc, 0)
                                 [] x \in Group(0) -> w
                                 [] x \in WPlaces -> Bad
                                 [] OTHER -> g]
    /\ vol = NoVol
    /\ ram = Start(crc, crc, Bit(0, w.bit, 1, FALSE), Bit(0, FALSE, 1, FALSE), FALSE, FALSE)
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, losses |-> 0, unread |-> 0, damage |-> 0, failures |-> 0,
            lies |-> 0, acked |-> FALSE, blind |-> FALSE, cached |-> NoVol]
    /\ hist = NewHistory(Seed)

-----------------------------------------------------------------------------
(* Writes of the device. ws gives what is written where; fua the places     *)
(* written with FUA, durable at once. The device may lose one of them, and   *)
(* says it is done; its cache gives it to a read till it lets it go.        *)
Lost(ws) == {S \in SUBSET (DOMAIN ws \cap Expand(Losses)) : n.losses + Cardinality(S) <= MaxLosses}
Cached(ws, lost) == [x \in Places |-> IF x \in lost THEN ws[x] ELSE IF x \in DOMAIN ws THEN None ELSE n.cached[x]]
(* A flush of the lower device, and the end of writes with FUA in flight. *)
Landed(S) == [x \in Places |-> IF x \in S /\ vol[x] # None THEN vol[x] ELSE dev[x]]
(* Whether a flush of a sync, of a resume or of an emulated FUA, which, may *)
(* lie.                                                                     *)
CanLie(which) == {FALSE} \cup (IF which \in Lies /\ n.lies < MaxLies THEN {TRUE} ELSE {})
Lied(lie) == IF lie THEN 1 ELSE 0
(* A drive with no FUA, or with none Linux uses, as any on SATA by default, *)
(* has it emulated: the write, then a flush of the whole cache. So a good   *)
(* one makes all that ended before durable; one that lies leaves the write  *)
(* in the cache; one refused fails the write, and may drop of the cache     *)
(* writes that had ended well (FuaFails). A configuration where such a      *)
(* flush may lie or fail is of such a drive; elsewhere the FUA is native,   *)
(* which has every state of an emulated one whose flushes are good.         *)
Entries == {"L", "T"}
FuaOf(S) == CASE S \subseteq Entries -> "pair" [] S \subseteq {"data"} -> "data"
              [] S \subseteq {"G1", "G2"} -> "log" [] OTHER -> "cancel"
Emulated == (Failing \cup Lies) \cap {"pair", "data", "log", "cancel", "other"} # {}
(* How the flush of an emulated FUA ends, said to have succeeded: "good";   *)
(* "lies"; or "gone", as the device lost its cache between the write and    *)
(* it, see CacheLost: nothing is left of the write nor of the cache. With    *)
(* data of X in that cache it is no other than CacheLost before the write.   *)
FuaEnds(which) ==
    {"good"} \cup (IF TRUE \notin CanLie(which) THEN {}
                   ELSE {"lies"} \cup (IF "cache" \in Lies /\ vol["data"] = None THEN {"gone"} ELSE {}))
Send(ws, fua, lost) ==
    \E end \in IF fua = {} THEN {"good"} ELSE FuaEnds(FuaOf(fua)) :
    LET kept == DOMAIN ws \ lost
        sure == IF end = "good" THEN kept \cap fua ELSE {}
        gone == IF end = "gone" THEN Places \ (ram.second \cup (DOMAIN ws \ fua)) ELSE {}
        flushed == IF Emulated /\ fua # {} /\ end = "good" THEN Places \ (kept \cup ram.second) ELSE {} IN
    /\ dev' = [x \in Places |-> IF x \in sure THEN ws[x] ELSE Landed(flushed)[x]]
    /\ vol' = [x \in Places |-> IF x \in gone THEN None ELSE IF x \in kept THEN (IF x \in sure THEN None ELSE ws[x])
                                ELSE IF x \in flushed THEN None ELSE vol[x]]
    /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost), !.cached = IF end = "gone" THEN NoVol ELSE Cached(ws, lost),
                      !.lies = @ + Lied(end # "good")]
Flushed ==
    /\ dev' = Landed(Places \ ram.second)
    /\ vol' = [x \in Places |-> IF x \in ram.second THEN vol[x] ELSE None]
    /\ UNCHANGED n
(* A flush that succeeds or says so: lying, it leaves the device as it was. *)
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
Moved(x, v, y) ==
    CASE y = "data" -> Bad
      [] y \in Pars -> Bad
      [] y \in Entries -> IF x \in Entries THEN v ELSE One(Foreign, 0)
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
            /\ n' = [n EXCEPT !.cached[x] = None, !.damage = @ + (IF y \in {"data"} \cup Pars THEN 1 ELSE 0)]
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

(* The flush after the writes ws with FUA refused, the FUA emulated: they   *)
(* fail, though each may be in the cache still, and the device may drop of  *)
(* it what a refused flush may, of writes that ended well before.           *)
FuaFails(which, ws, h) ==
    /\ which \in Failing /\ n.failures < MaxFailures
    /\ n' = [n EXCEPT !.failures = @ + 1, !.cached = [x \in Places |-> IF x \in DOMAIN ws THEN None ELSE @[x]]]
    /\ UNCHANGED dev
    /\ LET held == [x \in Places |-> IF x \in DOMAIN ws THEN ws[x] ELSE vol[x]] IN
       \E D \in SUBSET {x \in Expand(Dropping) : held[x] # None} :
         /\ vol' = [x \in Places |-> IF x \in D THEN None ELSE held[x]]
         /\ hist' = IF "data" \in D /\ vol["data"] # None THEN WriteLost(h, Before) ELSE h

(* The device loses its cache while the table runs, by its power, its       *)
(* firmware or a cable, or drops it as it refuses a flush to another user   *)
(* of it, and tells nobody: the next flush succeeds, as nothing is left.    *)
(* What had gone to the medium by then is Destage. A write with FUA in      *)
(* flight is sent again. One fault, counted with the lies.                  *)
CacheLost ==
    /\ Up /\ TRUE \in CanLie("cache")
    /\ LET gone == {x \in Places \ ram.second : vol[x] # None} IN
       /\ gone # {} \/ n.cached # NoVol
       /\ vol' = [x \in Places |-> IF x \in gone THEN None ELSE vol[x]]
       /\ hist' = IF "data" \in gone THEN WriteLost(hist, Before) ELSE hist
    /\ n' = [n EXCEPT !.lies = @ + 1, !.cached = NoVol]
    /\ UNCHANGED <<dev, ram>>

Idle == ram.pc = "idle"
Writable == ~ram.ro /\ ~ram.blocked /\ ~ram.shut
Writing == ram.pc \in {"pair", "lead", "trail", "last", "data"}

-----------------------------------------------------------------------------
(* A value read from the device, or rebuilt, passes by either CRC in force; *)
(* when X is fresh, written back since the last flush, by the new one only,  *)
(* as the one before accepts the data before a write the device lost or      *)
(* dropped (D51).                                                           *)
Fresh == ram.since /\ ~ram.unsure
Passes(v) == IF Fresh THEN v = ram.l /\ v # Empty ELSE v \in {ram.l, ram.t} \ {Empty}

(* The rebuild of X, with no parity entry pending: from the parity of new    *)
(* data while X is deferred, else from the parity. In a stripe marked the    *)
(* new CRC has to accept it, and be the only one in force or X fresh (D42,   *)
(* point 4): the parity may encode either version there, and a table that    *)
(* could not settle X, read only or shut, may have given the other (105).    *)
Solves == IF ram.new # None THEN {ram.new} ELSE {View(x) : x \in Pars}
Takes == {v \in Solves : IF ram.marked THEN v = ram.l /\ ram.l # Empty /\ (v = ram.t \/ Fresh) ELSE Passes(v)}
Solved == IF ram.l \in Takes THEN ram.l ELSE CHOOSE v \in Takes : TRUE
DataPasses == Passes(View("data"))
Rebuilds == ram.pent = None /\ ram.w.bit /\ ~DataPasses /\ Takes # {}
(* Two CRCs in force, after a crash or a restart amid a write back of X. *)
Unsettled == ram.w.bit /\ ~ram.since /\ ram.l # ram.t
(* The kept entries (D56) are to be written again by the next sync, before   *)
(* its first flush: a flush was refused, and may have dropped them. So may    *)
(* the one of an emulated FUA, so any write with FUA that fails counts as a   *)
(* refused flush, whatever it was for (AfterFua, 112), as the driver cannot   *)
(* ask whether the FUA is emulated: a device stacked on the drive hides it.  *)
(* So is a block of entries written with no FUA (D62, point 3).              *)
Refused(r) == [r EXCEPT !.redo = r.kept # None \/ r.pkept # None \/ r.loose, !.missed = FALSE]
Released(r) == [r EXCEPT !.kept = None, !.pkept = None]
AfterFua(r) == Refused(r)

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

(* A read of X with two CRCs in force waits for the settle, so that none     *)
(* gives one version after the other (94); a table read only or shut, which   *)
(* writes nothing (D53), keeps in RAM which one it gave.                      *)
Given(v) == IF Unsettled THEN [ram EXCEPT !.l = v, !.t = v] ELSE ram
ReadAbove ==
    /\ Up /\ ~Fixing /\ (ReadsInSync \/ Idle)
    /\ \/ ram.cache # None /\ hist' = Returned(hist, ram.cache) /\ UNCHANGED ram
       \/ ram.cache = None /\ ~ram.w.bit /\ hist' = Returned(hist, Zero) /\ UNCHANGED ram
       \/ ram.cache = None /\ ram.w.bit /\ ram.kept # None /\ hist' = Returned(hist, ram.kept) /\ UNCHANGED ram
       \/ /\ ram.cache = None /\ ram.w.bit /\ ram.kept = None /\ DataPasses /\ (Unsettled => ram.ro \/ ram.shut)
          /\ hist' = Returned(hist, View("data")) /\ ram' = Given(View("data"))
    /\ UNCHANGED <<dev, vol, n>>

(* A read that fails its CRC is rebuilt by the worker, and the value written *)
(* in place with FUA, with no CRC and no bit, but not by a table read only   *)
(* or shut, which give the value and write nothing (D53).                    *)
RebuildAbove ==
    /\ Idle /\ ram.cache = None /\ Rebuilds /\ (Unsettled => ram.ro \/ ram.shut)
    /\ hist' = Returned(hist, Solved)
    /\ IF ram.shut \/ ram.ro THEN UNCHANGED <<dev, vol, n>> /\ ram' = Given(Solved)
       ELSE /\ \E lost \in Lost([data |-> Solved]) : Send([data |-> Solved], {"data"}, lost)
            /\ ram' = [ram EXCEPT !.wrote = ram.ro]
RebuildRefused ==
    /\ Idle /\ ram.cache = None /\ Rebuilds /\ ~Unsettled /\ ~ram.shut /\ ~ram.ro
    /\ FuaFails("data", [data |-> Solved], Returned(hist, Solved))
    /\ ram' = AfterFua(ram)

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

(* The first copy refused: the block is to be written again, that copy     *)
(* first, before a write to the stripe.                                      *)
SetLogRefused ==
    /\ LogDue
    /\ FuaFails("log", [x \in {G(ram.g.first)} |-> Block(ram.g.gen + 1, TRUE)], hist)
    /\ ram' = [AfterFua(ram) EXCEPT !.g = Bit(@.gen + 1, TRUE, @.first, TRUE)]

(* The write of the other copy of the log ends. *)
LogSecond ==
    /\ Up /\ ram.second # {}
    /\ \E lie \in CanLie("log") :
         LET S == IF lie THEN {} ELSE IF Emulated THEN Places ELSE ram.second IN
         /\ dev' = Landed(S)
         /\ vol' = [x \in Places |-> IF x \in S THEN None ELSE vol[x]]
         /\ n' = [n EXCEPT !.lies = @ + Lied(lie)]
    /\ ram' = [ram EXCEPT !.second = {}]
    /\ UNCHANGED hist
(* Refused, the block is to be written again too, that copy first (D55).    *)
LogSecondRefused ==
    /\ Idle /\ ram.second # {}
    /\ FuaFails("log", [x \in ram.second |-> vol[x]], hist)
    /\ ram' = [AfterFua(ram) EXCEPT !.second = {}, !.g.dirty = TRUE, !.g.first = IF ram.second = {"G2"} THEN 2 ELSE 1]

(* X with two CRCs in force: its data read, or rebuilt, tells which one is   *)
(* right, and the pair gets that CRC alone, before a read of X returns or a  *)
(* resync takes X, but not by a table read only or shut (D53). First the     *)
(* data is written again in place with FUA: it may be in the cache of the    *)
(* device only, of a write it lost (102) or past a flush that lied (97).     *)
SettleDue == Unsettled /\ (DataPasses \/ Rebuilds)
SettleVal == IF DataPasses THEN View("data") ELSE Solved
Settles == Idle /\ SettleDue /\ ~ram.shut /\ ~ram.ro
Settle ==
    /\ Settles
    /\ \E lost \in Lost([data |-> SettleVal]) : Send([data |-> SettleVal], {"data"}, lost)
    /\ ram' = [ram EXCEPT !.pc = "settle", !.job = [kind |-> "settle", old |-> None, val |-> SettleVal, prev |-> SettleVal],
                          !.wrote = ram.ro]
    /\ UNCHANGED hist
(* Refused, it is tried again: RAM keeps both CRCs in force.                 *)
SettleRefused ==
    /\ Settles
    /\ FuaFails("data", [data |-> SettleVal], hist)
    /\ ram' = AfterFua(ram)
(* A write of the pair: the same entry in both copies, one generation. OfX:   *)
(* the entry of X as RAM has it, both CRCs with the mark that both count if  *)
(* X is not settled yet, for a write of the block that is not for X.         *)
Pair(e) == [x \in Entries |-> e]
OfX(gen) == E(ram.l, ram.t, Unsettled \/ (ram.since /\ ram.unsure), gen)
Written(r) == [r EXCEPT !.eg = @ + 1, !.ep = r.eg + 1, !.edirty = TRUE, !.owed = FALSE]
SettleWs == Pair(One(ram.job.val, ram.eg + 1))
SettlePair ==
    /\ ram.pc = "settle"
    /\ \E lost \in Lost(SettleWs) : Send(SettleWs, Entries, lost)
    /\ ram' = [Written(ram) EXCEPT !.pc = "idle", !.job = None, !.l = ram.job.val, !.t = ram.job.val, !.loose = FALSE]
    /\ UNCHANGED hist
SettlePairRefused ==
    /\ ram.pc = "settle"
    /\ FuaFails("pair", SettleWs, hist)
    /\ ram' = [AfterFua(ram) EXCEPT !.pc = "idle", !.job = None, !.eg = @ + 1, !.owed = TRUE]

(* A write back waits for a sync if X was written since the last flush, or   *)
(* its entries wait to be zeroed, or if its bit is clear while a clear is   *)
(* not durable (the barrier). Both marks stay until the last flush of a     *)
(* sync succeeds (D52).                                                     *)
NoBarrier == ~ram.since /\ ~ram.zero /\ (ram.w.bit \/ ~ram.clears)

(* The stripe cannot be updated by a delta: it is marked for its resync, and *)
(* the parity entry drops what it holds.                                     *)
Marked(r) == [r EXCEPT !.marked = TRUE, !.stuck = FALSE, !.pent = None]

(* Old data that fails its CRC is rebuilt and written in place with FUA      *)
(* before X is written back over it, as the parity that gives it is written  *)
(* over then (91).                                                           *)
Repairs == Idle /\ Writable /\ ram.cache # None /\ Rebuilds /\ ~Unsettled
Repair ==
    /\ Repairs
    /\ \E lost \in Lost([data |-> Solved]) : Send([data |-> Solved], {"data"}, lost)
    /\ UNCHANGED <<ram, hist>>
RepairRefused ==
    /\ Repairs
    /\ FuaFails("data", [data |-> Solved], hist)
    /\ ram' = AfterFua(ram)

(* The write back of X: by a stripe operation if the stripe is marked, with  *)
(* its parity deferred, or by read-modify-write, the old data read first and *)
(* verified. old: the value the delta, or the parity of new data, starts at;  *)
(* prev: the CRC in force before it. X with two is settled first, as the     *)
(* data that tells which one is right may be in the cache of the device only,*)
(* and a crash then leaves the data before that one, with no CRC (97).       *)
StartWriteBack(kind) ==
    /\ Idle /\ Writable /\ ram.cache # None /\ Known /\ NoBarrier
    /\ ~(ram.w.bit /\ Rebuilds) /\ ~SettleDue
    /\ CASE kind = "op" -> ram.marked
         [] kind = "defer" -> ~ram.marked /\ DeferMax > 0 /\ ram.pent = None
         [] kind = "rmw" -> ~ram.marked /\ ram.new = None
    /\ LET reads == ram.w.bit /\ (kind = "rmw" \/ (kind = "defer" /\ ram.new # None))
           old == IF reads THEN View("data") ELSE Zero IN
       ram' = IF reads /\ ~DataPasses THEN Marked(ram)
              ELSE [ram EXCEPT !.pc = "pair",
                               !.job = [kind |-> kind, batch |-> FALSE, old |-> old, val |-> ram.cache,
                                        prev |-> IF ram.w.bit THEN ram.l ELSE ram.cache],
                               !.marked = IF kind = "op" THEN FALSE ELSE @,
                               !.pent = IF kind = "op" THEN [whole |-> TRUE, old |-> Zero, val |-> ram.cache] ELSE @,
                               !.new = CASE kind = "op" -> None
                                         [] kind = "rmw" -> None
                                         [] kind = "defer" -> IF ram.new = None \/ ram.new = old THEN ram.cache
                                                              ELSE Garbage]
    /\ n' = [n EXCEPT !.blind = @ \/ (ram.w.bit /\ n.cached["data"] # None)]
    /\ UNCHANGED <<dev, vol, hist>>

(* The pair, both copies, then the data: a crash leaves no data without a    *)
(* CRC. With FUA, or, where the stripe is at rest, with none and a flush for  *)
(* the pairs of all that goes, of the parities too (PairFlush): nothing       *)
(* written since the last flush, no parity waiting, and the parities read and *)
(* good, as the new ones are computed before anything is written. Elsewhere a *)
(* first write back, its bit clear, needs no FUA and no order: until the bit  *)
(* is published nobody reads them.                                            *)
AtRest ==
    /\ ram.job.kind = "rmw" /\ ram.pent = None /\ ~ram.psince /\ \A x \in Pars : View(x) = ram.job.old
PairWs == Pair(E(ram.job.val, ram.job.prev, FALSE, ram.eg + 1))
PairWrite ==
    /\ ram.pc = "pair" /\ ~AtRest
    /\ \E lost \in Lost(PairWs) : Send(PairWs, IF ram.w.bit THEN Entries ELSE {}, lost)
    /\ ram' = [Written(ram) EXCEPT !.pc = "data", !.l = ram.job.val, !.t = ram.job.prev,
                                   !.held = Split /\ ram.job.kind # "defer", !.loose = ~ram.w.bit]
    /\ UNCHANGED hist
(* With no FUA: both copies and a flush, or at strict one, its flush, the   *)
(* other and its flush. Then one copy is read back, the other if the first  *)
(* does not show it: the device may have lost its cache before the flush,   *)
(* and new data would go over the CRC before (121). At strict each copy is  *)
(* read back after its own flush: the first gone with the cache, the second *)
(* lost by the device but still given by it, one read after both would tell *)
(* nothing (169). Not there, the pair goes again, once; not there again, or *)
(* a flush refused, the write back is given up as with a FUA refused.       *)
Part(S) == [x \in S |-> PairWs[x]]
LeadWrite ==
    /\ ram.pc = "pair" /\ AtRest
    /\ LET ws == Part(IF Split THEN {"L"} ELSE Entries) IN \E lost \in Lost(ws) : Send(ws, {}, lost)
    /\ ram' = [ram EXCEPT !.pc = "lead", !.job.batch = TRUE, !.loose = TRUE]
    /\ UNCHANGED hist
TrailWrite ==
    /\ ram.pc = "trail"
    /\ \E lost \in Lost(Part({"T"})) : Send(Part({"T"}), {}, lost)
    /\ ram' = [ram EXCEPT !.pc = "last"]
    /\ UNCHANGED hist
GivenUp(r) ==
    [Marked(r) EXCEPT !.pc = "idle", !.job = None, !.eg = @ + 1, !.l = r.job.val, !.t = r.job.prev, !.since = TRUE, !.unsure = TRUE, !.owed = TRUE]
Leading == ram.pc = "lead" /\ Split
Shown == IF Leading THEN View("L") = PairWs["L"] ELSE IF Split THEN View("T") = PairWs["T"] ELSE \E x \in Entries : View(x) = PairWs[x]
PairFlush ==
    /\ ram.pc \in {"lead", "last"}
    /\ \/ /\ Flush(IF ram.pc = "lead" THEN "lead" ELSE "trail")
          /\ ram' = CASE Leading /\ Shown -> [ram EXCEPT !.pc = "trail"]
                      [] ~Leading /\ Shown ->
                            [Written(ram) EXCEPT !.pc = "data", !.l = ram.job.val, !.t = ram.job.prev, !.held = Split,
                                                 !.loose = FALSE, !.missed = FALSE]
                      [] ~Shown /\ ~ram.missed -> [ram EXCEPT !.pc = "pair", !.missed = TRUE]
                      [] OTHER -> GivenUp(Refused(ram))
          /\ UNCHANGED hist
       \/ FlushFails("sync", hist) /\ ram' = GivenUp(Refused(ram))

(* Refused, the write back is given up and X stays in the cache, to be tried *)
(* again after a sync; its stripe is marked, and either CRC may be that of   *)
(* the data. The generation of this pair is not published, as the CRC before *)
(* would go out of force, until the pair is written again.                   *)
PairRefused ==
    /\ ram.pc = "pair" /\ ram.w.bit /\ ~AtRest
    /\ FuaFails("pair", PairWs, hist)
    /\ ram' = GivenUp(AfterFua(ram))

AddDelta(p, old, val) ==
    IF p = None THEN [whole |-> FALSE, old |-> old, val |-> val]
    ELSE IF p.val = old THEN [p EXCEPT !.val = val] ELSE [p EXCEPT !.val = Garbage]

DataWrite ==
    /\ ram.pc = "data"
    /\ \E lost \in Lost([data |-> ram.job.val]) :
         /\ Send([data |-> ram.job.val], {}, lost)
         /\ hist' = IF lost = {} THEN hist ELSE WriteLost(hist, IF ram.w.bit THEN View("data") ELSE Zero)
    /\ ram' = [ram EXCEPT !.pc = "idle", !.job = None, !.cache = None, !.since = TRUE, !.stuck = FALSE, !.kept = ram.job.val,
                          !.w = IF @.bit THEN @ ELSE [@ EXCEPT !.bit = TRUE, !.dirty = TRUE], !.first = ~ram.w.bit,
                          !.unsure = FALSE,
                          !.pent = IF ram.job.batch THEN [whole |-> TRUE, old |-> Zero, val |-> ram.job.val]
                                   ELSE IF ram.job.kind = "rmw" THEN AddDelta(@, ram.job.old, ram.job.val) ELSE @]

(* The write back of the parity entry, whole or by read-modify-write of the *)
(* parity; with a barrier of its own. A stripe operation writes it beside    *)
(* the data, once the pair of X is durable, as it may be all that gives the  *)
(* data before (104). A parity that fails its CRC, damaged (Bad), takes no  *)
(* delta; of two, one behind the other fails its own too. The change goes   *)
(* on the one that is good, which may be all that gives X, and then the     *)
(* stripe is marked for its resync (163, point 6 of D37). Where the pair    *)
(* went with no FUA it is whole, as the old ones were read before. At       *)
(* strict it waits until a flush has covered the data (held).               *)
BadPars == IF ram.pent.whole THEN {} ELSE {x \in Pars : View(x) = Bad \/ (Cardinality(Pars) > 1 /\ View(x) # ram.pent.old)}
ParityWs == [x \in Pars \ BadPars |-> IF ram.pent.whole \/ View(x) = ram.pent.old THEN ram.pent.val ELSE Garbage]
ParityWrite ==
    /\ ram.pent # None /\ ram.g.bit /\ Writable /\ ~ram.psince /\ ~ram.held
    /\ Idle \/ (ram.pc = "data" /\ ram.job.kind = "op")
    /\ IF BadPars = Pars THEN ram' = Marked(ram) /\ UNCHANGED <<dev, vol, n>>
       ELSE /\ \E lost \in Lost(ParityWs) : Send(ParityWs, {}, lost)
            /\ ram' = [IF BadPars = {} THEN ram ELSE Marked(ram) EXCEPT !.pent = None, !.psince = TRUE, !.pkept = ParityWs]
    /\ UNCHANGED hist

(* The resync: X read and verified, or zeros with its bit clear, or rebuilt  *)
(* and written in place with FUA; else the stripe is stuck until X is        *)
(* written. After a discard not before the clear of the bit is durable: the  *)
(* parity it writes over may be all that gives the data till then (91). That *)
(* it waits for a sync after a write back that failed (D66) is in Sync.tla:  *)
(* here only the pair may be refused, before the data is sent.               *)
Resyncs == Idle /\ Writable /\ ram.marked /\ ~ram.stuck /\ ~SettleDue /\ ~ram.clears
Resync ==
    /\ Resyncs
    /\ LET whole(v) == [ram EXCEPT !.marked = FALSE, !.new = None,
                                  !.pent = [whole |-> TRUE, old |-> Zero, val |-> v]] IN
       IF ~ram.w.bit THEN ram' = whole(Zero) /\ UNCHANGED <<dev, vol, n>>
       ELSE IF DataPasses THEN ram' = whole(View("data")) /\ UNCHANGED <<dev, vol, n>>
       ELSE IF Rebuilds
       THEN /\ ram' = whole(Solved)
            /\ \E lost \in Lost([data |-> Solved]) : Send([data |-> Solved], {"data"}, lost)
       ELSE ram' = [ram EXCEPT !.stuck = TRUE] /\ UNCHANGED <<dev, vol, n>>
    /\ UNCHANGED hist

ResyncRefused ==
    /\ Resyncs /\ ram.w.bit /\ ~DataPasses /\ Rebuilds
    /\ FuaFails("data", [data |-> Solved], hist)
    /\ ram' = [AfterFua(ram) EXCEPT !.marked = FALSE, !.new = None, !.pent = [whole |-> TRUE, old |-> Zero, val |-> Solved]]

(* A write with FUA of another chunk refused, amid a write back of X too, as  *)
(* several go at once: of X it takes only what the device drops, a pair that  *)
(* waits for its flush among it.                                              *)
OtherRefused ==
    /\ Idle \/ Writing
    /\ Writable /\ vol # NoVol
    /\ FuaFails("other", <<>>, hist)
    /\ ram' = AfterFua(ram)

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
              THEN [Marked(ram) EXCEPT !.disc = FALSE, !.cache = None, !.zero = TRUE, !.clears = TRUE,
                                       !.w = [@ EXCEPT !.bit = FALSE, !.dirty = TRUE], !.kept = None, !.first = FALSE]
              ELSE [ram EXCEPT !.disc = FALSE, !.cache = None, !.kept = None]
    /\ hist' = Stored(hist, Zero)
    /\ UNCHANGED <<dev, vol, n>>

-----------------------------------------------------------------------------
(* The sync: flush; the block of the bitmap of written chunks with the table *)
(* of generations published; flush; the flushes from above completed; the    *)
(* zeroed entries and the first copy of the log cleared; flush; the second   *)
(* copy of the log. X stays written since the last flush until the second    *)
(* flush succeeds, and its entries to be zeroed until the last one (D52). A  *)
(* flush from above does not wait for the resync of a discard.               *)
Drained == ram.cache = None /\ ~ram.disc /\ ram.pent = None /\ (ram.marked => ram.stuck \/ ram.clears)
Clearable == ram.g.bit /\ ~ram.marked /\ ram.pent = None /\ ram.new = None /\ ram.cache = None
             /\ ~(ram.disc /\ ram.w.bit)
SyncDue == ram.clears \/ ram.since \/ ram.zero \/ ram.w.dirty \/ ram.edirty \/ ram.g.dirty \/ Clearable \/ ram.owed \/ vol # NoVol

Failed(h) == IF ram.serving THEN Completed(h, FALSE) ELSE h

SyncStart ==
    /\ Idle /\ Writable /\ ram.second = {}
    /\ SyncDue \/ hist.flush # None \/ ram.redo
    /\ ram' = [ram EXCEPT !.pc = IF ram.redo \/ ram.owed THEN "redo" ELSE "flush1", !.serving = hist.flush # None /\ Drained]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* After a flush refused, the kept entries written again, the same data and *)
(* parity, before the first flush (D56), and the block of entries if it went *)
(* with no FUA (D62, point 3). A good flush lets them go. And after a write  *)
(* of the block that failed, though no flush was refused, the block alone, as *)
(* RAM has it, with the mark for a chunk in doubt (D61, point 10): it is on   *)
(* the device with a generation above the table, so both CRCs of every other  *)
(* chunk written since would stay in force there after this sync has settled   *)
(* them in RAM (152). Each time with a new generation, as two blocks of one *)
(* that differ, by a mark, could not be told apart. That a stripe given up  *)
(* is tried again once kept data or a kept parity goes so (159) is in       *)
(* Sync.tla: here only a write of X gives it up, and that waits for a good  *)
(* sync first.                                                              *)
SyncRedo ==
    /\ ram.pc = "redo"
    /\ LET all == ram.redo \/ ram.missed
           block == ram.owed \/ (all /\ ram.loose)
           places == (IF all /\ ram.kept # None THEN {"data"} ELSE {}) \cup (IF all /\ ram.pkept # None THEN DOMAIN ram.pkept ELSE {})
                     \cup (IF block THEN Entries ELSE {})
           ws == [x \in places |-> CASE x = "data" -> ram.kept
                                     [] x \in Pars -> ram.pkept[x]
                                     [] OTHER -> OfX(ram.eg + 1)] IN
       /\ Send(ws, {}, {})
       /\ ram' = [(IF block THEN Written(ram) ELSE ram) EXCEPT !.pc = "flush1", !.redo = FALSE, !.loose = block]
    /\ UNCHANGED hist

(* One copy of a block of entries that went with no FUA is read back after   *)
(* the first flush, the other if that one does not show it: the device may    *)
(* have lost its cache with nothing told (115), and the table would then make *)
(* every entry of the block stale, those of chunks at rest among them (121).  *)
(* With neither, what is kept goes again, as after a refused flush, once;     *)
(* then the sync fails, as with a publication that does not show (117). So    *)
(* are entries zeroed read back after the last flush: with neither copy there *)
(* the next sync writes them again. At the level strict all that was written  *)
(* since the last good flush is read back so, the data and the parities       *)
(* (point 2 of D63, 165).                                                     *)
IsPair == /\ ~ram.loose \/ \E x \in Entries : View(x).g = ram.eg /\ View(x).h = ram.eg
          /\ Split => /\ ram.kept # None => View("data") = ram.kept
                      /\ ram.pkept # None => \A x \in DOMAIN ram.pkept : View(x) = ram.pkept[x]
SyncFlush1 ==
    /\ ram.pc = "flush1"
    /\ \/ /\ IsPair /\ Flush("flush1")
          /\ ram' = [Released(ram) EXCEPT !.pc = "bits", !.psince = FALSE, !.loose = FALSE, !.held = FALSE, !.missed = FALSE]
          /\ UNCHANGED hist
       \/ /\ ~IsPair /\ ~ram.missed /\ Flush("flush1")
          /\ ram' = [ram EXCEPT !.pc = "redo", !.missed = TRUE]
          /\ UNCHANGED hist
       \/ /\ ~IsPair /\ ram.missed /\ Flush("flush1")
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE]
          /\ hist' = Failed(hist)
       \/ /\ FlushFails("sync", Failed(hist))
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE]

(* The rule of publication: the block of the bitmap of written chunks goes *)
(* with a new generation into every place of the group that does not hold  *)
(* the one last published whole, before the ack; the other group is left as *)
(* it is. The new generation is above any the device may hold, of the other *)
(* parity than the last published whole, so after a refused flush it goes   *)
(* into the same group again. While the parity of a write back of X is only *)
(* in RAM, a barrier's sync leaves X as the last publication had it: X       *)
(* stays fresh, its bit clear if this was its first write back, and the CRC  *)
(* before in force, as the data and the parity below may still be the ones   *)
(* it accepts (103). At the level strict it goes in two halves, all places  *)
(* of the group but the last and a flush, "split", then the last and the    *)
(* flush before the ack: one flush that lies leaves it durable by the ack   *)
(* (96, D60), also with a write of one place lost or a place that does not  *)
(* read later beside the lie, as one place alone in the first half would    *)
(* not (168).                                                               *)
NewGen(r) == LET g == r.wtop + 1 IN IF g % 2 # r.wgood % 2 THEN g ELSE g + 1
Held(r) == r.since /\ r.pent # None
PubEg(r) == IF Held(r) THEN r.tbl ELSE r.ep
PubBit(r) == r.w.bit /\ ~(Held(r) /\ r.first)
Publish(r) == [x \in Group(NewGen(r)) |-> TBlock(NewGen(r), PubBit(r), PubEg(r))]
FirstOf(gen) == Group(gen) \ {W(IF gen % 2 = 1 THEN Copies ELSE 2 * Copies)}
Half == Split /\ ~ram.half
FirstHalf(r) == LET all == Publish(r) IN IF Split THEN [x \in FirstOf(NewGen(r)) |-> all[x]] ELSE all
SyncBits ==
    /\ ram.pc = "bits"
    /\ IF ram.half
       THEN LET rest == [x \in Group(ram.w.gen) \ FirstOf(ram.w.gen) |-> TBlock(ram.w.gen, PubBit(ram), PubEg(ram))] IN
            /\ \E lost \in Lost(rest) : Send(rest, {}, lost)
            /\ ram' = [ram EXCEPT !.pc = "flush2"]
       ELSE IF IF Held(ram) THEN ram.w.dirty /\ ~ram.first ELSE ram.w.dirty \/ ram.edirty
       THEN /\ \E lost \in Lost(FirstHalf(ram)) : Send(FirstHalf(ram), {}, lost)
            /\ ram' = [ram EXCEPT !.pc = "flush2", !.sent = {"W"}, !.w.gen = NewGen(ram), !.wtop = NewGen(ram),
                                  !.w.dirty = TRUE, !.edirty = Held(ram) /\ @]
       ELSE ram' = [ram EXCEPT !.pc = "ack"] /\ UNCHANGED <<dev, vol, n>>
    /\ UNCHANGED hist

(* One place of the publication is read back after its flush, before the    *)
(* ack: the device may have lost its cache since the write, and the flush   *)
(* succeeds then with nothing left (115). One that does not read, or does   *)
(* not show the block, gives way to the next, as one is enough: a resume    *)
(* takes the block of the largest generation, even of one place. With none  *)
(* the block is published again, once; with none again the sync fails as by *)
(* a refused flush, so that no flush from above waits for ever (117). A lie *)
(* of the flush it does not see, as the cache gives the read (D54). What it *)
(* reads is the same before the flush and after it.                         *)
IsThere == \E x \in Group(ram.w.gen) : View(x) = TBlock(ram.w.gen, PubBit(ram), PubEg(ram))
SyncFlush2 ==
    /\ ram.pc = "flush2"
    /\ \/ /\ ~IsThere /\ ~ram.again /\ Flush(IF Half THEN "split" ELSE "flush2")
          /\ ram' = [ram EXCEPT !.pc = "bits", !.again = TRUE, !.half = FALSE]
          /\ UNCHANGED hist
       \/ /\ ~IsThere /\ ram.again /\ Flush(IF Half THEN "split" ELSE "flush2")
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE, !.sent = {}, !.again = FALSE, !.half = FALSE]
          /\ hist' = Failed(hist)
       \/ /\ IsThere /\ Half /\ Flush("split")
          /\ ram' = [ram EXCEPT !.pc = "bits", !.half = TRUE]
          /\ UNCHANGED hist
       \/ /\ IsThere /\ ~Half /\ Flush("flush2")
          /\ ram' = [Released(ram) EXCEPT !.pc = "ack", !.sent = {}, !.half = FALSE, !.psince = FALSE, !.w.dirty = FALSE, !.wgood = ram.w.gen,
                                           !.tbl = PubEg(ram), !.t = IF Fresh /\ ~Held(ram) THEN ram.l ELSE @,
                                           !.since = (ram.zero \/ Held(ram)) /\ @, !.first = Held(ram) /\ @,
                                           !.unsure = (ram.zero \/ Held(ram)) /\ @, !.again = FALSE]
          /\ hist' = IF ram.zero THEN hist ELSE SyncEnded(hist)
       \/ /\ FlushFails("sync", Failed(hist))
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE, !.sent = {}, !.again = FALSE, !.half = FALSE]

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
           ws == [x \in places |-> CASE x \in Entries -> One(Empty, ram.eg + 1)
                                     [] OTHER -> Block(ram.g.gen + 1, gbit)] IN
       /\ \E lost \in Lost(ws) : Send(ws, {}, lost)
       /\ ram' = [ram EXCEPT
            !.pc = IF places = {} THEN "idle" ELSE "flush3",
            !.l = IF ram.zero THEN Empty ELSE @,
            !.t = IF ram.zero THEN Empty ELSE @,
            !.eg = IF ram.zero THEN @ + 1 ELSE @,
            !.ep = IF ram.zero THEN ram.eg + 1 ELSE @,
            !.edirty = @ \/ ram.zero, !.loose = @ \/ ram.zero,
            !.since = (ram.zero \/ Held(ram)) /\ @, !.unsure = (ram.zero \/ Held(ram)) /\ @, !.zero = places # {} /\ @,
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
               /\ ram' = [Released(ram) EXCEPT !.pc = "idle", !.sent = {}, !.psince = FALSE, !.since = Held(ram), !.zero = FALSE,
                                     !.unsure = Held(ram) /\ @, !.loose = @ /\ ~IsPair,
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
         R \in SUBSET {x \in WPlaces : vol[x] \notin {None, dev[x]}},   \* torn over the same block it is that block
         tl \in {None} \cup TornOf("L"), tt \in {None} \cup TornOf("T") :
         dev' = [x \in Places |-> CASE x \in R \ S -> Bad
                                    [] x = "L" /\ tl # None -> tl
                                    [] x = "T" /\ tt # None -> tt
                                    [] OTHER -> Landed(S)[x]]
    /\ vol' = NoVol
    /\ ram' = Off("down")
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = PowerLost(hist)

(* A crash amid a write of the pair with FUA, which any of the writes ws may *)
(* have reached the medium of, each copy whole or torn by sectors; S: the    *)
(* writes in the cache of the device that it keeps.                          *)
Amid(ws, S) ==
    \E land \in [DOMAIN ws -> {"no", "whole"} \cup (IF TornEntries THEN {"mine", "others"} ELSE {})] :
        /\ \E x \in DOMAIN land : land[x] # "no"
        /\ dev' = [x \in Places |->
               IF x \notin DOMAIN ws THEN Landed(S)[x]
               ELSE CASE land[x] = "no" -> Landed(S)[x]
                      [] land[x] = "whole" -> ws[x]
                      [] land[x] = "mine" -> [ws[x] EXCEPT !.h = Landed(S)[x].h]
                      [] OTHER -> [Landed(S)[x] EXCEPT !.h = ws[x].h]]
CrashAmid ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ \E S \in SUBSET {x \in Places : vol[x] # None} :
         \/ ram.pc = "pair" /\ ram.w.bit /\ ~AtRest /\ Amid(PairWs, S)
         \/ ram.pc = "settle" /\ Amid(SettleWs, S)
    /\ vol' = NoVol
    /\ ram' = Off("down")
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = PowerLost(hist)

(* A change of another chunk of the same block, published by the same rule, *)
(* and a crash amid it: each place of its group torn, new, or as it was; X *)
(* keeps its bit in each. With X fresh, a flush refused before, or the block *)
(* of entries not read back, it goes only with the sync of X, see SyncBits.  *)
Neighbor ==
    /\ Idle /\ Writable /\ vol = NoVol /\ ~ram.w.dirty /\ ~ram.since /\ ~ram.redo /\ ~ram.loose /\ ~ram.owed /\ n.crashes < MaxCrashes
    /\ \E new \in SUBSET DOMAIN Publish(ram), torn \in SUBSET DOMAIN Publish(ram) :
         /\ new \cap torn = {} /\ new \cup torn # {}
         /\ dev' = [x \in Places |-> IF x \in new THEN Publish(ram)[x] ELSE IF x \in torn THEN Bad ELSE dev[x]]
    /\ UNCHANGED vol
    /\ ram' = Off("down")
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = PowerLost(hist)

(* A write of the pair for another chunk of the block of entries, from RAM, *)
(* and a crash amid it; the sector of X carries what RAM has for X, OfX.    *)
OfNeighbor == Pair(OfX(ram.eg + 1))
NeighborEntries ==
    /\ Idle /\ Writable /\ vol = NoVol /\ n.crashes < MaxCrashes
    /\ Amid(OfNeighbor, {})
    /\ UNCHANGED vol
    /\ ram' = Off("down")
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = PowerLost(hist)

(* The write back of another chunk of the block that fails: its pair is      *)
(* there, the block with the entry of X as RAM has it, its data was refused,  *)
(* so the generation is not published (152).                                  *)
NeighborFails ==
    /\ Idle /\ Writable /\ "neighbor" \in Failing /\ n.failures < MaxFailures
    /\ dev' = [x \in Places |-> IF x \in Entries THEN OfNeighbor[x] ELSE dev[x]]
    /\ vol' = [vol EXCEPT !["L"] = None, !["T"] = None]
    /\ ram' = [ram EXCEPT !.eg = @ + 1, !.owed = TRUE]
    /\ n' = [n EXCEPT !.failures = @ + 1, !.cached = [@ EXCEPT !["L"] = None, !["T"] = None]]
    /\ UNCHANGED hist

(* The same to its end, with the sync that publishes it: the table has the  *)
(* new generation, so the CRC before of X counts only by its mark. One of    *)
(* the writes from above, so that they end.                                  *)
NeighborSync ==
    /\ Idle /\ Writable /\ vol = NoVol /\ ram.second = {} /\ ram.cache = None /\ n.writes < MaxWrites
    /\ ~ram.since /\ ~ram.zero /\ ~ram.w.dirty
    /\ LET r == Written(ram) IN
       /\ dev' = [x \in Places |-> IF x \in Entries THEN OfNeighbor[x] ELSE IF x \in DOMAIN Publish(r) THEN Publish(r)[x] ELSE dev[x]]
       /\ ram' = [r EXCEPT !.edirty = FALSE, !.tbl = r.ep, !.w.gen = NewGen(r), !.wtop = NewGen(r), !.wgood = NewGen(r),
                         !.loose = FALSE]
    /\ n' = [n EXCEPT !.writes = @ + 1, !.cached = [@ EXCEPT !["L"] = None, !["T"] = None]]
    /\ UNCHANGED <<vol, hist>>

(* The host restarts, the device keeps its power and its cache. Of the      *)
(* writes under way, the last of a sync, those of a resume or the second    *)
(* copy of the log, any may not have been sent; and one with FUA may have   *)
(* come no further than the cache of the device (taken), either copy of the *)
(* pair, as may one that goes with no FUA; it is newer there than one of    *)
(* the same place the device lost before (160). What a read gives then,     *)
(* Resume tells.                                                            *)
UnderFua ==
    {<<>>} \cup (IF LogDue THEN {[x \in {G(ram.g.first)} |-> Block(ram.g.gen + 1, TRUE)]} ELSE {})
           \cup {[x \in S |-> PairWs[x]] :
                     S \in IF ram.pc = "pair" /\ AtRest THEN SUBSET (IF Split THEN {"L"} ELSE Entries) ELSE IF ram.pc = "trail" THEN SUBSET {"T"}
                           ELSE IF ram.pc = "pair" /\ ram.w.bit THEN SUBSET Entries ELSE {}}
           \cup {[x \in S |-> SettleWs[x]] : S \in IF ram.pc = "settle" THEN SUBSET Entries ELSE {}}
HostRestart ==
    /\ Up /\ n.restarts < MaxRestarts
    /\ \E unsent \in SUBSET (IF ram.pc \in {"flush2", "flush3", "fix2"} THEN {x \in Places : vol[x] # None} ELSE ram.second),
          taken \in UnderFua :
         /\ vol' = [x \in Places |-> IF x \in DOMAIN taken THEN taken[x] ELSE IF x \in unsent THEN None ELSE vol[x]]
         /\ n' = [n EXCEPT !.restarts = @ + 1, !.cached = [x \in Places |-> IF x \in DOMAIN taken THEN None ELSE @[x]]]
    /\ ram' = Off("off")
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
(* by the generation in the sector of X; of the others the newer decides     *)
(* alone, and the CRC before counts beside the new one while the table is    *)
(* below it, or the mark says so (D61). RAM writes the pair next above every  *)
(* generation the sectors of its copies show, but publishes for it the one   *)
(* the table has until it is written: a crash may have torn it or landed one  *)
(* copy, and a chunk of the block may still have two CRCs in force. A clear   *)
(* of the bit it reads counts as not durable until the first sync, as the     *)
(* flush of the resume may lie (97).                                          *)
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
               copies == {a \in {View("L"), View("T")} : a.g >= c.eg /\ a.v # Foreign}
               e == IF copies = {} THEN One(Foreign, 0) ELSE CHOOSE a \in copies : \A b \in copies : a.g >= b.g
               dl == e.v
               dt == IF e.g > c.eg \/ e.u THEN e.o ELSE e.v
               dd == View("data")
               given == IF ~c.bit THEN Zero ELSE IF dd \in {dl, dt} \ {Empty} THEN dd ELSE None
               (* what a read gives once the cache lets a write of the data the device lost go *)
               under == IF vol["data"] # None THEN vol["data"] ELSE dev["data"]
               below == IF n.cached["data"] # None /\ c.bit /\ under \in {dl, dt} \ {Empty} THEN under ELSE None IN
           /\ valid # {}
           /\ shut => ~w.dirty
           /\ ram' = [Start(dl, dt, w, g, ro, FALSE)
                      EXCEPT !.shut = shut, !.pc = IF w.dirty /\ ~shut THEN "fix" ELSE "idle",
                             !.wout = out \cap WPlaces, !.wmarks = marks,
                             !.eg = LET S == {Top(View("L")), Top(View("T")), c.eg} IN CHOOSE a \in S : \A b \in S : a >= b,
                             !.ep = c.eg, !.tbl = c.eg, !.clears = ~ro]
           /\ hist' = IF ram.pc = "off" THEN RamLost(hist, given, below) ELSE hist
        /\ n' = [n EXCEPT !.unread = @ + Cardinality(out), !.lies = @ + Lied(lie)]
Resume ==
    /\ ~Up
    /\ \E lie \in CanLie("open") :
         /\ Opened(FALSE, lie)
         /\ IF lie THEN UNCHANGED <<dev, vol>> ELSE dev' = Landed(Places) /\ vol' = NoVol
(* The writes of a resume, and their flush. A refused flush opens it again. *)
Mend(r) ==
    LET b == TBlock(r.w.gen, r.w.bit, r.tbl)
        same == {x \in Group(r.w.gen) : x \in r.wout \/ View(x) # b} IN
    [x \in same |-> b]
(* A cancel (D58): each place of the other group that did not read, or     *)
(* shows the mark T, gets T with FUA, then End with FUA, each waited for; a *)
(* place still showing T at the next resume gets both again.                *)
Cancels(r) == (r.wout \cup r.wmarks) \ Group(r.w.gen)
(* One of the places a resume has written is read back after the flush,     *)
(* before the table serves, as in a sync (point 3 of D63, 167): the place   *)
(* the block was taken from may be a write the device lost, given by its    *)
(* cache alone, and with the cache lost the flush succeeds with nothing     *)
(* left. One that was good before says nothing of those written. With none  *)
(* there the block goes again, once; with none again the resume opens       *)
(* again, as after a refused flush. A resume that fails has given nothing   *)
(* to anyone: the next one tells anew what a read gives.                    *)
FixShown == ram.sent = {} \/ \E x \in ram.sent : View(x) = TBlock(ram.w.gen, ram.w.bit, ram.tbl)
FixWrite ==
    \/ /\ ram.pc = "fix"
       /\ \E lost \in Lost(Mend(ram)) : Send(Mend(ram), {}, lost)
       /\ ram' = [ram EXCEPT !.pc = IF Cancels(ram) # {} THEN "fixT" ELSE "fix2", !.sent = DOMAIN Mend(ram)]
       /\ UNCHANGED hist
    \/ /\ ram.pc \in {"fixT", "fixE"}
       /\ LET ws == [x \in Cancels(ram) |-> IF ram.pc = "fixT" THEN TMark ELSE EndMark] IN
            \E lost \in Lost(ws) : Send(ws, DOMAIN ws, lost)
       /\ ram' = [ram EXCEPT !.pc = IF ram.pc = "fixT" THEN "fixE" ELSE "fix2"]
       /\ UNCHANGED hist
    \/ /\ ram.pc \in {"fixT", "fixE"}
       /\ FuaFails("cancel", [x \in Cancels(ram) |-> IF ram.pc = "fixT" THEN TMark ELSE EndMark], hist)
       /\ ram' = Off("off")
    \/ /\ ram.pc = "fix2"
       /\ \/ /\ FixShown /\ Flush("fix") /\ UNCHANGED hist
             /\ ram' = [ram EXCEPT !.pc = "idle", !.w.dirty = FALSE, !.wgood = ram.w.gen, !.missed = FALSE, !.sent = {}]
          \/ ~FixShown /\ ~ram.missed /\ Flush("fix") /\ ram' = [ram EXCEPT !.pc = "fix", !.missed = TRUE] /\ UNCHANGED hist
          \/ ~FixShown /\ ram.missed /\ Flush("fix") /\ ram' = Off("off") /\ UNCHANGED hist
          \/ FlushFails("open", hist) /\ ram' = Off("off")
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
    \/ SyncRedo \/ SetLog \/ LogSecond \/ Settle \/ SettlePair \/ Repair \/ PairWrite \/ DataWrite
    \/ LeadWrite \/ TrailWrite \/ PairFlush
    \/ RebuildRefused \/ SetLogRefused \/ LogSecondRefused \/ SettleRefused \/ SettlePairRefused \/ RepairRefused
    \/ PairRefused \/ ResyncRefused \/ OtherRefused \/ CacheLost
    \/ ParityWrite \/ Resync \/ CatchUp \/ Discard
    \/ \E kind \in {"op", "defer", "rmw"} : StartWriteBack(kind)
    \/ SyncStart \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3
    \/ Neighbor \/ NeighborEntries \/ NeighborFails \/ NeighborSync \/ CrashAmid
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
(* a bitmap that did not read: a CRC in force accepts what the device holds. *)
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
(* What is left of it since D61, 91: a write back of X began while the cache *)
(* of the device still gave the data of a write it had lost, so nothing      *)
(* showed that the old data was gone (n.blind, a ghost); a crash after its   *)
(* pair leaves X with two CRCs in force in a stripe marked, where point 4 of *)
(* D42 takes neither from the parity.                                       *)
AckedUnlessBlind == n.blind \/ AckedAvailable

(* X stranded, after one lost write and what comes after it: one CRC in     *)
(* force, and neither the data nor the parity is what it accepts, so nothing *)
(* gives X any more. No rule of a read helps then, only the order of the     *)
(* writes keeps from it: 102 to 104, and 91 by a discard.                    *)
Stranded ==
    /\ Idle /\ ram.pent = None /\ n.acked /\ OneFault /\ Below /\ ram.kept = None
    /\ ram.l = ram.t /\ ~DataPasses /\ ram.l \notin Solves
NotStranded == ~Stranded

(* The guarantees of the mechanisms to each other (D48), tried here at once  *)
(* before each gets a model of its own.                                      *)

(* The copies of the CRC: of the versions of X the device can still give, in *)
(* its place or by its parity, a read takes only one the contract allows. The *)
(* CRC before may accept another till the settle, but then nothing gives it. *)
CopiesSound ==
    Below => /\ DataPasses => View("data") \in Allowed(hist)
             /\ ram.pent = None => Takes \subseteq Allowed(hist)

(* The bitmap of written chunks: a clear bit only where zeros are allowed. *)
WrittenSound == Up /\ ram.cache = None /\ ~ram.w.bit => Zero \in Allowed(hist)

(* Where RAM has one CRC of X and owes no write of the block, a load, which   *)
(* goes by the newer copy, takes no other: X is settled on the device too,     *)
(* whatever became of a neighbour (152). Not asked with a write lost or        *)
(* unread, nor a flush that lied.                                              *)
SettledBelow ==
    Idle /\ ram.w.bit /\ ram.l = ram.t /\ ram.l # Empty /\ Writable /\ ~ram.since /\ ~ram.zero /\ ~ram.redo /\ ~ram.owed /\ ~ram.loose
      /\ n.losses = 0 /\ n.unread = 0 /\ n.lies = 0 =>
        LET copies == {a \in {View("L"), View("T")} : a.g >= ram.tbl /\ a.v # Foreign} IN
        \A e \in copies : (\A a \in copies : e.g >= a.g) => e.v = ram.l /\ (e.g > ram.tbl \/ e.u => e.o = ram.l)

(* The log: a stripe with its bit clear has the parity of its data. *)
LogSound ==
    Up /\ ~ram.g.bit /\ ram.pent = None /\ View("data") # Bad =>
        \A x \in Pars : View(x) \in {Bad, IF ram.w.bit THEN View("data") ELSE Zero}
=============================================================================
