#ifndef WRITTEN_H
#define WRITTEN_H

#include <linux/types.h>

#include "bitmap.h"
#include "stats.h"
#include "superblock.h"

/// @brief The bitmap of written chunks of a device, all of it in RAM
/// @details
/// A bit per slot of a group, see struct dcorr_bitmap_block; a chunk whose bit
/// is clear has never been written back since the format, and reads as zeros
/// without a read of the lower device. Its blocks and their copies on the
/// device are those of struct bitmap_blocks; a block invalid in both copies is
/// read only: its chunks read as written, and writes there fail.
///
/// A bit is set by the data cache when the first write back of its chunk
/// succeeds, and reaches the device in the next sync of the cache, see
/// written_write_first and written_write_second: one copy of each changed block
/// after the flush that made the data durable, the other one after the next
/// flush. A bit on the device thus means the data of its chunk is durable. A
/// discard clears the bits of its whole chunks, see written_clear; that reaches
/// the device with the next sync too.
///
/// Bits and flags change with atomic bit operations: bits under the lock of the
/// data cache, the flags of a sync when no write back is in flight. A sync
/// writes a block from its page in RAM, so no bit may change while it runs:
/// bits are set by the completions of write backs, of which none is in flight
/// then, and cleared by the worker of the data cache, which runs the syncs.
struct written_map
{
    /// @brief The blocks in RAM and their writes
    struct bitmap_blocks blocks;

    /// @brief Whether the bitmap was read from the device, see written_load_once
    bool loaded;
};

struct dm_target;

struct written_map *written_create(struct dm_target *ti, struct block_device *bdev, const struct superblock_info *sb,
                                   struct dcorr_stats *stats, bool writable);
void written_destroy(struct written_map *map);
int written_load_once(struct written_map *map);
u64 written_take_over(struct written_map *map, struct written_map *old);
u64 written_unwritten(struct written_map *map);
bool written_test(struct written_map *map, u64 slot);
void written_set(struct written_map *map, u64 slot);
bool written_clear(struct written_map *map, u64 slot, u64 chunks, u64 *done, unsigned long *cleared, unsigned int at);
bool written_range_read_only(struct written_map *map, u64 first, u64 last);
int written_write_first(struct written_map *map);
unsigned int written_write_second(struct written_map *map);
void written_abort(struct written_map *map);

#endif
