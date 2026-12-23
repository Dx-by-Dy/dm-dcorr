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
(* flush makes it durable, the device also writes any of it to the medium  *)
(* when it likes, a crash keeps for each slot its durable value, its       *)
(* cached value or a write in flight, and a flush that fails may drop one  *)
(* write (Dropping). The log of dirty stripes is one                       *)
(* block, written whole and at once; the two copies of D32 make it so.     *)
(* The bitmap of written chunks reaches the device at the second step of a *)
(* sync, whole; its own protocol is checked by the tests of the driver.    *)
(*                                                                         *)
(* The worker of the cache runs one action at a time; the completions of   *)
(* lower requests and the writes from above run between them.             *)
(*                                                                         *)
(* Deferred parity (K8): up to D data members of a stripe are written      *)
(* without updating its parity, its bit kept set in the log, and the       *)
(* parity of their new data kept in RAM, in a pool of its own, until a     *)
(* stripe operation catches the parity up. D changes at run time and is 0  *)
(* after the first error until the table is replaced, here a crash.        *)
(*                                                                         *)
(* The rebuild (K9, D42): a data member that fails its CRC or its read, an *)
(* erasure, is rebuilt from the other members and a parity, as Reed-       *)
(* Solomon solves for up to M erasures, and the value is taken only if it  *)
(* passes the CRC of the member: one of the values its leading and its     *)
(* trailing copy hold, here the set crc. The model checks that a value     *)
(* taken is the data of the member, and that a stripe rebuilds within its  *)
(* strict protection.                                                      *)
(*                                                                         *)
(* Discard (K10, D43): a discard or a write zeroes of a whole chunk waits  *)
(* for the worker, which drops its entry and clears its bit; a member      *)
(* written before has the bit of its stripe set in the log first, as a     *)
(* write back does, and its stripe marked for its resync, as no delta can  *)
(* follow it. The cleared member reads as zeros; the bit reaches the       *)
(* device with the next sync, and no copy of its CRC accepts its old data  *)
(* from then on.                                                           *)
(*                                                                         *)
(* The rebuild with a discarded member (K10d, D44): until the resync the   *)
(* parity on the device still encodes the data of a member discarded,      *)
(* which stays below. So another member lost in that stripe is solved for  *)
(* with the members cleared as zeros, or among the unknowns, or with the   *)
(* data below of those written once, the CRC of the member lost deciding   *)
(* each time. That a member was written once is told by the copies of its  *)
(* CRC, or by the tombstone the sync leaves in them while the parity of    *)
(* the stripe on the device may encode its data: zeros only after that.    *)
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
    DeferMax,       \* the largest D: data members of a stripe written with its parity deferred
    NewEntries,     \* the pool of the parity of new data, M entries for each deferred stripe
    Dropping,       \* what a flush that fails may drop from the cache of the device, one: of "data", "par"
    MaxWrites, MaxCrashes, MaxFailures, MaxDamage, MaxDChanges,
    None, Bad, Garbage, \* model values
    Tomb            \* the tombstone in the copies of a CRC: a value no data has

ASSUME /\ K >= 1 /\ M >= 1
       /\ ParEntries >= M /\ DataEntries >= 1 /\ Places >= 1
       /\ DeferMax \in 0..M /\ NewEntries >= 0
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
    crc,        \* the values the two copies of the CRC of a data slot accept: those
                \* written since a sync last made them one, over-approximated;
                \* {Tomb} the tombstone of a member discarded, {} zeros
    fresh,      \* the value of a data slot written back since the last sync in this
                \* table, which its leading copy of the CRC holds and the device too; or None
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
    nent,       \* the parity of the new data of a deferred stripe: the value
                \* written to each deferred member, None for the others; or None
    dcap,       \* the D in force at the last deferral to the stripe, to check the bound
    held,       \* to check the rebuild with a discarded member: the data members
                \* written when the stripe met its first discard at rest, while nothing
                \* was written to it since, so that its parity encodes their data, but
                \* that of the deferred ones, as long as nent tells them; or None
    syncPhase,  \* "idle", "bits", "clear", "log"
    mode,       \* "up", "crashing", "down"
    crashLeft,  \* the slots whose fate in a crash is not chosen yet
    disc,       \* the data slots whose discard waits for the worker
    dlim,       \* D as the user set it
    guard,      \* an error was seen since the last resume: D is 0
    writes, crashes, failures, damages, dchanges

diskv == <<dur, vol, bad, crc, fresh, bitRam, bitDur>>
logv == <<logRam, logDur, logKnown, logIO, logStale>>
cachev == <<dent, pent, job, op, resync, stuck, rmwOnly>>
defv == <<nent, dcap, held>>
ctlv == <<syncPhase, mode, crashLeft, disc>>
dctl == <<dlim, guard>>
cntv == <<writes, crashes, failures, damages, dchanges>>
vars == <<diskv, logv, cachev, defv, ctlv, dctl, cntv>>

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

(* No lower request in flight on a stripe but of the kind given. *)
NoJobBut(st, kind) == \A s \in MembersOf(st) : IF job[s] = None THEN TRUE ELSE job[s].kind = kind

