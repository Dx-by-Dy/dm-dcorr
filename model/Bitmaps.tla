------------------------------ MODULE Bitmaps ------------------------------
(***************************************************************************)
(* The model of the bitmaps (D48): one block of the bitmap of written      *)
(* chunks or of the bitmap of dirty stripes, the log, in its leading and   *)
(* its trailing copy, with generations, as src/bitmap.c, src/written.c and *)
(* src/stripe_log.c keep them today: what is written first, what a refused *)
(* write leaves, and the choice of a copy at the first resume. A write of  *)
(* the block writes the bits of all its neighbours, and a crash may tear   *)
(* it, which the slice of one chunk leaves out.                            *)
(*                                                                         *)
(* The neighbours are their guarantees:                                    *)
(* - the copies of the metadata: a chunk whose bit is set gives its data,  *)
(*   Data here whatever was written, or fails its read, once its entries   *)
(*   are zeroed (low);                                                     *)
(* - the parity: a stripe written to may not have the parity of its data   *)
(*   until both are written and a flush has made them durable, and after a *)
(*   crash before that until it is written whole again (low);              *)
(* - the sync: the order of its flushes, with the copies between them.     *)
(* A flush that succeeds makes durable all that was written before it, but *)
(* for a copy of the block the device has dropped, see FlushFails.         *)
(*                                                                         *)
(* A write without FUA completes into the volatile cache of the device,    *)
(* vol, one with FUA is there while in flight; a crash leaves the old      *)
(* copy, the new one, or a torn one, whose CRC fails. The device writes    *)
(* what its cache holds to the medium when it likes. A restart of the host *)
(* with the device powered leaves its cache as it was, but for a write      *)
(* under way, which may not have come there, or come torn. A write the      *)
(* device loses is said done and stays in its cache for reads, a read back  *)
(* after a flush too, but never reaches the medium: the cache may let it go *)
(* at any time, a crash does, a restart of the host does not (n.cached).    *)
(* A write the device lost may land on another copy of the block when its  *)
(* cache lets it go, a misdirected write (the threat model, 2026-12-22): a  *)
(* copy of the log tells its role in its header (D18), so it is torn at the *)
(* other; one of the bitmap of written chunks is so if it tells its place.  *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Kind,           \* "written" or "log"
    Bits,           \* the chunks, or the stripes, of the block
    Seed,           \* those whose bit is set at the start: of chunks, written; of stripes, none
    Failing,        \* the requests that may fail: of "first", "second", the copies in the order written, "flush" and
                    \* "open", the flush of a resume; and "cache", which is none: the device loses its cache while the
                    \* table runs, and tells nobody
    Drops,          \* whether a flush that fails may drop copies of the block from the cache of the device
    Copies,         \* of the bitmap of written chunks, the copies of the block in each of its two groups
    Losing,         \* the copies whose writes the device may lose: of the log 1, the leading, and 2, the trailing; of
                    \* the bitmap of written chunks any of them if not empty
    Unreading,      \* the copies that may not read at a resume, so too
    Discards,       \* whether discards come from above
    Flushes,        \* whether flushes do
    Misdirect,      \* whether a write the device lost may land on another copy of the block instead
    Placed,         \* whether a copy of the bitmap of written chunks tells its place among the others in its header
    MaxWrites, MaxCrashes, MaxRestarts, MaxFailures, MaxLosses, MaxUnread,
    None, Torn      \* model values: nothing, a copy whose CRC fails

INSTANCE Contract

Zero == 0
Data == 1
(* The bitmap of written chunks has two groups of Copies places, a          *)
(* generation in the one its parity tells (the rule of publication of the   *)
(* outside review of 2026-12-22); the log, two copies written in turn.      *)
Copy == IF Kind = "written" THEN 1..(2 * Copies) ELSE {1, 2}
Group(gen) == IF gen % 2 = 1 THEN 1..Copies ELSE (Copies + 1)..(2 * Copies)
LosingSet == IF Kind = "written" /\ Losing # {} THEN Copy ELSE Losing
UnreadSet == IF Kind = "written" /\ Unreading # {} THEN Copy ELSE Unreading
Other(i) == 3 - i

VARIABLES
    dev,    \* what is durable: the two copies of the block
    vol,    \* what the volatile cache of the device holds over them, or None
    low,    \* what the neighbours hold, of each chunk or stripe, see Init
    ram,    \* what the driver holds, see Start
    n,      \* how often each fault came; cached: of each copy, a write the device lost that its cache still
            \* gives a read, or None
    hist    \* the history of the contract, of each chunk

vars == <<dev, vol, low, ram, n, hist>>

Block(gen, bits) == [gen |-> gen, bits |-> bits]
(* The two marks of a cancel, empty blocks of two kinds that read as such. *)
TMark == [gen |-> 0, bits |-> {}, mark |-> "T"]
EndMark == [gen |-> 0, bits |-> {}, mark |-> "End"]
Valid(b) == b \notin {Torn, TMark, EndMark}
NoVol == [i \in Copy |-> None]

(* pc: what the worker is at; "down" after a crash, "off" after a restart of *)
(* the host. gen, bits: the block in RAM. first: the copy written first.     *)
(* dirty: to be written. pend: its first copy went in this sync. second: the *)
(* second copy of the log in flight. ro: the range read only. cache: what    *)
(* waits for its write back. zero: the chunks discarded whose entries wait   *)
(* to be zeroed. marked: the stripes that wait for their resync. serving:    *)
(* the sync completes the flush from above. shut: the flushes of the resume  *)
(* were refused, so nothing is written until the next one; while the table   *)
(* is not up, that one of them was.                                         *)
(* sec: its second copy written in this sync, and how the write ended.       *)
(* half: of the log, the bits not yet written in both copies, which no write *)
(* back to their stripes may pass (D55). Of the bitmap of written chunks,   *)
(* wgood: the generation last published whole; wtop: the largest one the    *)
(* device may hold; wout: the copies that did not read at the resume;       *)
(* again: it was published again in this sync, or by this resume, as no     *)
(* place showed it; sent: the copies this resume has written.               *)
Start(gen, bits, first, dirty, ro) ==
    [pc |-> "idle", gen |-> gen, bits |-> bits, first |-> first, dirty |-> dirty, pend |-> FALSE, second |-> None,
     half |-> IF Kind = "log" /\ dirty THEN bits ELSE {},
     ro |-> ro, cache |-> {}, zero |-> {}, marked |-> IF Kind = "log" THEN bits ELSE {}, serving |-> FALSE,
     shut |-> FALSE, sec |-> None, wgood |-> gen, wtop |-> gen, wout |-> {}, wmarks |-> {}, again |-> FALSE,
     sent |-> {}]

(* low, of a chunk: what its data and its entries give a read, durable (d)   *)
(* and in the cache of the device (v): Data, or None for a read that fails.  *)
(* Of a stripe, in d: "safe", its parity is that of its data, both durable;  *)
(* "sent", written to, its parity entry waits; "done", both written; "cut",  *)
(* a crash came before a flush.                                              *)
Init ==
    /\ dev = [i \in Copy |-> IF Kind = "log" \/ i \in Group(1) THEN Block(1, Seed) ELSE Torn]
    /\ vol = NoVol
    /\ low = [b \in Bits |-> [d |-> IF Kind = "log" THEN "safe" ELSE IF b \in Seed THEN Data ELSE None, v |-> Zero]]
    /\ ram = Start(1, Seed, 1, FALSE, FALSE)
    /\ n = [writes |-> 0, crashes |-> 0, restarts |-> 0, failures |-> 0, losses |-> 0, unread |-> 0, cached |-> NoVol]
    /\ hist = [b \in Bits |-> NewHistory(IF b \in Seed THEN Data ELSE Zero)]

-----------------------------------------------------------------------------
Up == ram.pc \notin {"down", "off"}
Idle == ram.pc = "idle"
(* v is Zero while the cache of the device holds nothing over d. *)
Gives(b) == IF low[b].v # Zero THEN low[b].v ELSE low[b].d

(* How a write of copy i ends, as the first or the second: "ok"; "lost",     *)
(* which the driver takes for ok; or "fails", and the copy may then be the   *)
(* old one, the new one or torn.                                             *)
Ends(i, which) == {"ok"} \cup (IF i \in LosingSet /\ n.losses < MaxLosses THEN {"lost"} ELSE {})
                         \cup (IF which \in Failing /\ n.failures < MaxFailures THEN {"fails"} ELSE {})
Count(end) == CASE end = "ok" -> n
                [] end = "lost" -> [n EXCEPT !.losses = @ + 1]
                [] end = "fails" -> [n EXCEPT !.failures = @ + 1]
(* A write of block to copy i ended: lost, its cache gives it to a read. *)
Wrote(i, block, end) == [Count(end) EXCEPT !.cached[i] = IF end = "lost" THEN block ELSE None]
Left(old, new, end) == CASE end = "ok" -> {new} [] end = "lost" -> {old} [] end = "fails" -> {old, new, Torn}

(* Writes of the blocks ws without FUA, at once, each ending as e tells. *)
AllEnds(S, which) ==
    {e \in [S -> {"ok", "lost", "fails"}] :
        /\ \A i \in S : e[i] = "lost" => i \in LosingSet
        /\ \A i \in S : e[i] = "fails" => which \in Failing
        /\ n.losses + Cardinality({i \in S : e[i] = "lost"}) <= MaxLosses
        /\ n.failures + Cardinality({i \in S : e[i] = "fails"}) <= MaxFailures}
AllWritten(ws, e) ==
    /\ \E left \in {f \in [DOMAIN ws -> UNION {Left(vol[i], ws[i], e[i]) : i \in DOMAIN ws}] :
                       \A i \in DOMAIN ws : f[i] \in Left(vol[i], ws[i], e[i])} :
         vol' = [i \in Copy |-> IF i \in DOMAIN ws THEN left[i] ELSE vol[i]]
AllWrote(ws, e) ==
    [n EXCEPT !.losses = @ + Cardinality({i \in DOMAIN ws : e[i] = "lost"}),
              !.failures = @ + Cardinality({i \in DOMAIN ws : e[i] = "fails"}),
              !.cached = [i \in Copy |-> IF i \notin DOMAIN ws THEN n.cached[i] ELSE IF e[i] = "lost" THEN ws[i] ELSE None]]
Refusal(e) == \E i \in DOMAIN e : e[i] = "fails"

(* A write of copy i without FUA. *)
Written(i, block, end) == \E left \in Left(vol[i], block, end) : vol' = [vol EXCEPT ![i] = left]
(* The end of a write of copy i with FUA, in flight since it is in vol. *)
Landed(i, end) ==
    /\ \E left \in Left(dev[i], vol[i], end) : dev' = [dev EXCEPT ![i] = left]
    /\ vol' = [vol EXCEPT ![i] = None]

Durable ==
    /\ dev' = [i \in Copy |-> IF vol[i] # None THEN vol[i] ELSE dev[i]]
    /\ vol' = NoVol
    /\ low' = [b \in Bits |-> IF Kind = "log" THEN [low[b] EXCEPT !.d = IF @ = "done" THEN "safe" ELSE @]
                              ELSE [d |-> Gives(b), v |-> Zero]]
