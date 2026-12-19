#include <linux/blkdev.h>
#include <linux/bvec.h>
#include <linux/highmem.h>
#include <linux/slab.h>

#include "dm-dcorr.h"
#include "cache_internal.h"
#include "metadata.h"
#include "written.h"
#include "stripe_log.h"
#include "events.h"
#include "log.h"
#include "new_parity.h"

static int cache_entry_cmp(const void *slot, const struct rb_node *node)
{
    return cache_cmp(*(const u64 *)slot, rb_entry(node, struct cache_entry, node)->slot);
}

static bool cache_entry_less(struct rb_node *a, const struct rb_node *b)
{
    return rb_entry(a, struct cache_entry, node)->slot < rb_entry(b, struct cache_entry, node)->slot;
}

static int cache_read_node_cmp(const void *slot, const struct rb_node *node)
{
    return cache_cmp(*(const u64 *)slot, rb_entry(node, struct cache_read_node, node)->slot);
}

static bool cache_read_node_less(struct rb_node *a, const struct rb_node *b)
{
    return rb_entry(a, struct cache_read_node, node)->slot < rb_entry(b, struct cache_read_node, node)->slot;
}

/// @brief Finds the entry of a slot in the tree; the lock must be held
struct cache_entry *cache_find(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    return rb_entry_safe(rb_find(&slot, &cache->tree, cache_entry_cmp), struct cache_entry, node);
}

/// @brief Puts an entry into the tree; the lock must be held and the slot must not be there
void cache_insert(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    rb_add(&entry->node, &cache->tree, cache_entry_less);
}

/// @brief Puts a read of a slot into the tree of reads in flight; the lock must be held
static void cache_insert_read(struct cache *cache, struct cache_read_node *lower, u64 slot) __must_hold(&cache->lock)
{
    lower->slot = slot;
    rb_add(&lower->node, &cache->reads, cache_read_node_less);
}

/// @brief Whether a read of a slot is in flight; the lock must be held
bool cache_reads_on(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    return rb_find(&slot, &cache->reads, cache_read_node_cmp);
}

/// @brief Whether a read of a slot in [first, end) is in flight; the lock must be held
static bool cache_reads_in(struct cache *cache, u64 first, u64 end) __must_hold(&cache->lock)
{
    struct rb_node *node = cache->reads.rb_node;
    u64 found = end;

    while (node)
    {
        u64 slot = rb_entry(node, struct cache_read_node, node)->slot;

        if (slot < first)
        {
            node = node->rb_right;
            continue;
        }
        found = slot;
        node = node->rb_left;
    }

    return found < end;
}

/// @brief Copies the data of a write into an entry, at the place of its first sector in the chunk
static void copy_to_entry(struct cache_entry *entry, struct bio *bio, unsigned int first)
{
    char *base = kmap_local_page(entry->page);
    unsigned int offset = first << SECTOR_SHIFT;
    struct bio_vec bvec;
    struct bvec_iter iter;

    bio_for_each_segment(bvec, bio, iter)
    {
        memcpy_from_bvec(base + offset, &bvec);
        offset += bvec.bv_len;
    }

    kunmap_local(base);
}

/// @brief Copies sectors of an entry into the start of a read
static void copy_from_entry(struct cache_entry *entry, struct bio *bio,
                            unsigned int first, unsigned int sectors)
{
    char *base = kmap_local_page(entry->page);
    unsigned int offset = first << SECTOR_SHIFT;
    struct bvec_iter start = bio->bi_iter;
    struct bio_vec bvec;
    struct bvec_iter iter;

    start.bi_size = sectors << SECTOR_SHIFT;
    __bio_for_each_segment(bvec, bio, iter, start)
    {
        memcpy_to_bvec(&bvec, base + offset);
        offset += bvec.bv_len;
    }

    kunmap_local(base);
}

/// @brief Moves the failed entries back to the dirty ones, so the worker tries them again
void cache_retry_failed(struct cache *cache) __must_hold(&cache->lock)
{
    struct cache_entry *entry;

    list_for_each_entry(entry, &cache->failed, list)
        entry->state = CACHE_DIRTY;
    list_splice_tail_init(&cache->failed, &cache->dirty);
    cache->nr_dirty += cache->nr_failed;
    cache->nr_failed = 0;
}

/// @brief Takes the entry of the chunk of a logical sector for a write, the lock held on return
/// @details
/// Waits while the entry of the chunk is under write back, or while no entry
/// is free. With no entry and nothing that could free one, as all entries
/// failed to write back, gives up. Parity entries are a pool of their own,
/// which writes never take.
///
/// Expected execution context - dcorr_map, may sleep.
/// @return The entry, with the lock held; or NULL, with the lock released
static struct cache_entry *cache_take_entry(struct cache *cache, sector_t sector)
    __cond_acquires(nonnull, &cache->lock)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    u64 slot = layout_slot(layout, sector);
    struct cache_entry *entry;

    spin_lock(&cache->lock);
    for (;;)
    {
        entry = cache_find(cache, slot);
        if (entry && entry->state != CACHE_WRITING)
            return entry;

        if (entry)
        {
            atomic64_inc(&cache->stats->busy_waits);
            cache_wait(cache);
            continue;
        }

        if (cache->nr_free)
        {
            entry = list_first_entry(&cache->free, struct cache_entry, list);
            list_del_init(&entry->list);
            cache->nr_free--;
            entry->slot = slot;
            entry->mask = 0;
            cache_insert(cache, entry);
            return entry;
        }

        if (!cache->nr_dirty && !cache->nr_writing)
        {
            spin_unlock(&cache->lock);
            DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_CACHE_FULL, "no entry for the write at sector %llu (lower sector %llu): the cache is full of chunks that failed to write back\n",
                                (unsigned long long)sector, (unsigned long long)layout_data_sector(layout, sector));
            return NULL;
        }

        atomic64_inc(&cache->stats->free_waits);
        spin_unlock(&cache->lock);
        cache_kick(cache);
        dcorr_might_wait_worker();
        spin_lock(&cache->lock);
        if (!cache->nr_free && (cache->nr_dirty || cache->nr_writing))
            cache_wait(cache);
    }
}

