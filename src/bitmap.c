#include <linux/bitmap.h>
#include <linux/device-mapper.h>
#include <linux/crc64.h>
#include <linux/mm.h>
#include <linux/slab.h>
#include <linux/string.h>

#include "bitmap.h"
#include "log.h"
#include "waits.h"

/// @brief The CRC of a block of a bitmap: over the salt, then over the block as if its field crc were zero
static u64 bitmap_blocks_crc(const struct dcorr_bitmap_block *block, const u8 *salt)
{
    static const u8 zero[sizeof_field(struct dcorr_bitmap_block, crc)];
    u64 crc;

    crc = crc64_be(0, salt, sizeof_field(struct superblock_info, salt));
    crc = crc64_be(crc, zero, sizeof(zero));
    return crc64_be(crc, (const u8 *)block + sizeof(zero), DCORR_BITMAP_BLOCK_BYTES - sizeof(zero));
}

/// @brief Whether a copy of a block is valid for its place: its CRC, its group, its index and its role
bool bitmap_blocks_valid(const struct bitmap_blocks *map, const struct dcorr_bitmap_block *block, u64 group,
                         unsigned int index, enum dcorr_bitmap_role role)
{
    return le64_to_cpu(block->crc) == bitmap_blocks_crc(block, map->sb->salt) &&
           le64_to_cpu(block->group) == group && le32_to_cpu(block->index) == index &&
           le32_to_cpu(block->role) == role;
}

/// @brief The block of a bitmap in RAM, by its number over all groups
struct dcorr_bitmap_block *bitmap_blocks_block(const struct bitmap_blocks *map, u64 idx)
{
    return page_address(map->pages[idx]);
}

/// @brief Where a copy of a block lies on the lower device
static sector_t bitmap_blocks_sector(const struct bitmap_blocks *map, u64 idx, enum dcorr_bitmap_role role)
{
    const struct dcorr_layout *layout = &map->sb->layout;
    u64 group = idx / map->group_blocks;
    u64 index = idx % map->group_blocks;

    if (role == DCORR_BITMAP_LEAD)
        return dcorr_group_start(layout, group) + map->lead_offset + index * DCORR_BITMAP_BLOCK_SECTORS;
    return dcorr_group_start(layout, (group + 1) % layout->groups) + map->trail_offset +
           index * DCORR_BITMAP_BLOCK_SECTORS;
}

/// @brief Takes a copy of a block read from the trailing place into RAM
static void bitmap_blocks_take(struct bitmap_blocks *map, u64 idx, struct page *page)
{
    memcpy(bitmap_blocks_block(map, idx), page_address(page), DCORR_BITMAP_BLOCK_BYTES);
}

/// @brief Chooses the copy of each block of a group, once both have been read
/// @details
/// The leading copy is in RAM already, valid or not, as lead_ok says; the
/// trailing one is in trail, valid or not, as trail_read says it read. Of two
/// valid copies the one with the larger generation is taken; if the other is
/// older, after a crash between the writes of the two copies or a second copy
/// that failed to write, the block is marked dirty, the older copy to be
/// written first, so that the next sync writes both: otherwise the older copy
/// would stay, and be taken alone once the newer is lost. That is no error,
/// and is only counted for the log, in older. A block with one valid copy is
/// marked dirty the same way, so that the next sync repairs it; a block with
/// none is read only, with every bit set.
void bitmap_blocks_choose(struct bitmap_blocks *map, u64 group, const unsigned long *lead_ok, struct page **trail,
                          const unsigned long *trail_read, u64 *older)
{
    u64 blocks = map->group_blocks;

    for (unsigned int i = 0; i < blocks; i++)
    {
        u64 idx = group * blocks + i;
        struct dcorr_bitmap_block *lead = bitmap_blocks_block(map, idx);
        const struct dcorr_bitmap_block *other = page_address(trail[i]);
        bool lv = test_bit(idx, lead_ok);
        bool tv = test_bit(i, trail_read) && bitmap_blocks_valid(map, other, group, i, DCORR_BITMAP_TRAIL);

        if (lv && tv)
        {
            u64 lead_generation = le64_to_cpu(lead->generation);
            u64 trail_generation = le64_to_cpu(other->generation);

            if (trail_generation > lead_generation)
                bitmap_blocks_take(map, idx, trail[i]);
            else if (trail_generation == lead_generation && memcmp(other->bits, lead->bits, sizeof(lead->bits)))
                DCORR_DEV_WARN(map->ti, "block %u of the bitmap of group %llu: copies of one generation differ, taking the leading\n",
                               i, (unsigned long long)group);
            if (trail_generation != lead_generation && map->writable)
            {
                if (trail_generation < lead_generation)
                    set_bit(idx, map->trail_first);
                set_bit(idx, map->dirty);
                (*older)++;
            }
            continue;
        }

        if (!lv && !tv)
        {
            memset(lead->bits, 0xff, sizeof(lead->bits));
            set_bit(idx, map->read_only);
            atomic64_inc(&map->stats->read_only_blocks);
            dcorr_error(map->ti);
            DCORR_DEV_ERR(map->ti, "block %u of the bitmap of group %llu is invalid in both copies, its chunks are read only\n",
                          i, (unsigned long long)group);
            continue;
        }

        if (tv)
            bitmap_blocks_take(map, idx, trail[i]);
        else
            set_bit(idx, map->trail_first);
        if (map->writable)
            set_bit(idx, map->dirty);
        atomic64_inc(&map->stats->single_blocks);
        dcorr_error(map->ti);
        DCORR_DEV_WARN(map->ti, "block %u of the bitmap of group %llu has only its %s copy valid, the next sync writes the other\n",
                       i, (unsigned long long)group, tv ? "trailing" : "leading");
    }
}

