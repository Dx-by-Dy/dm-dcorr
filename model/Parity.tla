------------------------------- MODULE Parity -------------------------------
(***************************************************************************)
(* The protocol of parity and of the log of dirty stripes of dm-dcorr,     *)
(* decision D37 of docs/en/DECISIONS.md, checked by TLC before its code.   *)
(*                                                                         *)
(* A stripe has K data and M parity members. Data are abstract values, 0   *)
(* standing for zeros; a parity holds the vector of data it encodes, as    *)
(* the order of the protocol does not depend on the arithmetic of the      *)
(* code. A delta that does not match the parity it is applied to gives     *)
(* Garbage: a wrong parity. A read of a damaged slot gives Bad: it fails   *)
(* its CRC.                                                                *)
(*                                                                         *)
(* The lower device has a volatile cache: a write completes into it, a     *)
(* flush makes it durable, a crash keeps for each slot its durable value,  *)
(* its cached value or a write in flight. The log of dirty stripes is one  *)
(* block, written whole and at once; the two copies of D32 make it so.     *)
(* The bitmap of written chunks reaches the device at the second step of a *)
(* sync, whole; its own protocol is checked by the tests of the driver.    *)
(*                                                                         *)
(* The worker of the cache runs one action at a time; the completions of   *)
(* lower requests and the writes from above run between them.             *)
(***************************************************************************)
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS
    K,              \* data members of a stripe
    M,              \* parity members of a stripe
    Stripes,        \* the stripes of the model, all in one block of the log
    Values,         \* the values a write from above may write: model values
    DataEntries,    \* the entries of the cache for data
    ParEntries,     \* the pool of parity entries, apart from them
    Places,         \* lower requests in flight
    MaxWrites, MaxCrashes, MaxFailures, MaxDamage,
    None, Bad, Garbage  \* model values

ASSUME /\ K >= 1 /\ M >= 1
       /\ ParEntries >= M /\ DataEntries >= 1 /\ Places >= 1
       /\ 0 \notin Values

Zero == 0
DataIdx == 1..K
ParIdx == (K + 1)..(K + M)
Slots == Stripes \X (1..(K + M))
DataSlots == Stripes \X DataIdx
ParSlots == Stripes \X ParIdx
DataOf(st) == {st} \X DataIdx
ParOf(st) == {st} \X ParIdx
MembersOf(st) == {st} \X (1..(K + M))
IsData(s) == s[2] <= K

ZeroVec == [i \in DataIdx |-> Zero]
NoDelta == [i \in DataIdx |-> None]
EmptyD == [kind |-> "delta", dl |-> NoDelta]
Full(v) == [kind |-> "full", v |-> v]
IsEmpty(c) == c # Garbage /\ c.kind = "delta" /\ c.dl = NoDelta

(* The content of a parity entry, a delta or a full parity, with the change *)
(* of data member i from a to b added.                                       *)
AddDelta(c, i, a, b) ==
    IF c = Garbage THEN Garbage
    ELSE IF c.kind = "full"
         THEN IF c.v[i] = a THEN [c EXCEPT !.v[i] = b] ELSE Garbage
         ELSE IF c.dl[i] = None THEN [c EXCEPT !.dl[i] = <<a, b>>]
         ELSE IF c.dl[i][2] = a THEN [c EXCEPT !.dl[i] = <<c.dl[i][1], b>>]
         ELSE Garbage

(* A parity read from the device with the content of its entry applied. *)
Apply(old, c) ==
    IF c = Garbage \/ old = Garbage THEN Garbage
    ELSE IF c.kind = "full" THEN c.v
    ELSE IF \A i \in DataIdx : c.dl[i] = None \/ old[i] = c.dl[i][1]
         THEN [i \in DataIdx |-> IF c.dl[i] = None THEN old[i] ELSE c.dl[i][2]]
         ELSE Garbage

