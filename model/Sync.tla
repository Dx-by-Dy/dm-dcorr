-------------------------------- MODULE Sync --------------------------------
(***************************************************************************)
(* The model of the sync (D48): the order in which the writes of every     *)
(* mechanism become durable, with both copies of a CRC before the data     *)
(* (D61), which the driver does not do yet, over one stripe of data members*)
(* and a parity. The slice has one chunk, so what one member does to another is  *)
(* here: a pass of the worker for a flush from above, with syncs of        *)
(* barriers and of crowded areas amid it, the parity of the stripe written *)
(* after its data, and a stripe operation that reads the other members     *)
(* between two syncs.                                                      *)
(*                                                                         *)
(* The neighbours are their guarantees:                                    *)
(* - the bitmaps: a bit is on the device once its first copy is, the bit   *)
(*   of a stripe before the first write to it (W, G);                      *)
(* - the copies: both hold the same, so here is one entry of each member,  *)
(*   E, durable before the data of a write back; it has the CRC before too, *)
(*   in force while its generation is above that of the table, X, which a   *)
(*   sync publishes with the bits; how the two copies may differ is in      *)
(*   Copies.tla and the slice;                                             *)
(* - the parity: a delta on an old parity that its CRC accepts, or whole   *)
(*   from members that pass theirs; the parity is the members it encodes,  *)
(*   and a rebuild gives what the arithmetic of m = 1, the XOR, gives from  *)
(*   it, also where the others are no longer what it encodes.               *)
(* The parity of one member may be deferred, D = m = 1 (D39): the parity of *)
(* new data in RAM, the catch-up, and a rebuild of the deferred member from *)
(* it; the guard of a group after an error is left out, so a member may be *)
(* deferred whatever came before. The tombstone counts as zeros.           *)
(*                                                                         *)
(* A write without FUA completes into the volatile cache of the device,    *)
(* vol; a flush makes all of them durable, the device any of them when it  *)
(* likes, and a crash keeps any of them. A write back is one step, the     *)
(* entry with FUA and then the data: a crash that keeps the first alone is *)
(* a crash between the two; the parity always comes after it, so 104 is    *)
(* the slice's. A restart of the host with the device  *)
(* powered leaves its cache, but for what of the last batch was not sent.   *)
(* A write the device loses is said done and stays in its cache for reads,  *)
(* but never reaches the medium: the cache may let it go at any time, a     *)
(* crash does, a restart of the host does not (n.cached).                   *)
(* A write the device lost may land on another place when its cache lets   *)
(* it go, a misdirected write (the threat model, 2026-12-22): on the data   *)
(* of another member it fails its CRC, on the parity the parity fails its  *)
(* own, so it is damage there too.                                         *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Chunks,         \* the data members of the stripe
    Values,         \* what a write from above may write: of 1..3
    Old,            \* the value of the members written and settled at the start, of 1..3 too
    Written,        \* those members
    Failing,        \* the requests that may fail: of "data", "flush", "last", the last flush of a sync, "open", the
                    \* flush of a resume, and the flush of an emulated FUA: "fua", of this stripe, and "other"
    Dropping,       \* what a flush that fails may drop from the cache of the device, one: of "data", "par", "E"
    Losing,         \* the writes the device may lose: of "data", "par"
    Lying,          \* the flushes that may succeed with nothing made durable: "open", "flush1" to "flush3"; and
                    \* "cache", which is none: the device loses its cache while the table runs, and tells nobody
    Misdirect,      \* where a write the device lost may land instead: of "data", another member, and "par"
    Discards,       \* whether discards come from above
    Flushes,        \* whether flushes do
    Rewrites,       \* whether a write comes over an entry that failed before its pass has completed the flush
    Defers,         \* whether a write back may defer the parity of its member
    LetGo,          \* whether the kept entries may be let go after refused flushes, as after the third in a row (D56)
    MaxWrites, MaxCrashes, MaxRestarts, MaxFailures, MaxLosses, MaxDamage, MaxLies,
    None, Empty, Garbage, Bad   \* model values: nothing, a CRC no data has, a member a wrong parity encodes, damage

INSTANCE Contract

Zero == 0

VARIABLES
    dev,    \* what is durable: of each member its data, its entry E, see P, its bit W and its generation X in the table,
            \* both in one block of the header, which nothing parts (D64); the parity, as the value of each member it
            \* encodes; the bit G of the stripe in the log
    vol,    \* what the volatile cache of the device holds over it, or None
    ram,    \* what the driver holds, see Start
    n,      \* how often each fault came; exposed: a member not deferred was not what its leading copy accepts
            \* while another was deferred, beyond the protection of m - D = 0 (D39), see Given; cached: of the
            \* data of each member and of the parity, a write the device lost that its cache still gives a read
    hist    \* the history of the contract, of each member

vars == <<dev, vol, ram, n, hist>>

All(x) == [c \in Chunks |-> x]
NoVol == [data |-> All(None), E |-> All(None), W |-> All(None), X |-> All(None), par |-> None, G |-> None]
(* An entry: the CRC, v, the one in force before it, o, as the values they  *)
(* accept, and the generation. What RAM takes from it under the table x.    *)
P(v, o, g) == [v |-> v, o |-> o, g |-> g]
NewOf(e, x) == IF e.g < x THEN Empty ELSE e.v
OldOf(e, x) == IF e.g < x THEN Empty ELSE IF e.g > x THEN e.o ELSE e.v
InForce(e, x) == {NewOf(e, x), OldOf(e, x)} \ {Empty}
Max(a, b) == IF a > b THEN a ELSE b
(* What a read gives: a write the device lost while its cache holds it,    *)
(* else what the cache holds, else the medium. ParCache: what a flush or a *)
(* crash may make durable of the parity.                                   *)
Data(c) == IF n.cached.data[c] # None THEN n.cached.data[c] ELSE IF vol.data[c] # None THEN vol.data[c] ELSE dev.data[c]
ParCache == IF vol.par # None THEN vol.par ELSE dev.par
Par == IF n.cached.par # None THEN n.cached.par ELSE ParCache

(* pc: what the sync is at; "down" after a crash, "off" after a restart of   *)
(* the host. L, T: of each member its CRC and the one in force before it.   *)
(* eg: the generation of its entry last written, ep: the one to publish,    *)
(* tbl: the one the table has. first: the members first written back, their *)
(* entry sent with no FUA. bit: the members whose bit is set, dirty: their block is to be  *)
(* written. log: the bit of the stripe, relog: its block is to be written.   *)
(* marked, stuck: the stripe waits for its resync, or cannot be recomputed.  *)
(* cache: the data to write back. since: the members written back since the  *)
(* last flush, unsure: of them those whose write back failed. zero: those    *)
(* whose entries a sync has to zero; clears: a clear is not durable yet.     *)
(* pent: the parity entry, see Delta. parity: what the last write of the     *)
(* parity wrote, or None, psince: since the last flush. taken: the pass of   *)
(* the worker has a flush from above, due: the members it has still to write *)
(* back, failed: those that failed, erred: that one did, whatever came over *)
(* it since; broken: a sync amid it failed, so that it ends with what is    *)
(* left undone. serving: the sync completes that flush.                     *)
(* misled: it completed one with success though an entry had failed. shut,   *)
(* own: see Opens; shut, while the table is not up: one refused already.     *)
(* defer: the member deferred, or None; nent: the parity of new data, which  *)
(* encodes the deferred member alone, so its value. ending: the pass is that *)
(* of a suspend, which catches the stripe up. kept: the data of each member *)
(* written back since the last good flush, pkept: the parity, ram.parity,   *)
(* the kept entries (D56); redo: a flush was refused since, so the next     *)
(* sync writes them again before its first flush.                           *)
Start(L, T, bit, log) ==
    [pc |-> "idle", L |-> L, T |-> T, eg |-> All(0), ep |-> All(0), tbl |-> All(0), first |-> {}, bit |-> bit, dirty |-> FALSE, log |-> log, relog |-> FALSE, marked |-> log,
     stuck |-> FALSE, cache |-> All(None), since |-> {}, unsure |-> {}, zero |-> {}, clears |-> FALSE,
     pent |-> None, parity |-> None, psince |-> FALSE, taken |-> FALSE, broken |-> FALSE, due |-> {},
     failed |-> {}, erred |-> FALSE, serving |-> FALSE, misled |-> FALSE, shut |-> FALSE, own |-> FALSE,
     defer |-> None, nent |-> None, ending |-> FALSE, kept |-> All(None), pkept |-> FALSE, redo |-> FALSE,
     again |-> FALSE]

Init ==
    LET value == [c \in Chunks |-> IF c \in Written THEN Old ELSE Zero]
        crc == [c \in Chunks |-> IF c \in Written THEN Old ELSE Empty] IN
    /\ dev = [data |-> value, E |-> [c \in Chunks |-> P(crc[c], crc[c], 0)], W |-> [c \in Chunks |-> c \in Written],
              X |-> All(0), par |-> value, G |-> FALSE]
    /\ vol = NoVol
    /\ ram = [Start(crc, crc, Written, FALSE) EXCEPT !.own = TRUE]
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, failures |-> 0, losses |-> 0, damage |-> 0, lies |-> 0,
            exposed |-> FALSE, cached |-> [data |-> All(None), par |-> None]]
    /\ hist = [c \in Chunks |-> NewHistory(value[c])]

-----------------------------------------------------------------------------
Known == ram.log /\ ~ram.relog

(* How a write ends: "ok"; "lost", which the driver takes for ok; "fails". *)
Ends(x) == {"ok"} \cup (IF x \in Losing /\ n.losses < MaxLosses THEN {"lost"} ELSE {})
                  \cup (IF x \in Failing /\ n.failures < MaxFailures THEN {"fails"} ELSE {})
Count(end) == CASE end = "ok" -> n
                [] end = "lost" -> [n EXCEPT !.losses = @ + 1]
                [] end = "fails" -> [n EXCEPT !.failures = @ + 1]

Over(new, old) == [c \in Chunks |-> IF new[c] # None THEN new[c] ELSE old[c]]
(* A flush that succeeds, at the step which; one that lies leaves the cache *)
(* as it was, for the next flush or a crash.                                *)
FlushOk(which) ==
    \/ which \in Lying /\ n.lies < MaxLies /\ vol # NoVol /\ n' = [n EXCEPT !.lies = @ + 1] /\ UNCHANGED <<dev, vol>>
    \/ /\ dev' = [data |-> Over(vol.data, dev.data), E |-> Over(vol.E, dev.E), W |-> Over(vol.W, dev.W),
                  X |-> Over(vol.X, dev.X), par |-> ParCache, G |-> IF vol.G # None THEN vol.G ELSE dev.G]
       /\ vol' = NoVol
       /\ UNCHANGED n

(* Whether a fault to member c leaves it beyond the protection: another one *)
(* is deferred.                                                             *)
Exposes(c) == ram.defer \notin {None, c}

(* The device writes some of its cache to the medium unasked, so that a     *)
(* write over one not flushed may leave the first, the second or neither.   *)
(* Or it lets a write it lost go from its cache, and a read gives what is   *)
(* below again: a fault to that member from here, beyond the protection if  *)
(* another is deferred.                                                     *)
Destage ==
    /\ \/ /\ \/ \E c \in Chunks, x \in {"data", "E"} :
                  vol[x][c] # None /\ dev' = [dev EXCEPT ![x][c] = vol[x][c]] /\ vol' = [vol EXCEPT ![x][c] = None]
             \/ /\ vol.W # All(None) /\ dev' = [dev EXCEPT !.W = vol.W, !.X = vol.X]
                /\ vol' = [vol EXCEPT !.W = All(None), !.X = All(None)]
             \/ \E x \in {"par", "G"} :
                  vol[x] # None /\ dev' = [dev EXCEPT ![x] = vol[x]] /\ vol' = [vol EXCEPT ![x] = None]
          /\ UNCHANGED n
       \/ /\ \/ \E c \in Chunks : n.cached.data[c] # None /\ n' = [n EXCEPT !.cached.data[c] = None,
                                                                  !.exposed = @ \/ Exposes(c)]
             \/ n.cached.par # None /\ n' = [n EXCEPT !.cached.par = None]
          /\ UNCHANGED <<dev, vol>>
    /\ UNCHANGED <<ram, hist>>

(* A write the device lost lands misdirected when its cache lets it go,    *)
(* below what the cache holds for that place or over it: on the data of    *)
(* another member, damaged, or on the parity, which then encodes nothing.  *)
OnData(d) ==
    /\ "data" \in Misdirect
    /\ \/ dev' = [dev EXCEPT !.data[d] = Bad] /\ UNCHANGED vol
       \/ vol' = [vol EXCEPT !.data[d] = Bad] /\ UNCHANGED dev
OnPar ==
    /\ "par" \in Misdirect
    /\ \/ dev' = [dev EXCEPT !.par = All(Garbage)] /\ UNCHANGED vol
       \/ vol' = [vol EXCEPT !.par = All(Garbage)] /\ UNCHANGED dev
Misdirected ==
    /\ \/ \E c \in Chunks :
            /\ n.cached.data[c] # None
            /\ \/ \E d \in Chunks \ {c} :
                    OnData(d) /\ n' = [n EXCEPT !.cached.data[c] = None, !.damage = @ + 1,
                                                !.exposed = @ \/ Exposes(c) \/ Exposes(d)]
               \/ OnPar /\ n' = [n EXCEPT !.cached.data[c] = None, !.damage = @ + 1, !.exposed = @ \/ Exposes(c)]
       \/ /\ n.cached.par # None
          /\ \E d \in Chunks : OnData(d) /\ n' = [n EXCEPT !.cached.par = None, !.damage = @ + 1,
                                                         !.exposed = @ \/ Exposes(d)]
    /\ UNCHANGED <<ram, hist>>

