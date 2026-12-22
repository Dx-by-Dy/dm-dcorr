------------------------------- MODULE Copies -------------------------------
(***************************************************************************)
(* The model of the copies of the metadata (D48): the CRCs of the chunks   *)
(* of one metadata block, in its leading and its trailing copy, as         *)
(* src/metadata.c, src/metadata_trail.c and the write back of              *)
(* src/writeback.c keep them today. A write of the block writes the        *)
(* entries of all its chunks from RAM, which the slice of one chunk cannot *)
(* show; with it the faults of a block: a copy that does not read, for a   *)
(* while or for good, a write that fails, one the device lost, damage.     *)
(*                                                                         *)
(* The neighbours are any behaviour within their guarantees:               *)
(* - the bitmap of written chunks: after a crash a bit is as the last sync  *)
(*   made it durable, or as a sync under way was writing it (bits); after a *)
(*   restart of the host it is as the device holds it, its cache included   *)
(*   (held);                                                                *)
(* - the log: a stripe is marked at a resume unless a sync has found it     *)
(*   with nothing to wait for since the last write to it (clean);          *)
(* - the parity: in a stripe not marked it gives the last value written     *)
(*   back or verified (par), in one marked any value at all;               *)
(* - the sync: the order of its flushes, with the copies between them.     *)
(* The chunks of one block lie in one column, so each is alone in its      *)
(* stripe here. The tombstone counts as zeros, as neither accepts data.    *)
(*                                                                         *)
(* A write without FUA completes into the volatile cache of the device,    *)
(* vol; a flush makes all of them durable, the device any of them when it  *)
(* likes, and a crash keeps any of them, each entry of a block for itself. *)
(* A restart of the host with the device powered keeps them all, but those  *)
(* under way, of which any may not have been sent. A write the device       *)
(* loses is said done and stays in its cache for reads, but never reaches   *)
(* the medium: the cache may let it go at any time, a crash does, a restart *)
(* of the host does not (n.cached).                                         *)
(* A write the device lost may land on another place when its cache lets   *)
(* it go, a misdirected write (the threat model, 2026-12-22): a block of    *)
(* entries, which has no header, is the block at the other copy, and        *)
(* garbage on the data of a chunk; data is garbage at another chunk or at a *)
(* copy, whose entries then accept nothing. On data it is damage too.      *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Chunks,         \* the chunks of the block, numbers
    Values,         \* what a write from above may write: model values
    Old,            \* the value of the chunks written and settled at the start
    Written,        \* those chunks
    Losing,         \* the writes the device may lose: of "data", "L", "T"
    Failing,        \* the requests that may fail: of "data", "L", "T", "flush", "last", the last flush of a
                    \* sync, and "open", the flush of a resume
    Dropping,       \* what a flush that fails may drop of, some of one write: "data", "L", "T"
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
Versions == Values \cup {Zero, Old}

VARIABLES
    dev,    \* what is durable: the data of each chunk, and in L and T the CRC of each as the value it accepts
    vol,    \* what the volatile cache of the device holds beside it, or None
    out,    \* the copies of the block that do not read now
    ram,    \* what the driver holds, see Start
    env,    \* what the neighbours hold: bits, clean, par, held
    n,      \* how often each fault came; cached: of each entry and the data of each chunk, a write the device
            \* lost that its cache still gives a read, or None
    hist    \* the history of the contract, of each chunk

vars == <<dev, vol, out, ram, env, n, hist>>

(* What a read gives: a write the device lost while its cache holds it,    *)
(* else what the cache holds, else the medium.                             *)
View(x, c) == IF n.cached[x][c] # None THEN n.cached[x][c] ELSE IF vol[x][c] # None THEN vol[x][c] ELSE dev[x][c]
Block(x) == [c \in Chunks |-> View(x, c)]
NoBlock == [c \in Chunks |-> None]
NoVol == [x \in {"data", "L", "T"} |-> NoBlock]
Other(x) == IF x = "L" THEN "T" ELSE "L"

(* The area as metadata_load reads it: a copy that does not read is filled  *)
(* from the other, and marked so, as RAM may lack a CRC the device holds.   *)
(* since: the chunks written back since the last flush, failed: of them     *)
(* those whose write back failed, zero: those whose entries a sync has to   *)
(* zero: the pin marks, which pin the area; Opened and LoadAgain keep them. *)
Load(r) ==
    [r EXCEPT !.L = IF "L" \notin out THEN Block("L") ELSE IF "T" \notin out THEN Block("T") ELSE NoBlock,
              !.T = IF "T" \notin out THEN Block("T") ELSE IF "L" \notin out THEN Block("L") ELSE NoBlock,
              !.bad = out, !.filled = IF Cardinality(out) = 1 THEN out ELSE {},
              !.since = {}, !.failed = {}, !.zero = {}]
(* The pin marks of the table, kept over a load (D52). *)
PinMarks(r) == [r EXCEPT !.since = ram.since, !.failed = ram.failed, !.zero = ram.zero]

(* pc: what the sync is at; "down" after a crash, "off" after a restart of   *)
(* the host, "next" for a table that takes over the bitmap of another. bit:  *)
(* the chunks whose bit is set. clears: a clear of the bitmap is not durable *)
(* yet. marked: the stripes that wait for their resync. cache: the data to   *)
(* write back. disc: the discards that wait. job: the write back under way.  *)
(* serving: the sync completes the flush from above. shut: the flushes of    *)
(* the resume were refused, so nothing is written until the next one; while  *)
(* the table is not up, that one of them was.                                *)
Start(bit, marked, clears) ==
    [pc |-> "idle", L |-> NoBlock, T |-> NoBlock, bad |-> {}, filled |-> {}, since |-> {}, failed |-> {}, zero |-> {},
     bit |-> bit, clears |-> clears, marked |-> marked, cache |-> NoBlock, disc |-> {}, job |-> None,
     serving |-> FALSE, shut |-> FALSE]

Init ==
    LET value == [c \in Chunks |-> IF c \in Written THEN Old ELSE Zero]
        crc == [c \in Chunks |-> IF c \in Written THEN Old ELSE Empty] IN
    /\ dev = [data |-> value, L |-> crc, T |-> crc]
    /\ vol = NoVol
    /\ out = {}
    /\ ram = [Start(Written, {}, FALSE) EXCEPT !.L = crc, !.T = crc]
    /\ env = [bits |-> [c \in Chunks |-> {c \in Written}], clean |-> Chunks, par |-> value, held |-> Written]
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, losses |-> 0, failures |-> 0, unread |-> 0, damage |-> 0,
            cached |-> NoVol]
    /\ hist = [c \in Chunks |-> NewHistory(value[c])]

