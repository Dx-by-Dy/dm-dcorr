#include <linux/blkdev.h>
#include <linux/highmem.h>

#include "dm-dcorr.h"
#include "cache_internal.h"
#include "metadata.h"
#include "written.h"
#include "stripe_log.h"
#include "events.h"
#include "data_crc.h"
#include "log.h"
#include "waits.h"
#include "gf.h"
#include "new_parity.h"

/// @brief The number of the stripe of a slot, for the bitmap of stripes to resync
/// @details Stripes go by the index of their member in column 0, group by group; a short last group has fewer.
u64 cache_stripe_index(struct cache *cache, u64 slot)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    u64 key = layout_member_slot(layout, slot, 0);
    u64 group_slots = layout_group_slots(layout);

    return key / group_slots * layout->column_regions * layout->region_chunks + key % group_slots;
}

/// @brief The bits of the bitmaps of stripes, see cache_stripe_index
u64 cache_stripes(struct cache *cache)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;

    return layout->groups * layout->column_regions * layout->region_chunks;
}

/// @brief Whether the stripe of a slot cannot be recomputed now, see cache->stuck; the lock must be held
bool cache_stripe_stuck(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    return test_bit(cache_stripe_index(cache, slot), cache->stuck);
}

/// @brief Ends the resync of the stripe of a slot: its parity matches its data again; the lock must be held
void cache_clear_resync(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    u64 index = cache_stripe_index(cache, slot);

    if (__test_and_clear_bit(index, cache->resync))
        cache->nr_resync--;
    __clear_bit(index, cache->stuck);
}

/// @brief Whether the stripe of a slot is marked for its resync; the lock must be held
bool cache_stripe_marked(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    return test_bit(cache_stripe_index(cache, slot), cache->resync);
}

/// @brief Gives a parity entry with nothing in it back to the pool; the lock must be held
static void cache_free_parity(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    rb_erase(&entry->node, &cache->tree);
    entry->whole = false;
    entry->state = CACHE_FREE;
    list_add(&entry->list, &cache->parity_free);
    cache->nr_parity_free++;
}