FlushOk == Durable /\ UNCHANGED n
(* What a read of copy i gives: a write the device lost while its cache   *)
(* holds it, else what the cache holds, else the medium.                  *)
Held(i) == IF n.cached[i] # None THEN n.cached[i] ELSE IF vol[i] # None THEN vol[i] ELSE dev[i]
(* The device writes some of its cache to the medium unasked: a copy in it, *)
(* but one in flight with FUA, or the data and the entries of a chunk. Or   *)
(* it lets a write it lost go from its cache, and a read gives what is      *)
(* below again.                                                             *)
InFlight(i) == (ram.pc = "set" /\ i = ram.first) \/ ram.second = i
Destage ==
    /\ Up
    /\ \/ /\ \E i \in Copy : /\ vol[i] # None /\ ~InFlight(i)
                              /\ dev' = [dev EXCEPT ![i] = vol[i]] /\ vol' = [vol EXCEPT ![i] = None]
          /\ UNCHANGED low
       \/ /\ \E b \in Bits : low[b].v # Zero /\ low' = [low EXCEPT ![b] = [d |-> low[b].v, v |-> Zero]]
          /\ UNCHANGED <<dev, vol>>
    /\ UNCHANGED n
    /\ UNCHANGED <<ram, hist>>
LetGoLost ==
    /\ Up
    /\ \E i \in Copy : n.cached[i] # None /\ n' = [n EXCEPT !.cached[i] = None]
    /\ UNCHANGED <<dev, vol, low, ram, hist>>