In(x) == {c \in Chunks : vol[x][c] # None}
(* What a read gave before a write of c the device lost or dropped. *)
Before(c, value) == IF c \in Written \/ dev.W[c] THEN value ELSE Zero

(* A flush that fails may drop any of the writes of the kinds in Dropping  *)
(* from the cache of the device, as a drive may drop its whole cache (74),  *)
(* and the next flush then succeeds without them. h: the history to go on   *)
(* from.                                                                    *)
(* held: the cache as the flush finds it.                                   *)
FailsWith(which, held, h) ==
    /\ which \in Failing /\ n.failures < MaxFailures
    /\ UNCHANGED dev
    /\ \E dd \in SUBSET (IF "data" \in Dropping THEN {c \in Chunks : held.data[c] # None} ELSE {}),
         de \in SUBSET (IF "E" \in Dropping THEN {c \in Chunks : held.E[c] # None} ELSE {}),
         dp \in IF "par" \in Dropping /\ held.par # None THEN BOOLEAN ELSE {FALSE} :
         /\ vol' = [held EXCEPT !.data = [c \in Chunks |-> IF c \in dd THEN None ELSE @[c]],
                                !.E = [c \in Chunks |-> IF c \in de THEN None ELSE @[c]],
                                !.par = IF dp THEN None ELSE @]
         /\ hist' = [c \in Chunks |-> IF c \in dd /\ vol.data[c] # None THEN WriteLost(h[c], Before(c, dev.data[c])) ELSE h[c]]
         /\ n' = [n EXCEPT !.failures = @ + 1, !.exposed = @ \/ \E c \in dd : Exposes(c)]
FlushFails(which, h) == FailsWith(which, vol, h)

(* A drive with no FUA has it emulated, by a flush after the write, which    *)
(* may be refused: the write fails, though it may be in the cache still, and *)
(* the device may drop writes that ended well before. So the driver takes a  *)
(* write with FUA that fails for a refused flush, whatever it was for, and    *)
(* has the next sync write the kept entries again (AfterFua, 112).            *)
Kept == ram.kept # All(None) \/ ram.pkept
Refused(r) == [r EXCEPT !.redo = Kept]
AfterFua(r) == Refused(r)
Up == ram.pc \notin {"down", "off"}
Idle == ram.pc = "idle"
(* Whether the worker may write: not in a table shut, see ResumeShut. *)
Works == Idle /\ ~ram.shut
(* Of another stripe: of this one only what the device drops.               *)
OtherRefused ==
    /\ Works /\ vol # NoVol
    /\ FailsWith("other", vol, hist)
    /\ ram' = AfterFua(ram)
(* The device loses its cache while the table runs, by its power, its       *)
(* firmware or a cable, or drops it as it refuses a flush to another user   *)
(* of it, and tells nobody: the next flush succeeds, as nothing is left.    *)
(* What had gone to the medium by then is Destage. One fault, counted with   *)
(* the lies.                                                                 *)
CacheLost ==
    /\ Up /\ "cache" \in Lying /\ n.lies < MaxLies /\ vol # NoVol
    /\ vol' = NoVol
    /\ hist' = [c \in Chunks |-> IF vol.data[c] # None THEN WriteLost(hist[c], Before(c, dev.data[c])) ELSE hist[c]]
    /\ n' = [n EXCEPT !.lies = @ + 1, !.cached = [data |-> All(None), par |-> None],
                      !.exposed = @ \/ \E c \in In("data") : Exposes(c)]
    /\ UNCHANGED <<dev, ram>>

-----------------------------------------------------------------------------
(* A fresh chunk: written back since the last sync, and its write back did  *)
(* not fail. Its new CRC is that of what the device holds, as the barrier   *)
(* lets no second write back come before the sync; the one before may still *)
(* accept its data before, which a lost write leaves below. So data read,   *)
(* or a value rebuilt, passes if the new CRC accepts it, or, but for a      *)
(* fresh chunk, the one before.                                             *)
Fresh(c) == c \in ram.since \ ram.unsure
Accepts(c) == (IF Fresh(c) THEN {ram.L[c]} ELSE {ram.L[c], ram.T[c]}) \ {Empty}
Passes(c) == Data(c) \in Accepts(c)
(* Two CRCs in force, after a crash, a restart or a failed write back. *)
Two(c) == c \in ram.bit \ ram.since /\ ram.L[c] # ram.T[c]

(* The rebuild of c: the parity, if its CRC accepts it, less the others,   *)
(* each read and verified, a discarded one as zeros or as its data below   *)
(* (D44). A wrong value comes out where the parity does not encode them    *)
(* so, and only the CRC of c can tell, by the rule of the stripe (D42,     *)
(* point 4). The parity written since the last sync is fresh as a member   *)
(* is: its new CRC alone accepts it, not the parity before (D51); after a  *)
(* crash RAM knows no parity, and either CRC in force accepts what is      *)
(* below. With a member deferred, the parity on the device encodes its old *)
(* data: another member is solved with it among the unknowns, two of them  *)
(* for m = 1, so it is not; the deferred one from the parity of new data,  *)
(* which encodes it alone (D42, point 3).                                  *)
Xor(a, b) == <<<<0, 1, 2, 3>>, <<1, 0, 3, 2>>, <<2, 3, 0, 1>>, <<3, 2, 1, 0>>>>[a + 1][b + 1]
RECURSIVE Sum(_, _)
Sum(v, S) == IF S = {} THEN Zero ELSE LET d == CHOOSE x \in S : TRUE IN Xor(v[d], Sum(v, S \ {d}))
ParityGood == (ram.parity = None \/ Par = ram.parity) /\ \A d \in Chunks : Par[d] # Garbage
Others(c) == {d \in Chunks \ {c} : d \notin ram.bit /\ Data(d) # Bad}
Takes(v, c) ==
    IF ram.marked THEN v = ram.L[c] /\ v # Empty /\ (Fresh(c) \/ v = ram.T[c]) ELSE v \in Accepts(c)
Solved(c) ==
    IF ram.defer = c THEN {ram.nent}
    ELSE IF ram.defer # None \/ ~ParityGood \/ \E d \in ram.bit \ {c} : ~Passes(d) THEN {}
    ELSE LET known(below) == [d \in Chunks |-> IF d \in ram.bit \cup below THEN Data(d) ELSE Zero] IN
         {Xor(Sum(Par, Chunks), Sum(known(below), Chunks \ {c})) : below \in SUBSET Others(c)}
Rebuilt(c) == {v \in Solved(c) : Takes(v, c)}
Rebuilds(c) == Rebuilt(c) # {}

(* A member as a stripe operation takes it. *)
Member(c) ==
    IF c \notin ram.bit THEN Zero ELSE IF Passes(c) THEN Data(c)
    ELSE IF Rebuilds(c) THEN CHOOSE v \in Rebuilt(c) : TRUE ELSE None

-----------------------------------------------------------------------------
(* From above. An entry the pass has picked takes no write until it is      *)
(* written back. One over an entry that failed makes it dirty, no longer    *)
(* failed (cache_mark_dirty); the pass still knows that one failed, and     *)
(* completes its flush with an error. One over a kept entry leaves it as it *)
(* is, the new data in an entry of its own, as a flush from above may cover *)
(* what it keeps (D56). A read takes a kept entry too.                      *)
WriteAbove(c, v) ==
    /\ Up /\ ~ram.shut /\ c \notin ram.due /\ n.writes < MaxWrites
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

(* A read of a member with two CRCs in force waits for the settle, but in a *)
(* table shut, which writes nothing and keeps in RAM which one it gave (94). *)
Took(c, v) == IF Two(c) THEN [ram EXCEPT !.L[c] = v, !.T[c] = v] ELSE ram
OnDevice(c) == ram.cache[c] = None /\ c \in ram.bit /\ ram.kept[c] = None
ReadAbove(c) ==
    /\ Up
    /\ \E v \in Values \cup {Zero, Old} :
         /\ IF ram.cache[c] # None THEN v = ram.cache[c]
            ELSE IF c \notin ram.bit THEN v = Zero ELSE IF ram.kept[c] # None THEN v = ram.kept[c]
            ELSE Passes(c) /\ v = Data(c) /\ (Two(c) => ram.shut)
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
         /\ ram' = IF OnDevice(c) THEN Took(c, v) ELSE ram
    /\ UNCHANGED <<dev, vol, n>>

(* A value written in place, with FUA. *)
InPlace(c, v) ==
    /\ dev' = [dev EXCEPT !.data[c] = v]
    /\ vol' = [vol EXCEPT !.data[c] = None]
    /\ n' = [n EXCEPT !.cached.data[c] = None]
RebuildAbove(c) ==
    /\ Idle /\ ram.pent = None /\ ram.cache[c] = None /\ c \in ram.bit /\ ~Passes(c) /\ Rebuilds(c) /\ (Two(c) => ram.shut)
    /\ \E v \in Rebuilt(c) :
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
         /\ ram' = IF ram.shut THEN Took(c, v) ELSE ram
         /\ IF ram.shut THEN UNCHANGED <<dev, vol, n>> ELSE InPlace(c, v)
InPlaceRefused(c) ==
    /\ Works /\ ram.pent = None /\ c \in ram.bit /\ ~Passes(c) /\ ~Two(c)
    /\ \E v \in Rebuilt(c) :
         FailsWith("fua", [vol EXCEPT !.data[c] = v], IF ram.cache[c] = None THEN [hist EXCEPT ![c] = Returned(@, v)] ELSE hist)
    /\ ram' = AfterFua(ram)

-----------------------------------------------------------------------------
(* The worker. A pass for a flush from above takes it with all that is      *)
(* dirty then, the entries that failed before among them.                   *)
Dirty == {c \in Chunks : ram.cache[c] # None}
TakeFlush ==
    /\ Works /\ ~ram.taken /\ ~NoFlush
    /\ ram' = [ram EXCEPT !.taken = TRUE, !.broken = FALSE, !.due = Dirty, !.failed = {}, !.erred = FALSE]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* The bit of the stripe, before the first write to it. *)
LogDue == Works /\ ~Known /\ (Dirty # {} \/ (Discards /\ n.writes < MaxWrites))
SetLog ==
    /\ LogDue
    /\ dev' = [dev EXCEPT !.G = TRUE]
    /\ vol' = [vol EXCEPT !.G = None]
    /\ ram' = [ram EXCEPT !.log = TRUE, !.relog = FALSE]
    /\ UNCHANGED <<n, hist>>
SetLogRefused ==
    /\ LogDue
    /\ \E g \in {TRUE, None} : FailsWith("fua", [vol EXCEPT !.G = g], hist)
    /\ ram' = [AfterFua(ram) EXCEPT !.log = TRUE, !.relog = TRUE]

(* A settle: the data read or rebuilt written again in place, then the      *)
(* entry with its CRC alone, both with FUA. The device may lose the write   *)
(* of the data as any other: what lies below is then what the cache had, or  *)
(* the data before it, so what a resume read is to be durable first (D50).   *)
SettleDue(c) == Two(c) /\ (Passes(c) \/ (ram.pent = None /\ Rebuilds(c)))
SettleVal(c) == IF Passes(c) THEN Data(c) ELSE CHOOSE v \in Rebuilt(c) : TRUE
Settle(c) ==
    /\ Works /\ SettleDue(c)
    /\ LET v == SettleVal(c) IN
       /\ \E end \in Ends("data") \ {"fails"} :
            /\ dev' = [dev EXCEPT !.data[c] = IF end = "lost" THEN @ ELSE v, !.E[c] = P(v, v, ram.eg[c] + 1)]
            /\ vol' = [vol EXCEPT !.data[c] = IF end = "lost" THEN @ ELSE None, !.E[c] = None]
            /\ n' = [Count(end) EXCEPT !.cached.data[c] = IF end = "lost" THEN v ELSE None]
       /\ ram' = [ram EXCEPT !.L[c] = v, !.T[c] = v, !.eg[c] = @ + 1, !.ep[c] = ram.eg[c] + 1]
    /\ UNCHANGED hist

SettleRefused(c) ==
    /\ Works /\ SettleDue(c)
    /\ FailsWith("fua", [vol EXCEPT !.data[c] = SettleVal(c)], hist)
    /\ ram' = AfterFua(ram)

(* The parity entry: whole, the parity of the members in new; or the deltas *)
(* of the members in of, each from old to new.                              *)
Entry(whole, of, old, new) == [whole |-> whole, of |-> of, old |-> old, new |-> new]
Delta(p, c, old, new) ==
    IF p = None THEN Entry(FALSE, {c}, [All(None) EXCEPT ![c] = old], [All(None) EXCEPT ![c] = new])
    ELSE IF c \notin p.of THEN [p EXCEPT !.of = @ \cup {c}, !.old[c] = old, !.new[c] = new]
    ELSE [p EXCEPT !.new[c] = IF @ = old THEN new ELSE Garbage]
Marks(r) == [r EXCEPT !.marked = TRUE, !.pent = None]

(* A write back waits for a sync, the barrier, if its chunk was written     *)
(* back since the last flush, or its entries wait to be zeroed, or its bit  *)
(* is clear while a clear is not durable. Old data that fails its CRC is    *)
(* rebuilt and written in place first (91), and a member with two CRCs in   *)
(* force settled, as the data that tells which is right may be in the cache *)
(* of the device only (97). A first write back has no CRC before.           *)
Ready(c) == c \notin ram.since \cup ram.zero /\ (c \in ram.bit \/ ~ram.clears) /\ ~SettleDue(c)
Repairs(c) == c \in ram.bit /\ ~Passes(c) /\ ram.pent = None /\ Rebuilds(c)
Repair(c) ==
    /\ Works /\ ram.cache[c] # None /\ Repairs(c) /\ ~Two(c)
    /\ InPlace(c, CHOOSE v \in Rebuilt(c) : TRUE)
    /\ UNCHANGED <<ram, hist>>
Prev(c) == IF c \in ram.bit THEN ram.L[c] ELSE ram.cache[c]
(* What a stripe operation reads of the other members goes into its parity, *)
(* so it waits until each is settled; and for a sync where a write back of   *)
(* one has failed: the device may have taken the data into its cache all the *)
(* same, no kept entry has it, and a refused flush then drops it from under  *)
(* the parity, which no later delta puts right (120, D66).                   *)
NotSettled(d) == SettleDue(d) \/ d \in ram.unsure
Unsettled(c) == \E d \in Chunks \ {c} : NotSettled(d)

(* The ways a write back of c may go: "op", a stripe operation in a stripe  *)
(* marked, which reads the others; "rmw", read-modify-write; "defer", its   *)
(* parity deferred, if no parity entry holds anything and no other member   *)
(* is deferred; "catchup", the stripe operation that catches the stripe up, *)
(* as deferring c would take it over D.                                     *)
Ways(c) ==
    IF ram.marked THEN {"op"}
    ELSE IF ram.defer = None THEN {"rmw"} \cup (IF Defers /\ ram.pent = None THEN {"defer"} ELSE {})
    ELSE IF ram.defer = c THEN {"defer", "catchup"} ELSE {"catchup"}

(* By a stripe operation, which takes the deferred member from the parity   *)
(* of new data when it catches up and reads it when it resyncs, and then    *)
(* gives that parity back, the others once they are settled; without parity in a stripe stuck or left stale.  *)
(* Else by read-modify-write, its old data verified, or its stripe marked   *)
(* instead. Deferred, the member is not read the first time, and read and   *)
(* verified the next, so that its change goes into the parity of new data.  *)
WriteBack(c) ==
    /\ Works /\ ram.cache[c] # None /\ c \notin ram.failed /\ Known /\ Ready(c) /\ ~Repairs(c)
    /\ \E way \in {w \in Ways(c) : w \in {"op", "catchup"} => ~Unsettled(c)} :
       LET v == ram.cache[c]
           old == IF c \in ram.bit THEN Data(c) ELSE Zero
           op == way \in {"op", "catchup"}
           whole == [d \in Chunks |-> IF d = c THEN v ELSE IF way = "catchup" /\ d = ram.defer THEN ram.nent
                                      ELSE Member(d)]
           stale == op /\ (ram.stuck \/ \E d \in Chunks : whole[d] = None)
           pent == CASE way = "rmw" -> Delta(ram.pent, c, old, v)
                     [] way = "defer" -> ram.pent
                     [] OTHER -> IF stale THEN None ELSE Entry(TRUE, Chunks, All(None), whole)
           checked == way = "rmw" \/ (way = "defer" /\ ram.defer = c)
           defer == IF way = "defer" THEN c ELSE IF op THEN None ELSE ram.defer
           nent == IF way = "defer" THEN (IF ram.defer = c THEN Xor(ram.nent, Xor(old, v)) ELSE v)
                   ELSE IF op THEN None ELSE ram.nent
           e == P(v, Prev(c), ram.eg[c] + 1)
           exposed == way = "defer" /\ \E d \in ram.bit \ {c} : Data(d) # ram.L[d] IN
       IF checked /\ c \in ram.bit /\ ~Passes(c)
       THEN ram' = Marks(ram) /\ UNCHANGED <<dev, vol, n, hist>>
       ELSE \/ /\ c \in ram.bit /\ FailsWith("fua", [vol EXCEPT !.E[c] = e], hist)
               /\ ram' = [Marks(AfterFua(ram)) EXCEPT !.L[c] = v, !.T[c] = Prev(c), !.eg[c] = e.g,
                                                      !.since = @ \cup {c}, !.unsure = @ \cup {c},
                                                      !.due = @ \ {c}, !.failed = @ \cup {c}, !.erred = TRUE, !.defer = defer,
                                                      !.nent = nent]
            \/ \E end \in Ends("data") :
              /\ dev' = IF c \in ram.bit THEN [dev EXCEPT !.E[c] = e] ELSE dev
              /\ LET sent == [vol EXCEPT !.E[c] = IF c \in ram.bit THEN None ELSE e] IN
                 \/ end # "lost" /\ vol' = [sent EXCEPT !.data[c] = v]
                 \/ end # "ok" /\ vol' = sent
              /\ ram' = IF end = "fails"
                        THEN [Marks(ram) EXCEPT !.L[c] = v, !.T[c] = Prev(c), !.eg[c] = e.g,
                                                !.since = @ \cup {c}, !.unsure = @ \cup {c},
                                                !.due = @ \ {c}, !.failed = @ \cup {c}, !.erred = TRUE, !.defer = defer,
                                                !.nent = nent]
                        ELSE [ram EXCEPT !.L[c] = v, !.T[c] = Prev(c), !.eg[c] = e.g, !.ep[c] = e.g,
                                         !.first = IF c \in ram.bit THEN @ ELSE @ \cup {c},
                                         !.since = @ \cup {c}, !.due = @ \ {c}, !.cache[c] = None, !.kept[c] = v,
                                         !.bit = @ \cup {c}, !.dirty = @ \/ c \notin ram.bit, !.pent = pent,
                                         !.marked = stale, !.stuck = FALSE, !.defer = defer, !.nent = nent]
              /\ hist' = IF end = "lost" THEN [hist EXCEPT ![c] = WriteLost(@, old)] ELSE hist
              /\ n' = [Count(end) EXCEPT !.exposed = @ \/ exposed, !.cached.data[c] = IF end = "lost" THEN v ELSE None]

(* The catch-up of the stripe alone: the others read and verified, the      *)
(* deferred member from the parity of new data, which is given back; a      *)
(* stripe that cannot be computed is marked, stuck.                         *)
CatchUp ==
    /\ Works /\ ram.defer # None /\ ~ram.marked /\ ram.pent = None /\ ~Unsettled(ram.defer)
    /\ LET whole == [d \in Chunks |-> IF d = ram.defer THEN ram.nent ELSE Member(d)] IN
       ram' = IF \E d \in Chunks : whole[d] = None
              THEN [Marks(ram) EXCEPT !.stuck = TRUE, !.defer = None, !.nent = None]
              ELSE [ram EXCEPT !.pent = Entry(TRUE, Chunks, All(None), whole), !.defer = None, !.nent = None]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* The parity entry written back, with a barrier of its own; a delta on the *)
(* old parity, if its CRC accepts it.                                       *)
ParityWrite ==
    /\ Works /\ ram.pent # None /\ ~ram.psince
    /\ IF ~ram.pent.whole /\ ram.parity # None /\ Par # ram.parity
       THEN ram' = Marks(ram) /\ UNCHANGED <<vol, n>>
       ELSE LET new == [c \in Chunks |-> IF c \notin ram.pent.of THEN Par[c]
                                         ELSE IF ram.pent.whole \/ Par[c] = ram.pent.old[c] THEN ram.pent.new[c]
                                         ELSE Garbage] IN
            \E end \in Ends("par") :
              /\ vol' = IF end = "lost" THEN vol ELSE [vol EXCEPT !.par = new]
              /\ ram' = [ram EXCEPT !.pent = None, !.parity = new, !.psince = TRUE, !.pkept = TRUE]
              /\ n' = [Count(end) EXCEPT !.cached.par = IF end = "lost" THEN new ELSE None]
    /\ UNCHANGED <<dev, hist>>

(* The resync of the stripe marked: every member read and verified, or      *)
(* rebuilt and written in place, a deferred one from the parity of new      *)
(* data, which is given back then; or the stripe is stuck. Not before every *)
(* member is settled, see NotSettled, nor before the clear of a member       *)
(* discarded is durable, as the parity it writes over may be all that gives  *)
(* its data till then (91).                                                  *)
Resync ==
    /\ Works /\ ram.marked /\ ~ram.stuck /\ ~ram.clears /\ \A c \in Chunks : ~NotSettled(c)
    /\ LET whole == [c \in Chunks |-> Member(c)] IN
       IF \E c \in Chunks : whole[c] = None
       THEN ram' = [ram EXCEPT !.stuck = TRUE, !.defer = None, !.nent = None] /\ UNCHANGED <<dev, vol, n>>
       ELSE /\ ram' = [ram EXCEPT !.marked = FALSE, !.pent = Entry(TRUE, Chunks, All(None), whole), !.defer = None,
                                  !.nent = None]
            /\ dev' = [dev EXCEPT !.data = [c \in Chunks |-> IF c \in ram.bit /\ ~Passes(c) THEN whole[c] ELSE @[c]]]
            /\ vol' = [vol EXCEPT !.data = [c \in Chunks |-> IF c \in ram.bit /\ ~Passes(c) THEN None ELSE @[c]]]
            /\ n' = [n EXCEPT !.cached.data = [c \in Chunks |-> IF c \in ram.bit /\ ~Passes(c) THEN None ELSE @[c]]]
    /\ UNCHANGED hist

(* A discard, before a pass takes its flush: after the log, the     *)
(* entry of the cache dropped, the bit clear, the stripe marked, the        *)
(* entries left for the next sync. Of a member written, it waits until the  *)
(* parity entry is written back, as the mark would drop the deltas it holds, *)
(* by which a member whose write the device lost is still rebuilt; the      *)
(* parity of new data stays until the resync.                               *)
Discard(c) ==
    /\ Discards /\ Works /\ ~ram.taken /\ n.writes < MaxWrites /\ (c \in ram.bit => Known /\ ram.pent = None)
    /\ ram' = IF c \in ram.bit
              THEN [Marks(ram) EXCEPT !.cache[c] = None, !.failed = @ \ {c}, !.bit = @ \ {c}, !.dirty = TRUE,
                                      !.zero = @ \cup {c}, !.clears = TRUE, !.stuck = FALSE, !.kept[c] = None,
                                      !.first = @ \ {c}]
              ELSE [ram EXCEPT !.cache[c] = None, !.failed = @ \ {c}, !.kept[c] = None]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = [hist EXCEPT ![c] = Stored(@, Zero)]
    /\ UNCHANGED <<dev, vol>>

-----------------------------------------------------------------------------
(* The sync, cache_sync: of a barrier or of crowded areas at any point of a *)
(* pass, or the last one of a pass, after its parity and its resync, and   *)
(* the catch-up for a suspend, never for a flush: it completes the flush    *)
(* from above. A flush from above does not wait for the resync of a          *)
(* discard, which waits for the sync, but a suspend does.                    *)
Answer(ok) == IF ram.serving THEN [c \in Chunks |-> Completed(hist[c], ok)] ELSE hist
Clearable == ram.log /\ ~ram.marked /\ ram.pent = None /\ ram.defer = None /\ Dirty = {}
SyncDue == ram.clears \/ ram.since # {} \/ ram.zero # {} \/ ram.dirty \/ ram.psince \/ ram.relog \/ Clearable \/ ram.ep # ram.tbl
           \/ vol # NoVol

SyncStart ==
    /\ Works
    /\ LET serving == ram.taken /\ ram.due = {} /\
                      (ram.broken \/ (ram.pent = None /\ (ram.marked => ram.stuck \/ (ram.clears /\ ~ram.ending)) /\ (ram.ending => ram.defer = None))) IN
       /\ serving \/ SyncDue \/ ram.redo
       /\ ram' = [ram EXCEPT !.pc = IF ram.redo THEN "redo" ELSE "flush1", !.serving = serving]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* The kept entries, after a flush refused, as it may have dropped them: the *)
(* next sync writes them again, the same data and parity, before its first  *)
(* flush (D56), and the entry of a first write back; or, after the third refusal in a row, lets them go, with a  *)
(* warning, its flush from above failed already, and marks the stripe, so   *)
(* that its bit stays until a resync has made its parity anew.              *)
Released(r) == [r EXCEPT !.kept = All(None), !.pkept = FALSE]
SyncRedo ==
    /\ ram.pc = "redo"
    /\ \/ /\ vol' = [vol EXCEPT !.data = [c \in Chunks |-> IF ram.kept[c] # None THEN ram.kept[c] ELSE @[c]],
                                !.E = [c \in Chunks |-> IF c \in ram.first THEN P(ram.L[c], ram.T[c], ram.eg[c]) ELSE @[c]],
                                !.par = IF ram.pkept THEN ram.parity ELSE @]
          /\ ram' = [ram EXCEPT !.pc = "flush1", !.redo = FALSE]
          /\ n' = [n EXCEPT !.cached = [data |-> [c \in Chunks |-> IF ram.kept[c] # None THEN None ELSE @.data[c]],
                                         par |-> IF ram.pkept THEN None ELSE @.par]]
       \/ LetGo /\ ram' = [Marks(Released(ram)) EXCEPT !.pc = "flush1", !.redo = FALSE, !.stuck = FALSE] /\ UNCHANGED <<vol, n>>
    /\ UNCHANGED <<dev, hist>>

