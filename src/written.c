#include <linux/bitmap.h>
#include <linux/device-mapper.h>
#include <linux/mm.h>
#include <linux/slab.h>
#include <linux/string.h>

#include "written.h"
#include "log.h"
#include "waits.h"

static const struct bitmap_kind written_kind = {
    .name = "bitmap",
    .lead_role = DCORR_BITMAP_LEAD,
    .trail_role = DCORR_BITMAP_TRAIL,
    .rewrite_invalid = false,
    .log = false,
};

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
    bitmap_blocks_trace(&map->blocks, DCORR_TRACE_BIT_SET, idx, -1, bit);
}

/// @brief Finds the chunks written back among neighbouring slots of one group
/// @details Expected execution context - the worker of the data cache, under its lock.
/// @param map   The bitmap
/// @param slot  The slot number of the first chunk
/// @param nr    Number of chunks
/// @param found Bit i is set for the chunk i if its bit is set; its other bits are left
/// @return Whether a bit is set
bool written_find(struct written_map *map, u64 slot, unsigned int nr, unsigned long *found)
{
    bool any = false;

    for (unsigned int i = 0; i < nr;)
    {
        unsigned int bit;
        u64 idx = written_locate(map, slot + i, &bit);
        unsigned int end = min(DCORR_BITMAP_BLOCK_BITS, bit + nr - i);
        unsigned int next = bit;

        while ((next = find_next_bit_le(written_block(map, idx)->bits, end, next)) < end)
        {
            __set_bit(i + next - bit, found);
            any = true;
            next++;
        }
        i += end - bit;
    }

    return any;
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
            bitmap_blocks_trace(&map->blocks, DCORR_TRACE_BIT_CLEAR, idx, -1, bit + i);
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

/// @brief Frees the bitmap
void written_destroy(struct written_map *map)
{
    bitmap_blocks_free(&map->blocks);
    kfree(map);
}

/// @brief Allocates the bitmap, to be read from the lower device by bitmap_blocks_load_once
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

    if (bitmap_blocks_init(&map->blocks, &written_kind, ti, bdev, sb, stats, writable, sb->layout.bitmap_blocks,
                           DCORR_LEAD_BITMAP_OFFSET, dcorr_trail_bitmap_offset(&sb->layout)))
        goto nomem_map;
    map->blocks.write_errors = &stats->bitmap_write_errors;
    map->blocks.single = &stats->single_blocks;
    map->blocks.invalid = &stats->read_only_blocks;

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

    if (map->blocks.loaded || !old->blocks.loaded || !map->blocks.writable || old->blocks.bdev != map->blocks.bdev ||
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
    map->blocks.loaded = true;

    return blocks;
}

/// @brief The number of blocks of the bitmap changed and not written, as the last sync failed
/// @details
/// Expected execution context - the destructor, once the device is suspended:
/// nothing changes the bitmap then.
u64 written_unwritten(struct written_map *map)
{
    return map->blocks.loaded ? bitmap_weight(map->blocks.dirty, map->blocks.nr_blocks) : 0;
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
