#include <linux/blkdev.h>
#include <linux/device-mapper.h>
#include <linux/slab.h>

#include "dm-dcorr.h"
#include "metadata.h"
#include "metadata_internal.h"
#include "written.h"
#include "log.h"
#include "waits.h"

/// @brief First sector of a copy of the metadata area of a region on the lower device
sector_t metadata_copy_start(const struct metadata_area *area, enum metadata_copy copy)
{
    if (copy == METADATA_LEAD)
        return layout_lead_area_start(&area->mc->sb->layout, area->region);
    return layout_trail_area_start(&area->mc->sb->layout, area->region);
}

/// @brief The number of the table in the trace (D40), see dcorr_ctx.trace_id
static unsigned int metadata_trace_id(const struct metadata_cache *mc)
{
    const struct dcorr_ctx *dc = READ_ONCE(mc->ti->private);

    return dc ? dc->trace_id : 0;
}

/// @brief The number of a metadata block of an area in the trace, as layout_metadata_block_id gives it
static u64 metadata_trace_block(const struct metadata_area *area, unsigned int index)
{
    return (u64)area->region * DCORR_MAX_REGION_METADATA_BLOCKS + index;
}

/// @brief Emits an event of the metadata blocks [first, end) of a copy of an area, if the tracepoint is on
void metadata_trace_copies(struct metadata_area *area, enum dcorr_trace_copy e, enum metadata_copy copy,
                           unsigned int first, unsigned int end, int fua, int ok)
{
    if (!trace_dcorr_copy_enabled())
        return;
    for (unsigned int i = first; i < end; i++)
        trace_dcorr_copy(metadata_trace_id(area->mc), e, metadata_trace_block(area, i), copy + 1, -1, -1, fua, ok);
}

/// @brief Emits an event of a chunk of an area, by its index there, if the tracepoint is on
/// @param entry The CRCs, or NULL
void metadata_trace_entry(const struct metadata_area *area, enum dcorr_trace_entry e, unsigned int chunk,
                          enum metadata_copy copy, u8 mask, int ok, const struct metadata_entry *entry)
{
    if (trace_dcorr_entry_enabled())
        trace_dcorr_entry(metadata_trace_id(area->mc), e,
                          (u64)area->region * area->mc->sb->layout.region_chunks + chunk,
                          metadata_trace_block(area, chunk / DCORR_CHUNKS_PER_METADATA_BLOCK), copy + 1, mask, ok,
                          entry ? entry->crc : NULL);
}

/// @brief Emits the entries of a metadata block just read in a copy, those of the chunks whose bit is set, if the
/// tracepoint is on
/// @details Not of a range read only, whose bits are all taken as set: nothing is written back there.
void metadata_trace_loaded(struct metadata_area *area, enum metadata_copy copy, unsigned int index)
{
    const struct dcorr_layout *layout = &area->mc->sb->layout;

    if (!trace_dcorr_entry_enabled())
        return;
    for (unsigned int chunk = index * DCORR_CHUNKS_PER_METADATA_BLOCK;
         chunk < min((index + 1) * DCORR_CHUNKS_PER_METADATA_BLOCK, layout->region_chunks); chunk++)
    {
        u64 slot = (u64)area->region * layout->region_chunks + chunk;

        if (written_test(area->mc->written, slot) && !written_range_read_only(area->mc->written, slot, slot))
            metadata_trace_entry(area, DCORR_TRACE_ENTRY_LOAD, chunk, copy, 0xff, -1,
                                 metadata_entry_at(area, copy, chunk));
    }
}

static int metadata_area_cmp(const void *region, const struct rb_node *node)
{
    sector_t a = *(const sector_t *)region;
    sector_t b = rb_entry(node, struct metadata_area, node)->region;

    return a < b ? -1 : a > b;
}

static bool metadata_area_less(struct rb_node *a, const struct rb_node *b)
{
    return rb_entry(a, struct metadata_area, node)->region < rb_entry(b, struct metadata_area, node)->region;
}

