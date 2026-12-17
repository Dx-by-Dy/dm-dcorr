#include <linux/blkdev.h>
#include <linux/device-mapper.h>

#include "data_crc.h"
#include "metadata.h"
#include "metadata_internal.h"
#include "written.h"
#include "log.h"
#include "waits.h"

/// @brief Pins an area until the next sync writes its trailing copy; the lock must be held
static void metadata_pin_locked(struct metadata_cache *mc, struct metadata_area *area) __must_hold(&mc->lock)
{
    if (area->pinned)
        return;
    area->pinned = true;
    area->users++;
    list_add_tail(&area->pin_list, &mc->pinned);
}

/// @brief Records the end of a write back of sectors of a chunk
/// @details
/// The chunk is not written back again before the lower device flushes, and
/// the area is pinned until then, so that it is not dropped before its
/// trailing copy is written. If the write back succeeded, its sectors go into
/// the trailing copy then, and the leading metadata block, now what the area
/// holds, reads again if it had failed. If it failed, what the device holds for those
/// sectors is not known: the trailing copy stays, and metadata_settle reads
/// the chunk before its next write back.
///
/// Expected execution context - process, the completion of a write back job, which holds the area.
/// @param mc   The metadata cache of the device
/// @param area The area of the region of the chunk
/// @param slot The slot number of the chunk
/// @param mask Sectors of the chunk the job wrote
/// @param ok   Whether the job wrote its leading metadata block and its data
void metadata_written(struct metadata_cache *mc, struct metadata_area *area, u64 slot, u8 mask, bool ok)
{
    unsigned int chunk = metadata_area_chunk(area, slot);

    spin_lock(&mc->lock);
    __set_bit(chunk, area->written);
    if (ok)
    {
        area->sectors[chunk] |= mask;
        __clear_bit(metadata_area_block(area, slot), area->bad[METADATA_LEAD]);
        __clear_bit(metadata_area_block(area, slot), area->filled[METADATA_LEAD]);
    }
    if (!ok)
        __set_bit(chunk, area->write_failed);
    metadata_pin_locked(mc, area);
    metadata_trace_entry(area, DCORR_TRACE_CHUNK_END, chunk, METADATA_LEAD, mask, ok, NULL);
    spin_unlock(&mc->lock);
}

/// @brief Marks chunks whose bit a discard cleared, for the next sync to zero their entries in both copies
/// @details
/// A discard leaves the old data and both copies of its CRCs below, and only
/// the bit says the chunk reads as zeros. Once its block of the bitmap is
/// invalid in both copies, the chunk is read as written and the CRC decides,
/// which the old data would pass. So the entries are zeroed, which matches no
/// data, as the CRC of a sector starts from the salt.
///
/// Not at once: until the clear is durable the device may come back after a
/// crash with the bit set, and the chunk must read its old data then, which
/// may match one copy only. The sync zeroes them once the bitmap is durable,
/// see metadata_write_trails; the area is pinned until then.
///
/// Expected execution context - the worker of the data cache, which holds the
/// area, with no read of these chunks in flight.
/// @param mc     The metadata cache of the device
/// @param area   The area of their region
/// @param chunks The chunks, by their index in the region
void metadata_zero(struct metadata_cache *mc, struct metadata_area *area, const unsigned long *chunks)
{
    unsigned int chunk;

    spin_lock(&mc->lock);
    for_each_set_bit(chunk, chunks, DCORR_MAX_REGION_CHUNKS)
        metadata_trace_entry(area, DCORR_TRACE_ZERO_MARK, chunk, METADATA_LEAD, 0xff, -1, NULL);
    bitmap_or(area->zeroed, area->zeroed, chunks, DCORR_MAX_REGION_CHUNKS);
    metadata_pin_locked(mc, area);
    spin_unlock(&mc->lock);
}

