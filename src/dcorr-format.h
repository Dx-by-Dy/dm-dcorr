/* SPDX-License-Identifier: GPL-2.0 */
/*
 * The on-disk format of dm-dcorr, shared by the driver and by dcorrsetup in
 * userspace. Only <linux/types.h> is used, and every function is plain
 * arithmetic, so both compute the same layout from the same code; the tests
 * keep a copy of their own in tests/harness.py to check it.
 *
 * The lower device is a sequence of groups of one size, a power of two from
 * DCORR_MIN_GROUP_SECTORS to DCORR_MAX_GROUP_SECTORS:
 *
 *   [group 0 | group 1 | ... | group G - 1 | unused]
 *   group: [header, 1 MiB | regions 0 .. c * L - 1 | unused]
 *
 * The regions of a group are cut into c columns of L whole regions each, see
 * dcorr_layout_compute: L is the smallest number for which a region of the
 * largest size that fits holds at most DCORR_MAX_REGION_CHUNKS slots, R. The
 * rest of the group stays unused. The last group may be short: the same header
 * and c columns of as many whole regions of the same size as fit, or, if not
 * one each, the tail of the device is not used. There is no short region. A
 * region is
 *
 *   [trailing copy of the metadata of region i - 1 | leading copy of region i | slots of region i]
 *
 * The trailing copy of the last region of a group goes into the first region
 * of the same group. A region holds R slots of a chunk each, and a copy of its
 * metadata the entries of its slots in order, in metadata blocks of
 * DCORR_CHUNKS_PER_METADATA_BLOCK slots; the last block of a copy is padded if
 * R is not a multiple of that. Everything on the lower device starts at a
 * border of 4 KiB.
 *
 * The header of group g holds a full copy of the superblock with the number of
 * the group, the leading copy of the bitmap of written chunks of group g, the
 * trailing copy of the one of group g - 1 (the last group for group 0), and the
 * same two copies of the bitmap of dirty stripes, a bit for each of the L * R
 * stripes of a group, zeroed by the format until the correction stage defines
 * them:
 *
 *   [superblock | leading bitmap of g | trailing bitmap of g - 1 | dirty stripes, leading, trailing | reserved]
 *
 * The first c - m columns of a group hold the data; the last m are kept for
 * parity and are outside the capacity. So a region holds data only or parity
 * only. The c regions of one index in their columns, one in each, are a band:
 * its slots of one index are the members of a stripe. The logical chunks of the
 * device on top fill group 0, then group 1, and so on; in a group band by band,
 * and in a band unit by unit (D45): a region is cut into interleave units of u
 * slots from its start, the last one shorter, R mod u, and u at least R makes
 * the whole region one unit; the logical chunks fill unit j of data column 0,
 * then unit j of column 1, up to column k - 1, then unit j + 1. So the k units
 * of one index hold whole stripes, and a unit never crosses a region.
 *
 * c and m are chosen at the format, in the ranges below, and kept in the
 * superblock. Version 1 accepts only the other values below; the superblock
 * holds them all, so that a later version can change them.
 */
#ifndef DCORR_FORMAT_H
#define DCORR_FORMAT_H

#include <linux/types.h>

#define DCORR_SECTOR_SIZE 512

/// @brief Data sectors of a chunk, the unit of the cache, of the metadata and of the bitmap
#define DCORR_CHUNK_SECTORS 8

/// @brief Bytes of metadata of one chunk: a CRC of each of its sectors
/// @details
/// Each CRC is crc64_be, as an le64, over the salt of the superblock, the
/// logical sector as le64, then the 512 bytes of the sector, so that it depends
/// on the place of the sector and on the device. A slot of a parity column has
/// no logical sector: its CRC takes the sector of the lower device instead.
/// It holds the parity of its stripe, Reed-Solomon over GF(2^8) with a Cauchy
/// matrix, see src/gf.h; a slot whose bit in the bitmap of written chunks is
/// clear counts as zeros.
#define DCORR_METADATA_ENTRY_BYTES 64

/// @brief The tombstone: the CRC of each sector of the entry of a chunk discarded while the parity of its stripe may
/// still encode its data (D44)
/// @details
/// As an le64, as any CRC. Like zeros, which the format leaves and a discard
/// writes otherwise, it matches no data, as the CRC of a sector starts from
/// the salt; it tells a rebuild in that stripe that the data below may still
/// be what the parity encodes. It is replaced by zeros once the parity
/// recomputed is durable, or the stripe has no data left; one left is safe.
#define DCORR_METADATA_TOMBSTONE 0xC1A0DE5ADEADDA7AULL

