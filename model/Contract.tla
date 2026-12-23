------------------------------ MODULE Contract ------------------------------
(***************************************************************************)
(* The contract monitor, decision D48 of docs/en/DECISIONS.md: what the    *)
(* layer above was promised for one sector, kept as a history beside a     *)
(* model of the driver. It is the specification every such model is        *)
(* checked against: no read from above succeeds with a value the history   *)
(* does not allow (NoSilent). From the second outside review of 2026-12-13. *)
(*                                                                         *)
(* This module is only the history and its steps. A model has an instance  *)
(* of it, keeps the history of one sector, chosen at the start and never   *)
(* looked at by the steps of the driver, and takes the step of the history *)
(* with each step of its own that the layer above can see.                 *)
(*                                                                         *)
(* A read takes its value whatever the history says: a condition on the    *)
(* value would hide the wrong read instead of finding it. A read that      *)
(* fails is no step of the history: NoSilent says nothing of it.           *)
(***************************************************************************)
EXTENDS Naturals

CONSTANT None

(* can: the values the sector may have after a loss of power now.          *)
(* last: the last value written from above since the resume, or None, when *)
(* after a crash the sector may still have any value of can.               *)
(* powered: last is None with no power lost since can was settled, so the  *)
(* first read settles last, not can.                                       *)
(* lost: the value before a write the device lost, which a read may give   *)
(* until a flush from above is acknowledged or a sync ends; or None.       *)
(* open: last came from the cache of a drive that lost its write, found by  *)
(* a driver that lost its RAM: till the sector is read or written, whatever *)
(* flushes come between, it may be the value below as well, lost, as nobody *)
(* was told which (94, the choice of 2026-12-22).                           *)
(* flush: the flush or FUA write from above not completed yet, with the    *)
(* value it covers, the last one as it was submitted, or None if it covers *)
(* none, and the values written since; or None.                            *)
(* wrong: a read from above succeeded with a value not allowed.            *)
NewHistory(v) ==
    [can |-> {v}, last |-> None, powered |-> FALSE, lost |-> None, open |-> FALSE, flush |-> None, wrong |-> FALSE]

NoSilentIn(h) == ~h.wrong

(* A write or a discard from above changed the sector to v. *)
Stored(h, v) ==
    [h EXCEPT !.can = @ \cup {v}, !.last = v, !.powered = FALSE, !.lost = None, !.open = FALSE,
              !.flush = IF @ = None THEN None ELSE [@ EXCEPT !.later = @ \cup {v}]]

(* A flush from above covers the value the sector has as it is submitted; *)
(* a FUA write the value it writes, and nothing of another sector; none if *)
(* it is open which value that is.                                         *)
Flushing(h, v) == [h EXCEPT !.flush = [covers |-> v, later |-> {}]]
FlushSubmitted(h) == Flushing(h, IF h.open THEN None ELSE h.last)
FuaSubmitted(h, v) == Flushing(Stored(h, v), v)
FuaElsewhere(h) == Flushing(h, None)

(* The flush completes. Acknowledged, what it covers can no longer be      *)
(* lost, also by a write the device lost before: the old value is wrong    *)
(* from here on, before any crash too (the choice of 2026-12-16).          *)
Completed(h, ok) ==
    IF h.flush = None THEN h
    ELSE IF ~ok \/ h.flush.covers = None THEN [h EXCEPT !.flush = None]
    ELSE [h EXCEPT !.can = {h.flush.covers} \cup h.flush.later, !.flush = None, !.lost = None, !.open = FALSE]

PowerLost(h) == [h EXCEPT !.last = None, !.powered = FALSE, !.lost = None, !.open = FALSE, !.flush = None]

(* What the driver held in RAM is gone, by a restart of the host or with    *)
(* its table, and the device kept its power: a read gives v, what the      *)
(* device holds now, its cache included, or None if it fails. Nothing has  *)
(* become durable by it, so can stays: a loss of power later may still     *)
(* give any value of it, as of a bare drive (the choice of 2026-12-17).    *)
(* A sector a loss of power before left open is still so. b: what a read   *)
(* gives once the drive lets a write it lost go from its cache, or None.    *)
RamLost(h, v, b) ==
    LET open == h.last # None /\ v # None /\ b \notin {None, v} IN
    [h EXCEPT !.last = IF @ = None THEN None ELSE v, !.powered = @ \/ (h.last # None /\ v = None),
              !.lost = IF open THEN b ELSE None, !.open = open, !.flush = None]

(* The device lost a write of the sector, which holds before still. *)
WriteLost(h, before) == [h EXCEPT !.lost = before]
SyncEnded(h) == IF h.open THEN h ELSE [h EXCEPT !.lost = None]

Allowed(h) == IF h.last = None THEN h.can ELSE {v \in h.can : v = h.last \/ v = h.lost}

(* A read from above succeeded with v. The first one after a crash settles *)
(* which of the values the sector has, also for the crashes to come; with  *)
(* no power lost, only for the reads to come. One open settles the same.    *)
Returned(h, v) ==
    [h EXCEPT !.wrong = @ \/ v \notin Allowed(h), !.can = IF h.last = None /\ ~h.powered THEN {v} ELSE @,
              !.last = IF h.powered \/ h.open THEN v ELSE @, !.powered = FALSE,
              !.lost = IF h.open THEN None ELSE @, !.open = FALSE]
=============================================================================