(* A sync that fails amid a pass ends its write backs: the entries left are *)
(* given up, and the flush from above fails for them.                       *)
GivesUp == ram' = [Refused(ram) EXCEPT !.pc = "idle", !.serving = FALSE, !.taken = @ /\ ~ram.serving, !.broken = TRUE,
                                       !.failed = @ \cup ram.due, !.due = {}, !.again = FALSE]

SyncFlush1 ==
    /\ ram.pc = "flush1"
    /\ \/ FlushOk("flush1") /\ ram' = [Released(ram) EXCEPT !.pc = "bits"] /\ UNCHANGED hist
       \/ FlushFails("flush", Answer(FALSE)) /\ GivesUp

(* The bits and the table published in one batch before the ack: the CRC    *)
(* before of each member written back goes out of force. Once the flush     *)
(* succeeds those members are no longer fresh. While the parity of a member *)
(* is only in RAM, a sync of a barrier leaves it as the last publication    *)
(* had it (103); one whose write back failed keeps both CRCs.                *)
Holds == IF ram.serving \/ ram.pent = None THEN {} ELSE (ram.since \cap ram.pent.of) \ (ram.unsure \cup ram.zero)
PubW == [c \in Chunks |-> c \in ram.bit \ (Holds \cap ram.first)]
PubX == [c \in Chunks |-> IF c \in Holds THEN ram.tbl[c] ELSE ram.ep[c]]
Done == {c \in ram.since : Fresh(c)} \ (ram.zero \cup Holds)
SyncBits ==
    /\ ram.pc = "bits"
    /\ IF ram.dirty \/ PubX # ram.tbl
       THEN vol' = [vol EXCEPT !.W = PubW, !.X = PubX] /\ ram' = [ram EXCEPT !.pc = "flush2"]
       ELSE ram' = [ram EXCEPT !.pc = "ack"] /\ UNCHANGED vol
    /\ UNCHANGED <<dev, n, hist>>

