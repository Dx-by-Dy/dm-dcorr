------------------------------- MODULE Copies -------------------------------
(***************************************************************************)
(* The model of the copies of the metadata (D48, D61): the CRCs of the     *)
(* chunks of one metadata block, in its leading and its trailing copy. The *)
(* two are written as a pair, at once, before the data of a write back, the*)
(* same in both: of each chunk its CRC and the one in force before it, and *)
(* one generation for the block, whose copy in the table, published by a   *)
(* sync, takes the CRC before out of force (D59). A write of the block     *)
(* writes the entries of all its chunks from RAM, which the slice of one   *)
(* chunk cannot show; with it the faults of a block: a copy that does not  *)
(* read, for a while or for good, a write that fails, one the device lost, *)
(* damage. Not in the driver yet: CopiesDriver.tla has what it does today, *)
(* for its traces.                                                         *)
(*                                                                         *)
(* The neighbours are any behaviour within their guarantees:               *)
(* - the bitmap of written chunks and the table, both in one block (D64):   *)
(*   after a crash the publication of the last sync, or the one a sync under *)
(*   way was writing (pubs); after a restart of the host the one the device  *)
(*   holds, its cache included (held);                                       *)
(* - the log: a stripe is marked at a resume unless a sync has found it    *)
(*   with nothing to wait for since the last write to it (clean);          *)
(* - the parity: in a stripe not marked it gives the last value written    *)
(*   back or verified (par), in one marked any value at all; that of a     *)
(*   write back may still be in RAM as a sync of a barrier comes, which    *)
(*   leaves the block as the last publication had it then (hold);          *)
(* - the sync: the order of its flushes, with the publication between them.*)
(* The chunks of one block lie in one column, so each is alone in its      *)
(* stripe here. The tombstone counts as zeros, as neither accepts data.    *)
(*                                                                         *)
(* A write without FUA completes into the volatile cache of the device,    *)
(* vol; a flush makes all of them durable, the device any of them when it  *)
(* likes, and a crash keeps any of them, each entry of a block for itself, *)
(* as each is in a sector with a generation of its own (101).              *)
(* A restart of the host with the device powered keeps them all, but those *)
(* under way, of which any may not have been sent. A write the device      *)
(* loses is said done and stays in its cache for reads, but never reaches  *)
(* the medium: the cache may let it go at any time, a crash does, a restart*)
(* of the host does not (n.cached).                                        *)
(* A write the device lost may land on another place when its cache lets   *)
(* it go, a misdirected write (the threat model, 2026-12-22): a block of   *)
(* entries tells which block it is, not which copy, as both hold the same, *)
(* so it is the block at the other copy too; it is garbage on the data of a*)
(* chunk, as data is at another chunk or at a copy, whose entries then     *)
(* accept nothing. On data it is damage too.                               *)
(* The device may lose its cache with nothing told, or the first flush of a *)
(* sync lie (Lying). A block written with no FUA is then lost whole, and    *)
(* the table would make stale the entries of all its chunks, also of those  *)
(* nobody wrote (121): so one copy of it is read back after a flush before  *)
(* its generation is published.                                             *)
(* The pair of chunks at rest goes with no FUA: both copies of the block, a  *)
(* flush for the pairs of all that goes, one copy read back, and only then   *)
(* the data; at the level strict a flush after each copy (Split). So a crash  *)
(* leaves no data with no CRC, and a cache lost before that flush is seen.   *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Chunks,         \* the chunks of the block, numbers
    Values,         \* what a write from above may write: model values
    Old,            \* the value of the chunks written and settled at the start
    Written,        \* those chunks
    Losing,         \* the writes the device may lose: of "data", "L", "T"
    Failing,        \* the requests that may fail: of "data", "L", "T", "flush", "last", the last flush of a
                    \* sync, "open", the flush of a resume, and the flush of an emulated FUA: "fua", after a write of
                    \* this block or of its data, and "other", after one elsewhere
    Dropping,       \* what a flush that fails may drop, some of one write or all: of "data", "L", "T"
    Unreading,      \* the copies of the block that may stop reading, and read again later: of "L", "T"
    Damaging,       \* what damage may hit: of "data", "L", "T"
    Misdirect,      \* where a write the device lost may land instead: of "data", "L", "T"
    Discards,       \* whether discards come from above
    Flushes,        \* whether flushes do
    MaxWrites, MaxCrashes, MaxRestarts, MaxLosses, MaxFailures, MaxUnread, MaxDamage,
    None, Empty, Bad    \* model values: nothing, a CRC no data has, damage

INSTANCE Contract

Zero == 0
Copy == {"L", "T"}
(* What a configuration puts others in place of: the flushes that may lie,  *)
(* "flush", the first of a sync, or "cache", which is none, the cache of    *)
(* the device lost with nothing told, or "lead" and "trail", those over the  *)
(* pair of a write back; and how often.                                      *)
Lying == {}
MaxLies == 0
(* Whether the pair of chunks at rest goes with FUA too, as it does in a     *)
(* stripe marked: for a drive on which that is cheaper than the flush.        *)
ByFua == FALSE
(* Whether the pair goes in two parts, as the level strict has it (D60): one  *)
(* copy of the block and a flush, "lead", then the other and another,         *)
(* "trail"; and the parity of any write back only once a flush has covered    *)
(* its data, so that two flushes stand between the block and the table that   *)
(* tells of it.                                                               *)
Split == FALSE
EitherFlush == {"lead", "trail", "flush"}
LeadLies == {"lead"}
LostCache == {"cache"}
FirstFlush == {"flush"}
OneLie == 1
TwoLies == 2
Yes == TRUE
Versions == Values \cup {Zero, Old}

VARIABLES
    dev,    \* what is durable: the data of each chunk, and in L and T the entry of each, see E
    vol,    \* what the volatile cache of the device holds beside it, or None
    out,    \* the copies of the block that do not read now
    ram,    \* what the driver holds, see Start
    env,    \* what the neighbours hold: pubs, held, clean, par
    n,      \* how often each fault came; cached: of each entry and the data of each chunk, a write the device
            \* lost that its cache still gives a read, or None
    hist    \* the history of the contract, of each chunk

vars == <<dev, vol, out, ram, env, n, hist>>

(* The entry of a chunk: its CRC, v, the one in force before it, o, and the *)
(* generation of its sector, g. o counts beside v while g is above the      *)
(* table, or while u says so: the block written for another chunk before    *)
(* this one is settled.                                                    *)
E(v, o, u, g) == [v |-> v, o |-> o, u |-> u, g |-> g]
One(v, g) == E(v, v, FALSE, g)
InForce(e, table) == {e.v} \cup (IF e.g > table \/ e.u THEN {e.o} ELSE {})

(* What a read gives: a write the device lost while its cache holds it,    *)
(* else what the cache holds, else the medium.                             *)
Below(x, c) == IF vol[x][c] # None THEN vol[x][c] ELSE dev[x][c]
View(x, c) == IF n.cached[x][c] # None THEN n.cached[x][c] ELSE Below(x, c)
NoBlock == [c \in Chunks |-> None]
NoVol == [x \in {"data", "L", "T"} |-> NoBlock]

(* Of the copies in S the entry that decides: the newer of those not below *)
(* the table, stale; with none, one that accepts nothing.                   *)
Decides(c, S, table) ==
    LET es == {e \in {View(x, c) : x \in S} \ {Bad} : e.g >= table} IN
    IF es = {} THEN One(Empty, 0) ELSE CHOOSE e \in es : \A d \in es : e.g >= d.g
(* The largest generation the device holds of the block, or its table gives, *)
(* as both copies may have been lost since. Of a copy that does not read the *)
(* driver does not know it, and starts from the clock instead, as with the   *)
(* log (D55).                                                               *)
Largest(r) ==
    LET all == {dev[x][c] : x \in Copy, c \in Chunks} \cup {vol[x][c] : x \in Copy, c \in Chunks}
               \cup {n.cached[x][c] : x \in Copy, c \in Chunks}
        gens == {r.tbl, r.pub} \cup {e.g : e \in all \ {None, Bad}} IN
    CHOOSE g \in gens : \A h \in gens : g >= h

(* The block as it is loaded: one image for the two copies, new and old, the *)
(* CRC of each chunk and the one in force before it, the same if it is      *)
(* settled. With neither copy read there is none. gave: what a table that   *)
(* could not settle a chunk gave a read, which stands over a load: only it   *)
(* passes then, but the block keeps both CRCs the entry has, as it is        *)
(* written for its neighbours too (111). A copy that does not read, or with *)
(* an entry damaged, counts as bad. Of a chunk                              *)
(* first written back whose pair, sent with no FUA, a refused flush may      *)
(* have dropped, an entry below the generation to publish is stale too: it  *)
(* may be of the data before a discard (106).                                *)
Load(r) ==
    LET e(c) == Decides(c, Copy \ out, IF c \in r.first THEN r.pub ELSE r.tbl)
        old(c) == IF e(c).g > r.tbl \/ e(c).u THEN e(c).o ELSE e(c).v IN
    [r EXCEPT !.new = [c \in Chunks |-> IF out = Copy THEN None ELSE e(c).v],
              !.old = [c \in Chunks |-> IF out = Copy THEN None ELSE old(c)],
              !.bad = out \cup {x \in Copy : \E c \in Chunks : View(x, c) = Bad}, !.gen = Largest(r)]

(* pc: what the sync is at; "down" after a crash, "off" after a restart of  *)
(* the host, "next" for a table that takes over the bitmap of another. gen: *)
(* the generation of the block last written; pub: the one a publication     *)
(* gives the table; tbl: the one the table has. bad: the copies that did    *)
(* not read or whose last write failed. since: the chunks written back      *)
(* since the last flush that a publication followed; failed: of them those  *)
(* whose write back failed, so either CRC may be that of their data; first: *)
(* of them those first written back, whose pair went with no FUA. loose:    *)
(* the block was last written with no FUA, for a first write back or to     *)
(* zero entries, and no flush has covered it; redo: a flush was refused     *)
(* since, which may have dropped it, and with it the generation of every    *)
(* chunk of the block, so it is written again before a publication gives    *)
(* that one (116); or a write of it failed. missed: after the first flush of this sync, or the flush  *)
(* over the pair of a write back, the block was in neither copy, and went     *)
(* again (121). wait: at the level strict the chunks written back whose data  *)
(* no flush has covered, so that their parity waits for one.                  *)
(* zero: the chunks whose entries a sync has to zero. hold:                  *)
(* this sync leaves the block as the last publication had it. bit: the      *)
(* chunks whose bit is set. clears: a clear of the bitmap is not durable    *)
(* yet. marked: the stripes that wait for their resync. cache: the data to  *)
(* write back. disc: the discards that wait. job: the write back or the     *)
(* settle under way. serving: the sync completes the flush from above.      *)
(* shut: the flushes of the resume were refused, so nothing is written      *)
(* until the next one; while the table is not up, that one of them was.     *)
(* took: the bitmap of a table shut is the one it took over with clears not *)
(* durable, not one it read.                                                *)
Start(bit, marked, clears, table) ==
    [pc |-> "idle", new |-> NoBlock, old |-> NoBlock, gen |-> 0, pub |-> table, tbl |-> table, bad |-> {},
     since |-> {}, failed |-> {}, first |-> {}, loose |-> FALSE, redo |-> FALSE, missed |-> FALSE, wait |-> {}, zero |-> {},
     hold |-> FALSE, gave |-> NoBlock,
     bit |-> bit, clears |-> clears, marked |-> marked, cache |-> NoBlock, disc |-> {}, job |-> None,
     serving |-> FALSE, shut |-> FALSE, took |-> FALSE]
(* What the next table takes over with the bitmap: the pin marks (D52), the *)
(* generation to publish, and what a table shut gave a read.                *)
Taking(r) ==
    [r EXCEPT !.since = ram.since, !.failed = ram.failed, !.first = ram.first, !.redo = ram.redo, !.zero = ram.zero,
              !.gave = ram.gave, !.loose = ram.loose, !.pub = IF ram.pub > @ THEN ram.pub ELSE @]

(* A publication: the chunks whose bit it has set, and the generation in its *)
(* table.                                                                    *)
Pub(bit, table) == [bit |-> bit, tbl |-> table]

Init ==
    LET value == [c \in Chunks |-> IF c \in Written THEN Old ELSE Zero]
        crc == [c \in Chunks |-> IF c \in Written THEN Old ELSE Empty]
        block == [c \in Chunks |-> One(crc[c], 0)] IN
    /\ dev = [data |-> value, L |-> block, T |-> block]
    /\ vol = NoVol
    /\ out = {}
    /\ ram = [Start(Written, {}, FALSE, 0) EXCEPT !.new = crc, !.old = crc]
    /\ env = [pubs |-> {Pub(Written, 0)}, held |-> Pub(Written, 0), clean |-> Chunks, par |-> value]
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, losses |-> 0, failures |-> 0, unread |-> 0, damage |-> 0, lies |-> 0,
            cached |-> NoVol]
    /\ hist = [c \in Chunks |-> NewHistory(value[c])]

