# The night of the kinds: questions and doubts

From the night of 2026-12-23, over [the findings by kind](K10i-findings-by-kind.md) and [the sources](K10i-lower-bounds.md). Nothing here is decided, and
nothing was run.

## To decide

1. **The word "publication".** The plan uses it for any claim made once it is a fact; the glossary for one thing, the block of the bitmap of written
   chunks written into the other group. Both now stand in one table. Proposed: the form is called *claim*, and Publication stays what it is.
2. **A fourth kind, progress**: "every step begun ends, and what it rests on is there till then". Four findings (2, 3, 4, 11) fit nowhere else. Is it
   taken, and does the matrix get an outcome for it, or is it left to the item "Whether the protection comes back"?
3. **"The cache of the drive" as a thing shared**, a fifth beside the block, the flush, the stripe and the field in RAM: the table before a restart of the
   host and the next one share it (94, 97, 102, 109).
4. **A column "witness" for a choice**, with what one fault does to it: in 8 of the 13 choices the witness was at fault.
5. **Finding 81 says a little more than its pair proves.** The second history needs a resume that writes the block of the bitmap and the zeroed entries in
   one batch. For what a resume may *take* the proof is whole; that no other *order* of a resume helps is not shown. Is the text of 81, and of D54, to be
   made narrower? D57 took another way, so nothing in the protocol hangs on it.
6. **96, its half with a first write back.** For the half with a discard there is a pair of histories, so the second flush of `strict` is the least. For the
   other half none was found: the data and the pair of CRCs are durable by the first flush, and their generation is above the table. A resume that takes such a
   chunk as written, instead of giving zeros, might close it with no flush. **A doubt that weighs**: this is near to the rule 80 refuted, and a block
   written for a neighbour while the entries of a discarded chunk wait to be zeroed may carry its old CRC under a new generation. Worth a run, not a
   change.

## For the matrix

1. No configuration of `Table.tla` loses a write (`MaxLosses = 0` in all eight), and a lost write beside a tombstone is in no model.
2. Whether three crashes are enough can be tested, not only believed: gather the states right after each crash (the image, the history, the faults left), with the
   generations renumbered by their order; if the third crash brings none that the first two had not, more crashes bring none either.
3. Whether one neighbour stands for any number depends on `Neighbor`, `NeighborEntries` and `NeighborSync` of the slice being free to act whenever a real
   neighbour can. Today they act only beside an idle worker and an empty cache of the drive.

## Seen in other files, not touched

1. `docs/en/RESEARCH.md` says of Zheng et al. that the text did not extract. With `pdftotext` it does (FAST 2013, all 14 pages), so it can be read now.
2. There too, "f Byzantine ones 3f + 1" and "the bounds themselves not read": the bounds are read now, and the first is about replicas that fail apart and a
   network with no bound on delays, so it says little of copies on one drive.
3. `model/cfg/slice/SliceLieOpenThree.cfg`: the third line of its comment is the end of the comment of `SliceLieOpen.cfg`, left behind.
4. `plan/README.md`, "Now", is behind D61: it has findings to 105, and 83, 92 and 93 as open.
5. `tools/check-docs.py` gives 49 problems on this tree, most of them mutations that `docs/en/PROTOCOL.md` names and D61 renamed or dropped; none in `plan/`.

## Decided on the way

1. The three rows "the protocol and the driver alike" are sorted apart and not counted.
2. An open finding is sorted by the fix its text names; 77 and 89 name none, so they are marked not sure.
3. The meaning of *shared* was widened once, at 96, and the column gone through again; no row changed.
4. The task said no commit; the user allowed one in `night-kinds` when starting the session. Only the three files of the night are in it. They link to the plan of
   the matrix and to D61, which are not committed yet, so on this branch alone those links lead nowhere till that work comes in.
5. Two papers came through a page fetcher that could not decode or reach them, and were then taken with `curl`. The pages asked for were those of the papers only.