/// @brief Lets a parity entry take the deltas of the writes of data that ended, once none is in flight; the lock must be held
/// @details
/// The worker puts the delta of each write of data into pending before it
/// sends it, and the write counts itself among the writers; it is added to the
/// page only once the last writer has ended, and only if every one succeeded:
/// a failed one marks the stripe for its resync, and then the deltas are
/// dropped (D37, point 3). An entry under write back takes them once its
/// write back ends. An entry left with nothing to write back goes back to the
/// pool. The sum of the deltas is a XOR, done here under the lock.
/// @return Whether the entry became dirty
bool cache_parity_settle(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    bool dirtied = false;

    if (entry->state == CACHE_WRITING || entry->writers)
        return false;

    if (entry->deltas && !cache_stripe_marked(cache, entry->slot))
    {
        u8 *page = kmap_local_page(entry->page);
        u8 *pending = kmap_local_page(entry->pending);

        gf_mul_add(page, pending, 1, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
        kunmap_local(pending);
        kunmap_local(page);
        if (entry->state == CACHE_CLEAN)
        {
            entry->state = CACHE_DIRTY;
            entry->dirtied = jiffies;
            list_add_tail(&entry->list, &cache->parity_dirty);
            cache->nr_parity_dirty++;
            dirtied = true;
        }
    }
    if (entry->deltas)
    {
        memzero_page(entry->pending, 0, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
        entry->deltas = false;
    }

    if (entry->state == CACHE_CLEAN)
        cache_free_parity(cache, entry);

    return dirtied;
}

/// @brief Marks the stripe of a slot for its resync; the lock must be held
/// @details
/// See cache->resync. Its parity entries drop what they hold: a dirty one
/// becomes clean, the deltas of writes in flight are dropped as they settle,
/// and one under write back is zeroed once its write ends, see
/// cache_parity_settle.
/// @return Whether the stripe was not marked before
bool cache_mark_resync(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    bool newly = !__test_and_set_bit(cache_stripe_index(cache, slot), cache->resync);

    if (newly)
        cache->nr_resync++;

    for (unsigned int i = 0; i < cache->parity_columns; i++)
    {
        struct cache_entry *entry = cache_find(cache, cache_parity_slot(cache, slot, i));

        if (!entry || entry->state == CACHE_WRITING)
            continue;
        if (entry->state == CACHE_DIRTY)
        {
            list_del_init(&entry->list);
            cache->nr_parity_dirty--;
            memzero_page(entry->page, 0, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
            entry->whole = false;
            entry->state = CACHE_CLEAN;
        }
        cache_parity_settle(cache, entry);
    }

    return newly;
}

/// @brief Ends the write back of a parity entry once its last job is done; the lock must be held
/// @details
/// A written one sets the bit of its slot in the bitmap of written chunks. A
/// failed one is not tried again: a delta is never retried, and its stripe is
/// marked for its resync (D37, point 6). Either way it holds nothing to write
/// back any more, and settles: it takes the deltas of the writes of data that
/// came meanwhile, or goes back to the pool, see cache_parity_settle.
void cache_finish_parity(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    bool newly = false;

    cache->nr_parity_writing--;

    if (!entry->status)
        written_set(cache->dc->written, entry->slot);
    else
    {
        atomic64_inc(&cache->stats->stale_stripes);
        newly = cache_mark_resync(cache, entry->slot);
    }
    cache_trace_end(cache, entry, newly);

    memzero_page(entry->page, 0, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
    entry->whole = false;
    entry->state = CACHE_CLEAN;
    if (cache_parity_settle(cache, entry))
        cache->parity_dirtied = true;
}

/// @brief How many of n neighbouring stripes get the parity entries they lack; the lock must be held
/// @details Stripe by stripe from the first, up to the first whose entries the free ones do not hold.
/// @param first A member of the first stripe; the others follow it in its column
static unsigned int cache_parity_fits(struct cache *cache, u64 first, unsigned int n) __must_hold(&cache->lock)
{
    unsigned long free = cache->nr_parity_free;
    unsigned int s;

    for (s = 0; s < n; s++)
    {
        unsigned int lacking = 0;

        for (unsigned int i = 0; i < cache->parity_columns; i++)
            lacking += !cache_find(cache, cache_parity_slot(cache, first + s, i));
        if (lacking > free)
            break;
        free -= lacking;
    }

    return s;
}

/// @brief Whether the worker has to write back parity entries to keep some of the pool free; the lock must be held
static bool cache_parity_under_pressure(struct cache *cache) __must_hold(&cache->lock)
{
    return cache->nr_parity_free + cache->nr_parity_writing <
           cache->nr_parity_entries * (100 - CACHE_STOP_PERCENT) / 100;
}

/// @brief Takes the dirty parity entries due for write back onto a list; the lock must be held
/// @details All of them, or those older than CACHE_AGE_MS and as many as keep the pool from running short.
void cache_pick_parity(struct cache *cache, struct list_head *picked, bool all) __must_hold(&cache->lock)
{
    while (!list_empty(&cache->parity_dirty))
    {
        struct cache_entry *entry = list_first_entry(&cache->parity_dirty, struct cache_entry, list);

        if (!all && !cache_parity_under_pressure(cache) &&
            time_before(jiffies, entry->dirtied + msecs_to_jiffies(CACHE_AGE_MS)))
            break;

        list_move_tail(&entry->list, picked);
        entry->state = CACHE_WRITING;
        cache->nr_parity_dirty--;
        cache->nr_parity_writing++;
        cache_trace_parity_taken(cache, entry);
    }
}

static int cache_write_back_parity(struct cache *cache, unsigned int nr);

/// @brief Writes back picked parity entries with their dirty neighbours, in streets
/// @details Once a sync fails, those left are given up: their stripes are marked for their resync.
/// @return 0, or the error of a sync
int cache_write_back_picked_parity(struct cache *cache, struct list_head *picked)
{
    int r = 0;

    while (!list_empty(picked))
    {
        struct cache_entry *entry = list_first_entry(picked, struct cache_entry, list);

        if (r)
        {
            list_del_init(&entry->list);
            cache_abandon_entry(cache, entry);
            continue;
        }
        r = cache_write_back_parity(cache, cache_gather(cache, entry, cache->parity_gather,
                                                        cache->parity_gather_masks));
    }

    return r;
}

/// @brief How a batch of stripes is written back, see cache_batch_ready
enum cache_batch_kind
{
    /// @brief By read-modify-write: none of its stripes is marked for its resync or has deferred members
    CACHE_BATCH_RMW,

    /// @brief By a stripe operation: a stripe of it is marked, or is caught up as it may defer no more members, and
    /// none is stuck
    CACHE_BATCH_OP,

    /// @brief Its data without parity: all its stripes are stuck (D37, point 7)
    CACHE_BATCH_PLAIN,

    /// @brief Its data with the parity of its stripes deferred: each may defer one more member (D39, point 1)
    CACHE_BATCH_DEFER,
};

/// @brief Whether the parity entries of a stripe hold anything, so that a write back is in flight on it or due;
/// the lock must be held
static bool cache_stripe_has_parity(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    for (unsigned int i = 0; i < cache->parity_columns; i++)
    {
        if (cache_find(cache, cache_parity_slot(cache, slot, i)))
            return true;
    }

    return false;
}

/// @brief Whether the group of a slot is under guard, so that no member of its stripes is deferred (D39, point 5)
static bool cache_guarded(struct cache *cache, u64 slot)
{
    return test_bit(layout_slot_group(&cache->dc->sb.layout, slot), cache->dc->guarded);
}

/// @brief How the stripe of a slot is written back; the lock must be held
/// @details
/// A stripe marked for its resync goes by a stripe operation, or without
/// parity if stuck. Another defers its member while D allows one more
/// deferred member in it, its group is not under guard, see dcorr_error, no
/// parity entry of it holds anything, so that nothing but deferred write backs
/// is in flight on it, and it has an entry of the pool of the parity of new
/// data or one is free (D39, points 1 to 3 and 5). A
/// stripe with deferred members that may not defer this one is caught up by a
/// stripe operation that writes it back; the others go by read-modify-write.
/// @param budget The free entries of the pool not promised to stripes before this one, lowered if this one takes one
/// @param full   Set if the stripe goes by read-modify-write only as the pool has no free entry
static enum cache_batch_kind cache_stripe_kind(struct cache *cache, u64 slot, unsigned long *budget, bool *full)
    __must_hold(&cache->lock)
{
    struct new_parity_pool *pool = cache_new_parity(cache);
    unsigned int defer = READ_ONCE(cache->dc->defer_parity);
    struct new_parity *entry;
    u64 columns;

    *full = false;
    if (cache_stripe_marked(cache, slot))
        return cache_stripe_stuck(cache, slot) ? CACHE_BATCH_PLAIN : CACHE_BATCH_OP;
    if (!pool)
        return CACHE_BATCH_RMW;

    entry = new_parity_find(pool, cache_stripe_index(cache, slot));
    columns = (entry ? entry->columns : 0) | BIT_ULL(layout_slot_column(&cache->dc->sb.layout, slot));
    if (hweight64(columns) > defer || cache_guarded(cache, slot) || cache_stripe_has_parity(cache, slot))
        return entry ? CACHE_BATCH_OP : CACHE_BATCH_RMW;
    if (entry)
        return CACHE_BATCH_DEFER;
    if (!*budget)
    {
        *full = true;
        return CACHE_BATCH_RMW;
    }
    (*budget)--;
    return CACHE_BATCH_DEFER;
}

/// @brief Waits until n neighbouring stripes may start, and tells how many of them the pool of parity holds; the lock must be held
/// @details
/// The stripes wait for the jobs in flight on them: only those of a stripe
/// operation with ops_only, as the deltas of two writes of data add up in any
/// order, or all of them for a stripe operation (D37, point 5). Then they take
/// the parity entries they lack from the pool; with none free for the first
/// stripe, the worker writes back the dirty parity entries, which needs no
/// entry, and else waits for the jobs in flight, whose deltas make entries
/// dirty or free them.
///
/// Expected execution context - the worker, may sleep.
/// @param first    The slot of the member in column 0 of the first stripe
/// @param ops_only Whether only the jobs of a stripe operation keep the stripes waiting
/// @param parity   Whether the stripes take parity entries
/// @param fits     Set once ready to the stripes from the first whose parity entries the pool holds, at least one
/// @return 0 once ready; 1 after a wait, with the lock let go meanwhile; or the error of a sync of the write back of
/// parity entries
static int cache_stripes_ready(struct cache *cache, u64 first, unsigned int n, bool ops_only, bool parity,
                               unsigned int *fits) __must_hold(&cache->lock)
{
    LIST_HEAD(picked);
    int r;

    if (cache_stripes_busy(cache, first, first + n - 1, ops_only))
    {
        cache_wait(cache);
        return 1;
    }

    *fits = parity ? cache_parity_fits(cache, first, n) : n;
    if (*fits)
        return 0;

    atomic64_inc(&cache->stats->parity_waits);
    if (!cache->nr_parity_dirty)
    {
        cache_wait(cache);
        return 1;
    }

    cache_pick_parity(cache, &picked, true);
    spin_unlock(&cache->lock);
    r = cache_write_back_picked_parity(cache, &picked);
    spin_lock(&cache->lock);

    return r ? r : 1;
}

/// @brief Waits until a batch of gathered chunks may start, and cuts it to what the pool of parity holds; the lock must be held
/// @details
/// A batch is the run of stripes from the first of the same kind, see
/// cache_stripe_kind: a stripe operation takes only the stripes that must go
/// so, never one that would go by read-modify-write: a stripe is not
/// recomputed by choice, as the model of D37 has it (D40). The deferred ones
/// take the free entries of the
/// pool of the parity of new data in order, and the stripes past those go by
/// read-modify-write. It waits as cache_stripes_ready says, and its kind is
/// found again after each wait, as a completion may have marked a stripe
/// meanwhile. Cut
/// short, a batch ends at the last border of a metadata block inside it, as a
/// street does, so that the streets of two batches share no metadata block,
/// see cache_next_street.
///
/// Expected execution context - the worker, may sleep.
/// @param rest The chunks gathered from the first of the batch on
/// @param n    The chunks of the batch, at most rest, set to those that go
/// @param kind Set to how the batch is written back
/// @param full Set to the stripes of the batch that go by read-modify-write only as the pool of the parity of new
///             data has no free entry
/// @return 0, or the error of a sync of the write back of parity entries
static int cache_batch_ready(struct cache *cache, struct cache_entry *const *chunks, unsigned int rest,
                             unsigned int *n, enum cache_batch_kind *kind, unsigned int *full) __must_hold(&cache->lock)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct new_parity_pool *pool = cache_new_parity(cache);
    u64 first = layout_member_slot(layout, chunks[0]->slot, 0);
    bool lacking[CACHE_STRIPE_BATCH];
    unsigned int want = *n;
    unsigned int fits;
    int r;

    do
    {
        unsigned long budget = pool ? pool->nr_entries - pool->nr_used : 0;

        *kind = cache_stripe_kind(cache, chunks[0]->slot, &budget, &lacking[0]);
        for (*n = 1; *n < want; (*n)++)
        {
            if (cache_stripe_kind(cache, chunks[*n]->slot, &budget, &lacking[*n]) != *kind)
                break;
        }
        r = cache_stripes_ready(cache, first, *n, *kind != CACHE_BATCH_OP,
                                *kind == CACHE_BATCH_RMW || *kind == CACHE_BATCH_OP, &fits);
    } while (r == 1);
    if (r)
        return r;

    if (fits < rest)
    {
        unsigned int past = layout_slot_index(layout, chunks[fits]->slot) % DCORR_CHUNKS_PER_METADATA_BLOCK;

        if (past < fits)
            fits -= past;
    }
    *n = fits;

    *full = 0;
    for (unsigned int s = 0; *kind == CACHE_BATCH_RMW && s < fits; s++)
        *full += lacking[s];

    return 0;
}

/// @brief The parity entry of a slot: the one in the cache, or a clean one from the pool; the lock must be held
/// @details The caller saw that the pool holds it, see cache_parity_fits.
static struct cache_entry *cache_parity_entry(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    struct cache_entry *entry = cache_find(cache, slot);

    if (entry)
        return entry;

    entry = list_first_entry(&cache->parity_free, struct cache_entry, list);
    list_del_init(&entry->list);
    cache->nr_parity_free--;
    entry->slot = slot;
    // A parity entry is written whole: cache_gather would zero the sectors out of its mask
    entry->mask = 0xff;
    entry->state = CACHE_CLEAN;
    cache_insert(cache, entry);
    return entry;
}

/// @brief Takes the parity entries of the stripes of a stripe operation; the lock must be held
/// @details
/// From the pool, or the entries the stripes have already: nothing is in flight
/// on the stripes, see cache_batch_ready, so these hold deltas of data already
/// on the device, which the whole parity replaces. The entries go under write
/// back of all sectors, see cache_take_for_street.
/// @param first The slot of the member in column 0 of the first stripe
static void cache_take_parity(struct cache *cache, u64 first, unsigned int n) __must_hold(&cache->lock)
{
    for (unsigned int i = 0; i < cache->parity_columns; i++)
    {
        for (unsigned int s = 0; s < n; s++)
        {
            struct cache_entry *entry = cache_parity_entry(cache, cache_parity_slot(cache, first + s, i));

            WARN_ON_ONCE(entry->state == CACHE_WRITING || entry->writers);
            if (entry->state == CACHE_DIRTY)
            {
                list_del_init(&entry->list);
                cache->nr_parity_dirty--;
            }
            if (entry->deltas)
            {
                memzero_page(entry->pending, 0, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
                entry->deltas = false;
            }
            entry->whole = true;
            entry->state = CACHE_WRITING;
            cache->nr_parity_writing++;
            cache_take_for_street(cache, entry);
            cache->parity[i * CACHE_STRIPE_BATCH + s] = entry;
        }
    }
}

/// @brief Gives back a parity entry taken for a stripe operation and not written back
static void cache_put_parity(struct cache *cache, struct cache_entry *entry)
{
    memzero_page(entry->page, 0, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
    spin_lock(&cache->lock);
    cache->nr_parity_writing--;
    entry->state = CACHE_CLEAN;
    cache_parity_settle(cache, entry);
    cache_event(cache);
    spin_unlock(&cache->lock);
    dcorr_events_wake(&cache->events);
}

/// @brief Reads n neighbouring chunks of one region into the pages of the stripe operation
/// @return 0, or the error of the read
static int cache_read_column(struct cache *cache, u64 slot, unsigned int n)
{
    struct bio bio;
    int r;

    bio_init(&bio, cache->dc->lower->bdev, cache->stripe_bvecs, n, REQ_OP_READ);
    bio.bi_iter.bi_sector = layout_slot_start(&cache->dc->sb.layout, slot);
    for (unsigned int s = 0; s < n; s++)
        __bio_add_page(&bio, cache->stripe_pages[s], DCORR_CHUNK_SECTORS << SECTOR_SHIFT, 0);
    r = dcorr_submit_bio_wait(&bio);
    bio_uninit(&bio);

    return r;
}

/// @brief What follows a member read for parity that fails its CRC, for the log, see cache_member_report
#define CACHE_MEMBER_MARKED "the stripe is marked for its resync"
#define CACHE_MEMBER_REBUILT "it is rebuilt from its stripe if it can be"
#define CACHE_MEMBER_STALE "its parity is left stale"

/// @brief The sectors of a chunk read for parity that match neither copy of its CRCs, but those skipped
/// @details
/// A member read by a stripe operation, or the old data or the old parity read
/// by read-modify-write. A sector passes if it matches either copy of the
/// metadata, but a fresh one only the leading copy, as for a read from above,
/// see lower_read_check: else the old data of a write the drive lost would go
/// into the parity (D51).
/// @return Their number, or -1 if the metadata of the chunk cannot be read
static int cache_member_mismatches(struct cache *cache, u64 slot, const u8 *data, u8 skip)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    sector_t sector = layout_crc_sector(layout, slot);
    struct metadata_entry md[METADATA_COPIES];
    int mismatches = 0;
    bool written;
    u8 fresh;

    if (metadata_copy_entries(cache->dc->metadata, slot, md, &written, NULL, &fresh))
        return -1;

    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        __le64 crc;

        if (skip & BIT(i))
            continue;
        crc = data_crc_sector(cache->dc->sb.salt_crc, sector + i, data + (i << SECTOR_SHIFT));
        if (crc != md[METADATA_LEAD].crc[i] && ((fresh & BIT(i)) || crc != md[METADATA_TRAIL].crc[i]))
            mismatches++;
    }

    return mismatches;
}

/// @brief Counts the sectors of a chunk read for parity that failed their CRCs, and puts its group under guard
/// @param then What the caller does then, for the log
static void cache_member_report(struct cache *cache, u64 slot, int mismatches, const char *then)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;

    atomic64_add(mismatches, &cache->stats->crc_mismatches);
    dcorr_error(cache->dc->ti, layout_slot_group(layout, slot));
    DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "CRC mismatch in %d sectors of the chunk at sector %llu (lower sector %llu), read for the parity of its stripe: %s\n",
                        mismatches, (unsigned long long)layout_crc_sector(layout, slot),
                        (unsigned long long)layout_slot_start(layout, slot), then);
}

/// @brief Whether a chunk read for parity matches its CRCs, but in the sectors skipped, see cache_member_mismatches
/// @param then What the caller does if not, for the log
static bool cache_member_valid(struct cache *cache, u64 slot, const u8 *data, u8 skip, const char *then)
{
    int mismatches = cache_member_mismatches(cache, slot, data, skip);

    if (mismatches > 0)
        cache_member_report(cache, slot, mismatches, then);
    return !mismatches;
}

/// @brief Adds a data member of a stripe of a stripe operation to its parity entries, see cache_stripe_compute
/// @param s      The stripe in the batch
/// @param column The column of the member
/// @param data   The member as read or rebuilt; for the member the operation writes back, its data on the device,
///               if read, which takes the sectors of its mask from its entry
/// @param chunk  The entry of the member the operation writes back, or NULL for another
/// @param mask   The sectors of it written back
/// @param read   Whether data holds the member read
/// @param cancel Whether it is a deferred member written again, whose old data leaves the parity of new data first
static void cache_stripe_add(struct cache *cache, unsigned int s, unsigned int column, u8 *data,
                             struct cache_entry *chunk, u8 mask, bool read, bool cancel)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    const unsigned int bytes = DCORR_CHUNK_SECTORS << SECTOR_SHIFT;

    if (chunk)
    {
        u8 *entry = kmap_local_page(chunk->page);

        // The deferred value of the member out of the parity of new data it started from
        for (unsigned int i = 0; cancel && i < cache->parity_columns; i++)
        {
            u8 *parity = kmap_local_page(cache->parity[i * CACHE_STRIPE_BATCH + s]->page);

            gf_mul_add(parity, data, gf_coef(layout->parity_columns, i, column), bytes);
            kunmap_local(parity);
        }
        if (!read)
            memcpy(data, entry, bytes);
        else
        {
            for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
            {
                if (mask & BIT(i))
                    memcpy(data + (i << SECTOR_SHIFT), entry + (i << SECTOR_SHIFT), SECTOR_SIZE);
            }
        }
        kunmap_local(entry);
    }

    for (unsigned int i = 0; i < cache->parity_columns; i++)
    {
        u8 *parity = kmap_local_page(cache->parity[i * CACHE_STRIPE_BATCH + s]->page);

        gf_mul_add(parity, data, gf_coef(layout->parity_columns, i, column), bytes);
        kunmap_local(parity);
    }
}