-----------------------------------------------------------------------------
Up == ram.pc \notin {"down", "off", "next"}
Idle == ram.pc = "idle"
(* Whether the worker may start a write: not in a table shut, see Opened. *)
Works == Idle /\ ~ram.shut /\ ram.job = None
Under == IF ram.job = None THEN {} ELSE ram.job.chunks
At(steps) == IF ram.job = None THEN FALSE ELSE ram.job.step \in steps

(* How a request ends: "ok"; "lost", which the driver takes for ok; or      *)
(* "fails", and the device may hold the new or the old then.                *)
Ends(x) == {"ok"} \cup (IF x \in Losing /\ n.losses < MaxLosses THEN {"lost"} ELSE {})
                  \cup (IF x \in Failing /\ n.failures < MaxFailures THEN {"fails"} ELSE {})
Count(m, end) == CASE end = "ok" -> m
                   [] end = "lost" -> [m EXCEPT !.losses = @ + 1]
                   [] end = "fails" -> [m EXCEPT !.failures = @ + 1]

FlushOk ==
    /\ dev' = [x \in DOMAIN dev |-> [c \in Chunks |-> Below(x, c)]]
    /\ vol' = NoVol
    /\ UNCHANGED n
(* The first flush of a sync, said to have succeeded; lying, it leaves the  *)
(* cache as it was.                                                         *)
OkOrLies(which) ==
    \/ FlushOk
    \/ which \in Lying /\ n.lies < MaxLies /\ vol # NoVol /\ n' = [n EXCEPT !.lies = @ + 1] /\ UNCHANGED <<dev, vol>>
FirstOk == OkOrLies("flush")

(* The device writes some of its cache to the medium unasked, or lets a    *)
(* write it lost go from its cache, and a read gives what is below again.  *)
Destage ==
    /\ Up
    /\ \E x \in DOMAIN dev, c \in Chunks :
         \/ /\ vol[x][c] # None /\ dev' = [dev EXCEPT ![x][c] = vol[x][c]] /\ vol' = [vol EXCEPT ![x][c] = None]
            /\ UNCHANGED n
         \/ /\ n.cached[x][c] # None /\ n' = [n EXCEPT !.cached[x][c] = None]
            /\ UNCHANGED <<dev, vol>>
    /\ UNCHANGED <<out, ram, env, hist>>

(* A write the device lost lands misdirected when its cache lets it go,    *)
(* below what the cache holds for that place or over it.                    *)
Lands(y, d, v) == \/ dev' = [dev EXCEPT ![y][d] = v] /\ UNCHANGED vol
                  \/ vol' = [vol EXCEPT ![y][d] = v] /\ UNCHANGED dev