(* The publication is read back after its flush, before the ack: the device *)
(* may have lost its cache since the write, and the flush succeeds then     *)
(* with nothing left (115). Not there, it is written again, once; and not   *)
(* there again, the sync fails as by a refused flush (117).                 *)
IsThere == Over(vol.W, dev.W) = PubW /\ Over(vol.X, dev.X) = PubX
SyncFlush2 ==
    /\ ram.pc = "flush2"
    /\ \/ ~IsThere /\ ~ram.again /\ FlushOk("flush2") /\ ram' = [ram EXCEPT !.pc = "bits", !.again = TRUE] /\ UNCHANGED hist
       \/ ~IsThere /\ ram.again /\ FlushOk("flush2") /\ GivesUp /\ hist' = Answer(FALSE)
       \/ /\ IsThere /\ FlushOk("flush2")
          /\ ram' = [Released(ram) EXCEPT !.pc = "ack", !.dirty = Holds \cap ram.first # {}, !.tbl = PubX, !.since = @ \ Done,
                                           !.T = [c \in Chunks |-> IF c \in Done THEN ram.L[c] ELSE @[c]],
                                           !.first = @ \cap Holds, !.again = FALSE]
          /\ UNCHANGED hist
       \/ FlushFails("flush", Answer(FALSE)) /\ GivesUp