/// @brief Rebuilds a member of a stripe of a stripe operation that failed its read or its CRC (D42, point 4)
/// @details
/// The member is read again with its stripe and its erasures rebuilt and
/// written in place, see cache_rebuild_chunk, before the parity is computed.
/// One that cannot be rebuilt leaves its stripe stale, as before the rebuild
/// (D37, point 7). What was done is kept for the trace, see struct cache_op_trace.
///
/// Expected execution context - the worker, may sleep.
/// @param member The slot of the member
/// @param s      The stripe in the batch
/// @param range  The sectors of the member wanted from the device
/// @param own    Whether it is the member the operation writes back, which the model does not read
/// @param ok     Set if the member is in cache->stripe_pages at its column
/// @return 0, or the error of the sync of crowded areas
static int cache_op_rebuild(struct cache *cache, u64 member, unsigned int s, u8 range, bool own, bool *ok)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct cache_op_trace *op = &cache->op_trace[s];
    unsigned int column = layout_slot_column(layout, member);
    unsigned int k = min_t(unsigned int, hweight64(op->rebuilt), CACHE_OP_REBUILDS);
    struct cache_rebuild_result result;
    bool marked;
    int r;

    *ok = false;
    r = cache_crowded_flush(cache);
    if (r)
        return r;
    // Nothing is in flight on the stripe, so nothing marks it meanwhile
    spin_lock(&cache->lock);
    marked = cache_stripe_marked(cache, member);
    spin_unlock(&cache->lock);

    if (cache_rebuild_chunk(cache, member, range, marked, &result))
    {
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the chunk at sector %llu (lower sector %llu) could not be rebuilt for the parity of its stripe: %s\n",
                            (unsigned long long)layout_crc_sector(layout, member),
                            (unsigned long long)layout_slot_start(layout, member), CACHE_MEMBER_STALE);
        cache->stale[s] = true;
        op->bad = column;
        op->others[k] = result.others;
        op->outside |= own || result.outside;
        return 0;
    }

    *ok = true;
    if (!result.rebuilt)
    {
        // It passes, read again
        if (!own)
            op->read |= BIT_ULL(column);
        return 0;
    }

    atomic64_add(hweight8(result.rebuilt), &cache->stats->rebuilt);
    DCORR_DEV_WARN_LIMIT(cache->dc->ti, DCORR_LIMIT_REBUILT, "rebuilt %u sectors of the chunk at sector %llu (lower sector %llu) for the parity of its stripe, and wrote them in place\n",
                         hweight8(result.rebuilt), (unsigned long long)layout_crc_sector(layout, member),
                         (unsigned long long)layout_slot_start(layout, member));
    op->outside |= own || result.outside || k == CACHE_OP_REBUILDS;
    if (op->outside)
        return 0;
    op->others[k] = result.others;
    op->rebuilt |= BIT_ULL(column);
    if (!result.repaired)
        op->unrepaired |= BIT_ULL(column);

    return 0;
}

/// @brief Computes the parity of n neighbouring stripes into their parity entries: a stripe operation
/// @details
/// The stripes are those of n neighbouring chunks of one data column taken for
/// write back, whose new data their entries hold in the sectors of their
/// masks, or with no chunks, those of a resync, see cache_resync_marked; no job
/// writes a member of them meanwhile, see cache_stripes_ready. Each data column is read from the lower device,
/// the n chunks of a column with one read, and checked by its CRCs; the chunks
/// of the column written back take the sectors of their masks from their
/// entries, and only the others from the device. A chunk whose bit in the
/// bitmap of written chunks is clear counts as zeros and is not read (D38). The
/// parity entries get the sum of the data times their coefficients, see
/// gf_mul_add.
///
/// A member that fails its read or its CRC is rebuilt from the parity on the
/// device and written in place, see cache_op_rebuild: the operation is a
/// resync or a catch-up, whose stripe has no parity entry holding anything,
/// see cache_stripe_kind. One that cannot be rebuilt leaves its stripe stale:
/// its parity is not computed, and its data is written back without it (D37,
/// point 7). So does a deferred member written again that fails, as its old
/// data must leave the parity of new data. The areas of the metadata are
/// unpinned first if too many are busy, as the check of the CRCs takes them,
/// see cache_crowded_flush.
///
/// A stripe with an entry of the parity of new data in cache->batch_new is
/// caught up (D39, point 1): its parity starts from that entry, which holds
/// its deferred members times their coefficients, and they are not read. A
/// deferred member that the operation writes back is read whole, checked by
/// its CRCs in all sectors, and taken out of the parity before its new data
/// goes in.
///
/// Expected execution context - the worker, may sleep.
/// @param first  The slot of the member in column 0 of the first stripe
/// @param chunks The entries of the chunks of data, in order, or NULL
/// @param masks  The sectors of each that it writes back, see cache_gather
/// @param n      The stripes, at most CACHE_STRIPE_BATCH
/// @return 0, or the error of the sync of crowded areas
static int cache_stripe_compute(struct cache *cache, u64 first, struct cache_entry *const *chunks, const u8 *masks,
                                unsigned int n)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    struct new_parity *const *entries = cache->batch_new;
    unsigned int data_columns = layout->columns - layout->parity_columns;
    unsigned int own = chunks ? layout_slot_column(layout, chunks[0]->slot) : UINT_MAX;
    const unsigned int bytes = DCORR_CHUNK_SECTORS << SECTOR_SHIFT;
    bool read[CACHE_STRIPE_BATCH];
    bool skip[CACHE_STRIPE_BATCH];
    bool cancel[CACHE_STRIPE_BATCH];
    bool lost[CACHE_STRIPE_BATCH];
    int r;

    for (unsigned int s = 0; s < n; s++)
    {
        cache->stale[s] = false;
        cache->op_trace[s] = (struct cache_op_trace){.bad = -1};
        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            struct page *page = cache->parity[i * CACHE_STRIPE_BATCH + s]->page;

            if (entries[s])
                memcpy_page(page, 0, entries[s]->pages[i], 0, bytes);
            else
                memzero_page(page, 0, bytes);
        }
    }

    for (unsigned int column = 0; column < data_columns; column++)
    {
        u64 member = layout_member_slot(layout, first, column);
        bool any = false;

        for (unsigned int s = 0; s < n; s++)
        {
            bool deferred = entries[s] && (entries[s]->columns & BIT_ULL(column));
            bool written = written_test(dc->written, member + s);

            skip[s] = deferred && column != own;
            cancel[s] = deferred && column == own;
            lost[s] = false;
            // A deferred member has its bit set: its write back ended, and a discard would have marked the stripe
            if (WARN_ON_ONCE(cancel[s] && !written))
            {
                cache->stale[s] = true;
                cache->op_trace[s].outside = true;
            }
            read[s] = !skip[s] && written && (column != own || masks[s] != 0xff || cancel[s]);
            any |= read[s];
        }

        if (any)
        {
            r = cache_crowded_flush(cache);
            if (r)
                return r;

            r = cache_read_column(cache, member, n);
            if (r)
            {
                atomic64_inc(&cache->stats->read_errors);
                dcorr_error(dc->ti, layout_slot_group(&dc->sb.layout, member));
                DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the read of %u members of stripes at lower sector %llu failed, err=%d: each is read again with its stripe\n",
                                    n, (unsigned long long)layout_slot_start(layout, member), r);
            }
            for (unsigned int s = 0; s < n; s++)
            {
                const u8 *data;
                bool valid;

                if (!read[s] || cache->stale[s])
                    continue;
                data = page_address(cache->stripe_pages[s]);
                valid = !r && cache_member_valid(cache, member + s, data, column == own && !cancel[s] ? masks[s] : 0,
                                                 cancel[s] ? CACHE_MEMBER_STALE : CACHE_MEMBER_REBUILT);
                if (valid && column != own)
                    cache->op_trace[s].read |= BIT_ULL(column);
                if (valid)
                    continue;
                if (!cancel[s])
                {
                    lost[s] = true;
                    continue;
                }
                cache->stale[s] = true;
                cache->op_trace[s].bad = column;
                cache->op_trace[s].outside = true;
            }
        }

        for (unsigned int s = 0; s < n; s++)
        {
            if (cache->stale[s] || skip[s] || lost[s] || (column != own && !read[s]))
                continue;
            cache_stripe_add(cache, s, column, page_address(cache->stripe_pages[s]),
                             column == own ? chunks[s] : NULL, column == own ? masks[s] : 0, read[s], cancel[s]);
        }

        // The pages of the column read are all taken: the rebuild reads the stripe into them
        for (unsigned int s = 0; s < n; s++)
        {
            bool ok;

            if (!lost[s])
                continue;
            r = cache_op_rebuild(cache, member + s, s, column == own ? (u8)~masks[s] : 0xff, column == own, &ok);
            if (r)
                return r;
            if (ok)
                cache_stripe_add(cache, s, column, page_address(cache->stripe_pages[column]),
                                 column == own ? chunks[s] : NULL, column == own ? masks[s] : 0, true, false);
        }
    }

    return 0;
}