-----------------------------------------------------------------------------
Up == ram.pc \notin {"down", "off", "next"}
Idle == ram.pc = "idle"
(* Whether the worker may write: not in a table shut, see Opened. *)
Works == Idle /\ ~ram.shut
Under == IF ram.job = None THEN {} ELSE ram.job.chunks

(* How a request ends: "ok"; "lost", which the driver takes for ok; or      *)
(* "fails", and the device may hold the new or the old then.                *)
Ends(x) == {"ok"} \cup (IF x \in Losing /\ n.losses < MaxLosses THEN {"lost"} ELSE {})
                  \cup (IF x \in Failing /\ n.failures < MaxFailures THEN {"fails"} ELSE {})
(* A write of a block of copy x ended: lost, its cache gives it to a read. *)
BlockCached(x, entries, end) == [n EXCEPT !.cached[x] = IF end = "lost" THEN entries ELSE NoBlock]
Count(m, end) == CASE end = "ok" -> m
                   [] end = "lost" -> [m EXCEPT !.losses = @ + 1]
                   [] end = "fails" -> [m EXCEPT !.failures = @ + 1]

FlushOk ==
    /\ dev' = [x \in DOMAIN dev |-> Block(x)]
    /\ vol' = NoVol
    /\ UNCHANGED n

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

