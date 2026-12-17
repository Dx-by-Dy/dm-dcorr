#include <linux/bitmap.h>
#include <linux/device-mapper.h>
#include <linux/crc64.h>
#include <linux/ktime.h>
#include <linux/mm.h>
#include <linux/slab.h>
#include <linux/string.h>

#include "dm-dcorr.h"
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
static bool bitmap_blocks_valid(const struct bitmap_blocks *map, const struct dcorr_bitmap_block *block, u64 group,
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

/// @brief The number of the table in the trace (D40), see dcorr_ctx.trace_id
unsigned int bitmap_blocks_trace_id(const struct bitmap_blocks *map)
{
    const struct dcorr_ctx *dc = READ_ONCE(map->ti->private);

    return dc ? dc->trace_id : 0;
}

/// @brief Emits an event of a block, if the tracepoint is on
/// @details The copy and the generation are those in the header of the block, as bitmap_blocks_submit built it last.
void bitmap_blocks_trace(const struct bitmap_blocks *map, enum dcorr_trace_block e, u64 idx, int ok, int bit)
{
    const struct dcorr_bitmap_block *block = bitmap_blocks_block(map, idx);
    bool write = e == DCORR_TRACE_BLOCK_WRITE || e == DCORR_TRACE_BLOCK_DONE;

    if (trace_dcorr_block_enabled())
        trace_dcorr_block(bitmap_blocks_trace_id(map), e, map->kind->log, idx,
                          !write ? -1 : le32_to_cpu(block->role) == map->kind->lead_role ? 1 : 2,
                          write ? (s64)le64_to_cpu(block->generation) : -1, ok, bit);
}

/// @brief Where a copy of a block lies on the lower device
static sector_t bitmap_blocks_sector(const struct bitmap_blocks *map, u64 idx, enum dcorr_bitmap_role role)
{
    const struct dcorr_layout *layout = &map->sb->layout;
    u64 group = idx / map->group_blocks;
    u64 index = idx % map->group_blocks;

    if (role == map->kind->lead_role)
        return dcorr_group_start(layout, group) + map->lead_offset + index * DCORR_BITMAP_BLOCK_SECTORS;
    return dcorr_group_start(layout, (group + 1) % layout->groups) + map->trail_offset +
           index * DCORR_BITMAP_BLOCK_SECTORS;
}

/// @brief Takes a copy of a block read from the trailing place into RAM
static void bitmap_blocks_take(struct bitmap_blocks *map, u64 idx, struct page *page)
{
    memcpy(bitmap_blocks_block(map, idx), page_address(page), DCORR_BITMAP_BLOCK_BYTES);
}

/// @brief Chooses the copy of a block, once both have been read
/// @details See bitmap_blocks_choose.
/// @param i    Its index in the group
/// @param page The trailing copy
/// @param lv   Whether the leading copy, in RAM already, is valid
/// @param tv   Whether the trailing one is
static void bitmap_blocks_choose_one(struct bitmap_blocks *map, u64 group, unsigned int i, struct page *page, bool lv,
                                     bool tv, u64 *older)
{
    const struct bitmap_kind *kind = map->kind;
    u64 idx = group * map->group_blocks + i;
    struct dcorr_bitmap_block *lead = bitmap_blocks_block(map, idx);
    const struct dcorr_bitmap_block *other = page_address(page);

    if (lv && tv)
    {
        u64 lead_generation = le64_to_cpu(lead->generation);
        u64 trail_generation = le64_to_cpu(other->generation);

        if (trail_generation > lead_generation)
            bitmap_blocks_take(map, idx, page);
        else if (trail_generation == lead_generation && memcmp(other->bits, lead->bits, sizeof(lead->bits)))
            DCORR_DEV_WARN(map->ti, "block %u of the %s of group %llu: copies of one generation differ, taking the leading\n",
                           i, kind->name, (unsigned long long)group);
        if (trail_generation != lead_generation && map->writable)
        {
            if (trail_generation < lead_generation)
                set_bit(idx, map->trail_first);
            set_bit(idx, map->dirty);
            (*older)++;
        }
        return;
    }

    if (!lv && !tv)
    {
        memset(lead->bits, 0xff, sizeof(lead->bits));
        atomic64_inc(map->invalid);
        dcorr_error(map->ti, group);
        if (kind->rewrite_invalid)
        {
            lead->generation = 0;
            if (map->writable)
                set_bit(idx, map->dirty);
            DCORR_DEV_ERR(map->ti, "block %u of the %s of group %llu is invalid in both copies, all its bits are taken as set\n",
                          i, kind->name, (unsigned long long)group);
            return;
        }
        set_bit(idx, map->read_only);
        DCORR_DEV_ERR(map->ti, "block %u of the %s of group %llu is invalid in both copies, its chunks are read only\n",
                      i, kind->name, (unsigned long long)group);
        return;
    }

    if (tv)
        bitmap_blocks_take(map, idx, page);
    else
        set_bit(idx, map->trail_first);
    if (map->writable)
        set_bit(idx, map->dirty);
    atomic64_inc(map->single);
    dcorr_error(map->ti, group);
    DCORR_DEV_WARN(map->ti, "block %u of the %s of group %llu has only its %s copy valid, the next sync writes the other\n",
                   i, kind->name, (unsigned long long)group, tv ? "trailing" : "leading");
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
/// none gets every bit set, and is read only, or written again by the next
/// sync if its kind says so.
static void bitmap_blocks_choose(struct bitmap_blocks *map, u64 group, const unsigned long *lead_ok,
                                 struct page **trail, const unsigned long *trail_read, u64 *older)
{
    u64 blocks = map->group_blocks;

    for (unsigned int i = 0; i < blocks; i++)
    {
        u64 idx = group * blocks + i;
        const struct dcorr_bitmap_block *block = bitmap_blocks_block(map, idx);
        const struct dcorr_bitmap_block *other = page_address(trail[i]);
        bool lv = test_bit(idx, lead_ok);
        bool tv = test_bit(i, trail_read) && bitmap_blocks_valid(map, other, group, i, map->kind->trail_role);
        s64 lead_generation = lv ? (s64)le64_to_cpu(block->generation) : -1;

        bitmap_blocks_choose_one(map, group, i, trail[i], lv, tv, older);
        if (trace_dcorr_take_enabled())
            trace_dcorr_take(bitmap_blocks_trace_id(map), map->kind->log, idx, lead_generation,
                             tv ? (s64)le64_to_cpu(other->generation) : -1,
                             lv || tv ? (s64)le64_to_cpu(block->generation) : 0, test_bit(idx, map->trail_first) ? 2 : 1,
                             test_bit(idx, map->dirty), map->writable);
    }
}

/// @brief What bitmap_blocks_load reads of each header, and keeps between the groups
struct bitmap_blocks_load
{
    /// @brief The trailing copies read from the header of a group, and from that of group 0, which go last
    struct page **trail;
    struct page **first_trail;

    /// @brief Which of those read, and which leading copies are valid
    unsigned long *trail_read;
    unsigned long *first_read;
    unsigned long *lead_ok;

    /// @brief Blocks whose copies have different generations, see bitmap_blocks_choose
    u64 older;
};

/// @brief The page a piece of a header is read into: the superblock, a leading block in RAM, a trailing block
static struct page *bitmap_blocks_piece(struct bitmap_blocks *const *maps, unsigned int nr,
                                        struct bitmap_blocks_load *loads, struct page *sb_page, u64 group,
                                        unsigned int p)
{
    if (sb_page && !p--)
        return sb_page;
    for (unsigned int m = 0; m < nr; m++)
    {
        u64 blocks = maps[m]->group_blocks;

        if (p < blocks)
            return maps[m]->pages[group * blocks + p];
        if (p < 2 * blocks)
            return (group ? loads[m].trail : loads[m].first_trail)[p - blocks];
        p -= 2 * blocks;
    }
    return NULL;
}

/// @brief Reads the range of the header of a group that holds the bitmaps given, and its superblock if sb_page
/// @details
/// The leading blocks go straight into RAM, the rest into the pages of loads.
/// One request for all; if it fails, one for each block, and those that fail
/// are marked as not read.
/// @param read Set for each piece that read, in the order they lie
static void bitmap_blocks_read_header(struct bitmap_blocks *const *maps, unsigned int nr,
                                      struct bitmap_blocks_load *loads, struct page *sb_page, u64 group,
                                      unsigned int pieces, struct bio_vec *bvecs, unsigned long *read)
{
    struct bitmap_blocks *first = maps[0];
    sector_t start = dcorr_group_start(&first->sb->layout, group) +
                     (sb_page ? 0 : first->lead_offset);
    struct bio bio;
    int r;

    bio_init(&bio, first->bdev, bvecs, pieces, REQ_OP_READ);
    bio.bi_iter.bi_sector = start;
    for (unsigned int p = 0; p < pieces; p++)
        __bio_add_page(&bio, bitmap_blocks_piece(maps, nr, loads, sb_page, group, p), DCORR_BITMAP_BLOCK_BYTES, 0);
    r = dcorr_submit_bio_wait(&bio);
    bio_uninit(&bio);

    if (!r)
    {
        bitmap_fill(read, pieces);
        return;
    }

    bitmap_zero(read, pieces);
    for (unsigned int p = 0; p < pieces; p++)
    {
        struct page *page = bitmap_blocks_piece(maps, nr, loads, sb_page, group, p);

        if (!bdev_rw_virt(first->bdev, start + p * DCORR_BITMAP_BLOCK_SECTORS, page_address(page),
                          DCORR_BITMAP_BLOCK_BYTES, REQ_OP_READ))
            __set_bit(p, read);
    }
    dcorr_error(first->ti, group);
    DCORR_DEV_ERR(first->ti, "the header of group %llu failed to read, err=%d, %u of its %u blocks fail\n",
                  (unsigned long long)group, r, pieces - bitmap_weight(read, pieces), pieces);
}

static void bitmap_blocks_load_free(struct bitmap_blocks *const *maps, unsigned int nr,
                                    struct bitmap_blocks_load *loads)
{
    for (unsigned int m = 0; loads && m < nr; m++)
    {
        if (loads[m].trail)
        {
            for (unsigned int i = 0; i < 2 * maps[m]->group_blocks; i++)
            {
                if (loads[m].trail[i])
                    __free_page(loads[m].trail[i]);
            }
        }
        kfree(loads[m].trail);
        bitmap_free(loads[m].trail_read);
        bitmap_free(loads[m].first_read);
        bitmap_free(loads[m].lead_ok);
    }
    kfree(loads);
}

/// @brief Reads bitmaps that lie one after another in the headers, and checks the superblock of every group but
/// 0 and 1 if superblocks
/// @details
/// Expected execution context - preresume, may sleep.
/// @param maps        The bitmaps, in the order they lie in a header, the trailing copy of each after its leading one
/// @param superblocks Whether the first lies right after the superblock, which is read and checked too
/// @return 0, or -ENOMEM
static int bitmap_blocks_load(struct bitmap_blocks *const *maps, unsigned int nr, bool superblocks)
{
    const struct superblock_info *sb = maps[0]->sb;
    const struct dcorr_layout *layout = &sb->layout;
    struct bitmap_blocks_load *loads = kcalloc(nr, sizeof(*loads), GFP_KERNEL);
    unsigned int pieces = superblocks ? 1 : 0;
    struct page *sb_page = NULL;
    struct bio_vec *bvecs = NULL;
    unsigned long *read = NULL;
    ktime_t begin = ktime_get();
    int r = -ENOMEM;

    if (!loads)
        goto out;
    for (unsigned int m = 0; m < nr; m++)
    {
        u64 blocks = maps[m]->group_blocks;

        WARN_ON_ONCE(maps[m]->trail_offset != maps[m]->lead_offset + blocks * DCORR_BITMAP_BLOCK_SECTORS);
        WARN_ON_ONCE(m && maps[m]->lead_offset != maps[m - 1]->trail_offset +
                                                      maps[m - 1]->group_blocks * DCORR_BITMAP_BLOCK_SECTORS);
        pieces += 2 * blocks;
        loads[m].trail = kcalloc(2 * blocks, sizeof(*loads[m].trail), GFP_KERNEL);
        loads[m].trail_read = bitmap_zalloc(blocks, GFP_KERNEL);
        loads[m].first_read = bitmap_zalloc(blocks, GFP_KERNEL);
        loads[m].lead_ok = bitmap_zalloc(maps[m]->nr_blocks, GFP_KERNEL);
        if (!loads[m].trail || !loads[m].trail_read || !loads[m].first_read || !loads[m].lead_ok)
            goto out;
        loads[m].first_trail = loads[m].trail + blocks;
        for (unsigned int i = 0; i < 2 * blocks; i++)
        {
            loads[m].trail[i] = alloc_page(GFP_KERNEL);
            if (!loads[m].trail[i])
                goto out;
        }
    }
    WARN_ON_ONCE(superblocks && maps[0]->lead_offset != DCORR_SUPERBLOCK_SECTORS);
    bvecs = kcalloc(pieces, sizeof(*bvecs), GFP_KERNEL);
    read = bitmap_zalloc(pieces, GFP_KERNEL);
    if (superblocks)
        sb_page = alloc_page(GFP_KERNEL);
    if (!bvecs || !read || (superblocks && !sb_page))
        goto out;

    for (u64 group = 0; group < layout->groups; group++)
    {
        unsigned int p = superblocks ? 1 : 0;

        bitmap_blocks_read_header(maps, nr, loads, sb_page, group, pieces, bvecs, read);

        if (superblocks && group >= 2)
        {
            const char *reason = test_bit(0, read) ? superblock_verify(page_address(sb_page), group, sb)
                                                   : "read failed";

            if (reason)
            {
                atomic64_inc(&maps[0]->stats->bad_superblocks);
                dcorr_error(maps[0]->ti, group);
                DCORR_DEV_WARN(maps[0]->ti, "the superblock of group %llu is not valid: %s\n",
                               (unsigned long long)group,
                               reason);
            }
        }

        for (unsigned int m = 0; m < nr; m++)
        {
            struct bitmap_blocks *map = maps[m];
            struct bitmap_blocks_load *load = &loads[m];
            u64 blocks = map->group_blocks;

            for (unsigned int i = 0; i < blocks; i++)
            {
                u64 idx = group * blocks + i;

                if (test_bit(p + i, read) &&
                    bitmap_blocks_valid(map, bitmap_blocks_block(map, idx), group, i, map->kind->lead_role))
                    __set_bit(idx, load->lead_ok);
                assign_bit(i, group ? load->trail_read : load->first_read, test_bit(p + blocks + i, read));
            }
            p += 2 * blocks;

            // The header of group 0 holds the trailing copy of the last group, chosen at the end.
            if (group)
                bitmap_blocks_choose(map, group - 1, load->lead_ok, load->trail, load->trail_read, &load->older);
        }
    }

    for (unsigned int m = 0; m < nr; m++)
    {
        struct bitmap_blocks *map = maps[m];

        bitmap_blocks_choose(map, layout->groups - 1, loads[m].lead_ok, loads[m].first_trail, loads[m].first_read,
                             &loads[m].older);
        DCORR_DEV_INFO(map->ti, "%s of %llu groups read in %lld ms\n",
                       map->kind->name, (unsigned long long)layout->groups, ktime_ms_delta(ktime_get(), begin));
        if (loads[m].older)
            DCORR_DEV_INFO(map->ti, "%llu blocks of the %s have an older copy, the next sync writes both\n",
                           (unsigned long long)loads[m].older, map->kind->name);
    }
    r = 0;

out:
    bitmap_blocks_load_free(maps, nr, loads);
    if (sb_page)
        __free_page(sb_page);
    bitmap_free(read);
    kfree(bvecs);
    return r;
}

/// @brief Reads from the lower device those of the bitmaps not read yet, on the first resume of the table
/// @details
/// Reads the header of every group, see bitmap_blocks_load: a block is taken
/// from its valid copy with the larger generation. Not in the constructor: on
/// a reload the constructor of the new table runs while the old one still
/// writes, and the bits it sets after that would be missed. By the first
/// resume of the new table the old one is suspended and its suspend has
/// written its bitmaps, or the new table has taken one, see written_take_over;
/// those not read yet are the last ones in a header, and the superblocks are
/// checked only if the first is among them. A later resume of the same table
/// keeps the bitmaps in RAM: after a sync that failed, they hold bits the
/// device does not.
///
/// Expected execution context - preresume, may sleep.
/// @param maps The bitmaps, in the order they lie in a header, the first right after the superblock
/// @param shut Whether the table is shut, so that they are read again at its next resume, see bitmap_blocks_forget
/// @return 0, or -ENOMEM, which fails the resume
int bitmap_blocks_load_once(struct bitmap_blocks *const *maps, unsigned int nr, bool shut)
{
    unsigned int first = 0;
    int r;

    while (first < nr && maps[first]->loaded)
        first++;
    if (first == nr)
        return 0;

    r = bitmap_blocks_load(maps + first, nr - first, !first);
    if (r)
    {
        DCORR_DEV_ERR(maps[0]->ti, "the %s cannot be read for want of memory, err=%d\n",
                      maps[first]->kind->name, r);
        return r;
    }
    for (unsigned int m = first; m < nr; m++)
    {
        maps[m]->loaded = true;
        maps[m]->unsure = shut;
    }
    return 0;
}

/// @brief Forgets a bitmap that a table shut has read, so that the next resume reads it again (D50)
/// @details
/// The copies were read while the lower device refused to flush, so it may
/// have dropped one of them since. The table has changed nothing in the
/// bitmap. One it had before, or took from the table it replaced, holds bits
/// the device does not, and stays.
///
/// Expected execution context - postsuspend, once the worker is cancelled.
/// @return Whether it was forgotten
bool bitmap_blocks_forget(struct bitmap_blocks *map)
{
    if (!map->unsure)
        return false;

    atomic64_sub(bitmap_weight(map->read_only, map->nr_blocks), map->invalid);
    bitmap_zero(map->dirty, map->nr_blocks);
    bitmap_zero(map->trail_first, map->nr_blocks);
    bitmap_zero(map->read_only, map->nr_blocks);
    map->loaded = false;
    map->unsure = false;

    return true;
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

/// @brief Allocates the blocks of a bitmap, zeroed, to be read from the lower device by bitmap_blocks_load_once
/// @details
/// Expected execution context - dcorr_ctr, may sleep. On failure what was
/// allocated is to be freed by bitmap_blocks_free. The caller sets the
/// counters.
/// @param map          The blocks, zeroed by the caller
/// @param kind         Which bitmap it is
/// @param ti           The target, for its name in the log
/// @param bdev         The lower device
/// @param sb           The superblock taken, which must outlive the bitmap
/// @param stats        The counters of the device
/// @param writable     Whether the table may write, so that blocks with one valid copy may be repaired
/// @param group_blocks Blocks of one group
/// @param lead_offset  Offset in the header of a group of the leading copy of its blocks
/// @param trail_offset Offset in the header of a group of the trailing copy of the blocks of the group before
/// @return 0, or -ENOMEM
int bitmap_blocks_init(struct bitmap_blocks *map, const struct bitmap_kind *kind, struct dm_target *ti,
                       struct block_device *bdev, const struct superblock_info *sb, struct dcorr_stats *stats,
                       bool writable, u64 group_blocks, sector_t lead_offset, sector_t trail_offset)
{
    map->kind = kind;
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
/// @details No other write of the block may be in flight, as both use its page and its struct bitmap_io.
/// @param flags What the write takes besides REQ_OP_WRITE | REQ_SYNC, as REQ_FUA
void bitmap_blocks_submit(struct bitmap_blocks *map, u64 idx, enum dcorr_bitmap_role role, blk_opf_t flags)
{
    struct dcorr_bitmap_block *block = bitmap_blocks_block(map, idx);
    struct bitmap_io *io = &map->ios[idx];

    block->group = cpu_to_le64(idx / map->group_blocks);
    block->index = cpu_to_le32(idx % map->group_blocks);
    block->role = cpu_to_le32(role);
    block->crc = cpu_to_le64(bitmap_blocks_crc(block, map->sb->salt));

    io->error = 0;
    bio_init(&io->bio, map->bdev, &io->bvec, 1, REQ_OP_WRITE | REQ_SYNC | flags);
    io->bio.bi_iter.bi_sector = bitmap_blocks_sector(map, idx, role);
    io->bio.bi_end_io = bitmap_blocks_end_io;
    __bio_add_page(&io->bio, map->pages[idx], DCORR_BITMAP_BLOCK_BYTES, 0);
    if (map->writes)
        atomic64_inc(map->writes);
    atomic_inc(&map->in_flight);
    bitmap_blocks_trace(map, DCORR_TRACE_BLOCK_WRITE, idx, -1, -1);
    submit_bio(&io->bio);
}

/// @brief The copy of a block written first: the leading one, unless the trailing one is not known to be valid
enum dcorr_bitmap_role bitmap_blocks_first_role(struct bitmap_blocks *map, u64 idx)
{
    return test_bit(idx, map->trail_first) ? map->kind->trail_role : map->kind->lead_role;
}

/// @brief Ends the write of the second copy of a block, once it has completed
/// @details
/// A copy that failed is counted, and if it is the trailing one, it is written
/// first with the next change of its block.
void bitmap_blocks_second_done(struct bitmap_blocks *map, u64 idx)
{
    struct bitmap_io *io = &map->ios[idx];
    bool trail = le32_to_cpu(bitmap_blocks_block(map, idx)->role) == map->kind->trail_role;

    bitmap_blocks_trace(map, DCORR_TRACE_BLOCK_DONE, idx, !io->error, -1);
    assign_bit(idx, map->trail_first, io->error && trail);
    if (!io->error)
        return;
    atomic64_inc(map->write_errors);
    dcorr_error(map->ti, idx / map->group_blocks);
    DCORR_DEV_ERR_LIMIT(map->ti, DCORR_LIMIT_BITMAP_COPY_WRITE, "%s copy of block %llu of the %s of group %llu failed to write, err=%d\n",
                        trail ? "trailing" : "leading", (unsigned long long)(idx % map->group_blocks), map->kind->name,
                        (unsigned long long)(idx / map->group_blocks), io->error);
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
        bitmap_blocks_submit(map, idx, bitmap_blocks_first_role(map, idx), 0);
        written++;
    }
    dcorr_might_wait_completion();
    wait_event(map->wait, !atomic_read(&map->in_flight));

    for_each_set_bit(idx, map->pending, map->nr_blocks)
    {
        bitmap_blocks_trace(map, DCORR_TRACE_BLOCK_DONE, idx, !map->ios[idx].error, -1);
        if (!map->ios[idx].error)
            continue;
        if (!r)
            r = map->ios[idx].error;
        clear_bit(idx, map->pending);
        set_bit(idx, map->dirty);
        atomic64_inc(map->write_errors);
        dcorr_error(map->ti, idx / map->group_blocks);
        DCORR_DEV_ERR_LIMIT(map->ti, DCORR_LIMIT_BITMAP_WRITE, "block %llu of the %s of group %llu failed to write, err=%d\n",
                            (unsigned long long)(idx % map->group_blocks), map->kind->name,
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
        enum dcorr_bitmap_role role = bitmap_blocks_first_role(map, idx) == map->kind->lead_role
                                          ? map->kind->trail_role
                                          : map->kind->lead_role;

        bitmap_blocks_submit(map, idx, role, 0);
        sent++;
    }
    dcorr_might_wait_completion();
    wait_event(map->wait, !atomic_read(&map->in_flight));

    for_each_set_bit(idx, map->pending, map->nr_blocks)
    {
        clear_bit(idx, map->pending);
        bitmap_blocks_second_done(map, idx);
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
