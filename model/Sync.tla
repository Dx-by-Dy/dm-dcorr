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
(* With two parities, m = 2, each has its entry, as a member has, and what   *)
(* is written to a stripe at rest goes as D68 has it: every pair, of the     *)
(* members and of the parities, with no FUA and a flush for all, and only    *)
(* then the data and the parities. No crash leaves data with no CRC.         *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Chunks,         \* the data members of the stripe
    Old,            \* the value of the members written and settled at the start, of 1..3 too
    Written,        \* those members
    Failing,        \* the requests that may fail: of "data", "par", "flush", "last", the last flush of a sync, "open",
                    \* the flush of a resume, and the flush of an emulated FUA: "fua", of this stripe, and "other"
    Dropping,       \* what a flush that fails may drop from the cache of the device: of "data", "par", "E", any entry
    Losing,         \* the writes the device may lose: of "data", "par", either parity
    Lying,          \* the flushes that may succeed with nothing made durable: "open", "flush1" to "flush3"; and
                    \* "cache", which is none: the device loses its cache while the table runs, and tells nobody;
                    \* "lead", the flush over the pairs, "pairs", the cache lost before that flush, see ReadsBack; and at
                    \* the level strict "split", between the halves of a publication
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
(* The parities of the stripe: one, m = 1, or the two that a configuration  *)
(* puts in its place, m = 2: P, the XOR, and Q, over GF(4), as in Code. Each *)
(* has its entry, F, with the CRC before beside the new one, and the          *)
(* generation of that in the table, XF, as a member has.                     *)
Parities == 1
TwoParities == 2
Rows == 1..Parities
(* The level strict (D60): a flush after each copy of the pairs, so that it   *)
(* takes two that lie to leave them in the cache; the parity of any write     *)
(* back only once a flush has covered its data; and the publication in two    *)
(* halves. The two copies are one entry here.                                 *)
Split == FALSE
Yes == TRUE
(* Whether the block of the entries of the parities is written for others   *)
(* too: it has those of 56 stripes, with one generation (NeighborF).        *)
Shared == FALSE
(* Whether one copy of each block of pairs is read back after their flush: a  *)
(* cache lost before it takes them, and the flush succeeds (121).            *)
ReadsBack == TRUE

VARIABLES
    dev,    \* what is durable: of each member its data, its entry E, see P, its bit W and its generation X in the table,
            \* both in one block of the header, which nothing parts (D64); each parity, as the value of each member it
            \* encodes, its entry F and its generation XF, in blocks of their own; the bit G of the stripe in the log
    vol,    \* what the volatile cache of the device holds over it, or None
    ram,    \* what the driver holds, see Start
    n,      \* how often each fault came; exposed: a member not deferred was not what its leading copy accepts
            \* while another was deferred, beyond the protection of m - D = 0 (D39), see Given; cached: of the
            \* data of each member and of the parity, a write the device lost that its cache still gives a read
    hist    \* the history of the contract, of each member

vars == <<dev, vol, ram, n, hist>>

(* What a write from above may write, of 1..3: the next in a turn of the     *)
(* member's own after what it holds, so that no two writes of it in a row    *)
(* are the same, and that what two members change does not cancel in a       *)
(* parity, which would leave one of the data before right for both, by the   *)
(* chance of an arithmetic of four values (155). A configuration may put     *)
(* OneOrTwo or OldAgain in its place, and another turn for three members.    *)
Turn == <<<<1, 3, 1, 2>>, <<2, 2, 3, 1>>, <<2, 2, 3, 1>>>>
TurnThree == <<<<1, 2, 3, 1>>, <<1, 3, 1, 2>>, <<2, 2, 3, 1>>>>
Holding(c) == IF ram.cache[c] # None THEN ram.cache[c] ELSE IF c \in ram.bit /\ ram.L[c] \in 0..3 THEN ram.L[c] ELSE 0
Values(c) == {Turn[c][Holding(c) + 1]}
OneOrTwo(c) == {1, 2}
OldAgain(c) == {Old}

All(x) == [c \in Chunks |-> x]
Each(x) == [i \in Rows |-> x]
NoVol == [data |-> All(None), E |-> All(None), W |-> All(None), X |-> All(None), par |-> Each(None), F |-> Each(None),
          XF |-> Each(None), PB |-> Each(None), G |-> None]
(* An entry: the CRC, v, the one in force before it, o, as the values they  *)
(* accept, and the generation. What RAM takes from it under the table x.    *)
P(v, o, g) == [v |-> v, o |-> o, g |-> g]
NewOf(e, x) == IF e.g < x THEN Empty ELSE e.v
OldOf(e, x) == IF e.g < x THEN Empty ELSE IF e.g > x THEN e.o ELSE e.v
InForce(e, x) == {NewOf(e, x), OldOf(e, x)} \ {Empty}
Max(a, b) == IF a > b THEN a ELSE b
(* What a read gives: a write the device lost while its cache holds it,    *)
(* else what the cache holds, else the medium. ParCache: what a flush or a *)
(* crash may make durable of a parity. Of: what a read gives of an entry.   *)
Data(c) == IF n.cached.data[c] # None THEN n.cached.data[c] ELSE IF vol.data[c] # None THEN vol.data[c] ELSE dev.data[c]
ParCache(i) == IF vol.par[i] # None THEN vol.par[i] ELSE dev.par[i]
Par(i) == IF ~ram.pbit[i] THEN All(Zero) ELSE IF n.cached.par[i] # None THEN n.cached.par[i] ELSE ParCache(i)
Of(x, k) == IF vol[x][k] # None THEN vol[x][k] ELSE dev[x][k]

(* pc: what the sync is at; "down" after a crash, "off" after a restart of *)
(* the host. L, T: of each member its CRC and the one in force before it.  *)
(* eg: the generation of its entry last written, ep: the one to publish,   *)
(* tbl: the one the table has. first: the members first written back since *)
(* the last publication; where the stripe was not at rest their entry went *)
(* with no FUA, and no flush before the data. bit: the members whose bit   *)
(* is set, dirty: their block is to be written. log: the bit of the        *)
(* stripe, relog: its block is to be written. marked, stuck: the stripe    *)
(* waits for its resync, or cannot be recomputed. cache: the data to write *)
(* back. since: the members written back since the last flush, unsure: of  *)
(* them those whose write back failed. zero: those whose entries a sync    *)
(* has to zero; clears: a clear is not durable yet. pent: the parity       *)
(* entry, see Delta. parity: what the last write of the parity wrote, or   *)
(* None, psince: since the last flush. taken: the pass of the worker has a *)
(* flush from above, due: the members it has still to write back, failed:  *)
(* those that failed, erred: that one did, whatever came over it since;    *)
(* broken: a sync amid it failed, so that it ends with what is left        *)
(* undone. serving: the sync completes that flush. misled: it completed    *)
(* one with success though an entry had failed. shut, own: see Opens;      *)
(* shut, while the table is not up: one refused already. defer: the member *)
(* deferred, or None; nent: the parity of new data, which encodes the      *)
(* deferred member alone, so its value. before: with parity, the two CRCs  *)
(* of each parity in RAM; fg, fp, ft: of its entry what eg, ep and tbl are *)
(* of a member; fq: the generation a sync publishes of it, fp or still ft. *)
(* loose: the members whose entry was last written with no FUA and not     *)
(* read back after a flush since, looseF: so the parities'. ahead: the     *)
(* entries of the parities went with the pairs of the members, the         *)
(* parities not yet. pbit: the bits of the slots of the parities, pq: as a *)
(* sync publishes them, pt: as the table has them, as far as RAM knows.    *)
(* missed: an entry was not there after the first flush of this sync, and  *)
(* all kept went again (121). wait: at the level strict the parity waits   *)
(* for a flush after any write back. ending: the pass is that of a         *)
(* suspend, which catches the stripe up. kept: the data of each member     *)
(* written back since the last good flush, pkept: which parities, as in     *)
(* ram.parity, the kept entries (D56); redo: a flush was refused since, so the next    *)
(* sync writes them again before its first flush.                          *)
Start(L, T, bit, log) ==
    [pbit |-> Each(Written # {}), pq |-> Each(FALSE), pt |-> Each(Written # {}), pc |-> "idle", L |-> L, T |-> T, eg |-> All(0), ep |-> All(0), tbl |-> All(0), first |-> {}, bit |-> bit, dirty |-> FALSE, log |-> log, relog |-> FALSE, marked |-> log,
     stuck |-> FALSE, cache |-> All(None), since |-> {}, unsure |-> {}, zero |-> {}, clears |-> FALSE,
     pent |-> None, parity |-> Each(None), before |-> Each(None), fg |-> Each(0), fp |-> Each(0), ft |-> Each(0), fq |-> Each(0), half |-> FALSE,
     loose |-> {}, looseF |-> FALSE, ahead |-> FALSE, missed |-> FALSE, wait |-> FALSE, psince |-> FALSE, taken |-> FALSE, broken |-> FALSE, due |-> {},
     failed |-> {}, erred |-> FALSE, serving |-> FALSE, misled |-> FALSE, shut |-> FALSE, own |-> FALSE,
     defer |-> None, nent |-> None, ending |-> FALSE, kept |-> All(None), pkept |-> {}, redo |-> FALSE,
     again |-> FALSE]

Init ==
    LET value == [c \in Chunks |-> IF c \in Written THEN Old ELSE Zero]
        crc == [c \in Chunks |-> IF c \in Written THEN Old ELSE Empty] IN
    /\ dev = [data |-> value, E |-> [c \in Chunks |-> P(crc[c], crc[c], 0)], W |-> [c \in Chunks |-> c \in Written],
              X |-> All(0), par |-> Each(value), F |-> Each(P(value, value, 0)), XF |-> Each(0), PB |-> Each(Written # {}), G |-> FALSE]
    /\ vol = NoVol
    /\ ram = [Start(crc, crc, Written, FALSE) EXCEPT !.own = TRUE, !.parity = Each(value), !.before = Each(value)]
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, failures |-> 0, losses |-> 0, damage |-> 0, lies |-> 0,
            exposed |-> FALSE, cached |-> [data |-> All(None), par |-> Each(None)]]
    /\ hist = [c \in Chunks |-> NewHistory(value[c])]

-----------------------------------------------------------------------------
Known == ram.log /\ ~ram.relog

(* How a write ends: "ok"; "lost", which the driver takes for ok; "fails". *)
Ends(x) == {"ok"} \cup (IF x \in Losing /\ n.losses < MaxLosses THEN {"lost"} ELSE {})
                  \cup (IF x \in Failing /\ n.failures < MaxFailures THEN {"fails"} ELSE {})
Count(end) == CASE end = "ok" -> n
                [] end = "lost" -> [n EXCEPT !.losses = @ + 1]
                [] end = "fails" -> [n EXCEPT !.failures = @ + 1]

Over(new, old) == [c \in DOMAIN old |-> IF new[c] # None THEN new[c] ELSE old[c]]
(* A flush that succeeds, at the step which; one that lies leaves the cache *)
(* as it was, for the next flush or a crash.                                *)
Landed == [data |-> Over(vol.data, dev.data), E |-> Over(vol.E, dev.E), W |-> Over(vol.W, dev.W),
           X |-> Over(vol.X, dev.X), par |-> Over(vol.par, dev.par), F |-> Over(vol.F, dev.F), XF |-> Over(vol.XF, dev.XF), PB |-> Over(vol.PB, dev.PB),
           G |-> IF vol.G # None THEN vol.G ELSE dev.G]
FlushOk(which) ==
    \/ which \in Lying /\ n.lies < MaxLies /\ vol # NoVol /\ n' = [n EXCEPT !.lies = @ + 1] /\ UNCHANGED <<dev, vol>>
    \/ /\ dev' = Landed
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
             \/ \E x \in {"par", "F", "XF", "PB"}, i \in Rows :
                  vol[x][i] # None /\ dev' = [dev EXCEPT ![x][i] = vol[x][i]] /\ vol' = [vol EXCEPT ![x][i] = None]
             \/ vol.G # None /\ dev' = [dev EXCEPT !.G = vol.G] /\ vol' = [vol EXCEPT !.G = None]
          /\ UNCHANGED n
       \/ /\ \/ \E c \in Chunks : n.cached.data[c] # None /\ n' = [n EXCEPT !.cached.data[c] = None,
                                                                  !.exposed = @ \/ Exposes(c)]
             \/ \E i \in Rows : n.cached.par[i] # None /\ n' = [n EXCEPT !.cached.par[i] = None]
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
    /\ \E i \in Rows : \/ dev' = [dev EXCEPT !.par[i] = All(Garbage)] /\ UNCHANGED vol
                       \/ vol' = [vol EXCEPT !.par[i] = All(Garbage)] /\ UNCHANGED dev
Misdirected ==
    /\ \/ \E c \in Chunks :
            /\ n.cached.data[c] # None
            /\ \/ \E d \in Chunks \ {c} :
                    OnData(d) /\ n' = [n EXCEPT !.cached.data[c] = None, !.damage = @ + 1,
                                                !.exposed = @ \/ Exposes(c) \/ Exposes(d)]
               \/ OnPar /\ n' = [n EXCEPT !.cached.data[c] = None, !.damage = @ + 1, !.exposed = @ \/ Exposes(c)]
       \/ \E i \in Rows, d \in Chunks :
            /\ n.cached.par[i] # None
            /\ OnData(d) /\ n' = [n EXCEPT !.cached.par[i] = None, !.damage = @ + 1, !.exposed = @ \/ Exposes(d)]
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
         dp \in SUBSET (IF "par" \in Dropping THEN {i \in Rows : held.par[i] # None} ELSE {}),
         df \in SUBSET (IF "E" \in Dropping THEN {i \in Rows : held.F[i] # None} ELSE {}) :
         /\ vol' = [held EXCEPT !.data = [c \in Chunks |-> IF c \in dd THEN None ELSE @[c]],
                                !.E = [c \in Chunks |-> IF c \in de THEN None ELSE @[c]],
                                !.par = [i \in Rows |-> IF i \in dp THEN None ELSE @[i]],
                                !.F = [i \in Rows |-> IF i \in df THEN None ELSE @[i]]]
         /\ hist' = [c \in Chunks |-> IF c \in dd /\ vol.data[c] # None THEN WriteLost(h[c], Before(c, dev.data[c])) ELSE h[c]]
         /\ n' = [n EXCEPT !.failures = @ + 1, !.exposed = @ \/ \E c \in dd : Exposes(c)]
FlushFails(which, h) == FailsWith(which, vol, h)

(* A drive with no FUA has it emulated, by a flush after the write, which    *)
(* may be refused: the write fails, though it may be in the cache still, and *)
(* the device may drop writes that ended well before. So the driver takes a  *)
(* write with FUA that fails for a refused flush, whatever it was for, and    *)
(* has the next sync write the kept entries again (AfterFua, 112), and the    *)
(* blocks of entries that went with no FUA (D62, point 3).                    *)
Kept == ram.kept # All(None) \/ ram.pkept # {} \/ ram.loose # {} \/ ram.looseF
Refused(r) == [r EXCEPT !.redo = Kept, !.missed = FALSE]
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
    /\ n' = [n EXCEPT !.lies = @ + 1, !.cached = [data |-> All(None), par |-> Each(None)],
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
(* which encodes it alone (D42, point 3). In general as many members are    *)
(* solved for as there are parities good, those that fail their CRC among   *)
(* them, by every choice of parities; in a stripe marked also with any of  *)
(* the others among them, whatever its CRC and its bit say, as a crash may *)
(* have come between the write of one and that of the parities (D68, point *)
(* 9).                                                                     *)
Xor(a, b) == <<<<0, 1, 2, 3>>, <<1, 0, 3, 2>>, <<2, 3, 0, 1>>, <<3, 2, 1, 0>>>>[a + 1][b + 1]
Times(a, b) == <<<<0, 0, 0, 0>>, <<0, 1, 2, 3>>, <<0, 2, 3, 1>>, <<0, 3, 1, 2>>>>[a + 1][b + 1]
RECURSIVE Code(_, _, _)
Code(i, v, S) == IF S = {} THEN Zero
                 ELSE LET d == CHOOSE x \in S : TRUE IN Xor(Times(IF i = 1 THEN 1 ELSE d, v[d]), Code(i, v, S \ {d}))
ParityCrcs(i) == (IF ram.psince THEN {ram.parity[i]} ELSE {ram.parity[i], ram.before[i]}) \ {Empty}
ParityGood(i) == /\ \A d \in Chunks : Par(i)[d] # Garbage
                 /\ Par(i) \in ParityCrcs(i)
Others(c) == {d \in Chunks \ {c} : d \notin ram.bit /\ Data(d) # Bad}
Takes(v, c) ==
    IF ram.marked THEN v = ram.L[c] /\ v # Empty /\ (Fresh(c) \/ v = ram.T[c]) ELSE v \in Accepts(c)
Solutions(c, lost, S, known) ==
    {v \in 0..3 : \E w \in [lost \ {c} -> 0..3] : \A i \in S :
        Code(i, [d \in Chunks |-> IF d = c THEN v ELSE IF d \in lost THEN w[d] ELSE known[d]], Chunks) = Code(i, Par(i), Chunks)}
Solved(c) ==
    IF ram.defer = c THEN {ram.nent}
    ELSE LET known(below) == [d \in Chunks |-> IF d \in ram.bit \cup below THEN Data(d) ELSE Zero]
             lost == {c} \cup {d \in ram.bit \ {c} : ~Passes(d)} \cup ({ram.defer} \ {None})
             good == {i \in Rows : ParityGood(i)}
             tried == IF ram.marked THEN SUBSET (Chunks \ lost) ELSE {{}} IN
         UNION {UNION {Solutions(c, lost \cup more, S, known(below)) : S \in {R \in SUBSET good : Cardinality(R) = Cardinality(lost \cup more)}} :
                    more \in tried, below \in SUBSET Others(c)}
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
    /\ \E v \in 0..3 :
         /\ IF ram.cache[c] # None THEN v = ram.cache[c]
            ELSE IF c \notin ram.bit THEN v = Zero ELSE IF ram.kept[c] # None THEN v = ram.kept[c]
            ELSE Passes(c) /\ v = Data(c) /\ (Two(c) => ram.shut)
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
         /\ ram' = IF OnDevice(c) THEN Took(c, v) ELSE ram
    /\ UNCHANGED <<dev, vol, n>>

(* A value written in place, with FUA. *)
InPlace(c, v) ==
    \/ /\ dev' = [dev EXCEPT !.data[c] = v]
       /\ vol' = [vol EXCEPT !.data[c] = None]
       /\ n' = [n EXCEPT !.cached.data[c] = None]
    \/ /\ "data" \in Losing /\ n.losses < MaxLosses
       /\ n' = [n EXCEPT !.losses = @ + 1, !.cached.data[c] = v]
       /\ UNCHANGED <<dev, vol>>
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
       /\ ram' = [ram EXCEPT !.L[c] = v, !.T[c] = v, !.eg[c] = @ + 1, !.ep[c] = ram.eg[c] + 1, !.loose = @ \ {c}]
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
(* A stripe marked for its resync, which computes its parity anew: what waits *)
(* for the old one is dropped, and one given up is tried again (159).        *)
Marks(r) == [r EXCEPT !.marked = TRUE, !.stuck = FALSE, !.pent = None, !.ahead = FALSE]

(* A write back waits for a sync, the barrier, if its chunk was written     *)
(* back since the last flush, or its entries wait to be zeroed, or its bit  *)
(* is clear while a clear is not durable. Old data that fails its CRC is    *)
(* rebuilt and written in place first (91), and a member with two CRCs in   *)
(* force settled, as the data that tells which is right may be in the cache *)
(* of the device only (97). A first write back has no CRC before.            *)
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
(* the parity, which no later delta puts right (120, D66). And until a member *)
(* whose data fails its CRC is rebuilt and written in place (Mend, point 4 of *)
(* D42): the operation writes over what gives it, the member and then the     *)
(* parities, and a crash between the two leaves neither.                      *)
Mends(d) == ram.marked /\ d \in ram.bit /\ ~Passes(d) /\ ~Two(d) /\ Rebuilds(d)
Mend(d) ==
    /\ Works /\ Mends(d)
    /\ InPlace(d, CHOOSE v \in Rebuilt(d) : TRUE)
    /\ UNCHANGED <<ram, hist>>
NotSettled(d) == SettleDue(d) \/ d \in ram.unsure \/ Mends(d)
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

(* The entry of a member as its write back sends it.                         *)
EntryOf(c) == P(ram.cache[c], Prev(c), ram.eg[c] + 1)

(* A stripe at rest: nothing of it written since the last flush, nothing     *)
(* deferred, no parity entry waiting, and its parities read and good, as     *)
(* their CRCs go before any data (D68).                                      *)
AtRest == ~ram.marked /\ ram.since = {} /\ ram.defer = None /\ ram.pent = None /\ ~ram.psince /\ \A i \in Rows : ParityGood(i)
(* The members that may go in one write back there, their old data read and  *)
(* accepted; where it is not, the stripe is marked, by the way of one member. *)
Goes(S) == /\ S # {} /\ S \subseteq Dirty /\ AtRest
           /\ \A c \in S : c \notin ram.failed /\ Ready(c) /\ ~Repairs(c) /\ (c \in ram.bit => Passes(c))
Under(c) == IF c \in ram.bit THEN Data(c) ELSE Zero
SetPar(S, i) == [c \in Chunks |-> IF c \notin S THEN Par(i)[c] ELSE IF Par(i)[c] = Under(c) THEN ram.cache[c] ELSE Garbage]
Paired(d, S) == [d EXCEPT !.E = [c \in Chunks |-> IF c \in S THEN EntryOf(c) ELSE @[c]],
                          !.F = [i \in Rows |-> P(SetPar(S, i), Par(i), ram.fg[i] + 1)]]

(* By a stripe operation, which takes the deferred member from the parity   *)
(* of new data when it catches up and reads it when it resyncs, and then    *)
(* gives that parity back, the others once they are settled; without parity in a stripe stuck or left stale.  *)
(* Else by read-modify-write, its old data verified, or its stripe marked   *)
(* instead, though not while a parity entry of the stripe is in RAM only: it *)
(* may be all that gives that data, so it is written first and the member    *)
(* rebuilt by it (Repairs, 91, 162). Deferred, the member is not read the   *)
(* first time, and read and verified the next, so that its change goes into *)
(* the parity of new data.                                                  *)
WriteBack(c) ==
    /\ Works /\ ram.cache[c] # None /\ c \notin ram.failed /\ Known /\ Ready(c) /\ ~Repairs(c)
    /\ c \in ram.bit /\ ~Passes(c) => ram.pent = None
    /\ \E way \in {w \in Ways(c) : (w \in {"op", "catchup"} => ~Unsettled(c)) /\ (w = "rmw" => ~Goes({c}))} :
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
           e == EntryOf(c)
           loose == IF c \notin ram.bit THEN ram.loose \cup {c} ELSE ram.loose \ {c}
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
                        THEN [Marks(ram) EXCEPT !.L[c] = v, !.T[c] = Prev(c), !.eg[c] = e.g, !.loose = loose,
                                                !.since = @ \cup {c}, !.unsure = @ \cup {c},
                                                !.due = @ \ {c}, !.failed = @ \cup {c}, !.erred = TRUE, !.defer = defer,
                                                !.nent = nent]
                        ELSE [ram EXCEPT !.L[c] = v, !.T[c] = Prev(c), !.eg[c] = e.g, !.ep[c] = e.g, !.loose = loose,
                                         !.ahead = FALSE, !.wait = Split /\ way # "defer",
                                         !.first = IF c \in ram.bit THEN @ ELSE @ \cup {c},
                                         !.since = @ \cup {c}, !.due = @ \ {c}, !.cache[c] = None, !.kept[c] = v,
                                         !.bit = @ \cup {c}, !.dirty = @ \/ c \notin ram.bit,
                                         !.pent = pent,
                                         !.marked = stale, !.stuck = FALSE, !.defer = defer, !.nent = nent]
              /\ hist' = IF end = "lost" THEN [hist EXCEPT ![c] = WriteLost(@, old)] ELSE hist
              /\ n' = [Count(end) EXCEPT !.exposed = @ \/ exposed, !.cached.data[c] = IF end = "lost" THEN v ELSE None]

(* The write back of some dirty members of a stripe at rest, a first write    *)
(* among them or not (D68): their pairs and those of the parities, both       *)
(* copies of each block, with no FUA, a flush, one copy of each block read    *)
(* back; then the data and the parities, in no order. No sync comes between   *)
(* the pairs and the data, as the table would take the CRC of the data that   *)
(* is there out of force. The parities wait here as those of any write back   *)
(* do, their entries ahead of them. So a CRC in force is durable before the   *)
(* data, and no crash leaves a member with none.                              *)
Knows(S) == [ram EXCEPT !.L = [c \in Chunks |-> IF c \in S THEN ram.cache[c] ELSE @[c]], !.T = [c \in Chunks |-> IF c \in S THEN Prev(c) ELSE @[c]],
                        !.eg = [c \in Chunks |-> IF c \in S THEN @[c] + 1 ELSE @[c]], !.parity = [i \in Rows |-> SetPar(S, i)],
                        !.before = [i \in Rows |-> Par(i)], !.fg = [i \in Rows |-> @[i] + 1], !.looseF = FALSE, !.loose = @ \ S,
                        !.since = @ \cup S, !.due = @ \ S]
Wrote(r, S) == [r EXCEPT !.ep = [c \in Chunks |-> IF c \in S THEN ram.eg[c] + 1 ELSE @[c]], !.first = @ \cup (S \ ram.bit),
                         !.cache = [c \in Chunks |-> IF c \in S THEN None ELSE @[c]], !.kept = [c \in Chunks |-> IF c \in S THEN ram.cache[c] ELSE @[c]],
                         !.bit = @ \cup S, !.dirty = @ \/ S \ ram.bit # {}]
WriteBatch(S) ==
    /\ Works /\ Known /\ Goes(S)
    /\ \/ \E lost \in SUBSET (IF "data" \in Losing THEN S ELSE {}),
            how \in {"flushed"} \cup (IF "lead" \in Lying /\ n.lies + (IF Split THEN 2 ELSE 1) <= MaxLies THEN {"lies"} ELSE {})
                                \cup (IF ~ReadsBack /\ "pairs" \in Lying /\ n.lies < MaxLies THEN {"gone"} ELSE {}) :
            /\ n.losses + Cardinality(lost) <= MaxLosses
            /\ dev' = IF how = "flushed" THEN Paired(Landed, S) ELSE dev
            /\ vol' = [(IF how = "lies" THEN Paired(vol, S) ELSE NoVol) EXCEPT
                          !.data = [c \in Chunks |-> IF c \in S \ lost THEN ram.cache[c] ELSE @[c]]]
            /\ ram' = [Wrote(Knows(S), S) EXCEPT !.ahead = TRUE, !.wait = Split, !.pent = Entry(TRUE, Chunks, All(None), SetPar(S, 1))]
            /\ hist' = [c \in Chunks |-> IF c \in lost THEN WriteLost(hist[c], Under(c)) ELSE hist[c]]
            /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost), !.lies = @ + (CASE how = "flushed" -> 0 [] how = "lies" /\ Split -> 2 [] OTHER -> 1),
                              !.cached.data = [c \in Chunks |-> IF c \in lost THEN ram.cache[c] ELSE IF c \in S \/ how = "gone" THEN None ELSE @[c]]]
       (* the data of one refused, taken by the device or not: the stripe is marked, the others are written *)
       \/ /\ "data" \in Failing /\ n.failures < MaxFailures
          /\ \E f \in S : \E took \in SUBSET {f} :
               /\ dev' = Paired(Landed, S)
               /\ vol' = [NoVol EXCEPT !.data = [c \in Chunks |-> IF c \in (S \ {f}) \cup took THEN ram.cache[c] ELSE None]]
               /\ ram' = [Marks(Wrote(Knows(S), S \ {f})) EXCEPT !.unsure = @ \cup {f}, !.failed = @ \cup {f}, !.erred = TRUE]
          /\ n' = [n EXCEPT !.failures = @ + 1] /\ UNCHANGED hist
       (* the flush over the pairs refused, as any flush or as that of a FUA, or a copy read back that fails: no data goes *)
       \/ /\ FailsWith(IF "flush" \in Failing THEN "flush" ELSE "fua", Paired(vol, S), hist)
          /\ ram' = [Marks(AfterFua(Knows(S))) EXCEPT !.unsure = @ \cup S, !.failed = @ \cup S, !.erred = TRUE]

(* The catch-up of the stripe alone: the others read and verified, the      *)
(* deferred member from the parity of new data, which is given back; a      *)
(* stripe that cannot be computed is marked, and the resync tries it (159).  *)
CatchUp ==
    /\ Works /\ ram.defer # None /\ ~ram.marked /\ ram.pent = None /\ ~Unsettled(ram.defer)
    /\ LET whole == [d \in Chunks |-> IF d = ram.defer THEN ram.nent ELSE Member(d)] IN
       ram' = IF \E d \in Chunks : whole[d] = None
              THEN Marks(ram)
              ELSE [ram EXCEPT !.pent = Entry(TRUE, Chunks, All(None), whole), !.defer = None, !.nent = None]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* The parity entry written back, with a barrier of its own; a delta on the *)
(* old parity, if its CRC accepts it. One that is damaged takes none, and    *)
(* the stripe is marked for it, but the others take theirs first: dropped    *)
(* with the mark they would stay as the stripe was before, and a member      *)
(* whose write went astray onto that very parity, one fault, would be given  *)
(* by nothing (163). The entry of each parity goes before   *)
(* it, both copies with FUA, as that of a member; or it went ahead of it,    *)
(* with the pairs of the members. Another member written by then changes the *)
(* parity entry, so the entries that went ahead are of no parity: they go    *)
(* again with it, the CRC before in them that of the parity still there.     *)
NewPar(i) ==
    IF ram.ahead THEN ram.parity[i]
    ELSE [c \in Chunks |-> IF c \notin ram.pent.of THEN Par(i)[c]
                           ELSE IF ram.pent.whole \/ Par(i)[c] = ram.pent.old[c] THEN ram.pent.new[c] ELSE Garbage]
(* The CRC before in the pair of a parity is that of the parity on the       *)
(* device. After a crash, a restart of the host or a write refused RAM has    *)
(* two and knows not which, and the newer may be of a parity that never came  *)
(* there: with that one the parity there would have none, and a crash before  *)
(* it is written leaves it so (151). So it is read first; one that fails both *)
(* is damaged, and has none to keep.                                          *)
There(i) == IF Par(i) \in ParityCrcs(i) THEN Par(i) ELSE ram.parity[i]
NewF(i) == P(NewPar(i), There(i), ram.fg[i] + 1)
BadRows == IF ram.pent.whole THEN {} ELSE {i \in Rows : ~ParityGood(i)}
ParityDue == Works /\ ram.pent # None /\ ~ram.psince /\ ~ram.wait
ParityWrite ==
    /\ ParityDue
    /\ LET bad == BadRows
           now == ~ram.ahead
           gen(i) == IF now THEN ram.fg[i] + 1 ELSE ram.fg[i] IN
       IF bad = Rows
       THEN ram' = Marks(ram) /\ UNCHANGED <<dev, vol, n>>
       ELSE \E lost \in SUBSET (IF "par" \in Losing THEN Rows \ bad ELSE {}) :
              /\ n.losses + Cardinality(lost) <= MaxLosses
              /\ dev' = IF now THEN [dev EXCEPT !.F = [i \in Rows |-> IF i \in bad THEN @[i] ELSE NewF(i)]] ELSE dev
              /\ vol' = [vol EXCEPT !.par = [i \in Rows |-> IF i \in lost \cup bad THEN @[i] ELSE NewPar(i)],
                                    !.F = IF now THEN [i \in Rows |-> IF i \in bad THEN @[i] ELSE None] ELSE @]
              /\ ram' = [IF bad = {} THEN ram ELSE Marks(ram) EXCEPT
                            !.pent = None, !.parity = [i \in Rows |-> IF i \in bad THEN @[i] ELSE NewPar(i)],
                            !.before = IF now THEN [i \in Rows |-> IF i \in bad THEN @[i] ELSE There(i)] ELSE @,
                            !.fg = [i \in Rows |-> IF i \in bad THEN @[i] ELSE gen(i)], !.fp = [i \in Rows |-> IF i \in bad THEN @[i] ELSE gen(i)],
                            !.looseF = @ /\ ~now, !.pbit = Each(TRUE), !.ahead = FALSE, !.psince = TRUE, !.pkept = Rows \ bad]
              /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost),
                                !.cached.par = [i \in Rows |-> IF i \in lost THEN NewPar(i) ELSE IF i \in bad THEN @[i] ELSE None]]
    /\ UNCHANGED hist

(* The write of a parity refused, of one or of more, though the device may   *)
(* have taken it: the stripe is marked, so that the resync computes them all *)
(* anew, also where one alone was refused, and till then the entries that    *)
(* went before them keep both CRCs (138). No flush from above fails by it,   *)
(* as the data is whole.                                                     *)
ParityRefused ==
    /\ "par" \in Failing /\ n.failures < MaxFailures
    /\ ParityDue /\ BadRows = {}
    /\ LET now == ~ram.ahead IN
       \E bad \in (SUBSET Rows) \ {{}} : \E took \in {t \in SUBSET Rows : Rows \ bad \subseteq t} :
         /\ dev' = IF now THEN [dev EXCEPT !.F = [i \in Rows |-> NewF(i)]] ELSE dev
         /\ vol' = [vol EXCEPT !.par = [i \in Rows |-> IF i \in took THEN NewPar(i) ELSE @[i]], !.F = IF now THEN Each(None) ELSE @]
         /\ ram' = [Marks(ram) EXCEPT !.parity = [i \in Rows |-> NewPar(i)], !.before = IF now THEN [i \in Rows |-> There(i)] ELSE @,
                                      !.fg = IF now THEN [i \in Rows |-> @[i] + 1] ELSE @, !.looseF = @ /\ ~now, !.pkept = {}]
         /\ n' = [n EXCEPT !.failures = @ + 1, !.cached.par = [i \in Rows |-> IF i \in took THEN None ELSE @[i]]]
    /\ UNCHANGED hist

(* The block of these entries written for a parity of another stripe, with   *)
(* FUA or in a batch of its own with none: ours go with it as RAM has them,  *)
(* and the next sync publishes its generation. That would take the CRC      *)
(* before of a parity out of force that a crash has left on the device: no   *)
(* CRC accepts it then, and a member whose write the device lost, which it   *)
(* alone still gives, is lost too. So both stay in force until the parity is *)
(* written: while its stripe is marked, or it is in RAM only. Here the        *)
(* generation of ours waits; on the device it is the mark of D61, which      *)
(* holds no other stripe back (138).                                         *)
BothInForce(i) == ~ram.psince /\ ram.parity[i] # ram.before[i] /\ (ram.ahead \/ ram.marked \/ ram.pent # None)
NeighborF ==
    /\ Shared /\ Works /\ \A i \in Rows : ram.fg[i] < 4
    /\ LET f == [i \in Rows |-> P(ram.parity[i], ram.before[i], ram.fg[i] + 1)] IN
       \E fua \in BOOLEAN :
         /\ dev' = IF fua THEN [dev EXCEPT !.F = f] ELSE dev
         /\ vol' = [vol EXCEPT !.F = IF fua THEN Each(None) ELSE f]
         /\ ram' = [ram EXCEPT !.fg = [i \in Rows |-> @[i] + 1], !.fp = [i \in Rows |-> IF BothInForce(i) THEN @[i] ELSE ram.fg[i] + 1],
                               !.looseF = ~fua]
    /\ UNCHANGED <<n, hist>>