/// @brief Gives back the entries of the parity of new data of n neighbouring stripes, those that have one
/// @param first The slot of the member in column 0 of the first stripe
static void cache_new_parity_drop(struct cache *cache, u64 first, unsigned int n)
{
    struct new_parity_pool *pool = cache_new_parity(cache);

    for (unsigned int s = 0; pool && s < n; s++)
    {
        struct new_parity *entry = new_parity_find(pool, cache_stripe_index(cache, first + s));

        if (entry)
            new_parity_free(pool, entry);
    }
}

/// @brief Emits the read of a member by a stripe operation that failed and could not be rebuilt
/// @param others The other members its rebuild found erased, see struct cache_rebuild_result
static void cache_trace_op_failed(struct cache *cache, u64 member, u64 others)
{
    cache_trace(cache, DCORR_TRACE_OP_READ, member, -1, -1);
    cache_trace_erased(cache, DCORR_TRACE_OP_READ_DONE, member, true, false, others);
}

/// @brief Emits the stripe operations of a batch whose parity is computed, and sets how their entries start (D40)
/// @details
/// For each stripe: its start, with the member it writes back if any; the
/// reads of its other members, in the order of the columns, a member rebuilt
/// with the other members its rebuild found erased and then its write in place;
/// then the read that could not be rebuilt, or the parity computed. The data of
/// a stale stripe goes without parity, as that of a stuck one; the parity of
/// the others is written whole.
static void cache_trace_op(struct cache *cache, u64 first, struct cache_entry *const *chunks, unsigned int n)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    unsigned int own = chunks ? layout_slot_column(layout, chunks[0]->slot) : 0;

    for (unsigned int s = 0; s < n; s++)
    {
        const struct cache_op_trace *op = &cache->op_trace[s];
        unsigned long read = op->read | op->rebuilt;
        unsigned int column;
        unsigned int k = 0;

        if (chunks)
            cache_trace_kind(chunks[s], cache->stale[s] ? DCORR_TRACE_START_PLAIN : DCORR_TRACE_OP_WRITE, false);
        for (unsigned int i = 0; i < cache->parity_columns && !cache->stale[s]; i++)
            cache_trace_kind(cache->parity[i * CACHE_STRIPE_BATCH + s], DCORR_TRACE_START_PARITY, false);

        if (!trace_dcorr_stripe_enabled())
            continue;
        trace_dcorr_stripe(cache->dc->trace_id, DCORR_TRACE_START_OP, cache_stripe_index(cache, first + s), -1, -1,
                           -1, chunks ? BIT_ULL(own) : 0);
        for_each_set_bit(column, &read, BITS_PER_LONG)
        {
            u64 member = layout_member_slot(layout, first + s, column);

            cache_trace(cache, DCORR_TRACE_OP_READ, member, -1, -1);
            if (!(op->rebuilt & BIT_ULL(column)))
            {
                cache_trace(cache, DCORR_TRACE_OP_READ_DONE, member, -1, 1);
                continue;
            }
            cache_trace_erased(cache, DCORR_TRACE_OP_READ_DONE, member, true, true, op->others[k++]);
            cache_trace(cache, DCORR_TRACE_REPAIR_DONE, member, -1, !(op->unrepaired & BIT_ULL(column)));
        }
        if (op->outside)
            cache_trace_stripe(cache, DCORR_TRACE_OUTSIDE, first + s);
        else if (op->bad >= 0)
            cache_trace_op_failed(cache, layout_member_slot(layout, first + s, op->bad), op->others[k]);
        else if (!cache->stale[s])
            cache_trace_stripe(cache, DCORR_TRACE_OP_COMPUTE, first + s);
    }
}

/// @brief Writes back a batch of stripes with a stripe operation over them
/// @details
/// The resync of marked stripes (D37, points 5 to 7), and the catch-up of
/// stripes with deferred members (D39). The worker takes the parity entries of
/// the stripes, see cache_take_parity, and the entries of the parity of new
/// data of those not marked; computes their whole parity, see
/// cache_stripe_compute; gives back every entry of the parity of new data of
/// the stripes, as a marked stripe is recomputed without it; and writes back
/// the chunks of data, if any, then the parity, in streets, its jobs marked as
/// those of a stripe operation. A stripe whose parity cannot be computed is
/// marked, if it was caught up, and becomes stuck, see cache->stuck, and its
/// parity entries go back unwritten; the others are no longer marked. A stripe
/// marked again before the streets of a parity column, by a failed write of
/// its data or of its parity in a column before, has its parity entries of
/// that column and those after go back unwritten, as the model drops a parity
/// entry whose write back has not started (D40); the write back of the others
/// starts then, see cache_trace_parity_taken.
///
/// Expected execution context - the worker, may sleep.
/// @param first  The slot of the member in column 0 of the first stripe
/// @param chunks The chunks of data written back with the stripes, or NULL for a resync of them alone
/// @param n      Set to 0 if nothing of the batch was written back, as when the sync of crowded areas fails
/// @return 0, or the error of a sync
static int cache_write_back_op(struct cache *cache, u64 first, struct cache_entry *const *chunks, const u8 *masks,
                               unsigned int *n, unsigned int *abandoned)
{
    struct new_parity_pool *pool = cache_new_parity(cache);
    bool gone[CACHE_STRIPE_BATCH] = {};
    unsigned int dropped = 0;
    unsigned int stale = 0;
    unsigned int caught = 0;
    int r;

    spin_lock(&cache->lock);
    cache_take_parity(cache, first, *n);
    for (unsigned int s = 0; s < *n; s++)
    {
        cache->batch_new[s] = NULL;
        if (pool && !cache_stripe_marked(cache, first + s))
            cache->batch_new[s] = new_parity_find(pool, cache_stripe_index(cache, first + s));
    }
    spin_unlock(&cache->lock);

    r = cache_stripe_compute(cache, first, chunks, masks, *n);
    if (r)
    {
        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            for (unsigned int s = 0; s < *n; s++)
                cache_put_parity(cache, cache->parity[i * CACHE_STRIPE_BATCH + s]);
        }
        *n = 0;
        return r;
    }

    cache_trace_op(cache, first, chunks, *n);
    for (unsigned int s = 0; s < *n; s++)
        caught += cache->batch_new[s] && !cache->stale[s];
    cache_new_parity_drop(cache, first, *n);

    spin_lock(&cache->lock);
    for (unsigned int s = 0; s < *n; s++)
    {
        u64 index = cache_stripe_index(cache, first + s);

        if (!cache->stale[s])
        {
            cache_clear_resync(cache, first + s);
            continue;
        }
        // A stripe caught up is not marked, and its parity no longer has its deferred members
        if (!__test_and_set_bit(index, cache->resync))
            cache->nr_resync++;
        __set_bit(index, cache->stuck);
        stale++;
    }
    spin_unlock(&cache->lock);
    for (unsigned int s = 0; s < *n; s++)
    {
        if (!cache->stale[s])
            continue;
        for (unsigned int i = 0; i < cache->parity_columns; i++)
            cache_put_parity(cache, cache->parity[i * CACHE_STRIPE_BATCH + s]);
    }
    atomic64_add(*n - stale, &cache->stats->stripe_ops);
    atomic64_add(stale, &cache->stats->stale_stripes);
    atomic64_add(caught, &cache->stats->catch_ups);

    cache->in_op = true;
    r = chunks ? cache_write_back_chunks(cache, chunks, masks, *n, abandoned) : 0;

    for (unsigned int i = 0; i < cache->parity_columns; i++)
    {
        struct cache_entry **parity = cache->parity + i * CACHE_STRIPE_BATCH;
        unsigned int s = 0;

        // Under the lock, so that no failure marks a stripe in between: the parity of a stripe marked since it was
        // computed, by a failed write of its data or of its parity in a column before, goes back unwritten, as the
        // model drops a parity entry not started yet; that of the others starts here
        if (!r)
        {
            spin_lock(&cache->lock);
            for (unsigned int t = 0; t < *n; t++)
            {
                if (cache->stale[t] || gone[t])
                    continue;
                if (cache_stripe_marked(cache, first + t))
                    gone[t] = true;
                else
                    cache_trace_parity_taken(cache, parity[t]);
            }
            spin_unlock(&cache->lock);
        }
        for (unsigned int t = 0; t < *n; t++)
        {
            if (gone[t])
                cache_put_parity(cache, parity[t]);
        }

        while (s < *n)
        {
            unsigned int run = 0;

            if (cache->stale[s] || gone[s])
            {
                s++;
                continue;
            }
            while (s + run < *n && !cache->stale[s + run] && !gone[s + run])
                run++;
            if (!r)
                r = cache_write_back_chunks(cache, parity + s, cache->parity_masks, run, &dropped);
            else
            {
                for (unsigned int j = s; j < s + run; j++)
                    cache_abandon_entry(cache, parity[j]);
            }
            s += run;
        }
    }
    cache->in_op = false;

    return r;
}