/// @brief Marks the chunks among those given whose entry holds the tombstone in either copy, for the next sync to
/// replace it
/// @details
/// The data cache gives the chunks whose bit is clear in a stripe whose
/// parity recomputed is durable, or with no data left: their data below
/// rebuilds nothing any more (D44, point 4). The chunks are marked as by a
/// discard, see metadata_zero, so the sync writes zeros there unless the
/// data cache asks for the tombstone again. A chunk whose entry holds no
/// tombstone is left: its metadata block is written only if another one
/// needs it.
///
/// Expected execution context - the worker of the data cache, which holds the
/// area, with no write back in flight.
/// @param chunks The chunks, by their index in the region
/// @return Whether any chunk was marked; the area is pinned then
bool metadata_zero_tombs(struct metadata_cache *mc, struct metadata_area *area, const unsigned long *chunks)
{
    bool any = false;
    unsigned int chunk;

    spin_lock(&mc->lock);
    for_each_set_bit(chunk, chunks, DCORR_MAX_REGION_CHUNKS)
    {
        bool tomb = false;

        for (unsigned int copy = 0; copy < METADATA_COPIES; copy++)
        {
            for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
                tomb |= metadata_crc_tomb(metadata_entry_at(area, (enum metadata_copy)copy, chunk)->crc[i]);
        }
        if (!tomb)
            continue;
        __set_bit(chunk, area->zeroed);
        metadata_trace_entry(area, DCORR_TRACE_ZERO_MARK, chunk, METADATA_LEAD, 0xff, -1, NULL);
        any = true;
    }
    if (any)
        metadata_pin_locked(mc, area);
    spin_unlock(&mc->lock);

    return any;
}

/// @brief Whether a chunk was written back since the last flush, so it needs one before the next write back
bool metadata_written_since_flush(struct metadata_cache *mc, struct metadata_area *area, u64 slot)
{
    bool written;

    spin_lock(&mc->lock);
    written = test_bit(metadata_area_chunk(area, slot), area->written);
    spin_unlock(&mc->lock);

    return written;
}

/// @brief Takes the first pinned area off the list, or NULL; the pin stays until metadata_unpin
static struct metadata_area *metadata_next_pinned(struct metadata_cache *mc)
{
    struct metadata_area *area;

    spin_lock(&mc->lock);
    area = list_first_entry_or_null(&mc->pinned, struct metadata_area, pin_list);
    if (area)
        list_del_init(&area->pin_list);
    spin_unlock(&mc->lock);

    return area;
}

/// @brief Forgets the written and zeroed chunks of an area taken by metadata_next_pinned and lets its pin go
static void metadata_unpin(struct metadata_cache *mc, struct metadata_area *area)
{
    bool wake;

    spin_lock(&mc->lock);
    bitmap_zero(area->written, DCORR_MAX_REGION_CHUNKS);
    bitmap_zero(area->write_failed, DCORR_MAX_REGION_CHUNKS);
    bitmap_zero(area->zeroed, DCORR_MAX_REGION_CHUNKS);
    memset(area->sectors, 0, sizeof(area->sectors));
    area->pinned = false;
    wake = metadata_put_locked(mc, area);
    spin_unlock(&mc->lock);

    if (wake)
        dcorr_events_wake(&mc->events);
}

/// @brief Puts what was written into the trailing copy in RAM, and records whether it reached the device
/// @details A metadata block that failed keeps the new contents in RAM and is written again with the
/// next change of the block; until then reads take the leading copy alone. Either way RAM holds what
/// the block should hold, so it is no longer filled.
static void metadata_trail_done(struct metadata_cache *mc, struct metadata_area *area,
                                unsigned int first, unsigned int end, int r)
{
    spin_lock(&mc->lock);
    for (unsigned int i = first; i < end; i++)
        memcpy(metadata_block_address(area->pages[METADATA_TRAIL], i), metadata_block_address(mc->scratch, i),
               METADATA_BLOCK_BYTES);
    if (r)
        bitmap_set(area->bad[METADATA_TRAIL], first, end - first);
    else
        bitmap_clear(area->bad[METADATA_TRAIL], first, end - first);
    bitmap_clear(area->filled[METADATA_TRAIL], first, end - first);
    spin_unlock(&mc->lock);

    if (r)
    {
        atomic64_add(end - first, &mc->stats->trail_errors);
        dcorr_error(mc->ti, layout_region_group(&mc->sb->layout, area->region));
        DCORR_DEV_WARN_LIMIT(mc->ti, DCORR_LIMIT_TRAIL_WRITE, "trailing metadata of region %llu failed to write at block %u, err=%d\n",
                             (unsigned long long)area->region, first, r);
    }
}