(* The D in force, and the data members deferred in a stripe. *)
DNow == IF guard THEN 0 ELSE dlim
Deferred(st) == IF nent[st] = None THEN {} ELSE {i \in DataIdx : nent[st][i] # None}
NewFree == NewEntries - M * Cardinality({st \in Stripes : nent[st] # None})

Clearable(st) == /\ logRam[st] /\ ~resync[st] /\ op[st] = None /\ NoPar(st)
                  /\ \A d \in DataOf(st) : dent[d] = None /\ ~(d \in disc /\ bitRam[d])
                  /\ nent[st] = None

(* The rebuild. A slot whose bit is clear reads as zeros without a read.   *)
ReadAt(s) == IF bitRam[s] THEN ReadOf(s) ELSE IF IsData(s) THEN Zero ELSE ZeroVec
LostData(st) == {i \in DataIdx : ReadAt(<<st, i>>) = Bad}
GoodPar(st) == {p \in ParOf(st) : ReadAt(p) # Bad}

(* Solving with the parities Q for the data members U unknown, val the     *)
(* data of the others: right if the parities encode it for every one of    *)
(* them, a wrong value otherwise, which no CRC accepts.                    *)
FromParity(d, Q, U, val) ==
    LET q == CHOOSE x \in Q : TRUE IN
    IF /\ \A x \in Q : ReadAt(x) # Garbage
       /\ \A x \in Q : ReadAt(x) = ReadAt(q)
       /\ \A j \in DataIdx \ U : ReadAt(q)[j] = val[j]
    THEN ReadAt(q)[d[2]] ELSE Garbage

(* A deferred member from the parity of new data, which encodes the        *)
(* deferred members alone: at most M of them, so it solves for any lost,   *)
(* or cleared by a discard since.                                          *)
Cleared(st) == {i \in DataIdx : ~bitRam[<<st, i>>]}
FromNew(d) ==
    LET st == d[1] IN
    IF \A j \in Deferred(st) \ (LostData(st) \cup Cleared(st)) : nent[st][j] = ReadAt(<<st, j>>)
    THEN nent[st][d[2]] ELSE Garbage

(* What the code may give for a data member, one value for each choice of *)
(* the parities; none if the unknowns are more than the parities read. The *)
(* unknowns are the erasures and the deferred members, whose old data the  *)
(* parity on the device encodes. A member whose bit is clear counts as     *)
(* zeros. In a stripe to recompute it may be one discarded, whose data the *)
(* parity still encodes, and an entry that is not zeros tells that it was  *)
(* written once, not which of the two holds: a resync since the discard    *)
(* leaves the entry till a sync after it (35, D67). So all the members     *)
(* cleared are tried as unknowns; and each written once as zeros or, those *)
(* in B, by its data below, in every choice of them: known where a copy of *)
(* its CRC accepts it, an unknown where its CRC accepts nothing, and with  *)
(* a tombstone, which hides damage below, either of the two, those in N    *)
(* unknown. Only the CRC of the member lost checks what they gave.         *)
Rebuilds(d) ==
    LET st == d[1]
        U == LostData(st) \cup Deferred(st)
        C == Cleared(st) \ U
        Once == {j \in C : crc[<<st, j>>] # {}}
        Tombs == {j \in C : crc[<<st, j>>] = {Tomb}}
        Damaged == {j \in Once \ Tombs : ReadOf(<<st, j>>) \notin crc[<<st, j>>]}
        zeros == [j \in DataIdx |-> ReadAt(<<st, j>>)]
        below(B) == [j \in DataIdx |-> IF j \in B THEN ReadOf(<<st, j>>) ELSE ReadAt(<<st, j>>)]
        Solve(V, val) == {FromParity(d, Q, V, val) :
                            Q \in {Q \in SUBSET GoodPar(st) : Cardinality(Q) = Cardinality(V)}} IN
    IF d[2] \in Deferred(st) THEN {FromNew(d)}
    ELSE Solve(U, zeros)
         \cup (IF resync[st]
               THEN Solve(U \cup C, zeros)
                    \cup UNION {UNION {Solve(U \cup (B \cap Damaged) \cup N, below(B)) : N \in SUBSET (B \cap Tombs)} :
                                   B \in SUBSET Once}
               ELSE {})

(* A value rebuilt is taken if it passes the CRC of the member. In a stripe *)
(* to recompute, whose parity may lag behind its data, only if both copies *)
(* of the CRC agree on it, or if the member was written back with it since *)
(* the last sync in this table: else it may be the data before the last    *)
(* write, which the trailing copy still accepts. After a crash the leading *)
(* copy may hold a value that never reached the device.                    *)
Accept(d, r) == r \in crc[d] /\ (resync[d[1]] => crc[d] = {r} \/ fresh[d] = r)
Rebuilt(d) == {r \in Rebuilds(d) : Accept(d, r)}

-----------------------------------------------------------------------------
InitAs(data, par, accepts, bit) ==
    /\ dur = [s \in Slots |-> IF IsData(s) THEN data ELSE par]
    /\ vol = [s \in Slots |-> None]
    /\ bad = [s \in Slots |-> FALSE]
    /\ crc = [d \in DataSlots |-> accepts]
    /\ fresh = [d \in DataSlots |-> None]
    /\ bitRam = [s \in Slots |-> bit]
    /\ bitDur = [s \in Slots |-> bit]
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
    /\ nent = [st \in Stripes |-> None]
    /\ dcap = [st \in Stripes |-> DeferMax]
    /\ held = [st \in Stripes |-> None]
    /\ syncPhase = "idle"
    /\ mode = "up"
    /\ crashLeft = {}
    /\ disc = {}
    /\ dlim \in 0..DeferMax
    /\ guard = FALSE
    /\ writes = 0 /\ crashes = 0 /\ failures = 0 /\ damages = 0 /\ dchanges = 0

(* A device just formatted; or every data member written and the stripes at *)
(* rest, for a history of discards, which takes K writes more from an      *)
(* empty stripe.                                                           *)
Init == InitAs(Zero, ZeroVec, {}, FALSE)
InitFull == \E v \in Values : InitAs(v, [i \in DataIdx |-> v], {v}, TRUE)

-----------------------------------------------------------------------------
(* The environment: writes from above, damage and crashes. *)

(* A write from above takes an entry of data, never a parity entry, and   *)
(* waits while its entry is under write back.                             *)
Write(d, v) ==
    /\ Up /\ writes < MaxWrites
    /\ IF dent[d] = None THEN DataFree > 0 ELSE ~dent[d].wb
    /\ dent' = [dent EXCEPT ![d] = [v |-> v, wb |-> FALSE]]
    /\ writes' = writes + 1
    /\ UNCHANGED <<diskv, logv, pent, job, op, resync, stuck, rmwOnly, defv, ctlv, dctl,
                   crashes, failures, damages, dchanges>>

Damage(s) ==
    /\ Up /\ damages < MaxDamage /\ bitRam[s] /\ ~bad[s]
    /\ bad' = [bad EXCEPT ![s] = TRUE]
    /\ damages' = damages + 1
    /\ UNCHANGED <<dur, vol, crc, fresh, bitRam, bitDur, logv, cachev, defv, ctlv, dctl,
                   writes, crashes, failures, dchanges>>

(* The device writes its cache to the medium when it likes, so that a write *)
(* over one not flushed may leave the first, the second or neither. Only   *)
(* while that second write is in flight: until then a read gives the same, *)
(* and a crash may leave the same, whether the first is on the medium or   *)
(* in the cache; taken at any time the states are more than twice as many. *)
Destage(s) ==
    /\ Up /\ vol[s] # None /\ job[s] # None /\ job[s].phase = "write"
    /\ dur' = [dur EXCEPT ![s] = vol[s]]
    /\ vol' = [vol EXCEPT ![s] = None]
    /\ bad' = [bad EXCEPT ![s] = FALSE]
    /\ UNCHANGED <<crc, fresh, bitRam, bitDur, logv, cachev, defv, ctlv, dctl, cntv>>

(* The user sets D at run time. *)
SetD(n) ==
    /\ Up /\ dchanges < MaxDChanges /\ n # dlim
    /\ dlim' = n
    /\ dchanges' = dchanges + 1
    /\ UNCHANGED <<diskv, logv, cachev, defv, ctlv, guard, writes, crashes, failures, damages>>

(* A crash: a write of the log in flight lands or not, then the fate of *)
(* each slot is chosen, one at a time.                                   *)
Crash ==
    /\ Up /\ crashes < MaxCrashes
    /\ \E i \in 0..Len(logIO) : logDur' = IF i = 0 THEN logDur ELSE logIO[i]
    /\ mode' = "crashing"
    /\ crashLeft' = Slots
    /\ crashes' = crashes + 1
    /\ fresh' = [d \in DataSlots |-> None]
    /\ held' = [st \in Stripes |->
                  IF /\ nent[st] = None
                     /\ \A s \in MembersOf(st) : vol[s] = None /\ (bitRam[s] => bitDur[s])
                  THEN held[st] ELSE None]
    /\ UNCHANGED <<dur, vol, bad, crc, bitRam, bitDur, logRam, logKnown, logIO, logStale, cachev, nent, dcap,
                   syncPhase, disc, dctl, writes, failures, damages, dchanges>>

(* Whether the job of a slot is on its way to the device: a job of parity *)
(* is taken first, then sent.                                            *)
Sent(s) == IF job[s].kind = "par" THEN job[s].sent ELSE TRUE

Outcomes(s) ==
    {dur[s]} \cup (IF vol[s] # None THEN {vol[s]} ELSE {})
             \cup (IF job[s] # None /\ job[s].phase = "write" /\ Sent(s) THEN {job[s].val} ELSE {})

CrashSlot ==
    /\ mode = "crashing"
    /\ LET s == CHOOSE x \in crashLeft : TRUE IN
       /\ \E v \in Outcomes(s) :
            /\ dur' = [dur EXCEPT ![s] = v]
            /\ bad' = [bad EXCEPT ![s] = IF v # dur[s] THEN FALSE ELSE bad[s]]
       /\ crc' = IF IsData(s) /\ job[s] # None /\ job[s].phase = "write"
                 THEN [crc EXCEPT ![s] = @ \cup {job[s].val}] ELSE crc
       /\ crashLeft' = crashLeft \ {s}
       /\ mode' = IF crashLeft' = {} THEN "down" ELSE "crashing"
    /\ UNCHANGED <<vol, fresh, bitRam, bitDur, logv, cachev, defv, syncPhase, disc, dctl, cntv>>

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
    /\ nent' = [st \in Stripes |-> None]
    /\ dcap' = [st \in Stripes |-> DeferMax]
    /\ syncPhase' = "idle"
    /\ disc' = {}
    /\ guard' = FALSE
    /\ UNCHANGED <<dur, bad, crc, fresh, bitDur, logDur, held, crashLeft, dlim, cntv>>

-----------------------------------------------------------------------------
(* The log of dirty stripes. *)

(* Before the first write to a clean stripe, or a discard of a member     *)
(* written, its bit is set and the block written with FUA; one write of  *)
(* the log at a time. Reads may come first.                               *)
SetLog(st) ==
    /\ Worker /\ ~logKnown[st] /\ logIO = <<>>
    /\ \/ \E d \in DataOf(st) : dent[d] # None \/ (d \in disc /\ bitRam[d])
       \/ \E p \in ParOf(st) : pent[p] # None
       \/ op[st] # None
    /\ logRam' = [logRam EXCEPT ![st] = TRUE]
    /\ logIO' = Append(logIO, logRam')
    /\ UNCHANGED <<diskv, logDur, logKnown, logStale, cachev, defv, ctlv, dctl, cntv>>

(* The device completes the writes of the log in any order. One that       *)
(* succeeds with the bits as they are in RAM ends what a failed one left:  *)
(* the device holds that log, and no sync has to write it again.           *)
LogDone(i) ==
    /\ Up /\ i \in 1..Len(logIO)
    /\ logIO' = SubSeq(logIO, 1, i - 1) \o SubSeq(logIO, i + 1, Len(logIO))
    /\ \/ /\ logDur' = logIO[i]
          /\ logKnown' = [st \in Stripes |-> logKnown[st] \/ (logIO[i][st] /\ logRam[st])]
          /\ logStale' = (logStale /\ logIO[i] # logRam)
          /\ UNCHANGED <<failures, guard>>
       \/ /\ CanFail
          /\ logDur' \in {logDur, logIO[i]}
          /\ logStale' = TRUE
          /\ failures' = failures + 1
          /\ guard' = TRUE
          /\ UNCHANGED logKnown
    /\ UNCHANGED <<diskv, logRam, cachev, defv, ctlv, dlim, writes, crashes, damages, dchanges>>

-----------------------------------------------------------------------------
(* The write back of a data member by read-modify-write: the old data is   *)
(* read and verified, unless its bit is clear, the data written, and only  *)
(* once the write succeeded the delta is added to the parity entries,      *)
(* which the worker took before the write. The read may come before the  *)
(* bit of the stripe is on the device, the write only after it.           *)

StartRMW(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
    /\ bitRam[d] \/ logKnown[st]
    /\ ~resync[st] /\ op[st] = None /\ nent[st] = None
    /\ PlaceFree /\ CanGetPar(st)
    /\ dent' = [dent EXCEPT ![d].wb = TRUE]
    /\ pent' = GetPar(st)
    /\ job' = [job EXCEPT ![d] = [kind |-> "rmw",
                                  phase |-> IF bitRam[d] THEN "read" ELSE "write",
                                  old |-> Zero, val |-> dent[d].v]]
    /\ held' = [held EXCEPT ![st] = None]
    /\ UNCHANGED <<diskv, logv, op, resync, stuck, rmwOnly, nent, dcap, ctlv, dctl, cntv>>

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
            /\ guard' = TRUE
       ELSE /\ logKnown[st]
            /\ job' = [job EXCEPT ![d].phase = "write", ![d].old = r]
            /\ UNCHANGED <<dent, resync, pent, guard>>
    /\ UNCHANGED <<diskv, logv, op, stuck, rmwOnly, defv, ctlv, dlim, cntv>>

(* A data member under write back is written; a failed write leaves the *)
(* data on the device unknown, so the stripe is recomputed.               *)
DataDone(d) ==
    LET st == d[1]
        j == job[d] IN
    /\ Up /\ j # None /\ j.kind \in {"rmw", "rcw", "plain", "defer"} /\ j.phase = "write"
    /\ crc' = [crc EXCEPT ![d] = @ \cup {j.val}]
    /\ \/ /\ vol' = [vol EXCEPT ![d] = j.val]
          /\ bad' = [bad EXCEPT ![d] = FALSE]
          /\ fresh' = [fresh EXCEPT ![d] = j.val]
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
          /\ UNCHANGED <<resync, failures, guard>>
       \/ /\ CanFail
          /\ \E landed \in BOOLEAN :
               /\ vol' = [vol EXCEPT ![d] = IF landed THEN j.val ELSE vol[d]]
               /\ bad' = [bad EXCEPT ![d] = IF landed THEN FALSE ELSE bad[d]]
          /\ fresh' = [fresh EXCEPT ![d] = None]
          /\ job' = [job EXCEPT ![d] = None]
          /\ dent' = [dent EXCEPT ![d].wb = FALSE]
          /\ resync' = [resync EXCEPT ![st] = TRUE]
          /\ pent' = DropPar(st, job')
          /\ failures' = failures + 1
          /\ guard' = TRUE
          /\ UNCHANGED <<bitRam, stuck, rmwOnly>>
    /\ UNCHANGED <<dur, bitDur, logv, op, defv, ctlv, dlim, writes, crashes, damages, dchanges>>

(* A stripe that cannot be recomputed writes its data back without parity: *)
(* its parity is of no use until a member is rewritten, and its bit stays.  *)
(* So may a stripe marked but no longer stuck: the driver takes the kind of *)
(* a write back while the stripe is stuck, and another member written back  *)
(* without parity may end and unstick it before this one is sent; the       *)
(* stripe stays marked, and its resync recomputes its parity later.         *)
StartPlain(d) ==
    LET st == d[1] IN
    /\ Worker /\ resync[st] /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
    /\ op[st] = None /\ logKnown[st] /\ PlaceFree
    /\ dent' = [dent EXCEPT ![d].wb = TRUE]
    /\ job' = [job EXCEPT ![d] = [kind |-> "plain", phase |-> "write",
                                  old |-> Zero, val |-> dent[d].v]]
    /\ held' = [held EXCEPT ![st] = None]
    /\ UNCHANGED <<diskv, logv, pent, op, resync, stuck, rmwOnly, nent, dcap, ctlv, dctl, cntv>>

-----------------------------------------------------------------------------
(* Deferred parity: a data member written without a delta, its parity left *)
(* to a later stripe operation, while the stripe holds at most D such       *)
(* members and the parity of their new data is kept in RAM. Old data is not *)
(* read. A member deferred already is read first, to take its previous      *)
(* value out of the parity of the new data.                                 *)

StartDefer(d) ==
    LET st == d[1]
        i == d[2] IN
    /\ Worker /\ dent[d] # None /\ ~dent[d].wb /\ job[d] = None
    /\ i \in Deferred(st) \/ logKnown[st]
    /\ ~resync[st] /\ ~stuck[st] /\ op[st] = None /\ PlaceFree
    /\ NoPar(st)
    /\ NoJobBut(st, "defer")
    /\ Cardinality(Deferred(st) \cup {i}) <= DNow
    /\ IF nent[st] = None THEN NewFree >= M ELSE TRUE
    /\ dent' = [dent EXCEPT ![d].wb = TRUE]
    /\ IF i \in Deferred(st)
       THEN /\ job' = [job EXCEPT ![d] = [kind |-> "defer", phase |-> "read",
                                         old |-> Zero, val |-> dent[d].v]]
            /\ UNCHANGED nent
       ELSE /\ job' = [job EXCEPT ![d] = [kind |-> "defer", phase |-> "write",
                                         old |-> Zero, val |-> dent[d].v]]
            /\ nent' = [nent EXCEPT ![st] =
                           [(IF nent[st] = None THEN NoDelta ELSE nent[st]) EXCEPT ![i] = dent[d].v]]
    /\ dcap' = [dcap EXCEPT ![st] = IF guard THEN 0 ELSE dlim]
    /\ held' = [held EXCEPT ![st] = None]
    /\ UNCHANGED <<diskv, logv, pent, op, resync, stuck, rmwOnly, ctlv, dctl, cntv>>

