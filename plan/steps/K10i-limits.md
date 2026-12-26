# K10i, the limits taken anew

To come, after the commit of D68. The user, 2026-12-26: every limit is to be looked at again, as one accepted a week ago, or on the order of D61, may be out of date.

They were taken one at a time since 2026-12-16, each for a reason of its day: no versions in the format (until [D59](../../docs/en/DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks)), one level for every user (until [D60](../../docs/en/DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees)), the CRC before not kept (until [D61](../../docs/en/DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it)), a flush for each pair (until [D68](../../docs/en/DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush)). Some of these reasons are gone, and one limit has got wider meanwhile (15).

## When

- *A first look with part 1 of [the gaps](K10i-model-gaps.md)*, 164 and the rest of 91: it may change the order of the writes, and the limits of group A are of the same kind.
- *Decided before the format*, as what only a field of the format closes has to be known before it is fixed; and before [the matrix](K10i-fault-matrix.md), where each cell that breaks is then either a limit of this list or a finding.

## Of each limit

1. *Does it still stand?* A configuration that breaks by it, on the text of that day; where there is none, one is made. What no longer breaks is no limit and goes from the documents.
2. *Why was it taken*, and does that reason still stand.
3. *What closes it now*, and what that costs, at which level: a rule alone, a read, a wait, a write at a resume only, a field of the format. What costs only at a resume or in a rare case is on at every level (D60, point 3).
4. *What the user sees of it*: an error, or nothing; and whether a reader can see it at all.
5. *The answer*: closed; closed at `strict` alone; or a limit again, with the day and the reason of now, in the same words in [D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands), D60 and [REQUIREMENTS](../../docs/en/REQUIREMENTS.md#what-the-driver-does-not-protect-from).

What comes of it is one table in D49, in place of the list that has grown by the day.

## The list to begin with

By reading the documents on 2026-12-26, and read the same morning by the other session against its list of judged breaks, which added 25 and put 1, 2, 4, 11, 15 and 21 right; nothing was run for it. Of the 25 known-fault configurations 23 break as they should on the texts of that day, the two of the copies wait in the queue. "The grid" is that of the pairs of faults in D49, whose configurations are not in the tree.

**A. One fault and crashes, against point 1 of D49**

| | Limit | Taken | Since then | Asked by |
| --- | --- | --- | --- | --- |
| 1 | A crash, and a block of the metadata lost for good in its other copy: the chunks in flight fail their reads | 2026-12-16, D49: "until K10i weighs them again", which was not done | Looks gone, by reading: a torn block is judged by its sectors since D59, so with the other copy lost for good the copy in flight has for each chunk its old entry or its new one; since D61 both accept the old data, and the data goes only once the pair is durable | None: `CopiesBatchUnread` asks `Kept`, which looks to the copies once they read again. One that asks it over the copies that read alone would tell |
| 2 | Damage in a stripe written at a crash is not always rebuilt | 2026-12-11, D42, point 4; 2026-12-16, D49, the same words | D61, and points 6, 9 and 10 of D68: both CRCs of a parity in force, every other chunk of the stripe tried as an unknown (144). It stood on 2026-12-24 with two parities in both orders | None in the tree; two small ones in `variants-91/bu/A7`: `NDamage`, a chunk damaged in the stripe a crash has cut (2,755 states that day), and `NWide`, two members under way at the crash and a third one lost (20,927) |
| 3 | What is left of 91, and 164: findings, open | | Part 1 of the gaps | `KnownAckedLostData`, `KnownLostBeside`, `KnownLostBesideDiscard`, `KnownSyncDeferLost` |

**B. Wrong data, or a protection lost, with nothing told: two faults, or a flush that lies**

| | Limit | Taken | Since then | Asked by |
| --- | --- | --- | --- | --- |
| 4 | 76 with a restart of the host: neither copy of a pair on the medium, by three roads | 2026-12-21, for want of versions; what D59 left of it, 2026-12-24 to 26, D49 | A thought, not weighed: a table settles every chunk with both CRCs in force before its first ack. It would close the three roads, and 25, as the settle writes the data and the pair with FUA. A table cannot tell a restart of the host from a crash, so the first ack after every crash would wait for it. By the contract of the models alone, see 21 | `KnownTwoLostRestart`; the two other roads in the grid alone |
| 5 | One copy of a pair lost, the repair of the data gone astray over the other | 2026-12-25, D49 | | The grid |
| 6 | 89, both writes of one change of a block of the log lost: a stripe without its protection | 2026-12-21, D49 and D55, as 76 for want of versions | The entries have a generation that is published elsewhere too (D59); that of the log stands in its own copies alone | The grid |
| 7 | 96, the last flush of a sync lies | 2026-12-22, D60: below `strict`, for the price of a flush in nearly every sync | With D68 the rest of the ack takes half the time, so the share of that flush is another | `KnownLieSilentNew`, `KnownLieSilentOld`, `KnownLieAckedOld`, `KnownSyncLieSilent` |
| 8 | 134, the same beside a second fault | 2026-12-24, D49, below `strict` | Goes with 7 | The grid |
| 9 | 172, the flush of a resume lies, then the publication before it is lost | 2026-12-25, below `strict` | The way seen that day, the first sync after a resume publishes once more, costs at a resume only: by D60 it would be on at every level | The grid |
| 10 | 96 at `strict`, by two lies in a row over one publication | 2026-12-25; a flush sent twice was turned down on 2026-12-22 | A third flush closes it, and nothing less can: [shown, and tried in copies](K10i-lower-bounds.md#how-many-flushes-stand-how-many-lies-ours-2026-12-26). One wait more at a sync that publishes, about a sixth of the ack of one rewrite at `strict` | `KnownSyncSplitLieTwice` |
| 11 | The cache lost with one place of a publication on the medium, which then does not read, or is overwritten by a write gone astray | 2026-12-24, D63; closed at `strict` (168) | To read back three places in place of one closes both kinds (reasoned); one read was 1% of an ack on 2026-12-23 | The grid, 14 pairs, 6 of them of the second kind |
| 12 | In the bitmap of written chunks: a place unread, and a write astray before the cancel | 2026-12-25, D57 | The cancel to the whole group, in the list of part 1, closes it | The grid |
| 13 | 140, a table read only after a crash, the one place of the newest publication then unread | 2026-12-24 | Such a table writes nothing, so it has no rule; whether it can at least tell | `KnownReadOnlyUnread` |
| 25 | The flush of a resume lies over the data of a write back that a restart of the host left in the cache of the drive; then the cache is lost, the next flush lies, or a flush or a FUA is refused, with nothing to publish: the old data after an ack. 172 for the data in place of the publication | 2026-12-25, in the table of D49 alone; at every level, `strict` too | By the contract of the models alone: by a reader all four are whole ([the runs](K10i-open-findings.md)). The thought of 4 closes it | The grid |

**C. An error in place of the data**

| | Limit | Taken | Since then | Asked by |
| --- | --- | --- | --- | --- |
| 14 | 115, the cache lost before the first flush of a sync | 2026-12-23, D63, point 2: below `strict`, for the price of reading back all that was written | That price is not measured by itself in the order of D68 (`price10.c` would, when the user says so) | `KnownCacheLost`, `KnownSyncCacheLost` |
| 15 | 114, the flush over a pair lies | 2026-12-23, below `strict`, on drives with no FUA | **Wider since D68**: on every drive, as all the pairs have one flush | `KnownFuaLiePair`, `KnownBatchLie`, `KnownCopiesLieLead` |
| 16 | The first flush of a sync lies: a read fails, or a parity is behind its data (98) | 2026-12-17 and 22, D49 | Point 8 of D68 | `KnownLieData`, `KnownLieParity`, `KnownSyncLieData` |
| 17 | Kept entries let go after three refused flushes in a row | 2026-12-21, D56 | D65 hands entries over to the next table, point 7 of D37 gives a stripe up only for cause; goes with memory that ends, part 3 of the gaps | `KnownLetGo` |
| 18 | A suspend whose sync is refused, then a removal: bits, pin marks and kept entries go with the table | 2026-12-17 to 21, D27, D52, D56 | D65 for a reload; a removal has no next table | None, the models count it as lost |
| 19 | A first write the drive lost, and a crash before the ack: an error where old or new is promised | 2026-12-24, FR10 (143) | | None named for it |
| 20 | At `strict` with deferred parity one flush stands alone over it | 2026-12-24, D68 | D60 has no deferred parity there: a limit nobody can reach, or a setting to be refused | None |
| 26 | 121 below `strict`: the first flush of a sync lies over the pair of a first write back in a stripe a crash has marked, and chunks at rest of the same block of entries, which nobody wrote, read no more | 2026-12-25, `KnownCopiesLieFirst` | Costs more than 15 or 16, as it takes what was at rest. A way, reasoned: that pair with FUA, or under a flush of its own as at rest since D68, which costs only in stripes marked | `KnownCopiesLieFirst` |

**D. What the limits rest on**

| | What | Taken | Since then |
| --- | --- | --- | --- |
| 21 | The contract: a value is promised once a table is up after a restart of the host (`RamLost`) | 2026-12-17, the user's choice | What a reader can see (`Unseen`), 2026-12-25: 4, in all its three roads, and 25 are there by the first alone; 5 and 7 to 11 a reader sees too; 12 was not asked so. Which of the two the driver promises |
| 22 | Two histories that leave one image of the device, so that no rule of a resume serves both (`KnownSameImage*`, four) | 2026-12-21, `model/SliceImage.tla` | A digest of the stripe in the entry of its parity, or a third CRC, would tell some of them apart |
| 23 | A read back does not reach the medium | 2026-12-21, D54, measured | Stands; D63 has found since what a read back is good for |
| 24 | What REQUIREMENTS says the driver does not protect from, and its rows of failures that end in "Nothing" or "Lost" | By 2026-12-22 | They are of the driver, which is at D44, and not of the models |

Not limits, but not to fall between two lists: 171, and 170 in the slice, whose rules wait for part 1 of the gaps; what that part leaves out comes here. And a choice of the format makes a limit or not: where a block of the bitmap of written chunks tells its place among the six and not only which block it is, one write gone astray takes two places of its group, and a second fault the last, zeros for a first write acknowledged (2,192,394 states).

The limits of the decisions before D49 (D18, D26 and D43 among them) are to be gone through by the same questions: search for `limit` in DECISIONS, TODO and REQUIREMENTS.

## Where to begin

By reading alone, so to be shown first: 1 and 2, as they are of one fault and nobody has weighed them since, 1 perhaps gone; 9, as its way costs at a resume only, and the thought of 4, which closes 25 too; 7, 11 and 14, as they were taken for a price that has changed; 15, as it got wider; and 26, as it takes chunks nobody wrote.