/// @brief Copies a trailing metadata block of an area from RAM into the scratch area, and returns where it is there
static __le64 *metadata_trail_to_scratch(struct metadata_cache *mc, struct metadata_area *area,
                                         unsigned int index)
{
    void *scratch = metadata_block_address(mc->scratch, index);

    spin_lock(&mc->lock);
    memcpy(scratch, metadata_block_address(area->pages[METADATA_TRAIL], index), METADATA_BLOCK_BYTES);
    spin_unlock(&mc->lock);

    return scratch;
}

/// @brief Puts the leading CRCs of some sectors of a chunk into its entry in a trailing block built in scratch
static void metadata_lead_to_scratch(struct metadata_area *area, __le64 *scratch, unsigned int chunk, u8 mask)
{
    const struct metadata_entry *lead = metadata_entry_at(area, METADATA_LEAD, chunk);
    struct metadata_entry *entry = (struct metadata_entry *)scratch + chunk % DCORR_CHUNKS_PER_METADATA_BLOCK;

    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        if (mask & BIT(i))
            entry->crc[i] = lead->crc[i];
    }
    metadata_trace_entry(area, DCORR_TRACE_ENTRY_SET, chunk, METADATA_TRAIL, mask, -1, entry);
}

static int metadata_read_chunk(struct metadata_cache *mc, u64 slot);

/// @brief Whether a metadata block of a copy may be written from RAM
/// @details
/// A block that failed to read in this copy holds in RAM the entries of the
/// other one. After a crash in a write back the copies of a chunk differ and
/// its data may match only the copy that failed: writing the block from RAM
/// would put the other CRC there on the device too, and the chunk would fail
/// for good, though the block reads again later.
///
/// So the copy is read again first; if it reads now, it is taken into RAM, and
/// the block may be written. If it still fails, each chunk of the block is
/// read and compared with the copy that reads, and the block may be written
/// only if all match. Left out are the sectors of the chunk that the write
/// covers (skip_chunk, skip_mask), those a write back has written since the
/// last flush, whose entries RAM holds, and chunks never written, whose bit
/// is clear. A chunk that does not read cannot be checked,
/// and counts as not matching.
///
/// No write of the block may be in flight, as it is written from the same
/// memory; reads of the area may go on.
///
/// Expected execution context - the worker of the data cache, or postsuspend, which holds the area; may sleep.
/// @return Whether the block may be written; if not, a warning names the first chunk that does not match
static bool metadata_may_write(struct metadata_cache *mc, struct metadata_area *area, enum metadata_copy copy,
                               unsigned int index, unsigned int skip_chunk, u8 skip_mask)
{
    enum metadata_copy other = copy == METADATA_LEAD ? METADATA_TRAIL : METADATA_LEAD;
    const struct dcorr_layout *layout = &mc->sb->layout;
    // A chunk and a metadata block are both 4 KiB, see layout.h
    u8 *buffer = page_address(mc->chunk_page);
    bool filled;

    spin_lock(&mc->lock);
    filled = test_bit(index, area->filled[copy]);
    spin_unlock(&mc->lock);
    if (!filled)
        return true;

    if (!bdev_rw_virt(mc->bdev, metadata_copy_start(area, copy) + index * DCORR_METADATA_BLOCK_SECTORS, buffer,
                      METADATA_BLOCK_BYTES, REQ_OP_READ))
    {
        spin_lock(&mc->lock);
        memcpy(metadata_block_address(area->pages[copy], index), buffer, METADATA_BLOCK_BYTES);
        __clear_bit(index, area->bad[copy]);
        __clear_bit(index, area->filled[copy]);
        spin_unlock(&mc->lock);
        metadata_trace_loaded(area, copy, index);
        metadata_trace_copies(area, DCORR_TRACE_COPY_AGAIN, copy, index, index + 1, -1, -1);
        DCORR_DEV_INFO(mc->ti, "%s metadata block %u of region %llu reads again\n",
                       copy == METADATA_LEAD ? "leading" : "trailing", index, (unsigned long long)area->region);
        return true;
    }

    for (unsigned int chunk = index * DCORR_CHUNKS_PER_METADATA_BLOCK;
         chunk < (index + 1) * DCORR_CHUNKS_PER_METADATA_BLOCK; chunk++)
    {
        struct metadata_entry entry;
        sector_t sector;
        u64 slot = (u64)area->region * layout->region_chunks + chunk;
        u8 skip = chunk == skip_chunk ? skip_mask : 0;

        spin_lock(&mc->lock);
        if (test_bit(chunk, area->written))
            skip |= area->sectors[chunk];
        entry = *metadata_entry_at(area, other, chunk);
        spin_unlock(&mc->lock);

        if (skip == 0xff || chunk >= layout->region_chunks || !written_test(mc->written, slot))
            continue;
        sector = layout_crc_sector(layout, slot);

        if (!metadata_read_chunk(mc, slot))
        {
            const u8 *data = page_address(mc->chunk_page);
            unsigned int i;

            for (i = 0; i < DCORR_CHUNK_SECTORS; i++)
            {
                if (skip & BIT(i))
                    continue;
                if (data_crc_sector(mc->sb->salt_crc, sector + i, data + i * SECTOR_SIZE) != entry.crc[i])
                    break;
            }
            if (i == DCORR_CHUNK_SECTORS)
                continue;
        }

        metadata_trace_copies(area, DCORR_TRACE_COPY_REFUSED, copy, index, index + 1, -1, -1);
        DCORR_DEV_WARN_LIMIT(mc->ti, DCORR_LIMIT_TRAIL_UNREADABLE, "%s metadata block %u of region %llu does not read, and the chunk at sector %llu (lower sector %llu) matches only it, so it is not written\n",
                             copy == METADATA_LEAD ? "leading" : "trailing", index,
                             (unsigned long long)area->region, (unsigned long long)sector,
                             (unsigned long long)layout_slot_start(layout, slot));
        return false;
    }

    return true;
}