SyncAck ==
    /\ ram.pc = "ack"
    /\ LET ok == ram.failed = {} /\ ~ram.erred IN
       /\ hist' = Answer(ok)
       /\ ram' = [ram EXCEPT !.pc = "rest", !.taken = @ /\ ~ram.serving, !.serving = FALSE, !.clears = FALSE,
                             !.misled = ram.serving /\ ok /\ ram.failed # {}]
    /\ UNCHANGED <<dev, vol, n>>

(* The entries of the members discarded, and the clear of the log, in one   *)
(* batch. The pin marks stay until the flush after it succeeds, as the      *)
(* device may drop the batch (D52): refused, the next sync writes it again. *)
SyncRest ==
    /\ ram.pc = "rest"
    /\ LET clear == Clearable \/ ram.relog
           sent == ram.zero # {} \/ clear
           gen == [c \in Chunks |-> IF c \in ram.zero THEN ram.eg[c] + 1 ELSE ram.eg[c]] IN
       /\ vol' = [vol EXCEPT !.E = [c \in Chunks |-> IF c \in ram.zero THEN P(Empty, Empty, gen[c]) ELSE @[c]],
                             !.G = IF clear THEN ram.log /\ ~Clearable ELSE @]
       /\ ram' = [ram EXCEPT !.pc = IF sent THEN "flush3" ELSE "idle", !.eg = gen,
                             !.L = [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE @[c]],
                             !.T = [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE @[c]],
                             !.ep = [c \in Chunks |-> IF c \in ram.zero THEN gen[c] ELSE @[c]],
                             !.since = IF sent THEN @ ELSE Holds, !.unsure = IF sent THEN @ ELSE {},
                             !.zero = IF sent THEN @ ELSE {}, !.psince = sent /\ @, !.relog = clear, !.log = @ /\ ~Clearable]
       /\ hist' = IF sent THEN hist ELSE [c \in Chunks |-> SyncEnded(hist[c])]
    /\ UNCHANGED <<dev, n>>