LandsBlock(y, b) == \/ dev' = [dev EXCEPT ![y] = b] /\ UNCHANGED vol
                    \/ vol' = [vol EXCEPT ![y] = b] /\ UNCHANGED dev
Misdirected ==
    /\ Up
    /\ \/ \E x \in Copy, y \in Misdirect :
            /\ y # x /\ \A c \in Chunks : n.cached[x][c] # None
            /\ n' = [n EXCEPT !.cached[x] = NoBlock, !.damage = @ + (IF y = "data" THEN 1 ELSE 0)]
            /\ IF y = "data" THEN \E d \in Chunks : Lands("data", d, Bad) ELSE LandsBlock(y, n.cached[x])
       \/ \E c \in Chunks, y \in Misdirect :
            /\ n.cached["data"][c] # None
            /\ n' = [n EXCEPT !.cached["data"][c] = None, !.damage = @ + (IF y = "data" THEN 1 ELSE 0)]
            /\ IF y = "data" THEN \E d \in Chunks \ {c} : Lands("data", d, Bad)
               ELSE LandsBlock(y, [d \in Chunks |-> Bad])
    /\ UNCHANGED <<out, ram, env, hist>>

(* A write the device lost, whose cache still gives it, is given no more once *)
(* a newer one of the same place is in the cache, as in now.                  *)
Newer(now) ==
    [n EXCEPT !.cached = [x \in DOMAIN vol |-> [c \in Chunks |-> IF now[x][c] \notin {None, vol[x][c]} THEN None ELSE @[x][c]]]]

(* A flush that fails leaves the cache of the device as it was, or without  *)
(* some of one write, or without any, as a drive may drop its whole cache   *)
(* (74), and the next flush then succeeds without it. A read gives then     *)
(* what it gave before: zeros for a chunk whose bit was clear, which is     *)
(* durable while its first data is in the cache. h: the history to go on    *)
(* from.                                                                    *)
Drops(held, gone, h) ==
    /\ vol' = [x \in DOMAIN vol |-> [c \in Chunks |-> IF c \in gone[x] THEN None ELSE held[x][c]]]
    /\ hist' = [c \in Chunks |-> IF c \in gone["data"] /\ vol["data"][c] # None
                                 THEN WriteLost(h[c], IF \A p \in env.pubs : c \notin p.bit THEN Zero ELSE dev["data"][c])
                                 ELSE h[c]]