/// @brief Frees what bitmap_blocks_init allocated; the struct itself belongs to the caller
void bitmap_blocks_free(struct bitmap_blocks *map)
{
    if (map->pages)
    {
        for (u64 idx = 0; idx < map->nr_blocks; idx++)
        {
            if (map->pages[idx])
                __free_page(map->pages[idx]);
        }
    }
    kvfree(map->pages);
    kvfree(map->ios);
    bitmap_free(map->dirty);
    bitmap_free(map->pending);
    bitmap_free(map->trail_first);
    bitmap_free(map->read_only);
}

/// @brief Allocates the blocks of a bitmap, zeroed, to be read from the lower device by the bitmap that embeds them
/// @details
/// Expected execution context - dcorr_ctr, may sleep. On failure what was
/// allocated is to be freed by bitmap_blocks_free.
/// @param map          The blocks, zeroed by the caller
/// @param ti           The target, for its name in the log
/// @param bdev         The lower device
/// @param sb           The superblock taken, which must outlive the bitmap
/// @param stats        The counters of the device
/// @param writable     Whether the table may write, so that blocks with one valid copy may be repaired
/// @param group_blocks Blocks of one group
/// @param lead_offset  Offset in the header of a group of the leading copy of its blocks
/// @param trail_offset Offset in the header of a group of the trailing copy of the blocks of the group before
/// @return 0, or -ENOMEM
int bitmap_blocks_init(struct bitmap_blocks *map, struct dm_target *ti, struct block_device *bdev,
                       const struct superblock_info *sb, struct dcorr_stats *stats, bool writable, u64 group_blocks,
                       sector_t lead_offset, sector_t trail_offset)
{
    map->ti = ti;
    map->sb = sb;
    map->stats = stats;
    map->bdev = bdev;
    map->writable = writable;
    map->group_blocks = group_blocks;
    map->lead_offset = lead_offset;
    map->trail_offset = trail_offset;
    map->nr_blocks = sb->layout.groups * group_blocks;
    atomic_set(&map->in_flight, 0);
    init_waitqueue_head(&map->wait);

    map->pages = kvcalloc(map->nr_blocks, sizeof(*map->pages), GFP_KERNEL);
    map->ios = kvcalloc(map->nr_blocks, sizeof(*map->ios), GFP_KERNEL);
    map->dirty = bitmap_zalloc(map->nr_blocks, GFP_KERNEL);
    map->pending = bitmap_zalloc(map->nr_blocks, GFP_KERNEL);
    map->trail_first = bitmap_zalloc(map->nr_blocks, GFP_KERNEL);
    map->read_only = bitmap_zalloc(map->nr_blocks, GFP_KERNEL);
    if (!map->pages || !map->ios || !map->dirty || !map->pending || !map->trail_first || !map->read_only)
        return -ENOMEM;

    for (u64 idx = 0; idx < map->nr_blocks; idx++)
    {
        map->pages[idx] = alloc_page(GFP_KERNEL | __GFP_ZERO);
        if (!map->pages[idx])
            return -ENOMEM;
        map->ios[idx].map = map;
    }

    return 0;
}

static void bitmap_blocks_end_io(struct bio *bio)
{
    struct bitmap_io *io = container_of(bio, struct bitmap_io, bio);
    struct bitmap_blocks *map = io->map;

    io->error = blk_status_to_errno(bio->bi_status);
    bio_uninit(bio);
    if (atomic_dec_and_test(&map->in_flight))
        wake_up(&map->wait);
}

/// @brief Writes one copy of a block from RAM, its header rebuilt for the copy
static void bitmap_blocks_submit(struct bitmap_blocks *map, u64 idx, enum dcorr_bitmap_role role)
{
    struct dcorr_bitmap_block *block = bitmap_blocks_block(map, idx);
    struct bitmap_io *io = &map->ios[idx];

    block->group = cpu_to_le64(idx / map->group_blocks);
    block->index = cpu_to_le32(idx % map->group_blocks);
    block->role = cpu_to_le32(role);
    block->crc = cpu_to_le64(bitmap_blocks_crc(block, map->sb->salt));

    io->error = 0;
    bio_init(&io->bio, map->bdev, &io->bvec, 1, REQ_OP_WRITE | REQ_SYNC);
    io->bio.bi_iter.bi_sector = bitmap_blocks_sector(map, idx, role);
    io->bio.bi_end_io = bitmap_blocks_end_io;
    __bio_add_page(&io->bio, map->pages[idx], DCORR_BITMAP_BLOCK_BYTES, 0);
    atomic_inc(&map->in_flight);
    submit_bio(&io->bio);
}