/// @brief Sectors of a metadata block, the unit in which the metadata is read and written: 4 KiB
/// @details
/// So a lower device with logical blocks of 4 KiB takes it. An entry never
/// crosses a sector, so a write of a block torn at the border of a sector at a
/// power fault leaves each entry in it old or new.
#define DCORR_METADATA_BLOCK_SECTORS 8

/// @brief Chunks whose metadata shares one metadata block
#define DCORR_CHUNKS_PER_METADATA_BLOCK (DCORR_METADATA_BLOCK_SECTORS * DCORR_SECTOR_SIZE / DCORR_METADATA_ENTRY_BYTES)

/// @brief The most slots of a chunk in a region, R; the driver keeps the metadata of a region of this size in RAM
#define DCORR_MAX_REGION_CHUNKS 1024

/// @brief The range of the interleave unit u, in slots, and its default: two metadata blocks, the longest street
#define DCORR_MIN_INTERLEAVE_CHUNKS 1
#define DCORR_MAX_INTERLEAVE_CHUNKS DCORR_MAX_REGION_CHUNKS
#define DCORR_DEFAULT_INTERLEAVE_CHUNKS 128

/// @brief Metadata blocks of one copy of the metadata of a region of the largest size
#define DCORR_MAX_REGION_METADATA_BLOCKS (DCORR_MAX_REGION_CHUNKS / DCORR_CHUNKS_PER_METADATA_BLOCK)

/// @brief The range of the columns of a group, c; at least one of them is kept for parity, and one for data
#define DCORR_MIN_COLUMNS 3
#define DCORR_MAX_COLUMNS 64

/// @brief Columns of a group, and those of them kept for parity, unless the format is told otherwise
#define DCORR_DEFAULT_COLUMNS 32
#define DCORR_DEFAULT_PARITY_COLUMNS 2

/// @brief Sectors of the superblock, the first thing of the header of a group
#define DCORR_SUPERBLOCK_SECTORS 8
#define DCORR_SUPERBLOCK_BYTES (DCORR_SUPERBLOCK_SECTORS * DCORR_SECTOR_SIZE)

/// @brief Sectors of a block of a bitmap
#define DCORR_BITMAP_BLOCK_SECTORS 8
#define DCORR_BITMAP_BLOCK_BYTES (DCORR_BITMAP_BLOCK_SECTORS * DCORR_SECTOR_SIZE)
#define DCORR_BITMAP_HEADER_BYTES 32

/// @brief Slots one block of the bitmap of written chunks covers, a bit each
#define DCORR_BITMAP_BLOCK_BITS ((DCORR_BITMAP_BLOCK_BYTES - DCORR_BITMAP_HEADER_BYTES) * 8)

/// @brief Sectors of the header of a group, fixed: 1 MiB, so that it starts and ends at a boundary of 1 MiB,
/// with room for later versions
#define DCORR_GROUP_HEADER_SECTORS 2048

/// @brief The sizes of a group: powers of two from 16 MiB to 4 GiB
#define DCORR_MIN_GROUP_SECTORS (16ULL << 11)
#define DCORR_MAX_GROUP_SECTORS (4ULL << 21)
#define DCORR_DEFAULT_GROUP_SECTORS (1ULL << 21)

/// @brief Fewer groups would leave the superblock and the bitmap in one copy
#define DCORR_MIN_GROUPS 2

#define DCORR_MAGIC "dm-dcorr"
#define DCORR_MAGIC_BYTES 8
#define DCORR_VERSION 1

/// @brief The roles of a block of a bitmap
enum dcorr_bitmap_role
{
    /// @brief In the header of the group it covers
    DCORR_BITMAP_LEAD,
    /// @brief In the header of the next group
    DCORR_BITMAP_TRAIL,
    /// @brief A block of the bitmap of dirty stripes in the header of the group it covers
    DCORR_DIRTY_LEAD,
    /// @brief A block of the bitmap of dirty stripes in the header of the next group
    DCORR_DIRTY_TRAIL,
};

