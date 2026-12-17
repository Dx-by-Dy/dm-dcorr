#ifndef BITMAP_BLOCKS_H
#define BITMAP_BLOCKS_H

#include <linux/atomic.h>
#include <linux/bio.h>
#include <linux/blkdev.h>
#include <linux/types.h>
#include <linux/wait.h>

#include "stats.h"
#include "superblock.h"
#include "trace.h"

struct bitmap_blocks;

/// @brief What tells one bitmap in the headers from another
struct bitmap_kind
{
    /// @brief Its name in the messages of the log
    const char *name;

    /// @brief The roles of its leading and trailing copies, see enum dcorr_bitmap_role
    enum dcorr_bitmap_role lead_role;
    enum dcorr_bitmap_role trail_role;

    /// @brief Whether a block invalid in both copies is written again, with every bit set, rather than read only
    bool rewrite_invalid;

    /// @brief Whether it is the bitmap of dirty stripes, for the trace
    bool log;
};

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
/// this, see struct written_map and struct stripe_log.
struct bitmap_blocks
{
    /// @brief Which bitmap it is
    const struct bitmap_kind *kind;

    /// @brief The target, for its name in the log and its errors, see dcorr_error
    struct dm_target *ti;

    /// @brief The layout and the salt, owned by the context of the target
    const struct superblock_info *sb;

    /// @brief The counters of the device, owned by the context of the target
    struct dcorr_stats *stats;

    /// @brief Counters of the copies written, or NULL, and of the copies that failed to write
    atomic64_t *writes;
    atomic64_t *write_errors;

    /// @brief Counters of the blocks read with one valid copy, and with none
    atomic64_t *single;
    atomic64_t *invalid;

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

    /// @brief Blocks invalid in both copies and read only, every bit set in RAM, see bitmap_kind.rewrite_invalid
    unsigned long *read_only;

    /// @brief Whether the table may write: no block is repaired otherwise
    bool writable;

    /// @brief Whether the blocks were read from the device, see bitmap_blocks_load_once
    bool loaded;

    /// @brief Whether they were read by a table shut, see bitmap_blocks_forget
    bool unsure;

    /// @brief Writes of a sync in flight, and who waits for them
    atomic_t in_flight;
    wait_queue_head_t wait;
};

int bitmap_blocks_init(struct bitmap_blocks *map, const struct bitmap_kind *kind, struct dm_target *ti,
                       struct block_device *bdev, const struct superblock_info *sb, struct dcorr_stats *stats,
                       bool writable, u64 group_blocks, sector_t lead_offset, sector_t trail_offset);
void bitmap_blocks_free(struct bitmap_blocks *map);
struct dcorr_bitmap_block *bitmap_blocks_block(const struct bitmap_blocks *map, u64 idx);
int bitmap_blocks_load_once(struct bitmap_blocks *const *maps, unsigned int nr, bool shut);
bool bitmap_blocks_forget(struct bitmap_blocks *map);
void bitmap_blocks_submit(struct bitmap_blocks *map, u64 idx, enum dcorr_bitmap_role role, blk_opf_t flags);
enum dcorr_bitmap_role bitmap_blocks_first_role(struct bitmap_blocks *map, u64 idx);
void bitmap_blocks_second_done(struct bitmap_blocks *map, u64 idx);
int bitmap_blocks_write_first(struct bitmap_blocks *map);
unsigned int bitmap_blocks_write_second(struct bitmap_blocks *map);
void bitmap_blocks_abort(struct bitmap_blocks *map);
unsigned int bitmap_blocks_trace_id(const struct bitmap_blocks *map);
void bitmap_blocks_trace(const struct bitmap_blocks *map, enum dcorr_trace_block e, u64 idx, int ok, int bit);

#endif