/// @brief Marks sectors of an entry written and the entry dirty; the lock must be held
static void cache_mark_dirty(struct cache *cache, struct cache_entry *entry, unsigned int first,
                             unsigned int sectors) __must_hold(&cache->lock)
{
    entry->mask |= sector_mask(first, sectors);

    if (entry->state == CACHE_DIRTY)
        return;
    if (entry->state == CACHE_FAILED)
    {
        list_del_init(&entry->list);
        cache->nr_failed--;
    }
    entry->state = CACHE_DIRTY;
    entry->dirtied = jiffies;
    list_add_tail(&entry->list, &cache->dirty);
    cache->nr_dirty++;
}

/// @brief Writes a bio into the cache
/// @details
/// Device mapper splits requests at chunk boundaries, so the bio is within one
/// chunk. Takes the entry of the chunk, see cache_take_entry, copies the data
/// and completes the bio at once. A FUA write completes once the worker has
/// written back everything and flushed the lower device. With no entry to
/// take, the write fails.
///
/// Expected execution context - dcorr_map, may sleep.
/// @param cache The cache of the device
/// @param bio   Write with bi_sector relative to the start of the target
void cache_write(struct cache *cache, struct bio *bio)
{
    unsigned int first = bio->bi_iter.bi_sector % DCORR_CHUNK_SECTORS;
    bool fua = bio->bi_opf & REQ_FUA;
    struct cache_entry *entry;
    bool kick;

    entry = cache_take_entry(cache, bio->bi_iter.bi_sector);
    if (!entry)
    {
        bio_io_error(bio);
        return;
    }

    copy_to_entry(entry, bio, first);
    cache_mark_dirty(cache, entry, first, bio_sectors(bio));
    cache_trace(cache, DCORR_TRACE_WRITE, entry->slot, -1, -1);

    kick = fua || cache->nr_free < CACHE_START_FREE;
    if (fua)
        bio_list_add(&cache->flushes, bio);
    spin_unlock(&cache->lock);

    if (kick)
        cache_kick(cache);
    else
        cache_schedule(cache);

    if (!fua)
        bio_endio(bio);
}

/// @brief Writes zeros into sectors of one chunk in the cache, as a write of zeros would
/// @return 0, or -EIO if no entry could be taken
static int cache_zero(struct cache *cache, sector_t sector, unsigned int sectors)
{
    unsigned int first = sector % DCORR_CHUNK_SECTORS;
    struct cache_entry *entry;
    bool kick;

    entry = cache_take_entry(cache, sector);
    if (!entry)
        return -EIO;

    memzero_page(entry->page, first << SECTOR_SHIFT, sectors << SECTOR_SHIFT);
    cache_mark_dirty(cache, entry, first, sectors);
    kick = cache->nr_free < CACHE_START_FREE;
    spin_unlock(&cache->lock);

    if (kick)
        cache_kick(cache);
    else
        cache_schedule(cache);
    return 0;
}

/// @brief Zeroes the range of a write zeroes bio, and completes it
/// @details
/// Device mapper does not split write zeroes at chunks. The partial chunks at
/// its ends are written as zeros through the cache, as a write would be; its
/// whole chunks go to the worker as a discard does, see cache_discard_bios,
/// and read as zeros once their bits are cleared. REQ_NOUNMAP changes nothing:
/// nothing is passed down. Like a write, it is durable after the next flush;
/// with REQ_FUA it completes once the worker has flushed.
///
/// Expected execution context - dcorr_map, may sleep.
/// @param cache The cache of the device
/// @param bio   Write zeroes with bi_sector relative to the start of the target, outside any read only range
void cache_write_zeroes(struct cache *cache, struct bio *bio)
{
    sector_t start = bio->bi_iter.bi_sector;
    sector_t end = bio_end_sector(bio);
    sector_t head = min_t(sector_t, end, round_up(start, DCORR_CHUNK_SECTORS));
    sector_t tail = max_t(sector_t, head, round_down(end, DCORR_CHUNK_SECTORS));

    if ((start < head && cache_zero(cache, start, head - start)) ||
        (tail < end && cache_zero(cache, tail, end - tail)))
    {
        bio_io_error(bio);
        return;
    }

    if (head < tail)
        cache_discard(cache, bio);
    else if (bio->bi_opf & REQ_FUA)
        cache_flush(cache, bio);
    else
        bio_endio(bio);
}