/// @brief The superblock, at the start of the header of each group
/// @details
/// Little endian. The CRC is crc64_be with a zero seed over the whole
/// superblock with the field crc zeroed. Everything but group and crc is the
/// same in every copy.
struct dcorr_superblock
{
    __u8 magic[DCORR_MAGIC_BYTES];
    __le32 version;
    /// @brief The number of the group whose header holds this copy
    __le32 group;
    /// @brief The copy with the larger one wins; 1 after dcorrsetup format
    __le64 generation;
    /// @brief None defined yet, must be 0
    __le64 flags;
    __u8 uuid[16];
    /// @brief Random, mixed into the CRCs of the data and of the bitmaps
    __u8 salt[16];
    /// @brief The size of the lower device it was formatted for
    __le64 lower_sectors;
    /// @brief The size of the device on top, in logical sectors
    __le64 capacity;
    __le32 chunk_sectors;
    __le32 region_chunks;
    __le32 metadata_entry_bytes;
    __le32 bitmap_block_bits;
    __le32 columns;
    __le32 parity_columns;
    __le64 header_sectors;
    __le64 group_sectors;
    __le64 groups;
    /// @brief Regions of a group, and of the last one, which may be short
    __le64 group_regions;
    __le64 last_group_regions;
    /// @brief Blocks of one copy of the bitmap of written chunks of a group
    __le64 bitmap_blocks;
    /// @brief Blocks of one copy of the bitmap of dirty stripes of a group
    __le64 dirty_blocks;
    /// @brief The interleave unit u, in slots, chosen at the format (D45)
    __le64 interleave_chunks;
    __le64 crc;
    __u8 reserved[DCORR_SUPERBLOCK_BYTES - 176];
};

_Static_assert(sizeof(struct dcorr_superblock) == DCORR_SUPERBLOCK_BYTES, "the superblock is one block of 4 KiB");

/// @brief A block of the bitmap of written chunks, or of the bitmap of dirty stripes
/// @details
/// Little endian. Bit i of bits, bits[i / 8] >> (i % 8), is the slot
/// index * DCORR_BITMAP_BLOCK_BITS + i of the group, or in the bitmap of dirty
/// stripes the stripe of that offset in a column of the group. The CRC is crc64_be
/// started from zero over the salt of the device, then over the whole block
/// with the field crc zeroed, so that a block of another device does not pass.
struct dcorr_bitmap_block
{
    __le64 crc;
    __le64 generation;
    /// @brief The group whose slots it covers
    __le64 group;
    /// @brief The number of the block in its copy of the bitmap
    __le32 index;
    /// @brief enum dcorr_bitmap_role
    __le32 role;
    __u8 bits[DCORR_BITMAP_BLOCK_BITS / 8];
};

_Static_assert(sizeof(struct dcorr_bitmap_block) == DCORR_BITMAP_BLOCK_BYTES, "a block of the bitmap is 4 KiB");

_Static_assert(DCORR_SECTOR_SIZE % DCORR_METADATA_ENTRY_BYTES == 0, "an entry must not cross a sector");
_Static_assert(DCORR_MAX_REGION_CHUNKS % DCORR_CHUNKS_PER_METADATA_BLOCK == 0,
               "the metadata of a region of the largest size must fill its blocks");

/// @brief Metadata blocks of one copy of the metadata of a region of R slots, the last one padded
static inline __u32 dcorr_region_metadata_blocks(__u32 region_chunks)
{
    return (region_chunks + DCORR_CHUNKS_PER_METADATA_BLOCK - 1) / DCORR_CHUNKS_PER_METADATA_BLOCK;
}

/// @brief Sectors of a region of R slots on the lower device: two copies of metadata, then the slots
static inline __u64 dcorr_region_sectors(__u32 region_chunks)
{
    return 2 * dcorr_region_metadata_blocks(region_chunks) * DCORR_METADATA_BLOCK_SECTORS +
           (__u64)region_chunks * DCORR_CHUNK_SECTORS;
}

/// @brief The most slots of a region that fits in this many sectors, its metadata with it; 0 if none fits
static inline __u32 dcorr_region_chunks_in(__u64 sectors)
{
    // A full metadata block of each copy and its chunks take a fixed number of sectors.
    const __u64 full = 2 * DCORR_METADATA_BLOCK_SECTORS + DCORR_CHUNKS_PER_METADATA_BLOCK * DCORR_CHUNK_SECTORS;
    __u64 blocks = sectors / full;
    __u64 rest = sectors % full;

    if (rest > 2 * DCORR_METADATA_BLOCK_SECTORS)
        return (__u32)(blocks * DCORR_CHUNKS_PER_METADATA_BLOCK +
                       (rest - 2 * DCORR_METADATA_BLOCK_SECTORS) / DCORR_CHUNK_SECTORS);
    return (__u32)(blocks * DCORR_CHUNKS_PER_METADATA_BLOCK);
}

