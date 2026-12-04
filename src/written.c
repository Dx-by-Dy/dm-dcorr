#include <linux/bitmap.h>
#include <linux/device-mapper.h>
#include <linux/ktime.h>
#include <linux/mm.h>
#include <linux/slab.h>
#include <linux/string.h>

#include "written.h"
#include "log.h"
#include "waits.h"

static struct dcorr_bitmap_block *written_block(const struct written_map *map, u64 idx)
{
    return bitmap_blocks_block(&map->blocks, idx);
}

/// @brief Slots of a group that is not short, a bit for each in the bitmap of the group
static u64 written_group_slots(const struct written_map *map)
{
    return map->blocks.sb->layout.group_regions * map->blocks.sb->layout.region_chunks;
}

/// @brief The block of a slot, and its bit in the block
static u64 written_locate(const struct written_map *map, u64 slot, unsigned int *bit)
{
    u64 index = slot % written_group_slots(map);

    *bit = index % DCORR_BITMAP_BLOCK_BITS;
    return slot / written_group_slots(map) * map->blocks.sb->layout.bitmap_blocks + index / DCORR_BITMAP_BLOCK_BITS;
}

/// @brief Whether the chunk in a slot has been written back since the format
/// @details Expected execution context - any; the data cache calls it under its lock.
bool written_test(struct written_map *map, u64 slot)
{
    unsigned int bit;
    u64 idx = written_locate(map, slot, &bit);

    return test_bit_le(bit, written_block(map, idx)->bits);
}

/// @brief Records that the chunk in a slot has been written back, for the next sync
/// @details Expected execution context - the completion of a write back, under the lock of the data cache.
void written_set(struct written_map *map, u64 slot)
{
    unsigned int bit;
    u64 idx = written_locate(map, slot, &bit);
    struct dcorr_bitmap_block *block = written_block(map, idx);

    if (test_bit_le(bit, block->bits))
        return;
    set_bit_le(bit, block->bits);
    set_bit(idx, map->blocks.dirty);
}

/// @brief Clears the bits of slots from one on, up to the end of its block of the bitmap
/// @details
/// A run of slots of one group within one block is a run of bits. Clears at
/// most chunks bits; the caller goes on from the slot after them.
///
/// Expected execution context - the worker of the data cache, under its lock,
/// so that no sync writes the block meanwhile.
/// @param map     The bitmap
/// @param slot    The slot number of the first chunk
/// @param chunks  How many chunks are left to clear
/// @param done    Set to how many chunks this call covered, at least 1
/// @param cleared Bit at + i is set for the chunk i of the call if its bit was set
/// @param at      Where the first chunk of the call goes in cleared
/// @return Whether a bit was set before
bool written_clear(struct written_map *map, u64 slot, u64 chunks, u64 *done, unsigned long *cleared,
                   unsigned int at)
{
    unsigned int bit;
    u64 idx = written_locate(map, slot, &bit);
    struct dcorr_bitmap_block *block = written_block(map, idx);
    u64 group_left = written_group_slots(map) - slot % written_group_slots(map);
    bool any = false;

    *done = min3(chunks, (u64)(DCORR_BITMAP_BLOCK_BITS - bit), group_left);
    for (u64 i = 0; i < *done; i++)
    {
        if (test_and_clear_bit_le(bit + i, block->bits))
        {
            any = true;
            __set_bit(at + i, cleared);
        }
    }
    if (any)
        set_bit(idx, map->blocks.dirty);

    return any;
}

/// @brief Whether a range of slots touches a block invalid in both copies
/// @details
/// The blocks of the range are numbered in order, so the blocks between its
/// first and its last are checked; one between them that covers only parity
/// slots is checked too, which errs on the side of refusing.
/// @param map   The bitmap
/// @param first The slot number of the first chunk of the range
/// @param last  The slot number of its last chunk
bool written_range_read_only(struct written_map *map, u64 first, u64 last)
{
    unsigned int bit;

    first = written_locate(map, first, &bit);
    last = written_locate(map, last, &bit);

    return find_next_bit(map->blocks.read_only, last + 1, first) <= last;
}

/// @brief Reads the used range of the header of a group: its superblock, its leading bitmap, the trailing one
/// of the group before
/// @details
/// The leading blocks go straight into RAM, the rest into the pages given. One
/// request for all; if it fails, one for each block, and those that fail are
/// marked as not read.
/// @param read Set for each piece that read: bit 0 the superblock, 1 + i the leading block i,
///             1 + blocks + i the trailing block i
static void written_read_header(struct written_map *map, u64 group, struct page *sb_page, struct page **trail,
                                struct bio_vec *bvecs, unsigned long *read)
{
    const struct dcorr_layout *layout = &map->blocks.sb->layout;
    u64 blocks = layout->bitmap_blocks;
    unsigned int pieces = 1 + 2 * blocks;
    sector_t start = dcorr_group_start(layout, group);
    struct bio bio;
    int r;