(* The previous value of a deferred member, verified, is replaced in the  *)
(* parity of the new data; one that fails its CRC has the stripe          *)
(* recomputed from the device instead. If another member failed meanwhile, *)
(* the stripe is to be recomputed anyway and the write goes on.           *)
DeferRead(d) ==
    LET st == d[1]
        r == ReadOf(d) IN
    /\ Up /\ job[d] # None /\ job[d].kind = "defer" /\ job[d].phase = "read"
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ dent' = [dent EXCEPT ![d].wb = FALSE]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ guard' = TRUE
            /\ UNCHANGED nent
       ELSE /\ logKnown[st]
            /\ job' = [job EXCEPT ![d].phase = "write"]
            /\ nent' = IF nent[st] = None THEN nent
                       ELSE [nent EXCEPT ![st][d[2]] = IF r = nent[st][d[2]] THEN job[d].val ELSE Garbage]
            /\ UNCHANGED <<dent, resync, guard>>
    /\ UNCHANGED <<diskv, logv, pent, op, stuck, rmwOnly, dcap, held, ctlv, dlim, cntv>>

-----------------------------------------------------------------------------
(* The write back of a parity entry: a full parity is written as it is; a  *)
(* delta by read-modify-write of the verified parity, zeros if its bit is  *)
(* clear. New deltas gather in the entry meanwhile. The parity a stripe    *)
(* operation computed is written while it writes its members. The entry   *)
(* is taken first, then its job sent, see ParSend.                        *)

