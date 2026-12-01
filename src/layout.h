#ifndef LAYOUT_H
#define LAYOUT_H

#include <linux/blkdev.h>
#include <linux/build_bug.h>
#include <linux/types.h>

#include "dcorr-format.h"

/*
 * Where the data and the metadata of a logical sector lie on the lower device.
 * The layout is in dcorr-format.h; the size of a chunk is a constant of version
 * 1 of the format, DCORR_*, and the rest, the size of a region among it, comes
 * from the superblock as struct dcorr_layout.
 *
 * The metadata of a region is kept in two copies. The leading one, next to the
 * slots, is written with each write back of a chunk; the trailing one, in the
 * next region, after the lower device has flushed, so a lost sector of one
 * copy is read from the other. The metadata is read and written in metadata
 * blocks of 4 KiB, each with the entries of DCORR_CHUNKS_PER_METADATA_BLOCK
 * neighbouring chunks, so that a lower device with logical blocks of 4 KiB
 * takes it.
 *
 * A logical sector is found by the slot of its chunk, see dcorr_chunk_slot:
 * the slots of a group run across its regions, and the data columns of the
 * group take its first ones, so the region and the place in the region come
 * from the slot, not from the logical sector itself.
 */

static_assert(DCORR_SECTOR_SIZE == SECTOR_SIZE, "the format counts in sectors of 512 bytes");
// A lower device with logical blocks of 4 KiB reads and writes only whole blocks of 4 KiB at their borders: the
// chunks, the metadata blocks, the superblock and the blocks of the bitmap. A chunk is 4 KiB too.
static_assert(DCORR_CHUNK_SECTORS == DCORR_METADATA_BLOCK_SECTORS, "a chunk and a metadata block are 4 KiB");
// The metadata of a region is whole metadata blocks, so its slots and the next region stay aligned to 4 KiB.
static_assert(DCORR_GROUP_HEADER_SECTORS % DCORR_CHUNK_SECTORS == 0, "a header must keep the regions aligned");
static_assert(DCORR_MIN_GROUP_SECTORS % DCORR_CHUNK_SECTORS == 0, "a group must keep the regions aligned");
static_assert(DCORR_BITMAP_BLOCK_SECTORS % DCORR_CHUNK_SECTORS == 0 && DCORR_SUPERBLOCK_SECTORS % DCORR_CHUNK_SECTORS == 0,
              "the blocks of a header must stay aligned to 4 KiB");

/// @brief The region of the chunk of a logical sector
static inline sector_t layout_region(const struct dcorr_layout *layout, sector_t sector)
{
    return dcorr_chunk_slot(layout, sector) / layout->region_chunks;
}

/// @brief Index of the chunk of a logical sector in its region
static inline unsigned int layout_region_chunk(const struct dcorr_layout *layout, sector_t sector)
{
    return (unsigned int)(dcorr_chunk_slot(layout, sector) % layout->region_chunks);
}

/// @brief A number of the metadata block of the chunk of a logical sector, the same for the chunks it covers
/// @details The blocks of a region have numbers in order, so the blocks of a street are a range.
static inline sector_t layout_metadata_block_id(const struct dcorr_layout *layout, sector_t sector)
{
    u64 slot = dcorr_chunk_slot(layout, sector);

    return slot / layout->region_chunks * DCORR_MAX_REGION_METADATA_BLOCKS +
           slot % layout->region_chunks / DCORR_CHUNKS_PER_METADATA_BLOCK;
}

/// @brief The logical sector where the chunk in a slot of a region starts, if the slot holds data
/// @details The data columns of a group take its first slots, so a slot past them is of parity. An index past
/// the slots of a region is an entry of the padding of its last metadata block, of no slot.
/// @return Whether the slot holds data; sector is set then
static inline bool layout_slot_logical(const struct dcorr_layout *layout, sector_t region, unsigned int index,
                                       sector_t *sector)
{
    u64 group = region / layout->group_regions;
    u64 slot = region % layout->group_regions * layout->region_chunks + index;

    if (index >= layout->region_chunks || slot >= dcorr_data_slots(layout, group))
        return false;
    *sector = group * layout->group_capacity + slot * DCORR_CHUNK_SECTORS;
    return true;
}

/// @brief The physical sector that holds the data of a logical sector
static inline sector_t layout_data_sector(const struct dcorr_layout *layout, sector_t sector)
{
    u64 slot = dcorr_chunk_slot(layout, sector);

    return dcorr_region_start(layout, slot / layout->region_chunks) + 2 * layout->region_metadata_sectors +
           slot % layout->region_chunks * DCORR_CHUNK_SECTORS + sector % DCORR_CHUNK_SECTORS;
}

/// @brief The first physical sector of the slot of the chunk of a logical sector
static inline sector_t layout_slot_start(const struct dcorr_layout *layout, sector_t sector)
{
    return layout_data_sector(layout, sector - sector % DCORR_CHUNK_SECTORS);
}

/// @brief The first physical sector of the leading metadata block that holds the entry of the chunk of a logical sector
/// @details The metadata block is shared with the neighbouring chunks.
static inline sector_t layout_lead_metadata_block(const struct dcorr_layout *layout, sector_t sector)
{
    u64 slot = dcorr_chunk_slot(layout, sector);

    return dcorr_region_start(layout, slot / layout->region_chunks) + layout->region_metadata_sectors +
           slot % layout->region_chunks / DCORR_CHUNKS_PER_METADATA_BLOCK * DCORR_METADATA_BLOCK_SECTORS;
}

/// @brief First sector of the leading copy of the metadata of a region on the lower device
static inline sector_t layout_lead_area_start(const struct dcorr_layout *layout, sector_t region)
{
    return dcorr_region_start(layout, region) + layout->region_metadata_sectors;
}

/// @brief First sector of the trailing copy of the metadata of a region on the lower device
/// @details The copy of the last region of a group goes into the first region of the group.
static inline sector_t layout_trail_area_start(const struct dcorr_layout *layout, sector_t region)
{
    return dcorr_region_start(layout, dcorr_trail_region(layout, region));
}

#endif