(* held: the cache as the flush finds it.                                   *)
FailsWith(which, held, h) ==
    /\ "fails" \in Ends(which)
    /\ n' = Count(Newer(held), "fails")
    /\ UNCHANGED dev
    /\ LET In(x) == {c \in Chunks : held[x][c] # None} IN
       \/ vol' = held /\ hist' = h
       \/ \E x \in Dropping : \E S \in (SUBSET In(x)) \ {{}} : Drops(held, [y \in DOMAIN vol |-> IF y = x THEN S ELSE {}], h)
       \/ Drops(held, [y \in DOMAIN vol |-> IF y \in Dropping THEN In(y) ELSE {}], h)
FlushFails(which, h) == FailsWith(which, vol, h)
(* The device loses its cache while the table runs, and tells nobody (115). *)
CacheLost ==
    /\ Up /\ "cache" \in Lying /\ n.lies < MaxLies /\ vol # NoVol
    /\ Drops(vol, [x \in DOMAIN vol |-> {c \in Chunks : vol[x][c] # None}], hist)
    /\ n' = [n EXCEPT !.lies = @ + 1, !.cached = NoVol]
    /\ UNCHANGED <<dev, out, ram, env>>

(* A refused flush has the block written again by the next sync, if it went  *)
(* with no FUA, as it may have dropped it.                                  *)
Refused(r) == [r EXCEPT !.redo = @ \/ r.loose, !.missed = FALSE]
(* A drive with no FUA has it emulated, by a flush after the write, which    *)
(* may be refused: the write fails, though it may be in the cache still, and *)
(* the device may drop writes that ended well before. The driver cannot ask  *)
(* whether it is, as a device stacked on the drive says it has FUA, so it    *)
(* takes any write with FUA that fails for a refused flush, whatever it was   *)
(* for (112). Of the pair the copy said to be written does not count then, as *)
(* its own flush may have come after the one refused, which had dropped it    *)
(* (113): it is written again alone, and counts if that ends well, so that a  *)
(* copy that never takes a write does not stop those of the chunk.            *)
AfterFua(r) == Refused(r)

-----------------------------------------------------------------------------
(* What RAM says of a chunk. *)
Known == \A c \in Chunks : ram.new[c] # None
Fresh(c) == c \in ram.since \ ram.failed
Crcs(r, c) == (IF r.gave[c] # None THEN {r.gave[c]} ELSE IF c \in r.since \ r.failed THEN {r.new[c]}
               ELSE {r.new[c], r.old[c]}) \ {None, Empty}
(* Two CRCs in force, after a crash, a restart or a failed write back.     *)
Two(c) == c \in ram.bit \ Under /\ ~Fresh(c) /\ ram.new[c] # ram.old[c]
(* A value read or rebuilt passes by either CRC in force; of a fresh chunk  *)
(* by the new one only, which is that of what the device holds, as the one  *)
(* before accepts the data before a write the device lost (D51).            *)
Accepts(v, c) == v # Bad /\ v \in Crcs(ram, c)
Passes(c) == Accepts(View("data", c), c)
(* What a table that has just read the block gives a read of c, and what it *)
(* gives once the cache lets a lost write of its data go.                   *)
Reading(r, c) == IF View("data", c) \in Crcs(r, c) THEN View("data", c) ELSE None
ReadingBelow(r, c) == IF n.cached["data"][c] # None /\ Below("data", c) \in Crcs(r, c) THEN Below("data", c) ELSE None

(* The value a rebuild takes: from the parity, as a read takes it, see      *)
(* Accepts; in a stripe marked only the new CRC, and it has to be the only  *)
(* one in force or the chunk fresh (D42, point 4), with both copies of the  *)
(* block good, as one left alone may be the older.                          *)
Solves(c) == IF c \in ram.marked THEN Versions ELSE {env.par[c]}
Takes(v, c) ==
    IF c \in ram.marked
    THEN /\ ram.bad = {} /\ v # Empty
         /\ IF ram.gave[c] # None THEN v = ram.gave[c] ELSE v = ram.new[c] /\ (Fresh(c) \/ ram.old[c] = ram.new[c])
    ELSE Accepts(v, c)
Rebuilt(c) == {v \in Solves(c) : Takes(v, c)}

-----------------------------------------------------------------------------
(* A write of the pair from RAM: the block to both copies, the same in      *)
(* each, with the next generation, with or without FUA. A chunk with two    *)
(* CRCs in force carries both with the mark that both count, but for one    *)
(* fresh or under this write back, whose old one a publication is to take   *)
(* out of force. It repairs a copy that did not read. Each of the two       *)
(* writes ends for itself; one of them taken is enough to go on.            *)
BlockOf(r, gen) ==
    [c \in Chunks |-> E(r.new[c], r.old[c], r.new[c] # r.old[c] /\ c \notin (r.since \ r.failed) \cup Under, gen)]
Image(r) == BlockOf(r, r.gen + 1)
PairEnds ==
    {e \in [Copy -> {"ok", "lost", "fails"}] :
        /\ \A x \in Copy : e[x] \in Ends(x)
        /\ n.losses + Cardinality({x \in Copy : e[x] = "lost"}) <= MaxLosses
        /\ n.failures + Cardinality({x \in Copy : e[x] = "fails"}) <= MaxFailures}
NoneTaken(e) == \A x \in Copy : e[x] = "fails"
SendPair(block, fua, e) ==
    \E lands \in [Copy -> BOOLEAN] :
        /\ \A x \in Copy : (e[x] = "ok" => lands[x]) /\ (e[x] = "lost" => ~lands[x])
        /\ dev' = [x \in DOMAIN dev |-> IF x = "data" THEN dev[x] ELSE IF fua /\ lands[x] THEN block ELSE dev[x]]
        /\ vol' = [x \in DOMAIN vol |-> IF x = "data" THEN vol[x] ELSE IF ~lands[x] THEN vol[x]
                                        ELSE IF fua THEN NoBlock ELSE block]
        /\ out' = {x \in out : ~lands[x]}
        /\ n' = [n EXCEPT !.losses = @ + Cardinality({x \in Copy : e[x] = "lost"}),
                          !.failures = @ + Cardinality({x \in Copy : e[x] = "fails"}),
                          !.cached = [x \in DOMAIN @ |-> IF x = "data" THEN @[x] ELSE IF e[x] = "lost" THEN block ELSE NoBlock]]
(* Nothing looks at loose where no flush may be refused, nor the cache lost. *)
Refusable == Failing \cap {"flush", "last", "open", "fua", "other"} # {} \/ Lying # {}
Sent(r, fua, e) == [r EXCEPT !.gen = @ + 1, !.bad = {x \in Copy : e[x] = "fails"},
                              !.loose = IF NoneTaken(e) THEN @ ELSE ~fua /\ Refusable]
BothFail == [x \in Copy |-> "fails"]
WithPair(block) == [vol EXCEPT !["L"] = block, !["T"] = block]
(* Once what the block was written for has ended well a publication may     *)
(* have its generation.                                                     *)
Ripe(r) == [r EXCEPT !.pub = r.gen]

(* A write of the data of a chunk in place with FUA: a value rebuilt, or    *)
(* the one a settle found.                                                 *)
InPlace(c, v, end) ==
    /\ \E lands \in CASE end = "ok" -> {TRUE} [] end = "lost" -> {FALSE} [] end = "fails" -> BOOLEAN :
         /\ dev' = IF lands THEN [dev EXCEPT !["data"][c] = v] ELSE dev
         /\ vol' = IF lands THEN [vol EXCEPT !["data"][c] = None] ELSE vol
    /\ n' = Count([n EXCEPT !.cached["data"][c] = IF end = "lost" THEN v ELSE None], end)

-----------------------------------------------------------------------------
(* From above. *)
WriteAbove(c, v) ==
    /\ Up /\ ~ram.shut /\ (c \in Under => At({"settle"})) /\ n.writes < MaxWrites
    /\ ram' = [ram EXCEPT !.cache[c] = v]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = [hist EXCEPT ![c] = Stored(@, v)]
    /\ UNCHANGED <<dev, vol, out, env>>

DiscardAbove(c) ==
    /\ Discards /\ Up /\ ~ram.shut /\ c \notin ram.disc /\ n.writes < MaxWrites
    /\ ram' = [ram EXCEPT !.disc = @ \cup {c}]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ UNCHANGED <<dev, vol, out, env, hist>>

(* One flush from above, of all the chunks, at a time. *)
NoFlush == \A c \in Chunks : hist[c].flush = None
FlushAbove ==
    /\ Flushes /\ Up /\ NoFlush
    /\ hist' = [c \in Chunks |-> FlushSubmitted(hist[c])]
    /\ UNCHANGED <<dev, vol, out, ram, env, n>>

(* A read of a chunk with two CRCs in force waits for the settle, but in a  *)
(* table shut, which writes nothing and keeps in RAM which one it gave (94). *)
Given(c, v) == IF Two(c) THEN [ram EXCEPT !.gave[c] = v] ELSE ram
ReadAbove(c) ==
    /\ Up
    /\ \E v \in Versions \cup {Bad} :
         /\ \/ /\ ram.cache[c] # None /\ v = ram.cache[c] /\ UNCHANGED ram
            \/ /\ ram.cache[c] = None /\ c \notin ram.bit /\ v = Zero /\ UNCHANGED ram
            \/ /\ ram.cache[c] = None /\ c \in ram.bit \ Under /\ v = View("data", c) /\ Passes(c) /\ (Two(c) => ram.shut)
               /\ ram' = Given(c, v)
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
    /\ UNCHANGED <<dev, vol, out, env, n>>

(* A read that fails its CRC: the worker rebuilds it, and writes the value  *)
(* in place, with no CRC; a table shut only gives it to the read.           *)
RebuildAbove(c) ==
    /\ Idle /\ ram.job = None /\ ram.cache[c] = None /\ c \in ram.bit /\ ~Passes(c) /\ (Two(c) => ram.shut)
    /\ \E v \in Rebuilt(c) :
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
         /\ ram' = Given(c, v)
         /\ IF ram.shut THEN UNCHANGED <<dev, vol, n>> ELSE \E end \in Ends("data") : InPlace(c, v, end)
    /\ UNCHANGED <<out, env>>

InPlaceRefused(c) ==
    /\ Works /\ c \in ram.bit /\ ~Passes(c) /\ ~Two(c)
    /\ \E v \in Rebuilt(c) : FailsWith("fua", [vol EXCEPT !["data"][c] = v],
                                       IF ram.cache[c] = None THEN [hist EXCEPT ![c] = Returned(@, v)] ELSE hist)
    /\ ram' = AfterFua(ram)
    /\ UNCHANGED <<out, env>>
(* One elsewhere, also while a pair of this block waits for its flush.        *)
OtherRefused ==
    /\ Idle /\ ~ram.shut /\ vol # NoVol
    /\ FailsWith("other", vol, hist)
    /\ ram' = AfterFua(ram)
    /\ UNCHANGED <<out, env>>

-----------------------------------------------------------------------------
(* The area and its neighbours. *)

(* An area nobody holds is dropped, and read again when it is needed. Pin  *)
(* marks pin it, but in a table shut, which holds them in a record of the  *)
(* cache alone and takes them again with the area (D52).                    *)
LoadAgain ==
    /\ Up /\ ram.job = None /\ (ram.shut \/ (ram.since = {} /\ ram.zero = {}))
    /\ ram' = Load(ram)
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

(* The resync of a stripe marked: the chunk read and verified, once it is   *)
(* settled, or zeros, once the clear of its bit is durable.                    *)
Resync(c) ==
    /\ Works /\ c \in ram.marked
    /\ IF c \in ram.bit THEN Passes(c) /\ ~Two(c) ELSE ~ram.clears
    /\ env' = [env EXCEPT !.par[c] = IF c \in ram.bit THEN View("data", c) ELSE Zero]
    /\ ram' = [ram EXCEPT !.marked = @ \ {c}]
    /\ UNCHANGED <<dev, vol, out, n, hist>>

-----------------------------------------------------------------------------
SettleDue(c) == Two(c) /\ c \notin ram.since /\ (Passes(c) \/ Rebuilt(c) # {})
(* The settle of a chunk with two CRCs in force: what its data passes, or    *)
(* what a rebuild gives, is written again in place with FUA, as the data    *)
(* read may be in the cache of the device only (102), then the pair with    *)
(* that CRC alone. If neither copy takes it, RAM keeps which one it is.      *)
SettleData(c) ==
    /\ Works /\ Known /\ SettleDue(c)
    /\ \E v \in IF Passes(c) THEN {View("data", c)} ELSE Rebuilt(c), end \in Ends("data") :
         /\ InPlace(c, v, end)
         /\ ram' = IF end = "fails" THEN ram
                   ELSE [ram EXCEPT !.job = [chunks |-> {c}, step |-> "settle", fua |-> TRUE], !.new[c] = v, !.old[c] = v]
    /\ UNCHANGED <<out, env, hist>>
SettlePair ==
    /\ At({"settle"})
    /\ \E e \in PairEnds :
         /\ SendPair(Image(ram), TRUE, e)
         /\ LET r == [Sent(ram, TRUE, e) EXCEPT !.job = None,
                                          !.gave = [c \in Chunks |-> IF c \notin Under THEN @[c]
                                                                     ELSE IF NoneTaken(e) THEN ram.new[c] ELSE None]] IN
            ram' = IF NoneTaken(e) THEN [r EXCEPT !.redo = TRUE] ELSE Ripe(r)
    /\ UNCHANGED <<env, hist>>
SettleRefused(c) ==
    \/ /\ Works /\ Known /\ SettleDue(c)
       /\ \E v \in IF Passes(c) THEN {View("data", c)} ELSE Rebuilt(c) : FailsWith("fua", [vol EXCEPT !["data"][c] = v], hist)
       /\ ram' = AfterFua(ram)
       /\ UNCHANGED <<out, env>>
    \/ /\ At({"settle"}) /\ c \in Under
       /\ FailsWith("fua", WithPair(Image(ram)), hist)
       /\ ram' = AfterFua([Sent(ram, TRUE, BothFail) EXCEPT !.redo = TRUE, !.job = None, !.gave[c] = ram.new[c]])
       /\ UNCHANGED <<out, env>>

(* A write back of some chunks, a street, the one write back of the block   *)
(* at a time: none of them written since the last flush or with entries to  *)
(* zero (D52), none with its bit clear while a clear is not durable. The    *)
(* log has their stripes first. Old data that fails its CRC is rebuilt and  *)
(* written in place first (91), and a chunk with two CRCs in force settled, *)
(* as the data that tells which is right may be in the cache of the device  *)
(* only (97). The CRC before is the one in RAM; a first write back has none. *)
(* At rest are chunks of stripes not marked, their old data good: the new    *)
(* parities can be computed before anything is written, and their pairs go    *)
(* with these. In a stripe marked the pair goes with FUA.                      *)
Ready(c) == c \notin ram.since \cup ram.zero /\ (c \in ram.bit \/ ~ram.clears) /\ ~SettleDue(c)
Repair(c) ==
    /\ Works /\ Known /\ ram.cache[c] # None /\ c \in ram.bit /\ ~Passes(c) /\ ~Two(c)
    /\ \E v \in Rebuilt(c), end \in Ends("data") : InPlace(c, v, end)
    /\ UNCHANGED <<out, ram, env, hist>>
(* The CRC before of a rewrite: in RAM the new one, but where two are left   *)
(* in force, none of which a settle could take, the one its data passes.     *)
Prior(c) == IF Two(c) /\ View("data", c) \in {ram.new[c], ram.old[c]} THEN View("data", c) ELSE ram.new[c]
AtRest(S) == ~ByFua /\ S \cap ram.marked = {} /\ \A c \in S \cap ram.bit : Passes(c)
StartWriteBack(S) ==
    /\ Works /\ Known
    /\ \A c \in S : ram.cache[c] # None /\ Ready(c) /\ (c \in ram.bit => Passes(c) \/ Rebuilt(c) = {})
    /\ env' = [env EXCEPT !.clean = @ \ S]
    /\ ram' = [ram EXCEPT !.job = [chunks |-> S, step |-> IF AtRest(S) THEN "lead" ELSE "pair", fua |-> ~AtRest(S) /\ S \cap ram.bit # {}],
                          !.new = [c \in Chunks |-> IF c \in S THEN ram.cache[c] ELSE @[c]],
                          !.old = [c \in Chunks |-> IF c \notin S THEN @[c] ELSE IF c \in ram.bit THEN Prior(c) ELSE ram.cache[c]],
                          !.gave = [c \in Chunks |-> IF c \in S THEN None ELSE @[c]]]
    /\ UNCHANGED <<dev, vol, out, n, hist>>

(* A write back that failed leaves its chunks in the cache, to be tried     *)
(* again, its stripes marked, and their data the old or the new until a     *)
(* settle; the generation it wrote is not published, as the CRC before      *)
(* would go out of force, until the block is written again, with the mark.  *)
(* The next sync does that before anything else: the entries of the others  *)
(* written since stand in the block with that generation, above the table,   *)
(* and both their CRCs would stay in force after RAM has settled them.       *)
Fails(r, S) == [r EXCEPT !.redo = TRUE, !.job = None, !.since = @ \cup S, !.failed = @ \cup S, !.marked = @ \cup S]

(* The pair, with FUA; of first write backs only, their bits clear, without, *)
(* as nobody reads them until a sync publishes the bits.                      *)
PairWrite ==
    /\ At({"pair"})
    /\ \E e \in PairEnds :
         /\ SendPair(Image(ram), ram.job.fua, e)
         /\ ram' = IF NoneTaken(e) THEN Fails(Sent(ram, ram.job.fua, e), Under)
                   ELSE [Sent(ram, ram.job.fua, e) EXCEPT !.job.step = "data"]
    /\ UNCHANGED <<env, hist>>

(* The pair of chunks at rest, with no FUA: both copies, a flush, one copy     *)
(* read back, see IsBlock, and only then the data; at the level strict the     *)
(* leading copy, its flush, the trailing one, its flush. Not there, it goes    *)
(* again, once; not there again, a flush refused, or neither copy taken, the  *)
(* write back is given up, and no data has gone.                               *)
IsBlock == ~ram.loose \/ \E x \in Copy \ out : \A c \in Chunks : View(x, c) # Bad /\ View(x, c).g = ram.gen
SendCopy(x, end) ==
    /\ \E lands \in CASE end = "ok" -> {TRUE} [] end = "lost" -> {FALSE} [] end = "fails" -> BOOLEAN :
         /\ vol' = IF lands THEN [vol EXCEPT ![x] = Image(ram)] ELSE vol
         /\ out' = IF lands THEN out \ {x} ELSE out
    /\ n' = Count([n EXCEPT !.cached[x] = IF end = "lost" THEN Image(ram) ELSE NoBlock], end)
    /\ UNCHANGED dev
BadBy(x, end) == (ram.bad \ {x}) \cup (IF end = "fails" THEN {x} ELSE {})
LeadWrite ==
    /\ At({"lead"})
    /\ \/ Split /\ \E end \in Ends("L") :
            SendCopy("L", end) /\ ram' = [ram EXCEPT !.job.step = "flush", !.loose = Refusable, !.bad = BadBy("L", end)]
       \/ ~Split /\ \E e \in PairEnds :
            /\ SendPair(Image(ram), FALSE, e)
            /\ ram' = IF NoneTaken(e) THEN Fails(Sent(ram, FALSE, e), Under) ELSE [Sent(ram, FALSE, e) EXCEPT !.job.step = "flush"]
    /\ UNCHANGED <<env, hist>>
TrailWrite ==
    /\ At({"trail"})
    /\ \E end \in Ends("T") :
         /\ SendCopy("T", end)
         /\ LET r == [ram EXCEPT !.gen = @ + 1, !.bad = BadBy("T", end)] IN
            ram' = IF r.bad = Copy THEN Fails(r, Under) ELSE [r EXCEPT !.job.step = "last"]
    /\ UNCHANGED <<env, hist>>
Half == Split /\ At({"flush"})
(* At the level strict each copy is read back after its own flush, the one   *)
(* just flushed: with the cache lost before the first flush the leading copy *)
(* is gone, and the trailing one may be lost by the device and still given   *)
(* by its cache; before the second the leading one alone is on the medium,   *)
(* and the next fault may take that. Not one whose write was refused, or     *)
(* that does not read: the other has to be there then.                       *)
ShownAs(x, g) == \A c \in Chunks : View(x, c) # Bad /\ View(x, c).g = g
LeadThere == ~ram.loose \/ "L" \in ram.bad \cup out \/ ShownAs("L", ram.gen + 1)
LastThere == IF Split /\ ram.loose /\ "T" \notin ram.bad \cup out THEN ShownAs("T", ram.gen) ELSE IsBlock
PairFlush ==
    /\ At({"flush", "last"})
    /\ \/ /\ OkOrLies(IF At({"flush"}) THEN "lead" ELSE "trail") /\ UNCHANGED hist
          /\ ram' = IF Half /\ LeadThere THEN [ram EXCEPT !.job.step = "trail"]
                    ELSE IF Half /\ ram.missed THEN Fails(Refused([ram EXCEPT !.gen = @ + 1]), Under)
                    ELSE IF ~Half /\ LastThere THEN [ram EXCEPT !.job.step = "data", !.loose = FALSE, !.missed = FALSE]
                    ELSE IF ~ram.missed THEN [ram EXCEPT !.job.step = "lead", !.missed = TRUE]
                    ELSE Fails(Refused(ram), Under)
       \/ FlushFails("flush", hist) /\ ram' = Fails(Refused([ram EXCEPT !.gen = IF Half THEN @ + 1 ELSE @]), Under)
    /\ UNCHANGED <<out, env>>

PairRefused ==
    /\ At({"pair"}) /\ ram.job.fua
    /\ FailsWith("fua", WithPair(Image(ram)), hist)
    /\ LET r == AfterFua(Sent(ram, TRUE, BothFail)) IN ram' = Fails(r, Under) \/ ram' = [r EXCEPT !.job.step = "again"]
    /\ UNCHANGED <<out, env>>
PairAgain ==
    /\ At({"again"})
    /\ \E x \in Copy :
         /\ dev' = [dev EXCEPT ![x] = BlockOf(ram, ram.gen)]
         /\ vol' = [vol EXCEPT ![x] = NoBlock]
         /\ out' = out \ {x}
         /\ n' = [n EXCEPT !.cached[x] = NoBlock]
         /\ ram' = [ram EXCEPT !.job.step = "data", !.bad = Copy \ {x}, !.loose = FALSE]
    /\ UNCHANGED <<env, hist>>

(* What a read gave before the write back: zeros, whatever lies below, for  *)
(* a chunk whose bit was clear.                                             *)
Before(c) == IF c \in ram.bit THEN View("data", c) ELSE Zero

DataWrite ==
    /\ At({"data"})
    /\ LET S == ram.job.chunks IN
       \E end \in Ends("data") :
       \E landed \in CASE end = "ok" -> {S}
                       [] end = "lost" -> {S \ {c} : c \in S}
                       [] end = "fails" -> SUBSET S :
         /\ vol' = [vol EXCEPT !["data"] = [c \in Chunks |-> IF c \in landed THEN ram.cache[c] ELSE @[c]]]
         /\ LET waits == IF Split THEN S ELSE {} IN   \* at the level strict every parity waits for a flush after the data
            /\ ram' = IF end = "fails" THEN Fails(ram, S)
                      ELSE [Ripe(ram) EXCEPT !.job = None, !.since = @ \cup S, !.bit = @ \cup S, !.first = @ \cup (S \ ram.bit),
                                             !.cache = [c \in Chunks |-> IF c \in S THEN None ELSE @[c]], !.wait = @ \cup waits]
            /\ env' = [env EXCEPT !.par = [c \in Chunks |-> IF c \in S /\ end # "fails" THEN ram.cache[c] ELSE @[c]]]
         /\ hist' = [c \in Chunks |-> IF end = "lost" /\ c \in S \ landed THEN WriteLost(hist[c], Before(c))
                                      ELSE hist[c]]
         /\ n' = Count([n EXCEPT !.cached["data"] = [c \in Chunks |-> IF c \notin S THEN @[c]
                                                                    ELSE IF end = "lost" /\ c \notin landed THEN ram.cache[c]
                                                                    ELSE None]], end)
    /\ UNCHANGED <<dev, out>>

