#include <linux/bitmap.h>
#include <linux/device-mapper.h>
#include <linux/slab.h>

#include "dm-dcorr.h"
#include "stripe_log.h"
#include "log.h"
#include "trace.h"
#include "waits.h"

static const struct bitmap_kind stripe_log_kind = {
    .name = "bitmap of dirty stripes",
    .lead_role = DCORR_DIRTY_LEAD,
    .trail_role = DCORR_DIRTY_TRAIL,
    .rewrite_invalid = true,
};

/// @brief The block of a stripe, and its bit in the block
static u64 stripe_log_locate(const struct stripe_log *log, u64 stripe, unsigned int *bit)
{
    u64 offset = stripe % log->group_stripes;

    *bit = offset % DCORR_BITMAP_BLOCK_BITS;
    return stripe / log->group_stripes * log->blocks.group_blocks + offset / DCORR_BITMAP_BLOCK_BITS;
}

/// @brief The number of the table in the trace (D40), see dcorr_ctx.trace_id
static unsigned int stripe_log_trace_id(const struct stripe_log *log)
{
    const struct dcorr_ctx *dc = READ_ONCE(log->blocks.ti->private);

    return dc ? dc->trace_id : 0;
}

/// @brief Emits an event of a stripe of the log, if the tracepoint is on
static void stripe_log_trace(const struct stripe_log *log, enum dcorr_trace_stripe e, u64 stripe)
{
    if (trace_dcorr_stripe_enabled())
        trace_dcorr_stripe(stripe_log_trace_id(log), e, stripe, -1, -1, -1, 0);
}

/// @brief Emits an event of a block of the log, if the tracepoint is on
static void stripe_log_trace_block(const struct stripe_log *log, enum dcorr_trace_log e, u64 idx, int ok)
{
    if (trace_dcorr_log_enabled())
        trace_dcorr_log(stripe_log_trace_id(log), e, idx, ok);
}

static unsigned long *stripe_log_bits(const struct stripe_log *log, u64 idx)
{
    return (unsigned long *)bitmap_blocks_block(&log->blocks, idx)->bits;
}

/// @brief Whether a stripe exists: the last group may be short, and has fewer
bool stripe_log_exists(struct stripe_log *log, u64 stripe)
{
    u64 group = stripe / log->group_stripes;

    return group + 1 < log->blocks.sb->layout.groups || stripe % log->group_stripes < log->last_stripes;
}

/// @brief The first stripe from one on whose bit is set, or the number of bits of all groups if none
/// @details
/// The bits past the stripes of a group, in its last block, are never set
/// once the log is loaded, see stripe_log_loaded. A stripe of a short last
/// group that does not exist may be.
u64 stripe_log_next(struct stripe_log *log, u64 stripe)
{
    u64 end = log->blocks.sb->layout.groups * log->group_stripes;

    if (!log->nr_set)
        return end;

    while (stripe < end)
    {
        u64 group_first = stripe / log->group_stripes * log->group_stripes;
        u64 block_first = stripe - stripe % log->group_stripes % DCORR_BITMAP_BLOCK_BITS;
        unsigned int bit;
        u64 idx = stripe_log_locate(log, stripe, &bit);
        unsigned long found = find_next_bit_le(stripe_log_bits(log, idx), DCORR_BITMAP_BLOCK_BITS, bit);

        if (found < DCORR_BITMAP_BLOCK_BITS && block_first + found < group_first + log->group_stripes)
            return block_first + found;
        stripe = min(block_first + DCORR_BITMAP_BLOCK_BITS, group_first + log->group_stripes);
    }

    return end;
}

/// @brief Clears the bits that stand for no stripe and counts those set, once the log is read
/// @details
/// A block invalid in both copies comes with every bit set, see
/// bitmap_blocks_choose, those past the stripes of its group too.
///
/// Expected execution context - preresume, before the worker first runs.
/// @return The number of bits set
u64 stripe_log_loaded(struct stripe_log *log)
{
    u64 blocks = log->blocks.group_blocks;
    u64 groups = log->blocks.sb->layout.groups;

    log->nr_set = 0;
    for (u64 group = 0; group < groups; group++)
    {
        u64 stripes = group + 1 < groups ? log->group_stripes : log->last_stripes;

        for (u64 i = 0; i < blocks; i++)
        {
            unsigned long *bits = stripe_log_bits(log, group * blocks + i);
            u64 first = i * DCORR_BITMAP_BLOCK_BITS;
            unsigned long bit;

            for (bit = find_next_bit_le(bits, DCORR_BITMAP_BLOCK_BITS, 0); bit < DCORR_BITMAP_BLOCK_BITS;
                 bit = find_next_bit_le(bits, DCORR_BITMAP_BLOCK_BITS, bit + 1))
            {
                if (first + bit < stripes)
                    log->nr_set++;
                else
                    __clear_bit_le(bit, bits);
            }
        }
    }

    return log->nr_set;
}