/// @brief Finds the area of a region in the tree; the lock must be held
static struct metadata_area *metadata_find(struct metadata_cache *mc, sector_t region) __must_hold(&mc->lock)
{
    return rb_entry_safe(rb_find(&region, &mc->tree, metadata_area_cmp), struct metadata_area, node);
}

/// @brief Puts an area into the tree; the lock must be held and its region must not be there
static void metadata_insert(struct metadata_cache *mc, struct metadata_area *area) __must_hold(&mc->lock)
{
    rb_add(&area->node, &mc->tree, metadata_area_less);
}

/// @brief Records that waiters may go on; the lock must be held, wake them after dropping it
static void metadata_event(struct metadata_cache *mc) __must_hold(&mc->lock)
{
    dcorr_event(&mc->events);
}

/// @brief Waits for the next event of the cache; called with the lock held, returns with it held
static void metadata_wait(struct metadata_cache *mc) __must_hold(&mc->lock)
{
    dcorr_events_wait(&mc->events, &mc->lock);
}

/// @brief Adds the metadata blocks [first, end) of one copy of an area, or of the scratch area, to a bio
static void metadata_add_blocks(struct bio *bio, struct page *const *pages, unsigned int first, unsigned int end)
{
    unsigned int byte = first * METADATA_BLOCK_BYTES;
    unsigned int stop = end * METADATA_BLOCK_BYTES;

    while (byte < stop)
    {
        unsigned int len = min_t(unsigned int, PAGE_SIZE - byte % PAGE_SIZE, stop - byte);

        __bio_add_page(bio, pages[byte / PAGE_SIZE], len, byte % PAGE_SIZE);
        byte += len;
    }
}

/// @brief Adds the leading metadata blocks [first, end) of an area in RAM to a bio
void metadata_lead_add_to_bio(struct metadata_area *area, struct bio *bio, unsigned int first, unsigned int end)
{
    metadata_add_blocks(bio, area->pages[METADATA_LEAD], first, end);
}

/// @brief Reads or writes the metadata blocks [first, end) of a copy of an area from or to the given pages
/// @return 0, or the error of the request
int metadata_io(struct metadata_area *area, enum metadata_copy copy, struct page *const *pages,
                unsigned int first, unsigned int end, blk_opf_t opf)
{
    struct bio_vec bvecs[METADATA_AREA_PAGES];
    struct bio bio;
    int r;

    bio_init(&bio, area->mc->bdev, bvecs, METADATA_AREA_PAGES, opf);
    bio.bi_iter.bi_sector = metadata_copy_start(area, copy) + first * DCORR_METADATA_BLOCK_SECTORS;
    metadata_add_blocks(&bio, pages, first, end);
    r = dcorr_submit_bio_wait(&bio);
    bio_uninit(&bio);

    return r;
}

/// @brief Reads one copy of an area from the lower device
/// @details
/// Reads the copy whole in one request. If that fails, reads its metadata
/// blocks one at a time, and marks those that failed.
/// @return Number of blocks that failed
static unsigned int metadata_load_copy(struct metadata_area *area, enum metadata_copy copy)
{
    unsigned int blocks = area->mc->sb->layout.region_metadata_blocks;
    unsigned int failed = 0;
    int r;

    r = metadata_io(area, copy, area->pages[copy], 0, blocks, REQ_OP_READ);
    if (!r)
        return 0;

    for (unsigned int i = 0; i < blocks; i++)
    {
        if (metadata_io(area, copy, area->pages[copy], i, i + 1, REQ_OP_READ))
        {
            __set_bit(i, area->bad[copy]);
            failed++;
        }
    }

    atomic64_add(failed, &area->mc->stats->metadata_read_errors);
    dcorr_error(area->mc->ti, layout_region_group(&area->mc->sb->layout, area->region));
    DCORR_DEV_ERR_LIMIT(area->mc->ti, DCORR_LIMIT_METADATA_READ, "%s copy of the metadata of region %llu failed to read, err=%d, %u of its blocks fail\n",
                        copy == METADATA_LEAD ? "leading" : "trailing", (unsigned long long)area->region, r, failed);

    return failed;
}

