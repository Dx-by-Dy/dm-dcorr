#ifndef BITMAP_BLOCKS_H
#define BITMAP_BLOCKS_H

#include <linux/atomic.h>
#include <linux/bio.h>
#include <linux/blkdev.h>
#include <linux/types.h>
#include <linux/wait.h>

#include "stats.h"
#include "superblock.h"

struct bitmap_blocks;

/// @brief A write of one copy of a block of a bitmap, embedded so that a sync allocates nothing
struct bitmap_io
{
    struct bio bio;
    struct bio_vec bvec;
    struct bitmap_blocks *map;
    /// @brief The error of the write, 0 if it succeeded
    int error;
};

/// @brief The blocks of a bitmap of a device in RAM, in their two copies on the device
/// @details
/// A bitmap in the headers of the groups, in blocks of the format of struct
/// dcorr_bitmap_block: the leading copy of the blocks of a group in its own
/// header, the trailing one in the header of the next group. The blocks are
/// kept in RAM as they lie on the device, one page each, their headers rebuilt
/// for each write. This is what the bitmaps have in common: the CRC and the
/// check of a block, where its copies lie, the choice of a copy once both are
/// read, and the writes of the copies, see bitmap_blocks_write_first and
/// bitmap_blocks_write_second. What a bit means is for the bitmap that embeds
/// this, see struct written_map.
struct bitmap_blocks
{
    /// @brief The target, for its name in the log and its errors, see dcorr_error
    struct dm_target *ti;

    /// @brief The layout and the salt, owned by the context of the target
    const struct superblock_info *sb;

    /// @brief The counters of the device, owned by the context of the target
    struct dcorr_stats *stats;

    /// @brief The lower device
    struct block_device *bdev;

    /// @brief Blocks of one group
    u64 group_blocks;

    /// @brief Offset in the header of a group of the leading copy of its blocks
    sector_t lead_offset;

    /// @brief Offset in the header of a group of the trailing copy of the blocks of the group before
    sector_t trail_offset;

    /// @brief Blocks of all groups, group_blocks of each, group by group
    u64 nr_blocks;

    /// @brief The page of each block
    struct page **pages;

    /// @brief The write of each block, for a sync
    struct bitmap_io *ios;

    /// @brief Blocks changed since they were last written, or to be repaired
    unsigned long *dirty;

    /// @brief Blocks whose first copy was written in this sync, so the other one is to follow
    unsigned long *pending;

    /// @brief Blocks whose trailing copy is not known to be valid on the device, or is older, so it is written first
    unsigned long *trail_first;

    /// @brief Blocks invalid in both copies, every bit set in RAM
    unsigned long *read_only;

    /// @brief Whether the table may write: no block is repaired otherwise
    bool writable;

    /// @brief Writes of a sync in flight, and who waits for them
    atomic_t in_flight;
    wait_queue_head_t wait;
};

int bitmap_blocks_init(struct bitmap_blocks *map, struct dm_target *ti, struct block_device *bdev,
                       const struct superblock_info *sb, struct dcorr_stats *stats, bool writable, u64 group_blocks,
                       sector_t lead_offset, sector_t trail_offset);
void bitmap_blocks_free(struct bitmap_blocks *map);
struct dcorr_bitmap_block *bitmap_blocks_block(const struct bitmap_blocks *map, u64 idx);
bool bitmap_blocks_valid(const struct bitmap_blocks *map, const struct dcorr_bitmap_block *block, u64 group,
                         unsigned int index, enum dcorr_bitmap_role role);
void bitmap_blocks_choose(struct bitmap_blocks *map, u64 group, const unsigned long *lead_ok, struct page **trail,
                          const unsigned long *trail_read, u64 *older);
int bitmap_blocks_write_first(struct bitmap_blocks *map);
unsigned int bitmap_blocks_write_second(struct bitmap_blocks *map);
void bitmap_blocks_abort(struct bitmap_blocks *map);

#endif