VARIABLES
    dur,        \* the durable value of each slot
    vol,        \* the value in the volatile cache of the device, or None
    bad,        \* the slot is damaged: it reads as Bad until written
    bitRam,     \* the bitmap of written chunks in RAM
    bitDur,     \* and on the device
    logRam,     \* the log of dirty stripes in RAM
    logDur,     \* and on the device
    logKnown,   \* the worker knows the bit of the stripe is on the device
    logIO,      \* writes of the log in flight, each a copy of logRam
    logStale,   \* a write of the log failed: the device may hold another log
    dent,       \* the data entries: [v, wb] or None
    pent,       \* the parity entries: a delta, a full parity, or None
    job,        \* the lower request in flight on each slot, or None
    op,         \* the stripe operation of each stripe, or None
    resync,     \* the parity of the stripe is to be recomputed
    stuck,      \* the stripe cannot be recomputed: a clean member is Bad
    rmwOnly,    \* a recompute by choice met a Bad member
    syncPhase,  \* "idle", "bits", "clear", "log"
    mode,       \* "up", "crashing", "down"
    crashLeft,  \* the slots whose fate in a crash is not chosen yet
    writes, crashes, failures, damages

diskv == <<dur, vol, bad, bitRam, bitDur>>
logv == <<logRam, logDur, logKnown, logIO, logStale>>
cachev == <<dent, pent, job, op, resync, stuck, rmwOnly>>
ctlv == <<syncPhase, mode, crashLeft>>
cntv == <<writes, crashes, failures, damages>>
vars == <<diskv, logv, cachev, ctlv, cntv>>

-----------------------------------------------------------------------------
View(s) == IF vol[s] # None THEN vol[s] ELSE dur[s]
ReadOf(s) == IF bad[s] /\ vol[s] = None THEN Bad ELSE View(s)