(* Or it lands on another copy, below what the cache holds for it or over   *)
(* it but one in flight with FUA.                                           *)
Misdirected ==
    /\ Up /\ Misdirect
    /\ \E i \in Copy, j \in Copy :
         /\ i # j /\ n.cached[i] # None
         /\ n' = [n EXCEPT !.cached[i] = None]
         /\ LET b == IF Placed \/ Kind = "log" THEN Torn ELSE n.cached[i] IN
            \/ dev' = [dev EXCEPT ![j] = b] /\ UNCHANGED vol
            \/ ~InFlight(j) /\ vol' = [vol EXCEPT ![j] = b] /\ UNCHANGED dev
    /\ UNCHANGED <<low, ram, hist>>
(* A flush that fails leaves the cache of the device as it was, or, if      *)
(* Drops, without some copies: the next flush then succeeds without them.   *)
FlushFails(which) ==
    /\ which \in Failing /\ n.failures < MaxFailures
    /\ \E dropped \in IF Drops THEN SUBSET Copy ELSE {{}} :
         vol' = [i \in Copy |-> IF i \in dropped THEN None ELSE vol[i]]
    /\ n' = [n EXCEPT !.failures = @ + 1]
    /\ UNCHANGED <<dev, low>>

(* The device loses its cache while the table runs, and tells nobody: the   *)
(* next flush succeeds, as nothing is left (115). Of this block; the data    *)
(* and the entries of its chunks are their neighbours' to keep. One fault,   *)
(* counted with the refusals.                                                *)
CacheLost ==
    /\ Up /\ "cache" \in Failing /\ n.failures < MaxFailures /\ \E i \in Copy : vol[i] # None /\ ~InFlight(i)
    /\ vol' = [i \in Copy |-> IF InFlight(i) THEN vol[i] ELSE None]
    /\ n' = [n EXCEPT !.failures = @ + 1, !.cached = NoVol]
    /\ UNCHANGED <<dev, low, ram, hist>>

-----------------------------------------------------------------------------
(* From above. In a range read only, or a table shut, a write or a discard *)
(* fails.                                                                   *)
Writable == ~ram.ro /\ ~ram.shut
WriteAbove(b) ==
    /\ Up /\ ram.pc \notin {"open0", "openT", "openE", "open1"} /\ Writable /\ n.writes < MaxWrites /\ b \notin ram.cache
    /\ ram' = [ram EXCEPT !.cache = @ \cup {b}]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = IF Kind = "written" THEN [hist EXCEPT ![b] = Stored(@, Data)] ELSE hist
    /\ UNCHANGED <<dev, vol, low>>

(* A discard drops the data in the cache; of a chunk written it clears the  *)
(* bit in RAM, and has the next sync zero the entries.                      *)
Discard(b) ==
    /\ Kind = "written" /\ Discards /\ Idle /\ Writable /\ n.writes < MaxWrites
    /\ ram' = IF b \in ram.bits
              THEN [ram EXCEPT !.cache = @ \ {b}, !.bits = @ \ {b}, !.dirty = TRUE, !.zero = @ \cup {b}]
              ELSE [ram EXCEPT !.cache = @ \ {b}]
    /\ n' = [n EXCEPT !.writes = @ + 1]
    /\ hist' = [hist EXCEPT ![b] = Stored(@, Zero)]
    /\ UNCHANGED <<dev, vol, low>>

(* One flush from above, of all the chunks, at a time. *)
NoFlush == \A b \in Bits : hist[b].flush = None
FlushAbove ==
    /\ Kind = "written" /\ Flushes /\ Up /\ NoFlush
    /\ hist' = [b \in Bits |-> FlushSubmitted(hist[b])]
    /\ UNCHANGED <<dev, vol, low, ram, n>>

ReadAbove(b) ==
    /\ Kind = "written" /\ Up
    /\ \E v \in {Zero, Data} :
         /\ ram.pc \notin {"open0", "openT", "openE", "open1"}
         /\ v = IF b \in ram.cache THEN Data ELSE IF b \notin ram.bits THEN Zero ELSE Gives(b)
         /\ hist' = [hist EXCEPT ![b] = Returned(@, v)]
    /\ UNCHANGED <<dev, vol, low, ram, n>>

-----------------------------------------------------------------------------
(* The bitmap of written chunks: a write back sets the bit in RAM once the  *)
(* data is written (written_set), for the next sync. Not before a clear of  *)
(* the bit is durable, the barrier, so its zeroed entries come first.       *)
WriteBack(b) ==
    /\ Kind = "written" /\ Idle /\ b \in ram.cache /\ b \notin ram.zero
    /\ low' = [low EXCEPT ![b].v = Data]
    /\ ram' = [ram EXCEPT !.cache = @ \ {b}, !.bits = @ \cup {b}, !.dirty = @ \/ b \notin ram.bits]
    /\ UNCHANGED <<dev, vol, n, hist>>

-----------------------------------------------------------------------------
(* The log, stripe_log_set: before a write to stripes whose bits are not    *)
(* known to be on the device, the first copy with FUA, waited for, then the *)
(* second with FUA, which the next change of the block and the write backs   *)
(* to the stripes it sets wait for (D55).                                   *)
Known(b) == b \in ram.bits /\ ~ram.dirty /\ b \notin ram.half
LogSetOf(S) ==
    /\ Kind = "log" /\ Idle /\ ram.second = None
    /\ ram' = [ram EXCEPT !.pc = "set", !.bits = @ \cup S, !.gen = @ + 1,
                          !.half = IF ram.dirty THEN ram.bits \cup S ELSE @ \cup (S \ ram.bits)]
    /\ vol' = [vol EXCEPT ![ram.first] = Block(ram.gen + 1, ram.bits \cup S)]
    /\ UNCHANGED <<dev, low, n, hist>>