StartParity(p) ==
    LET st == p[1]
        c == pent[p] IN
    /\ Worker /\ c # None /\ ~IsEmpty(c) /\ job[p] = None
    /\ logKnown[st] /\ ~resync[st] /\ PlaceFree
    /\ IF op[st] = None THEN TRUE ELSE op[st].phase = "write"
    /\ job' = [job EXCEPT ![p] =
                 IF c # Garbage /\ c.kind = "full"
                 THEN [kind |-> "par", phase |-> "write", snap |-> c, val |-> c.v, sent |-> FALSE]
                 ELSE IF bitRam[p]
                 THEN [kind |-> "par", phase |-> "read", snap |-> c, val |-> ZeroVec,
                       sent |-> FALSE]
                 ELSE [kind |-> "par", phase |-> "write", snap |-> c,
                       val |-> Apply(ZeroVec, c), sent |-> FALSE]]
    /\ pent' = [pent EXCEPT ![p] = EmptyD]
    /\ UNCHANGED <<diskv, logv, dent, op, resync, stuck, rmwOnly, defv, ctlv, dctl, cntv>>

(* The worker sends the job of a write back of parity it took before. A   *)
(* sync may come between, as the driver flushes the lower device before   *)
(* it reads the old parity, but not while a job is sent: the worker waits *)
(* for the jobs in flight, and sends none while it syncs.                 *)
ParSend(p) ==
    /\ Worker /\ job[p] # None /\ job[p].kind = "par" /\ ~job[p].sent
    /\ job' = [job EXCEPT ![p].sent = TRUE]
    /\ held' = [held EXCEPT ![p[1]] = None]
    /\ UNCHANGED <<diskv, logv, pent, dent, op, resync, stuck, rmwOnly, nent, dcap, ctlv, dctl, cntv>>

ParRead(p) ==
    LET st == p[1]
        r == ReadOf(p) IN
    /\ Up /\ job[p] # None /\ job[p].kind = "par" /\ job[p].sent /\ job[p].phase = "read"
    /\ IF r = Bad
       THEN /\ job' = [job EXCEPT ![p] = None]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ pent' = DropPar(st, job')
            /\ guard' = TRUE
       ELSE /\ job' = [job EXCEPT ![p].phase = "write", ![p].val = Apply(r, job[p].snap)]
            /\ UNCHANGED <<resync, pent, guard>>
    /\ UNCHANGED <<diskv, logv, dent, op, stuck, rmwOnly, defv, ctlv, dlim, cntv>>

ParDone(p) ==
    LET st == p[1]
        j == job[p] IN
    /\ Up /\ j # None /\ j.kind = "par" /\ j.sent /\ j.phase = "write"
    /\ \/ /\ vol' = [vol EXCEPT ![p] = j.val]
          /\ bad' = [bad EXCEPT ![p] = FALSE]
          /\ bitRam' = [bitRam EXCEPT ![p] = TRUE]
          /\ job' = [job EXCEPT ![p] = None]
          /\ pent' = [pent EXCEPT ![p] = IF IsEmpty(pent[p]) /\ ~RmwInFlight(st)
                                         THEN None ELSE pent[p]]
          /\ UNCHANGED <<resync, failures, guard>>
       \/ /\ CanFail
          /\ \E landed \in BOOLEAN :
               /\ vol' = [vol EXCEPT ![p] = IF landed THEN j.val ELSE vol[p]]
               /\ bad' = [bad EXCEPT ![p] = IF landed THEN FALSE ELSE bad[p]]
          /\ job' = [job EXCEPT ![p] = None]
          /\ resync' = [resync EXCEPT ![st] = TRUE]
          /\ pent' = DropPar(st, job')
          /\ failures' = failures + 1
          /\ guard' = TRUE
          /\ UNCHANGED bitRam
    /\ UNCHANGED <<dur, crc, fresh, bitDur, logv, dent, op, stuck, rmwOnly, defv, ctlv, dlim,
                   writes, crashes, damages, dchanges>>