/// @brief Whether the leading metadata block of a chunk may be written from RAM by its write back
/// @details See metadata_may_write; the sectors in mask are the ones the write back writes.
/// @return Whether the write back may go on
bool metadata_may_write_lead(struct metadata_cache *mc, struct metadata_area *area, u64 slot, u8 mask)
{
    return metadata_may_write(mc, area, METADATA_LEAD, metadata_area_block(area, slot),
                              metadata_area_chunk(area, slot), mask);
}

/// @brief Leaves out of a write of trailing metadata blocks those that may not be written, and counts them
static void metadata_check_trails(struct metadata_cache *mc, struct metadata_area *area, unsigned long *blocks,
                                  unsigned int skip_chunk, u8 skip_mask)
{
    unsigned int index;

    for_each_set_bit(index, blocks, DCORR_MAX_REGION_METADATA_BLOCKS)
    {
        if (metadata_may_write(mc, area, METADATA_TRAIL, index, skip_chunk, skip_mask))
            continue;
        __clear_bit(index, blocks);
        atomic64_inc(&mc->stats->trail_errors);
        dcorr_error(mc->ti, layout_region_group(&mc->sb->layout, area->region));
    }
}

/// @brief Writes the metadata blocks [first, end) of a copy of an area from the given pages, with its events
/// @return 0, or the error of the request
static int metadata_write_traced(struct metadata_area *area, enum metadata_copy copy, struct page *const *pages,
                                 unsigned int first, unsigned int end, blk_opf_t opf)
{
    int r;

    metadata_trace_copies(area, DCORR_TRACE_COPY_WRITE, copy, first, end, !!(opf & REQ_FUA), -1);
    r = metadata_io(area, copy, pages, first, end, opf);
    metadata_trace_copies(area, DCORR_TRACE_COPY_DONE, copy, first, end, -1, !r);

    return r;
}