SyncFlush3 ==
    /\ ram.pc = "flush3"
    /\ LET ended == [c \in Chunks |-> SyncEnded(hist[c])] IN
       \/ FlushOk("flush3") /\ ram' = [Released(ram) EXCEPT !.pc = "idle", !.relog = FALSE, !.since = Holds, !.unsure = {},
                                                           !.zero = {}, !.psince = FALSE] /\ hist' = ended
       \/ FlushFails("last", ended) /\ ram' = [Refused(ram) EXCEPT !.pc = "idle"]

-----------------------------------------------------------------------------
(* Faults. *)
Damage(c) ==
    /\ Up /\ n.damage < MaxDamage /\ c \in ram.bit /\ vol.data[c] = None /\ dev.data[c] # Bad
    /\ dev' = [dev EXCEPT !.data[c] = Bad]
    /\ n' = [n EXCEPT !.damage = @ + 1, !.exposed = @ \/ Exposes(c)]
    /\ UNCHANGED <<vol, ram, hist>>

Some(old, new, kept) == [c \in Chunks |-> IF c \in kept /\ new[c] # None THEN new[c] ELSE old[c]]
Crash ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ \E d \in SUBSET In("data"), e \in SUBSET In("E"), w, p, g \in BOOLEAN :
         dev' = [data |-> Some(dev.data, vol.data, d), E |-> Some(dev.E, vol.E, e),
                 W |-> IF w THEN Over(vol.W, dev.W) ELSE dev.W, X |-> IF w THEN Over(vol.X, dev.X) ELSE dev.X, par |-> IF p THEN ParCache ELSE dev.par,
                 G |-> IF g /\ vol.G # None THEN vol.G ELSE dev.G]
    /\ vol' = NoVol
    /\ ram' = [Start(All(Empty), All(Empty), {}, FALSE) EXCEPT !.pc = "down"]
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = [data |-> All(None), par |-> None]]
    /\ hist' = [c \in Chunks |-> PowerLost(hist[c])]