/// @brief Serves the start of a read from the cache, or tells the caller to read it from below
/// @details
/// Cuts the bio, with dm_accept_partial_bio, to the run of sectors from its
/// start that are all in the cache or all not in it; device mapper sends the
/// rest as another bio. A run in the cache is copied and completed here.
///
/// A run not in the cache of a chunk never written back, whose bit in the
/// bitmap of written chunks is clear, is zeros, completed here without a read.
/// The bit is set under the lock when the first write back of the chunk ends,
/// so it is tested under the same hold.
///
/// Any other run not in the cache goes to the lower device by the caller. It is put
/// into the tree of reads first, under the same hold of the lock, and stays
/// there until cache_read_done, so a write back of the chunk waits for it. If
/// the chunk is under write back already, the read waits for it to end
/// instead: the sectors are not written back, but a stream of such reads would
/// otherwise keep the write back waiting for ever. A write of those sectors
/// that comes meanwhile is concurrent with the read, so the read may return the
/// data from before it.
///
/// Expected execution context - dcorr_map, may sleep.
/// @param cache The cache of the device
/// @param bio   Read with bi_sector relative to the start of the target
/// @param lower Free node in the per-bio data of the bio, used if it is read from below
/// @return true if the bio was completed, false if it has to be read from below
bool cache_read(struct cache *cache, struct bio *bio, struct cache_read_node *lower)
{
    struct written_map *written = cache->dc->written;
    u64 slot = layout_slot(&cache->dc->sb.layout, bio->bi_iter.bi_sector);
    unsigned int first = bio->bi_iter.bi_sector % DCORR_CHUNK_SECTORS;
    unsigned int sectors = bio_sectors(bio);
    struct cache_entry *entry;
    unsigned int run = sectors;
    bool cached = false;
    bool waited = false;
    bool unwritten = false;

    spin_lock(&cache->lock);
    for (;;)
    {
        entry = cache_find(cache, slot);
        if (!entry)
            break;

        cached = entry->mask & BIT(first);
        if (cached || entry->state != CACHE_WRITING)
        {
            run = run_length(entry->mask, first, sectors, cached);
            break;
        }

        if (!waited)
            atomic64_inc(&cache->stats->read_waits);
        waited = true;
        cache_wait(cache);
    }

    if (cached)
        copy_from_entry(entry, bio, first, run);
    else if (!written_test(written, slot))
        unwritten = true;
    else
        cache_insert_read(cache, lower, slot);
    spin_unlock(&cache->lock);

    if (run < sectors)
        dm_accept_partial_bio(bio, run);
    if (unwritten)
    {
        atomic64_inc(&cache->stats->unwritten_reads);
        zero_fill_bio(bio);
    }
    if (cached || unwritten)
        bio_endio(bio);

    return cached || unwritten;
}

/// @brief Takes a read of the lower device out of the tree of reads in flight
/// @details
/// Wakes the worker only if the chunk is under write back, or the worker waits
/// for the reads of a discard, as only then it may wait for the read.
///
/// Expected execution context - process, lower_read_complete.
/// @param cache The cache of the device
/// @param lower The node cache_read put into the tree
void cache_read_done(struct cache *cache, struct cache_read_node *lower)
{
    struct cache_entry *entry;
    bool wake;

    spin_lock(&cache->lock);
    rb_erase(&lower->node, &cache->reads);
    entry = cache_find(cache, lower->slot);
    wake = (entry && entry->state == CACHE_WRITING) || cache->discard_waits;
    if (wake)
        cache_event(cache);
    spin_unlock(&cache->lock);

    if (wake)
        dcorr_events_wake(&cache->events);
}

/// @brief Hands a chunk to the worker to settle, after a read that matched only its leading copy
/// @details
/// After a crash between the flush that made a write back durable and its
/// trailing copy, or with the trailing write lost, the leading copy of a chunk
/// has the CRC of its data and the trailing copy that of an older version.
/// Nothing would settle it before its next write back, and the older data,
/// put back by a drive that lost the write from its cache, would pass. So a
/// read that matched only the leading copy in a sector hands the chunk to the
/// worker, see cache_settle_reads. The table holds CACHE_SETTLES slot numbers;
/// one already there is not added again, and when it is full the chunk is
/// left out, for a later read to hand it again.
///
/// Expected execution context - process, lower_read_complete.
void cache_queue_settle(struct cache *cache, u64 slot)
{
    bool queued = false;

    spin_lock(&cache->lock);
    for (unsigned int i = 0; i < cache->nr_settles; i++)
    {
        if (cache->settles[i] == slot)
            queued = true;
    }
    if (!queued && cache->nr_settles < CACHE_SETTLES)
    {
        cache->settles[cache->nr_settles++] = slot;
        queued = true;
    }
    spin_unlock(&cache->lock);

    if (queued)
        cache_kick(cache);
}

/// @brief Hands an empty flush to the worker, which completes it
/// @details
/// Expected execution context - dcorr_map.
void cache_flush(struct cache *cache, struct bio *bio)
{
    spin_lock(&cache->lock);
    bio_list_add(&cache->flushes, bio);
    spin_unlock(&cache->lock);
    cache_kick(cache);
}

/// @brief Hands a discard, or a write zeroes with its ends zeroed, to the worker, which completes it
/// @details
/// The bio covers at least one whole chunk, and no block of the bitmap
/// invalid in both copies; dcorr_map has checked that. The bits are cleared by the
/// worker, see cache_discard_bios, as a sync writes the blocks of the bitmap
/// from RAM, and only the worker runs syncs while the device is live.
///
/// Expected execution context - dcorr_map.
void cache_discard(struct cache *cache, struct bio *bio)
{
    spin_lock(&cache->lock);
    bio_list_add(&cache->discards, bio);
    spin_unlock(&cache->lock);
    cache_kick(cache);
}

/// @brief Finds the entry of the first slot from this one on in the tree; the lock must be held
static struct cache_entry *cache_find_from(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    struct rb_node *node = cache->tree.rb_node;
    struct cache_entry *found = NULL;

    while (node)
    {
        struct cache_entry *entry = rb_entry(node, struct cache_entry, node);

        if (slot > entry->slot)
        {
            node = node->rb_right;
            continue;
        }
        found = entry;
        node = node->rb_left;
    }

    return found;
}