-----------------------------------------------------------------------------
(* A stripe operation computes the whole parity of a stripe: the data      *)
(* members in D from the cache, the deferred ones from the parity of their *)
(* new data, the others read and verified. A stripe to recompute reads its *)
(* deferred members too: what failed or was discarded since is not in the  *)
(* parity of new data, kept until then for a rebuild. It is the recompute  *)
(* of a stripe                                                             *)
(* to resync, the catch-up of deferred parity, and, by choice,             *)
(* reconstruct-write (some of D) or a full stripe (all, no read). Nothing  *)
(* else of the stripe is in flight meanwhile. A catch-up cannot fall back  *)
(* to read-modify-write: it is forced, as a recompute is. Its reads may    *)
(* come before the bit of the stripe is on the device, its writes not.     *)

StartOp(st, D) ==
    /\ Worker /\ op[st] = None /\ ~InFlight(st) /\ ~stuck[st]
    /\ D \subseteq {d \in DataOf(st) : dent[d] # None /\ ~dent[d].wb}
    /\ resync[st] \/ nent[st] # None \/ (D # {} /\ ~rmwOnly[st])
    /\ CanGetPar(st)
    /\ dent' = [d \in DataSlots |-> IF d \in D THEN [dent[d] EXCEPT !.wb = TRUE] ELSE dent[d]]
    /\ pent' = GetPar(st)
    /\ op' = [op EXCEPT ![st] =
                [D |-> D, pending |-> D, phase |-> "read",
                 forced |-> resync[st] \/ nent[st] # None,
                 got |-> [i \in DataIdx |->
                            IF <<st, i>> \in D THEN dent[<<st, i>>].v
                            ELSE IF i \in Deferred(st) /\ ~resync[st] THEN nent[st][i]
                            ELSE IF bitRam[<<st, i>>] THEN None ELSE Zero]]]
    /\ UNCHANGED <<diskv, logv, job, resync, stuck, rmwOnly, defv, ctlv, dctl, cntv>>

OpRead(d) ==
    LET st == d[1] IN
    /\ Worker /\ op[st] # None /\ op[st].phase = "read"
    /\ op[st].got[d[2]] = None /\ job[d] = None /\ PlaceFree
    /\ job' = [job EXCEPT ![d] = [kind |-> "sread", phase |-> "read"]]
    /\ UNCHANGED <<diskv, logv, dent, pent, op, resync, stuck, rmwOnly, defv, ctlv, dctl, cntv>>

(* A member that fails its CRC: a recompute to resync or a catch-up may    *)
(* rebuild it and write it in place at once, the operation waiting for the *)
(* write before it computes, else cannot be done, and the stripe is stuck; *)
(* one by choice falls back to read-modify-write. A read that completes    *)
(* after its operation was given up is dropped.                            *)
OpReadDone(d) ==
    LET st == d[1]
        r == ReadOf(d)
        o == op[st] IN
    /\ Up /\ job[d] # None /\ job[d].kind = "sread"
    /\ \E rebuild \in BOOLEAN :
       IF o = None
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ UNCHANGED <<dent, pent, op, stuck, rmwOnly, nent, held, resync, guard>>
       ELSE IF rebuild /\ o.forced /\ r = Bad /\ Rebuilt(d) # {}
       THEN /\ \E v \in Rebuilt(d) :
                 /\ op' = [op EXCEPT ![st].got[d[2]] = v]
                 /\ job' = [job EXCEPT ![d] = [kind |-> "repair", phase |-> "write",
                                               old |-> Zero, val |-> v]]
            /\ guard' = TRUE
            /\ UNCHANGED <<dent, pent, stuck, rmwOnly, nent, held, resync>>
       ELSE IF r = Bad
       THEN /\ job' = [job EXCEPT ![d] = None]
            /\ op' = [op EXCEPT ![st] = None]
            /\ dent' = [x \in DataSlots |-> IF x \in o.D THEN [dent[x] EXCEPT !.wb = FALSE]
                                            ELSE dent[x]]
            /\ guard' = TRUE
            /\ IF o.forced
               THEN /\ stuck' = [stuck EXCEPT ![st] = TRUE]
                    /\ resync' = [resync EXCEPT ![st] = TRUE]
                    /\ pent' = DropPar(st, job')
                    /\ nent' = [nent EXCEPT ![st] = None]
                    /\ held' = [held EXCEPT ![st] = IF nent[st] = None THEN @ ELSE None]
                    /\ UNCHANGED rmwOnly
               ELSE /\ rmwOnly' = [rmwOnly EXCEPT ![st] = TRUE]
                    /\ pent' = [p \in ParSlots |-> IF p \in ParOf(st) /\ IsEmpty(pent[p])
                                                   THEN None ELSE pent[p]]
                    /\ UNCHANGED <<stuck, nent, held, resync>>
       ELSE /\ job' = [job EXCEPT ![d] = None]
            /\ op' = [op EXCEPT ![st].got[d[2]] = r]
            /\ UNCHANGED <<dent, pent, stuck, rmwOnly, nent, held, resync, guard>>
    /\ UNCHANGED <<diskv, logv, dcap, ctlv, dlim, cntv>>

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
    /\ nent' = [nent EXCEPT ![st] = None]
    /\ held' = [held EXCEPT ![st] = IF nent[st] = None THEN @ ELSE None]
    /\ UNCHANGED <<diskv, logv, dent, job, stuck, rmwOnly, dcap, ctlv, dctl, cntv>>

OpWrite(d) ==
    LET st == d[1] IN
    /\ Worker /\ op[st] # None /\ op[st].phase = "write" /\ logKnown[st]
    /\ d \in op[st].pending /\ job[d] = None /\ PlaceFree
    /\ job' = [job EXCEPT ![d] = [kind |-> "rcw", phase |-> "write",
                                  old |-> Zero, val |-> dent[d].v]]
    /\ op' = [op EXCEPT ![st].pending = @ \ {d}]
    /\ held' = [held EXCEPT ![st] = None]
    /\ UNCHANGED <<diskv, logv, dent, pent, resync, stuck, rmwOnly, nent, dcap, ctlv, dctl, cntv>>

OpEnd(st) ==
    /\ Up /\ op[st] # None /\ op[st].phase = "write" /\ op[st].pending = {}
    /\ \A d \in DataOf(st) : job[d] = None
    /\ op' = [op EXCEPT ![st] = None]
    /\ UNCHANGED <<diskv, logv, dent, pent, job, resync, stuck, rmwOnly, defv, ctlv, dctl, cntv>>

