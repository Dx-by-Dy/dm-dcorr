# K11. The scrub

To come. After it, a step of its own: every configuration checked whole.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K11 [full] the scrub through `dmsetup message`: CRCs and parity, rebuilds, metadata copies, the bitmap rebuilt from the
  CRCs, lost writes found by the parity. In parts: K11a the decision and the model of the scrub; K11b the pass over the
  device, CRCs and parity checked, rebuilds, counters; (the model of the copies of the metadata: moved into K10h); the model of the scrub on the frame of D48; K11c
  metadata lost in one or both copies, blocks of the bitmap invalid in both; K11d lost writes, seen only by the parity.
  To discuss before K11a: what checks a value rebuilt whose CRCs are lost (at m = 1 there is no parity to spare). Item 3 of the TODO item "A rebuild fails in places where the information it can trust is enough" (2026-12-11) belongs here.
- A step of its own after K11 and before T6: M2d whole and every configuration by TLC (the model of the superblock and the resume moved into K10h on 2026-12-13, D48).

Added on 2026-12-20: in "Parity Lost and Parity Regained" (FAST 2008, so far known to us by its abstract) the scrub is the main way a damaged block gets into the
parity and the good copy is lost. To be held against the scrub before its model: it never recomputes a parity from a member whose CRC it
does not trust, finding 36 being of the same kind.

Added on 2026-12-21, the paper read whole (RESEARCH.md, "Parity Lost and Parity Regained, read whole"): their remedy without versions
is to check a member on the same path for the scrub, the parity and the rebuild as for a read from above, which D51 does for the parity
and the rebuild; the scrub must too. In their numbers the scrub raises the chance of loss about three times where it does not.