/// @brief Drops the entries of the slots [first, end), their data not yet written back; the lock must be held
/// @details
/// No entry may be under write back. A failed entry is dropped too: its data is
/// discarded. The trace has the discard of a chunk never written here whole, its
/// request and its step, as its stripe needs no log.
/// @param found The chunks written, bit i for the slot first + i, see written_find
static void cache_drop_range(struct cache *cache, u64 first, u64 end, const unsigned long *found)
    __must_hold(&cache->lock)
{
    struct cache_entry *entry = cache_find_from(cache, first);

    while (entry && entry->slot < end)
    {
        struct rb_node *next = rb_next(&entry->node);

        WARN_ON_ONCE(entry->state == CACHE_WRITING);
        if (!test_bit(entry->slot - first, found))
        {
            cache_trace(cache, DCORR_TRACE_DISCARD_REQ, entry->slot, -1, -1);
            cache_trace(cache, DCORR_TRACE_DISCARD, entry->slot, -1, -1);
        }
        if (entry->state == CACHE_FAILED)
            cache->nr_failed--;
        else
            cache->nr_dirty--;
        list_del(&entry->list);
        rb_erase(&entry->node, &cache->tree);
        entry->state = CACHE_FREE;
        entry->mask = 0;
        list_add(&entry->list, &cache->free);
        cache->nr_free++;

        entry = next ? rb_entry(next, struct cache_entry, node) : NULL;
    }
}

/// @brief Clears the bits of chunks of one region in the bitmap of written chunks; the lock must be held
/// @details
/// All under one hold of the lock, so that a read sees a chunk either as it was
/// or as zeros; a region lies in two blocks of the bitmap at most.
/// @param slot    The slot number of the first chunk
/// @param nr      Number of chunks, all of one region
/// @param cleared Bit i is set for the chunk i of the region if its bit was set; its other bits are left
/// @return Whether a bit was set
static bool cache_clear_bits(struct cache *cache, u64 slot, u64 nr, unsigned long *cleared) __must_hold(&cache->lock)
{
    unsigned int index = layout_slot_index(&cache->dc->sb.layout, slot);
    bool any = false;
    u64 done;

    for (u64 i = 0; i < nr; i += done)
        any |= written_clear(cache->dc->written, slot + i, nr - i, &done, cleared, index + i);
    if (any)
        cache->clears++;

    return any;
}

/// @brief Marks the entries of chunks of one region whose bits were cleared for the next sync to zero
/// @details
/// The next sync zeroes them in both copies of the metadata, see metadata_zero;
/// chunks never written are left, their entries match no data already. The
/// reads of the lower device in flight on the chunks are waited for first, as
/// they may still be about to copy the entries of their chunk. If too many areas
/// are busy, the worker syncs first, see cache_crowded_flush; if that fails, the
/// chunks are not marked, and a read of them in a range read only later may
/// return their old data.
///
/// Expected execution context - the worker, with no write back in flight; may sleep.
/// @param slot    The slot number of the first chunk
/// @param nr      Number of chunks, all of one region
/// @param cleared The chunks whose bit was set, see cache_clear_bits
/// @param sync    Set to the error of a sync of crowded areas, after which no more chunks are marked
static void cache_zero_cleared(struct cache *cache, u64 slot, u64 nr, const unsigned long *cleared, int *sync)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    struct metadata_area *area;

    if (*sync)
        return;

    spin_lock(&cache->lock);
    cache->discard_waits = true;
    while (cache_reads_in(cache, slot, slot + nr))
        cache_wait(cache);
    cache->discard_waits = false;
    spin_unlock(&cache->lock);

    *sync = cache_crowded_flush(cache);
    if (*sync)
        return;
    area = metadata_get(metadata, slot);
    metadata_zero(metadata, area, cleared);
    metadata_put(metadata, area);
}

/// @brief Clears the bits of the parity slots of stripes with no data, and has the next sync zero their entries
/// @details
/// See cache_clear_bits and cache_zero_cleared. The stripes are not marked, as
/// zeros are their parity, see cache_resync_marked.
///
/// Expected execution context - the worker, with no write back in flight; may sleep.
/// @param slot The slot number of the first parity slot
/// @param nr   Number of slots, all of one region
/// @param sync See cache_zero_cleared
void cache_clear_parity(struct cache *cache, u64 slot, u64 nr, int *sync)
{
    DECLARE_BITMAP(cleared, DCORR_MAX_REGION_CHUNKS);
    bool any;

    bitmap_zero(cleared, DCORR_MAX_REGION_CHUNKS);
    spin_lock(&cache->lock);
    any = cache_clear_bits(cache, slot, nr, cleared);
    spin_unlock(&cache->lock);
    if (any)
        cache_zero_cleared(cache, slot, nr, cleared, sync);
}

/// @brief Emits an event of each chunk written of a discard, if the tracepoint is on
/// @param slot  The slot number of the first chunk
/// @param nr    Number of chunks
/// @param found The chunks written, see written_find
static void cache_trace_discard(struct cache *cache, enum dcorr_trace_stripe e, u64 slot, unsigned int nr,
                                const unsigned long *found)
{
    unsigned int i;

    if (!trace_dcorr_stripe_enabled())
        return;
    for_each_set_bit(i, found, nr)
        cache_trace(cache, e, slot + i, -1, -1);
}