(* A stripe to recompute whose data members all have their bit clear has  *)
(* zeros for its parity: the bits of its parity slots are cleared, as by a *)
(* discard, and nothing is written. TLCEval changes nothing but when TLC   *)
(* computes the bitmap: a simulation keeps it lazy otherwise, and a later  *)
(* condition bitRam[d] of an action reads bitRam in its body as itself,   *)
(* without end.                                                            *)
ResyncEmpty(st) ==
    /\ Worker /\ resync[st] /\ ~stuck[st] /\ op[st] = None /\ ~InFlight(st)
    /\ \A d \in DataOf(st) : ~bitRam[d]
    /\ bitRam' = TLCEval([s \in Slots |-> IF s \in ParOf(st) THEN FALSE ELSE bitRam[s]])
    /\ resync' = [resync EXCEPT ![st] = FALSE]
    /\ pent' = [p \in ParSlots |-> IF p \in ParOf(st) THEN None ELSE pent[p]]
    /\ nent' = [nent EXCEPT ![st] = None]
    /\ held' = [held EXCEPT ![st] = None]
    /\ UNCHANGED <<dur, vol, bad, crc, fresh, bitDur, logv, dent, job, op, stuck, rmwOnly, dcap, ctlv, dctl, cntv>>

(* The rebuild at a read: a read from above of a data member that fails, *)
(* which the cache does not serve, is handed to the worker; with nothing   *)
(* else of the stripe in flight or pending, it reads the other members and *)
(* the parities, and a value rebuilt that passes the CRC of the member is  *)
(* given to the read and written in place by a job of its own, with no     *)
(* parity and no bit of the log: the parity encodes that value already. A  *)
(* rebuild that fails gives the read an error, and changes nothing but the *)
(* guard, as any error.                                                    *)
Rebuild(d) ==
    LET st == d[1] IN
    /\ Worker /\ dent[d] = None /\ job[d] = None /\ bitRam[d] /\ ReadOf(d) = Bad
    /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st) /\ PlaceFree
    /\ Rebuilt(d) # {}
    /\ \E v \in Rebuilt(d) :
         job' = [job EXCEPT ![d] = [kind |-> "repair", phase |-> "write", old |-> Zero, val |-> v]]
    /\ guard' = TRUE
    /\ UNCHANGED <<diskv, logv, dent, pent, op, resync, stuck, rmwOnly, defv, ctlv, dlim, cntv>>

(* A failed write in place leaves the member as it was or rebuilt: either  *)
(* way the parity still encodes its data, so nothing is recomputed.        *)
RepairDone(d) ==
    LET j == job[d] IN
    /\ Up /\ j # None /\ j.kind = "repair"
    /\ job' = [job EXCEPT ![d] = None]
    /\ \/ /\ vol' = [vol EXCEPT ![d] = j.val]
          /\ bad' = [bad EXCEPT ![d] = FALSE]
          /\ UNCHANGED <<failures, guard>>
       \/ /\ CanFail
          /\ \E landed \in BOOLEAN :
               /\ vol' = [vol EXCEPT ![d] = IF landed THEN j.val ELSE vol[d]]
               /\ bad' = [bad EXCEPT ![d] = IF landed THEN FALSE ELSE bad[d]]
          /\ failures' = failures + 1
          /\ guard' = TRUE
    /\ UNCHANGED <<dur, crc, fresh, bitRam, bitDur, logv, dent, pent, op, resync, stuck, rmwOnly, defv, ctlv,
                   dlim, writes, crashes, damages, dchanges>>

(* A write back given up before its job, after a failed sync or write of *)
(* the log: its delta or the parity of new data may already hold it, so   *)
(* its stripe is recomputed, as after a failed write. A stripe operation  *)
(* is given up with it, the members it has not written dirty again. It  *)
(* counts as a failure, the one that stopped the worker, and comes only   *)
(* to a stripe with something to give up.                                 *)
MarkResync(st) ==
    /\ Up /\ CanFail
    /\ \/ op[st] # None
       \/ /\ ~resync[st]
          /\ \/ \E d \in DataOf(st) : dent[d] # None /\ ~dent[d].wb
             \/ \E p \in ParOf(st) : pent[p] # None /\ ~IsEmpty(pent[p])
    /\ resync' = [resync EXCEPT ![st] = TRUE]
    /\ op' = [op EXCEPT ![st] = None]
    /\ dent' = IF op[st] = None THEN dent
               ELSE [x \in DataSlots |-> IF x \in op[st].pending THEN [dent[x] EXCEPT !.wb = FALSE]
                                         ELSE dent[x]]
    /\ pent' = DropPar(st, job)
    /\ failures' = failures + 1
    /\ guard' = TRUE
    /\ UNCHANGED <<diskv, logv, job, stuck, rmwOnly, defv, ctlv, dlim,
                   writes, crashes, damages, dchanges>>

-----------------------------------------------------------------------------
(* Discard and write zeroes (D43), of whole chunks: the partial ends of a  *)
(* write zeroes are writes. A discard from above waits for the worker; one *)
(* racing with a write of its chunk may land in either order (D20).       *)
DiscardReq(d) ==
    /\ Up /\ writes < MaxWrites /\ d \notin disc
    /\ disc' = disc \cup {d}
    /\ writes' = writes + 1
    /\ UNCHANGED <<diskv, logv, cachev, defv, syncPhase, mode, crashLeft, dctl,
                   crashes, failures, damages, dchanges>>

(* The worker carries a discard out once no write back is in flight and no *)
(* stripe operation under way: it drops the entry of the chunk, its data   *)
(* not written back. A member written before has the bit of its stripe on  *)
(* the device first, as the bitmap of written chunks may reach the device  *)
(* with the clear before the stripe is recomputed; then its bit is         *)
(* cleared, and its stripe marked for its resync, which takes it as zeros: *)
(* the parity entries of the stripe drop what they hold, as no delta       *)
(* follows a discard, and a stuck stripe may be tried again. The copies of *)
(* its CRC stay until the sync that makes the clear durable: a crash       *)
(* before keeps the old data.                                              *)
Discard(d) ==
    LET st == d[1] IN
    /\ Worker /\ d \in disc
    /\ \A s \in Slots : job[s] = None
    /\ \A x \in Stripes : op[x] = None
    /\ bitRam[d] => logKnown[st]
    /\ disc' = disc \ {d}
    /\ dent' = [dent EXCEPT ![d] = None]
    /\ IF bitRam[d]
       THEN /\ bitRam' = [bitRam EXCEPT ![d] = FALSE]
            /\ resync' = [resync EXCEPT ![st] = TRUE]
            /\ stuck' = [stuck EXCEPT ![st] = FALSE]
            /\ pent' = DropPar(st, job)
            /\ held' = [held EXCEPT ![st] =
                          IF @ = None /\ ~resync[st] /\ NoPar(st) THEN DataIdx \ Cleared(st) ELSE @]
       ELSE UNCHANGED <<bitRam, resync, stuck, pent, held>>
    /\ UNCHANGED <<dur, vol, bad, crc, fresh, bitDur, logv, job, op, rmwOnly, nent, dcap, syncPhase, mode, crashLeft,
                   dctl, cntv>>

(* A discard whose write of the log failed fails, and clears nothing. *)
DiscardFails(d) ==
    /\ Worker /\ d \in disc /\ bitRam[d] /\ ~logKnown[d[1]] /\ logStale /\ logIO = <<>>
    /\ disc' = disc \ {d}
    /\ UNCHANGED <<diskv, logv, cachev, defv, syncPhase, mode, crashLeft, dctl, cntv>>