/// @brief Copies a metadata block from one copy of an area to the other in RAM
static void metadata_fill_block(struct metadata_area *area, enum metadata_copy from, unsigned int index)
{
    enum metadata_copy to = from == METADATA_LEAD ? METADATA_TRAIL : METADATA_LEAD;

    memcpy(metadata_block_address(area->pages[to], index), metadata_block_address(area->pages[from], index),
           METADATA_BLOCK_BYTES);
}

/// @brief Emits what a load of an area read, if the tracepoints are on
static void metadata_trace_load(struct metadata_area *area)
{
    if (!trace_dcorr_copy_enabled())
        return;
    for (unsigned int i = 0; i < area->mc->sb->layout.region_metadata_blocks; i++)
    {
        bool lead = !test_bit(i, area->bad[METADATA_LEAD]);
        bool trail = !test_bit(i, area->bad[METADATA_TRAIL]);

        if (lead)
            metadata_trace_loaded(area, METADATA_LEAD, i);
        if (trail)
            metadata_trace_loaded(area, METADATA_TRAIL, i);
        trace_dcorr_copy(metadata_trace_id(area->mc), DCORR_TRACE_COPY_LOAD, metadata_trace_block(area, i), -1, lead,
                         trail, -1, -1);
    }
}

/// @brief Reads both copies of an area from the lower device
/// @details
/// A metadata block that failed to read in one copy is filled from the other,
/// so that the next write of it from RAM puts the right entries of the other
/// chunks there, and marked filled: after a crash the copy that failed may hold
/// the only CRC that matches a chunk, so it is not written before
/// metadata_may_write says it may be. A block that failed in both fails its
/// chunks, and the area is read again by the next who gets it while nobody
/// holds it, so that a block that reads again is seen.
///
/// Runs on the workqueue of the cache, never in io_wq, as it waits for
/// its reads.
static void metadata_load(struct work_struct *work)
{
    struct metadata_area *area = container_of(work, struct metadata_area, load_work);
    struct metadata_cache *mc = area->mc;
    unsigned int failed[METADATA_COPIES] = {};
    bool cookie = dcorr_completion_begin();
    bool both = false;

    for (unsigned int copy = 0; copy < METADATA_COPIES; copy++)
    {
        bitmap_zero(area->bad[copy], DCORR_MAX_REGION_METADATA_BLOCKS);
        bitmap_zero(area->filled[copy], DCORR_MAX_REGION_METADATA_BLOCKS);
        failed[copy] = metadata_load_copy(area, copy);
    }

    if (failed[METADATA_LEAD] || failed[METADATA_TRAIL])
    {
        for (unsigned int i = 0; i < mc->sb->layout.region_metadata_blocks; i++)
        {
            bool lead = test_bit(i, area->bad[METADATA_LEAD]);
            bool trail = test_bit(i, area->bad[METADATA_TRAIL]);

            if (lead && trail)
                both = true;
            else if (lead)
                metadata_fill_block(area, METADATA_TRAIL, i);
            else if (trail)
                metadata_fill_block(area, METADATA_LEAD, i);
            if (lead != trail)
                __set_bit(i, area->filled[lead ? METADATA_LEAD : METADATA_TRAIL]);
        }
    }

    atomic64_inc(&mc->stats->metadata_loads);
    metadata_trace_load(area);

    spin_lock(&mc->lock);
    area->state = METADATA_VALID;
    area->failed = both;
    metadata_take_kept_locked(mc, area);
    metadata_event(mc);
    spin_unlock(&mc->lock);
    dcorr_events_wake(&mc->events);

    dcorr_completion_end(cookie);
}

/// @brief Takes an area for a new region: a free one, or the least recently used; the lock must be held
/// @return The area, out of every list and tree, or NULL if all are in use or loading
static struct metadata_area *metadata_take(struct metadata_cache *mc) __must_hold(&mc->lock)
{
    struct metadata_area *area = list_first_entry_or_null(&mc->free, struct metadata_area, list);