(* A flush that fails leaves the cache of the device as it was, or without  *)
(* some of one write, and the next flush then succeeds without it. A read   *)
(* gives then what it gave before: zeros for a chunk whose bit was clear,   *)
(* which is durable while its first data is in the cache. h: the history    *)
(* to go on from.                                                           *)
FlushFails(which, h) ==
    /\ "fails" \in Ends(which)
    /\ n' = Count(n, "fails")
    /\ UNCHANGED dev
    /\ \/ vol' = vol /\ hist' = h
       \/ \E x \in Dropping : \E S \in (SUBSET {c \in Chunks : vol[x][c] # None}) \ {{}} :
            /\ vol' = [vol EXCEPT ![x] = [c \in Chunks |-> IF c \in S THEN None ELSE @[c]]]
            /\ hist' = [c \in Chunks |-> IF x = "data" /\ c \in S
                                         THEN WriteLost(h[c], IF env.bits[c] = {FALSE} THEN Zero ELSE dev["data"][c])
                                         ELSE h[c]]

-----------------------------------------------------------------------------
(* What the copies say, metadata_entries_locked: a copy that failed is       *)
(* taken from the other; failed in both, the chunks of the block fail.      *)
Held == Copy \ ram.bad
Fresh(c) == c \in ram.since \ ram.failed
(* The chunks whose CRCs the next write of the trailing copy takes. *)
Trailing == {c \in ram.since : Fresh(c)}
Entry(x, c) == IF x \in Held THEN ram[x][c] ELSE ram[Other(x)][c]
(* A value read or rebuilt passes if a copy accepts it; of a fresh chunk    *)
(* only the leading one, which holds the CRC of what the device holds, as   *)
(* the trailing one may accept the data before a write the device lost      *)
(* (lower_read_check, cache_rebuild_take).                                  *)
Accepts(v, c) ==
    /\ Held # {} /\ v \notin {Empty, Bad}
    /\ v \in IF Fresh(c) THEN {Entry("L", c)} ELSE {Entry("L", c), Entry("T", c)}
Passes(c) == Accepts(View("data", c), c)
(* What a table that has just read the block gives a read of c: of a chunk *)
(* fresh by the pin marks it holds, what the leading copy accepts.          *)
Reading(r, c) ==
    IF /\ Copy \ r.bad # {}
       /\ View("data", c) \in (IF c \in r.since \ r.failed THEN {r.L[c]} ELSE {r.L[c], r.T[c]}) \ {Empty, Bad}
    THEN View("data", c) ELSE None

(* The value a rebuild takes, cache_rebuild_take: from the parity, as a   *)
(* read takes it, see Accepts; in a stripe marked by the leading one, and   *)
(* by the trailing one too or the chunk is fresh (D42, point 4), both       *)
(* copies held for themselves.                                              *)
Solves(c) == IF c \in ram.marked THEN Versions ELSE {env.par[c]}
Takes(v, c) ==
    IF c \in ram.marked
    THEN "L" \in Held /\ v = ram.L[c] /\ (Fresh(c) \/ ("T" \in Held /\ v = ram.T[c]))
    ELSE Accepts(v, c)
Rebuilt(c) == {v \in Solves(c) : Takes(v, c)}

(* Whether the block may be written to a copy from RAM, metadata_may_write: *)
(* one filled from the other is read again first (ReadAgain); while it does *)
(* not read, every chunk is compared with the copy held, but those in skip, *)
(* those fresh and those whose bit is clear.                                *)
MayWrite(x, skip) ==
    x \in ram.filled =>
        /\ x \in out
        /\ \A c \in ram.bit \ skip : Fresh(c) \/ View("data", c) = ram[Other(x)][c]

-----------------------------------------------------------------------------
(* From above. *)
WriteAbove(c, v) ==
    /\ Up /\ ~ram.shut /\ c \notin Under /\ n.writes < MaxWrites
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

ReadAbove(c) ==
    /\ Up
    /\ \E v \in Versions \cup {Bad} :
         /\ IF ram.cache[c] # None THEN v = ram.cache[c]
            ELSE IF c \notin ram.bit THEN v = Zero
            ELSE v = View("data", c) /\ Passes(c)
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
    /\ UNCHANGED <<dev, vol, out, ram, env, n>>

(* A read that fails its CRC: the worker rebuilds it, and writes the value  *)
(* in place, with no CRC; a table shut only gives it to the read.           *)
RebuildAbove(c) ==
    /\ Idle /\ ram.cache[c] = None /\ c \in ram.bit /\ ~Passes(c)
    /\ \E v \in Rebuilt(c), end \in IF ram.shut THEN {"ok"} ELSE Ends("data") :
         /\ hist' = [hist EXCEPT ![c] = Returned(@, v)]
         /\ \/ ram.shut /\ UNCHANGED vol
            \/ ~ram.shut /\ end \in {"ok", "fails"} /\ vol' = [vol EXCEPT !["data"][c] = v]
            \/ end \in {"lost", "fails"} /\ UNCHANGED vol
         /\ n' = Count(IF ram.shut THEN n ELSE [n EXCEPT !.cached["data"][c] = IF end = "lost" THEN v ELSE None], end)
    /\ UNCHANGED <<dev, out, ram, env>>

-----------------------------------------------------------------------------
(* The area and its neighbours. *)

(* An area nobody holds is dropped, and read again when it is needed. Pin  *)
(* marks pin it, but in a table shut, which holds them in a record of the  *)
(* cache alone and takes them again with the area (D52).                    *)
LoadAgain ==
    /\ Up /\ ram.job = None /\ (ram.shut \/ (ram.since = {} /\ ram.zero = {}))
    /\ ram' = PinMarks(Load(ram))
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

(* A copy filled from the other reads again before a write of the block.    *)
ReadAgain(x) ==
    /\ Up /\ x \in ram.filled /\ x \notin out /\ ram.job = None
    /\ ram' = [ram EXCEPT ![x] = Block(x), !.bad = @ \ {x}, !.filled = @ \ {x}]
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

(* The resync of a stripe marked: the chunk read and verified, or zeros. *)
Resync(c) ==
    /\ Works /\ c \in ram.marked \ Under
    /\ c \in ram.bit => Passes(c)
    /\ env' = [env EXCEPT !.par[c] = IF c \in ram.bit THEN View("data", c) ELSE Zero]
    /\ ram' = [ram EXCEPT !.marked = @ \ {c}]
    /\ UNCHANGED <<dev, vol, out, n, hist>>

-----------------------------------------------------------------------------
(* A write of the block in copy x from RAM, its entries as given, with or   *)
(* without FUA. It repairs a copy that did not read.                        *)
BlockWritten(x, entries, fua, end) ==
    \E lands \in CASE end = "ok" -> {TRUE} [] end = "lost" -> {FALSE} [] end = "fails" -> BOOLEAN :
        /\ dev' = IF lands /\ fua THEN [dev EXCEPT ![x] = entries] ELSE dev
        /\ vol' = IF lands THEN [vol EXCEPT ![x] = IF fua THEN NoBlock ELSE entries] ELSE vol
        /\ out' = IF lands THEN out \ {x} ELSE out

(* Whether the block in RAM failed after a write of copy x. *)
Marks(r, x, end) ==
    [r EXCEPT !.filled = @ \ {x}, !.bad = IF end = "fails" THEN @ \cup {x} ELSE @ \ {x}]

(* metadata_settle: a chunk whose copies differ is read, before its write   *)
(* back or after a read; if it matches the leading copy, the trailing one   *)
(* gets that CRC with FUA. A copy that failed counts as equal to the other. *)
SettleDue(c) ==
    c \in ram.bit \ (ram.since \cup Under) /\ Entry("L", c) # Entry("T", c) /\ View("data", c) = Entry("L", c)
Settle(c) ==
    /\ Works /\ SettleDue(c)
    /\ LET entries == [ram.T EXCEPT ![c] = ram.L[c]] IN
       \E end \in Ends("T") :
         /\ BlockWritten("T", entries, TRUE, end)
         /\ ram' = Marks([ram EXCEPT !.T = entries], "T", end)
         /\ n' = Count(BlockCached("T", entries, end), end)
    /\ UNCHANGED <<env, hist>>

(* A write back of some chunks, a street, the one write back of the block   *)
(* at a time (cache_place_job), once cache_prepare_street let it: none of   *)
(* them written since the last flush or with entries to zero (D52), none   *)
(* with its bit clear while a clear is not durable, all settled; and once   *)
(* cache_lead_writable did, whose check leaves out the first of them. The   *)
(* log has their stripes first.                                             *)
Ready(c) == c \notin ram.since \cup ram.zero /\ (c \in ram.bit \/ ~ram.clears) /\ ~SettleDue(c)
First(S) == CHOOSE c \in S : \A d \in S : c <= d
(* The trailing entries of its first write backs, their bits clear, are     *)
(* zeroed first with FUA, as one left by a sync a crash cut may accept data  *)
(* a read gave as zeros (D54).                                               *)
Firsts(S) == {c \in S \ ram.bit : ram.T[c] # Empty}
StartWriteBack(S) ==
    /\ Works /\ ram.job = None /\ Held # {}
    /\ \A c \in S : ram.cache[c] # None /\ Ready(c)
    /\ MayWrite("L", {First(S)})
    /\ Firsts(S) # {} => MayWrite("T", {First(S)})
    /\ ram' = [ram EXCEPT !.job = [chunks |-> S, step |-> IF Firsts(S) # {} THEN "trail" ELSE "lead"],
                          !.L = [c \in Chunks |-> IF c \in S THEN ram.cache[c] ELSE @[c]]]
    /\ env' = [env EXCEPT !.clean = @ \ S]
    /\ UNCHANGED <<dev, vol, out, n, hist>>

(* A write back that failed leaves its chunks in the cache, to be tried     *)
(* again, its stripes marked, and their data unknown until a settle.        *)
Fails(r, S) == [r EXCEPT !.job = None, !.since = @ \cup S, !.failed = @ \cup S, !.marked = @ \cup S]

TrailZero ==
    /\ ram.job # None /\ ram.job.step = "trail"
    /\ LET entries == [c \in Chunks |-> IF c \in Firsts(ram.job.chunks) THEN Empty ELSE ram.T[c]] IN
       \E end \in Ends("T") :
         /\ BlockWritten("T", entries, TRUE, end)
         /\ ram' = IF end = "fails" THEN Fails(Marks(ram, "T", end), ram.job.chunks)
                   ELSE Marks([ram EXCEPT !.T = entries, !.job.step = "lead"], "T", end)
         /\ n' = Count(BlockCached("T", entries, end), end)
    /\ UNCHANGED <<env, hist>>

LeadWrite ==
    /\ ram.job # None /\ ram.job.step = "lead"
    /\ \E end \in Ends("L") :
         /\ BlockWritten("L", ram.L, TRUE, end)
         /\ ram' = IF end = "fails" THEN Fails(ram, ram.job.chunks) ELSE [ram EXCEPT !.job.step = "data"]
         /\ n' = Count(BlockCached("L", ram.L, end), end)
    /\ UNCHANGED <<env, hist>>

(* What a read gave before the write back: zeros, whatever lies below, for  *)
(* a chunk whose bit was clear.                                             *)
Before(c) == IF c \in ram.bit THEN View("data", c) ELSE Zero

DataWrite ==
    /\ ram.job # None /\ ram.job.step = "data"
    /\ LET S == ram.job.chunks IN
       \E end \in Ends("data") :
       \E landed \in CASE end = "ok" -> {S}
                       [] end = "lost" -> {S \ {c} : c \in S}
                       [] end = "fails" -> SUBSET S :
         /\ vol' = [vol EXCEPT !["data"] = [c \in Chunks |-> IF c \in landed THEN ram.cache[c] ELSE @[c]]]
         /\ ram' = IF end = "fails" THEN Fails(ram, S)
                   ELSE [ram EXCEPT !.job = None, !.since = @ \cup S, !.bit = @ \cup S,
                                    !.bad = @ \ {"L"}, !.filled = @ \ {"L"},
                                    !.cache = [c \in Chunks |-> IF c \in S THEN None ELSE @[c]]]
         /\ env' = IF end = "fails" THEN env
                   ELSE [env EXCEPT !.par = [c \in Chunks |-> IF c \in S THEN ram.cache[c] ELSE @[c]]]
         /\ hist' = [c \in Chunks |-> IF end = "lost" /\ c \in S \ landed THEN WriteLost(hist[c], Before(c))
                                      ELSE hist[c]]
         /\ n' = Count([n EXCEPT !.cached["data"] = [c \in Chunks |-> IF c \notin S THEN @[c]
                                                                    ELSE IF end = "lost" /\ c \notin landed THEN ram.cache[c]
                                                                    ELSE None]], end)
    /\ UNCHANGED <<dev, out>>