(* The resync of the stripe marked: every member read and verified, or      *)
(* rebuilt and written in place, a deferred one from the parity of new      *)
(* data, which is given back then. If one cannot be had, once more without   *)
(* the parity of new data, which makes its member an unknown though the      *)
(* parity on the device may encode it as it is, discarded or written again   *)
(* with the same data; then the stripe is stuck (159). Not before every      *)
(* member is settled, see NotSettled, nor before the clear of a member       *)
(* discarded is durable, as the parity it writes over may be all that gives  *)
(* its data till then (91).                                                  *)
Resync ==
    /\ Works /\ ram.marked /\ ~ram.stuck /\ ~ram.clears /\ \A c \in Chunks : ~NotSettled(c)
    /\ LET whole == [c \in Chunks |-> Member(c)] IN
       IF \E c \in Chunks : whole[c] = None
       THEN ram' = [ram EXCEPT !.stuck = ram.defer = None, !.defer = None, !.nent = None] /\ UNCHANGED <<dev, vol, n>>
       ELSE /\ ram' = [ram EXCEPT !.marked = FALSE, !.pent = Entry(TRUE, Chunks, All(None), whole), !.defer = None,
                                  !.nent = None]
            /\ LET anew == {c \in ram.bit : ~Passes(c)} IN
               \E lost \in {{}} \cup (IF "data" \in Losing /\ n.losses < MaxLosses THEN {{c} : c \in anew} ELSE {}) :
                 /\ dev' = [dev EXCEPT !.data = [c \in Chunks |-> IF c \in anew \ lost THEN whole[c] ELSE @[c]]]
                 /\ vol' = [vol EXCEPT !.data = [c \in Chunks |-> IF c \in anew \ lost THEN None ELSE @[c]]]
                 /\ n' = [n EXCEPT !.losses = @ + Cardinality(lost),
                                   !.cached.data = [c \in Chunks |-> IF c \in lost THEN whole[c] ELSE IF c \in anew THEN None ELSE @[c]]]
    /\ UNCHANGED hist