(* A discard drops the data in the cache; of a chunk written it clears the  *)
(* bit in RAM, and has the next sync zero the entries. The parity entry of its *)
(* stripe goes before that (D51), so at the level strict it waits with it.      *)
Discard(c) ==
    /\ Idle /\ ram.job = None /\ c \in ram.disc /\ (c \in ram.bit => c \notin ram.wait)
    /\ ram' = IF c \in ram.bit
              THEN [ram EXCEPT !.disc = @ \ {c}, !.cache[c] = None, !.bit = @ \ {c}, !.clears = TRUE,
                               !.zero = @ \cup {c}, !.marked = @ \cup {c}, !.first = @ \ {c}, !.gave[c] = None]
              ELSE [ram EXCEPT !.disc = @ \ {c}, !.cache[c] = None]
    /\ env' = IF c \in ram.bit THEN [env EXCEPT !.clean = @ \ {c}] ELSE env
    /\ hist' = [hist EXCEPT ![c] = Stored(@, Zero)]
    /\ UNCHANGED <<dev, vol, out, n>>

-----------------------------------------------------------------------------
(* The sync, as the copies see it (D54, D61): a flush; the bits and the     *)
(* table published, a flush, which may fail; the flushes from above         *)
(* completed; the entries of the chunks discarded zeroed in both copies and *)
(* the bits of the log cleared; the last flush. With nothing to publish     *)
(* there is no second flush, and with nothing sent after it no last one.    *)
Drained == ram.cache = NoBlock /\ ram.disc = {}
Dirty == \E p \in env.pubs : p.bit # ram.bit
SyncDue == ram.clears \/ ram.since # {} \/ ram.zero # {} \/ Dirty \/ ram.pub # ram.tbl \/ vol # NoVol \/ ~NoFlush
Answer(ok) == IF ram.serving THEN [c \in Chunks |-> Completed(hist[c], ok)] ELSE hist
Ended(h) == [c \in Chunks |-> SyncEnded(h[c])]