(* A discard drops the data in the cache; of a chunk written it clears the  *)
(* bit in RAM, and has the next sync zero the entries (metadata_zero).      *)
Discard(c) ==
    /\ Idle /\ ram.job = None /\ c \in ram.disc
    /\ ram' = IF c \in ram.bit
              THEN [ram EXCEPT !.disc = @ \ {c}, !.cache[c] = None, !.bit = @ \ {c}, !.clears = TRUE,
                               !.zero = @ \cup {c}, !.marked = @ \cup {c}]
              ELSE [ram EXCEPT !.disc = @ \ {c}, !.cache[c] = None]
    /\ env' = IF c \in ram.bit THEN [env EXCEPT !.clean = @ \ {c}] ELSE env
    /\ hist' = [hist EXCEPT ![c] = Stored(@, Zero)]
    /\ UNCHANGED <<dev, vol, out, n>>

-----------------------------------------------------------------------------
(* The sync, as the copies see it (D54): a flush; the trailing copies beside *)
(* the bitmap, a flush, which may fail; the flushes from above completed;    *)
(* the entries of the chunks discarded zeroed in both copies; the last flush.*)
Drained == ram.cache = NoBlock /\ ram.disc = {}
Dirty == \E c \in Chunks : env.bits[c] # {c \in ram.bit}
SyncDue == ram.since # {} \/ ram.zero # {} \/ Dirty \/ vol # NoVol \/ ~NoFlush
Answer(ok) == IF ram.serving THEN [c \in Chunks |-> Completed(hist[c], ok)] ELSE hist
Ended(h) == [c \in Chunks |-> SyncEnded(h[c])]