/// @brief Writes back the dirty parity entries of the stripes of the chunks a discard clears, before it marks them
/// @details
/// The mark drops what the parity entries of a stripe hold, see
/// cache_mark_resync, and the delta of a member whose write the drive lost
/// may be the only place its new data is left: written back first, the
/// parity has it, and the resync rebuilds the member from it, as a fresh
/// member passes by its leading copy only (D51). All the dirty parity entries
/// go, as for a rebuild, see cache_rebuild_ready; one whose write back fails
/// marks its stripe, and holds nothing more. The parity of new data of a
/// stripe with deferred members is not dropped by the mark, so it waits for
/// nothing.
///
/// Expected execution context - the worker, with no write back of data in flight; may sleep.
/// @param slot  The slot number of the first chunk
/// @param nr    Number of chunks
/// @param found The chunks written, whose stripes the discard marks
static void cache_discard_parity(struct cache *cache, u64 slot, unsigned int nr, const unsigned long *found)
{
    spin_lock(&cache->lock);
    for (;;)
    {
        LIST_HEAD(picked);
        bool dirty = false;
        bool busy = false;
        unsigned int i;

        for_each_set_bit(i, found, nr)
        {
            for (unsigned int p = 0; p < cache->parity_columns; p++)
            {
                struct cache_entry *entry = cache_find(cache, cache_parity_slot(cache, slot + i, p));

                if (!entry)
                    continue;
                dirty |= entry->state == CACHE_DIRTY;
                busy |= entry->state != CACHE_DIRTY;
            }
        }
        if (busy)
        {
            cache_wait(cache);
            continue;
        }
        if (!dirty)
            break;

        cache_pick_parity(cache, &picked, true);
        spin_unlock(&cache->lock);
        cache_write_back_picked_parity(cache, &picked);
        spin_lock(&cache->lock);
    }
    spin_unlock(&cache->lock);
}

/// @brief Carries out a discard of chunks of one interleave unit whose stripes share a block of the log
/// @details
/// The dirty parity entries of the stripes of the chunks written are written
/// back first, see cache_discard_parity. The bits of the stripes of the chunks written are set in the log of dirty
/// stripes and waited for before anything is dropped or cleared (D43, point 2):
/// a sync may make the clear durable before the stripes are recomputed, as that
/// of crowded areas or of a first write back after the discard, and after a
/// crash only the log tells that their parity encodes the old data. No sync
/// comes between the log and the clear, which marks the stripes, and a sync
/// leaves the bits of marked stripes. Chunks never written need no log.
///
/// The entries are dropped, the bits cleared and the stripes marked for their
/// resync, those stuck to be tried again, under one hold of the lock: a read
/// between the first two would find neither the entry nor the bit clear, and
/// return the data below, older than that of the entry. The trace (D40) has the
/// request of each chunk written before the log, and its step, Discard, under
/// that hold.
///
/// Expected execution context - the worker, with no write back in flight; may sleep.
/// @param cache The cache of the device
/// @param slot  The slot number of the first chunk
/// @param nr    Number of chunks
/// @param sync  See cache_zero_cleared
/// @return 0, or the error of the write of the log, with nothing dropped nor cleared
static int cache_discard_part(struct cache *cache, u64 slot, unsigned int nr, int *sync)
{
    DECLARE_BITMAP(found, DCORR_MAX_REGION_CHUNKS);
    DECLARE_BITMAP(cleared, DCORR_MAX_REGION_CHUNKS);
    unsigned int i;
    bool any;
    bool wake;
    int r;

    bitmap_zero(found, DCORR_MAX_REGION_CHUNKS);
    bitmap_zero(cleared, DCORR_MAX_REGION_CHUNKS);
    spin_lock(&cache->lock);
    any = written_find(cache->dc->written, slot, nr, found);
    cache_trace_discard(cache, DCORR_TRACE_DISCARD_REQ, slot, nr, found);
    spin_unlock(&cache->lock);
    if (any)
    {
        cache_discard_parity(cache, slot, nr, found);
        r = stripe_log_set(cache->dc->log, cache_stripe_index(cache, slot), nr, found);
        if (r)
        {
            cache_trace_discard(cache, DCORR_TRACE_DISCARD_FAILS, slot, nr, found);
            return r;
        }
    }

    spin_lock(&cache->lock);
    cache_drop_range(cache, slot, slot + nr, found);
    // No write back is in flight, so the bits set are still those found
    if (any)
        cache_clear_bits(cache, slot, nr, cleared);
    // A delta built on zeros would not match the parity of the old data: the stripes are recomputed instead
    for_each_set_bit(i, found, nr)
    {
        cache_mark_resync(cache, slot + i);
        __clear_bit(cache_stripe_index(cache, slot + i), cache->stuck);
    }
    cache_trace_discard(cache, DCORR_TRACE_DISCARD, slot, nr, found);
    wake = !list_empty(&cache->free);
    cache_event(cache);
    spin_unlock(&cache->lock);
    if (wake)
        dcorr_events_wake(&cache->events);

    if (any)
        cache_zero_cleared(cache, slot, nr, cleared, sync);
    return 0;
}