(* It is due for a block that only waits to be written again, too: else that  *)
(* would wait for other work, with both CRCs of a chunk in force on the       *)
(* device where RAM has one (156). It completes no flush from above while a   *)
(* chunk waits for its settle whose version a table shut gave a read: that    *)
(* may be in the cache of the device only, a write it lost, and after a crash *)
(* the version before would be read with no error, though the flush was       *)
(* acknowledged.                                                              *)
SyncStart ==
    /\ Works /\ (SyncDue \/ ram.redo)
    /\ ram' = [ram EXCEPT !.pc = IF ram.redo THEN "redo" ELSE "flush", !.serving = ~NoFlush /\ Drained /\ ram.wait = {} /\ \A c \in Chunks : ram.gave[c] = None \/ ~SettleDue(c)]
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

(* The block, if it went with no FUA, written again after a refused flush,  *)
(* or if a write of it failed, with the mark for the chunks in doubt,       *)
(* or as neither copy showed it, with no FUA; if neither copy takes it, the  *)
(* sync ends there.                                                          *)
SyncRedo ==
    /\ ram.pc = "redo"
    /\ \E e \in PairEnds :
         /\ SendPair(Image(ram), FALSE, e)
         /\ IF NoneTaken(e) THEN ram' = [Sent(ram, FALSE, e) EXCEPT !.pc = "idle", !.serving = FALSE] /\ hist' = Answer(FALSE)
            ELSE ram' = [Ripe(Sent(ram, FALSE, e)) EXCEPT !.pc = "flush", !.redo = FALSE] /\ UNCHANGED hist
    /\ UNCHANGED env

(* What the publication gives: of a sync that holds the block, as a parity   *)
(* entry of the stripe of one of its chunks is still in RAM only (103, 154),  *)
(* what the last one gave, and the bits of its first write backs clear.       *)
Coming(h) == IF h THEN Pub(ram.bit \ ram.first, ram.tbl) ELSE Pub(ram.bit, ram.pub)
(* What RAM makes of p, once it is durable; the same if it was already.     *)
Has(r, p) ==
    LET q == [r EXCEPT !.pc = "zero", !.serving = FALSE, !.clears = FALSE, !.tbl = p.tbl, !.hold = FALSE] IN
    IF r.hold THEN q
    ELSE [q EXCEPT !.old = [c \in Chunks |-> IF Fresh(c) THEN r.new[c] ELSE @[c]],
                   !.since = @ \cap r.zero, !.failed = @ \cap r.zero, !.first = {}]