DataUsed == Cardinality({d \in DataSlots : dent[d] # None})
ParUsed == Cardinality({p \in ParSlots : pent[p] # None})
DataFree == DataEntries - DataUsed
ParFree == ParEntries - ParUsed
PlaceFree == Cardinality({s \in Slots : job[s] # None}) < Places
InFlight(st) == \E s \in MembersOf(st) : job[s] # None
RmwInFlight(st) == \E d \in DataOf(st) : job[d] # None /\ job[d].kind = "rmw"
Up == mode = "up"
Worker == Up /\ syncPhase = "idle"
CanFail == failures < MaxFailures

NoPar(st) == \A p \in ParOf(st) : pent[p] = None
(* The worker takes the parity entries a stripe lacks from their own pool,  *)
(* which writes from above never touch: after a recompute was marked, a     *)
(* stripe may have kept some of them.                                       *)
Lacking(st) == {p \in ParOf(st) : pent[p] = None}
CanGetPar(st) == ParFree >= Cardinality(Lacking(st))
GetPar(st) == [p \in ParSlots |-> IF p \in Lacking(st) THEN EmptyD ELSE pent[p]]
(* The parity entries of a stripe to be recomputed drop what they hold; one *)
(* under write back stays until its write completes.                        *)
DropPar(st, jb) ==
    [p \in ParSlots |-> IF p \in ParOf(st) /\ pent[p] # None
                        THEN IF jb[p] # None THEN EmptyD ELSE None
                        ELSE pent[p]]

Clearable(st) == /\ logRam[st] /\ ~resync[st] /\ op[st] = None /\ NoPar(st)
                  /\ \A d \in DataOf(st) : dent[d] = None

-----------------------------------------------------------------------------
Init ==
    /\ dur = [s \in Slots |-> IF IsData(s) THEN Zero ELSE ZeroVec]
    /\ vol = [s \in Slots |-> None]
    /\ bad = [s \in Slots |-> FALSE]
    /\ bitRam = [s \in Slots |-> FALSE]
    /\ bitDur = [s \in Slots |-> FALSE]
    /\ logRam = [st \in Stripes |-> FALSE]
    /\ logDur = [st \in Stripes |-> FALSE]
    /\ logKnown = [st \in Stripes |-> FALSE]
    /\ logIO = <<>>
    /\ logStale = FALSE
    /\ dent = [d \in DataSlots |-> None]
    /\ pent = [p \in ParSlots |-> None]
    /\ job = [s \in Slots |-> None]
    /\ op = [st \in Stripes |-> None]
    /\ resync = [st \in Stripes |-> FALSE]
    /\ stuck = [st \in Stripes |-> FALSE]
    /\ rmwOnly = [st \in Stripes |-> FALSE]
    /\ syncPhase = "idle"
    /\ mode = "up"
    /\ crashLeft = {}
    /\ writes = 0 /\ crashes = 0 /\ failures = 0 /\ damages = 0

-----------------------------------------------------------------------------
(* The environment: writes from above, damage and crashes. *)

(* A write from above takes an entry of data, never a parity entry, and   *)
(* waits while its entry is under write back.                             *)
Write(d, v) ==
    /\ Up /\ writes < MaxWrites
    /\ IF dent[d] = None THEN DataFree > 0 ELSE ~dent[d].wb
    /\ dent' = [dent EXCEPT ![d] = [v |-> v, wb |-> FALSE]]
    /\ writes' = writes + 1
    /\ UNCHANGED <<diskv, logv, pent, job, op, resync, stuck, rmwOnly, ctlv,
                   crashes, failures, damages>>

Damage(s) ==
    /\ Up /\ damages < MaxDamage /\ bitRam[s] /\ ~bad[s]
    /\ bad' = [bad EXCEPT ![s] = TRUE]
    /\ damages' = damages + 1
    /\ UNCHANGED <<dur, vol, bitRam, bitDur, logv, cachev, ctlv,
                   writes, crashes, failures>>

(* A crash: a write of the log in flight lands or not, then the fate of *)
(* each slot is chosen, one at a time.                                   *)
Crash ==
    /\ Up /\ crashes < MaxCrashes
    /\ \E i \in 0..Len(logIO) : logDur' = IF i = 0 THEN logDur ELSE logIO[i]
    /\ mode' = "crashing"
    /\ crashLeft' = Slots
    /\ crashes' = crashes + 1
    /\ UNCHANGED <<diskv, logRam, logKnown, logIO, logStale, cachev, syncPhase,
                   writes, failures, damages>>

Outcomes(s) ==
    {dur[s]} \cup (IF vol[s] # None THEN {vol[s]} ELSE {})
             \cup (IF job[s] # None /\ job[s].phase = "write" THEN {job[s].val} ELSE {})

CrashSlot ==
    /\ mode = "crashing"
    /\ LET s == CHOOSE x \in crashLeft : TRUE IN
       /\ \E v \in Outcomes(s) :
            /\ dur' = [dur EXCEPT ![s] = v]
            /\ bad' = [bad EXCEPT ![s] = IF v # dur[s] THEN FALSE ELSE bad[s]]
       /\ crashLeft' = crashLeft \ {s}
       /\ mode' = IF crashLeft' = {} THEN "down" ELSE "crashing"
    /\ UNCHANGED <<vol, bitRam, bitDur, logv, cachev, syncPhase, cntv>>

(* The next resume: RAM starts again from the device, and the stripes *)
(* whose bit is set in the log are recomputed.                         *)
Recover ==
    /\ mode = "down"
    /\ mode' = "up"
    /\ vol' = [s \in Slots |-> None]
    /\ bitRam' = bitDur
    /\ logRam' = logDur
    /\ logKnown' = logDur
    /\ logIO' = <<>>
    /\ logStale' = FALSE
    /\ dent' = [d \in DataSlots |-> None]
    /\ pent' = [p \in ParSlots |-> None]
    /\ job' = [s \in Slots |-> None]
    /\ op' = [st \in Stripes |-> None]
    /\ resync' = logDur
    /\ stuck' = [st \in Stripes |-> FALSE]
    /\ rmwOnly' = [st \in Stripes |-> FALSE]
    /\ syncPhase' = "idle"
    /\ UNCHANGED <<dur, bad, bitDur, logDur, crashLeft, cntv>>

-----------------------------------------------------------------------------
(* The log of dirty stripes. *)

(* Before the first write back to a clean stripe, its bit is set and the *)
(* block written with FUA; one write of the log at a time.               *)
SetLog(st) ==
    /\ Worker /\ ~logKnown[st] /\ logIO = <<>>
    /\ \E d \in DataOf(st) : dent[d] # None
    /\ logRam' = [logRam EXCEPT ![st] = TRUE]
    /\ logIO' = Append(logIO, logRam')
    /\ UNCHANGED <<diskv, logDur, logKnown, logStale, cachev, ctlv, cntv>>

(* The device completes the writes of the log in any order. *)
LogDone(i) ==
    /\ Up /\ i \in 1..Len(logIO)
    /\ logIO' = SubSeq(logIO, 1, i - 1) \o SubSeq(logIO, i + 1, Len(logIO))
    /\ \/ /\ logDur' = logIO[i]
          /\ logKnown' = [st \in Stripes |-> logKnown[st] \/ (logIO[i][st] /\ logRam[st])]
          /\ UNCHANGED <<logStale, failures>>
       \/ /\ CanFail
          /\ logDur' \in {logDur, logIO[i]}
          /\ logStale' = TRUE
          /\ failures' = failures + 1
          /\ UNCHANGED logKnown
    /\ UNCHANGED <<diskv, logRam, cachev, ctlv, writes, crashes, damages>>

-----------------------------------------------------------------------------
(* The write back of a data member by read-modify-write: the old data is   *)
(* read and verified, unless its bit is clear, the data written, and only  *)
(* once the write succeeded the delta is added to the parity entries,      *)
(* which the worker took before the write.                                 *)

StartRMW(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
    /\ logKnown[st] /\ ~resync[st] /\ op[st] = None
    /\ PlaceFree /\ CanGetPar(st)
    /\ dent' = [dent EXCEPT ![d].wb = TRUE]
    /\ pent' = GetPar(st)
    /\ job' = [job EXCEPT ![d] = [kind |-> "rmw",
                                  phase |-> IF bitRam[d] THEN "read" ELSE "write",
                                  old |-> Zero, val |-> dent[d].v]]
    /\ UNCHANGED <<diskv, logv, op, resync, stuck, rmwOnly, ctlv, cntv>>

(* Parity only from verified data: old data that fails its CRC gives no *)
(* delta, and the stripe is recomputed instead.                          *)
RmwRead(d) ==
    LET st == d[1]
        r == ReadOf(d) IN
    /\ Up /\ job[d] # None /\ job[d].kind = "rmw" /\ job[d].phase = "read"
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ dent' = [dent EXCEPT ![d].wb = FALSE]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ pent' = DropPar(st, job')
       ELSE /\ job' = [job EXCEPT ![d].phase = "write", ![d].old = r]
            /\ UNCHANGED <<dent, resync, pent>>
    /\ UNCHANGED <<diskv, logv, op, stuck, rmwOnly, ctlv, cntv>>

(* A data member under write back is written; a failed write leaves the *)
(* data on the device unknown, so the stripe is recomputed.               *)
DataDone(d) ==
    LET st == d[1]
        j == job[d] IN
    /\ Up /\ j # None /\ j.kind \in {"rmw", "rcw", "plain"} /\ j.phase = "write"
    /\ \/ /\ vol' = [vol EXCEPT ![d] = j.val]
          /\ bad' = [bad EXCEPT ![d] = FALSE]
          /\ bitRam' = [bitRam EXCEPT ![d] = TRUE]
          /\ job' = [job EXCEPT ![d] = None]
          /\ dent' = [dent EXCEPT ![d] = None]
          /\ pent' = IF j.kind = "rmw" /\ ~resync[st]
                     THEN [p \in ParSlots |-> IF p \in ParOf(st)
                                              THEN AddDelta(pent[p], d[2], j.old, j.val)
                                              ELSE pent[p]]
                     ELSE pent
          /\ stuck' = [stuck EXCEPT ![st] = FALSE]
          /\ rmwOnly' = [rmwOnly EXCEPT ![st] = FALSE]
          /\ UNCHANGED <<resync, failures>>
       \/ /\ CanFail
          /\ \E landed \in BOOLEAN :
               /\ vol' = [vol EXCEPT ![d] = IF landed THEN j.val ELSE vol[d]]
               /\ bad' = [bad EXCEPT ![d] = IF landed THEN FALSE ELSE bad[d]]
          /\ job' = [job EXCEPT ![d] = None]
          /\ dent' = [dent EXCEPT ![d].wb = FALSE]
          /\ resync' = [resync EXCEPT ![st] = TRUE]
          /\ pent' = DropPar(st, job')
          /\ failures' = failures + 1
          /\ UNCHANGED <<bitRam, stuck, rmwOnly>>
    /\ UNCHANGED <<dur, bitDur, logv, op, ctlv, writes, crashes, damages>>

(* A stripe that cannot be recomputed writes its data back without parity: *)
(* its parity is of no use until a member is rewritten, and its bit stays.  *)
StartPlain(d) ==
    LET st == d[1] IN
    /\ Worker /\ stuck[st] /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
    /\ op[st] = None /\ logKnown[st] /\ PlaceFree
    /\ dent' = [dent EXCEPT ![d].wb = TRUE]
    /\ job' = [job EXCEPT ![d] = [kind |-> "plain", phase |-> "write",
                                  old |-> Zero, val |-> dent[d].v]]
    /\ UNCHANGED <<diskv, logv, pent, op, resync, stuck, rmwOnly, ctlv, cntv>>

-----------------------------------------------------------------------------
(* The write back of a parity entry: a full parity is written as it is; a  *)
(* delta by read-modify-write of the verified parity, zeros if its bit is  *)
(* clear. New deltas gather in the entry meanwhile.                        *)

StartParity(p) ==
    LET st == p[1]
        c == pent[p] IN
    /\ Worker /\ c # None /\ ~IsEmpty(c) /\ job[p] = None
    /\ logKnown[st] /\ ~resync[st] /\ op[st] = None /\ PlaceFree
    /\ job' = [job EXCEPT ![p] =
                 IF c # Garbage /\ c.kind = "full"
                 THEN [kind |-> "par", phase |-> "write", snap |-> c, val |-> c.v]
                 ELSE IF bitRam[p]
                 THEN [kind |-> "par", phase |-> "read", snap |-> c, val |-> ZeroVec]
                 ELSE [kind |-> "par", phase |-> "write", snap |-> c,
                       val |-> Apply(ZeroVec, c)]]
    /\ pent' = [pent EXCEPT ![p] = EmptyD]
    /\ UNCHANGED <<diskv, logv, dent, op, resync, stuck, rmwOnly, ctlv, cntv>>

ParRead(p) ==
    LET st == p[1]
        r == ReadOf(p) IN
    /\ Up /\ job[p] # None /\ job[p].kind = "par" /\ job[p].phase = "read"
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![p] = None]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ pent' = DropPar(st, job')
       ELSE /\ job' = [job EXCEPT ![p].phase = "write", ![p].val = Apply(r, job[p].snap)]
            /\ UNCHANGED <<resync, pent>>
    /\ UNCHANGED <<diskv, logv, dent, op, stuck, rmwOnly, ctlv, cntv>>

ParDone(p) ==
    LET st == p[1]
        j == job[p] IN
    /\ Up /\ j # None /\ j.kind = "par" /\ j.phase = "write"
    /\ \/ /\ vol' = [vol EXCEPT ![p] = j.val]
          /\ bad' = [bad EXCEPT ![p] = FALSE]
          /\ bitRam' = [bitRam EXCEPT ![p] = TRUE]
          /\ job' = [job EXCEPT ![p] = None]
          /\ pent' = [pent EXCEPT ![p] = IF IsEmpty(pent[p]) /\ ~RmwInFlight(st)
                                         THEN None ELSE pent[p]]
          /\ UNCHANGED <<resync, failures>>
       \/ /\ CanFail
          /\ \E landed \in BOOLEAN :
               /\ vol' = [vol EXCEPT ![p] = IF landed THEN j.val ELSE vol[p]]
               /\ bad' = [bad EXCEPT ![p] = IF landed THEN FALSE ELSE bad[p]]
          /\ job' = [job EXCEPT ![p] = None]
          /\ resync' = [resync EXCEPT ![st] = TRUE]
          /\ pent' = DropPar(st, job')
          /\ failures' = failures + 1
          /\ UNCHANGED bitRam
    /\ UNCHANGED <<dur, bitDur, logv, dent, op, stuck, rmwOnly, ctlv,
                   writes, crashes, damages>>