    if (!area)
    {
        area = list_first_entry_or_null(&mc->lru, struct metadata_area, list);
        if (!area)
            return NULL;
        rb_erase(&area->node, &mc->tree);
        RB_CLEAR_NODE(&area->node);
    }

    list_del_init(&area->list);
    return area;
}

/// @brief Starts to read an area that nobody holds and waits for it; called with the lock held, returns with it
static void metadata_load_held(struct metadata_cache *mc, struct metadata_area *area) __must_hold(&mc->lock)
{
    area->state = METADATA_LOADING;
    area->users = 1;
    area->failed = false;
    mc->nr_busy++;

    spin_unlock(&mc->lock);
    queue_work(mc->wq, &area->load_work);
    spin_lock(&mc->lock);

    while (area->state == METADATA_LOADING)
        metadata_wait(mc);
}

/// @brief Gets the area of the region of a slot, reading it first if it is not in RAM
/// @details
/// Waits while the area is loading, and while every area is in use or loading
/// and none can take the region. The area is held until metadata_put, so it
/// stays in RAM. Its metadata blocks that failed to read are marked in it, see
/// metadata_block_bad. An area with blocks that failed in both copies is read
/// again if nobody holds it.
///
/// The waits end without the caller: a load runs on the workqueue of the cache
/// and does not wait for anything else, and areas are held only by loads, by
/// write backs in flight and by pins, which the worker of the data cache
/// takes off before the areas run out, see metadata_crowded. So dcorr_map may wait
/// here: the read it waits for is not on its current->bio_list.
///
/// Expected execution context - process, dcorr_map or the worker of the data
/// cache, may sleep.
/// @param mc   The metadata cache of the device
/// @param slot The slot number
/// @return The area, VALID and held
struct metadata_area *metadata_get(struct metadata_cache *mc, u64 slot)
{
    sector_t region = layout_slot_region(&mc->sb->layout, slot);
    struct metadata_area *area;

    spin_lock(&mc->lock);
    for (;;)
    {
        area = metadata_find(mc, region);
        if (area && area->state == METADATA_VALID)
        {
            if (area->users)
            {
                area->users++;
                break;
            }

            list_del_init(&area->list);
            if (area->failed)
            {
                metadata_load_held(mc, area);
                break;
            }

            area->users = 1;
            mc->nr_busy++;
            break;
        }

        if (area)
        {
            metadata_wait(mc);
            continue;
        }

        area = metadata_take(mc);
        if (area)
        {
            area->region = region;
            metadata_insert(mc, area);
            metadata_load_held(mc, area);
            break;
        }

        atomic64_inc(&mc->stats->metadata_waits);
        metadata_wait(mc);
    }
    spin_unlock(&mc->lock);

    return area;
}

/// @brief Drops one hold of an area; the lock must be held
/// @return Whether nobody holds it any more, so the waiters have to be woken after dropping the lock
bool metadata_put_locked(struct metadata_cache *mc, struct metadata_area *area) __must_hold(&mc->lock)
{
    if (--area->users)
        return false;

    mc->nr_busy--;
    list_add_tail(&area->list, &mc->lru);
    metadata_event(mc);

    return true;
}

/// @brief Lets an area go
/// @details
/// The last holder puts it at the end of the LRU.
///
/// Expected execution context - process.
void metadata_put(struct metadata_cache *mc, struct metadata_area *area)
{
    bool wake;

    spin_lock(&mc->lock);
    wake = metadata_put_locked(mc, area);
    spin_unlock(&mc->lock);

    if (wake)
        dcorr_events_wake(&mc->events);
}