/// @brief Lets go of the parity entries a batch of read-modify-write took, before any of its data is sent
static void cache_rmw_release(struct cache *cache, struct cache_entry *const *chunks, unsigned int n)
{
    spin_lock(&cache->lock);
    for (unsigned int s = 0; s < n; s++)
    {
        chunks[s]->rmw = false;
        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            struct cache_entry *parity = cache->parity[i * CACHE_STRIPE_BATCH + s];

            parity->writers--;
            cache_parity_settle(cache, parity);
        }
    }
    cache_event(cache);
    spin_unlock(&cache->lock);
    dcorr_events_wake(&cache->events);
}

/// @brief Writes back a batch of chunks of data by read-modify-write
/// @details
/// The old data of the chunks is read with one read and checked by its CRCs in
/// the sectors written back, zeros without a read for a chunk whose bit in the
/// bitmap of written chunks is clear (D37, point 3). The delta, the old data
/// plus the new in those sectors, times the coefficient of each parity, goes
/// into the pending page of the parity entry of its stripe, taken from the pool
/// if the stripe has none; the write counts itself among its writers, and the
/// entry adds the delta once the write has succeeded, see cache_parity_settle.
/// Then the data is written back in streets.
///
/// A chunk whose old data fails its read or its CRC marks its stripe for its
/// resync, and the batch is given back undone, to go by a stripe operation.
///
/// Expected execution context - the worker, may sleep.
/// @param n Set to 0 if nothing of the batch was written back
/// @return 0; -EAGAIN if a stripe was marked; or the error of a sync
static int cache_write_back_rmw(struct cache *cache, struct cache_entry *const *chunks, const u8 *masks,
                                unsigned int *n, unsigned int *abandoned)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    unsigned int own = layout_slot_column(layout, chunks[0]->slot);
    const unsigned int bytes = DCORR_CHUNK_SECTORS << SECTOR_SHIFT;
    bool bad[CACHE_STRIPE_BATCH];
    bool any = false;
    bool failed = false;
    int r = 0;

    spin_lock(&cache->lock);
    for (unsigned int s = 0; s < *n; s++)
    {
        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            struct cache_entry *entry = cache_parity_entry(cache, cache_parity_slot(cache, chunks[s]->slot, i));

            entry->writers++;
            cache->parity[i * CACHE_STRIPE_BATCH + s] = entry;
        }
        chunks[s]->rmw = true;
        any |= !chunks[s]->unwritten;
        cache_trace_kind(chunks[s], DCORR_TRACE_START_RMW, !chunks[s]->unwritten);
    }
    spin_unlock(&cache->lock);

    if (any)
    {
        r = cache_crowded_flush(cache);
        if (r)
        {
            cache_rmw_release(cache, chunks, *n);
            *n = 0;
            return r;
        }

        r = cache_read_column(cache, chunks[0]->slot, *n);
        if (r)
        {
            atomic64_inc(&cache->stats->read_errors);
            dcorr_error(dc->ti, layout_slot_group(&dc->sb.layout, chunks[0]->slot));
            DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the read of the old data of %u chunks written back at lower sector %llu failed, err=%d: their stripes are recomputed\n",
                                *n, (unsigned long long)layout_slot_start(layout, chunks[0]->slot), r);
        }
    }

    for (unsigned int s = 0; s < *n; s++)
    {
        bad[s] = !chunks[s]->unwritten &&
                 (r || !cache_member_valid(cache, chunks[s]->slot, page_address(cache->stripe_pages[s]), (u8)~masks[s],
                                          CACHE_MEMBER_MARKED));
        failed |= bad[s];
    }
    if (failed)
    {
        // The failed reads only: the other chunks of the batch go again, and emit their events then
        for (unsigned int s = 0; s < *n; s++)
        {
            if (!bad[s])
                continue;
            cache_trace(cache, DCORR_TRACE_START_RMW, chunks[s]->slot, 1, -1);
            cache_trace(cache, DCORR_TRACE_RMW_READ, chunks[s]->slot, -1, 0);
        }
        spin_lock(&cache->lock);
        for (unsigned int s = 0; s < *n; s++)
        {
            if (bad[s])
                cache_mark_resync(cache, chunks[s]->slot);
        }
        spin_unlock(&cache->lock);
        cache_rmw_release(cache, chunks, *n);
        *n = 0;
        return -EAGAIN;
    }

    for (unsigned int s = 0; s < *n; s++)
    {
        u8 *delta = page_address(cache->stripe_pages[s]);
        u8 *data = kmap_local_page(chunks[s]->page);

        for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
        {
            u8 *sector = delta + (i << SECTOR_SHIFT);

            if (!(masks[s] & BIT(i)) || chunks[s]->unwritten)
                memset(sector, 0, SECTOR_SIZE);
            if (masks[s] & BIT(i))
                gf_mul_add(sector, data + (i << SECTOR_SHIFT), 1, SECTOR_SIZE);
        }
        kunmap_local(data);

        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            u8 *pending = kmap_local_page(cache->parity[i * CACHE_STRIPE_BATCH + s]->pending);

            gf_mul_add(pending, delta, gf_coef(layout->parity_columns, i, own), bytes);
            kunmap_local(pending);
        }
    }

    spin_lock(&cache->lock);
    for (unsigned int s = 0; s < *n; s++)
    {
        for (unsigned int i = 0; i < cache->parity_columns; i++)
            cache->parity[i * CACHE_STRIPE_BATCH + s]->deltas = true;
    }
    spin_unlock(&cache->lock);
    atomic64_add(*n, &cache->stats->rmw_chunks);

    return cache_write_back_chunks(cache, chunks, masks, *n, abandoned);
}

/// @brief Gives back the entries of the parity of new data a deferred write back took for its batch, unused
static void cache_defer_release(struct new_parity_pool *pool, struct new_parity *const *entries, const bool *taken,
                                unsigned int n)
{
    for (unsigned int s = 0; s < n; s++)
    {
        if (taken[s])
            new_parity_free(pool, entries[s]);
    }
}