/// @brief Writes the trailing metadata blocks [first, end) built in scratch, and takes them into RAM
/// @details Neighbouring blocks go as one request; if it fails, they are written one at a time, so
/// that only the blocks that fail lose their copy.
static void metadata_write_trail_range(struct metadata_cache *mc, struct metadata_area *area,
                                       unsigned int first, unsigned int end, blk_opf_t opf)
{
    int r = metadata_write_traced(area, METADATA_TRAIL, mc->scratch, first, end, opf);

    if (!r || end - first == 1)
    {
        metadata_trail_done(mc, area, first, end, r);
        return;
    }

    for (unsigned int i = first; i < end; i++)
        metadata_trail_done(mc, area, i, i + 1,
                            metadata_write_traced(area, METADATA_TRAIL, mc->scratch, i, i + 1, opf));
}

/// @brief Writes the leading metadata blocks [first, end) of an area from RAM, and records whether they reached
/// the device
/// @details
/// Neighbouring blocks go as one request; if it fails, they are written one
/// at a time. A block that failed keeps the new contents in RAM and is written
/// again with the next change of the block; until then reads take the
/// trailing copy alone, as for a trailing block, see metadata_trail_done.
/// @return Number of blocks that failed
static unsigned int metadata_write_lead_range(struct metadata_cache *mc, struct metadata_area *area,
                                              unsigned int first, unsigned int end)
{
    unsigned int failed = 0;

    if (!metadata_write_traced(area, METADATA_LEAD, area->pages[METADATA_LEAD], first, end, REQ_OP_WRITE))
    {
        spin_lock(&mc->lock);
        bitmap_clear(area->bad[METADATA_LEAD], first, end - first);
        bitmap_clear(area->filled[METADATA_LEAD], first, end - first);
        spin_unlock(&mc->lock);
        return 0;
    }

    for (unsigned int i = first; i < end; i++)
    {
        int r = metadata_write_traced(area, METADATA_LEAD, area->pages[METADATA_LEAD], i, i + 1, REQ_OP_WRITE);

        spin_lock(&mc->lock);
        if (r)
            __set_bit(i, area->bad[METADATA_LEAD]);
        else
            __clear_bit(i, area->bad[METADATA_LEAD]);
        __clear_bit(i, area->filled[METADATA_LEAD]);
        spin_unlock(&mc->lock);
        if (r)
            failed++;
    }

    return failed;
}