/// @brief Where everything lies on a lower device of a given size
struct dcorr_layout
{
    __u64 lower_sectors;
    __u64 group_sectors;
    /// @brief Groups, the last of which may be short
    __u64 groups;
    /// @brief Columns of a group, c, and those of them kept for parity, m
    __u32 columns;
    __u32 parity_columns;
    /// @brief Slots of a region, R
    __u32 region_chunks;
    /// @brief Metadata blocks of one copy of the metadata of a region, the last one padded
    __u32 region_metadata_blocks;
    /// @brief Sectors of one copy of the metadata of a region
    __u64 region_metadata_sectors;
    /// @brief Sectors of a whole region
    __u64 region_sectors;
    /// @brief Regions of a column of a group that is not short, L
    __u64 column_regions;
    /// @brief Regions of a group that is not short, c * L
    __u64 group_regions;
    /// @brief Regions of the last group, group_regions if it is not short
    __u64 last_group_regions;
    /// @brief Logical sectors of a group that is not short
    __u64 group_capacity;
    /// @brief Logical sectors of the device on top
    __u64 capacity;
    /// @brief Blocks of one copy of the bitmap of written chunks of a group
    __u64 bitmap_blocks;
    /// @brief Blocks of one copy of the bitmap of dirty stripes of a group, a bit for each of its L * R stripes
    __u64 dirty_blocks;
    /// @brief The interleave unit u as the superblock gives it
    __u32 interleave_chunks;
    /// @brief Slots of a whole interleave unit of a region, U = min(u, R)
    __u32 unit_chunks;
};

/// @brief Whether an interleave unit u is in its range
static inline int dcorr_interleave_valid(__u64 chunks)
{
    return chunks >= DCORR_MIN_INTERLEAVE_CHUNKS && chunks <= DCORR_MAX_INTERLEAVE_CHUNKS;
}

/// @brief Whether a size of a group is one of the list
static inline int dcorr_group_size_valid(__u64 sectors)
{
    return sectors >= DCORR_MIN_GROUP_SECTORS && sectors <= DCORR_MAX_GROUP_SECTORS && !(sectors & (sectors - 1));
}

/// @brief Whether c columns, m of them for parity, are in the ranges: c from DCORR_MIN_COLUMNS to
/// DCORR_MAX_COLUMNS, m at least 1 and k = c - m at least 1
static inline int dcorr_columns_valid(__u32 columns, __u32 parity_columns)
{
    return columns >= DCORR_MIN_COLUMNS && columns <= DCORR_MAX_COLUMNS && parity_columns >= 1 &&
           parity_columns < columns;
}

/// @brief Sectors of a group, or of a short last one, left for its regions after its header
static inline __u64 dcorr_group_room(__u64 sectors)
{
    return sectors > DCORR_GROUP_HEADER_SECTORS ? sectors - DCORR_GROUP_HEADER_SECTORS : 0;
}

/// @brief Blocks of one copy of the bitmap of written chunks of a group of this many slots
static inline __u64 dcorr_bitmap_blocks(__u64 slots)
{
    return (slots + DCORR_BITMAP_BLOCK_BITS - 1) / DCORR_BITMAP_BLOCK_BITS;
}

static inline __u64 dcorr_header_used_sectors(const struct dcorr_layout *layout);