/// @brief Carries out the discards handed to the worker, and completes them
/// @details
/// The whole chunks of a write zeroes come here too; one with REQ_FUA is handed
/// on to the flushes, which the worker takes right after.
/// Waits for the write backs in flight first, so that no entry is under write
/// back and no bit is set meanwhile. For the whole chunks of each discard, an
/// interleave unit at a time, the stripes of those written are set in the log,
/// the entries dropped and the bits cleared, see cache_discard_part: the slots
/// of a range of chunks run in order only within a unit (D45). A discard whose write of
/// the log fails stops there and fails: the rest of its range keeps its data,
/// and what was cleared before stays so.
/// A cleared bit reaches the device with the next sync, and
/// the entries of the chunk are zeroed then, so a discard is durable once a
/// flush from above that follows it completes; until then the chunk may hold
/// its old data after a crash. The first write back of such a chunk syncs
/// first, see cache_prepare_metadata.
///
/// Expected execution context - the worker, may sleep.
void cache_discard_bios(struct cache *cache, struct bio_list *discards)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct bio *bio;
    int sync = 0;

    cache_wait_until(cache, !cache_peek_writing(cache));

    while ((bio = bio_list_pop(discards)))
    {
        sector_t first = DIV_ROUND_UP(bio->bi_iter.bi_sector, DCORR_CHUNK_SECTORS);
        sector_t end = bio_end_sector(bio) / DCORR_CHUNK_SECTORS;
        sector_t chunk = first;
        int r = 0;

        while (chunk < end)
        {
            sector_t sector = chunk * DCORR_CHUNK_SECTORS;
            u64 slot = layout_slot(layout, sector);
            u64 nr = min((u64)(end - chunk), layout_unit_left(layout, slot));

            nr = min(nr, stripe_log_block_left(cache->dc->log, cache_stripe_index(cache, slot)));
            r = cache_discard_part(cache, slot, nr, &sync);
            if (r)
                break;
            chunk += nr;
            cond_resched();
        }

        if (bio_op(bio) == REQ_OP_DISCARD)
            atomic64_add(chunk - first, &cache->stats->discarded_chunks);
        if (r)
        {
            bio_io_error(bio);
            continue;
        }
        if (bio->bi_opf & REQ_FUA)
        {
            spin_lock(&cache->lock);
            bio_list_add(&cache->flushes, bio);
            spin_unlock(&cache->lock);
            continue;
        }
        bio_endio(bio);
    }
}

/// @brief Writes back everything before the device is suspended
/// @details
/// Called from postsuspend, when device mapper has no bio of the device in
/// flight. Tries the failed entries once more; those that fail again keep their
/// data in RAM, which is lost if the target is destroyed, as a suspend cannot fail.
/// Waits for a whole pass of the worker with nothing left to write back, and
/// for its jobs, as its resync of the marked stripes sends jobs of parity after
/// the entries are written back, see cache_resync_marked.
/// Then flushes the lower device and writes the trailing copies of the
/// metadata, see cache_sync, so that no metadata area is pinned. If that sync
/// fails, the areas are unpinned anyway, as the metadata in RAM is dropped on
/// suspend, but their pin marks are kept, see metadata_keep_marks: the same
/// table resumed, or the next one, which takes them over, holds them as its
/// own, and its first sync writes the trailing copies (D52). A table that
/// writes nothing, shut or read only, has nothing of its own to write but what
/// an earlier suspend that failed left, and keeps that in RAM, see cache_open
/// (D53).
///
/// Expected execution context - process, may sleep.
void cache_suspend(struct cache *cache)
{
    unsigned long failed;
    int r;

    if (cache_writes_nothing(cache))
    {
        spin_lock(&cache->lock);
        cache->suspended = true;
        spin_unlock(&cache->lock);
        cancel_delayed_work_sync(&cache->worker);
        trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_SUSPEND, -1, -1, -1, -1, 0, 0, 0, 0);
        return;
    }

    spin_lock(&cache->lock);
    cache->write_all = true;
    cache->suspended = true;
    cache_retry_failed(cache);
    spin_unlock(&cache->lock);

    cache_kick(cache);
    dcorr_might_wait_worker();
    cache_wait_until(cache, !cache_peek_dirty(cache) && !cache_peek_writing(cache));
    flush_delayed_work(&cache->worker);
    cache_wait_until(cache, !cache_peek_writing(cache));
    cancel_delayed_work_sync(&cache->worker);

    r = cache_sync(cache, NULL, false);
    trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_SUSPEND, -1, -1, -1, -1, 0, 0, 0, !r);
    if (r)
    {
        metadata_keep_marks(cache->dc->metadata);
        DCORR_DEV_ERR(cache->dc->ti, "the lower device failed to flush on suspend, the trailing metadata of the chunks written back since the last flush is not written; their pin marks are kept for the next resume\n");
    }
    // The second copies of the log of dirty stripes, which nothing else waits for
    stripe_log_wait(cache->dc->log);

    spin_lock(&cache->lock);
    cache->write_all = false;
    failed = cache->nr_failed;
    spin_unlock(&cache->lock);

    if (failed)
        DCORR_DEV_ERR(cache->dc->ti, "%lu chunks failed to write back on suspend, their data is only in RAM\n",
                      failed);
}

/// @brief Lets the worker schedule itself again after a suspend
void cache_resume(struct cache *cache)
{
    spin_lock(&cache->lock);
    cache->suspended = false;
    spin_unlock(&cache->lock);

    cache_kick(cache);
}

/// @brief Records that bits may have been cleared in RAM and not on the device, before the first resume
/// @details
/// For a bitmap taken from the table this one replaces, see written_take_over:
/// a discard of the old table may have cleared bits its last sync did not
/// write, so the first write back of a chunk with its bit clear syncs first,
/// as after a discard of this table, see cache_prepare_street.
///
/// Expected execution context - preresume, before the worker first runs.
void cache_clears_unsynced(struct cache *cache)
{
    cache->clears = cache->synced_clears + 1;
}

/// @brief Numbers of dirty and failed entries, of stripes marked for their resync and of stripes with deferred
/// members, for dmsetup status
/// @details
/// Dirty are the entries not yet on the lower device, of data and of parity, those under write back among them.
/// The stripes with deferred members are those with an entry of the parity of new data, read without a lock.
void cache_counters(struct cache *cache, unsigned long *dirty, unsigned long *failed, unsigned long *resync,
                    unsigned long *deferred)
{
    struct new_parity_pool *pool = cache_new_parity(cache);

    spin_lock(&cache->lock);
    *dirty = cache->nr_dirty + cache->nr_writing + cache->nr_parity_dirty + cache->nr_parity_writing;
    *failed = cache->nr_failed;
    *resync = cache->nr_resync;
    spin_unlock(&cache->lock);
    *deferred = pool ? READ_ONCE(pool->nr_used) : 0;
}