(* One copy of a block that went with no FUA is read back after the flush    *)
(* before its generation is published, the other if that one does not read   *)
(* or show it (121). With neither it goes again, once; then the sync fails.  *)
(* At the level strict the parity of a write back goes once this flush has    *)
(* covered its data, so the sync holds the block as the last publication had  *)
(* it. The next table has no such parity: its stripes are marked, and their    *)
(* parity is computed anew.                                                    *)
SyncFlush ==
    /\ ram.pc = "flush"
    /\ \/ /\ IsBlock /\ FirstOk
          /\ \E h \in IF ram.wait # {} THEN {TRUE} ELSE {FALSE} \cup (IF ram.since # {} /\ ~ram.serving THEN {TRUE} ELSE {}) :
               LET r == [ram EXCEPT !.pc = "bits", !.hold = h, !.loose = FALSE, !.missed = FALSE, !.wait = {}] IN
               IF env.pubs = {Coming(h)}
               THEN ram' = Has(r, Coming(h)) /\ hist' = Answer(TRUE) /\ UNCHANGED env
               ELSE ram' = r /\ env' = [env EXCEPT !.pubs = {env.held, Coming(h)}] /\ UNCHANGED hist
       \/ ~IsBlock /\ ~ram.missed /\ FirstOk /\ ram' = [ram EXCEPT !.pc = "redo", !.missed = TRUE] /\ UNCHANGED <<env, hist>>
       \/ /\ ~IsBlock /\ ram.missed /\ FirstOk
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE]
          /\ hist' = Answer(FALSE) /\ UNCHANGED env
       \/ /\ FlushFails("flush", Answer(FALSE))
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE]
          /\ UNCHANGED env
    /\ UNCHANGED out

(* The flush after the publication. Once it succeeds the chunks of the      *)
(* block are no longer fresh, and the CRC before of each written back since *)
(* is out of force; one whose write back failed keeps both. Refused, it may  *)
(* have dropped the publication too.                                         *)
SyncBits ==
    /\ ram.pc = "bits"
    /\ LET p == Coming(ram.hold) IN
       \/ /\ FlushOk
          /\ env' = [env EXCEPT !.pubs = {p}, !.held = p]
          /\ ram' = Has(ram, p)
          /\ hist' = Answer(TRUE)
       \/ /\ FlushFails("flush", Answer(FALSE))
          /\ ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE, !.hold = FALSE]
          /\ \/ env' = [env EXCEPT !.held = p]
             \/ Dropping # {} /\ UNCHANGED env
    /\ UNCHANGED out

(* The entries of the chunks discarded, zeroed in both copies. The marks    *)
(* stay until the last flush (D52), and the next sync zeroes them again.    *)
(* The log clears the bits of the stripes that wait for nothing beside it.   *)
(* With neither to send the sync ends here.                                  *)
Zeroes == ram.zero # {} /\ Known
Cleared == env.clean \cup {c \in Chunks \ ram.since : c \notin ram.marked /\ ram.cache[c] = None}
Unpinned(r) == [r EXCEPT !.pc = "idle", !.since = @ \ r.zero, !.failed = @ \ r.zero, !.zero = {}]
SyncZero ==
    /\ ram.pc = "zero"
    /\ IF Zeroes
       THEN LET r == [ram EXCEPT !.new = [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE @[c]],
                                 !.old = [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE @[c]]] IN
            \E e \in PairEnds :
              /\ SendPair(Image(r), FALSE, e)
              /\ ram' = [IF NoneTaken(e) THEN [Sent(r, FALSE, e) EXCEPT !.redo = TRUE] ELSE Ripe(Sent(r, FALSE, e)) EXCEPT !.pc = "last"]
       ELSE ram' = (IF Cleared = env.clean THEN Unpinned(ram) ELSE [ram EXCEPT !.pc = "last"]) /\ UNCHANGED <<dev, vol, out, n>>
    /\ env' = [env EXCEPT !.clean = Cleared]
    /\ hist' = IF Zeroes \/ Cleared # env.clean THEN hist ELSE Ended(hist)

(* The marks of the entries zeroed go once the last flush succeeds (D52);   *)
(* one copy of the block is read back then too, and if neither shows it the *)
(* next sync writes it again (121). One owed already, as neither copy took   *)
(* the zeroed entries, stays owed (152).                                     *)
SyncLast ==
    /\ ram.pc = "last"
    /\ \/ /\ FlushOk /\ hist' = Ended(hist)
          /\ ram' = [Unpinned(ram) EXCEPT !.loose = ~IsBlock, !.redo = @ \/ ~IsBlock]
       \/ FlushFails("last", Ended(hist)) /\ ram' = [Refused(ram) EXCEPT !.pc = "idle"]
    /\ UNCHANGED <<out, env>>

-----------------------------------------------------------------------------
(* Faults. *)
Damage(x, c) ==
    /\ Up /\ n.damage < MaxDamage /\ vol[x][c] = None /\ dev[x][c] # Bad /\ (\E p \in env.pubs : c \in p.bit)
    /\ dev' = [dev EXCEPT ![x][c] = Bad]
    /\ n' = [n EXCEPT !.damage = @ + 1]
    /\ UNCHANGED <<vol, out, ram, env, hist>>

StopsReading(x) ==
    /\ Up /\ x \notin out /\ n.unread < MaxUnread
    /\ out' = out \cup {x}
    /\ n' = [n EXCEPT !.unread = @ + 1]
    /\ UNCHANGED <<dev, vol, ram, env, hist>>
Reads(x) ==
    /\ Up /\ x \in out
    /\ out' = out \ {x}
    /\ UNCHANGED <<dev, vol, ram, env, n, hist>>

(* A crash keeps any of the writes in the cache of the device, and of the   *)
(* entries of a pair under way, in either copy.                             *)
Crash ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ LET pair == At({"pair", "settle"}) /\ ram.job.fua
           sent(x, c) == IF x \in Copy /\ pair THEN Image(ram)[c]
                         ELSE IF x \in Copy /\ At({"again"}) THEN BlockOf(ram, ram.gen)[c] ELSE vol[x][c] IN
       \E kept \in [DOMAIN dev -> SUBSET Chunks] :
         /\ \A x \in DOMAIN dev : \A c \in kept[x] : sent(x, c) # None
         /\ dev' = [x \in DOMAIN dev |-> [c \in Chunks |-> IF c \in kept[x] THEN sent(x, c) ELSE dev[x][c]]]
    /\ vol' = NoVol
    /\ ram' = [Start({}, {}, FALSE, 0) EXCEPT !.pc = "down"]
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = [c \in Chunks |-> PowerLost(hist[c])]
    /\ UNCHANGED <<out, env>>

(* The host restarts, the device keeps its power and its cache. The last    *)
(* writes of a sync may not have been sent, the publication as a whole (D64), *)
(* and of a pair or of the data of a write back under way any may            *)
(* have come as far as the cache, also with FUA. What a read gives then,    *)
(* Resume tells.                                                            *)
HostRestart ==
    /\ Up /\ n.restarts < MaxRestarts
    /\ \E unsent \in SUBSET (IF ram.pc = "last" /\ Zeroes THEN Copy ELSE {}),
          taken \in SUBSET (IF At({"pair", "settle", "again"}) \/ ram.pc = "redo" THEN Copy
                           ELSE IF At({"lead"}) THEN (IF Split THEN {"L"} ELSE Copy) ELSE IF At({"trail"}) THEN {"T"} ELSE {}),
          data \in SUBSET (IF At({"data"}) THEN Under ELSE {}) :
         vol' = [x \in DOMAIN vol |->
                    IF x \in taken THEN (IF At({"again"}) THEN BlockOf(ram, ram.gen) ELSE Image(ram)) ELSE IF x \in unsent THEN NoBlock
                    ELSE IF x = "data" THEN [c \in Chunks |-> IF c \in data THEN ram.cache[c] ELSE vol[x][c]] ELSE vol[x]]
    /\ ram' = [Start({}, {}, FALSE, 0) EXCEPT !.pc = "off"]
    /\ n' = [Newer(vol') EXCEPT !.restarts = @ + 1]
    /\ IF ram.pc # "bits" THEN UNCHANGED env
       ELSE \E p \in {env.held, Coming(ram.hold)} : env' = [env EXCEPT !.held = p]
    /\ UNCHANGED <<dev, out, hist>>