/// @brief Writes back a batch of chunks of data with the parity of their stripes deferred (D39, point 1)
/// @details
/// Each stripe takes an entry of the pool of the parity of new data if it has
/// none, as cache_stripe_kind promised. A chunk not yet deferred and written
/// back whole is not read. A member deferred already is read, and checked by
/// its CRCs in the sectors written back, so that its previous value can be
/// taken out of the parity of new data; a chunk not yet deferred and written
/// back in part is read and checked in the other sectors, as its parity covers
/// the whole chunk; a chunk whose bit in the bitmap of written chunks is clear
/// is whole, see cache_gather. The batch is read with one read, as by
/// read-modify-write. The change of each chunk, times the coefficient of each
/// parity, goes into the parity of new data of its stripe, and its column is
/// recorded there as deferred. Then the data is written back in streets; the
/// bits of the stripes stay set in the log of dirty stripes until they are
/// caught up, see cache_clear_log.
///
/// A chunk that fails its read or its CRC marks its stripe for its resync, so
/// that the stripe operation that recomputes it does without its parity of new
/// data, and the batch is given back undone, as by read-modify-write, with the
/// entries it took. A deferred write back that fails marks its stripe so too,
/// see cache_finish_entry (D39, point 7).
///
/// Expected execution context - the worker, may sleep.
/// @param n Set to 0 if nothing of the batch was written back
/// @return 0; -EAGAIN if a stripe was marked; or the error of a sync
static int cache_write_back_defer(struct cache *cache, struct cache_entry *const *chunks, const u8 *masks,
                                  unsigned int *n, unsigned int *abandoned)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    struct new_parity_pool *pool = cache_new_parity(cache);
    struct new_parity **entries = cache->batch_new;
    unsigned int own = layout_slot_column(layout, chunks[0]->slot);
    const unsigned int bytes = DCORR_CHUNK_SECTORS << SECTOR_SHIFT;
    bool deferred[CACHE_STRIPE_BATCH];
    bool read[CACHE_STRIPE_BATCH];
    bool taken[CACHE_STRIPE_BATCH];
    bool bad[CACHE_STRIPE_BATCH];
    int mismatches[CACHE_STRIPE_BATCH];
    unsigned int reads = 0;
    bool failed = false;
    int rr = 0;
    int r;

    for (unsigned int s = 0; s < *n; s++)
    {
        u64 stripe = cache_stripe_index(cache, chunks[s]->slot);

        entries[s] = new_parity_find(pool, stripe);
        taken[s] = !entries[s];
        if (taken[s])
            entries[s] = new_parity_take(pool, stripe, layout_member_slot(layout, chunks[s]->slot, 0));
        deferred[s] = entries[s]->columns & BIT_ULL(own);
        read[s] = !chunks[s]->unwritten && (deferred[s] || masks[s] != 0xff);
        reads += read[s];
        // The read of the rest of a chunk not deferred yet is not a step of the model, only that of a deferred one
        cache_trace_kind(chunks[s], DCORR_TRACE_START_DEFER, deferred[s]);
    }

    if (reads)
    {
        r = cache_crowded_flush(cache);
        if (r)
        {
            cache_defer_release(pool, entries, taken, *n);
            *n = 0;
            return r;
        }

        rr = cache_read_column(cache, chunks[0]->slot, *n);
        if (rr)
        {
            atomic64_inc(&cache->stats->read_errors);
            DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the read of %u chunks written back with deferred parity at lower sector %llu failed, err=%d: their stripes are recomputed\n",
                                *n, (unsigned long long)layout_slot_start(layout, chunks[0]->slot), rr);
        }
    }

    for (unsigned int s = 0; s < *n; s++)
    {
        mismatches[s] = read[s] && !rr ? cache_member_mismatches(cache, chunks[s]->slot,
                                                                 page_address(cache->stripe_pages[s]),
                                                                 deferred[s] ? (u8)~masks[s] : masks[s])
                                       : 0;
        bad[s] = read[s] && (rr || mismatches[s]);
        failed |= bad[s];
    }
    if (failed)
    {
        // The failed reads go into the trace before the guard their errors put the group under, as the model
        // deferred these members before it: a deferral under guard is a step it does not take (D40)
        for (unsigned int s = 0; s < *n; s++)
        {
            if (!bad[s])
                continue;
            if (!deferred[s])
                cache_trace_stripe(cache, DCORR_TRACE_OUTSIDE, chunks[s]->slot);
            else
            {
                cache_trace(cache, DCORR_TRACE_START_DEFER, chunks[s]->slot, 1, -1);
                cache_trace(cache, DCORR_TRACE_DEFER_READ, chunks[s]->slot, -1, 0);
            }
            if (mismatches[s] > 0)
                cache_member_report(cache, chunks[s]->slot, mismatches[s], CACHE_MEMBER_MARKED);
        }
        if (rr)
            dcorr_error(dc->ti, layout_slot_group(&dc->sb.layout, chunks[0]->slot));
        spin_lock(&cache->lock);
        for (unsigned int s = 0; s < *n; s++)
        {
            if (bad[s])
                cache_mark_resync(cache, chunks[s]->slot);
        }
        spin_unlock(&cache->lock);
        cache_defer_release(pool, entries, taken, *n);
        *n = 0;
        return -EAGAIN;
    }

    for (unsigned int s = 0; s < *n; s++)
    {
        u8 *change = page_address(cache->stripe_pages[s]);
        u8 *data = kmap_local_page(chunks[s]->page);

        for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
        {
            u8 *sector = change + (i << SECTOR_SHIFT);
            bool in = masks[s] & BIT(i);

            // Not read: written back whole, and not deferred yet
            if (!read[s] || (in && !deferred[s]))
                memcpy(sector, data + (i << SECTOR_SHIFT), SECTOR_SIZE);
            else if (in)
                gf_mul_add(sector, data + (i << SECTOR_SHIFT), 1, SECTOR_SIZE);
            else if (deferred[s])
                memset(sector, 0, SECTOR_SIZE);
            // else the old data of a chunk written back in part, as read
        }
        kunmap_local(data);

        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            u8 *parity = kmap_local_page(entries[s]->pages[i]);

            gf_mul_add(parity, change, gf_coef(layout->parity_columns, i, own), bytes);
            kunmap_local(parity);
        }
        entries[s]->columns |= BIT_ULL(own);
    }
    atomic64_add(*n, &cache->stats->deferred_chunks);
    atomic64_add(reads, &cache->stats->defer_reads);

    return cache_write_back_chunks(cache, chunks, masks, *n, abandoned);
}

/// @brief Writes back a batch of chunks of data of stuck stripes, without their parity (D37, point 7)
static int cache_write_back_plain(struct cache *cache, struct cache_entry *const *chunks, const u8 *masks,
                                  unsigned int n, unsigned int *abandoned)
{
    for (unsigned int s = 0; s < n; s++)
        cache_trace_kind(chunks[s], DCORR_TRACE_START_PLAIN, false);

    return cache_write_back_chunks(cache, chunks, masks, n, abandoned);
}

/// @brief Writes back gathered chunks of data, with the parity of their stripes
/// @details
/// The chunks, neighbours in one data column, go in batches of at most
/// CACHE_STRIPE_BATCH stripes, see cache_batch_ready: by read-modify-write,
/// see cache_write_back_rmw; with their parity deferred, see
/// cache_write_back_defer; by a stripe operation for stripes marked for their
/// resync or caught up, see cache_write_back_op; or without parity for stripes
/// stuck. A batch given back by read-modify-write or by a deferred write back
/// goes again, its stripes found bad now by a stripe operation. Once a sync
/// fails, the chunks left are given up, as in cache_write_back_chunks.
///
/// Expected execution context - the worker, may sleep.
/// @param nr        Number of chunks gathered in cache->gather, see cache_gather
/// @param abandoned Increased by the chunks of data given up after a failed sync
/// @return 0, or the error of a sync
int cache_write_back_stripes(struct cache *cache, unsigned int nr, unsigned int *abandoned)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct cache_entry *const *chunks = cache->gather;
    const u8 *masks = cache->gather_masks;
    unsigned int done = 0;
    int r = 0;

    while (done < nr && !r)
    {
        unsigned int n = min_t(unsigned int, nr - done, CACHE_STRIPE_BATCH);
        enum cache_batch_kind kind;
        unsigned int full;

        spin_lock(&cache->lock);
        r = cache_batch_ready(cache, chunks + done, nr - done, &n, &kind, &full);
        spin_unlock(&cache->lock);
        if (r)
            break;

        atomic64_add(full, &cache->stats->new_parity_full);
        if (kind == CACHE_BATCH_DEFER)
            r = cache_write_back_defer(cache, chunks + done, masks + done, &n, abandoned);
        else if (kind == CACHE_BATCH_OP)
            r = cache_write_back_op(cache, layout_member_slot(layout, chunks[done]->slot, 0), chunks + done,
                                    masks + done, &n, abandoned);
        else if (kind == CACHE_BATCH_PLAIN)
            r = cache_write_back_plain(cache, chunks + done, masks + done, n, abandoned);
        else
            r = cache_write_back_rmw(cache, chunks + done, masks + done, &n, abandoned);
        if (r == -EAGAIN)
            r = 0;
        done += n;
    }

    for (unsigned int i = done; i < nr; i++)
    {
        cache_abandon_entry(cache, chunks[i]);
        (*abandoned)++;
    }

    return r;
}

/// @brief Writes back gathered parity entries, neighbours in one parity column
/// @details
/// In batches of at most CACHE_STRIPE_BATCH, cut as those of data are. An entry
/// holding a delta is written by read-modify-write: its old parity is read,
/// the batch with one read, and checked by its CRCs, zeros without a read if
/// its bit in the bitmap of written chunks is clear, and the delta is added to
/// it (D37, point 4). A whole parity is written as it is. An entry whose old
/// parity fails its read or its CRC ends as a failed write back, which marks
/// its stripe for its resync, see cache_finish_parity. The deltas that come
/// meanwhile wait in their pending pages. Once a sync fails, the entries left
/// are given up, their stripes marked.
///
/// Expected execution context - the worker, may sleep.
/// @param nr Number of entries gathered in cache->parity_gather
/// @return 0, or the error of a sync
static int cache_write_back_parity(struct cache *cache, unsigned int nr)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    struct cache_entry *const *entries = cache->parity_gather;
    const unsigned int bytes = DCORR_CHUNK_SECTORS << SECTOR_SHIFT;
    unsigned int dropped = 0;
    unsigned int done;
    unsigned int n;
    int r = 0;

    for (done = 0; done < nr && !r; done += n)
    {
        struct cache_entry *const *batch = entries + done;
        bool read[CACHE_STRIPE_BATCH];
        bool bad[CACHE_STRIPE_BATCH];
        unsigned int rmw = 0;
        bool any = false;
        int rr = 0;

        n = min_t(unsigned int, nr - done, CACHE_STRIPE_BATCH);
        if (done + n < nr)
        {
            unsigned int past = layout_slot_index(layout, entries[done + n]->slot) % DCORR_CHUNKS_PER_METADATA_BLOCK;

            if (past < n)
                n -= past;
        }

        for (unsigned int s = 0; s < n; s++)
        {
            read[s] = !batch[s]->whole && !batch[s]->unwritten;
            bad[s] = false;
            any |= read[s];
            rmw += !batch[s]->whole;
        }

        if (any)
        {
            r = cache_crowded_flush(cache);
            if (r)
            {
                n = 0;
                break;
            }
            rr = cache_read_column(cache, batch[0]->slot, n);
            if (rr)
            {
                atomic64_inc(&cache->stats->read_errors);
                dcorr_error(dc->ti, layout_slot_group(&dc->sb.layout, batch[0]->slot));
                DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the read of the old parity of %u stripes at lower sector %llu failed, err=%d: they are recomputed\n",
                                    n, (unsigned long long)layout_slot_start(layout, batch[0]->slot), rr);
            }
        }

        for (unsigned int s = 0; s < n; s++)
        {
            u8 *old = page_address(cache->stripe_pages[s]);
            u8 *page;

            if (!read[s])
                continue;
            if (rr || !cache_member_valid(cache, batch[s]->slot, old, 0, CACHE_MEMBER_MARKED))
            {
                bad[s] = true;
                continue;
            }
            page = kmap_local_page(batch[s]->page);
            gf_mul_add(page, old, 1, bytes);
            kunmap_local(page);
        }
        atomic64_add(rmw, &cache->stats->rmw_parity);

        spin_lock(&cache->lock);
        for (unsigned int s = 0; s < n; s++)
        {
            if (!bad[s])
                continue;
            // Its read not emitted yet, its end emits the read that failed, see cache_trace_end
            batch[s]->jobs = 0;
            batch[s]->status = BLK_STS_IOERR;
            cache_finish_entry(cache, batch[s]);
        }
        cache_event(cache);
        spin_unlock(&cache->lock);
        dcorr_events_wake(&cache->events);

        for (unsigned int s = 0; s < n;)
        {
            unsigned int run = 0;

            if (bad[s])
            {
                s++;
                continue;
            }
            while (s + run < n && !bad[s + run])
                run++;
            if (!r)
                r = cache_write_back_chunks(cache, batch + s, cache->parity_masks, run, &dropped);
            else
            {
                for (unsigned int j = s; j < s + run; j++)
                    cache_abandon_entry(cache, batch[j]);
            }
            s += run;
        }
    }

    for (unsigned int i = done; i < nr; i++)
        cache_abandon_entry(cache, entries[i]);

    return r;
}

