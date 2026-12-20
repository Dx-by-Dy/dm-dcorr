# The outside reviews

Answers 1 and 3; the others are with the steps they changed, K10f and K10h.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- Review answer 1 (silent wrong data, ~/dm-dcorr-review/1-silent-wrong-data/answers/review.md, + ReviewReplay.tla,
  sector_replay.py, invariants.md), read with the code on 2026-12-13, nothing changed yet, discussed with the user:
  #1 REAL: cache_sync completes the flushes from above after flush + first bitmap copy + flush, BEFORE the trailing
  metadata (sync.c); lost data write (success, not on the medium) + crash in that window -> L=CRC(B), T=CRC(A), data A,
  log bit set -> the resync accepts A by T (cache_member_mismatches: either copy) and recomputes parity from A; B
  gone, though the parity on the device held B. Threat model "once the flush after a write back has passed, both
  copies hold the new CRC" is false as written. Variant: the first copy of the log clear goes in the same batch as
  the trailing copies, unordered -> after a crash T may stay stale with no resync; harmful only if the old version
  reappears before a read settles it (third fault).
  #3 REAL, same window: D >= 1, lost leading-metadata FUA write, crash before T -> both copies CRC(A), data B, old
  parity -> resync rebuilds A, marked rule lead && trail accepts -> the driver overwrites flushed B with A.
  #2 REAL: bitmap_blocks_choose takes a single valid copy as is; crash between the two bitmap copies + the newer
  unreadable at load -> bit 0 -> zeros for flushed data; reverse after a discard -> old data. Bitmap analog of the
  known D10 limit, not listed as known.
  #5 REAL mechanism: same for the log copies (older copy -> stripe not marked -> relaxed rebuild rule lead || trail
  -> exact old/new mix accepted by L). Doubt 1 CONFIRMED in code: cache_resync_logged returns on a table that may not
  write ("marks nothing"), so a read-only table after a crash has dirty stripes unmarked without any log read error.
  #4 REAL but weak: cache_zero_cleared leaves entries of chunks whose bit was already clear ("match no data
  already"), false after a crash before SyncBits or a failed write that landed; harmful only with both bitmap copies
  lost later (D18).
  Doubt 2: bitmap_blocks_choose sets trail_first (older copy written first); to verify that SetLog honours it.
  Doubt 3: handled: metadata_copy_entries gives copies (filled excluded) and fresh per sector.
  Roots: (A) the window between the ack of a flush and the durable trailing copy (#1, #3); (B) one valid copy of a
  two-copy structure trusted after a crash (#2, #5); (C) read-only table marks nothing; (D) the model: no lost
  writes, crc a set not two physical copies, Synced writes the trailing copy atomically, Recover takes bitDur with
  no choice of copies. Fix ideas, not agreed: (A) trailing copies written in the batch of the first bitmap copy,
  before the flush that precedes the ack (model first); (B) a log block with one valid copy taken as all set; the
  bitmap harder; (C) mark in RAM on a read-only table without resync; (D) model the copies and bounded lost writes.
  Reproducible in the VM: dm-flakey drop_writes on a linear piece over one metadata sector, crash points from
  dm-log-writes. USER 2026-12-13: nothing serious, after the presentation, after T5; only document now. Documented
  (with K10f, uncommitted): TODO.md Integrity and durability, 4 items (ack window #1 #3 + log clear variant, one
  valid copy #2 #5, read-only table marks nothing, discard leaves entries #4), lost-write item reworded, Models item
  (the assumptions found), Stages; ARCHITECTURE glossary term Ack window, threat model row "A lost write".
  docs/ru at T5: these too.

- Review answer 3 (failure model, ~/dm-dcorr-review/3-failure-model/answers/failure-model.md), read on 2026-12-13,
  documented with K10f at the user's word: #1 = review 1 #2 (bitmap one copy), its fix variant in TODO.md; #2 known
  (trailing copy in the next region), 3.94 MiB and the idea (i + 128) mod 256 in TODO.md, threat model row of zeros
  qualified; #3 head or surface loss of an HDD put out of scope in the threat model (ceil(c / N) <= m, N >= 16 at the
  default redundancy); short last group (members ~4 MiB apart, burst bound ~8 MiB) a TODO item; 60 + 4 and 28 + 4
  against 30 + 2 into the choices of stage 2 (TODO Stages); SSD order of streets (die aliasing at a step of 32 pages,
  RMW with its parities in one page), the window of m + 1 members and the measurements into TODO_OPTIMIZATION (Kinds
  of drives, two items); its papers not in RESEARCH.md put there marked [to check] (section "Claimed by an outside
  review, to be checked"): Tseng DAC'11 would fill the paired pages known from patents only; Huang-Shin MSST'07
  doubtful. Check them with the second paper. docs/ru at T5: all of this.