-----------------------------------------------------------------------------
(* A stripe operation computes the whole parity of a stripe: the data      *)
(* members in D from the cache, the others read and verified. It is the    *)
(* recompute of a stripe to resync, and, by choice of the stripe cache,    *)
(* reconstruct-write (some of D) or a full stripe (all, no read). Nothing  *)
(* else of the stripe is in flight meanwhile.                              *)

StartOp(st, D) ==
    /\ Worker /\ op[st] = None /\ ~InFlight(st) /\ logKnown[st] /\ ~stuck[st]
    /\ D \subseteq {d \in DataOf(st) : dent[d] # None /\ ~dent[d].wb}
    /\ resync[st] \/ (D # {} /\ ~rmwOnly[st])
    /\ CanGetPar(st)
    /\ dent' = [d \in DataSlots |-> IF d \in D THEN [dent[d] EXCEPT !.wb = TRUE] ELSE dent[d]]
    /\ pent' = GetPar(st)
    /\ op' = [op EXCEPT ![st] =
                [D |-> D, pending |-> D, phase |-> "read", forced |-> resync[st],
                 got |-> [i \in DataIdx |->
                            IF <<st, i>> \in D THEN dent[<<st, i>>].v
                            ELSE IF bitRam[<<st, i>>] THEN None ELSE Zero]]]
    /\ UNCHANGED <<diskv, logv, job, resync, stuck, rmwOnly, ctlv, cntv>>

OpRead(d) ==
    LET st == d[1] IN
    /\ Worker /\ op[st] # None /\ op[st].phase = "read"
    /\ op[st].got[d[2]] = None /\ job[d] = None /\ PlaceFree
    /\ job' = [job EXCEPT ![d] = [kind |-> "sread", phase |-> "read"]]
    /\ UNCHANGED <<diskv, logv, dent, pent, op, resync, stuck, rmwOnly, ctlv, cntv>>

(* A member that fails its CRC: a recompute to resync cannot be done, and *)
(* the stripe is stuck; one by choice falls back to read-modify-write. A   *)
(* read that completes after its operation was given up is dropped.        *)
OpReadDone(d) ==
    LET st == d[1]
        r == ReadOf(d)
        o == op[st] IN
    /\ Up /\ job[d] # None /\ job[d].kind = "sread"
    /\ job' = [job EXCEPT ![d] = None]
    /\ IF o = None
       THEN UNCHANGED <<dent, pent, op, stuck, rmwOnly>>
       ELSE IF r = Bad
       THEN /\ op' = [op EXCEPT ![st] = None]
            /\ dent' = [x \in DataSlots |-> IF x \in o.D THEN [dent[x] EXCEPT !.wb = FALSE]
                                            ELSE dent[x]]
            /\ IF o.forced
               THEN /\ stuck' = [stuck EXCEPT ![st] = TRUE]
                    /\ pent' = DropPar(st, job')
                    /\ UNCHANGED rmwOnly
               ELSE /\ rmwOnly' = [rmwOnly EXCEPT ![st] = TRUE]
                    /\ pent' = [p \in ParSlots |-> IF p \in ParOf(st) /\ IsEmpty(pent[p])
                                                   THEN None ELSE pent[p]]
                    /\ UNCHANGED stuck
       ELSE /\ op' = [op EXCEPT ![st].got[d[2]] = r]
            /\ UNCHANGED <<dent, pent, stuck, rmwOnly>>
    /\ UNCHANGED <<diskv, logv, resync, ctlv, cntv>>