SyncStart ==
    /\ Works /\ ram.job = None /\ SyncDue
    /\ ram' = [ram EXCEPT !.pc = "flush", !.serving = ~NoFlush /\ Drained]
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

SyncFlush ==
    /\ ram.pc = "flush"
    /\ \/ /\ FlushOk
          /\ ram' = [ram EXCEPT !.pc = "trail"]
          /\ env' = [env EXCEPT !.bits = [c \in Chunks |-> {c \in env.held, c \in ram.bit}]]
          /\ UNCHANGED hist
       \/ /\ FlushFails("flush", Answer(FALSE))
          /\ ram' = [ram EXCEPT !.pc = "idle", !.serving = FALSE]
          /\ UNCHANGED env
    /\ UNCHANGED out

(* The flush after the trailing copies and the bitmap. Once it succeeds the *)
(* chunks whose trailing copy it made durable are no longer fresh, and the   *)
(* data before a write the device lost no longer passes.                    *)
SyncBits ==
    /\ ram.pc = "bits"
    /\ \/ /\ FlushOk
          /\ env' = [env EXCEPT !.bits = [c \in Chunks |-> {c \in ram.bit}], !.held = ram.bit]
          /\ ram' = [ram EXCEPT !.pc = "lead", !.serving = FALSE, !.clears = FALSE,
                                !.since = @ \ {c \in Trailing : "T" \notin ram.bad /\ ram.T[c] = ram.L[c]}]
          /\ hist' = Answer(TRUE)
       \/ /\ Dirty \/ vol # NoVol
          /\ FlushFails("flush", Answer(FALSE))
          /\ ram' = [ram EXCEPT !.pc = "idle", !.serving = FALSE]
          /\ env' = [env EXCEPT !.held = ram.bit]
    /\ UNCHANGED out