(* A discard, before a pass takes its flush: after the log, the     *)
(* entry of the cache dropped, the bit clear, the stripe marked, the        *)
(* entries left for the next sync. Of a member written, it waits until the  *)
(* parity entry is written back, as the mark would drop the deltas it holds, *)
(* by which a member whose write the device lost is still rebuilt; the      *)
(* parity of new data stays until the resync. In a stripe left by a crash it  *)
(* waits for no resync, as a rebuild there tries the member discarded as an   *)
(* unknown too (144), so what it was solved with is still there.              *)
Discard(c) ==
    /\ Discards /\ Works /\ ~ram.taken /\ n.writes < MaxWrites /\ (c \in ram.bit => Known /\ ram.pent = None)
    /\ ram' = IF c \in ram.bit
              THEN [Marks(ram) EXCEPT !.cache[c] = None, !.failed = @ \ {c}, !.bit = @ \ {c}, !.dirty = TRUE,
                                      !.zero = @ \cup {c}, !.clears = TRUE, !.kept[c] = None,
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
Clearable == ram.log /\ ~ram.marked /\ ram.pent = None /\ ram.defer = None /\ Dirty = {} /\ ram.fp = ram.ft
SyncDue == ram.clears \/ ram.since # {} \/ ram.zero # {} \/ ram.dirty \/ ram.psince \/ ram.relog \/ Clearable \/ ram.ep # ram.tbl
           \/ ram.fp # ram.ft \/ vol # NoVol

SyncStart ==
    /\ Works
    /\ LET serving == ram.taken /\ ram.due = {} /\
                      (ram.broken \/ (ram.pent = None /\ (ram.marked => ram.stuck \/ (ram.clears /\ ~ram.ending)) /\ (ram.ending => ram.defer = None))) IN
       /\ serving \/ SyncDue \/ ram.redo
       /\ ram' = [ram EXCEPT !.pc = IF ram.redo THEN "redo" ELSE "flush1", !.serving = serving]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* The kept entries, after a flush refused, as it may have dropped them: the *)
(* next sync writes them again, the same data and parity, before its first  *)
(* flush (D56), and the entries that went with no FUA; or, after the third refusal in a row, lets them go, with a  *)
(* warning, its flush from above failed already, and marks the stripe, so   *)
(* that its bit stays until a resync has made its parity anew. A stripe     *)
(* stuck is tried again once kept data or a kept parity of it is written, as  *)
(* after any write back of a member (point 7 of D37): what a refused flush   *)
(* dropped, or a cache lost, may be all that was missing (159).              *)
Released(r) == [r EXCEPT !.kept = All(None), !.pkept = {}]
SyncRedo ==
    /\ ram.pc = "redo"
    /\ \/ /\ vol' = [vol EXCEPT !.data = [c \in Chunks |-> IF ram.kept[c] # None THEN ram.kept[c] ELSE @[c]],
                                !.E = [c \in Chunks |-> IF c \in ram.loose THEN P(ram.L[c], ram.T[c], ram.eg[c]) ELSE @[c]],
                                !.F = [i \in Rows |-> IF ram.looseF THEN P(ram.parity[i], ram.before[i], ram.fg[i]) ELSE @[i]],
                                !.par = [i \in Rows |-> IF i \in ram.pkept THEN ram.parity[i] ELSE @[i]]]
          /\ ram' = [ram EXCEPT !.pc = "flush1", !.redo = FALSE, !.stuck = @ /\ ram.kept = All(None) /\ ram.pkept = {}]
          /\ n' = [n EXCEPT !.cached = [data |-> [c \in Chunks |-> IF ram.kept[c] # None THEN None ELSE @.data[c]],
                                         par |-> [i \in Rows |-> IF i \in ram.pkept THEN None ELSE @.par[i]]]]
       \/ LetGo /\ ram' = [Marks(Released(ram)) EXCEPT !.pc = "flush1", !.redo = FALSE] /\ UNCHANGED <<vol, n>>
    /\ UNCHANGED <<dev, hist>>