/// @brief Zeroes the entries of the chunks a discard marked in the leading copy, or puts the tombstone there, and has
/// them go into the trailing one
/// @details
/// Called by the sync once the bitmap with their bits clear is durable, see
/// metadata_zero, with no write back in flight. Each entry gets the tombstone
/// if tomb says so, zeros otherwise (D44). The entries are changed in RAM
/// under the lock, as a read copies them under it; no read of these chunks
/// goes below, as their bits are clear. Their leading metadata blocks are
/// written from RAM, and each chunk counts as written whole since the last
/// flush, so that metadata_write_area_trail puts its new entry into the
/// trailing copy and no write back of it comes before the next flush. A block
/// that failed to read in both copies is left, in both copies: the other
/// entries in it are not known. A block that failed to read in the leading
/// copy alone is checked as before a write back, see metadata_may_write, and
/// left in both copies if it may not be written, which counts as a failed
/// write back; so does a block that fails to write, whose entries go into the
/// trailing copy all the same.
/// @return Number of blocks sent to the lower device, those that failed to write among them
static unsigned int metadata_zero_leads(struct metadata_cache *mc, struct metadata_area *area, metadata_tomb_fn tomb,
                                        void *ctx)
{
    DECLARE_BITMAP(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);
    DECLARE_BITMAP(chunks, DCORR_MAX_REGION_CHUNKS);
    DECLARE_BITMAP(tombs, DCORR_MAX_REGION_CHUNKS);
    u64 base = (u64)area->region * mc->sb->layout.region_chunks;
    unsigned int failed = 0;
    unsigned int chunk;
    unsigned int first;
    unsigned int end;

    bitmap_zero(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);
    bitmap_zero(tombs, DCORR_MAX_REGION_CHUNKS);
    spin_lock(&mc->lock);
    bitmap_copy(chunks, area->zeroed, DCORR_MAX_REGION_CHUNKS);
    bitmap_zero(area->zeroed, DCORR_MAX_REGION_CHUNKS);
    for_each_set_bit(chunk, chunks, DCORR_MAX_REGION_CHUNKS)
    {
        unsigned int index = chunk / DCORR_CHUNKS_PER_METADATA_BLOCK;

        if (!test_bit(index, area->bad[METADATA_LEAD]) || !test_bit(index, area->bad[METADATA_TRAIL]))
            __set_bit(index, blocks);
    }
    spin_unlock(&mc->lock);

    // Asked without the lock: the data cache takes its own
    for_each_set_bit(chunk, chunks, DCORR_MAX_REGION_CHUNKS)
    {
        if (test_bit(chunk / DCORR_CHUNKS_PER_METADATA_BLOCK, blocks) && tomb(ctx, base + chunk))
            __set_bit(chunk, tombs);
    }

    // Before the entries change: the check may read the leading block again into RAM.
    for_each_set_bit(first, blocks, DCORR_MAX_REGION_METADATA_BLOCKS)
    {
        if (metadata_may_write(mc, area, METADATA_LEAD, first, DCORR_MAX_REGION_CHUNKS, 0))
            continue;
        __clear_bit(first, blocks);
        failed++;
    }

    spin_lock(&mc->lock);
    for_each_set_bit(chunk, chunks, DCORR_MAX_REGION_CHUNKS)
    {
        struct metadata_entry *entry = metadata_entry_at(area, METADATA_LEAD, chunk);

        if (!test_bit(chunk / DCORR_CHUNKS_PER_METADATA_BLOCK, blocks))
            continue;
        for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
            entry->crc[i] = test_bit(chunk, tombs) ? cpu_to_le64(DCORR_METADATA_TOMBSTONE) : 0;
        __set_bit(chunk, area->written);
        __clear_bit(chunk, area->write_failed);
        area->sectors[chunk] = 0xff;
        metadata_trace_entry(area, DCORR_TRACE_ENTRY_SET, chunk, METADATA_LEAD, 0xff, -1, entry);
    }
    spin_unlock(&mc->lock);

    for_each_set_bitrange(first, end, blocks, DCORR_MAX_REGION_METADATA_BLOCKS)
        failed += metadata_write_lead_range(mc, area, first, end);

    if (failed)
    {
        atomic64_add(failed, &mc->stats->write_errors);
        dcorr_error(mc->ti, layout_region_group(&mc->sb->layout, area->region));
        DCORR_DEV_WARN_LIMIT(mc->ti, DCORR_LIMIT_ZERO_LEAD, "%u leading metadata blocks of region %llu were not zeroed after a discard\n",
                             failed, (unsigned long long)area->region);
    }

    return bitmap_weight(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);
}

/// @brief Writes the trailing metadata blocks of an area that cover the chunks written back since the last flush
/// @details
/// Each such block is built in the scratch area: the trailing block in RAM,
/// with the leading CRCs of the sectors the write backs wrote put in. A chunk
/// with a write back that failed is left out, as its data is not known. The
/// chunks a discard marked are zeroed first, or get the tombstone, see
/// metadata_zero_leads.
/// @return Number of blocks sent to the lower device, those that failed to write among them
static unsigned int metadata_write_area_trail(struct metadata_cache *mc, struct metadata_area *area,
                                              metadata_tomb_fn tomb, void *ctx)
{
    DECLARE_BITMAP(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);
    unsigned int sent = 0;
    unsigned int chunk;
    unsigned int first;
    unsigned int end;

    if (!bitmap_empty(area->zeroed, DCORR_MAX_REGION_CHUNKS))
        sent = metadata_zero_leads(mc, area, tomb, ctx);

    bitmap_zero(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);
    for_each_set_bit(chunk, area->written, DCORR_MAX_REGION_CHUNKS)
    {
        if (!test_bit(chunk, area->write_failed) && area->sectors[chunk])
            __set_bit(chunk / DCORR_CHUNKS_PER_METADATA_BLOCK, blocks);
    }
    metadata_check_trails(mc, area, blocks, DCORR_MAX_REGION_CHUNKS, 0);

    for_each_set_bit(first, blocks, DCORR_MAX_REGION_METADATA_BLOCKS)
    {
        __le64 *scratch = metadata_trail_to_scratch(mc, area, first);

        for (chunk = first * DCORR_CHUNKS_PER_METADATA_BLOCK; chunk < (first + 1) * DCORR_CHUNKS_PER_METADATA_BLOCK; chunk++)
        {
            if (test_bit(chunk, area->written) && !test_bit(chunk, area->write_failed))
                metadata_lead_to_scratch(area, scratch, chunk, area->sectors[chunk]);
        }
    }

    for_each_set_bitrange(first, end, blocks, DCORR_MAX_REGION_METADATA_BLOCKS)
        metadata_write_trail_range(mc, area, first, end, REQ_OP_WRITE);

    return sent + bitmap_weight(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);
}