-----------------------------------------------------------------------------
(* The sync: it waits until nothing is in flight, a stripe operation may   *)
(* be under way between its reads and its writes, flushes the lower device, *)
(* writes the bitmap of written chunks, then clears the bits of the log of  *)
(* the stripes whose parity is durable and that wait for nothing: nothing *)
(* to recompute, no parity entry, no stripe operation and no dirty data    *)
(* entry, as clearing the bit of a stripe about to be written back would   *)
(* only cost a set again. A block of the log whose last write failed is    *)
(* written again.                                                          *)

(* The sync is due when it has something to do; Trace.tla starts it for  *)
(* the stripes outside its projection too.                                *)
SyncDue ==
    \/ \E s \in Slots : vol[s] # None
    \/ \E d \in DataSlots : fresh[d] # None
    \/ bitRam # bitDur \/ logStale
    \/ \E st \in Stripes : Clearable(st)

(* A flush that fails may drop a write from the cache of the device, and   *)
(* the next one then succeeds without it. Its slot fails its CRC from then *)
(* on, as one damaged does: dur keeps what was written, which is what the  *)
(* slot should hold. That until the next sync the trailing copy still      *)
(* accepts what is really there is in ChunkSlice.tla and Sync.tla.         *)
FlushDrops ==
    \E s \in Slots :
        /\ vol[s] # None /\ (IF IsData(s) THEN "data" ELSE "par") \in Dropping
        /\ dur' = [dur EXCEPT ![s] = vol[s]]
        /\ vol' = [vol EXCEPT ![s] = None]
        /\ bad' = [bad EXCEPT ![s] = TRUE]

SyncFlush ==
    /\ Worker /\ logIO = <<>>
    /\ \A s \in Slots : IF job[s] = None THEN TRUE ELSE ~Sent(s)
    /\ \/ /\ dur' = [s \in Slots |-> View(s)]
          /\ vol' = [s \in Slots |-> None]
          /\ syncPhase' = "bits"
          /\ UNCHANGED <<bad, failures, guard>>
       \/ /\ CanFail
          /\ failures' = failures + 1
          /\ guard' = TRUE
          /\ FlushDrops \/ UNCHANGED <<dur, vol, bad>>
          /\ UNCHANGED syncPhase
    /\ UNCHANGED <<crc, fresh, bitRam, bitDur, logv, cachev, defv, mode, crashLeft, disc, dlim,
                   writes, crashes, damages, dchanges>>

SyncStart == SyncDue /\ SyncFlush

(* A bitmap that fails to write may have reached the device or not; the   *)
(* sync stops, and the next one writes it again.                          *)
SyncBits ==
    /\ Up /\ syncPhase = "bits"
    /\ \/ /\ bitDur' = bitRam
          /\ syncPhase' = "clear"
          /\ UNCHANGED <<failures, guard>>
       \/ /\ CanFail
          /\ bitDur' \in {bitDur, bitRam}
          /\ syncPhase' = "idle"
          /\ failures' = failures + 1
          /\ guard' = TRUE
    /\ UNCHANGED <<dur, vol, bad, crc, fresh, bitRam, logv, cachev, defv, mode, crashLeft, disc, dlim,
                   writes, crashes, damages, dchanges>>

(* The log is written if a bit was cleared or its last write failed;       *)
(* Trace.tla also writes it for the stripes outside its projection.       *)
Clearing == {st \in Stripes : Clearable(st)}

(* A sync that ends has written the trailing copies of the metadata after  *)
(* its flush, of the slots written back since the last one: both copies of *)
(* the CRC of such a slot then hold its durable data. Those of the others  *)
(* stay as they are, also where they differ after a crash or a failed      *)
(* write: what makes them one, the settle, is not here but in Copies.tla,  *)
(* so crc may hold a value longer than the driver does, never shorter.     *)
(* Those of a slot whose bit is clear match no data (D26): zeros, as the   *)
(* format leaves them, or the tombstone of a member discarded while the    *)
(* parity of its stripe on the device may still encode its data (D44).     *)
(* Zeros once the parity recomputed is durable, or if the stripe has no    *)
(* data left to rebuild; a tombstone may also stay, and then at worst a    *)
(* later rebuild fails. Each slot apart: a crash between the writes of the *)
(* metadata of a sync, or a block that fails to write, leaves some of them *)
(* zeroed and others not.                                                  *)
Recomputed(st) == ~resync[st] /\ op[st] = None /\ NoPar(st)
Zeroable(st) == Recomputed(st) \/ Cleared(st) = DataIdx
Zeroing == {d \in DataSlots : ~bitRam[d] /\ crc[d] # {} /\ Zeroable(d[1])}
Synced(clean) ==
    [d \in DataSlots |-> IF bitRam[d] THEN IF fresh[d] # None THEN {dur[d]} ELSE crc[d]
                         ELSE IF crc[d] = {} \/ d \in clean THEN {}
                         ELSE {Tomb}]

SyncClearAs(write) ==
    LET C == Clearing IN
    /\ Up /\ syncPhase = "clear"
    /\ IF ~write
       THEN /\ C = {} /\ ~logStale
            /\ syncPhase' = "idle"
            /\ \E clean \in SUBSET Zeroing : crc' = Synced(clean)
            /\ fresh' = [d \in DataSlots |-> None]
            /\ UNCHANGED logv
       ELSE /\ logRam' = [st \in Stripes |-> IF st \in C THEN FALSE ELSE logRam[st]]
            /\ logKnown' = [st \in Stripes |-> IF st \in C THEN FALSE ELSE logKnown[st]]
            /\ logIO' = Append(logIO, logRam')
            /\ logStale' = FALSE
            /\ syncPhase' = "log"
            /\ UNCHANGED <<logDur, crc, fresh>>
    /\ UNCHANGED <<dur, vol, bad, bitRam, bitDur, cachev, defv, mode, crashLeft, disc, dctl, cntv>>