(* All members known: the full parity goes into the parity entries, and *)
(* the members of D are written back.                                     *)
OpCompute(st) ==
    LET o == op[st] IN
    /\ Up /\ o # None /\ o.phase = "read"
    /\ \A i \in DataIdx : o.got[i] # None
    /\ \A d \in DataOf(st) : job[d] = None
    /\ pent' = [p \in ParSlots |-> IF p \in ParOf(st) THEN Full(o.got) ELSE pent[p]]
    /\ resync' = [resync EXCEPT ![st] = FALSE]
    /\ op' = [op EXCEPT ![st].phase = "write"]
    /\ UNCHANGED <<diskv, logv, dent, job, stuck, rmwOnly, ctlv, cntv>>

OpWrite(d) ==
    LET st == d[1] IN
    /\ Worker /\ op[st] # None /\ op[st].phase = "write"
    /\ d \in op[st].pending /\ job[d] = None /\ PlaceFree
    /\ job' = [job EXCEPT ![d] = [kind |-> "rcw", phase |-> "write",
                                  old |-> Zero, val |-> dent[d].v]]
    /\ op' = [op EXCEPT ![st].pending = @ \ {d}]
    /\ UNCHANGED <<diskv, logv, dent, pent, resync, stuck, rmwOnly, ctlv, cntv>>

