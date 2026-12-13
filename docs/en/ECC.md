# ECC

The error correcting code of the correction stage: what it has to do, the options weighed, what is chosen and what
is still open. Nothing of it is in the code yet: the format of version 1 reserves 2 parity columns of 32
([ARCHITECTURE.md](ARCHITECTURE.md#parity-columns)). The decision is
[D29](DECISIONS.md#d29-the-redundancy-is-chosen-at-the-format-k--m-both-per-device), the reading behind it is in
[RESEARCH.md](RESEARCH.md#drive-failures), and the order of work in [TODO.md](TODO.md#stages).

## Requirements

Chosen by the user on 2026-12-01:

- **Erasures between chunks.** The code rebuilds a chunk whose place is known to be bad: a read error of the lower
  device, a sector that fails its CRC, or metadata that reads in neither copy. A drive returns an error rather than
  damaged bits, and the CRC tells which chunk is wrong, so nothing needs to locate an error (point 1 of
  [What the failures mean for this driver](RESEARCH.md#what-the-failures-mean-for-this-driver)).
- **Written from scratch.** Nothing is taken over from the first version of the project.
- **The redundancy is chosen per device at the format**, from about 10% to 50%. It counts the ECC alone, the share
  of parity among the slots: the metadata, about 3%, and the header of a group come on top.
- **The width of a stripe is chosen at the format too**, for flexibility; the stripe cache, a step of this stage
  ([D35](DECISIONS.md#d35-the-cache-keyed-by-the-physical-slot-and-the-stripe-cache-in-the-correction-stage)), is to
  bring down the cost of a wide stripe. On 2026-12-05 the stripe cache was postponed, and deferred parity
  ([D39](DECISIONS.md#d39-deferred-parity)) brings down the cost of a write instead.
- **The size of a group is a parameter of the format**, as it already is (`dcorrsetup format --group-size`, a power
  of two from 16 MiB to 4 GiB, 1 GiB by default); its range and default are revisited in the optimization stage.
- **The layout does not depend on the region**, whose size of 4 MiB is not justified by anything and may change in
  the optimization stage.
- **A slot whose bit is clear is zeros for the parity**, data and parity alike: a device needs no initialization of
  its parity, and the first write of a chunk needs no read of its old data.
- **Parity is updated only from data that passed its CRC**, or one error spreads over the stripe.
- **A member damaged in a stripe left dirty by a crash is only detected**, not rebuilt, as in RAID: accepted for
  now.
- **A scrub is part of the stage**: it reads the device, checks the CRCs and the parity, and rebuilds what it can.
- **A write costs 1 + m reads and 1 + m writes** until the stripe cache: accepted. With deferred parity (D39) it
  costs one write, and the parity is caught up later.

## Terms

| Term | Meaning |
| --- | --- |
| Column | One of the c equal ranges of slots of a group; a range of slots, contiguous on the device but for the metadata between the regions |
| Stripe | The slots at one offset in every column of a group |
| Member | One slot of a stripe, a chunk of 4 KiB |
| c | The width of a stripe: its number of members, the number of columns |
| k, m | The data and parity members of a stripe, c = k + m |
| r | The redundancy, m / c |
| G | The size of a group; a column is about G / c long |

## What the threat model asks

From [Drive failures](RESEARCH.md#drive-failures):

- **On an HDD damage comes in bursts contiguous in LBA.** 90 to 98% of bursts are one sector, but their lengths
  follow a Pareto distribution with a long tail; 20 to 60% of errors have a neighbour closer than 10 sectors; the
  distances between errors have model-specific bumps, as at 10³ and 10⁵ sectors; the errors of a burst appear at
  one time, so nothing rebuilds the first before the second comes. Our extrapolation of the fitted tail: a burst
  longer than 500 KiB about 2 in 100 000, one longer than 50 MiB about 1 in 10⁷.
- **On an SSD the LBA says nothing about the place.** A failed chip, 0.5 to 1.8% of drives a year, is a large
  physical range spread over the whole LBA; what is written together lands in one superpage, even one page of 8 to
  16 KiB, so the members a write back writes together may fail together.
- **A drive with errors goes on having them**, and a tenth of the drives hold most errors: the code is sized for a
  drive that is failing, while its data is moved off.
- **At a fixed share of the space, wider MDS stripes protect better** against bursts (Schroeder FAST'10, 4.1.2: from
  8+1 to 16+2 halves nearly every metric), at the price of updating every parity at each write.
- **The loss of a whole drive is out of scope**: it takes a copy on another device.

## Options

### What the setting of the redundancy changes

| | A. Width 32, m grows | B. m = 2, the width shrinks | C. k + m, both chosen |
| --- | --- | --- | --- |
| 10% | 29+3 | 18+2 | as chosen |
| 50% | 16+16 | 2+2 | as chosen |
| Members lost per stripe | m: 3 to 16 | 2 at any level | m |
| A burst in LBA, G = 1 GiB | up to r × G: 100 to 512 MiB | the same | the same |
| Write back of a chunk | 1 + m reads and writes: 4 to 17 | 3, at any level | 1 + m |
| Rebuild of a chunk | k reads: 29 to 16 | k reads: 18 to 2 | k |
| The code | Reed-Solomon of our own | `raid6_pq` of the kernel | Reed-Solomon of our own |

Set aside:

- **Reed-Solomon interleaved over bytes**, as `dm-verity` does with FEC: each codeword takes a byte from each of up
  to 255 blocks spread over the device. It is read only there; a write would update every parity block of each of
  its codewords, and `lib/reed_solomon` computes a whole codeword, with no update by a delta.
- **Local segments of contiguous sectors**, as the schemes of Schroeder FAST'10 (simple, interleaved or
  column-diagonal parity over 24 to 528 sectors): parity close to its data is cheap to update on an HDD, but a burst
  longer than a segment is lost, and RESEARCH asks for the redundancy far from the data.
- **Copies of each chunk** at 50%: the case c = 2, m = 1 of C, with no gain over 2+2 or 4+4 but the cost.

### A burst in LBA

A contiguous damaged range of length L inside a group touches at most ⌈L / (G / c)⌉ members of a stripe, as the
members lie a column apart. It is survived while that is at most m, that is while L ≤ m · G / c = r · G, for any
split of c into k + m. So **against a burst the redundancy and the size of the group decide, not the width**; with
G = 1 GiB, ignoring the metadata between the regions, which lengthens the range by about 3%:

| r | 10% | 20% | 33% | 50% |
| --- | --- | --- | --- | --- |
| A burst survived, G = 1 GiB | 102 MiB | 205 MiB | 341 MiB | 512 MiB |
| A burst survived, G = 4 GiB | 410 MiB | 819 MiB | 1.3 GiB | 2 GiB |

A burst across two groups is split between them. The distance between the members, G / c, is 32 MiB, or 65 536
sectors, at G = 1 GiB and c = 32: near the bumps at 10⁵ sectors that one model of HDD shows in the distances
between its errors (Schroeder FAST'10, 3.2).

### Damage scattered over the stripes

If each chunk is lost with a probability f, independently, a stripe is lost with the probability that more than m
of its c members are. The loss of a stripe at f = 1%:

| r | B, m = 2 | A, c = 32 |
| --- | --- | --- |
| 10% | 1e-3 (18+2) | 3e-4 (29+3) |
| 20% | 1e-4 (8+2) | 3e-8 (26+6) |
| 33% | 2e-5 (4+2) | 2e-16 (21+11) |
| 50% | 4e-6 (2+2) | 5e-26 (16+16) |

In B a higher redundancy changes little, as a stripe still loses only 2; at any level and in any width the wider
stripe of the same r is the stronger. By r and c, with m = round(r · c), at least 1, the write back of a chunk costs
1 + m, and a stripe is lost with:

| r | c | m | Real r | Write back | Loss at f = 1% | Loss at f = 5% |
| --- | --- | --- | --- | --- | --- | --- |
| 10% | 8 | 1 | 12.5% | ×2 | 3e-3 | 6e-2 |
| 10% | 16 | 2 | 12.5% | ×3 | 5e-4 | 4e-2 |
| 10% | 32 | 3 | 9.4% | ×4 | 3e-4 | 7e-2 |
| 20% | 8 | 2 | 25% | ×3 | 5e-5 | 6e-3 |
| 20% | 16 | 3 | 18.8% | ×4 | 2e-5 | 7e-3 |
| 20% | 32 | 6 | 18.8% | ×7 | 3e-8 | 9e-4 |
| 33% | 8 | 3 | 37.5% | ×4 | 7e-7 | 4e-4 |
| 33% | 16 | 5 | 31.3% | ×6 | 7e-9 | 8e-5 |
| 33% | 32 | 11 | 34.4% | ×12 | 2e-16 | 2e-8 |
| 50% | 4 | 2 | 50% | ×3 | 4e-6 | 5e-4 |
| 50% | 8 | 4 | 50% | ×5 | 6e-9 | 2e-5 |
| 50% | 16 | 8 | 50% | ×9 | 1e-14 | 2e-8 |
| 50% | 32 | 16 | 50% | ×17 | 5e-26 | 2e-14 |

A device of 1 TB holds about 7.6 million stripes of 32 chunks. Independence is the optimistic case: on an SSD the
members written together may fail together, and on an HDD the errors of a burst come together.

### Cost

- **A write back** of one chunk reads its old data, unless its bit is clear, and its m parities, all checked by
  their CRCs, computes the delta, and writes the chunk and its m parities, each with its two copies of metadata as
  today: 1 + m reads and 1 + m writes, each parity a seek away on an HDD. Streets write a run of a column as one
  request, and the parities of neighbouring stripes are neighbours in their columns, so a sequential write costs
  1 + m streets.
- **A full stripe is never written at once**: the data columns hold the logical sectors in order, so the data
  members of a stripe lie a column apart in LBA; counted, a write in a row moves 3.1 times its data at 30 + 2 and 4 + 2
  ([TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#parity)). Spreading the logical sectors over the columns, as RAID 0
  does, gives full stripes, at the price of a seek from column to column in a sequential read on an HDD: chosen in
  units of u slots of a region by D45, and counted with it at 1.1 times at 30 + 2 and 1.6 at 4 + 2.
- **A rebuild** reads any k of the other c − 1 members and checks their CRCs.
- **A scrub** reads the whole device, and the parity of each stripe once.

### The code

- **`raid6_pq` of the kernel** gives P and Q, m ≤ 2 only, with SIMD: in v7.2 `raid6_gen_syndrome`,
  `raid6_xor_syndrome` for an update by a delta (`raid6_can_xor_syndrome` tells whether it exists), and the
  recovery of two data or of a data and P (`include/linux/raid/pq.h`); at least 4 members. Its tables of the field
  are not exported any more.
- **`lib/reed_solomon`** encodes and decodes whole codewords of symbols (`encode_rs8`, `decode_rs8`), with no
  update by a delta, and its symbols run across the codeword, not down whole blocks.
- **A Reed-Solomon code of our own** over GF(2⁸): a systematic code whose parity rows are a Cauchy matrix, as any
  square submatrix of a Cauchy matrix is regular, so any m erasures are recoverable, for k + m ≤ 256. Rows and
  columns may be scaled to make the first parity row all ones, so P is a plain XOR, `xor_gen` of the kernel, and the
  most common case, one erasure, needs no multiplication. An update by a delta multiplies the delta by one
  coefficient per parity. A rebuild inverts at most an m × m matrix in the field. Tables of 64 KiB for the product,
  or of logarithms, built at load; byte loops first, SIMD in the optimization stage.
- **The same Cauchy matrix as a matrix of bits** (Cauchy Reed-Solomon, as in Jerasure): each coefficient a matrix of
  8 × 8 bits over GF(2), each member cut into 8 packets, a parity only XORs of packets, fast without SIMD; but a byte
  of a parity gathers bits from all 8 packets of a chunk, so a delta of one sector changes 8 places of each parity
  (D38).

## Chosen

On 2026-12-01, the choices of the user
([D29](DECISIONS.md#d29-the-redundancy-is-chosen-at-the-format-k--m-both-per-device)):

- C: **a stripe of k + m, with r and c chosen per device at the format** and kept in the superblock;
  `dcorrsetup format` takes r and c, and derives m and k from them. B is set aside: on an SSD only more members lost
  per stripe help, and B keeps 2 at any level.
- **30+2 by default**, as the format reserves today; the default is chosen again later.
- **The code is our own**: Reed-Solomon over GF(2⁸) with a Cauchy matrix whose first row is all ones, for every m.
- **The CRC of a parity slot takes its physical place**, the group, the stripe and the index of the parity, instead
  of a logical sector.
- **The format stays version 1** and changes without compatibility until the release, 1.0.0
  ([D30](DECISIONS.md#d30-the-format-stays-version-1-until-the-release)).
- The layout of stripes is defined over the group, not over the region.
- The other requirements above.

## Settled with the format

On 2026-12-01, the choices of the user, in decisions of their own:

- **The layout**: columns over the group, regions fitted into them, bands of whole stripes, a street inside one
  column, c from 3 to 64 ([D31](DECISIONS.md#d31-stripes-columns-over-the-group-regions-inside-a-column)).
- **The write hole**: a log of dirty stripes, a bit per stripe
  ([D32](DECISIONS.md#d32-the-write-hole-a-log-of-dirty-stripes)).
- **Parity slots**: two copies of their metadata, the CRC seeded with the sector of the lower device
  ([D33](DECISIONS.md#d33-parity-slots-two-copies-of-their-metadata-a-crc-of-their-physical-place)).
- **Metadata in blocks of 4 KiB** and lower devices with 4 KiB logical blocks
  ([D34](DECISIONS.md#d34-metadata-in-blocks-of-4-kib)).
- **The cache keyed by the physical slot, and the stripe cache in this stage**
  ([D35](DECISIONS.md#d35-the-cache-keyed-by-the-physical-slot-and-the-stripe-cache-in-the-correction-stage)).
- **Tools against deadlocks** ([D36](DECISIONS.md#d36-tools-against-deadlocks)).

On 2026-12-03, the order of a write back, a sync and a crash with parity, the log and the stripe cache, written down
with a TLA+ model checked by TLC ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log)).

On 2026-12-05, deferred parity instead of the stripe cache: up to D members of a stripe written without its parity,
the parity of their new data kept in RAM until the catch-up ([D39](DECISIONS.md#d39-deferred-parity)).

## Leaning

- **The members of a stripe apart in time**: a scheduler that keeps apart not only writes that overlap on the
  device but the members of one stripe in time, so that an SSD is less likely to put them in one page or
  superpage. Moved from the correction stage to the optimization on 2026-12-10, see
  [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#kinds-of-drives).
- **An idea for the most critical places**: to make sure two writes land in different superpages, write a large
  amount of filler between them and wait. Costly; for a few places only, if at all.

## Open questions

- **The default** of r and c, chosen again later; c is from 3 to 64 for now (D31).
- **The distance between the members**: whether a constant G / c may meet the bumps of the distances between
  errors of some HDD, and whether to vary it from group to group; left open by D31.
- **SSDs**: how far apart in time and in bytes the members must be written not to share a page or a superpage; no
  paper gives it.