/// @brief Computes the layout of a lower device
/// @details
/// The size of a region comes from the size of a group and c: the regions of a
/// group are c columns of L regions, L the smallest number for which a region
/// of the largest size that fits holds at most DCORR_MAX_REGION_CHUNKS slots.
/// So the regions are as large as the driver allows, and the trailing copy of
/// the metadata of a region as far from the leading one.
/// @param lower_sectors  Size of the lower device
/// @param group_sectors  Size of a group, one of the list
/// @param columns        Columns of a group, c
/// @param parity_columns Columns of a group kept for parity, m
/// @param interleave     The interleave unit u, in slots
/// @param layout         The layout, filled on success
/// @return 0, or -1 if the size of the group is not one of the list, the
/// columns or u are out of their ranges, the columns do not fit the group, or
/// the device holds fewer than DCORR_MIN_GROUPS groups
static inline int dcorr_layout_compute(__u64 lower_sectors, __u64 group_sectors, __u32 columns,
                                       __u32 parity_columns, __u64 interleave, struct dcorr_layout *layout)
{
    __u64 room = dcorr_group_room(group_sectors);
    __u64 last;

    if (!dcorr_group_size_valid(group_sectors) || !dcorr_columns_valid(columns, parity_columns) ||
        !dcorr_interleave_valid(interleave))
        return -1;

    layout->lower_sectors = lower_sectors;
    layout->group_sectors = group_sectors;
    layout->columns = columns;
    layout->parity_columns = parity_columns;
    // A region of more than DCORR_MAX_REGION_CHUNKS slots needs at least this many sectors.
    layout->column_regions = room / (columns * dcorr_region_sectors(DCORR_MAX_REGION_CHUNKS + 1)) + 1;
    layout->group_regions = columns * layout->column_regions;
    layout->region_chunks = dcorr_region_chunks_in(room / layout->group_regions);
    if (!layout->region_chunks)
        return -1;
    layout->region_metadata_blocks = dcorr_region_metadata_blocks(layout->region_chunks);
    layout->region_metadata_sectors = (__u64)layout->region_metadata_blocks * DCORR_METADATA_BLOCK_SECTORS;
    layout->region_sectors = dcorr_region_sectors(layout->region_chunks);
    layout->interleave_chunks = (__u32)interleave;
    layout->unit_chunks = interleave < layout->region_chunks ? (__u32)interleave : layout->region_chunks;

    last = dcorr_group_room(lower_sectors % group_sectors) / layout->region_sectors / columns * columns;
    layout->groups = lower_sectors / group_sectors + (last ? 1 : 0);
    layout->last_group_regions = last ? last : layout->group_regions;
    layout->group_capacity = (__u64)(columns - parity_columns) * layout->column_regions * layout->region_chunks *
                             DCORR_CHUNK_SECTORS;
    layout->capacity = layout->groups ? (layout->groups - 1) * layout->group_capacity +
                                            layout->last_group_regions / columns * (columns - parity_columns) *
                                                layout->region_chunks * DCORR_CHUNK_SECTORS
                                      : 0;
    layout->bitmap_blocks = dcorr_bitmap_blocks(layout->group_regions * layout->region_chunks);
    layout->dirty_blocks = dcorr_bitmap_blocks(layout->column_regions * layout->region_chunks);

    if (dcorr_header_used_sectors(layout) > DCORR_GROUP_HEADER_SECTORS)
        return -1;

    return layout->groups < DCORR_MIN_GROUPS ? -1 : 0;
}

/// @brief First sector of a group on the lower device, where its header and its superblock start
static inline __u64 dcorr_group_start(const struct dcorr_layout *layout, __u64 group)
{
    return group * layout->group_sectors;
}

/// @brief Regions of a group
static inline __u64 dcorr_regions_of_group(const struct dcorr_layout *layout, __u64 group)
{
    return group + 1 == layout->groups ? layout->last_group_regions : layout->group_regions;
}

/// @brief Regions of the device, numbered across the groups
static inline __u64 dcorr_regions(const struct dcorr_layout *layout)
{
    return (layout->groups - 1) * layout->group_regions + layout->last_group_regions;
}

/// @brief First sector of a region on the lower device
static inline __u64 dcorr_region_start(const struct dcorr_layout *layout, __u64 region)
{
    return dcorr_group_start(layout, region / layout->group_regions) + DCORR_GROUP_HEADER_SECTORS +
           region % layout->group_regions * layout->region_sectors;
}

/// @brief The region whose leading area of metadata is followed by the trailing copy of this one
/// @details The next region of the same group; the first one for the last region of a group.
static inline __u64 dcorr_trail_region(const struct dcorr_layout *layout, __u64 region)
{
    __u64 group = region / layout->group_regions;
    __u64 next = region % layout->group_regions + 1;

    return group * layout->group_regions + (next == dcorr_regions_of_group(layout, group) ? 0 : next);
}