/// @brief Copies both entries of a slot, for a read
/// @details
/// The read is in the tree of reads of the data cache, so no write back of the
/// chunk changes the leading entry until it completes, and the copies are what
/// the lower device holds for it. A copy whose block failed is replaced with
/// the other one, and a warning says the chunk has one copy.
///
/// Expected execution context - dcorr_map, may sleep, see metadata_get.
/// @param mc      The metadata cache of the device
/// @param slot    The slot number
/// @param md      Where to copy the entries, by enum metadata_copy
/// @param written Set to whether the chunk was written back since the last flush of the lower device, so
///                that its copies differ until the next sync
/// @param copies  If not NULL, set to the copies whose metadata block of the chunk did not fail, a bit for each
///                by enum metadata_copy: with one bit, both entries of md are that copy
/// @param fresh   If not NULL, set to the sectors of the chunk whose write back since the last flush succeeded,
///                so that the leading entry holds the CRC of what the device holds there (D42, point 4)
/// @return BLK_STS_OK, or BLK_STS_IOERR if the metadata block of the chunk failed to read in both copies
blk_status_t metadata_copy_entries(struct metadata_cache *mc, u64 slot, struct metadata_entry md[METADATA_COPIES],
                                   bool *written, u8 *copies, u8 *fresh)
{
    struct metadata_area *area = metadata_get(mc, slot);
    unsigned int index = metadata_area_block(area, slot);
    unsigned int chunk = metadata_area_chunk(area, slot);
    blk_status_t status = BLK_STS_OK;
    u8 held = 0;
    u8 sectors;

    spin_lock(&mc->lock);
    for (unsigned int copy = 0; copy < METADATA_COPIES; copy++)
    {
        if (!test_bit(index, area->bad[copy]))
            held |= BIT(copy);
    }
    *written = test_bit(chunk, area->written);
    sectors = *written ? area->sectors[chunk] : 0;
    if (!held)
        status = BLK_STS_IOERR;
    else
        metadata_entries_locked(area, slot, md);
    spin_unlock(&mc->lock);

    metadata_put(mc, area);

    if (copies)
        *copies = held;
    if (fresh)
        *fresh = sectors;
    if (hweight8(held) == 1)
        DCORR_DEV_WARN_LIMIT(mc->ti, DCORR_LIMIT_READ_ONE_COPY, "the chunk at sector %llu (lower sector %llu) is read with one copy of its metadata\n",
                             (unsigned long long)layout_crc_sector(&mc->sb->layout, slot),
                             (unsigned long long)layout_slot_start(&mc->sb->layout, slot));

    return status;
}

/// @brief Whether so many areas are busy that the pins have to go before more chunks are written back
/// @details
/// A write back holds one area, which its completion pins, so the worker of the
/// data cache checks this before each chunk. Busy areas then stay below
/// METADATA_CROWDED plus the reads in dcorr_map, which let theirs go at once.
bool metadata_crowded(struct metadata_cache *mc)
{
    // Without the lock: a hint, which the worker reads again before each chunk
    return context_unsafe(READ_ONCE(mc->nr_busy)) >= METADATA_CROWDED;
}

/// @brief Forgets every area, so that the next use of a region reads it from the lower device
/// @details
/// Called when the device is suspended, as the lower device may change before
/// it is resumed: its table may be replaced. Nothing is in flight then, and the
/// data cache has written the trailing copies, so no area is in use.
///
/// Expected execution context - process, postsuspend.
void metadata_drop(struct metadata_cache *mc)
{
    struct metadata_area *area;
    struct metadata_area *next;

    spin_lock(&mc->lock);
    WARN_ON(!list_empty(&mc->pinned));
    list_for_each_entry_safe(area, next, &mc->lru, list)
    {
        rb_erase(&area->node, &mc->tree);
        RB_CLEAR_NODE(&area->node);
        area->state = METADATA_FREE;
        list_move(&area->list, &mc->free);
    }
    WARN_ON(!RB_EMPTY_ROOT(&mc->tree));
    spin_unlock(&mc->lock);
}

/// @brief Frees the pages of the areas and the tables
static void metadata_cache_free(struct metadata_cache *mc)
{
    if (mc->wq)
        destroy_workqueue(mc->wq);

    if (mc->areas)
    {
        for (unsigned int i = 0; i < METADATA_AREAS; i++)
        {
            for (unsigned int copy = 0; copy < METADATA_COPIES; copy++)
            {
                for (unsigned int j = 0; j < METADATA_AREA_PAGES; j++)
                {
                    if (mc->areas[i].pages[copy][j])
                        __free_page(mc->areas[i].pages[copy][j]);
                }
            }
        }
    }

    for (unsigned int j = 0; j < METADATA_AREA_PAGES; j++)
    {
        if (mc->scratch[j])
            __free_page(mc->scratch[j]);
    }

    if (mc->chunk_page)
        __free_page(mc->chunk_page);

    kvfree(mc->areas);
    // Nothing else runs: the cache is not shared yet, or the data cache is gone
    kvfree(context_unsafe(mc->kept));
    kfree(mc);
}