/// @brief Whether the data members of the stripe of a slot all have their bit clear; the lock must be held
static bool cache_stripe_empty(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;

    for (unsigned int column = 0; column < layout->columns - layout->parity_columns; column++)
    {
        if (written_test(cache->dc->written, layout_member_slot(layout, slot, column)))
            return false;
    }

    return true;
}

/// @brief Whether the parity on the device of the stripe of a slot no longer encodes the data of its members
/// discarded, or it has no data left; the lock must be held
/// @details
/// For the sync, with no job in flight, once the lower device has flushed
/// (D44, point 3): a stripe not marked for its resync, with no parity entry in
/// the cache and no parity of new data, had its parity recomputed and written
/// before that flush, as a discard marks its stripe. Computed is not enough:
/// a crash before the write leaves the old parity. The model does not ask
/// for the last.
static bool cache_stripe_settled(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    struct new_parity_pool *pool = cache_new_parity(cache);
    u64 index = cache_stripe_index(cache, slot);

    if (cache_stripe_empty(cache, slot))
        return true;
    if (test_bit(index, cache->resync))
        return false;
    for (unsigned int i = 0; i < cache->parity_columns; i++)
    {
        if (cache_find(cache, cache_parity_slot(cache, slot, i)))
            return false;
    }

    return !pool || !new_parity_find(pool, index);
}

/// @brief Whether the entry of a data chunk a discard cleared gets the tombstone at the sync, see metadata_tomb_fn
/// @details
/// It does while the parity of its stripe on the device may still encode
/// its data, see cache_stripe_settled; the stripe is then remembered in
/// cache->tombs. A parity slot gets zeros: its stripe has no data left.
bool cache_tomb(void *ctx, u64 slot)
{
    struct cache *cache = ctx;
    bool tomb;

    if (layout_slot_parity(&cache->dc->sb.layout, slot))
        return false;

    spin_lock(&cache->lock);
    tomb = !cache_stripe_settled(cache, slot);
    if (tomb)
        __set_bit(cache_stripe_index(cache, slot), cache->tombs);
    spin_unlock(&cache->lock);

    return tomb;
}

/// @brief Replaces by zeros the tombstones of the stripes that may hold one and are settled now (D44, point 4)
/// @details
/// Called by the sync after metadata_write_trails, see cache_stripe_settled:
/// the data below of a member discarded rebuilds nothing any more, whether
/// the stripe was recomputed by a stripe operation, a catch-up or with no data
/// left. The stripes of cache->tombs go by the band region of their members,
/// and in each data column the members whose bit is clear are handed to
/// metadata_zero_tombs, which marks those with a tombstone; their areas are
/// written at once, one by one, as the data columns may be more than the
/// areas, see metadata_write_tombs, but an area pinned by a write back
/// already, which the next sync writes. A tombstone that fails to be
/// replaced stays: at worst a later rebuild in its stripe fails. The stripes
/// not settled keep their bit.
///
/// Expected execution context - the sync, with no job in flight; may sleep.
/// @return Number of metadata blocks sent to the lower device, those that failed to write among them
unsigned int cache_zero_tombs(struct cache *cache)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct metadata_cache *metadata = cache->dc->metadata;
    unsigned int data_columns = layout->columns - layout->parity_columns;
    u64 column_slots = layout->column_regions * layout->region_chunks;
    u64 stripes = cache_stripes(cache);
    DECLARE_BITMAP(chunks, DCORR_MAX_REGION_CHUNKS);
    DECLARE_BITMAP(members, DCORR_MAX_REGION_CHUNKS);
    unsigned int sent = 0;
    u64 index = 0;

    while ((index = find_next_bit(cache->tombs, stripes, index)) < stripes)
    {
        u64 start = index - index % layout->region_chunks;
        u64 end = min(start + layout->region_chunks, stripes);
        u64 first = start / column_slots * layout_group_slots(layout) + start % column_slots;
        unsigned int chunk;

        bitmap_zero(chunks, DCORR_MAX_REGION_CHUNKS);
        spin_lock(&cache->lock);
        for (u64 s = index; s < end; s = find_next_bit(cache->tombs, end, s + 1))
        {
            if (!cache_stripe_settled(cache, first + (s - start)))
                continue;
            __clear_bit(s, cache->tombs);
            __set_bit(s - start, chunks);
        }
        spin_unlock(&cache->lock);
        index = end;
        if (bitmap_empty(chunks, DCORR_MAX_REGION_CHUNKS))
            continue;

        for (unsigned int column = 0; column < data_columns; column++)
        {
            u64 base = layout_member_slot(layout, first, column);
            struct metadata_area *area;
            bool marked;
            bool alone;

            bitmap_zero(members, DCORR_MAX_REGION_CHUNKS);
            spin_lock(&cache->lock);
            for_each_set_bit(chunk, chunks, DCORR_MAX_REGION_CHUNKS)
            {
                if (!written_test(cache->dc->written, base + chunk))
                    __set_bit(chunk, members);
            }
            spin_unlock(&cache->lock);
            if (bitmap_empty(members, DCORR_MAX_REGION_CHUNKS))
                continue;

            area = metadata_get(metadata, base);
            marked = metadata_zero_tombs(metadata, area, members, &alone);
            // An area pinned by a write back already is written by the next sync, which its marks wait for (D52)
            if (marked && alone)
                sent += metadata_write_tombs(metadata, area, cache_tomb, cache);
            metadata_put(metadata, area);
        }
    }

    return sent;
}

/// @brief The first stripe from index on that is marked for its resync and not stuck; the lock must be held
static u64 cache_next_resync(struct cache *cache, u64 index, u64 stripes) __must_hold(&cache->lock)
{
    index = find_next_bit(cache->resync, stripes, index);
    while (index < stripes && test_bit(index, cache->stuck))
        index = find_next_bit(cache->resync, stripes, index + 1);

    return index;
}

/// @brief Recomputes the stripes marked for their resync, but those stuck: the resync of a flush or a suspend
/// @details
/// The marked stripes go in order, in batches of at most CACHE_STRIPE_BATCH
/// neighbours of one region and one metadata block, all of one kind. A stripe
/// whose data members all have their bit clear in the bitmap of written chunks
/// has zeros for its parity, as after a discard of all of them: its parity
/// slots get their bits cleared as by a discard, see cache_clear_parity, which
/// writes nothing but metadata, once no write back is in flight, and its
/// parity of new data, if a discard left one, is given back. The others go
/// by a stripe operation with no chunk of the cache, which reads their data
/// members and writes their parity only, see cache_write_back_op; one found
/// stuck stays marked. Each batch waits until nothing is in flight on its
/// stripes, see cache_stripes_ready, and its kind is found again after a wait.
/// A stripe marked meanwhile behind the batches, as a write back of its parity
/// failed, waits for the next flush.
///
/// Expected execution context - the worker, may sleep.
/// @return 0, or the error of a sync
int cache_resync_marked(struct cache *cache)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    u64 column_slots = layout->column_regions * layout->region_chunks;
    u64 stripes = cache_stripes(cache);
    u64 index = 0;
    int r = 0;

    while (!r)
    {
        unsigned int dropped = 0;
        unsigned int max;
        unsigned int fits;
        unsigned int n;
        unsigned int at;
        bool empty;
        u64 first;

        spin_lock(&cache->lock);
        index = cache->nr_resync ? cache_next_resync(cache, index, stripes) : stripes;
        if (index >= stripes)
        {
            spin_unlock(&cache->lock);
            break;
        }
        first = index / column_slots * layout_group_slots(layout) + index % column_slots;
        at = layout_slot_index(layout, first);
        max = min3((unsigned int)CACHE_STRIPE_BATCH, layout->region_chunks - at,
                   DCORR_CHUNKS_PER_METADATA_BLOCK - at % DCORR_CHUNKS_PER_METADATA_BLOCK);
        do
        {
            empty = cache_stripe_empty(cache, first);
            for (n = 1; n < max; n++)
            {
                if (!test_bit(index + n, cache->resync) || test_bit(index + n, cache->stuck) ||
                    cache_stripe_empty(cache, first + n) != empty)
                    break;
            }
            r = cache_stripes_ready(cache, first, n, false, !empty, &fits);
        } while (r == 1);
        spin_unlock(&cache->lock);
        if (r)
            break;

        if (!empty)
        {
            n = fits;
            r = cache_write_back_op(cache, first, NULL, NULL, &n, &dropped);
            index += max_t(unsigned int, n, 1);
            continue;
        }

        // The clear changes the metadata in RAM, which no job may be writing meanwhile, as for a discard
        cache_wait_until(cache, !cache_peek_writing(cache));
        for (unsigned int i = 0; i < cache->parity_columns && !r; i++)
            cache_clear_parity(cache, cache_parity_slot(cache, first, i), n, &r);
        if (r)
            break;
        spin_lock(&cache->lock);
        for (unsigned int s = 0; s < n; s++)
        {
            cache_clear_resync(cache, first + s);
            cache_trace_stripe(cache, DCORR_TRACE_RESYNC_EMPTY, first + s);
        }
        spin_unlock(&cache->lock);
        cache_new_parity_drop(cache, first, n);
        index += n;
    }

    return r;
}