(* A sync that fails amid a pass ends its write backs: the entries left are *)
(* given up, and the flush from above fails for them, also where a write     *)
(* from above comes over one of them before the pass ends (54, 122).         *)
GivesUp == ram' = [Refused(ram) EXCEPT !.half = FALSE, !.pc = "idle", !.serving = FALSE, !.taken = @ /\ ~ram.serving, !.broken = TRUE,
                                       !.failed = @ \cup ram.due, !.erred = @ \/ ram.due # {}, !.due = {}, !.again = FALSE, !.fq = Each(0)]

(* One copy of each block of entries that went with no FUA is read back     *)
(* after the first flush: the device may have lost its cache with nothing    *)
(* told (115), and the table would make every entry of the block stale (121). *)
(* Not there, what is kept goes again, once; not there again, the sync fails *)
(* as by a refused flush (117). So are entries zeroed after the last flush:  *)
(* one that is not there goes again with the next sync. At the level strict  *)
(* all that was written since the last good flush is read back so, the data  *)
(* and the parities (point 2 of D63, 165). And a parity that                 *)
(* this flush has covered has its new CRC alone in RAM, published or not: the *)
(* one before accepts it only if the device has lost the write, and the next  *)
(* parity would be computed from the old one (150).                           *)
IsPair == /\ \A c \in ram.loose : Of("E", c).g >= ram.eg[c]
          /\ ram.looseF => \A i \in Rows : Of("F", i).g >= ram.fg[i]
          /\ Split => /\ \A c \in Chunks : ram.kept[c] # None => Data(c) = ram.kept[c]
                      /\ \A i \in ram.pkept : Par(i) = ram.parity[i]