(* metadata_zero_leads: the entries of the chunks discarded, zeroed in the  *)
(* leading copy, as if written back; left in both copies if the block       *)
(* failed in both, or may not be written to the leading one. The marks stay *)
(* until the last flush (D52), and the next sync zeroes them again.         *)
SyncZero ==
    /\ ram.pc = "lead"
    /\ ram.zero # {} => ~("L" \in ram.filled /\ "L" \notin out)
    /\ IF ram.zero # {} /\ Held # {} /\ MayWrite("L", {})
       THEN LET entries == [c \in Chunks |-> IF c \in ram.zero THEN Empty ELSE ram.L[c]] IN
            \E end \in Ends("L") :
              /\ BlockWritten("L", entries, FALSE, end)
              /\ ram' = Marks([ram EXCEPT !.pc = "ztrail", !.L = entries, !.since = @ \cup ram.zero,
                                          !.failed = @ \ ram.zero], "L", end)
              /\ n' = Count(BlockCached("L", entries, end), end)
       ELSE ram' = [ram EXCEPT !.pc = "ztrail"] /\ UNCHANGED <<dev, vol, out, n>>
    /\ UNCHANGED <<env, hist>>

(* metadata_write_area_trail: the CRCs of the chunks written back since the *)
(* last flush go into the trailing copy, but those whose write back failed, *)
(* before the ack (D54), and after it those of the chunks discarded, zeroed. *)
(* The log clears the bits of the stripes that wait for nothing beside the  *)
(* last.                                                                     *)
TrailWrite(next) ==
    /\ Trailing # {} => ~("T" \in ram.filled /\ "T" \notin out)
    /\ LET rest(r) == [r EXCEPT !.pc = next] IN
       IF Trailing # {} /\ MayWrite("T", {})
       THEN LET entries == [c \in Chunks |-> IF c \in Trailing THEN ram.L[c] ELSE ram.T[c]] IN
            \E end \in Ends("T") :
              /\ BlockWritten("T", entries, FALSE, end)
              /\ ram' = rest(Marks([ram EXCEPT !.T = entries], "T", end))
              /\ n' = Count(BlockCached("T", entries, end), end)
       ELSE ram' = rest(ram) /\ UNCHANGED <<dev, vol, out, n>>
    /\ UNCHANGED hist
SyncTrail == ram.pc = "trail" /\ TrailWrite("bits") /\ UNCHANGED env
SyncZeroTrail ==
    /\ ram.pc = "ztrail" /\ TrailWrite("last")
    /\ env' = [env EXCEPT !.clean = @ \cup {c \in Chunks : c \notin ram.marked /\ ram.cache[c] = None}]