/// @brief Allocates the metadata cache whole: areas, their pages and the workqueue of loads
/// @details
/// Expected execution context - dcorr_ctr, may sleep.
/// @param ti     The target, for its name in the log and its errors, see dcorr_error
/// @param bdev   The lower device
/// @param sb     The superblock taken: the layout and where the CRC of every data sector starts, see
///               data_crc.h; it must outlive the cache
/// @param stats  The counters of the device
/// @param written The bitmap of written chunks, which must outlive the cache
/// @return The cache, or ERR_PTR(-ENOMEM)
struct metadata_cache *metadata_cache_create(struct dm_target *ti, struct block_device *bdev,
                                             const struct superblock_info *sb, struct dcorr_stats *stats,
                                             struct written_map *written)
{
    struct metadata_cache *mc = kzalloc_obj(*mc, GFP_KERNEL);

    if (!mc)
        return ERR_PTR(-ENOMEM);

    // Nobody else sees the cache yet: the analysis takes the lock as held from here on
    guard(spinlock_init)(&mc->lock);
    mc->tree = RB_ROOT;
    INIT_LIST_HEAD(&mc->free);
    INIT_LIST_HEAD(&mc->lru);
    INIT_LIST_HEAD(&mc->pinned);
    dcorr_events_init(&mc->events);
    mc->ti = ti;
    mc->bdev = bdev;
    mc->sb = sb;
    mc->stats = stats;
    mc->written = written;

    mc->areas = kvcalloc(METADATA_AREAS, sizeof(*mc->areas), GFP_KERNEL);
    mc->kept = kvcalloc(METADATA_AREAS, sizeof(*mc->kept), GFP_KERNEL);
    mc->wq = alloc_workqueue("dcorr_metadata", WQ_UNBOUND | WQ_MEM_RECLAIM, 0);
    mc->chunk_page = alloc_page(GFP_KERNEL);
    if (!mc->areas || !mc->kept || !mc->wq || !mc->chunk_page)
        goto error;

    for (unsigned int j = 0; j < METADATA_AREA_PAGES; j++)
    {
        mc->scratch[j] = alloc_page(GFP_KERNEL);
        if (!mc->scratch[j])
            goto error;
    }

    for (unsigned int i = 0; i < METADATA_AREAS; i++)
    {
        struct metadata_area *area = &mc->areas[i];

        for (unsigned int copy = 0; copy < METADATA_COPIES; copy++)
        {
            for (unsigned int j = 0; j < METADATA_AREA_PAGES; j++)
            {
                area->pages[copy][j] = alloc_page(GFP_KERNEL);
                if (!area->pages[copy][j])
                    goto error;
            }
        }
        RB_CLEAR_NODE(&area->node);
        INIT_LIST_HEAD(&area->pin_list);
        area->state = METADATA_FREE;
        area->mc = mc;
        INIT_WORK(&area->load_work, metadata_load);
        list_add_tail(&area->list, &mc->free);
    }

    return mc;

error:
    metadata_cache_free(mc);
    return ERR_PTR(-ENOMEM);
}

/// @brief Frees the metadata cache
/// @details
/// Expected execution context - dcorr_dtr, after the data cache is destroyed, may sleep.
void metadata_cache_destroy(struct metadata_cache *mc) __context_unsafe(/* the data cache is gone: nothing else runs */)
{
    for (unsigned int i = 0; i < METADATA_AREAS; i++)
        WARN_ON(mc->areas[i].users || mc->areas[i].state == METADATA_LOADING);

    metadata_cache_free(mc);
}