SyncFlush1 ==
    /\ ram.pc = "flush1"
    /\ \/ /\ IsPair /\ FlushOk("flush1") /\ UNCHANGED hist
          /\ ram' = [Released(ram) EXCEPT !.pc = "bits", !.wait = FALSE, !.loose = {}, !.looseF = FALSE, !.missed = FALSE,
                                          !.before = [i \in Rows |-> IF i \in ram.pkept THEN ram.parity[i] ELSE @[i]]]
       \/ ~IsPair /\ ~ram.missed /\ FlushOk("flush1") /\ ram' = [ram EXCEPT !.pc = "redo", !.missed = TRUE] /\ UNCHANGED hist
       \/ ~IsPair /\ ram.missed /\ FlushOk("flush1") /\ GivesUp /\ hist' = Answer(FALSE)
       \/ FlushFails("flush", Answer(FALSE)) /\ GivesUp

(* The bits and the table published in one batch before the ack: the CRC   *)
(* before of each member written back goes out of force. Once the flush    *)
(* succeeds those members are no longer fresh. While the parity entry of    *)
(* the stripe is only in RAM, a sync of a barrier leaves every member       *)
(* written since the last one as that had it (103), also one whose parity   *)
(* is written: the data another one wrote since is durable now, and the     *)
(* parity on the device is not of it, so if the device has lost the write   *)
(* of the first and a crash comes nothing gives its new value, and its data *)
(* before, which is there, would have no CRC (154). One whose write back    *)
(* failed keeps both CRCs.                                                  *)
(* The generation of the parities, fp, is that of their entries only once  *)
(* they are written too: published while they wait, it would take the CRC  *)
(* they pass out of force. Their block is of 56 stripes: while a parity of *)
(* another one waits, a sync leaves its generation as it was (fq), and the *)
(* bit of ours in the log with it, see Clearable (98). Where that leaves   *)
(* nothing to publish the sync has no second flush.                        *)
Holds == IF ram.serving \/ ram.pent = None THEN {} ELSE ram.since \ (ram.unsure \cup ram.zero)
PubW == [c \in Chunks |-> c \in ram.bit \ (Holds \cap ram.first)]
PubX == [c \in Chunks |-> IF c \in Holds THEN ram.tbl[c] ELSE ram.ep[c]]
Done == {c \in ram.since : Fresh(c)} \ (ram.zero \cup Holds)
SyncBits ==
    /\ ram.pc = "bits"
    /\ \E held \in IF Shared /\ ~ram.again /\ ~ram.half THEN BOOLEAN ELSE {FALSE} :
         LET fq == IF ram.again \/ ram.half THEN ram.fq ELSE IF held THEN ram.ft ELSE ram.fp
             pq == IF ram.again \/ ram.half THEN ram.pq ELSE ram.pbit IN
         IF ram.dirty \/ PubX # ram.tbl \/ fq # ram.ft \/ pq # ram.pt
         THEN /\ vol' = [vol EXCEPT !.W = PubW, !.X = PubX, !.XF = fq, !.PB = pq]
              /\ ram' = [ram EXCEPT !.pc = "flush2", !.fq = fq, !.pq = pq]
         ELSE ram' = [ram EXCEPT !.pc = "ack"] /\ UNCHANGED vol
    /\ UNCHANGED <<dev, n, hist>>

