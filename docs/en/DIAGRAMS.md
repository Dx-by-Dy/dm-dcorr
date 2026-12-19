# Diagrams

The situations of [ARCHITECTURE.md](ARCHITECTURE.md) as pictures, each with the tests that cover it. The terms are
in the [glossary](ARCHITECTURE.md#glossary); the tests are described in [TESTS.md](TESTS.md), and live in
[`tests/`](../../tests). `tools/check-docs.py` checks that every diagram here parses.

## The story of one chunk

What does the device hold at each step of the life of a chunk, and what does a crash there leave? The chunk A of the
stripe S of 2 + 1, with B and its parity P, D = 0, B written and synced before. Each row of the table is the state
on the lower device after its step.

1. Before: A never written.
2. A1 written from above, completed at once in the cache ([The write path](#the-write-path)).
3. A1 written back: the bit of S set in the log, the leading copy, then the data; old A taken as zeros, not read
   ([Read-modify-write and the parity entry](#read-modify-write-and-the-parity-entry)).
4. P written back, by age or for a flush.
5. A sync ([The sync](#the-sync)): the bit of A, the trailing copy, the bit of S cleared.
6. A2 written over A1 and written back: the bit of S set, A1 read and checked, the leading copy, then the data.
7. A crash before P. At the first resume S is marked and recomputed: A2 read and checked by its leading copy, P
   computed and written ([The log of dirty stripes](#the-log-of-dirty-stripes), [The stripe
   operation](#the-stripe-operation)); the next sync clears the bit of S.
8. B damaged: a read of B rebuilds B0 from A2 and P, the CRC of B accepts it, the read gets it, and B0 is written in
   place ([The rebuild at a read](#the-rebuild-at-a-read)).

| Step | A | Leading copy | Trailing copy | Bit of A | Bit of S | P encodes | A after a crash here |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. Never written | Nothing | Zeros | Zeros | Clear | Clear | Zeros, B0 | Zeros |
| 2. In the cache | Nothing | Zeros | Zeros | Clear | Clear | Zeros, B0 | Zeros |
| 3. Written back | A1 | A1 | Zeros | Clear, set in RAM | Set | Zeros, B0; the delta of A1 in its entry | Zeros, as its bit is clear; S recomputed |
| 4. P written back | A1 | A1 | Zeros | Clear | Set | A1, B0 | Zeros; S recomputed |
| 5. Synced | A1 | A1 | A1 | Set | Clear | A1, B0 | A1 |
| 6. Rewritten | A2 | A2 | A1 | Set | Set | A1, B0; the delta of A2 in its entry | A1 or A2, each sector as a copy accepts it |
| 7. Crash, resync | A2 | A2 | A1 | Set | Set, then clear | A2, B0 | A2 |
| 8. B rebuilt | A2 | A2 | A1 | Set | Clear | A2, B0 | A2 |

At no step is a parity that does not match its data left with the bit of its stripe clear: after step 3 and step 6
the log covers S until P follows. Without the bit set before the write of step 6, the crash of step 7 would leave P
of A1 with S clear, and step 8 would rebuild a wrong B, which its CRC rejects: [the
counter-diagram](PROTOCOL.md#the-write-back-before-the-log).
Had B been damaged between the crash and the resync, P still of A1 would give a wrong B, which both copies of its CRC
reject: the read fails, and the resync, which meets B damaged, leaves S stuck. With one parity, a crash and damage in
one stripe before its resync are two failures; the resync runs at once at the first resume to keep that time short.

## The stack

```mermaid
flowchart TB
    fs["Filesystem or application"]
    subgraph driver["dm-dcorr"]
        map["dcorr_map: waits if it must, never for its own lower bio"]
        cache["Cache: 64 MiB of dirty chunks"]
        worker["Worker: write back, parity, flushes, discards, rebuilds"]
        ppool["Parity pool and parity of new data"]
        meta["Metadata in RAM: 32 areas, both copies"]
        bitmaps["Bitmaps in RAM: of written chunks, of dirty stripes"]
        reads["io_wq: lower reads and jobs, CRC work"]
    end
    lower["Lower device, formatted by dcorrsetup"]
    fs -- "bios cut at 4 KiB chunks by device mapper" --> map
    map -- "writes, completed at once" --> cache
    map -- "reads of chunks not in the cache" --> reads
    map -- "flushes, FUA, discards" --> worker
    reads -- "an erasure: to rebuild" --> worker
    worker --> cache
    worker --> ppool
    worker -- "jobs" --> reads
    reads --> meta
    worker --> bitmaps
    map -. "chunk never written: zeros" .-> bitmaps
    reads -- "data, parity and leading metadata" --> lower
    worker -- "flushes, trailing metadata, bitmaps, log" --> lower
```

Covered by the whole suite; end to end by [`test_data.py`](../../tests/test_data.py) (`test_roundtrip`,
`test_random_writes_match_a_reference_copy`), [`test_filesystem.py`](../../tests/test_filesystem.py) and
[`test_fio.py`](../../tests/test_fio.py).

## The layout

How does the lower device hold the data, its parity and its metadata? Level by level, at the default: groups of
1 GiB, c = 32 columns, m = 2 of them parity, u = 128.

The device: groups of one size, a header at the start of each.

```mermaid
block-beta
    columns 4
    g0["group 0"] g1["group 1"] gd["..."] gl["group G - 1, may be short"]
```

A group: its header, then c columns of L = 8 whole regions each; the last m columns hold the parity.

```mermaid
block-beta
    columns 6
    h["header, 1 MiB: superblock, bitmaps of written chunks and of dirty stripes"]:6
    c0["column 0: regions 0 to 7"] c1["column 1: regions 8 to 15"] cd["..."] c29["column 29: regions 232 to 239"] p0["column 30: parity"] p1["column 31: parity"]
```

A region: the trailing copy of the metadata of the region before, its own leading copy, then its R slots, which
the interleave units cut from its start: R = 991 is 7 units of 128 and a last one of 95 (R mod u). A unit never
crosses a region, nor a metadata block.

```mermaid
block-beta
    columns 5
    t["trailing copy of region i - 1, 128 sectors"] l["leading copy of region i, 128 sectors"] u0["unit 0: slots 0 to 127"] ud["units 1 to 6"] u7["unit 7: slots 896 to 990"]
```

A band: the regions of one index, one in each column. This is where checking and rebuilding meet. Read down a
column, a region: its slots, checked by its own metadata. Read across a row, a stripe: the slots of one offset in every
region of the band, rebuilt from each other. So a region holds one member of each of its R stripes, and a stripe has
one member in each of the c regions of its band, each checked by the metadata of its own region.

The logical chunks fill a band unit by unit, an interleave unit in each data column in turn (D45), so k × u
neighbouring logical chunks fill u whole stripes.

```mermaid
block-beta
    columns 6
    space h0["region of column 0"] h1["region of column 1"] hd["..."] h29["region of column 29"] hp["regions of columns 30, 31"]
    m["metadata"] m0["its CRCs, 2 copies"] m1["its CRCs, 2 copies"] md["..."] m29["its CRCs, 2 copies"] mp["their CRCs, 2 copies"]
    u0["unit 0: stripes 0 to 127"] a0["chunks 0 to 127"] a1["chunks 128 to 255"] ad["..."] a29["chunks 3712 to 3839"] ap["P and Q"]
    u1["unit 1: stripes 128 to 255"] b0["chunks 3840 to 3967"] b1["chunks 3968 to 4095"] bd["..."] b29["chunks 7552 to 7679"] bp["P and Q"]
    un["units 2 to 6"] n0["..."] n1["..."] nd["..."] n29["..."] np["..."]
    u7["unit 7: stripes 896 to 990"] c0["chunks 26880 to 26974"] c1["chunks 26975 to 27069"] cd["..."] c29["chunks 29635 to 29729"] cp["P and Q"]
```

Why u is not R: a write in a row fills whole stripes only once it has written k × u chunks, and their parity gathers
only if those fit the cache and the parity pool between two syncs. At u = R a band is 116 MiB of data at 30 + 2, more
than the cache of 64 MiB, and a write in a row still cost 3.1 times its data, as with no interleave; at u = 128 it is
15 MiB, and the cost fell to 1.13 (D45, measured). Regions of u slots would do it too, but with the trailing copy in
the next region they would bring the two copies of the metadata within 0.5 MiB of each other instead of 4 MiB, so that
one damaged range takes both; the layouts for stage 2 that place the trailing copy apart are in D46. The
price of a small u is that a read in a row changes column every u chunks, a seek on an HDD, to be measured at the first
baseline. R is not a multiple of u, as R is the most slots a region of the column takes: regions of 896 slots, 7
units, would leave a tenth of the group unused. With 31 columns, 29 + 2, R would be 1024, 8 units, and nothing unused;
the choice of c is for stage 2 (D46).

A metadata block: 4 KiB of one copy, the entries of 64 neighbouring slots, 8 to a sector; an entry is the 8 CRCs of
a chunk, one per sector.

```mermaid
block-beta
    columns 4
    e0["entry of slot 0, 64 bytes"] e1["entry of slot 1"] ed["..."] e63["entry of slot 63"]
    crc["an entry: CRC of sector 0, CRC of sector 1, ..., CRC of sector 7, 8 bytes each"]:4
```

Covered by [`test_data.py`](../../tests/test_data.py): `test_capacity_excludes_metadata_and_parity`,
`test_layout_of_the_chunks_at_the_borders`, `test_data_lands_at_the_layout_position`,
`test_metadata_is_written_outside_the_data`; [`test_superblock.py`](../../tests/test_superblock.py):
`test_dcorrsetup_gives_the_layout_of_the_tests`, `test_every_region_lies_where_the_layout_says`,
`test_data_never_lands_in_the_parity_columns_nor_outside_the_regions`,
`test_the_header_of_every_group_holds_its_superblock_and_bitmaps`. In the driver: `src/dcorr-format.h`:
`dcorr_layout_compute`; `src/layout.h`: `layout_slot`, `layout_slot_logical`.

## Choosing the superblock

```mermaid
flowchart TD
    start(["Constructor"]) --> read0["Read the superblock of group 0"]
    read0 --> valid0{"Valid?"}
    valid0 -- yes --> read1["Read group 1 at the size of a group it records"]
    valid0 -- no --> probe["Probe the start of group 1 for every size, from 4 GiB down to 16 MiB: the first valid copy wins, as a larger size lands on a header of the format, a smaller one in the data of group 0"]
    read1 --> pick{"Valid copies"}
    probe --> pick
    pick -- "none" --> refuse(["Refuse the table"])
    pick -- "one or two" --> take["Take the valid one with the larger generation, warn about the other"]
    take --> checks{"Size of the lower device and table length as formatted?"}
    checks -- no --> refuse
    checks -- yes --> claim{"Another device of the driver on the same UUID, not a reload of this one?"}
    claim -- yes --> refuse
    claim -- no --> resume(["Resume: flush the lower device, three times at most; refused, the table only reads. The first one: take the bitmap the replaced table failed to write, or read the header of every group, check superblocks 2 and on, load the bitmap"])
```

Covered by [`test_superblock.py`](../../tests/test_superblock.py): `test_a_device_without_a_superblock_is_refused`,
`test_one_damaged_copy_is_covered_by_the_other`, `test_both_damaged_copies_are_refused`,
`test_group_1_is_found_for_each_size_when_group_0_is_damaged`, `test_a_superblock_stored_as_data_does_not_win_the_probe`,
`test_the_copy_with_the_larger_generation_is_taken`, `test_a_device_of_another_size_is_refused`,
`test_a_wrong_field_in_both_copies_is_refused`; [`test_target.py`](../../tests/test_target.py):
`test_a_length_other_than_the_capacity_is_rejected`, `test_a_second_device_on_the_same_lower_device_is_refused`,
`test_a_copy_of_a_lower_device_in_use_is_refused`, `test_two_targets_of_one_table_on_one_lower_device_are_refused`;
[`test_lifecycle.py`](../../tests/test_lifecycle.py): `test_table_reload_under_load`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_the_superblock_of_every_other_group_is_checked`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table`.

## The write path

```mermaid
sequenceDiagram
    participant Up as Layer above
    participant Map as dcorr_map
    participant Cache as Cache
    participant W as Worker
    participant Low as Lower device
    Up->>Map: write of a chunk or of some of its sectors
    Map->>Cache: copy into the entry of the chunk
    Map-->>Up: complete at once
    Note over W: later: by age, under pressure, for a flush, a FUA write, a suspend
    W->>Cache: pick the entry and its neighbours, now under write back
    W->>W: wait for the reads in flight, barrier and settle if needed
    W->>W: choose the way of each stripe
    opt the bit of the stripe clear in the log
        W->>Low: block of the log with FUA, waited for
    end
    W->>Low: read-modify-write, a deferred write or a stripe operation
    Note over W,Low: each: leading metadata block with FUA, then the data
    W->>Cache: free the entry, set its bit in RAM on a first write back
    Note over W,Low: the parity follows by its entry, the trailing copy and the bit with the next sync
```

The parity of a write back: [Which way a write back goes](#which-way-a-write-back-goes), [Read-modify-write and the
parity entry](#read-modify-write-and-the-parity-entry), [The stripe operation](#the-stripe-operation), [Deferred
parity and the catch-up](#deferred-parity-and-the-catch-up); the log: [The log of dirty
stripes](#the-log-of-dirty-stripes).
Covered by [`test_cache.py`](../../tests/test_cache.py): `test_a_write_reaches_the_lower_device_on_a_flush`,
`test_dirty_data_is_written_back_by_age`, `test_a_partial_chunk_writes_only_its_sectors`,
`test_writes_larger_than_the_cache_wait_for_free_entries`, `test_a_write_back_waits_for_a_read_in_flight`;
[`test_crash.py`](../../tests/test_crash.py): `test_the_leading_copy_is_durable_before_the_data`;
[`test_metadata.py`](../../tests/test_metadata.py): `test_a_write_back_reads_nothing_when_the_metadata_is_in_ram`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_first_write_reads_back_with_zeros_around_it`.

## The read path

```mermaid
flowchart TD
    read(["Read of a chunk, or of some of its sectors"]) --> cached{"Sectors dirty in the cache?"}
    cached -- yes --> copy["Copy them from the entry"]
    cached -- no --> bit{"Bit of the chunk set?"}
    bit -- no --> zeros["Zeros, no read of the lower device"]
    bit -- yes --> register["Register in the tree of reads, copy both entries from RAM"]
    register --> lower["Read the data from the lower device"]
    lower --> error{"Lower error?"}
    error -- yes --> rebuild["Hand the read to the worker to rebuild"]
    error -- no --> crc{"Each sector matches the leading or the trailing CRC?"}
    crc -- yes --> only{"A sector matched only the leading copy, the chunk not written back since the flush?"}
    only -- yes --> settle["Hand the chunk to the worker to settle"]
    only -- no --> ok(["Complete"])
    settle --> ok
    crc -- no --> rebuild
    rebuild --> ok
    copy --> ok
    zeros --> ok
```

Covered by [`test_cache.py`](../../tests/test_cache.py): `test_a_read_of_a_partly_dirty_chunk`,
`test_a_dirty_sector_reads_while_a_clean_one_is_damaged`, `test_a_read_of_a_clean_sector_waits_for_the_write_back`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_device_of_random_data_reads_zeros_once_formatted`;
[`test_corruption.py`](../../tests/test_corruption.py): `test_data_corruption_is_rebuilt_and_written_in_place`,
`test_crc_corruption_in_one_copy_is_covered_by_the_other`;
[`test_metadata.py`](../../tests/test_metadata.py): `test_a_read_takes_one_lower_read_when_the_metadata_is_in_ram`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_failed_data_sector_is_rebuilt_and_written_in_place`;
[`test_lost_writes.py`](../../tests/test_lost_writes.py): `test_old_data_put_back_is_found_once_the_new_was_read`;
[`test_crash.py`](../../tests/test_crash.py): `test_a_second_crash_after_one_between_the_copies`. The rebuild:
[The rebuild at a read](#the-rebuild-at-a-read).

## The rebuild at a read

What happens to a read of A whose lower read fails, or with a sector that fails its CRC? Such a read has an erasure,
and the worker rebuilds it from the other members of S and its parity (D42).

```mermaid
flowchart TD
    erasure(["A read of A with an erasure"]) --> entry{"A has an entry in the cache?"}
    entry -- "yes, failed to write back" --> eio["EIO for those sectors, rebuild_failed grows"]
    entry -- yes --> later["Left for a pass after its write back"] --> entry
    entry -- no --> ready["Wait until nothing of S is in flight, write back its dirty parity entries"]
    ready --> deferred{"A deferred?"}
    deferred -- yes --> fromnew["Solve A from the parity of new data"] --> take
    deferred -- no --> solve["Read the others again; the erasures and the deferred members are the unknowns"]
    solve --> enough{"At each offset, unknowns no more than the parities left?"}
    enough -- no --> eio
    enough -- yes --> take{"The CRC of A accepts the value?"}
    take -- yes --> give(["The read gets it, written in place, rebuilt grows"])
    take -- no --> again{"Another choice of the parities, or another try in a stripe marked?"}
    again -- yes --> solve
    again -- no --> eio
```

The CRC of A accepts a value if a copy of it does; in a stripe marked for its resync, whose parity may be behind its
data, only if both copies do, or the leading one for a sector written back since the last sync. The tries of a
stripe marked with members a discard cleared are drawn in [The tries with discarded
members](#the-tries-with-discarded-members). A resync or a catch-up rebuilds a member it reads the same way, before it
computes the parity; one it cannot rebuild leaves its stripe stuck instead of the error. The rules: [The rebuild waits
for the parity](PROTOCOL.md#the-rebuild-waits-for-the-parity), [A value only as its CRC
accepts](PROTOCOL.md#a-value-only-as-its-crc-accepts), [The deferred members unknown](PROTOCOL.md#the-deferred-members-unknown).
Covered by [`test_rebuild.py`](../../tests/test_rebuild.py) (all);
[`test_corruption.py`](../../tests/test_corruption.py): `test_data_corruption_is_rebuilt_and_written_in_place`,
`test_data_corruption_beyond_the_parity_fails_only_that_sector`, `test_crc_corruption_fails_only_that_sector`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_failed_data_sector_is_rebuilt_and_written_in_place`,
`test_a_failed_write_in_place_leaves_the_sector_to_rebuild_again`;
[`test_cache.py`](../../tests/test_cache.py): `test_a_dirty_sector_reads_while_a_clean_one_is_damaged`. In the
driver: `src/rebuild.c`: `cache_rebuild_ready`, `cache_rebuild_chunk`, `cache_rebuild_take`.

## The tries with discarded members

In a stripe marked for its resync, the parity on the device may still encode the data of a member a discard cleared
since (D44), as B here. How is A rebuilt, when the first try, with B as zeros, gives nothing its CRC accepts?

```mermaid
flowchart TD
    one["Try 1: B as zeros"] -- rejected --> two["Try 2: B unknown too, if the parities suffice"]
    two -- rejected --> three["Try 3: B by its entry, its data below read"]
    three -- rejected --> four["Try 4: B unknown too where it has the tombstone"]
    four -- rejected --> eio["EIO"]
    one -- accepted --> give(["A rebuilt"])
    two -- accepted --> give
    three -- accepted --> give
    four -- accepted --> give
```

At try 3 B is taken by the copies of its CRC:

| The copies of the CRC of B | B at try 3 |
| --- | --- |
| Zeros in both | Zeros |
| A copy accepts its data below | Known: its data below |
| The tombstone | Known unchecked: its data below |
| None accepts, as when it is damaged below, fails its read or has its metadata lost | Unknown |

A try is accepted only if the CRC of A accepts the value it gives, so a wrong try is safe. Try 1 is that of any
stripe. B is read quietly: nobody asks for its data any more, so its errors are not counted. The rules: [The discarded members
tried](PROTOCOL.md#the-discarded-members-tried), [The tombstone until the parity
follows](PROTOCOL.md#the-tombstone-until-the-parity-follows). Covered by [`test_rebuild.py`](../../tests/test_rebuild.py):
`test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes`, `test_a_discarded_member_is_read_quietly`,
`test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`,
`test_a_member_is_rebuilt_once_a_deferred_one_of_its_stripe_is_discarded`. In the driver: `src/rebuild.c`:
`cache_rebuild_chunk`, `cache_rebuild_cleared`.

## An entry of the cache

```mermaid
stateDiagram-v2
    [*] --> FREE
    FREE --> DIRTY: write from above
    DIRTY --> DIRTY: another write
    DIRTY --> WRITING: picked by the worker
    WRITING --> FREE: every job succeeded
    WRITING --> FAILED: a job failed
    FAILED --> DIRTY: flush, suspend, or a write to it
    DIRTY --> FREE: discard of the chunk
    FAILED --> FREE: discard of the chunk
    note right of WRITING
        writes to it and reads of its
        clean sectors wait in dcorr_map
    end note
    note right of FAILED
        every flush fails while one is left
        when all entries failed, writes fail
    end note
```

Covered by [`test_cache.py`](../../tests/test_cache.py): `test_a_suspend_writes_back`,
`test_a_read_of_a_clean_sector_waits_for_the_write_back`;
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_failed_write_is_reported`,
`test_writes_fail_while_reads_go_on`, `test_a_cache_full_of_failed_chunks_refuses_writes`;
[`test_discard.py`](../../tests/test_discard.py): `test_data_in_the_cache_is_dropped_by_a_discard`.

## A pass of the worker

In what order does the worker do what waits for it, and what does it leave for its next pass? One pass, from its
wake up to the time it sets itself for the next.

```mermaid
flowchart TD
    wake(["Woken: by age, under pressure, a flush, a discard, a settle, a rebuild, a suspend"]) --> disc["Discards, once no write back is in flight"]
    disc --> settle["Chunks that reads handed over: settled"]
    settle --> reb["Reads with an erasure: rebuilt"]
    reb --> pick["Takes the flushes, the dirty entries due and the parity entries due"]
    pick --> par["Writes back the parity entries"]
    par --> first["Catches up the stripes under guard or over a lowered D"]
    first --> data["Writes back the next entry with its neighbours, in streets"]
    data --> half["Catches up while half of the pool of new parity is in use"]
    half -- "entries left" --> data
    half -- "none left" --> all{"A flush or a suspend?"}
    all -- yes --> par2["Waits for the data, writes back the parity entries it dirtied"]
    par2 --> res["Recomputes the stripes marked"]
    all -- no --> logged["After the first resume: recomputes the stripes of the log"]
    res --> sync["For a flush: waits for every write back, syncs, completes it"]
    logged --> idle["Nothing else waiting, or a suspend: catches up, the oldest stripe first"]
    sync --> idle
    idle --> next(["Sets itself for the next entry to come of age"])
```

Due are the entries older than 1 second and as many as keep enough free, or all of them for a flush or a suspend. Once
a sync or a write of the log fails, the entries taken and not yet sent fail without I/O and keep their data, the
flushes fail, and nothing is caught up until the next pass. The parity goes first, so that no entry taken waits while
the data is written back. Covered by [`test_cache.py`](../../tests/test_cache.py):
`test_dirty_data_is_written_back_by_age`, `test_a_write_reaches_the_lower_device_on_a_flush`,
`test_a_suspend_writes_back`, `test_writes_larger_than_the_cache_wait_for_free_entries`;
[`test_defer.py`](../../tests/test_defer.py) (all); [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_chunk_whose_barrier_fails_is_not_written_back`. In the driver: `src/writeback.c`: `cache_worker`,
`cache_settle_reads`; `src/cache.c`: `cache_discard_bios`; `src/sync.c`: `cache_complete_flushes`.

## Streets and jobs

Which lower writes do neighbouring dirty chunks become, and when does one job wait for another? Slots 62 to 65 of one
interleave unit, all written before, 62 to 64 dirty whole, sectors 0 to 3 and 6 to 7 of 65 dirty. Slot 64 is the
first of metadata block 1.

```mermaid
flowchart LR
    subgraph dirty["Dirty entries"]
        e62["62: sectors 0 to 7"]
        e63["63: sectors 0 to 7"]
        e64["64: sectors 0 to 7"]
        e65a["65: sectors 0 to 3"]
        e65b["65: sectors 6 to 7"]
    end
    s1["Street 1: 28 sectors"]
    s2["Street 2: 2 sectors"]
    e62 --> s1
    e63 --> s1
    e64 --> s1
    e65a --> s1
    e65b --> s2
    s1 --> j1["Job 1: metadata blocks 0 and 1 with FUA, then one data bio"]
    s2 --> j2["Job 2: metadata block 1 with FUA, then one data bio"]
```

A street ends at a clean sector, at the end of the interleave unit for data, of the region for parity, and at the
limit, 128 chunks or `max_sectors` of the lower device, where it is cut back to the border of a metadata block. Both
jobs write metadata block 1 from the same memory, so job 2 waits on job 1:

```mermaid
sequenceDiagram
    participant W as Worker
    participant J1 as Job 1
    participant J2 as Job 2
    participant Low as Lower device
    W->>Low: bits of the stripes in the log, with FUA, where clear
    W->>J1: sent
    W->>J2: sent, block 1 taken: waits on job 1
    J1->>J1: CRCs into the leading copy in RAM
    J1->>Low: metadata blocks 0 and 1 with FUA
    J1->>Low: then data, 28 sectors
    Note over J1: ends: 62 to 64 free, the area pinned
    J1->>J2: placed again, starts
    J2->>J2: CRCs into the leading copy in RAM
    J2->>Low: metadata block 1 with FUA
    J2->>Low: then data, 2 sectors
    Note over J2: ends: 65 free, its last job done
```

An entry is free once all its jobs have succeeded; a job that fails fails every entry of its street. Streets that
share no metadata block go at once, up to 256 jobs. Covered by [`test_streets.py`](../../tests/test_streets.py)
(all); [`test_cache.py`](../../tests/test_cache.py):
`test_the_write_backs_of_chunks_sharing_a_metadata_block_wait_for_its_metadata`. In the driver: `src/writeback.c`:
`cache_gather`, `cache_next_street`, `cache_submit_job`, `cache_place_job`, `cache_job_submit`, `cache_job_end`.

## A metadata area in RAM

When is the metadata of a region read, and when may it be dropped? One of the 32 areas, which holds both copies of the
metadata of one region.

```mermaid
stateDiagram-v2
    [*] --> Free
    Free --> Loading: a region needs an area
    Loading --> Held: both copies read
    Held --> Unused: the last holder lets it go
    Unused --> Held: its region needed again
    Loading --> Pinned: pin marks kept for its region
    Held --> Pinned: a write back ended, or a discard
    Pinned --> Unused: the last flush of a sync succeeded
    Pinned --> Free: a suspend whose sync failed keeps its pin marks
    Unused --> Loading: another region needs it
    Unused --> Free: a suspend
    Held: Held by a read or a job
    Unused: Unused, in the LRU
    Pinned: Pinned, its trailing copy behind
    note right of Loading
        whoever needs the region
        waits, dcorr_map included
    end note
    note right of Pinned
        reads and jobs hold it too;
        with 16 areas held or pinned,
        a crowded flush comes first
    end note
```

Another region takes the area unused longest. An area with a metadata block that failed in both copies is read again
by the next to need it once it is unused. The worker syncs before a street once half of the areas are busy, so a read
always finds one that is not pinned. The pin marks of an area stay until the last flush of a sync succeeds; a suspend whose
sync failed keeps them in a record of the cache, and the area read again takes them, pinned in a table that may write,
which reads all such areas at its resume ([D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)). Covered by [`test_metadata.py`](../../tests/test_metadata.py) (all);
[`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_device_works_again_once_the_sector_reads`. In the
driver: `src/metadata.c`: `metadata_get`, `metadata_load`, `metadata_crowded`, `metadata_drop`;
`src/metadata_trail.c`: `metadata_written`, `metadata_write_trails`, `metadata_unpin_synced`, `metadata_keep_marks`,
`metadata_take_kept_locked`, `metadata_load_kept`; `src/sync.c`: `cache_crowded_flush`. Covered too by
[`test_pin_marks.py`](../../tests/test_pin_marks.py) (all).

## Who waits for whom

Can the driver wait for something only the waiter could give? An arrow goes from who waits to who ends the wait; with
no way back along the arrows, every wait ends once the lower device answers.

```mermaid
flowchart TD
    susp["A suspend"] -- "everything written back" --> worker
    map["A bio in dcorr_map, before the tree of reads"] -- "a free entry, an entry under write back" --> worker
    worker["Worker"] -- "reads of a chunk to write back or discard" --> tree["A read in the tree of reads"]
    worker -- "a job, a place in flight, the end of jobs" --> wq["io_wq: ends of reads and jobs"]
    worker -- "an area" --> load["Loads of the metadata areas"]
    tree -- "a place in flight" --> wq
    tree -- "an area" --> load
    wq -- "wait for nothing but the bio" --> low["Lower device"]
    load -- "their own reads" --> low
    worker -- "flushes, log, bitmaps, reads for parity" --> low
```

Two things keep the arrows from closing a circle. A read enters the tree of reads only once it needs nothing more of
the cache, so the worker never waits for a read that waits for it. And the areas a sync of the worker alone would let
go never run out: the worker syncs once half of them are busy, before it takes one more, which is a matter of counts
that lockdep cannot see. The parity pool has no arrow, as the worker empties it by itself, with write backs that need
no new parity entry. Covered by [`test_memory.py`](../../tests/test_memory.py):
`test_reads_and_jobs_in_flight_stay_under_the_limit`; [`test_stress.py`](../../tests/test_stress.py) (all);
[`test_metadata.py`](../../tests/test_metadata.py):
`test_the_driver_flushes_by_itself_when_half_the_areas_are_pinned`; and by the whole suite on the smallest pools with
the pseudo-locks of lockdep on. In the driver: `src/waits.h`: `dcorr_might_wait_completion`,
`dcorr_might_wait_worker`; `src/cache.c`: `cache_take_entry`; `src/parity.c`: `cache_stripes_ready`.

## The sync

```mermaid
sequenceDiagram
    participant Up as Flushes from above
    participant W as Worker
    participant Low as Lower device
    Up->>W: empty flush or FUA write
    W->>Low: write back every dirty entry, of data, then of parity
    W->>Low: recompute the stripes left marked for their resync
    W->>Low: flush
    Note over Low: the data and the parity written back are durable
    W->>Low: first copy of each block of the bitmap with new bits
    opt a block was written
        W->>Low: flush
    end
    Note over Low: a bit on the device means durable data
    W-->>Up: complete, with an error if an entry or a block failed
    W->>W: clear in the log the stripes waiting for nothing
    W->>Low: trailing metadata, zeros or the tombstone for chunks discarded
    W->>Low: second copy of the bitmap, first copy of the log
    opt anything was written
        W->>Low: flush
        W->>Low: second copy of the log with FUA
    end
    Note over Low: both copies durable before the next write back
    W->>W: the pin marks go, unless that flush failed
```

Covered by [`test_durability.py`](../../tests/test_durability.py) (all);
[`test_metadata.py`](../../tests/test_metadata.py): `test_the_trailing_copy_is_written_after_a_flush`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_bit_reaches_the_device_only_with_a_flush`,
`test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write`, `test_a_second_copy_that_fails_to_write_is_counted`;
[`test_crash.py`](../../tests/test_crash.py): `test_flushed_writes_survive_a_crash`.

The same sync runs for a barrier, when half the metadata areas are busy, and on a suspend. If the first flush
fails, the flushes from above fail and no trailing copy is written; the chunks written back stay pinned for the
next sync: [A failed flush of the lower device](#a-failed-flush-of-the-lower-device). If the last one fails, they stay
pinned too, and the next sync writes the trailing copies again
([D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds));
[`test_pin_marks.py`](../../tests/test_pin_marks.py): `test_a_write_back_after_a_refused_last_flush_takes_a_barrier`.

## The life of a stripe

What happens to a stripe between two writes from above, and what takes it back to a parity that matches its data?
The stripe S of 2 + 1, its data members A and B and its parity P, as in [the rules](PROTOCOL.md).

```mermaid
stateDiagram-v2
    [*] --> Matches
    Matches --> Dirty: a write from above to A
    Dirty --> Delta: read-modify-write of A
    Delta --> ParityDirty: the write of A succeeds
    ParityDirty --> Matches: P written back, then a sync
    Dirty --> Deferred: A deferred, D above 0
    Deferred --> Matches: the catch-up, then a sync
    Delta --> Marked: a write fails, old data fails its CRC
    ParityDirty --> Marked: P fails to write or its CRC
    Marked --> Matches: recomputed by a stripe operation
    Marked --> Stuck: more members fail than P covers
    Stuck --> Marked: a member written
    Matches: P matches A and B, nothing pending
    Dirty: A dirty in the cache
    Delta: the delta of A pending in the entry of P
    ParityDirty: the entry of P dirty
    Deferred: A on the device, its change in the parity of new data
    Marked: Marked for its resync
    Stuck: Stuck, its bit kept
```

Which way a write back goes is drawn [below](#which-way-a-write-back-goes); read-modify-write in [Read-modify-write
and the parity entry](#read-modify-write-and-the-parity-entry); the bit of S in the log, which every state but the
first keeps set, in [The log of dirty stripes](#the-log-of-dirty-stripes). The rules: [Only verified old
data](PROTOCOL.md#only-verified-old-data), [The delta after the write](PROTOCOL.md#the-delta-after-the-write), [The
old parity verified](PROTOCOL.md#the-old-parity-verified), [Recomputed, never repaired by a
delta](PROTOCOL.md#recomputed-never-repaired-by-a-delta). Covered by [`test_parity.py`](../../tests/test_parity.py)
(all) and [`test_defer.py`](../../tests/test_defer.py) (all).

## Which way a write back goes

Which way does the worker write back a member of a stripe? The choice is made for each stripe of a batch, and a batch
holds stripes that go one way only.

```mermaid
flowchart TD
    start(["A member of S to write back"]) --> marked{"S marked for its resync?"}
    marked -- yes --> stuck{"Stuck?"}
    stuck -- yes --> plain["Data alone, no parity"]
    stuck -- no --> op["Stripe operation: S recomputed"]
    marked -- no --> pool{"D above 0?"}
    pool -- no --> rmw["Read-modify-write"]
    pool -- yes --> may{"May S defer one more?"}
    may -- no --> has{"S has deferred members?"}
    has -- yes --> catch["Stripe operation: the catch-up"]
    has -- no --> rmw
    may -- yes --> room{"S has an entry of the parity of new data, or one is free?"}
    room -- yes --> defer["Deferred: data alone, its change in the parity of new data"]
    room -- no --> rmw
```

S may defer one more member while its deferred members, this one with them, are at most D, its group is not under
guard, and no parity entry of S holds anything, so that nothing but deferred write backs is in flight on it. The
rules: [Parity entries from a pool of their own](PROTOCOL.md#parity-entries-from-a-pool-of-their-own),
[Recomputed, never repaired by a delta](PROTOCOL.md#recomputed-never-repaired-by-a-delta). Covered by
[`test_parity.py`](../../tests/test_parity.py): `test_a_rewrite_over_old_data_that_fails_its_crc_recomputes_the_stripe`,
`test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
[`test_defer.py`](../../tests/test_defer.py) (all); [`test_cost.py`](../../tests/test_cost.py):
`test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members`. In the driver: `src/parity.c`:
`cache_stripe_kind`, `cache_write_back_stripes`.

## Read-modify-write and the parity entry

In what order does a read-modify-write of A update P, and what does a failure do?

```mermaid
sequenceDiagram
    participant W as Worker
    participant E as Entry of P
    participant Low as Lower device
    W->>E: taken from the parity pool
    W->>Low: read old A, check its CRC
    Note over W: zeros, no read, if the bit of A is clear
    W->>E: delta of A pending
    W->>Low: write A
    Low-->>W: written
    W->>E: delta added, entry dirty
    Note over W,Low: later, by age, at a flush or a pool short
    W->>Low: read old P, check its CRC
    W->>Low: write P plus the deltas
    Note over W,Low: a failure anywhere marks S, deltas dropped
```

The deltas of writes that come while P is written back gather in its entry for the next one, so many writes of
members cost one write of P. The rules: [Parity entries from a pool of their
own](PROTOCOL.md#parity-entries-from-a-pool-of-their-own), [Only verified old data](PROTOCOL.md#only-verified-old-data),
[The delta after the write](PROTOCOL.md#the-delta-after-the-write), [The old parity
verified](PROTOCOL.md#the-old-parity-verified), [Recomputed, never repaired by a
delta](PROTOCOL.md#recomputed-never-repaired-by-a-delta). Covered by [`test_parity.py`](../../tests/test_parity.py)
(all); [`test_cost.py`](../../tests/test_cost.py): `test_a_rewrite_reads_its_old_data_and_the_old_parity_only`,
`test_the_deltas_of_many_writes_go_into_one_write_of_each_parity`. In the driver: `src/parity.c`:
`cache_write_back_rmw`, `cache_parity_settle`, `cache_write_back_parity`, `cache_finish_parity`.

## The stripe operation

How does a stripe operation compute the whole parity of S, and what if a member fails? The same operation is the
resync of a stripe marked and the catch-up of deferred parity, and takes with it the members of S due to be written
back.

```mermaid
sequenceDiagram
    participant W as Worker
    participant E as Entry of P
    participant Low as Lower device
    Note over W: waits until nothing of S is in flight
    W->>E: taken from the parity pool
    W->>Low: read B, check its CRC
    Note over W: A from the cache, a deferred member from the parity of new data
    alt B fails, a resync or a catch-up
        W->>Low: B rebuilt from P, written in place
    else B cannot be rebuilt
        Note over W: S stuck, its data written back alone
    end
    W->>E: P computed whole
    W->>Low: write A
    W->>Low: write P
    Note over W: S no longer marked, parity of new data given back
```

Read-modify-write of a member of S waits for the stripe operation, and the stripe operation for every write back of
S, so no delta lands on a parity computed whole. The rules: [Alone on its stripe](PROTOCOL.md#alone-on-its-stripe),
[Only verified members](PROTOCOL.md#only-verified-members), [A stripe that cannot be
recomputed](PROTOCOL.md#a-stripe-that-cannot-be-recomputed). Covered by [`test_parity.py`](../../tests/test_parity.py):
`test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write`,
`test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`;
[`test_rebuild.py`](../../tests/test_rebuild.py): `test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place`,
`test_a_resync_rebuilds_a_member_only_where_both_copies_of_the_crc_accept`. In the driver: `src/parity.c`:
`cache_stripes_ready`, `cache_stripe_compute`, `cache_write_back_op`, `cache_write_back_plain`.

## Deferred parity and the catch-up

What does a deferred write of A leave behind, and how is S caught up? S of 2 + 1 with D = 1.

```mermaid
sequenceDiagram
    participant W as Worker
    participant N as Parity of new data
    participant Low as Lower device
    W->>Low: bit of S set, log with FUA
    W->>N: the change of A
    W->>Low: write A alone, no read
    Note over Low: P still encodes old A: B keeps m - D
    opt A written again
        W->>Low: read A, check its CRC
        W->>N: the old value of A out, the new in
        W->>Low: write A
    end
    Note over W: idle, pool half full, or a suspend
    W->>Low: catch-up: read B
    W->>N: A taken from it, not read
    W->>Low: write P
    W->>N: given back
```

The catch-up runs the oldest stripe first, with the neighbours that have deferred members too; at once for the
stripes of a group gone under guard, where an error put D to 0, and for those over a D lowered. A write back that
would take S over D goes by the catch-up. The rules: [At most D deferred members](PROTOCOL.md#at-most-d-deferred-members),
[The catch-up from the parity of new data](PROTOCOL.md#the-catch-up-from-the-parity-of-new-data), [A deferred member
read before it is written again](PROTOCOL.md#a-deferred-member-read-before-it-is-written-again), [Every deferred
stripe caught up](PROTOCOL.md#every-deferred-stripe-caught-up). Covered by [`test_defer.py`](../../tests/test_defer.py)
(all); [`test_cost.py`](../../tests/test_cost.py):
`test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members`,
`test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members`. In the driver: `src/parity.c`:
`cache_stripe_kind`, `cache_write_back_defer`, `cache_catch_up`, `cache_catch_up_first`.

## The log of dirty stripes

When is the bit of a stripe set and cleared in the log, and what does a crash find? The stripe S of 2 + 1, its data
members A and B and its parity P, as in [the rules](PROTOCOL.md).

```mermaid
stateDiagram-v2
    [*] --> Clear
    Clear --> SetInRam: a write back to S is due
    SetInRam --> Set: the block of the log written with FUA
    Set --> Set: write backs of A, B and P
    Set --> Clear: a sync, S waiting for nothing
    Set --> Marked: crash, then the first resume
    Set --> Marked: a write back fails
    Clear --> Clear: crash: P matches A and B
    SetInRam --> Clear: crash: nothing of S was written
    Marked --> Set: S recomputed
    Marked --> Stuck: a member fails, beyond the parity
    Stuck --> Marked: a member written
    Clear: Clear, on the device too
    SetInRam: Set in RAM only
    Set: Set on the device
    Marked: Marked for its resync
    Stuck: Stuck, its bit kept
```

The rules: [The bit before the write](PROTOCOL.md#the-bit-before-the-write), [The clear after the
parity](PROTOCOL.md#the-clear-after-the-parity), [The resync at the first resume](PROTOCOL.md#the-resync-at-the-first-resume).
Covered by [`test_log.py`](../../tests/test_log.py) (all) and [`test_crash.py`](../../tests/test_crash.py):
`test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`,
`test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`. In the driver: `src/stripe_log.c`:
`stripe_log_set`, `stripe_log_clear`; `src/parity.c`: `cache_clear_log`, `cache_resync_logged`.

## A failed flush of the lower device

```mermaid
sequenceDiagram
    participant W as Worker
    participant M as Metadata in RAM
    participant Low as Lower device
    W->>Low: write back of chunk A, version 2: leading copy with FUA, then the data
    W->>M: A written since the flush, its area pinned
    W->>Low: flush
    Low-->>W: fails
    Note over M: the area stays pinned, A still counts as written since the flush
    W->>W: next write back of A, version 3: a barrier first
    W->>Low: flush
    alt the flush fails again
        Low-->>W: fails
        W->>W: the write back is given up, A keeps version 3 in RAM, the flushes fail
    else the flush succeeds
        Low-->>W: done, version 2 durable
        W->>Low: the trailing copy of A takes version 2, then leading version 3 and the data
    end
```

Covered by [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_chunk_written_back_again_after_a_failed_flush_takes_a_barrier`, a barrier with a failed flush between the
two write backs as with none, and `test_a_chunk_whose_barrier_fails_is_not_written_back`.

## A crash between the two copies

What a sector holds after a crash at each point of a write back of new data over old, and what reads.

```mermaid
stateDiagram-v2
    direction LR
    steady: data old, leading old, trailing old
    leadnew: data old, leading NEW, trailing old
    datanew: data NEW, leading NEW, trailing old
    settled: data NEW, leading NEW, trailing NEW
    [*] --> steady
    steady --> leadnew: leading metadata block with FUA
    leadnew --> datanew: data written, flush
    datanew --> settled: trailing copy after the flush
    note right of leadnew: old data matches the trailing copy, reads old
    note right of datanew: new data matches the leading copy, reads new
```

A crash in any state leaves each sector readable, as old or new. A crash in the middle states together with a
lost sector of the copy that matches fails the chunk while the sector does not read, by decision, and a write of a
neighbour does not make it permanent: [A metadata block rebuilt from one copy](#a-metadata-block-rebuilt-from-one-copy). A crash after the flush from
above and before the trailing copy leaves the state with the new data; the first read of it, which matches only
the leading copy, hands the chunk to the worker to settle, see [The read path](#the-read-path).

Covered by [`test_crash.py`](../../tests/test_crash.py): `test_a_write_cut_between_data_and_metadata_reads_old_or_new`,
`test_chunks_of_a_region_cut_between_flushes_read_old_or_new_each`, `test_ext4_survives_a_crash_after_each_fsync`,
`test_ext4_survives_a_crash_at_any_flush`.

## Before a write back: barrier and settle

```mermaid
flowchart TD
    start(["Street gathered for write back"]) --> since{"A chunk of it written back since the last flush?"}
    since -- yes --> barrier["Barrier, once for the street: wait for the jobs, sync"]
    since -- no --> clear{"A bit of one clear while a clear of a discard is not yet synced?"}
    clear -- yes --> barrier
    clear -- no --> unwritten
    barrier --> unwritten{"For each chunk: its bit clear?"}
    unwritten -- "yes, and the clears are synced" --> whole["First write back: whole chunk, zeros around the data, no settle"]
    unwritten -- no --> differ{"Copies differ in the sectors to write?"}
    unwritten -- "yes, but the sync failed: settled as written" --> differ
    differ -- no --> jobs(["Send the job of the street"])
    differ -- yes --> settle["Settle: read the chunk"]
    settle --> match{"Each such sector matches"}
    match -- "the leading copy" --> fua["Write that CRC into the trailing copy with FUA"]
    match -- "the trailing copy" --> jobs
    match -- "neither" --> count["Count a mismatch, leave it visible"]
    fua --> jobs
    count --> jobs
    whole --> jobs
```

Covered by [`test_crash.py`](../../tests/test_crash.py):
`test_a_chunk_written_back_twice_between_flushes_reads_one_of_its_versions`,
`test_a_second_crash_after_one_between_the_copies`, `test_first_writes_cut_anywhere_read_zeros_or_new`,
`test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new`;
[`test_corruption.py`](../../tests/test_corruption.py): `test_a_sector_whose_copies_differ_is_read_before_it_is_written`,
`test_only_the_sectors_written_are_read_first`, `test_a_sector_matching_neither_copy_is_counted_before_it_is_written`;
[`test_discard.py`](../../tests/test_discard.py): `test_a_write_after_a_discard_is_written_whole_after_a_barrier`,
`test_a_second_write_after_a_flushed_discard_needs_no_barrier`.

## The bitmap: choosing a copy of a block

```mermaid
flowchart TD
    start(["First resume: both copies of a block read"]) --> lv{"Leading copy valid? CRC from the salt, group, index, role"}
    lv -- yes --> both{"Trailing copy valid too?"}
    lv -- no --> tv{"Trailing copy valid?"}
    both -- yes --> newer["Take the one with the larger generation; an older one is rewritten with the next flush"]
    both -- no --> single["Take the leading one, repair the other with the next flush"]
    tv -- yes --> single2["Take the trailing one, repair the other with the next flush"]
    tv -- no --> ro["Read only range: chunks read as written, CRC decides, writes and discards fail"]
```

Covered by [`test_bitmap.py`](../../tests/test_bitmap.py): `test_one_damaged_copy_is_covered_and_repaired`,
`test_the_copy_with_the_larger_generation_is_taken`, `test_a_block_of_another_place_or_device_is_not_taken`,
`test_a_block_invalid_in_both_copies_makes_its_range_read_only`, `test_a_discard_touching_a_read_only_block_fails_whole`,
`test_a_reload_keeps_the_bits_the_old_table_sets`; [`test_lost_writes.py`](../../tests/test_lost_writes.py):
`test_a_lost_copy_of_a_block_of_the_bitmap_is_covered_by_the_other`, and for the older copy rewritten
`test_an_older_copy_is_rewritten_before_the_newer_is_lost`. A chunk discarded or zeroed before fails its CRC in a
read only range, see [Discard and its trap](#discard-and-its-trap).

## Discard and its trap

```mermaid
sequenceDiagram
    participant Up as Layer above
    participant Map as dcorr_map
    participant W as Worker
    participant Low as Lower device
    Up->>Map: discard
    alt no whole chunk
        Map-->>Up: complete at once
    else touches a read only range
        Map-->>Up: error
    else
        Map->>W: queue it
        W->>W: wait for the write backs in flight
        W->>Low: the dirty parity entries of the stripes of the chunks written, as the mark drops them (D51)
        W->>Low: the stripes of the chunks written set in the log, FUA, waited for
        alt the log failed to write
            W-->>Up: error, nothing dropped nor cleared from there on
        else
            W->>W: in one hold of the lock - drop the entries of its whole chunks, clear their bits, count a clear, mark their stripes for the resync
            W->>W: mark the chunks whose bit was set in the area of their region, pinned
            W-->>Up: complete - nothing but the parity entries and the log written below
        end
    end
    Note over Low: the bit is still set on the device until the next sync
    Up->>Map: flush
    W->>Low: sync - flush, first copies of the bitmap, flush
    W->>Low: zeros into the entries of the marked chunks, or the tombstone while the parity of their stripe may still encode them
    Note over Low: no data matches the entries: in a read only range the chunk fails its CRC
    W->>Low: a later sync, once the stripe is recomputed - zeros in place of the tombstone
    Up->>Map: write to a discarded chunk
    W->>W: first write back while a clear is not synced
    W->>Low: barrier - sync, the cleared bit reaches the device
    W->>Low: whole chunk, leading copy with FUA, then the data
    Note over Low: a crash now reads zeros, never a chunk that matches neither copy
```

Covered by [`test_discard.py`](../../tests/test_discard.py) (all); [`test_crash.py`](../../tests/test_crash.py):
`test_a_discard_cut_anywhere_reads_old_or_zeros`, `test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new`,
`test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows`; [`test_log.py`](../../tests/test_log.py):
`test_a_discard_logs_the_stripes_of_the_members_written_alone`,
`test_a_discard_whose_write_of_the_log_fails_clears_nothing_more`;
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_discard_touching_a_read_only_block_fails_whole`,
`test_a_zeroed_chunk_in_a_read_only_block_never_reads_its_old_data`; [`test_rebuild.py`](../../tests/test_rebuild.py):
`test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes`,
`test_the_tombstones_go_once_the_stripe_has_no_data_left`; [`test_fresh.py`](../../tests/test_fresh.py):
`test_a_lost_write_beside_a_discard_of_another_member`. The rules: [A discard marks its stripe, after the
log](PROTOCOL.md#a-discard-marks-its-stripe-after-the-log), [A discard after the parity
entries](PROTOCOL.md#a-discard-after-the-parity-entries), [The tombstone until the parity
follows](PROTOCOL.md#the-tombstone-until-the-parity-follows). In the driver: `src/cache.c`: `cache_discard_part`,
`cache_discard_parity`;
`src/parity.c`: `cache_tomb`, `cache_zero_tombs`.

## Write zeroes

```mermaid
flowchart TD
    wz(["Write zeroes over sectors 3 of chunk 4 to 5 of chunk 7"]) --> offered{"Has the lower device write zeroes?"}
    offered -- no --> writes["not offered: the kernel writes zero pages, ordinary writes through the cache"]
    offered -- yes --> ro{"Touches a read only range?"}
    ro -- yes --> fail["refused"]
    ro -- no --> ends["partial chunks 4 and 7: zeros written into their entries, as a write"]
    ends --> whole["whole chunks 5 and 6: to the worker as a discard, stripes set in the log, entries dropped, bits cleared"]
    whole --> done["completed; zeros read from the cache and without a read below"]
    done --> durable["durable after the next flush, as a write"]
```

Covered by [`test_discard.py`](../../tests/test_discard.py): `test_the_device_offers_discard_in_chunks_and_write_zeroes`,
`test_write_zeroes_reads_zeros_and_keeps_the_neighbours`, `test_write_zeroes_survives_recreating_the_device`,
`test_write_zeroes_over_data_in_the_cache`, `test_blkdiscard_z_zeroes_through_write_zeroes`,
`test_write_zeroes_inside_one_chunk_zeroes_only_its_sectors`,
`test_a_read_during_a_discard_never_returns_data_older_than_the_last_write`; [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_write_zeroes_is_not_offered_over_a_lower_device_without_it`.

## Failures of the lower device

```mermaid
flowchart LR
    subgraph reads["A read fails"]
        rd["data sector"] --> rdo["rebuilt from its stripe and written in place; else only the bios over it fail"]
        rm1["metadata block, one copy"] --> rm1o["taken from the other copy, warned; checked before it is written over"]
        rm2["metadata block, both copies"] --> rm2o["its 64 chunks fail, reads and writes"]
    end
    subgraph writes["A write fails"]
        wd["write back"] --> wdo["entry FAILED, data kept, flushes fail, retried"]
        wf["every write back"] --> wfo["cache fills with failed entries, new writes refused, reads go on"]
        wt["trailing metadata"] --> wto["counted, the leading copy carries on"]
        wb["first copy of a bitmap block"] --> wbo["the flush fails, the block stays dirty"]
    end
    subgraph parity["Parity and the log"]
        wp["write back of parity, old data or old parity fails its read or CRC"] --> wpo["the stripe marked, its deltas dropped, recomputed"]
        wl["first copy of a block of the log"] --> wlo["its write backs kept in RAM, the flushes fail"]
        any["any error of a group"] --> anyo["the group under guard: D = 0 there"]
    end
```

Covered by [`test_lower_errors.py`](../../tests/test_lower_errors.py) (all);
[`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write`,
`test_a_second_copy_that_fails_to_write_is_counted`; [`test_parity.py`](../../tests/test_parity.py):
`test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush`, `test_a_failed_write_of_data_drops_its_delta`;
[`test_log.py`](../../tests/test_log.py): `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram`;
[`test_defer.py`](../../tests/test_defer.py): `test_an_error_puts_its_group_under_guard_until_the_table_is_replaced`.
A metadata block failed in one copy after a crash: [A
metadata block rebuilt from one copy](#a-metadata-block-rebuilt-from-one-copy); a failed flush: [A failed
flush of the lower device](#a-failed-flush-of-the-lower-device).

## A metadata block rebuilt from one copy

```mermaid
flowchart TD
    load["A copy of a metadata block fails to read: filled in RAM from the other, marked filled"] --> due["A write of the block from RAM is due: leading by a write back, trailing by a sync or a settle"]
    due --> again{"The failed copy reads again?"}
    again -- yes --> take["Taken into RAM, the block written as usual"]
    again -- no --> check["Each chunk of the block read and compared with the copy that reads"]
    check --> match{"All match? Left out: what the write covers, chunks written since the flush, never written"}
    match -- yes --> wr["The block written from RAM"]
    match -- no --> which{"Which copy?"}
    which -- leading --> fail["The write back fails, its entry kept; the neighbours wait until the block reads or the chunk is rewritten whole"]
    which -- trailing --> skip["The trailing block left, counted in trail_errors"]
```

After a crash in a write back the copies of a chunk differ and its data matches only one of them; if that copy
fails to read, writing the block from RAM would put the other CRC on the device and fail the chunk for good.
Covered by [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_a_block_rebuilt_from_one_copy_keeps_its_neighbours_readable`, with the leading copy failed after a crash
after the data, the write back of a neighbour failing until the block heals; with the trailing copy failed after
a crash before the data, the neighbour written and the trailing block left; with the copies equal, and with the
failed copy reading again, the neighbour written.

## Every error is a signal

```mermaid
flowchart LR
    err(["An error: a failed read, write back or flush, a CRC mismatch, metadata or bitmap"]) --> cnt["its counter in dmsetup status grows"]
    err --> log["a line in the kernel log: the name from dmsetup, the logical sector; rate limited for each place in the code of each device"]
    err --> first{"The first since the table was created?"}
    first -- yes --> ev["a work item raises a device mapper event"]
    ev --> wait["dmsetup wait, dmeventd: the user reads the counters and moves the data off"]
    first -- no --> none["no event"]
```

Covered by [`test_lower_errors.py`](../../tests/test_lower_errors.py):
`test_the_first_error_raises_one_device_mapper_event`, `test_a_failed_read_is_counted_and_logged_with_the_device`,
`test_a_failed_metadata_read_is_counted_in_blocks`, `test_a_failed_flush_is_counted`,
`test_failed_write_is_reported`; [`test_corruption.py`](../../tests/test_corruption.py):
`test_every_damaged_sector_of_a_read_is_counted_and_logged`,
`test_a_flood_of_mismatches_is_counted_whole_and_logged_rate_limited`,
`test_a_flood_on_one_device_does_not_hide_the_errors_of_another`.

## Lost writes

A write acknowledged by the lower device and never on its medium.

```mermaid
flowchart TD
    lost(["A write back, partly lost"]) --> what{"What was lost?"}
    what -- "data of a rewrite" --> a1["Until the sync the chunk is fresh: only the leading copy, with the new CRC, counts (D51)"]
    a1 --> a2["The old data fails it at the first read, the new is rebuilt from the parity and written in place"]
    what -- "data of a first write" --> b1["Rebuilt at once: zeros below match neither copy, through the seed"]
    what -- "the leading metadata block" --> c1["The trailing copy covers it, the next write back settles it"]
    what -- "the trailing metadata block, or a crash before it" --> t1["The old CRC stays until the chunk is read or written back; a read of the new data settles it, and the old data put back fails and is rebuilt"]
    what -- "one copy of a bitmap block" --> d1["The other copy, of the newer generation, is taken"]
    what -- "data and both metadata copies" --> e1["The old data passes once the table is replaced: the blind spot, for the scrub of the correction stage"]
```

Covered by [`test_lost_writes.py`](../../tests/test_lost_writes.py) (all) and [`test_fresh.py`](../../tests/test_fresh.py) (all); the seed by
[`test_corruption.py`](../../tests/test_corruption.py): `test_zeroed_chunk_is_detected`,
`test_chunk_copied_elsewhere_is_detected`, `test_sectors_swapped_inside_a_chunk_with_their_crcs_are_detected`,
`test_a_zeroed_region_with_its_chunks_written_is_rebuilt`, `test_a_region_shifted_whole_with_its_metadata_is_rebuilt`,
`test_a_chunk_from_another_device_is_detected`.