    bio_init(&bio, map->blocks.bdev, bvecs, pieces, REQ_OP_READ);
    bio.bi_iter.bi_sector = start;
    for (unsigned int p = 0; p < pieces; p++)
    {
        struct page *page = !p            ? sb_page
                            : p <= blocks ? map->blocks.pages[group * blocks + p - 1]
                                          : trail[p - 1 - blocks];

        __bio_add_page(&bio, page, DCORR_BITMAP_BLOCK_BYTES, 0);
    }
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
        struct page *page = !p            ? sb_page
                            : p <= blocks ? map->blocks.pages[group * blocks + p - 1]
                                          : trail[p - 1 - blocks];

        if (!bdev_rw_virt(map->blocks.bdev, start + p * DCORR_BITMAP_BLOCK_SECTORS, page_address(page),
                          DCORR_BITMAP_BLOCK_BYTES, REQ_OP_READ))
            __set_bit(p, read);
    }
    dcorr_error(map->blocks.ti);
    DCORR_DEV_ERR(map->blocks.ti, "the header of group %llu failed to read, err=%d, %u of its %u blocks fail\n",
                  (unsigned long long)group, r, pieces - bitmap_weight(read, pieces), pieces);
}

/// @brief Reads the bitmap of every group, and checks the superblock of every group but 0 and 1
/// @details
/// Expected execution context - preresume, may sleep.
/// @return 0, or -ENOMEM
static int written_load(struct written_map *map)
{
    const struct dcorr_layout *layout = &map->blocks.sb->layout;
    u64 blocks = layout->bitmap_blocks;
    unsigned int pieces = 1 + 2 * blocks;
    struct page **trail = kcalloc(2 * blocks, sizeof(*trail), GFP_KERNEL);
    struct page **first_trail;
    struct bio_vec *bvecs = kcalloc(pieces, sizeof(*bvecs), GFP_KERNEL);
    unsigned long *read = bitmap_zalloc(pieces, GFP_KERNEL);
    unsigned long *first_read = bitmap_zalloc(blocks, GFP_KERNEL);
    unsigned long *trail_read = bitmap_zalloc(blocks, GFP_KERNEL);
    unsigned long *lead_ok = bitmap_zalloc(map->blocks.nr_blocks, GFP_KERNEL);
    struct page *sb_page = alloc_page(GFP_KERNEL);
    ktime_t begin = ktime_get();
    u64 older = 0;
    int r = -ENOMEM;

    if (!trail || !bvecs || !read || !first_read || !trail_read || !lead_ok || !sb_page)
        goto out;
    first_trail = trail + blocks;
    for (unsigned int i = 0; i < 2 * blocks; i++)
    {
        trail[i] = alloc_page(GFP_KERNEL);
        if (!trail[i])
            goto out;
    }

    for (u64 group = 0; group < layout->groups; group++)
    {
        // The header of group 0 holds the trailing copy of the last group, chosen at the end.
        struct page **pages = group ? trail : first_trail;
        const char *reason;

        written_read_header(map, group, sb_page, pages, bvecs, read);

        if (group >= 2)
        {
            reason = test_bit(0, read) ? superblock_verify(page_address(sb_page), group, map->blocks.sb)
                                       : "read failed";
            if (reason)
            {
                atomic64_inc(&map->blocks.stats->bad_superblocks);
                dcorr_error(map->blocks.ti);
                DCORR_DEV_WARN(map->blocks.ti, "the superblock of group %llu is not valid: %s\n",
                               (unsigned long long)group,
                               reason);
            }
        }

        for (unsigned int i = 0; i < blocks; i++)
        {
            u64 idx = group * blocks + i;

            if (test_bit(1 + i, read) &&
                bitmap_blocks_valid(&map->blocks, written_block(map, idx), group, i, DCORR_BITMAP_LEAD))
                __set_bit(idx, lead_ok);
            assign_bit(i, group ? trail_read : first_read, test_bit(1 + blocks + i, read));
        }

        if (group)
            bitmap_blocks_choose(&map->blocks, group - 1, lead_ok, trail, trail_read, &older);
    }
    bitmap_blocks_choose(&map->blocks, layout->groups - 1, lead_ok, first_trail, first_read, &older);

    DCORR_DEV_INFO(map->blocks.ti, "bitmap of %llu groups read in %lld ms\n",
                   (unsigned long long)layout->groups,
                   ktime_ms_delta(ktime_get(), begin));
    if (older)
        DCORR_DEV_INFO(map->blocks.ti, "%llu blocks of the bitmap have an older copy, the next sync writes both\n",
                       (unsigned long long)older);
    r = 0;

out:
    if (trail)
    {
        for (unsigned int i = 0; i < 2 * blocks; i++)
        {
            if (trail[i])
                __free_page(trail[i]);
        }
    }
    if (sb_page)
        __free_page(sb_page);
    bitmap_free(lead_ok);
    bitmap_free(trail_read);
    bitmap_free(first_read);
    bitmap_free(read);
    kfree(bvecs);
    kfree(trail);
    return r;
}

/// @brief Frees the bitmap
void written_destroy(struct written_map *map)
{
    bitmap_blocks_free(&map->blocks);
    kfree(map);
}