(* The publication is read back after its flush, before the ack: the device *)
(* may have lost its cache since the write, and the flush succeeds then     *)
(* with nothing left (115). Not there, it is written again, once; and not   *)
(* there again, the sync fails as by a refused flush (117). At the level     *)
(* strict it goes in two halves, two places of it and a flush, "split", then *)
(* the third and another, so that one that lies leaves it durable by the     *)
(* ack (96, 168, D60): here the same publication twice.                      *)
IsThere == Over(vol.W, dev.W) = PubW /\ Over(vol.X, dev.X) = PubX /\ Over(vol.XF, dev.XF) = ram.fq /\ Over(vol.PB, dev.PB) = ram.pq
Half == IF Split /\ ~ram.half THEN "split" ELSE "flush2"
SyncFlush2 ==
    /\ ram.pc = "flush2"
    /\ \/ ~IsThere /\ ~ram.again /\ FlushOk(Half) /\ ram' = [ram EXCEPT !.pc = "bits", !.again = TRUE] /\ UNCHANGED hist
       \/ ~IsThere /\ ram.again /\ FlushOk(Half) /\ GivesUp /\ hist' = Answer(FALSE)
       \/ Half = "split" /\ IsThere /\ FlushOk(Half) /\ ram' = [ram EXCEPT !.pc = "bits", !.half = TRUE] /\ UNCHANGED hist
       \/ /\ Half = "flush2" /\ IsThere /\ FlushOk(Half)
          /\ ram' = [Released(ram) EXCEPT !.pc = "ack", !.dirty = Holds \cap ram.first # {}, !.tbl = PubX, !.since = @ \ Done,
                                           !.T = [c \in Chunks |-> IF c \in Done THEN ram.L[c] ELSE @[c]],
                                           !.first = @ \cap Holds, !.again = FALSE, !.ft = ram.fq, !.fq = Each(0), !.pt = ram.pq, !.pq = Each(FALSE), !.half = FALSE]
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
       /\ ram' = [ram EXCEPT !.pc = IF sent THEN "flush3" ELSE "idle", !.eg = gen, !.loose = @ \cup ram.zero,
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
                                                           !.zero = {}, !.psince = FALSE,
                                                           !.loose = {c \in @ : Of("E", c).g < ram.eg[c]}] /\ hist' = ended
       \/ FlushFails("last", ended) /\ ram' = [Refused(ram) EXCEPT !.pc = "idle"]