/// @brief Waits for the writes of the log in flight, and ends those of second copies
/// @details
/// Before any change of a block, so that it has one write at a time, and its
/// page does not change under a write.
///
/// Expected execution context - the worker, or postsuspend; may sleep.
void stripe_log_wait(struct stripe_log *log)
{
    struct bitmap_blocks *map = &log->blocks;
    unsigned long idx;

    dcorr_might_wait_completion();
    wait_event(map->wait, !atomic_read(&map->in_flight));
    for_each_set_bit(idx, log->seconds, map->nr_blocks)
    {
        clear_bit(idx, log->seconds);
        bitmap_blocks_second_done(map, idx);
    }
}

/// @brief How many bits its block of the log has from that of this stripe on; the caller stays inside the group
u64 stripe_log_block_left(const struct stripe_log *log, u64 stripe)
{
    unsigned int bit;

    stripe_log_locate(log, stripe, &bit);
    return DCORR_BITMAP_BLOCK_BITS - bit;
}

/// @brief Whether stripe i of a call of stripe_log_set is to be set
static bool stripe_log_wanted(const unsigned long *mask, u64 i)
{
    return !mask || test_bit(i, mask);
}

/// @brief Sets the bits of stripes among n neighbours, and makes them durable before a write back to them (D37, point 1)
/// @details
/// So before a discard clears members of them (D43, point 2).
/// If every bit is set already in a block that is not dirty, nothing is
/// written. Otherwise, once the writes of the log in flight are done, the bits
/// are set and the blocks of the stripes written with the next generation, the
/// first copy with FUA, which this waits for, then the other copy with FUA,
/// which the next change of the block waits for. A block whose first copy
/// failed stays dirty, its stripes unknown on the device: the write back to
/// them, or their discard, is given up.
///
/// Expected execution context - the worker, may sleep.
/// @param first The number of the first stripe, see cache_stripe_index
/// @param n     The stripes, all in one group
/// @param mask  Bit i is set for the stripe first + i to be set; NULL for all of them
/// @return 0, or the error of a write of the log
int stripe_log_set(struct stripe_log *log, u64 first, unsigned int n, const unsigned long *mask)
{
    struct bitmap_blocks *map = &log->blocks;
    unsigned int bit;
    u64 first_idx = stripe_log_locate(log, first, &bit);
    u64 last_idx = stripe_log_locate(log, first + n - 1, &bit);
    bool known = true;
    int r = 0;

    for (u64 s = first; s < first + n && known; s++)
    {
        u64 idx = stripe_log_locate(log, s, &bit);

        if (!stripe_log_wanted(mask, s - first))
            continue;
        known = test_bit_le(bit, stripe_log_bits(log, idx)) && !test_bit(idx, map->dirty);
    }
    if (known)
        return 0;

    stripe_log_wait(log);
    for (u64 s = first; s < first + n; s++)
    {
        u64 idx = stripe_log_locate(log, s, &bit);

        if (!stripe_log_wanted(mask, s - first))
            continue;
        // A bit set before goes to the device with its block, a write of the log for the stripes of the block (D40)
        if (!__test_and_set_bit_le(bit, stripe_log_bits(log, idx)))
        {
            stripe_log_trace(log, DCORR_TRACE_LOG_SET, s);
            log->nr_set++;
            set_bit(idx, map->dirty);
        }
    }

    for (u64 idx = first_idx; idx <= last_idx; idx++)
    {
        struct dcorr_bitmap_block *block = bitmap_blocks_block(map, idx);

        if (!test_and_clear_bit(idx, map->dirty))
            continue;
        set_bit(idx, map->pending);
        block->generation = cpu_to_le64(le64_to_cpu(block->generation) + 1);
        stripe_log_trace_block(log, DCORR_TRACE_LOG_WRITE, idx, -1);
        bitmap_blocks_submit(map, idx, bitmap_blocks_first_role(map, idx), REQ_FUA);
    }
    dcorr_might_wait_completion();
    wait_event(map->wait, !atomic_read(&map->in_flight));

    for (u64 idx = first_idx; idx <= last_idx; idx++)
    {
        int error = map->ios[idx].error;

        if (!test_and_clear_bit(idx, map->pending))
            continue;
        stripe_log_trace_block(log, DCORR_TRACE_LOG_DONE, idx, !error);
        if (error)
        {
            set_bit(idx, map->dirty);
            atomic64_inc(map->write_errors);
            dcorr_error(map->ti, idx / map->group_blocks);
            DCORR_DEV_ERR_LIMIT(map->ti, DCORR_LIMIT_BITMAP_WRITE, "block %llu of the %s of group %llu failed to write, err=%d: the write back to its stripes, or their discard, is given up\n",
                                (unsigned long long)(idx % map->group_blocks), map->kind->name,
                                (unsigned long long)(idx / map->group_blocks), error);
            if (!r)
                r = error;
            continue;
        }
        bitmap_blocks_submit(map, idx,
                             bitmap_blocks_first_role(map, idx) == map->kind->lead_role ? map->kind->trail_role
                                                                                         : map->kind->lead_role,
                             REQ_FUA);
        set_bit(idx, log->seconds);
    }

    return r;
}