OpEnd(st) ==
    /\ Up /\ op[st] # None /\ op[st].phase = "write" /\ op[st].pending = {}
    /\ \A d \in DataOf(st) : job[d] = None
    /\ op' = [op EXCEPT ![st] = None]
    /\ UNCHANGED <<diskv, logv, dent, pent, job, resync, stuck, rmwOnly, ctlv, cntv>>

-----------------------------------------------------------------------------
(* The sync: it waits until nothing is in flight, flushes the lower device, *)
(* writes the bitmap of written chunks, then clears the bits of the log of  *)
(* the stripes whose parity is durable and that wait for nothing: nothing *)
(* to recompute, no parity entry, no stripe operation and no dirty data    *)
(* entry, as clearing the bit of a stripe about to be written back would   *)
(* only cost a set again. A block of the log whose last write failed is    *)
(* written again.                                                          *)

SyncStart ==
    /\ Worker /\ logIO = <<>>
    /\ \A s \in Slots : job[s] = None
    /\ \A st \in Stripes : op[st] = None
    /\ (\E s \in Slots : vol[s] # None) \/ bitRam # bitDur \/ logStale
       \/ \E st \in Stripes : Clearable(st)
    /\ \/ /\ dur' = [s \in Slots |-> View(s)]
          /\ vol' = [s \in Slots |-> None]
          /\ syncPhase' = "bits"
          /\ UNCHANGED failures
       \/ /\ CanFail
          /\ failures' = failures + 1
          /\ UNCHANGED <<dur, vol, syncPhase>>
    /\ UNCHANGED <<bad, bitRam, bitDur, logv, cachev, mode, crashLeft,
                   writes, crashes, damages>>

SyncBits ==
    /\ Up /\ syncPhase = "bits"
    /\ bitDur' = bitRam
    /\ syncPhase' = "clear"
    /\ UNCHANGED <<dur, vol, bad, bitRam, logv, cachev, mode, crashLeft, cntv>>

SyncClear ==
    LET C == {st \in Stripes : Clearable(st)} IN
    /\ Up /\ syncPhase = "clear"
    /\ IF C = {} /\ ~logStale
       THEN /\ syncPhase' = "idle"
            /\ UNCHANGED logv
       ELSE /\ logRam' = [st \in Stripes |-> IF st \in C THEN FALSE ELSE logRam[st]]
            /\ logKnown' = [st \in Stripes |-> IF st \in C THEN FALSE ELSE logKnown[st]]
            /\ logIO' = Append(logIO, logRam')
            /\ logStale' = FALSE
            /\ syncPhase' = "log"
            /\ UNCHANGED logDur
    /\ UNCHANGED <<diskv, cachev, mode, crashLeft, cntv>>