LogSet(S) == S \subseteq ram.cache /\ (\E b \in S : ~Known(b)) /\ LogSetOf(S)

LogSetDone ==
    /\ ram.pc = "set"
    /\ \E end \in Ends(ram.first, "first") :
         /\ \E left \in Left(dev[ram.first], vol[ram.first], end) : dev' = [dev EXCEPT ![ram.first] = left]
         /\ vol' = [i \in Copy |-> IF i = ram.first THEN None
                                   ELSE IF end = "fails" THEN vol[i] ELSE Block(ram.gen, ram.bits)]
         /\ ram' = IF end = "fails" THEN [ram EXCEPT !.pc = "idle", !.dirty = TRUE]
                   ELSE [ram EXCEPT !.pc = "idle", !.dirty = FALSE, !.second = Other(ram.first)]
         /\ n' = Wrote(ram.first, Block(ram.gen, ram.bits), end)
    /\ UNCHANGED <<low, hist>>

(* bitmap_blocks_second_done: a trailing copy refused is written first with *)
(* the next change of the block. A second copy refused leaves the block to  *)
(* be written again before the stripes it sets are written to, as the first *)
(* may have been lost (D55).                                                *)
FirstAfter(i, end) == IF end = "fails" /\ i = 2 THEN 2 ELSE 1
LogSecondDone ==
    /\ Up /\ ram.second # None
    /\ \E end \in Ends(ram.second, "second") :
         /\ Landed(ram.second, end)
         /\ ram' = IF end = "fails" THEN [ram EXCEPT !.second = None, !.first = FirstAfter(ram.second, end), !.dirty = TRUE]
                   ELSE [ram EXCEPT !.second = None, !.first = FirstAfter(ram.second, end), !.half = {}]
         /\ n' = Wrote(ram.second, vol[ram.second], end)
    /\ UNCHANGED <<low, hist>>

(* The data and the parity of a stripe, written once its bit is known; a    *)
(* stripe marked is written whole. ParityDone: its parity entry too.        *)
StripeWrite(b) ==
    /\ Kind = "log" /\ Idle /\ b \in ram.cache /\ Known(b)
    /\ low' = [low EXCEPT ![b].d = "sent"]
    /\ ram' = [ram EXCEPT !.cache = @ \ {b}, !.marked = @ \ {b}]
    /\ UNCHANGED <<dev, vol, n, hist>>
ParityDone(b) ==
    /\ Kind = "log" /\ Idle /\ low[b].d = "sent"
    /\ low' = [low EXCEPT ![b].d = "done"]
    /\ UNCHANGED <<dev, vol, ram, n, hist>>
Resync(b) ==
    /\ Kind = "log" /\ Idle /\ ~ram.shut /\ b \in ram.marked
    /\ low' = [low EXCEPT ![b].d = IF @ = "safe" THEN "safe" ELSE "done"]
    /\ ram' = [ram EXCEPT !.marked = @ \ {b}]
    /\ UNCHANGED <<dev, vol, n, hist>>