/// @brief Allocates the pool of the parity of new data, unless it is there, before D is first set above 0 (D39)
/// @details
/// The pool lives until the cache is destroyed, so a lower D keeps it. The
/// worker takes it with smp_load_acquire, once it is whole.
///
/// Expected execution context - the constructor or a message of the target, may sleep.
/// @param mb The size of the pool in MiB, see new_parity_create
/// @return 0, or -ENOMEM
int cache_defer_enable(struct cache *cache, unsigned int mb)
{
    struct new_parity_pool *pool;
    int r = 0;

    mutex_lock(&cache->new_parity_lock);
    if (!cache->new_parity)
    {
        pool = new_parity_create(cache->parity_columns, mb);
        if (IS_ERR(pool))
            r = PTR_ERR(pool);
        else
            // Pairs with cache_new_parity: the worker sees the pool whole
            smp_store_release(&cache->new_parity, pool);
    }
    mutex_unlock(&cache->new_parity_lock);

    return r;
}

/// @brief Frees the pages of the entries and the tables
static void cache_free(struct cache *cache)
{
    if (cache->wq)
        destroy_workqueue(cache->wq);

    if (cache->entries)
    {
        for (unsigned long i = 0; i < CACHE_ENTRIES; i++)
        {
            if (cache->entries[i].page)
                __free_page(cache->entries[i].page);
        }
    }

    if (cache->parity_entries)
    {
        for (unsigned long i = 0; i < cache->nr_parity_entries; i++)
        {
            if (cache->parity_entries[i].page)
                __free_page(cache->parity_entries[i].page);
            if (cache->parity_entries[i].pending)
                __free_page(cache->parity_entries[i].pending);
        }
    }

    if (cache->stripe_pages)
    {
        for (unsigned int i = 0; i < CACHE_STRIPE_BATCH; i++)
        {
            if (cache->stripe_pages[i])
                __free_page(cache->stripe_pages[i]);
        }
    }

    kvfree(cache->stripe_pages);
    kvfree(cache->stripe_bvecs);
    kvfree(cache->parity);
    kvfree(cache->parity_masks);
    kvfree(cache->stale);
    kvfree(cache->op_trace);
    kvfree(cache->batch_new);
    kvfree(cache->rebuild_matrix);
    kvfree(cache->rebuild_inverse);
    new_parity_destroy(cache->new_parity);
    mutex_destroy(&cache->new_parity_lock);
    kvfree(cache->job_table);
    kvfree(cache->gather);
    kvfree(cache->gather_masks);
    kvfree(cache->parity_gather);
    kvfree(cache->parity_gather_masks);
    kvfree(cache->parity_entries);
    kvfree(cache->resync);
    kvfree(cache->stuck);
    kvfree(cache->tombs);
    kvfree(cache->busy);
    kvfree(cache->entries);
    kfree(cache);
}

/// @brief Allocates the cache whole: entries, parity entries, their pages, jobs and the worker
/// @details
/// Expected execution context - dcorr_ctr, may sleep.
/// @param dc The context of the target, with the lower device already open
/// @return The cache, or ERR_PTR(-ENOMEM)
struct cache *cache_create(struct dcorr_ctx *dc)
{
    struct cache *cache = kzalloc_obj(*cache, GFP_KERNEL);

    if (!cache)
        return ERR_PTR(-ENOMEM);

    // Nobody else sees the cache yet: the analysis takes the lock as held from here on
    guard(spinlock_init)(&cache->lock);
    cache->tree = RB_ROOT;
    cache->reads = RB_ROOT;
    cache->blocks = RB_ROOT;
    INIT_LIST_HEAD(&cache->free);
    INIT_LIST_HEAD(&cache->dirty);
    INIT_LIST_HEAD(&cache->failed);
    INIT_LIST_HEAD(&cache->parity_free);
    INIT_LIST_HEAD(&cache->parity_dirty);
    INIT_LIST_HEAD(&cache->free_jobs);
    INIT_LIST_HEAD(&cache->rebuilds);
    bio_list_init(&cache->flushes);
    bio_list_init(&cache->discards);
    dcorr_events_init(&cache->events);
    mutex_init(&cache->new_parity_lock);
    INIT_DELAYED_WORK(&cache->worker, cache_worker);
    cache->dc = dc;
    cache->stats = &dc->stats;
    cache->read_only = !(dm_table_get_mode(dc->ti->table) & BLK_OPEN_WRITE);

    cache->street_sectors = clamp_t(unsigned int, queue_max_sectors(bdev_get_queue(dc->lower->bdev)),
                                    DCORR_CHUNK_SECTORS, CACHE_STREET_CHUNKS * DCORR_CHUNK_SECTORS);

