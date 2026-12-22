----------------------------- MODULE SliceImage -----------------------------
(***************************************************************************)
(* Finding 76 is a limit of what the device holds, not of a rule of the    *)
(* resume. The slice of one chunk, ChunkSlice, with one image of the       *)
(* device after a crash, Image, and two invariants that each give a path   *)
(* to it: the checker breaking them is the result.                         *)
(*                                                                         *)
(* NotMustFail: two writes of one write back lost, the flush from above    *)
(* acknowledged, then a crash, and neither the data nor the parity holds   *)
(* a value the contract allows: a read must fail.                          *)
(* NotMustRead: the same image with no fault, a write back cut by a crash, *)
(* and the data allowed: Available wants the read to give it.              *)
(*                                                                         *)
(* A resume decides by what it reads, and both read the same, so no rule   *)
(* of a resume serves both: telling them apart needs what the device does  *)
(* not hold, a version of the copies (the user's choice of 2026-12-21: a   *)
(* limit until versions in the format are decided, with the read back).    *)
(***************************************************************************)
EXTENDS ChunkSlice

CONSTANTS
    Old,        \* the value the data of X holds in the image
    New,        \* the value one copy of its CRC accepts instead
    Fresh,      \* that copy: "L", the leading one, or "T", the trailing one
    Par,        \* the value of X the parity encodes
    WGen        \* the generation of both copies of the block of the bitmap of written chunks

Image ==
    [data |-> Old,
     L |-> IF Fresh = "L" THEN New ELSE Old,
     T |-> IF Fresh = "T" THEN New ELSE Old,
     par |-> Par,
     G1 |-> Block(1, TRUE), G2 |-> Block(1, TRUE)]
(* The copies of the bitmap of written chunks in the group of WGen; the     *)
(* other group as it may be.                                                *)
ImageW == [x \in Group(WGen) |-> Block(WGen, TRUE)]

(* After a crash, before the resume: what the device holds is all there is. *)
There == /\ ~Up /\ vol = NoVol
         /\ \A x \in DOMAIN Image : dev[x] = Image[x]
         /\ \A x \in DOMAIN ImageW : dev[x] = ImageW[x]

MustFail == There /\ dev["data"] \notin hist.can /\ dev["par"] \notin hist.can
MustRead == There /\ Sound /\ dev["data"] \in hist.can

NotMustFail == ~MustFail
NotMustRead == ~MustRead
=============================================================================