(* The host restarts, the device keeps its power and its cache. Of the last *)
(* batch of a sync any write may not have been sent; and the entry of a     *)
(* write back, the bit of the stripe or a settle under way, each with  *)
(* FUA, may have come no further than the cache, as may a write back        *)
(* without its data.                                                        *)
Batch == ram.pc \in {"flush2", "flush3"}
Taken ==
    {vol} \cup {[vol EXCEPT !.E[c] = P(ram.cache[c], Prev(c), ram.eg[c] + 1)] :
                    c \in {d \in Dirty : Works /\ Known /\ Ready(d) /\ ~Repairs(d)}}
          \cup {[vol EXCEPT !.data[c] = SettleVal(c), !.E[c] = P(SettleVal(c), SettleVal(c), ram.eg[c] + 1)] :
                    c \in {d \in Chunks : Works /\ SettleDue(d)}}
          \cup (IF LogDue THEN {[vol EXCEPT !.G = TRUE]} ELSE {})
HostRestartWith(left) ==
    /\ Up /\ n.restarts < MaxRestarts
    /\ vol' \in left
    /\ ram' = [Start(All(Empty), All(Empty), {}, FALSE) EXCEPT !.pc = "off"]
    /\ n' = [n EXCEPT !.restarts = @ + 1]
    /\ UNCHANGED <<dev, hist>>