    cache->entries = kvcalloc(CACHE_ENTRIES, sizeof(*cache->entries), GFP_KERNEL);
    cache->gather = kvcalloc(DCORR_MAX_REGION_CHUNKS, sizeof(*cache->gather), GFP_KERNEL);
    cache->gather_masks = kvcalloc(DCORR_MAX_REGION_CHUNKS, sizeof(*cache->gather_masks), GFP_KERNEL);
    cache->parity_gather = kvcalloc(DCORR_MAX_REGION_CHUNKS, sizeof(*cache->parity_gather), GFP_KERNEL);
    cache->parity_gather_masks = kvcalloc(DCORR_MAX_REGION_CHUNKS, sizeof(*cache->parity_gather_masks), GFP_KERNEL);
    cache->parity_columns = dc->sb.layout.parity_columns;
    cache->nr_parity_entries = max_t(unsigned long, PARITY_ENTRIES, cache->parity_columns);
    cache->parity_entries = kvcalloc(cache->nr_parity_entries, sizeof(*cache->parity_entries), GFP_KERNEL);
    cache->resync = kvcalloc(BITS_TO_LONGS(cache_stripes(cache)), sizeof(unsigned long), GFP_KERNEL);
    cache->stuck = kvcalloc(BITS_TO_LONGS(cache_stripes(cache)), sizeof(unsigned long), GFP_KERNEL);
    cache->tombs = kvcalloc(BITS_TO_LONGS(cache_stripes(cache)), sizeof(unsigned long), GFP_KERNEL);
    cache->busy = kvcalloc(BITS_TO_LONGS(cache_stripes(cache)), sizeof(unsigned long), GFP_KERNEL);
    cache->stripe_pages = kvcalloc(CACHE_STRIPE_BATCH, sizeof(*cache->stripe_pages), GFP_KERNEL);
    cache->stripe_bvecs = kvcalloc(CACHE_STRIPE_BATCH, sizeof(*cache->stripe_bvecs), GFP_KERNEL);
    cache->parity = kvcalloc((size_t)cache->parity_columns * CACHE_STRIPE_BATCH, sizeof(*cache->parity), GFP_KERNEL);
    cache->parity_masks = kvmalloc(CACHE_STRIPE_BATCH, GFP_KERNEL);
    cache->stale = kvcalloc(CACHE_STRIPE_BATCH, sizeof(*cache->stale), GFP_KERNEL);
    cache->batch_new = kvcalloc(CACHE_STRIPE_BATCH, sizeof(*cache->batch_new), GFP_KERNEL);
    cache->op_trace = kvcalloc(CACHE_STRIPE_BATCH, sizeof(*cache->op_trace), GFP_KERNEL);
    cache->rebuild_matrix = kvmalloc(cache->parity_columns * cache->parity_columns, GFP_KERNEL);
    cache->rebuild_inverse = kvmalloc(cache->parity_columns * cache->parity_columns, GFP_KERNEL);
    cache->wq = alloc_ordered_workqueue("dcorr_write_back", WQ_MEM_RECLAIM);
    if (!cache->entries || !cache->parity_entries || !cache->resync || !cache->stuck || !cache->tombs || !cache->busy ||
        !cache->gather ||
        !cache->gather_masks ||
        !cache->parity_gather || !cache->parity_gather_masks ||
        !cache->stripe_pages || !cache->stripe_bvecs || !cache->parity || !cache->parity_masks || !cache->stale ||
        !cache->batch_new || !cache->op_trace || !cache->rebuild_matrix || !cache->rebuild_inverse || !cache->wq ||
        cache_alloc_jobs(cache))
        goto error;

    memset(cache->parity_masks, 0xff, CACHE_STRIPE_BATCH);
    for (unsigned int i = 0; i < CACHE_STRIPE_BATCH; i++)
    {
        cache->stripe_pages[i] = alloc_page(GFP_KERNEL);
        if (!cache->stripe_pages[i])
            goto error;
    }

    for (unsigned long i = 0; i < CACHE_ENTRIES; i++)
    {
        struct cache_entry *entry = &cache->entries[i];

        entry->page = alloc_page(GFP_KERNEL);
        if (!entry->page)
            goto error;
        RB_CLEAR_NODE(&entry->node);
        entry->state = CACHE_FREE;
        list_add_tail(&entry->list, &cache->free);
    }
    cache->nr_free = CACHE_ENTRIES;

    for (unsigned long i = 0; i < cache->nr_parity_entries; i++)
    {
        struct cache_entry *entry = &cache->parity_entries[i];

        entry->page = alloc_page(GFP_KERNEL | __GFP_ZERO);
        entry->pending = alloc_page(GFP_KERNEL | __GFP_ZERO);
        if (!entry->page || !entry->pending)
            goto error;
        RB_CLEAR_NODE(&entry->node);
        entry->state = CACHE_FREE;
        list_add_tail(&entry->list, &cache->parity_free);
    }
    cache->nr_parity_free = cache->nr_parity_entries;

    return cache;

error:
    cache_free(cache);
    return ERR_PTR(-ENOMEM);
}

/// @brief Frees the cache
/// @details
/// Device mapper suspends a device before destroying its active table, so
/// nothing is in flight and only failed entries can hold data. Their chunks
/// are lost, and named in the log.
///
/// Expected execution context - dcorr_dtr, may sleep.
void cache_destroy(struct cache *cache) __context_unsafe(/* suspended: nothing else runs */)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct cache_entry *entry;

    cancel_delayed_work_sync(&cache->worker);

    WARN_ON(cache->nr_writing || cache->nr_parity_writing || !bio_list_empty(&cache->flushes) || !bio_list_empty(&cache->discards) ||
            !RB_EMPTY_ROOT(&cache->reads) || !RB_EMPTY_ROOT(&cache->blocks));
    list_for_each_entry(entry, &cache->dirty, list)
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_LOST_UNWRITTEN, "the chunk at sector %llu (lower sector %llu) is lost: it was never written back\n",
                            (unsigned long long)layout_crc_sector(layout, entry->slot),
                            (unsigned long long)layout_slot_start(layout, entry->slot));
    list_for_each_entry(entry, &cache->failed, list)
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_LOST_FAILED, "the chunk at sector %llu (lower sector %llu) is lost: its write back failed\n",
                            (unsigned long long)layout_crc_sector(layout, entry->slot),
                            (unsigned long long)layout_slot_start(layout, entry->slot));
    if (cache->nr_dirty || cache->nr_failed)
        DCORR_DEV_ERR(cache->dc->ti, "%lu chunks are lost\n",
                      cache->nr_dirty + cache->nr_failed);

    cache_free(cache);
}