-----------------------------------------------------------------------------
(* The sync, src/sync.c, as the bitmaps see it (D54): a flush; the block of  *)
(* the bitmap of written chunks published; a flush; the flushes from above   *)
(* completed; the entries zeroed, the first copy of the log cleared; a       *)
(* flush; the second copy of the log with FUA.                              *)
Drained == ram.cache = {}
Clearable == {b \in ram.bits \ (ram.cache \cup ram.marked) : low[b].d # "sent"}
SyncDue == IF Kind = "log" THEN ram.dirty \/ Clearable # {}
           ELSE ram.dirty \/ ram.zero # {} \/ vol # NoVol \/ ~NoFlush \/ \E b \in Bits : low[b].v # Zero
Answer(ok) == IF ram.serving THEN [b \in Bits |-> Completed(hist[b], ok)] ELSE hist

SyncStart ==
    /\ Idle /\ ~ram.shut /\ ram.second = None /\ SyncDue
    /\ ram' = [ram EXCEPT !.pc = "flush1", !.serving = ~NoFlush /\ Drained]
    /\ UNCHANGED <<dev, vol, low, n, hist>>

GivesUp == ram' = [ram EXCEPT !.pc = "idle", !.serving = FALSE, !.pend = FALSE, !.again = FALSE] /\ hist' = Answer(FALSE)

SyncFlush1 ==
    /\ ram.pc = "flush1"
    /\ \/ FlushOk /\ ram' = [ram EXCEPT !.pc = IF Kind = "log" THEN "rest" ELSE "bits"] /\ UNCHANGED hist
       \/ FlushFails("flush") /\ GivesUp

(* The rule of publication: the block goes with a new generation into every *)
(* place of the group that does not hold the one last published whole, the  *)
(* other group left as it is. The new generation is above any the device    *)
(* may hold, of the other parity than the last published whole, so after a  *)
(* refusal it goes into the same group again. A write refused fails the     *)
(* flush from above, and the block waits for the next sync.                 *)
NewGen(r) == LET g == r.wtop + 1 IN IF g % 2 # r.wgood % 2 THEN g ELSE g + 1
SyncBits ==
    /\ ram.pc = "bits"
    /\ IF ram.dirty
       THEN LET g == NewGen(ram)
                ws == [i \in Group(g) |-> Block(g, ram.bits)] IN
            \E e \in AllEnds(Group(g), "first") :
              /\ AllWritten(ws, e)
              /\ ram' = [ram EXCEPT !.gen = g, !.wtop = g, !.serving = @ /\ ~Refusal(e),
                                    !.pc = IF Refusal(e) THEN "idle" ELSE "flush2"]
              /\ hist' = IF Refusal(e) THEN Answer(FALSE) ELSE hist
              /\ n' = AllWrote(ws, e)
       ELSE ram' = [ram EXCEPT !.pc = "ack"] /\ UNCHANGED <<vol, n, hist>>
    /\ UNCHANGED <<dev, low>>

(* One place of the group is read back after the flush, before the ack, as  *)
(* the device may have lost its cache since the write (115). One that does  *)
(* not read, or does not show the block, gives way to the next, as one is   *)
(* enough for a resume. With none the block is published again, once; with  *)
(* none again the sync fails as by a refused flush, so that no flush from   *)
(* above waits for ever (117).                                              *)
IsThere == \E i \in Group(ram.gen) : Held(i) = Block(ram.gen, ram.bits)
SyncFlush2 ==
    /\ ram.pc = "flush2"
    /\ \/ ~IsThere /\ ~ram.again /\ FlushOk /\ ram' = [ram EXCEPT !.pc = "bits", !.again = TRUE] /\ UNCHANGED hist
       \/ ~IsThere /\ ram.again /\ FlushOk /\ GivesUp
       \/ IsThere /\ FlushOk /\ ram' = [ram EXCEPT !.pc = "ack", !.dirty = FALSE, !.wgood = ram.gen, !.again = FALSE] /\ UNCHANGED hist
       \/ FlushFails("flush") /\ GivesUp

SyncAck ==
    /\ ram.pc = "ack"
    /\ ram' = [ram EXCEPT !.pc = "rest", !.serving = FALSE]
    /\ hist' = Answer(TRUE)
    /\ UNCHANGED <<dev, vol, low, n>>

(* The entries of the chunks discarded. *)
SyncRestWritten ==
    /\ ram.pc = "rest" /\ Kind = "written"
    /\ low' = [b \in Bits |-> IF b \in ram.zero THEN [low[b] EXCEPT !.v = None] ELSE low[b]]
    /\ ram' = [ram EXCEPT !.pc = IF ram.zero = {} THEN "idle" ELSE "flush3", !.zero = {}]
    /\ UNCHANGED <<dev, vol, n, hist>>

(* cache_clear_log and stripe_log_write_first: the bits of the stripes that *)
(* wait for nothing. A first copy refused leaves the block to be written.   *)
(* clear: those, as a trace tells them (BitmapsTrace.tla).                  *)
SyncRestLogOf(clear) ==
    /\ ram.pc = "rest" /\ Kind = "log"
    /\ IF ram.dirty \/ clear # {}
       THEN \E end \in Ends(ram.first, "first") :
              /\ Written(ram.first, Block(ram.gen + 1, ram.bits \ clear), end)
              /\ ram' = [ram EXCEPT !.pc = IF end = "fails" THEN "idle" ELSE "flush3", !.gen = @ + 1,
                                    !.bits = @ \ clear, !.dirty = TRUE, !.pend = end # "fails",
                                    !.half = IF ram.dirty THEN ram.bits \ clear ELSE @]
              /\ n' = Wrote(ram.first, Block(ram.gen + 1, ram.bits \ clear), end)
       ELSE ram' = [ram EXCEPT !.pc = "idle"] /\ UNCHANGED <<vol, n>>
    /\ UNCHANGED <<dev, low, hist>>