-----------------------------------------------------------------------------
(* Faults. *)
Damage(c) ==
    /\ Up /\ n.damage < MaxDamage /\ c \in ram.bit /\ vol.data[c] = None /\ dev.data[c] # Bad
    /\ dev' = [dev EXCEPT !.data[c] = Bad]
    /\ n' = [n EXCEPT !.damage = @ + 1, !.exposed = @ \/ Exposes(c)]
    /\ UNCHANGED <<vol, ram, hist>>
(* For a configuration where only a parity is damaged, in place of Damage.  *)
NoDamage(c) == FALSE
DamageParity ==
    /\ Up /\ n.damage < MaxDamage
    /\ \E i \in Rows : vol.par[i] = None /\ dev.par[i] # All(Garbage) /\ dev' = [dev EXCEPT !.par[i] = All(Garbage)]
    /\ n' = [n EXCEPT !.damage = @ + 1]
    /\ UNCHANGED <<vol, ram, hist>>

Some(old, new, kept) == [c \in DOMAIN old |-> IF c \in kept /\ new[c] # None THEN new[c] ELSE old[c]]
InRows(x) == {i \in Rows : vol[x][i] # None}
(* What a crash finds under way: what the cache holds, and the pairs of a    *)
(* write back of a stripe at rest, or those of the parities elsewhere, some  *)
(* of them on the device and some not, with none of what they go before.   *)
(* The bit of the slot of a parity and the generation of its block of      *)
(* entries are in one block of the header (D64), and are chosen apart      *)
(* here: more than the device does, so what holds here holds.              *)
Flying == {vol} \cup {Paired(vol, S) : S \in {T \in SUBSET Dirty : Works /\ Known /\ Goes(T)}}
          \cup (IF ParityDue /\ ~ram.ahead /\ BadRows # Rows THEN {[vol EXCEPT !.F = [i \in Rows |-> IF i \in BadRows THEN @[i] ELSE NewF(i)]]} ELSE {})
Crash ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ \E v \in Flying :
       LET held(x) == {c \in Chunks : v[x][c] # None}
           rows(x) == {i \in Rows : v[x][i] # None} IN
       \E d \in SUBSET held("data"), e \in SUBSET held("E"), w, g \in BOOLEAN,
          p \in SUBSET rows("par"), f \in SUBSET rows("F"), x \in SUBSET rows("XF"), b \in SUBSET rows("PB") :
         dev' = [data |-> Some(dev.data, v.data, d), E |-> Some(dev.E, v.E, e),
                 W |-> IF w THEN Over(v.W, dev.W) ELSE dev.W, X |-> IF w THEN Over(v.X, dev.X) ELSE dev.X,
                 par |-> Some(dev.par, v.par, p), F |-> Some(dev.F, v.F, f), XF |-> Some(dev.XF, v.XF, x), PB |-> Some(dev.PB, v.PB, b),
                 G |-> IF g /\ v.G # None THEN v.G ELSE dev.G]
    /\ vol' = NoVol
    /\ ram' = [Start(All(Empty), All(Empty), {}, FALSE) EXCEPT !.pc = "down"]
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = [data |-> All(None), par |-> Each(None)]]
    /\ hist' = [c \in Chunks |-> PowerLost(hist[c])]

(* The host restarts, the device keeps its power and its cache. Of the last *)
(* batch of a sync any write may not have been sent; and the entry of a     *)
(* write back, the bit of the stripe or a settle under way, each with  *)
(* FUA, may have come no further than the cache; and of the pairs that go    *)
(* before all data any alone.                                                *)
Batch == ram.pc \in {"flush2", "flush3"}
Taken ==
    {vol} \cup {[vol EXCEPT !.E[c] = P(ram.cache[c], Prev(c), ram.eg[c] + 1)] :
                    c \in {d \in Dirty : Works /\ Known /\ Ready(d) /\ ~Repairs(d)}}
          \cup {[vol EXCEPT !.data[c] = SettleVal(c), !.E[c] = P(SettleVal(c), SettleVal(c), ram.eg[c] + 1)] :
                    c \in {d \in Chunks : Works /\ SettleDue(d)}}
          \cup (IF LogDue THEN {[vol EXCEPT !.G = TRUE]} ELSE {})
          \cup (UNION {{[vol EXCEPT !.E = [c \in Chunks |-> IF c \in es THEN EntryOf(c) ELSE @[c]],
                                   !.F = [i \in Rows |-> IF i \in f THEN P(SetPar(S, i), Par(i), ram.fg[i] + 1) ELSE @[i]]] :
                          es \in SUBSET S, f \in SUBSET Rows} : S \in {T \in SUBSET Dirty : Works /\ Known /\ Goes(T)}})
          \cup (IF Works /\ ram.pent # None /\ ~ram.psince /\ ~ram.ahead /\ BadRows # Rows
                THEN {[vol EXCEPT !.F = [i \in Rows |-> IF i \in f THEN NewF(i) ELSE @[i]]] : f \in SUBSET (Rows \ BadRows)} ELSE {})
HostRestartWith(left) ==
    /\ Up /\ n.restarts < MaxRestarts
    /\ vol' \in left
    /\ ram' = [Start(All(Empty), All(Empty), {}, FALSE) EXCEPT !.pc = "off"]
    /\ n' = [n EXCEPT !.restarts = @ + 1]
    /\ UNCHANGED <<dev, hist>>

(* Amid the write back of a stripe at rest, its pairs on the device, some of *)
(* its data sent; and amid the write of the parities, some of them sent.     *)
RestartAmid ==
    /\ Works /\ Known /\ n.restarts < MaxRestarts
    /\ \/ \E S \in SUBSET Dirty : Goes(S) /\ \E sent \in SUBSET S :
            /\ dev' = Paired(Landed, S)
            /\ vol' = [NoVol EXCEPT !.data = [c \in Chunks |-> IF c \in sent THEN ram.cache[c] ELSE None]]
            /\ n' = [n EXCEPT !.restarts = @ + 1, !.cached.data = [c \in Chunks |-> IF c \in sent THEN None ELSE @[c]]]
       \/ /\ ParityDue /\ BadRows = {}
          /\ LET now == ~ram.ahead IN \E sent \in (SUBSET Rows) \ {{}, Rows} :
               /\ dev' = IF now THEN [dev EXCEPT !.F = [i \in Rows |-> NewF(i)]] ELSE dev
               /\ vol' = [vol EXCEPT !.par = [i \in Rows |-> IF i \in sent THEN NewPar(i) ELSE @[i]], !.F = IF now THEN Each(None) ELSE @]
               /\ n' = [n EXCEPT !.restarts = @ + 1, !.cached.par = [i \in Rows |-> IF i \in sent THEN None ELSE @[i]]]
    /\ ram' = [Start(All(Empty), All(Empty), {}, FALSE) EXCEPT !.pc = "off"]
    /\ UNCHANGED hist
HostRestart ==
    \/ RestartAmid
    \/ HostRestartWith(
        IF Batch
        THEN {[vol EXCEPT !.E = Some(All(None), @, e), !.W = IF w THEN @ ELSE All(None), !.X = IF w THEN @ ELSE All(None),
                          !.XF = Some(Each(None), @, x), !.PB = Some(Each(None), @, b), !.G = IF g THEN @ ELSE None] :
                 e \in SUBSET In("E"), x \in SUBSET InRows("XF"), b \in SUBSET InRows("PB"), w \in BOOLEAN, g \in BOOLEAN}
        ELSE Taken)

(* A table that reads the device, its cache included. A block of the bitmap  *)
(* of written chunks that only the cache holds reads whole, all three places  *)
(* of its group, so nothing tells it from a durable one, and the first sync   *)
(* publishes nothing for it (D57, point 3). A block of the log has its older  *)
(* copy beside it there, and is written again. A clear read may be in the     *)
(* cache only, as the flush of the resume may lie: it counts as not durable   *)
(* until the first sync (97).                                                  *)
Reads(x) == Over(vol[x], dev[x])
ReadBits == {c \in Chunks : Reads("W")[c]}
ReadLog == IF vol.G # None THEN vol.G ELSE dev.G
NewCrcs(x) == [c \in Chunks |-> NewOf(Reads("E")[c], x[c])]
OldCrcs(x) == [c \in Chunks |-> OldOf(Reads("E")[c], x[c])]
OpenedF == [i \in Rows |-> Of("XF", i)]
Opened ==
    LET x == Reads("X") IN
    [Start(NewCrcs(x), OldCrcs(x), ReadBits, ReadLog) EXCEPT
        !.relog = vol.G # None, !.clears = TRUE, !.tbl = x, !.ep = x,
        !.eg = [c \in Chunks |-> Max(Reads("E")[c].g, x[c])],
        !.pbit = Reads("PB"), !.pt = Reads("PB"),
        !.parity = [i \in Rows |-> IF ~Reads("PB")[i] THEN All(Zero) ELSE NewOf(Of("F", i), OpenedF[i])],
        !.before = [i \in Rows |-> IF ~Reads("PB")[i] THEN All(Zero) ELSE OldOf(Of("F", i), OpenedF[i])],
        !.fg = [i \in Rows |-> Max(Of("F", i).g, OpenedF[i])], !.fp = OpenedF, !.ft = OpenedF]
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
    \/ \E c \in Chunks : \/ \E v \in Values(c) : WriteAbove(c, v)
                         \/ ReadAbove(c) \/ RebuildAbove(c) \/ Settle(c) \/ Repair(c) \/ Mend(c) \/ WriteBack(c) \/ Discard(c) \/ Damage(c)
                         \/ InPlaceRefused(c) \/ SettleRefused(c)
    \/ SetLogRefused \/ OtherRefused \/ CacheLost \/ DamageParity \/ NeighborF \/ ParityRefused
    \/ \E S \in (SUBSET Chunks) \ {{}} : WriteBatch(S)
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
(*   only once the data is durable; so entries are zeroed under a clear bit;  *)
(* - the log: a stripe whose bit is clear has the parity of its data.       *)
Durable(c) == IF dev.W[c] THEN dev.data[c] ELSE Zero
FlushKept == \A c \in Chunks : Durable(c) \in hist[c].can
CrcsOf(c) == InForce(dev.E[c], dev.X[c])
OutAfterData == \A c \in Chunks : dev.W[c] /\ Cardinality(CrcsOf(c)) = 1 => dev.data[c] \in CrcsOf(c)
CrcKept == \A c \in Chunks : dev.W[c] => dev.data[c] \in CrcsOf(c)
ClearAfterParity == ~dev.G => \A c \in Chunks, i \in Rows : dev.par[i][c] = Durable(c)

(* A flush from above completes with an error while an entry it covers has  *)
(* failed, also where the write that failed had the value of the one before, *)
(* which no history tells.                                                  *)
StatusKept == ~ram.misled

(* RAM never has the CRC of a parity of nothing, as one computed from a      *)
(* parity not read and verified first would be (34, D68).                   *)
ParityOfData == \A i \in Rows : ram.parity[i] \notin {None, Empty} => \A c \in Chunks : ram.parity[i][c] # Garbage
(* And in a stripe that waits for nothing it is the parity of the data RAM   *)
(* has the CRCs of: a rebuild and every later parity rest on it (150).       *)
ParityRight ==
    Idle /\ ~ram.shut /\ ~ram.marked /\ ram.pent = None /\ ram.defer = None /\ ram.unsure = {} /\ ram.zero = {} =>
        \A i \in Rows : ram.parity[i] \notin {None, Empty} =>
            \A c \in Chunks : ~Two(c) => ram.parity[i][c] = IF c \in ram.bit THEN ram.L[c] ELSE Zero

(* What RAM holds for settled is so on the device: where it has one CRC of a  *)
(* member, or of a parity whose generation is published, and owes no write,   *)
(* the entry there has no other in force, so no later table or crash brings   *)
(* back data, or a parity, that RAM has let go of (150, 152). Not of a parity *)
(* while its entry waits, as the pair may be ahead of it. Each member has an  *)
(* entry and a generation of its own here, so one whose write back failed     *)
(* keeps both CRCs by a generation not published, where in the format the     *)
(* next sync writes its block again with the mark.                            *)
Rests == Idle /\ ~ram.shut /\ ~ram.redo /\ vol.X = All(None)
MembersBelow ==
    Rests => \A c \in ram.bit \ ram.since : ram.L[c] = ram.T[c] /\ ram.L[c] # Empty /\ vol.E[c] = None => CrcsOf(c) \subseteq {ram.L[c]}
ParitiesBelow ==
    Rests /\ ~ram.psince /\ ~ram.ahead /\ ram.pent = None => \A i \in Rows :
        ram.pbit[i] /\ ram.fg[i] = ram.ft[i] /\ ram.parity[i] = ram.before[i] /\ ram.parity[i] \notin {None, Empty} /\ vol.F[i] = None /\ vol.XF[i] = None =>
            InForce(dev.F[i], dev.XF[i]) \subseteq {ram.parity[i]}

(* A stripe is given up, its bit left in the log for good, only while a      *)
(* member of it cannot be had, by its data nor by a rebuild, or is not        *)
(* settled yet, as after a write refused that the device may have taken; the *)
(* resync tries again then (159).                                             *)
StuckForCause == Idle /\ ~ram.shut /\ ram.stuck => \E c \in ram.bit : Member(c) = None \/ SettleDue(c) \/ c \in ram.unsure

(* A publication takes nothing away: a member that what is durable gives      *)
(* before it, by its data or by the parities, a rebuild trying as many         *)
(* members as unknowns as there are parities good that are of the same data    *)
(* (one written since or gone astray is of another), is given after it too,   *)
(* whichever of its blocks a crash keeps, each table with the bitmap that goes *)
(* in one block with it (161). So a CRC goes out of force only once           *)
(* the data it is of is needed no more (103, 154). No crash is needed to see   *)
(* it. Not where a flush may lie, but at the level strict.                     *)
ImageGives(c, W, X, XF, PB) ==
    LET crcs == InForce(dev.E[c], X[c])
        good == {i \in Rows : PB[i] /\ dev.par[i] \in InForce(dev.F[i], XF[i])}
        apart(p) == {d \in Chunks : p[d] \notin {IF W[d] THEN dev.data[d] ELSE Zero, dev.data[d]}} IN
    \/ dev.data[c] \in crcs
    \/ \E p \in {dev.par[i] : i \in good} : p[c] \in crcs /\ Cardinality(apart(p)) <= Cardinality({i \in good : dev.par[i] = p})
PublishedGiven ==
    ram.pc = "flush2" /\ ~ram.shut =>
        \A c \in Chunks : dev.W[c] /\ PubW[c] /\ ImageGives(c, dev.W, dev.X, dev.XF, dev.PB) =>
            \A f \in {dev.XF, ram.fq}, b \in {dev.PB, ram.pq} : ImageGives(c, PubW, PubX, f, b)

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
(* The same but for 91: two CRCs in force, and the parity gives what one of   *)
(* them accepts, which point 4 of D42 does not take in a stripe marked.       *)
AckedGivenBut91 ==
    Idle /\ ram.pent = None /\ ~n.exposed =>
        \A c \in Chunks : Below(c) /\ Cardinality(hist[c].can) = 1 =>
            Passes(c) \/ Rebuilds(c) \/ (Two(c) /\ ram.marked /\ Solved(c) \cap {ram.L[c], ram.T[c]} # {})
=============================================================================