(* The pin marks go once the last flush succeeds (D52, point 3).          *)
SyncLast ==
    /\ ram.pc = "last"
    /\ \/ FlushOk /\ hist' = Ended(hist) /\ ram' = [ram EXCEPT !.pc = "idle", !.since = {}, !.failed = {}, !.zero = {}]
       \/ FlushFails("last", Ended(hist)) /\ ram' = [ram EXCEPT !.pc = "idle"]
    /\ UNCHANGED <<out, env>>

-----------------------------------------------------------------------------
(* Faults. *)
Damage(x, c) ==
    /\ Up /\ n.damage < MaxDamage /\ vol[x][c] = None /\ dev[x][c] # Bad /\ env.bits[c] # {FALSE}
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
(* entries of a leading block under way.                                    *)
Crash ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ LET sent(x, c) == IF x = "L" /\ c \in Under /\ ram.job.step = "lead" THEN ram.L[c] ELSE vol[x][c] IN
       \E kept \in [DOMAIN dev -> SUBSET Chunks] :
         /\ \A x \in DOMAIN dev : \A c \in kept[x] : sent(x, c) # None
         /\ dev' = [x \in DOMAIN dev |-> [c \in Chunks |-> IF c \in kept[x] THEN sent(x, c) ELSE dev[x][c]]]
    /\ vol' = NoVol
    /\ ram' = [Start({}, {}, FALSE) EXCEPT !.pc = "down"]
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = [c \in Chunks |-> PowerLost(hist[c])]
    /\ UNCHANGED <<out, env>>

(* The host restarts, the device keeps its power and its cache. The last    *)
(* writes of a sync may not have been sent, and the writes of a write back  *)
(* or of a settle under way may have come as far as the cache, also one     *)
(* with FUA. What a read gives then, Resume tells.                          *)
Unsent == IF ram.pc \in {"bits", "ztrail", "last"} THEN {p \in {"L", "T"} \X Chunks : vol[p[1]][p[2]] # None} ELSE {}
UnderWay ==
    IF ram.job # None THEN {<<CASE ram.job.step = "trail" -> "T" [] ram.job.step = "lead" -> "L" [] OTHER -> "data", c>> :
                            c \in IF ram.job.step = "trail" THEN Firsts(ram.job.chunks) ELSE ram.job.chunks}
    ELSE IF Works THEN {<<"T", c>> : c \in {d \in Chunks : SettleDue(d)}} ELSE {}
Sending(p) == CASE p[1] = "data" -> ram.cache[p[2]] [] p[1] = "T" -> Empty [] OTHER -> ram.L[p[2]]
HostRestart ==
    /\ Up /\ n.restarts < MaxRestarts
    /\ \E unsent \in SUBSET Unsent, sent \in SUBSET UnderWay :
         vol' = [x \in DOMAIN vol |-> [c \in Chunks |-> IF <<x, c>> \in sent THEN Sending(<<x, c>>)
                                                         ELSE IF <<x, c>> \in unsent THEN None ELSE vol[x][c]]]
    /\ ram' = [Start({}, {}, FALSE) EXCEPT !.pc = "off"]
    /\ n' = [n EXCEPT !.restarts = @ + 1]
    /\ \/ ram.pc # "bits" /\ UNCHANGED env
       \/ ram.pc = "bits" /\ env' = [env EXCEPT !.bits = [c \in Chunks |-> {c \in env.held}]]
       \/ ram.pc = "bits" /\ Dirty /\ env' = [env EXCEPT !.held = ram.bit]
    /\ UNCHANGED <<dev, out, hist>>