HostRestart ==
    HostRestartWith(
        IF Batch
        THEN {[vol EXCEPT !.E = Some(All(None), @, e), !.W = IF w THEN @ ELSE All(None), !.X = IF w THEN @ ELSE All(None),
                          !.G = IF g THEN @ ELSE None] : e \in SUBSET In("E"), w \in BOOLEAN, g \in BOOLEAN}
        ELSE Taken)

(* A table that reads the device, its cache included. A block of a bitmap   *)
(* whose write only the cache holds has an older copy beside it, so it is   *)
(* to be written. A clear it reads may be in the cache only, as the flush of *)
(* the resume may lie: it counts as not durable until the first sync (97).    *)
Reads(x) == Over(vol[x], dev[x])
ReadBits == {c \in Chunks : Reads("W")[c]}
ReadLog == IF vol.G # None THEN vol.G ELSE dev.G
NewCrcs(x) == [c \in Chunks |-> NewOf(Reads("E")[c], x[c])]
OldCrcs(x) == [c \in Chunks |-> OldOf(Reads("E")[c], x[c])]
Opened ==
    LET x == Reads("X") IN
    [Start(NewCrcs(x), OldCrcs(x), ReadBits, ReadLog) EXCEPT
        !.dirty = vol.W # All(None) \/ vol.X # All(None), !.relog = vol.G # None, !.clears = TRUE, !.tbl = x, !.ep = x,
        !.eg = [c \in Chunks |-> Max(Reads("E")[c].g, x[c])]]
(* What it gives a read of c, and what once the cache lets a write lost go. *)
Gives(L, T, bit, c) == IF c \notin bit THEN Zero ELSE IF Data(c) \in {L[c], T[c]} THEN Data(c) ELSE None
GivesBelow(L, T, bit, c) ==
    LET v == Over(vol.data, dev.data)[c] IN
    IF n.cached.data[c] # None /\ c \in bit /\ v \in {L[c], T[c]} THEN v ELSE None

(* A table at its resume flushes the device before it reads anything (D50). *)
(* Refused, the flush is sent again; after some refusals, any number here,   *)
(* the table is shut until the next resume: it reads, and writes nothing.    *)
(* own: what it holds in RAM of the bitmap is its own, not only read while   *)
(* that flush was refused; else the next resume opens it as a new table.     *)
Opens(r) ==
    \/ ram' = [r EXCEPT !.shut = FALSE, !.own = TRUE] /\ FlushOk("open")
    \/ ram.shut /\ ram' = [r EXCEPT !.shut = TRUE] /\ UNCHANGED <<dev, vol, n>>
Refuses == FlushFails("open", hist) /\ ram' = [ram EXCEPT !.shut = TRUE]
Resume ==
    /\ ~Up
    /\ Opens(Opened)
    /\ hist' = IF ram.pc = "down" THEN hist
               ELSE [c \in Chunks |-> RamLost(hist[c], Gives(Opened.L, Opened.T, ReadBits, c),
                                              GivesBelow(Opened.L, Opened.T, ReadBits, c))]
ResumeRefused == ~Up /\ Refuses
Reopen ==
    /\ Up /\ ram.shut /\ ~ram.own
    /\ ram' = [Start(All(Empty), All(Empty), {}, FALSE) EXCEPT !.pc = "off"]
    /\ UNCHANGED <<dev, vol, n, hist>>

-----------------------------------------------------------------------------
(* Once nothing is left to do, the state repeats: no deadlock. *)
Next ==
    \/ \E c \in Chunks : \/ \E v \in Values : WriteAbove(c, v)
                         \/ ReadAbove(c) \/ RebuildAbove(c) \/ Settle(c) \/ Repair(c) \/ WriteBack(c) \/ Discard(c) \/ Damage(c)
                         \/ InPlaceRefused(c) \/ SettleRefused(c)
    \/ SetLogRefused \/ OtherRefused \/ CacheLost
    \/ FlushAbove \/ TakeFlush \/ SetLog \/ ParityWrite \/ Resync \/ CatchUp
    \/ SyncStart \/ SyncRedo \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRest \/ SyncFlush3
    \/ Destage \/ Misdirected \/ Crash \/ HostRestart \/ Resume \/ ResumeRefused \/ Reopen
    \/ UNCHANGED vars

-----------------------------------------------------------------------------
(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == \A c \in Chunks : NoSilentIn(hist[c])

(* The order the sync promises the others, on what is durable, so whatever  *)
(* a crash leaves:                                                          *)
(* - the flush from above: what is durable is never older than what it      *)
(*   covered;                                                               *)
(* - the CRCs: under a bit set one in force accepts the data below, and     *)
(*   where one is left alone it does, as the one before goes out of force    *)
(*   only once the data is durable; so entries are zeroed under a clear bit; *)
(* - the log: a stripe whose bit is clear has the parity of its data.       *)
Durable(c) == IF dev.W[c] THEN dev.data[c] ELSE Zero
FlushKept == \A c \in Chunks : Durable(c) \in hist[c].can
CrcsOf(c) == InForce(dev.E[c], dev.X[c])
OutAfterData == \A c \in Chunks : dev.W[c] /\ Cardinality(CrcsOf(c)) = 1 => dev.data[c] \in CrcsOf(c)
CrcKept == \A c \in Chunks : dev.W[c] => dev.data[c] \in CrcsOf(c)
ClearAfterParity == ~dev.G => \A c \in Chunks : dev.par[c] = Durable(c)
(* - entries under a clear bit are zeroed, or the stripe is in the log, by  *)
(*   which a resume finds them (D54).                                       *)
StaleLogged == ~dev.G => \A c \in Chunks : ~dev.W[c] => dev.E[c].v \notin 1..3 /\ dev.E[c].o \notin 1..3

(* A flush from above completes with an error while an entry it covers has  *)
(* failed, also where the write that failed had the value of the one before, *)
(* which no history tells.                                                  *)
StatusKept == ~ram.misled

(* A read of a member fails for good only if its stripe is beyond repair:   *)
(* it passes, or is rebuilt once the parity entry is written back. Not      *)
(* where a fault came beyond the protection of a stripe with a member       *)
(* deferred, which is m - D, none here (D39).                               *)
Below(c) == Up /\ ram.cache[c] = None /\ c \in ram.bit
Given == Idle /\ ram.pent = None /\ ~n.exposed => \A c \in Chunks : Below(c) => Passes(c) \/ Rebuilds(c)

(* The same of a member whose last value a flush from above acknowledged.   *)
AckedGiven ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) /\ Cardinality(hist[c].can) = 1 => Passes(c) \/ Rebuilds(c)
=============================================================================