/// @brief The slot of the chunk of a logical sector, numbered across the regions of the device
/// @details
/// The logical chunks of a group go band by band, and in a band unit by unit
/// over its k data columns, see the top of this file (D45): with U = min(u, R),
/// a band holds R / U whole units of each data column, then the shorter last
/// unit of each, R mod U slots.
static inline __u64 dcorr_chunk_slot(const struct dcorr_layout *layout, __u64 sector)
{
    __u64 group = sector / layout->group_capacity;
    __u64 index = sector % layout->group_capacity / DCORR_CHUNK_SECTORS;
    __u64 data_columns = layout->columns - layout->parity_columns;
    __u64 region = layout->region_chunks;
    __u64 unit = layout->unit_chunks;
    __u64 whole = region / unit * unit;
    __u64 column_slots = dcorr_regions_of_group(layout, group) / layout->columns * region;
    __u64 in_band = index % (data_columns * region);
    __u64 base = group * layout->group_regions * region + index / (data_columns * region) * region;
    __u64 rest = in_band - data_columns * whole;

    // The last, shorter unit of each data column, R mod U slots, after the whole ones
    if (in_band >= data_columns * whole)
        return base + rest / (region - whole) * column_slots + whole + rest % (region - whole);
    return base + in_band % (data_columns * unit) / unit * column_slots + in_band / (data_columns * unit) * unit +
           in_band % unit;
}

/// @brief The logical sector where the chunk in a slot starts, if the slot holds data
/// @details The inverse of dcorr_chunk_slot; the last m columns of a group hold parity.
/// @return Whether the slot holds data; sector is set then
static inline int dcorr_slot_logical(const struct dcorr_layout *layout, __u64 slot, __u64 *sector)
{
    __u64 region = layout->region_chunks;
    __u64 group_slots = layout->group_regions * region;
    __u64 group = slot / group_slots;
    __u64 in_group = slot % group_slots;
    __u64 data_columns = layout->columns - layout->parity_columns;
    __u64 unit = layout->unit_chunks;
    __u64 whole = region / unit * unit;
    __u64 column_slots = dcorr_regions_of_group(layout, group) / layout->columns * region;
    __u64 column = in_group / column_slots;
    __u64 band = in_group % column_slots / region;
    __u64 offset = in_group % region;
    __u64 index;

    if (column >= data_columns)
        return 0;
    if (offset < whole)
        index = band * data_columns * region + offset / unit * data_columns * unit + column * unit + offset % unit;
    else
        index = band * data_columns * region + data_columns * whole + column * (region - whole) + offset - whole;
    *sector = group * layout->group_capacity + index * DCORR_CHUNK_SECTORS;
    return 1;
}

/// @brief Slots from a slot to the end of its interleave unit, itself included
/// @details The logical chunks of a unit are neighbours, so a run of logical chunks from the chunk of this slot
/// takes this many slots in order before it moves to another column.
static inline __u64 dcorr_unit_left(const struct dcorr_layout *layout, __u64 slot)
{
    __u64 region = layout->region_chunks;
    __u64 unit = layout->unit_chunks;
    __u64 whole = region / unit * unit;
    __u64 offset = slot % region;

    return offset < whole ? unit - offset % unit : region - offset;
}

/// @brief Offset in the header of a group of the leading copy of its bitmap, right after the superblock
#define DCORR_LEAD_BITMAP_OFFSET DCORR_SUPERBLOCK_SECTORS

/// @brief Offset in the header of a group of the trailing copy of the bitmap of the group before
static inline __u64 dcorr_trail_bitmap_offset(const struct dcorr_layout *layout)
{
    return DCORR_SUPERBLOCK_SECTORS + layout->bitmap_blocks * DCORR_BITMAP_BLOCK_SECTORS;
}

/// @brief Offset in the header of a group of the copies of the bitmap of dirty stripes, the leading one first
static inline __u64 dcorr_dirty_offset(const struct dcorr_layout *layout)
{
    return DCORR_SUPERBLOCK_SECTORS + 2 * layout->bitmap_blocks * DCORR_BITMAP_BLOCK_SECTORS;
}

/// @brief Offset in the header of a group of the trailing copy of the bitmap of dirty stripes of the group before
static inline __u64 dcorr_trail_dirty_offset(const struct dcorr_layout *layout)
{
    return dcorr_dirty_offset(layout) + layout->dirty_blocks * DCORR_BITMAP_BLOCK_SECTORS;
}

/// @brief Sectors at the start of the header of a group that the format writes
static inline __u64 dcorr_header_used_sectors(const struct dcorr_layout *layout)
{
    return dcorr_dirty_offset(layout) + 2 * layout->dirty_blocks * DCORR_BITMAP_BLOCK_SECTORS;
}

#endif