/// @brief Reads the data of a chunk from the lower device into the chunk page of the cache
/// @return 0, or the error of the read
static int metadata_read_chunk(struct metadata_cache *mc, u64 slot)
{
    struct bio_vec bvec;
    struct bio bio;
    int r;

    bio_init(&bio, mc->bdev, &bvec, 1, REQ_OP_READ);
    bio.bi_iter.bi_sector = layout_slot_start(&mc->sb->layout, slot);
    __bio_add_page(&bio, mc->chunk_page, DCORR_CHUNK_SECTORS * SECTOR_SIZE, 0);
    r = dcorr_submit_bio_wait(&bio);
    bio_uninit(&bio);

    return r;
}

/// @brief Makes the trailing copy hold the CRC of what the device holds
/// @details
/// Before a write back of a chunk, and after a read that matched only the
/// leading copy, see cache_queue_settle. A write back writes the leading copy
/// first, so the trailing copy has to hold the CRC of the data on the device
/// for every sector it writes; a chunk read after a restart may be left with
/// an older trailing copy that a write lost later would match. That
/// holds wherever the two copies are equal. Where they differ, after a crash
/// or a failed write back, the chunk is read and each such sector compared:
/// if it matches the leading copy, that CRC is written into the trailing copy
/// with FUA first. A sector that matches neither, or a chunk that does not
/// read, is counted and left as it is, so that the damage stays visible. A
/// sector whose metadata block failed in one copy counts as equal to the other.
///
/// The chunk must not have been written back since the last flush of the
/// lower device, see metadata_written_since_flush; what was there before has been
/// durable since the flush of the resume, see cache_open, so that what the read
/// returns is durable. Before a write back, no read of the chunk may be in flight, and
/// none may start; reads alone may go on, as only the trailing copy changes, to
/// what the leading one holds.
///
/// Expected execution context - the worker of the data cache, which holds the area; may sleep.
/// @param mc   The metadata cache of the device
/// @param area The area of the region of the chunk
/// @param slot The slot number of the chunk
/// @param mask Sectors of the chunk the write back will write, or all of them after a read
void metadata_settle(struct metadata_cache *mc, struct metadata_area *area, u64 slot, u8 mask)
{
    const struct dcorr_layout *layout = &mc->sb->layout;
    unsigned int index = metadata_area_block(area, slot);
    unsigned int chunk = metadata_area_chunk(area, slot);
    sector_t sector = layout_crc_sector(layout, slot);
    struct metadata_entry md[METADATA_COPIES];
    struct metadata_entry read = {};
    u8 differ = 0;
    u8 to_trail = 0;
    unsigned int mismatches = 0;
    const u8 *data;

    spin_lock(&mc->lock);
    metadata_entries_locked(area, slot, md);
    spin_unlock(&mc->lock);

    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        if ((mask & BIT(i)) && md[METADATA_LEAD].crc[i] != md[METADATA_TRAIL].crc[i])
            differ |= BIT(i);
    }
    if (!differ)
        return;

    atomic64_inc(&mc->stats->settle_reads);
    if (metadata_read_chunk(mc, slot))
    {
        metadata_trace_entry(area, DCORR_TRACE_CHUNK_READ, chunk, METADATA_LEAD, differ, 0, NULL);
        atomic64_add(hweight8(differ), &mc->stats->settle_mismatches);
        dcorr_error(mc->ti, layout_region_group(&mc->sb->layout, area->region));
        DCORR_DEV_WARN_LIMIT(mc->ti, DCORR_LIMIT_SETTLE_UNREAD, "the chunk at sector %llu (lower sector %llu) did not read before its write back\n",
                             (unsigned long long)sector, (unsigned long long)layout_slot_start(layout, slot));
        return;
    }

    data = page_address(mc->chunk_page);
    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        __le64 crc;

        if (!(differ & BIT(i)))
            continue;

        crc = data_crc_sector(mc->sb->salt_crc, sector + i, data + i * SECTOR_SIZE);
        read.crc[i] = crc;
        if (crc == md[METADATA_LEAD].crc[i])
            to_trail |= BIT(i);
        else if (crc != md[METADATA_TRAIL].crc[i])
            mismatches++;
    }
    metadata_trace_entry(area, DCORR_TRACE_CHUNK_READ, chunk, METADATA_LEAD, differ, 1, &read);

    if (mismatches)
    {
        atomic64_add(mismatches, &mc->stats->settle_mismatches);
        dcorr_error(mc->ti, layout_region_group(&mc->sb->layout, area->region));
        DCORR_DEV_WARN_LIMIT(mc->ti, DCORR_LIMIT_SETTLE_MISMATCH, "the chunk at sector %llu (lower sector %llu): %u sectors match neither copy of the metadata before its write back\n",
                             (unsigned long long)sector, (unsigned long long)layout_slot_start(layout, slot), mismatches);
    }

    if (to_trail)
    {
        DECLARE_BITMAP(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);

        bitmap_zero(blocks, DCORR_MAX_REGION_METADATA_BLOCKS);
        __set_bit(index, blocks);
        metadata_check_trails(mc, area, blocks, chunk, to_trail);
        if (!test_bit(index, blocks))
            return;
        metadata_lead_to_scratch(area, metadata_trail_to_scratch(mc, area, index), chunk, to_trail);
        metadata_write_trail_range(mc, area, index, index + 1, REQ_OP_WRITE | REQ_FUA);
    }
}