/// @brief Clears the bit of a stripe, for the next write of the log by the sync
/// @details Expected execution context - the sync, after stripe_log_wait.
void stripe_log_clear(struct stripe_log *log, u64 stripe)
{
    unsigned int bit;
    u64 idx = stripe_log_locate(log, stripe, &bit);

    if (!__test_and_clear_bit_le(bit, stripe_log_bits(log, idx)))
        return;
    log->nr_set--;
    set_bit(idx, log->blocks.dirty);
    stripe_log_trace(log, DCORR_TRACE_LOG_CLEAR, stripe);
}

/// @brief Writes the first copy of every changed block, with the next generation, and waits for them
/// @details
/// Called by the sync with its trailing metadata, which a flush follows. A
/// block whose write failed stays dirty, for the next sync.
///
/// Expected execution context - the sync; may sleep.
/// @return The number of copies written, which the caller flushes
unsigned int stripe_log_write_first(struct stripe_log *log)
{
    struct bitmap_blocks *map = &log->blocks;

    unsigned long idx;

    stripe_log_wait(log);
    if (bitmap_empty(map->dirty, map->nr_blocks))
        return 0;
    for_each_set_bit(idx, map->dirty, map->nr_blocks)
        stripe_log_trace_block(log, DCORR_TRACE_LOG_WRITE, idx, -1);
    bitmap_blocks_write_first(map);
    return bitmap_weight(map->pending, map->nr_blocks);
}

/// @brief Writes the other copy of the blocks of stripe_log_write_first with FUA, once they are durable
/// @details Not waited for: the next change of a block waits for it, see stripe_log_wait.
void stripe_log_write_second(struct stripe_log *log)
{
    struct bitmap_blocks *map = &log->blocks;
    unsigned long idx;

    for_each_set_bit(idx, map->pending, map->nr_blocks)
    {
        clear_bit(idx, map->pending);
        bitmap_blocks_submit(map, idx,
                             bitmap_blocks_first_role(map, idx) == map->kind->lead_role ? map->kind->trail_role
                                                                                         : map->kind->lead_role,
                             REQ_FUA);
        set_bit(idx, log->seconds);
    }
}

/// @brief Emits the end of the writes of stripe_log_write_first, after the sync has stepped past them (D40)
/// @details
/// Those that went end as the flush after them did; a block whose write failed
/// is dirty again, and no other block is dirty then.
/// @param ok Whether the flush after them succeeded
void stripe_log_trace_flushed(struct stripe_log *log, bool ok)
{
    struct bitmap_blocks *map = &log->blocks;
    unsigned long idx;

    if (!trace_dcorr_log_enabled())
        return;
    for_each_set_bit(idx, map->dirty, map->nr_blocks)
        stripe_log_trace_block(log, DCORR_TRACE_LOG_DONE, idx, 0);
    for_each_set_bit(idx, map->pending, map->nr_blocks)
        stripe_log_trace_block(log, DCORR_TRACE_LOG_DONE, idx, ok);
}

/// @brief Makes the blocks of stripe_log_write_first dirty again, when the flush after them failed
void stripe_log_abort(struct stripe_log *log)
{
    bitmap_blocks_abort(&log->blocks);
}

/// @brief Frees the log
void stripe_log_destroy(struct stripe_log *log)
{
    bitmap_blocks_free(&log->blocks);
    bitmap_free(log->seconds);
    kfree(log);
}

/// @brief Allocates the log, to be read from the lower device by bitmap_blocks_load_once
/// @details
/// Expected execution context - dcorr_ctr, may sleep.
/// @param ti       The target, for its name in the log; ti->error is set on failure
/// @param bdev     The lower device
/// @param sb       The superblock taken, which must outlive the log
/// @param stats    The counters of the device
/// @param writable Whether the table may write
/// @return The log, or an ERR_PTR
struct stripe_log *stripe_log_create(struct dm_target *ti, struct block_device *bdev, const struct superblock_info *sb,
                                     struct dcorr_stats *stats, bool writable)
{
    const struct dcorr_layout *layout = &sb->layout;
    struct stripe_log *log = kzalloc_obj(*log, GFP_KERNEL);

    if (!log)
        goto nomem;

    log->group_stripes = (u64)layout->column_regions * layout->region_chunks;
    log->last_stripes = (u64)(layout->last_group_regions / layout->columns) * layout->region_chunks;
    log->seconds = bitmap_zalloc(layout->groups * layout->dirty_blocks, GFP_KERNEL);
    if (!log->seconds ||
        bitmap_blocks_init(&log->blocks, &stripe_log_kind, ti, bdev, sb, stats, writable, layout->dirty_blocks,
                           dcorr_dirty_offset(layout), dcorr_trail_dirty_offset(layout)))
        goto nomem_log;
    log->blocks.writes = &stats->log_writes;
    log->blocks.write_errors = &stats->log_errors;
    log->blocks.single = &stats->log_errors;
    log->blocks.invalid = &stats->log_errors;

    return log;

nomem_log:
    stripe_log_destroy(log);
nomem:
    ti->error = "Cannot allocate the bitmap of dirty stripes";
    return ERR_PTR(-ENOMEM);
}
