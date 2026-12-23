---------------------------- MODULE CopiesDriver ----------------------------
(***************************************************************************)
(* The copies of the metadata as the driver keeps them today: a CRC in the *)
(* leading copy before the data, in the trailing one by a sync or a settle.*)
(* Only what the traces of the driver are checked by, CopiesTrace.tla,     *)
(* taken from Copies.tla as it was till 2026-12-22, when that model went   *)
(* over to both copies before the data (D61). It goes once the driver has   *)
(* followed.                                                               *)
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

Up == ram.pc \notin {"down", "off", "next"}

Idle == ram.pc = "idle"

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

(* Whether the block may be written to a copy from RAM, metadata_may_write: *)
(* one filled from the other is read again first (ReadAgain); while it does *)
(* not read, every chunk is compared with the copy held, but those in skip, *)
(* those fresh and those whose bit is clear.                                *)
MayWrite(x, skip) ==
    x \in ram.filled =>
        /\ x \in out
        /\ \A c \in ram.bit \ skip : Fresh(c) \/ View("data", c) = ram[Other(x)][c]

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

(* A write back of some chunks, a street, the one write back of the block   *)
(* at a time (cache_place_job), once cache_prepare_street let it: none of   *)
(* them written since the last flush or with entries to zero (D52), none   *)
(* with its bit clear while a clear is not durable, all settled; and once   *)
(* cache_lead_writable did, whose check leaves out the first of them. The   *)
(* log has their stripes first.                                             *)
Ready(c) == c \notin ram.since \cup ram.zero /\ (c \in ram.bit \/ ~ram.clears) /\ ~SettleDue(c)

(* A write back that failed leaves its chunks in the cache, to be tried     *)
(* again, its stripes marked, and their data unknown until a settle.        *)
Fails(r, S) == [r EXCEPT !.job = None, !.since = @ \cup S, !.failed = @ \cup S, !.marked = @ \cup S]

(* Whether a read from above of c goes to the device now. *)
Below(c) == Up /\ ram.cache[c] = None /\ c \in ram.bit
=============================================================================