(* A table at its resume flushes the device before it reads anything (D50). *)
(* Refused, the flush is sent again; after some refusals, any number here,  *)
(* the table is shut until the next resume: it reads, and writes nothing.   *)
(* A clear of a bit it reads counts as not durable until the first sync, as  *)
(* the flush may lie (97).                                                   *)
Opened(bit, table, shut) ==
    /\ ram' = [Load(Taking(Start(bit, Chunks \ env.clean, TRUE, table))) EXCEPT
                  !.shut = shut, !.took = shut /\ ram.pc = "next" /\ ram.clears, !.loose = shut /\ @]
    /\ hist' = IF ram.pc # "off" THEN hist
               ELSE [c \in Chunks |-> RamLost(hist[c], IF c \notin bit THEN Zero ELSE Reading(ram', c),
                                              IF c \notin bit THEN None ELSE ReadingBelow(ram', c))]
    /\ UNCHANGED out
(* The bits and the table a table starts with. The first resume writes the  *)
(* block it chose again before it serves (D57), so they are durable then.   *)
Settled(p) == env' = [env EXCEPT !.pubs = {p}, !.held = p]
Published == CASE ram.pc = "down" -> env.pubs [] ram.pc = "off" -> {env.held} [] ram.pc = "next" -> {Pub(ram.bit, ram.tbl)}
Resume ==
    /\ ~Up
    /\ \E p \in Published :
         /\ Opened(p.bit, p.tbl, FALSE)
         /\ IF ram.pc = "next" THEN Settled(env.held) ELSE Settled(p)
    /\ FlushOk
ResumeRefused == ~Up /\ FlushFails("open", hist) /\ ram' = [ram EXCEPT !.shut = TRUE] /\ UNCHANGED <<out, env>>
ResumeShut ==
    /\ ~Up /\ ram.shut
    /\ \E p \in Published :
         Opened(p.bit, p.tbl, TRUE) /\ (IF ram.pc = "down" THEN Settled(p) ELSE UNCHANGED env)
    /\ UNCHANGED <<dev, vol, n>>

(* A suspend whose sync failed, and the next table: the area goes, its pin  *)
(* marks are handed over, the bitmap is taken over and its clears count as  *)
(* not durable (D27, D52). One shut is opened as a new table by the next    *)
(* resume, but for a bitmap and what it took over with it.                  *)
Follows(clears) == [Taking(Start(ram.bit, {}, clears, ram.tbl)) EXCEPT !.pc = "next"]
Reload ==
    /\ Works /\ Drained
    /\ FlushFails("flush", [c \in Chunks |-> Completed(hist[c], FALSE)])
    /\ ram' = Refused(Follows(Dirty))
    /\ UNCHANGED <<out, env>>
Reopen ==
    /\ Up /\ ram.shut
    /\ ram' = IF ram.took THEN Follows(TRUE) ELSE [Taking(Start({}, {}, FALSE, 0)) EXCEPT !.pc = "off"]
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

-----------------------------------------------------------------------------
(* Once nothing is left to do, the state repeats: no deadlock. *)
Next ==
    \/ \E c \in Chunks : \/ \E v \in Values : WriteAbove(c, v)
                         \/ DiscardAbove(c) \/ ReadAbove(c) \/ RebuildAbove(c) \/ Resync(c) \/ Discard(c)
                         \/ SettleData(c) \/ Repair(c) \/ InPlaceRefused(c) \/ SettleRefused(c)
                         \/ \E x \in Damaging : Damage(x, c)
    \/ \E S \in (SUBSET Chunks) \ {{}} : StartWriteBack(S)
    \/ \E x \in Copy : Reads(x)
    \/ \E x \in Unreading : StopsReading(x)
    \/ CacheLost \/ FlushAbove \/ LoadAgain \/ SettlePair \/ LeadWrite \/ TrailWrite \/ PairFlush \/ PairWrite \/ PairRefused \/ PairAgain \/ OtherRefused \/ DataWrite
    \/ SyncStart \/ SyncRedo \/ SyncFlush \/ SyncBits \/ SyncZero \/ SyncLast
    \/ Destage \/ Misdirected \/ Crash \/ HostRestart \/ Resume \/ ResumeRefused \/ ResumeShut \/ Reload \/ Reopen
    \/ UNCHANGED vars

-----------------------------------------------------------------------------
(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == \A c \in Chunks : NoSilentIn(hist[c])

(* Whether a read from above of c goes to the device now. *)
OnDevice(c) == Up /\ ram.cache[c] = None /\ c \in ram.bit

(* The guarantee of the copies to the others (D48): of the versions of a    *)
(* chunk the device can still give, in its place or by its parity, a read   *)
(* takes only one the contract allows.                                      *)
CopiesSound ==
    \A c \in Chunks : OnDevice(c) =>
        /\ Passes(c) => View("data", c) \in Allowed(hist[c])
        /\ ~Passes(c) => Rebuilt(c) \subseteq Allowed(hist[c])

(* A chunk is never left with no CRC of its data, also where the device lost *)
(* one write of a copy (83, 92): once the copies that do not read read       *)
(* again, what a resume would take from them accepts what the device holds,  *)
(* whichever publication is durable; or RAM does.                            *)
Held(c) == {v \in Versions : \A p \in env.pubs : v \in InForce(Decides(c, Copy, p.tbl), p.tbl)}
Whole == n.damage = 0 /\ (n.losses = 0 \/ (n.losses = 1 /\ "data" \notin Losing))
Kept == Whole => \A c \in Chunks : OnDevice(c) => View("data", c) \in Held(c) \cup Crcs(ram, c)
(* The same of a chunk nobody has written, whatever came to the others of its *)
(* block, a cache lost with nothing told among it (121).                     *)
KeptAtRest ==
    Whole => \A c \in Written : OnDevice(c) /\ hist[c].can = {Old} /\ View("data", c) = Old => Old \in Held(c) \cup Crcs(ram, c)

(* The same of a chunk whose data is still that of the start, also where a   *)
(* suspend failed and another table took over. That one has the kept entries  *)
(* too (D65), but they are not in this model, so here it lets go of what was  *)
(* written since the last good flush, and Kept fails.                         *)
KeptOld == Whole => \A c \in Written : OnDevice(c) /\ View("data", c) = Old => Old \in Held(c) \cup Crcs(ram, c)

(* What RAM holds for settled is so on the device: where it has one CRC of a *)
(* chunk, and no write of the block is owed, a load takes no other,           *)
(* whichever publication is durable.                                         *)
SettledBelow ==
    Whole /\ n.unread = 0 /\ Idle /\ ram.job = None /\ ~ram.shut /\ ~ram.redo =>
        \A c \in ram.bit \ ram.since : ram.new[c] = ram.old[c] /\ ram.new[c] # None /\ ram.gave[c] = None =>
            \A p \in env.pubs : InForce(Decides(c, Copy, p.tbl), p.tbl) \subseteq {ram.new[c]}

(* And its read does not fail while a copy on the device accepts its data,  *)
(* once the worker has tried again a read that came during a sync.          *)
Served == Whole /\ n.unread = 0 /\ Idle => \A c \in Chunks : OnDevice(c) /\ View("data", c) \in Held(c) => Passes(c)

(* The values are alike, so a configuration may take them for one another,  *)
(* and the chunks too where all of them were written before or none, as     *)
(* model values there.                                                      *)
(* Only Decides could tell them apart, between two copies of one generation *)
(* that differ: there are none.                                            *)
Symmetry == Permutations(Values)
Alike == Permutations(Values) \cup Permutations(Chunks)
NoTie ==
    \A c \in Chunks :
        LET l == View("L", c)
            t == View("T", c)
        IN  Bad \notin {l, t} /\ l.g = t.g => l = t
=============================================================================