SyncRestLog == SyncRestLogOf(Clearable)

(* The last flush. If it fails, the block of the log is to be written again *)
(* (stripe_log_abort); that of the bitmap of written chunks is not.         *)
SyncFlush3 ==
    /\ ram.pc = "flush3"
    /\ \/ /\ dev' = [i \in Copy |-> IF vol[i] # None THEN vol[i] ELSE dev[i]]
          /\ vol' = IF ram.pend THEN [NoVol EXCEPT ![Other(ram.first)] = Block(ram.gen, ram.bits)] ELSE NoVol
          /\ low' = [b \in Bits |-> IF Kind = "log" THEN [low[b] EXCEPT !.d = IF @ = "done" THEN "safe" ELSE @]
                                    ELSE [d |-> Gives(b), v |-> Zero]]
          /\ ram' = [ram EXCEPT !.pc = "idle", !.dirty = @ /\ ~ram.pend, !.pend = FALSE,
                                !.second = IF ram.pend THEN Other(ram.first) ELSE None]
          /\ UNCHANGED n
       \/ FlushFails("flush") /\ ram' = [ram EXCEPT !.pc = "idle", !.pend = FALSE]
    /\ hist' = [b \in Bits |-> SyncEnded(hist[b])]

-----------------------------------------------------------------------------
(* Faults. *)
(* What a crash may leave of copy i. *)
\* torn over the very same block it is that block
After(i) == IF vol[i] \in {None, dev[i]} THEN {dev[i]} ELSE {dev[i], vol[i], Torn}
Crash ==
    /\ Up /\ n.crashes < MaxCrashes
    /\ LET S == {i \in Copy : vol[i] # None} IN
       \E left \in [S -> {dev[i] : i \in S} \cup {vol[i] : i \in S} \cup {Torn}] :
         /\ \A i \in S : left[i] \in After(i)
         /\ dev' = [i \in Copy |-> IF i \in S THEN left[i] ELSE dev[i]]
    /\ vol' = NoVol
    /\ IF Kind = "log"
       THEN low' = [b \in Bits |-> [low[b] EXCEPT !.d = IF @ = "safe" THEN "safe" ELSE "cut"]]
       ELSE \E kept \in SUBSET {b \in Bits : low[b].v # Zero} :
              low' = [b \in Bits |-> [d |-> IF b \in kept THEN low[b].v ELSE low[b].d, v |-> Zero]]
    /\ ram' = [Start(0, {}, 1, FALSE, FALSE) EXCEPT !.pc = "down"]
    /\ n' = [n EXCEPT !.crashes = @ + 1, !.cached = NoVol]
    /\ hist' = [b \in Bits |-> PowerLost(hist[b])]

(* Of a stripe whose parity entry was still to come only the resync makes   *)
(* the parity right. A write under way that the device has taken is newer   *)
(* in its cache than one of the same copy it lost before (160). What a read *)
(* gives then, Resume tells.                                                *)
UnderWay == (IF ram.second = None THEN {} ELSE {ram.second}) \cup
            CASE ram.pc = "set" -> {ram.first}
                              [] ram.pc \in {"flush2", "flush3", "open1"} -> {i \in Copy : vol[i] # None}
                              [] OTHER -> {}
HostRestart ==
    /\ Up /\ n.restarts < MaxRestarts
    /\ LET S == UnderWay IN
       \E left \in [S -> {None, Torn} \cup {vol[i] : i \in S}] :
         /\ \A i \in S : left[i] \in {None, vol[i], Torn} /\ (left[i] = Torn => vol[i] # dev[i])
         /\ vol' = [i \in Copy |-> IF i \in S THEN left[i] ELSE vol[i]]
    /\ IF Kind = "log"
       THEN low' = [b \in Bits |-> [low[b] EXCEPT !.d = IF @ = "sent" THEN "cut" ELSE @]]
       ELSE \E unsent \in SUBSET {b \in Bits : ram.pc = "flush3" /\ low[b].v = None} :
              low' = [b \in Bits |-> IF b \in unsent THEN [low[b] EXCEPT !.v = Zero] ELSE low[b]]
    /\ ram' = [Start(0, {}, 1, FALSE, FALSE) EXCEPT !.pc = "off"]
    /\ n' = [n EXCEPT !.restarts = @ + 1, !.cached = [i \in Copy |-> IF i \in UnderWay /\ vol'[i] # None THEN None ELSE @[i]]]
    /\ UNCHANGED <<dev, hist>>

(* bitmap_blocks_choose, on a table that may write: of two valid copies the *)
(* one of the larger generation, the leading one if they are equal, the     *)
(* older to be written first; one alone as it is, the other to be written   *)
(* first; with none every bit set, and the range read only, or, for the     *)
(* log, the block to be written. Of the bitmap of written chunks the copy   *)
(* chosen is written over the other before the table serves (D54), and with *)
(* none the resume opens again. Of the log one valid copy is taken with     *)
(* every bit set, as none is, and the generation starts above any a copy    *)
(* not read could hold, which the driver takes from the clock (D55).        *)
Above == LET gens == {Held(i).gen : i \in {j \in Copy : Valid(Held(j))}} IN
         IF gens = {} THEN 0 ELSE CHOOSE g \in gens : \A h \in gens : g >= h
Chosen(valid) ==
    LET lead == Held(1)
        trail == Held(2) IN
    CASE valid = {1, 2} -> IF trail.gen > lead.gen THEN Start(trail.gen, trail.bits, 1, TRUE, FALSE)
                           ELSE Start(lead.gen, lead.bits, IF trail.gen < lead.gen THEN 2 ELSE 1, trail.gen < lead.gen,
                                      FALSE)
      [] valid = {1} -> IF Kind = "log" THEN Start(Above, Bits, 2, TRUE, FALSE) ELSE Start(lead.gen, lead.bits, 2, TRUE, FALSE)
      [] valid = {2} -> IF Kind = "log" THEN Start(Above, Bits, 1, TRUE, FALSE) ELSE Start(trail.gen, trail.bits, 1, TRUE, FALSE)
      [] valid = {} -> Start(IF Kind = "log" THEN Above ELSE 0, Bits, 1, Kind = "log", Kind = "written")

(* A table at its resume flushes the device before it reads the block (D50). *)
(* Refused, the flush is sent again; after some refusals, any number here,  *)
(* the table is shut: it reads, and writes nothing. The next resume opens it *)
(* as a new one.                                                            *)
(* The bitmap of written chunks takes the block of the largest generation  *)
(* among the copies read, even of one, and before the table serves writes  *)
(* it, with its generation, into each place of its group that does not read *)
(* as it, as one that did not read may hide a refused publication of a      *)
(* larger generation, leaving those that match; and a block that            *)
(* never passes into each place of the other group that did not read, as   *)
(* it may hide a larger generation (a cancel, D58: T then End with FUA, and  *)
(* again where T is read). With no copy read the resume                     *)
(* opens again; a table shut opens only with nothing to write.              *)
(* A block of the bitmap of written chunks counts only at a place of the    *)
(* group its generation tells (point 3 of D57, 170): it is published        *)
(* nowhere else, so one read in the other group is of a write gone astray,  *)
(* and may be of a publication that never was whole.                        *)
Largest(S) == CHOOSE b \in S : \A c \in S : b.gen >= c.gen
Published(valid, out) ==
    LET c == Largest({Held(i) : i \in valid})
        marks == {i \in Copy \ Group(c.gen) : Held(i) = TMark}
        fix == out # {} \/ marks # {} \/ \E i \in Group(c.gen) : Held(i) # c IN
    [Start(c.gen, c.bits, 1, fix, FALSE) EXCEPT !.wout = out, !.wmarks = marks]
Opened(shut) ==
    \E out \in SUBSET UnreadSet :
        /\ n.unread + Cardinality(out) <= MaxUnread
        /\ LET valid == {i \in Copy \ out : Valid(Held(i)) /\ (Kind = "written" => i \in Group(Held(i).gen))}
               c == IF Kind = "written" THEN Published(valid, out) ELSE Chosen(valid)
               read == IF Held(2).gen > Held(1).gen THEN Held(2).bits ELSE Held(1).bits IN
           (* For the bitmap of written chunks: no copy read, the resume opens *)
           (* again; a table shut opens only with nothing to write.             *)
           /\ Kind = "written" => valid # {} /\ (shut => ~c.dirty)
           /\ ram' = [c EXCEPT !.shut = shut, !.pc = IF Kind = "written" /\ c.dirty /\ ~shut THEN "open0" ELSE "idle"]
        /\ n' = [n EXCEPT !.unread = @ + Cardinality(out)]
        /\ hist' = IF ram.pc = "down" THEN hist
                   ELSE [b \in Bits |-> RamLost(hist[b], IF b \in ram'.bits THEN Gives(b) ELSE Zero, None)]
Resume == ~Up /\ Opened(FALSE) /\ Durable
ResumeRefused == ~Up /\ FlushFails("open") /\ ram' = [ram EXCEPT !.shut = TRUE] /\ UNCHANGED hist
ResumeShut == ~Up /\ ram.shut /\ Opened(TRUE) /\ UNCHANGED <<dev, vol, low>>
(* The writes of a resume, and their flush; a write refused is sent again, *)
(* and a refused flush opens the table again.                              *)
Mend(r) ==
    LET b == Block(r.gen, r.bits)
        same == {i \in Group(r.gen) : i \in r.wout \/ Held(i) # b} IN
    [i \in same |-> b]
(* A cancel, by the rule of the outside review of question 8: each place of *)
(* the other group that did not read, or shows the mark T, gets T with FUA, *)
(* then End with FUA, each waited for; a place still showing T at the next  *)
(* resume gets both again.                                                  *)
Cancels(r) == (r.wout \cup r.wmarks) \ Group(r.gen)
Marked(C, mark, e) ==
    /\ \E left \in [C -> {TMark, EndMark, Torn} \cup {dev[i] : i \in C}] :
         /\ \A i \in C : left[i] \in Left(dev[i], mark, e[i])
         /\ dev' = [i \in Copy |-> IF i \in C THEN left[i] ELSE dev[i]]
    /\ vol' = [i \in Copy |-> IF i \in C /\ e[i] # "lost" THEN None ELSE vol[i]]
    /\ n' = AllWrote([i \in C |-> mark], e)
(* One of the copies a resume has written is read back after the flush,     *)
(* before the table serves, as in a sync (point 3 of D63, 167): the copy    *)
(* the block was taken from may be a write the device lost, given by its    *)
(* cache alone, and one that was good before says nothing of those written. *)
(* With none there the block goes again, once; then the resume opens again, *)
(* as after a refused flush. A resume that fails has given nothing to       *)
(* anyone, so the next one tells anew what a read gives.                    *)
FixShown == ram.sent = {} \/ \E i \in ram.sent : Held(i) = Block(ram.gen, ram.bits)
ResumeFix ==
    \/ /\ ram.pc = "open0"
       /\ \E e \in AllEnds(DOMAIN Mend(ram), "first") :
            /\ AllWritten(Mend(ram), e)
            /\ n' = AllWrote(Mend(ram), e)
            /\ ram' = [ram EXCEPT !.pc = IF Refusal(e) THEN "open0" ELSE IF Cancels(ram) # {} THEN "openT" ELSE "open1", !.sent = DOMAIN Mend(ram)]
       /\ UNCHANGED <<dev, low, hist>>
    \/ /\ ram.pc \in {"openT", "openE"}
       /\ \E e \in AllEnds(Cancels(ram), "first") :
            /\ Marked(Cancels(ram), IF ram.pc = "openT" THEN TMark ELSE EndMark, e)
            /\ ram' = [ram EXCEPT !.pc = IF Refusal(e) THEN ram.pc ELSE IF ram.pc = "openT" THEN "openE" ELSE "open1"]
       /\ UNCHANGED <<low, hist>>
    \/ /\ ram.pc = "open1"
       /\ \/ FixShown /\ FlushOk /\ ram' = [ram EXCEPT !.pc = "idle", !.dirty = FALSE, !.wgood = ram.gen, !.again = FALSE, !.sent = {}]
          \/ ~FixShown /\ ~ram.again /\ FlushOk /\ ram' = [ram EXCEPT !.pc = "open0", !.again = TRUE]
          \/ ~FixShown /\ ram.again /\ FlushOk /\ ram' = [Start(0, {}, 1, FALSE, FALSE) EXCEPT !.pc = "off"]
          \/ FlushFails("open") /\ ram' = [Start(0, {}, 1, FALSE, FALSE) EXCEPT !.pc = "off"]
       /\ UNCHANGED hist
Reopen ==
    /\ Up /\ ram.shut
    /\ ram' = [Start(0, {}, 1, FALSE, FALSE) EXCEPT !.pc = "off"]
    /\ UNCHANGED <<dev, vol, low, n, hist>>

-----------------------------------------------------------------------------
(* Once nothing is left to do, the state repeats: no deadlock. *)
Next ==
    \/ \E b \in Bits : \/ WriteAbove(b) \/ Discard(b) \/ ReadAbove(b) \/ WriteBack(b)
                       \/ StripeWrite(b) \/ ParityDone(b) \/ Resync(b)
    \/ \E S \in (SUBSET Bits) \ {{}} : LogSet(S)
    \/ FlushAbove \/ LogSetDone \/ LogSecondDone
    \/ SyncStart \/ SyncFlush1 \/ SyncBits \/ SyncFlush2 \/ SyncAck \/ SyncRestWritten \/ SyncRestLog \/ SyncFlush3
    \/ Destage \/ LetGoLost \/ Misdirected \/ CacheLost \/ Crash \/ HostRestart \/ Resume \/ ResumeFix \/ ResumeRefused \/ ResumeShut \/ Reopen
    \/ UNCHANGED vars

-----------------------------------------------------------------------------
(* No read from above succeeds with a value the contract does not allow. *)
NoSilent == \A b \in Bits : NoSilentIn(hist[b])

(* The guarantee of the bitmap of written chunks: a bit clear only where    *)
(* the contract allows zeros, and one set only where it allows the data its *)
(* chunk still gives.                                                       *)
WrittenSound ==
    Kind = "written" /\ Up => \A b \in Bits \ ram.cache :
        IF b \in ram.bits THEN Gives(b) = Data => Data \in Allowed(hist[b]) ELSE Zero \in Allowed(hist[b])

(* And a bit set has data a read can take, unless the range is read only.   *)
Backed == Kind = "written" /\ Up /\ ~ram.ro => \A b \in ram.bits \ ram.cache : Gives(b) = Data

(* The guarantee of the log: a stripe whose parity may not be that of its   *)
(* data has its bit set, and waits for its resync if a crash cut it.        *)
LogSound ==
    Kind = "log" /\ Up => \A b \in Bits : /\ low[b].d # "safe" => b \in ram.bits
                                          /\ low[b].d = "cut" => b \in ram.marked

(* With no fault but crashes a copy of the block is always valid on the     *)
(* device, so that no range becomes read only.                              *)
NoFault == n.failures = 0 /\ n.losses = 0 /\ n.unread = 0
CopyLeft == NoFault => \E i \in Copy : dev[i] # Torn

(* Once the block in RAM has been written, no copy on the device has a      *)
(* larger generation, which the next resume would take for the newer one.   *)
(* Not in a table shut, which writes nothing and opens again as a new one:  *)
(* a refused publication may lie there under the cache of the device.      *)
Newest == Up /\ ~ram.ro /\ ~ram.shut /\ ~ram.dirty => \A i \in Copy : Valid(dev[i]) /\ (Kind = "written" => i \in Group(dev[i].gen)) => dev[i].gen <= ram.gen
=============================================================================