/// @brief Whether the catch-up goes on; the lock must be held
static bool cache_catch_up_due(struct cache *cache, struct new_parity_pool *pool, enum cache_catch_up_mode mode)
    __must_hold(&cache->lock)
{
    if (mode == CACHE_CATCH_UP_ALL || new_parity_crowded(pool))
        return true;

    return mode == CACHE_CATCH_UP_IDLE && list_empty(&cache->dirty) && list_empty(&cache->parity_dirty) &&
           bio_list_empty(&cache->flushes) && bio_list_empty(&cache->discards) && list_empty(&cache->rebuilds);
}

/// @brief Catches up the stripe of an entry of the pool of the parity of new data and its neighbours after it
/// @details
/// The neighbours in its region and its metadata block that have an entry
/// too. A stripe operation over them, with no chunk of the cache, reads their
/// members not deferred and takes the deferred ones from their parity of new
/// data, then gives the entries back, see cache_write_back_op; a marked stripe
/// among them is recomputed without its entry. It waits until nothing is in
/// flight on its stripes, see cache_stripes_ready.
///
/// Expected execution context - the worker, may sleep.
/// @param n Set to the stripes caught up, 0 if none
/// @return 0; 1 if the catch-up is not due, see cache_catch_up_due, with nothing done; or the error of a sync
static int cache_catch_up_from(struct cache *cache, struct new_parity *entry, enum cache_catch_up_mode mode,
                               unsigned int *n)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct new_parity_pool *pool = cache_new_parity(cache);
    u64 first = entry->first;
    unsigned int at = layout_slot_index(layout, first);
    unsigned int max = min3((unsigned int)CACHE_STRIPE_BATCH, layout->region_chunks - at,
                            DCORR_CHUNKS_PER_METADATA_BLOCK - at % DCORR_CHUNKS_PER_METADATA_BLOCK);
    unsigned int dropped = 0;
    unsigned int fits;
    int r;

    for (*n = 1; *n < max && new_parity_find(pool, entry->stripe + *n); (*n)++)
        ;

    spin_lock(&cache->lock);
    if (!cache_catch_up_due(cache, pool, mode))
    {
        spin_unlock(&cache->lock);
        *n = 0;
        return 1;
    }
    do
        r = cache_stripes_ready(cache, first, *n, false, true, &fits);
    while (r == 1);
    spin_unlock(&cache->lock);
    if (r)
    {
        *n = 0;
        return r;
    }

    *n = fits;
    return cache_write_back_op(cache, first, NULL, NULL, n, &dropped);
}

/// @brief Catches up the stripes with deferred members, the oldest first (D39, point 6)
/// @details
/// A batch is the stripe of the oldest entry of the pool of the parity of new
/// data and its neighbours after it, see cache_catch_up_from.
///
/// With CACHE_CATCH_UP_CROWDED it goes on while half of the pool or more is in
/// use; with CACHE_CATCH_UP_IDLE also while nothing else waits for the worker:
/// no dirty entry of data or of parity, no flush, no discard and no read to
/// rebuild, which the next pass serves first, see cache_rebuild_reads; with
/// CACHE_CATCH_UP_ALL until the pool is empty. A flush does not wait for it.
///
/// Expected execution context - the worker, may sleep.
/// @return 0, or the error of a sync
int cache_catch_up(struct cache *cache, enum cache_catch_up_mode mode)
{
    struct new_parity_pool *pool = cache_new_parity(cache);
    unsigned int n;
    int r = 0;

    while (!r && pool && pool->nr_used)
        r = cache_catch_up_from(cache, new_parity_oldest(pool), mode, &n);

    return r == 1 ? 0 : r;
}

/// @brief Whether the stripe of an entry may not keep its deferred members: more than D, or its group under guard
static bool cache_catch_up_now(struct cache *cache, const struct new_parity *entry)
{
    return hweight64(entry->columns) > READ_ONCE(cache->dc->defer_parity) || cache_guarded(cache, entry->first);
}

/// @brief Catches up at once the stripes that may not keep their deferred members (D39, points 3 and 5)
/// @details
/// Those with more deferred members than D, once D is lowered, and those of a
/// group gone under guard, see dcorr_ctx.catch_up_first: the worker runs it
/// before it writes back anything else, whatever the age of the stripes. Goes
/// through the entries in the order of their stripes, each batch as in
/// cache_catch_up_from, its neighbours with it.
///
/// Expected execution context - the worker, may sleep.
/// @return 0, or the error of a sync
int cache_catch_up_first(struct cache *cache)
{
    struct new_parity_pool *pool = cache_new_parity(cache);
    u64 stripe = 0;
    int r = 0;

    while (!r && pool)
    {
        struct new_parity *entry = new_parity_next(pool, stripe);
        unsigned int n;

        while (entry && !cache_catch_up_now(cache, entry))
            entry = rb_entry_safe(rb_next(&entry->node), struct new_parity, node);
        if (!entry)
            break;

        stripe = entry->stripe + 1;
        r = cache_catch_up_from(cache, entry, CACHE_CATCH_UP_ALL, &n);
        if (n)
            stripe += n - 1;
    }

    return r;
}

/// @brief Forgets the stripes the log marked for a table shut, whose next resume reads the log again
/// @details
/// The table has recomputed none of them, and marked no other, see cache_open
/// and bitmap_blocks_forget.
///
/// Expected execution context - postsuspend, once the worker is cancelled.
void cache_forget_logged(struct cache *cache)
{
    u64 stripes = cache_stripes(cache);

    bitmap_zero(cache->tombs, stripes);
    spin_lock(&cache->lock);
    bitmap_zero(cache->resync, stripes);
    bitmap_zero(cache->stuck, stripes);
    cache->nr_resync = 0;
    cache->resync_due = false;
    spin_unlock(&cache->lock);
}

/// @brief Marks the stripes whose bit is set in the log of dirty stripes for their resync (D37, point 9)
/// @details
/// On the first resume of every table, once the log is read, see
/// dcorr_preresume: the device cannot tell a crash from a table replaced, and
/// after a clean suspend only the stripes stuck or whose clear failed to write
/// keep their bit, which are to be recomputed too. Their parity may not match
/// their data, so they are recomputed before any write back gives a delta to
/// it: the worker runs the resync at once, without waiting for a flush, see
/// cache->resync_due. A table read only marks them too, so that a rebuild
/// there takes the rule of a stripe marked (D42, point 4), but runs no resync,
/// as it writes nothing (D53).
///
/// Expected execution context - preresume, before the worker first runs.
void cache_resync_logged(struct cache *cache)
{
    struct stripe_log *log = cache->dc->log;
    u64 stripes = cache_stripes(cache);
    u64 marked = 0;

    if (!stripe_log_loaded(log))
        return;

    spin_lock(&cache->lock);
    for (u64 index = stripe_log_next(log, 0); index < stripes; index = stripe_log_next(log, index + 1))
    {
        if (!stripe_log_exists(log, index))
            continue;
        // A sync before the crash may have left a tombstone in its members discarded (D44)
        __set_bit(index, cache->tombs);
        if (__test_and_set_bit(index, cache->resync))
            continue;
        cache->nr_resync++;
        marked++;
        if (trace_dcorr_stripe_enabled())
            trace_dcorr_stripe(cache->dc->trace_id, DCORR_TRACE_LOADED, index, -1, -1, -1, 0);
    }
    cache->resync_due = marked != 0 && !cache->read_only;
    spin_unlock(&cache->lock);

    if (marked)
        DCORR_DEV_INFO(cache->dc->ti, "%llu stripes are dirty in the log, their parity is recomputed\n",
                       (unsigned long long)marked);
}

/// @brief Clears in the log of dirty stripes the bits of the stripes that wait for nothing (D37, point 8)
/// @details
/// Called by the sync once the data and the parity written back are durable,
/// and so the bits of the bitmap of written chunks, with no job in flight. A
/// stripe waits for something while it is marked for its resync, stuck, has
/// an entry in the cache, of data or of parity, dirty, under write back or
/// failed, or has deferred members, an entry of the parity of new data, which
/// its parity on the device does not cover yet (D39, point 6): so does a
/// stripe operation, which holds the parity entries of its stripes. Clearing
/// the bit of a stripe about to be written back would only cost a write of the
/// log to set it again. The blocks changed are written by the sync, see
/// stripe_log_write_first. Only the worker, or postsuspend once it is
/// cancelled, runs the sync, so the pool does not change meanwhile.
///
/// Expected execution context - the sync, may sleep.
void cache_clear_log(struct cache *cache)
{
    struct stripe_log *log = cache->dc->log;
    struct new_parity_pool *pool = cache_new_parity(cache);
    u64 stripes = cache_stripes(cache);
    struct cache_entry *entry;
    struct new_parity *deferred;
    struct rb_node *node;

    if (!log->nr_set)
        return;
    stripe_log_wait(log);

    spin_lock(&cache->lock);
    for (node = rb_first(&cache->tree); node; node = rb_next(node))
    {
        entry = rb_entry(node, struct cache_entry, node);
        __set_bit(cache_stripe_index(cache, entry->slot), cache->busy);
    }
    if (pool)
    {
        list_for_each_entry(deferred, &pool->used, list)
            __set_bit(deferred->stripe, cache->busy);
    }
    for (u64 index = stripe_log_next(log, 0); index < stripes; index = stripe_log_next(log, index + 1))
    {
        if (!test_bit(index, cache->busy) && !test_bit(index, cache->resync) && !test_bit(index, cache->stuck))
            stripe_log_clear(log, index);
    }
    for (node = rb_first(&cache->tree); node; node = rb_next(node))
    {
        entry = rb_entry(node, struct cache_entry, node);
        __clear_bit(cache_stripe_index(cache, entry->slot), cache->busy);
    }
    if (pool)
    {
        list_for_each_entry(deferred, &pool->used, list)
            __clear_bit(deferred->stripe, cache->busy);
    }
    spin_unlock(&cache->lock);
}