SyncLog ==
    /\ Up /\ syncPhase = "log" /\ logIO = <<>>
    /\ syncPhase' = "idle"
    /\ UNCHANGED <<diskv, logv, cachev, mode, crashLeft, cntv>>

-----------------------------------------------------------------------------
(* Nothing left to do: every entry written back, every parity durable, *)
(* every bit of the log clear but those of stuck stripes.              *)
Quiet ==
    /\ Up /\ syncPhase = "idle" /\ logIO = <<>> /\ ~logStale
    /\ \A s \in Slots : job[s] = None /\ vol[s] = None
    /\ \A d \in DataSlots : dent[d] = None
    /\ \A p \in ParSlots : pent[p] = None
    /\ bitRam = bitDur
    /\ \A st \in Stripes :
         /\ op[st] = None
         /\ resync[st] => stuck[st]
         /\ ~stuck[st] => ~logRam[st] /\ ~logDur[st]

Done == Quiet /\ UNCHANGED vars

Env ==
    \/ \E d \in DataSlots, v \in Values : Write(d, v)
    \/ \E s \in Slots : Damage(s)
    \/ Crash

Sys ==
    \/ CrashSlot \/ Recover
    \/ \E st \in Stripes : SetLog(st)
    \/ \E i \in 1..Len(logIO) : LogDone(i)
    \/ \E d \in DataSlots : StartRMW(d) \/ RmwRead(d) \/ DataDone(d) \/ StartPlain(d)
                           \/ OpRead(d) \/ OpReadDone(d) \/ OpWrite(d)
    \/ \E p \in ParSlots : StartParity(p) \/ ParRead(p) \/ ParDone(p)
    \/ \E st \in Stripes : (\E D \in SUBSET DataOf(st) : StartOp(st, D))
                           \/ OpCompute(st) \/ OpEnd(st)
    \/ SyncStart \/ SyncBits \/ SyncClear \/ SyncLog