/// @brief Writes the trailing copy of every chunk written back since the last flush, and unpins the areas
/// @details
/// Called by the data cache once the lower device has flushed after those
/// write backs, with none in flight: the data is durable, so its CRCs may go
/// into the second copy. The bitmap is durable too, so the entries of the
/// chunks whose bits discards cleared are zeroed in both copies, or get the
/// tombstone, see metadata_zero and metadata_zero_leads. The writes are not
/// flushed here; the caller flushes, if any was sent.
///
/// Expected execution context - the worker of the data cache, or postsuspend; may sleep.
/// @param tomb Whether the entry of a chunk a discard cleared gets the tombstone, see metadata_tomb_fn
/// @param ctx  Passed to tomb
/// @return Number of metadata blocks sent to the lower device, those that failed to write among them
unsigned int metadata_write_trails(struct metadata_cache *mc, metadata_tomb_fn tomb, void *ctx)
{
    struct metadata_area *area;
    unsigned int sent = 0;

    while ((area = metadata_next_pinned(mc)))
    {
        sent += metadata_write_area_trail(mc, area, tomb, ctx);
        metadata_unpin(mc, area);
    }

    return sent;
}

/// @brief Unpins every area without writing the trailing copies
/// @details
/// For a suspend whose flush of the lower device failed, so that the data
/// written back may not be durable: the trailing copies keep the CRCs they
/// had, and the areas can be dropped. A sync that fails otherwise keeps the
/// pins, for the next sync to write the trailing copies.
void metadata_unpin_all(struct metadata_cache *mc)
{
    struct metadata_area *area;

    while ((area = metadata_next_pinned(mc)))
        metadata_unpin(mc, area);
}
