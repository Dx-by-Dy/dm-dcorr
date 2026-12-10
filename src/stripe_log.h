#ifndef STRIPE_LOG_H
#define STRIPE_LOG_H

#include <linux/types.h>

#include "bitmap.h"
#include "stats.h"
#include "superblock.h"

/// @brief The bitmap of dirty stripes of a device, the log of the stripes whose parity may not match their data
/// @details
/// A bit per stripe of a group, L × R, in blocks of the format of struct
/// dcorr_bitmap_block in the headers, as the bitmap of written chunks; a
/// stripe goes by the number of cache_stripe_index, its offset in a column
/// group by group. A dirty stripe is one whose bit is set (D32, D37).
///
/// The worker sets the bit of a stripe before the first write back to it, of
/// data or of parity, and before a discard clears a member of it (D43), and
/// writes the block with FUA, the first copy, then the other, see
/// stripe_log_set; the write back or the discard waits for the first. The sync
/// clears the bits of the stripes that wait for nothing once their parity is
/// durable, and writes the blocks with its trailing metadata, see
/// stripe_log_write_first and stripe_log_write_second. A block has one write
/// at a time: a change of a block waits for both copies of the change before,
/// see stripe_log_wait, so a crash leaves one of them whole. A bit set in RAM
/// is on the device once a write of its block that holds it has succeeded,
/// and a block whose write failed is dirty until written again, so only a set
/// bit in a block that is not dirty is known to be durable.
///
/// Only the worker of the cache changes it, or postsuspend once the worker is
/// cancelled, or preresume before the worker first runs; no lock is needed.
/// The first resume of every table reads it and marks the stripes whose bit
/// is set for their resync (D37, point 9).
struct stripe_log
{
    /// @brief The blocks in RAM and their writes
    struct bitmap_blocks blocks;

    /// @brief Stripes of a group that is not short, the bits of a group, L × R
    u64 group_stripes;

    /// @brief Stripes of the last group, which may be short
    u64 last_stripes;

    /// @brief Blocks whose second copy is in flight, to be ended by stripe_log_wait
    unsigned long *seconds;

    /// @brief Bits set in RAM
    u64 nr_set;
};

struct dm_target;

struct stripe_log *stripe_log_create(struct dm_target *ti, struct block_device *bdev, const struct superblock_info *sb,
                                     struct dcorr_stats *stats, bool writable);
void stripe_log_destroy(struct stripe_log *log);
u64 stripe_log_next(struct stripe_log *log, u64 stripe);
u64 stripe_log_loaded(struct stripe_log *log);
bool stripe_log_exists(struct stripe_log *log, u64 stripe);
void stripe_log_wait(struct stripe_log *log);
u64 stripe_log_block_left(const struct stripe_log *log, u64 stripe);
int stripe_log_set(struct stripe_log *log, u64 first, unsigned int n, const unsigned long *mask);
void stripe_log_clear(struct stripe_log *log, u64 stripe);
unsigned int stripe_log_write_first(struct stripe_log *log);
void stripe_log_write_second(struct stripe_log *log);
void stripe_log_abort(struct stripe_log *log);
void stripe_log_trace_flushed(struct stripe_log *log, bool ok);

#endif