Next == Env \/ Sys \/ Done

Fairness ==
    /\ WF_vars(CrashSlot) /\ WF_vars(Recover)
    /\ \A st \in Stripes :
         /\ WF_vars(SetLog(st))
         /\ WF_vars(\E D \in SUBSET DataOf(st) : StartOp(st, D))
         /\ WF_vars(OpCompute(st)) /\ WF_vars(OpEnd(st))
    /\ WF_vars(\E i \in 1..Len(logIO) : LogDone(i))
    /\ \A d \in DataSlots :
         /\ WF_vars(StartRMW(d)) /\ WF_vars(RmwRead(d)) /\ WF_vars(DataDone(d))
         /\ WF_vars(StartPlain(d)) /\ WF_vars(OpRead(d)) /\ WF_vars(OpReadDone(d))
         /\ WF_vars(OpWrite(d))
    /\ \A p \in ParSlots :
         WF_vars(StartParity(p)) /\ WF_vars(ParRead(p)) /\ WF_vars(ParDone(p))
    /\ WF_vars(SyncStart) /\ WF_vars(SyncBits) /\ WF_vars(SyncClear) /\ WF_vars(SyncLog)

Spec == Init /\ [][Next]_vars /\ Fairness

-----------------------------------------------------------------------------
(* Properties. *)

DataView(st, bits, val) == [i \in DataIdx |-> IF bits[<<st, i>>] THEN val[<<st, i>>] ELSE Zero]
ParView(p, bits, val) == IF bits[p] THEN val[p] ELSE ZeroVec
Consistent(st, bits, val) == \A p \in ParOf(st) : ParView(p, bits, val) = DataView(st, bits, val)

(* After a crash, a stripe whose bit is clear in the log has the parity of *)
(* its data on the device: the log covers every other stripe.              *)
LogCovers ==
    mode = "down" => \A st \in Stripes : ~logDur[st] => Consistent(st, bitDur, dur)

(* A stripe with nothing pending has the parity of its data, so a member *)
(* lost can be rebuilt from the others.                                   *)
AtRest(st) == ~resync[st] /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
AtRestConsistent ==
    Up => \A st \in Stripes : AtRest(st) => Consistent(st, bitRam, [s \in Slots |-> View(s)])

(* A parity is never wrong: no delta is applied to a parity it does not *)
(* belong to.                                                            *)
NoGarbage ==
    /\ \A p \in ParSlots :
         /\ dur[p] # Garbage /\ vol[p] # Garbage /\ pent[p] # Garbage
         /\ job[p] # None => job[p].val # Garbage /\ job[p].snap # Garbage

(* Parity only from verified data. *)
HasBad(v) == v \notin {Garbage, None} /\ \E i \in DataIdx : v[i] = Bad
NoBadInParity ==
    \A p \in ParSlots :
        /\ ~HasBad(dur[p]) /\ ~HasBad(vol[p])
        /\ pent[p] \notin {None, Garbage} /\ pent[p].kind = "full" => ~HasBad(pent[p].v)
        /\ job[p] # None => ~HasBad(job[p].val)

(* The worker trusts a bit of the log only once it is on the device. *)
LogKnownDurable == Up => \A st \in Stripes : logKnown[st] => logDur[st]

(* Every write back ends, and the device settles once the environment *)
(* stops: no deadlock, no write back left behind, no bit left set.     *)
WritebackEnds ==
    \A d \in DataSlots : (dent[d] # None /\ dent[d].wb) ~> (dent[d] = None \/ ~dent[d].wb)
Settles == <>[]Quiet

Symmetry == Permutations(Values)
=============================================================================