/// @brief The copy of a block written first: the leading one, unless the trailing one is not known to be valid
static enum dcorr_bitmap_role bitmap_blocks_first_role(struct bitmap_blocks *map, u64 idx)
{
    return test_bit(idx, map->trail_first) ? DCORR_BITMAP_TRAIL : DCORR_BITMAP_LEAD;
}

/// @brief Writes the first copy of every changed block, with the next generation, and waits for them
/// @details
/// Called by a sync of the data cache after the flush that made the data of the
/// new bits durable, with no write back in flight, so that no bit changes. The
/// caller flushes afterwards. The other copy keeps the generation before, so a
/// write torn by a crash leaves it. A block whose write failed is dirty again.
///
/// Expected execution context - the worker of the data cache, or postsuspend; may sleep.
/// @return The number of blocks written, or the error of the first write that failed
int bitmap_blocks_write_first(struct bitmap_blocks *map)
{
    unsigned long idx;
    int written = 0;
    int r = 0;

    for_each_set_bit(idx, map->dirty, map->nr_blocks)
    {
        struct dcorr_bitmap_block *block = bitmap_blocks_block(map, idx);

        clear_bit(idx, map->dirty);
        set_bit(idx, map->pending);
        block->generation = cpu_to_le64(le64_to_cpu(block->generation) + 1);
        bitmap_blocks_submit(map, idx, bitmap_blocks_first_role(map, idx));
        written++;
    }
    dcorr_might_wait_completion();
    wait_event(map->wait, !atomic_read(&map->in_flight));

    for_each_set_bit(idx, map->pending, map->nr_blocks)
    {
        if (!map->ios[idx].error)
            continue;
        if (!r)
            r = map->ios[idx].error;
        clear_bit(idx, map->pending);
        set_bit(idx, map->dirty);
        atomic64_inc(&map->stats->bitmap_write_errors);
        dcorr_error(map->ti);
        DCORR_DEV_ERR_LIMIT(map->ti, DCORR_LIMIT_BITMAP_WRITE, "block %llu of the bitmap of group %llu failed to write, err=%d\n",
                            (unsigned long long)(idx % map->group_blocks),
                            (unsigned long long)(idx / map->group_blocks), map->ios[idx].error);
    }

    return r ? r : written;
}

/// @brief Writes the other copy of every block written by bitmap_blocks_write_first, and waits for them
/// @details
/// Called once the lower device has flushed the first copies. A copy that
/// fails is counted, and is written first with the next change of its block.
/// The caller flushes afterwards, if any was sent.
///
/// Expected execution context - the worker of the data cache, or postsuspend; may sleep.
/// @return Number of copies sent to the lower device, those that failed to write among them
unsigned int bitmap_blocks_write_second(struct bitmap_blocks *map)
{
    unsigned int sent = 0;
    unsigned long idx;

    for_each_set_bit(idx, map->pending, map->nr_blocks)
    {
        enum dcorr_bitmap_role role = bitmap_blocks_first_role(map, idx) == DCORR_BITMAP_LEAD ? DCORR_BITMAP_TRAIL
                                                                                              : DCORR_BITMAP_LEAD;

        bitmap_blocks_submit(map, idx, role);
        sent++;
    }
    dcorr_might_wait_completion();
    wait_event(map->wait, !atomic_read(&map->in_flight));

    for_each_set_bit(idx, map->pending, map->nr_blocks)
    {
        struct bitmap_io *io = &map->ios[idx];
        bool trail = le32_to_cpu(bitmap_blocks_block(map, idx)->role) == DCORR_BITMAP_TRAIL;

        clear_bit(idx, map->pending);
        assign_bit(idx, map->trail_first, io->error && trail);
        if (!io->error)
            continue;
        atomic64_inc(&map->stats->bitmap_write_errors);
        dcorr_error(map->ti);
        DCORR_DEV_ERR_LIMIT(map->ti, DCORR_LIMIT_BITMAP_COPY_WRITE, "%s copy of block %llu of the bitmap of group %llu failed to write, err=%d\n",
                            trail ? "trailing" : "leading", (unsigned long long)(idx % map->group_blocks),
                            (unsigned long long)(idx / map->group_blocks), io->error);
    }

    return sent;
}

/// @brief Makes the blocks written by bitmap_blocks_write_first dirty again, when the flush after them failed
void bitmap_blocks_abort(struct bitmap_blocks *map)
{
    unsigned long idx;

    for_each_set_bit(idx, map->pending, map->nr_blocks)
    {
        clear_bit(idx, map->pending);
        set_bit(idx, map->dirty);
    }
}