/// @brief Allocates the bitmap, to be read from the lower device by written_load_once
/// @details
/// Expected execution context - dcorr_ctr, may sleep.
/// @param ti       The target, for its name in the log; ti->error is set on failure
/// @param bdev     The lower device
/// @param sb       The superblock taken, which must outlive the bitmap
/// @param stats    The counters of the device
/// @param writable Whether the table may write, so that blocks with one valid copy may be repaired
/// @return The bitmap, or an ERR_PTR
struct written_map *written_create(struct dm_target *ti, struct block_device *bdev, const struct superblock_info *sb,
                                   struct dcorr_stats *stats, bool writable)
{
    struct written_map *map = kzalloc_obj(*map, GFP_KERNEL);

    if (!map)
        goto nomem;

    if (bitmap_blocks_init(&map->blocks, ti, bdev, sb, stats, writable, sb->layout.bitmap_blocks,
                           DCORR_LEAD_BITMAP_OFFSET, dcorr_trail_bitmap_offset(&sb->layout)))
        goto nomem_map;

    return map;

nomem_map:
    written_destroy(map);
nomem:
    ti->error = "Cannot allocate the bitmap of written chunks";
    return ERR_PTR(-ENOMEM);
}

/// @brief Takes the bitmap of the table this one replaces, if that one could not write all of it
/// @details
/// On a reload the old table is suspended before the first resume of the new
/// one, and its suspend writes its bitmap. If that sync failed, a flush or a
/// block of the bitmap, the blocks it changed are left dirty, and their bits,
/// those of the chunks first written since the last good sync, are only in its
/// RAM: read from the device instead, those chunks would read as zeros under
/// the new table, though their data is there. So the new table takes the whole
/// bitmap of the old one, with the blocks to write, those whose trailing copy
/// is written first and those read only, and its next sync writes them. The
/// old table is destroyed right after the resume and never takes I/O again, so
/// the pages are swapped, not copied.
///
/// Only if the old table read its bitmap, left blocks unwritten, and sits on
/// the same lower device, and only by a table that may write: otherwise the
/// new one reads the device, as it does after a good suspend, and the old one
/// says what is lost when it is destroyed, see written_unwritten.
///
/// Expected execution context - preresume of the new table, before its bitmap
/// is read, with the old table kept from being destroyed.
/// @param map The bitmap of the new table, not read yet
/// @param old The bitmap of the table it replaces
/// @return The number of blocks taken that were left unwritten, 0 if nothing was taken
u64 written_take_over(struct written_map *map, struct written_map *old)
{
    u64 blocks;

    if (map->loaded || !old->loaded || !map->blocks.writable || old->blocks.bdev != map->blocks.bdev ||
        old->blocks.nr_blocks != map->blocks.nr_blocks)
        return 0;
    blocks = bitmap_weight(old->blocks.dirty, old->blocks.nr_blocks);
    if (!blocks)
        return 0;

    swap(map->blocks.pages, old->blocks.pages);
    swap(map->blocks.dirty, old->blocks.dirty);
    swap(map->blocks.trail_first, old->blocks.trail_first);
    swap(map->blocks.read_only, old->blocks.read_only);
    atomic64_set(&map->blocks.stats->read_only_blocks, bitmap_weight(map->blocks.read_only, map->blocks.nr_blocks));
    map->loaded = true;

    return blocks;
}

/// @brief The number of blocks of the bitmap changed and not written, as the last sync failed
/// @details
/// Expected execution context - the destructor, once the device is suspended:
/// nothing changes the bitmap then.
u64 written_unwritten(struct written_map *map)
{
    return map->loaded ? bitmap_weight(map->blocks.dirty, map->blocks.nr_blocks) : 0;
}

/// @brief Reads the bitmap from the lower device, on the first resume of the table only
/// @details
/// Reads the header of every group, see written_load: a block is taken from
/// its valid copy with the larger generation. Not in the constructor: on a
/// reload the constructor of the new table runs while the old one still
/// writes, and the bits it sets after that would be missed. By the first
/// resume of the new table the old one is suspended and its suspend has
/// written its bitmap, or the new table has taken it, see written_take_over.
/// A later resume of the same table keeps the bitmap in RAM: after a sync
/// that failed, it holds bits the device does not.
///
/// Expected execution context - preresume, may sleep.
/// @return 0, or -ENOMEM, which fails the resume
int written_load_once(struct written_map *map)
{
    int r;

    if (map->loaded)
        return 0;
    r = written_load(map);
    if (r)
    {
        DCORR_DEV_ERR(map->blocks.ti, "the bitmap of written chunks cannot be read for want of memory, err=%d\n",
                      r);
        return r;
    }
    map->loaded = true;
    return 0;
}

/// @brief Writes the first copy of every changed block, see bitmap_blocks_write_first
int written_write_first(struct written_map *map)
{
    return bitmap_blocks_write_first(&map->blocks);
}

/// @brief Writes the other copy of the blocks of written_write_first, see bitmap_blocks_write_second
unsigned int written_write_second(struct written_map *map)
{
    return bitmap_blocks_write_second(&map->blocks);
}

/// @brief Makes the blocks written by written_write_first dirty again, when the flush after them failed
void written_abort(struct written_map *map)
{
    bitmap_blocks_abort(&map->blocks);
}