SyncClear == SyncClearAs(Clearing # {} \/ logStale)

SyncLog ==
    /\ Up /\ syncPhase = "log" /\ logIO = <<>>
    /\ syncPhase' = "idle"
    /\ \E clean \in SUBSET Zeroing : crc' = Synced(clean)
    /\ fresh' = [d \in DataSlots |-> None]
    /\ UNCHANGED <<dur, vol, bad, bitRam, bitDur, logv, cachev, defv, mode, crashLeft, disc, dctl, cntv>>

-----------------------------------------------------------------------------
(* Nothing left to do: every entry written back, every parity durable and *)
(* caught up, every bit of the log clear but those of stuck stripes.     *)
Quiet ==
    /\ Up /\ syncPhase = "idle" /\ logIO = <<>> /\ ~logStale /\ disc = {}
    /\ \A s \in Slots : job[s] = None /\ vol[s] = None
    /\ \A d \in DataSlots : dent[d] = None
    /\ \A p \in ParSlots : pent[p] = None
    /\ \A st \in Stripes : nent[st] = None
    /\ bitRam = bitDur
    /\ \A st \in Stripes :
         /\ op[st] = None
         /\ resync[st] => stuck[st]
         /\ ~stuck[st] => ~logRam[st] /\ ~logDur[st]

Done == Quiet /\ UNCHANGED vars

Env ==
    \/ \E d \in DataSlots, v \in Values : Write(d, v)
    \/ \E d \in DataSlots : DiscardReq(d)
    \/ \E s \in Slots : Damage(s) \/ Destage(s)
    \/ \E n \in 0..DeferMax : SetD(n)
    \/ Crash

Sys ==
    \/ CrashSlot \/ Recover
    \/ \E st \in Stripes : SetLog(st)
    \/ \E i \in 1..Len(logIO) : LogDone(i)
    \/ \E d \in DataSlots : StartRMW(d) \/ RmwRead(d) \/ DataDone(d) \/ StartPlain(d)
                           \/ OpRead(d) \/ OpReadDone(d) \/ OpWrite(d)
                           \/ StartDefer(d) \/ DeferRead(d)
                           \/ Rebuild(d) \/ RepairDone(d)
                           \/ Discard(d) \/ DiscardFails(d)
    \/ \E p \in ParSlots : StartParity(p) \/ ParSend(p) \/ ParRead(p) \/ ParDone(p)
    \/ \E st \in Stripes : (\E D \in SUBSET DataOf(st) : StartOp(st, D))
                           \/ OpCompute(st) \/ OpEnd(st) \/ ResyncEmpty(st) \/ MarkResync(st)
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
         /\ WF_vars(OpWrite(d)) /\ WF_vars(DeferRead(d)) /\ WF_vars(RepairDone(d))
         /\ WF_vars(Discard(d))
    /\ \A p \in ParSlots :
         /\ WF_vars(StartParity(p)) /\ WF_vars(ParSend(p))
         /\ WF_vars(ParRead(p)) /\ WF_vars(ParDone(p))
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
AtRest(st) == ~resync[st] /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st) /\ nent[st] = None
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

(* Deferred parity. No stripe holds more deferred members than the D in   *)
(* force when the last of them was deferred: none at all after an error.  *)
DeferWithinD == \A st \in Stripes : Cardinality(Deferred(st)) <= dcap[st]

(* Strict protection of the old data: in a stripe with nothing but deferred *)
(* writes pending, every data member that differs from what its parity     *)
(* encodes is deferred, at most D of M, so the others keep M - D.          *)
OnlyDeferred(st) ==
    /\ ~resync[st] /\ op[st] = None /\ NoPar(st)
    /\ NoJobBut(st, "defer")
DeferTracked ==
    Up => \A st \in Stripes : OnlyDeferred(st) =>
        LET data == DataView(st, bitRam, [s \in Slots |-> View(s)]) IN
        \A p \in ParOf(st) :
            LET par == ParView(p, bitRam, [s \in Slots |-> View(s)]) IN
            par # Garbage /\ {i \in DataIdx : par[i] # data[i]} \subseteq Deferred(st)

(* Protection of the new data: the parity of the new data holds what was *)
(* written to each deferred member, even if the device has lost it since. *)
Written(d) == IF job[d] # None /\ job[d].kind = "defer" /\ job[d].phase = "write"
              THEN job[d].val ELSE View(d)
NewMatches ==
    Up => \A st \in Stripes : nent[st] # None /\ ~resync[st] =>
        \A i \in Deferred(st) : nent[st][i] = Written(<<st, i>>)

(* The rebuild. The data of a member: what the device holds, damaged or  *)
(* not, zeros while its bit is clear.                                    *)
Want(d) == IF bitRam[d] THEN View(d) ELSE Zero

(* The copies of the CRC of a member accept its data, but while a write to *)
(* it is in flight; a member whose bit is clear reads as zeros unchecked.  *)
CrcCovers == Up => \A d \in DataSlots : job[d] = None /\ bitRam[d] => View(d) \in crc[d]

(* A data member written back since the last sync holds that value.      *)
FreshRight == Up => \A d \in DataSlots : fresh[d] # None => fresh[d] = View(d)

(* A value rebuilt at a read, which it writes in place, is the data of   *)
(* the member.                                                             *)
RebuildRight ==
    Up => \A d \in DataSlots : job[d] # None /\ job[d].kind = "repair" => job[d].val = View(d)

(* A stripe operation computes parity from the data of each member it did *)
(* not take from the cache, read, rebuilt, or from the parity of new data. *)
OpDataRight ==
    Up => \A st \in Stripes : op[st] # None =>
        \A i \in DataIdx : LET g == op[st].got[i] IN
            g = None \/ <<st, i>> \in op[st].D \/ g = Want(<<st, i>>)

(* Strict protection: a lost data member of a stripe with nothing pending  *)
(* but deferred writes is rebuilt, as long as its erasures, the lost       *)
(* parities and the deferred members are at most M; a deferred member     *)
(* always, from the parity of new data.                                    *)
WithinProtection(d) ==
    LET st == d[1] IN
    d[2] \in Deferred(st)
    \/ Cardinality(LostData(st) \cup Deferred(st)) + Cardinality(ParOf(st) \ GoodPar(st)) <= M
StrictRebuild ==
    Up => \A d \in DataSlots :
        LET st == d[1] IN
        (/\ bitRam[d] /\ ReadOf(d) = Bad /\ ~resync[st]
         /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
         /\ WithinProtection(d)) => View(d) \in Rebuilt(d)

(* The rebuild with a discarded member: in a stripe that met nothing but   *)
(* discards since it was at rest, or had only deferred writes pending, a   *)
(* lost data member whose copies of the CRC agree is rebuilt, also after a *)
(* sync or a crash, as long as the parities suffice for what is lost of    *)
(* what they encode: the erasures, the deferred members and those          *)
(* discarded since with their data below damaged. Not where a crash undid  *)
(* a discard after the resync that took it as zeros: the parity has its    *)
(* data no more. The protocol has the resync wait for a sync (D61, point   *)
(* 8), which the driver does not do yet, nor this model.                   *)
DiscardRebuild ==
    Up => \A d \in DataSlots :
        LET st == d[1]
            U == LostData(st) \cup Deferred(st)
            C == Cleared(st) \ U
            Lost == {j \in C : j \in held[st] /\ ReadOf(<<st, j>>) = Bad}
            good == Cardinality(GoodPar(st)) IN
        (/\ bitRam[d] /\ ReadOf(d) = Bad /\ crc[d] = {View(d)}
         /\ resync[st] /\ held[st] # None /\ (\A j \in DataIdx : bitRam[<<st, j>>] => j \in held[st])
         /\ op[st] = None /\ ~InFlight(st) /\ NoPar(st)
         /\ d[2] \in Deferred(st) \/ Cardinality(U \cup Lost) <= good)
        => View(d) \in Rebuilt(d)

(* The worker trusts a bit of the log only once it is on the device. *)
LogKnownDurable == Up => \A st \in Stripes : logKnown[st] => logDur[st]

(* With no write of the log in flight and none failed since, the device    *)
(* holds the log of RAM, so a sync that clears nothing need not write it.  *)
LogFresh == Up /\ logIO = <<>> /\ ~logStale => logDur = logRam

(* Every write back ends, and the device settles once the environment *)
(* stops: no deadlock, no write back left behind, no bit left set.     *)
WritebackEnds ==
    \A d \in DataSlots : (dent[d] # None /\ dent[d].wb) ~> (dent[d] = None \/ ~dent[d].wb)
Settles == <>[]Quiet

Symmetry == Permutations(Values)
=============================================================================