(* A table at its resume flushes the device before it reads anything (D50). *)
(* Refused, the flush is sent again; after some refusals, any number here,  *)
(* the table is shut until the next resume: it reads, and writes nothing.   *)
(* It holds the pin marks handed to it as its own (D52).                    *)
Opened(bit, shut) ==
    /\ ram' = PinMarks([Load(Start(bit, Chunks \ env.clean, ram.clears)) EXCEPT !.shut = shut])
    /\ hist' = IF ram.pc # "off" THEN hist
               ELSE [c \in Chunks |-> RamLost(hist[c], IF c \notin bit THEN Zero ELSE Reading(ram', c))]
    /\ UNCHANGED out
Settled(held) == env' = [env EXCEPT !.bits = [c \in Chunks |-> {c \in held}], !.held = held]
(* The bits a table starts with. *)
Bitmaps ==
    CASE ram.pc = "down" -> {bit \in SUBSET Chunks : \A c \in Chunks : (c \in bit) \in env.bits[c]}
      [] ram.pc = "off"  -> {env.held}
      [] ram.pc = "next" -> {ram.bit}
Resume ==
    /\ ~Up
    /\ \E bit \in Bitmaps : Opened(bit, FALSE) /\ Settled(IF ram.pc = "down" THEN bit ELSE env.held)
    /\ FlushOk
ResumeRefused == ~Up /\ FlushFails("open", hist) /\ ram' = [ram EXCEPT !.shut = TRUE] /\ UNCHANGED <<out, env>>
ResumeShut ==
    /\ ~Up /\ ram.shut
    /\ \E bit \in Bitmaps : Opened(bit, TRUE) /\ (IF ram.pc = "down" THEN Settled(bit) ELSE UNCHANGED env)
    /\ UNCHANGED <<dev, vol, n>>

(* A suspend whose sync failed, and the next table: the area goes, its pin  *)
(* marks are handed over, the bitmap is taken over and its clears count as  *)
(* not durable (D27, D52). One shut is opened as a new table by the next    *)
(* resume, but for a bitmap and the marks it took over.                     *)
Follows(bit, clears) == PinMarks([Start(bit, {}, clears) EXCEPT !.pc = "next"])
Reload ==
    /\ Works /\ ram.job = None /\ Drained
    /\ FlushFails("flush", [c \in Chunks |-> Completed(hist[c], FALSE)])
    /\ ram' = Follows(ram.bit, Dirty)
    /\ UNCHANGED <<out, env>>
Reopen ==
    /\ Up /\ ram.shut
    /\ ram' = IF ram.clears THEN Follows(ram.bit, TRUE) ELSE PinMarks([Start({}, {}, FALSE) EXCEPT !.pc = "off"])
    /\ UNCHANGED <<dev, vol, out, env, n, hist>>

-----------------------------------------------------------------------------
(* Once nothing is left to do, the state repeats: no deadlock. *)
Next ==
    \/ \E c \in Chunks : \/ \E v \in Values : WriteAbove(c, v)
                         \/ DiscardAbove(c) \/ ReadAbove(c) \/ RebuildAbove(c) \/ Resync(c) \/ Settle(c) \/ Discard(c)
                         \/ \E x \in Damaging : Damage(x, c)
    \/ \E S \in (SUBSET Chunks) \ {{}} : StartWriteBack(S)
    \/ \E x \in Copy : ReadAgain(x) \/ Reads(x)
    \/ \E x \in Unreading : StopsReading(x)
    \/ FlushAbove \/ LoadAgain \/ TrailZero \/ LeadWrite \/ DataWrite
    \/ SyncStart \/ SyncFlush \/ SyncTrail \/ SyncBits \/ SyncZero \/ SyncZeroTrail \/ SyncLast
    \/ Destage \/ Misdirected \/ Crash \/ HostRestart \/ Resume \/ ResumeRefused \/ ResumeShut \/ Reload \/ Reopen
    \/ UNCHANGED vars

-----------------------------------------------------------------------------
(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == \A c \in Chunks : NoSilentIn(hist[c])

(* Whether a read from above of c goes to the device now. *)
Below(c) == Up /\ ram.cache[c] = None /\ c \in ram.bit

(* The guarantee of the copies to the others (D48): of the versions of a    *)
(* chunk the device can still give, in its place or by its parity, a read   *)
(* takes only one the contract allows.                                      *)
CopiesSound ==
    \A c \in Chunks : Below(c) =>
        /\ Passes(c) => View("data", c) \in Allowed(hist[c])
        /\ ~Passes(c) => Rebuilt(c) \subseteq Allowed(hist[c])

(* A chunk is never left with no CRC of its data: once the copies that do   *)
(* not read read again, one of them, or RAM, accepts what the device holds. *)
OnDevice(c) == {View("L", c), View("T", c)}
Whole == n.losses = 0 /\ n.damage = 0
Kept == Whole => \A c \in Chunks : Below(c) => View("data", c) \in OnDevice(c) \cup {ram[x][c] : x \in Held}

(* And its read does not fail while a copy on the device accepts its data,  *)
(* once the worker has tried again a read that came during a sync.          *)
Served == Whole /\ n.unread = 0 /\ Idle => \A c \in Chunks : Below(c) /\ View("data", c) \in OnDevice(c) => Passes(c)
=============================================================================
