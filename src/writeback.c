#include <linux/blkdev.h>
#include <linux/bvec.h>
#include <linux/highmem.h>
#include <linux/slab.h>

#include "dm-dcorr.h"
#include "cache_internal.h"
#include "metadata.h"
#include "written.h"
#include "events.h"
#include "data_crc.h"
#include "log.h"
#include "waits.h"
#include "gf.h"

/// @brief Lower writes of one street
/// @details
/// A street is a run of dirty sectors of neighbouring chunks of one region,
/// see cache_next_street. The job writes the range of leading metadata blocks
/// of its chunks with FUA, from the metadata area of the region in RAM, which
/// it holds until it ends, and once that is durable the data, from the pages
/// of the entries. So after a crash the trailing copy still has the CRCs of the
/// old data, and the leading one those of the new. Both bios are embedded in
/// the job, and the jobs come from a table allocated in cache_create, so
/// nothing is allocated.
struct cache_job
{
    /// @brief Bio over the street in the pages of the entries
    struct bio bio;

    /// @brief The segments of bio, one per chunk
    struct bio_vec bvecs[CACHE_STREET_CHUNKS];

    /// @brief Bio that writes the leading metadata blocks of the chunks from the area, with FUA
    struct bio meta_bio;

    /// @brief The segments of meta_bio
    struct bio_vec meta_bvecs[CACHE_STREET_META_PAGES];

    /// @brief Sends meta_bio, and bio once meta_bio has completed, see cache_job_submit
    struct work_struct submit_work;

    /// @brief Ends the job once its bios have completed, see cache_job_end
    struct work_struct end_work;

    /// @brief Cache of the entries
    struct cache *cache;

    /// @brief Metadata area of the region of the street, held by the job
    struct metadata_area *area;

    /// @brief Node in the list of free jobs, or in the queued list of the job in flight it waits for
    struct list_head list;

    /// @brief Node in the tree of jobs in flight of the cache, while in flight
    struct rb_node node;

    /// @brief Number of the first metadata block of the street, see layout_metadata_block_id
    sector_t block;

    /// @brief Number of the last metadata block of the street
    sector_t last;

    /// @brief While in flight, jobs whose metadata blocks overlap its own, waiting for it, see cache_place_job
    struct list_head queued;

    /// @brief The entries of the chunks of the street, in order
    struct cache_entry *entries[CACHE_STREET_CHUNKS];

    /// @brief The sectors of the street in each chunk
    u8 masks[CACHE_STREET_CHUNKS];

    /// @brief Number of chunks of the street
    unsigned int nr_chunks;

    /// @brief Number of sectors of the street
    unsigned int nr_sectors;

    /// @brief meta_bio has completed, so cache_job_submit sends the data
    bool meta_written;

    /// @brief Sent and not yet ended, queued or not; under the lock, see cache_stripes_busy
    bool active;

    /// @brief A job of a stripe operation, of its data or of its parity, see cache_stripes_busy
    bool op;

    /// @brief The stripes of the street, by the slot of their member in column 0, see layout_member_slot
    u64 stripe_first;
    u64 stripe_last;

    /// @brief Status of the job: a metadata block failed to read in both copies, or a bio failed
    blk_status_t status;
};

static bool cache_job_less(struct rb_node *a, const struct rb_node *b)
{
    return rb_entry(a, struct cache_job, node)->block < rb_entry(b, struct cache_job, node)->block;
}

/// @brief Finds a job in flight whose metadata blocks overlap [first, last]; the lock must be held
/// @details
/// The jobs in flight cover ranges that do not overlap, so ordered by their
/// first block they are ordered by their last too: only the last one that
/// starts at or before last can overlap.
static struct cache_job *cache_find_overlap(struct cache *cache, sector_t first, sector_t last) __must_hold(&cache->lock)
{
    struct rb_node *node = cache->blocks.rb_node;
    struct cache_job *found = NULL;

    while (node)
    {
        struct cache_job *job = rb_entry(node, struct cache_job, node);

        if (job->block <= last)
        {
            found = job;
            node = node->rb_right;
            continue;
        }
        node = node->rb_left;
    }

    return found && found->last >= first ? found : NULL;
}

/// @brief Puts a job into the tree of jobs in flight, or queues it on the one it overlaps; the lock must be held
/// @details
/// The jobs whose metadata blocks overlap go one after another: a job puts
/// its CRCs into the area in RAM and writes the blocks from there, so a
/// second job at once would change the memory under the write of the first,
/// and the device below could get the CRCs of data not yet written. Their order
/// does not matter, as each puts only its own CRCs. A queued job is placed
/// again when the job it waits for ends, see cache_job_end.
/// @return Whether the job may start
static bool cache_place_job(struct cache *cache, struct cache_job *job) __must_hold(&cache->lock)
{
    struct cache_job *head = cache_find_overlap(cache, job->block, job->last);

    if (head)
    {
        list_add_tail(&job->list, &head->queued);
        return false;
    }

    rb_add(&job->node, &cache->blocks, cache_job_less);
    return true;
}

/// @brief Ends the write back of a parity entry once its last job is done; the lock must be held
/// @details
/// A written one sets the bit of its slot in the bitmap of written chunks. A
/// failed one is not tried again: a delta is never retried, and its stripe is
/// marked for its resync (D37, point 6). Either way it holds nothing to write
/// back any more, and settles: it takes the deltas of the writes of data that
/// came meanwhile, or goes back to the pool, see cache_parity_settle.
static void cache_finish_parity(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    cache->nr_parity_writing--;

    if (!entry->status)
        written_set(cache->dc->written, entry->slot);
    else
    {
        atomic64_inc(&cache->stats->stale_stripes);
        cache_mark_resync(cache, entry->slot);
    }

    memzero_page(entry->page, 0, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
    entry->whole = false;
    entry->state = CACHE_CLEAN;
    if (cache_parity_settle(cache, entry))
        cache->parity_dirtied = true;
}

/// @brief Ends the write back of an entry once its last job is done; the lock must be held
/// @details
/// A written entry is freed, and the bit of its chunk set in the bitmap of
/// written chunks, before a read can miss the entry and go below. A failed one
/// of data keeps its data and waits for a retry, its bit as it was, and its
/// stripe is marked for its resync, as the device may hold its old data or its
/// new one (D37, point 6). An entry of data written by read-modify-write lets
/// the parity entries of its stripe take its delta, or drop it, see
/// cache_parity_settle. Parity entries end in cache_finish_parity.
static void cache_finish_entry(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    if (layout_slot_parity(&cache->dc->sb.layout, entry->slot))
    {
        cache_finish_parity(cache, entry);
        return;
    }

    cache->nr_writing--;

    if (entry->status)
        cache_mark_resync(cache, entry->slot);

    if (entry->rmw)
    {
        entry->rmw = false;
        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            struct cache_entry *parity = cache_find(cache, cache_parity_slot(cache, entry->slot, i));

            if (WARN_ON_ONCE(!parity || !parity->writers))
                continue;
            parity->writers--;
            if (cache_parity_settle(cache, parity))
                cache->parity_dirtied = true;
        }
    }

    if (entry->status)
    {
        entry->state = CACHE_FAILED;
        list_add_tail(&entry->list, &cache->failed);
        cache->nr_failed++;
        return;
    }

    written_set(cache->dc->written, entry->slot);
    // A member written: a stripe that could not be recomputed is tried again (D37, point 7)
    __clear_bit(cache_stripe_index(cache, entry->slot), cache->stuck);
    rb_erase(&entry->node, &cache->tree);
    entry->state = CACHE_FREE;
    entry->mask = 0;
    list_add(&entry->list, &cache->free);
    cache->nr_free++;
}

/// @brief Ends a write back job
/// @details
/// Runs once both bios have completed, or once one has failed, or at once from
/// cache_job_submit if the job failed before any I/O. Gives back the place of
/// the job among the reads and jobs in flight. It records the outcome of each
/// chunk for the metadata, which pins the area until the next flush; the
/// sectors of a job that succeeded go into the trailing copy then. Lets the
/// metadata area go first, so that it can be dropped once the write backs are
/// over and it is not pinned. A failed job fails every entry of its street.
/// The last job of an entry frees it, or marks it failed. The jobs queued on
/// this one are placed again, and those that may start are started. Nothing
/// touches the job once it is free.
///
/// Expected execution context - process, a worker of io_wq.
static void cache_job_end(struct work_struct *work)
{
    struct cache_job *job = container_of(work, struct cache_job, end_work);
    struct cache *cache = job->cache;
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    blk_status_t status = job->status;
    u64 slot = job->entries[0]->slot;
    unsigned int first = __ffs(job->masks[0]);
    unsigned int nr_sectors = job->nr_sectors;
    bool meta_written = job->meta_written;
    struct cache_job *next;
    struct cache_job *tmp;
    bool dirtied;
    LIST_HEAD(waiting);
    LIST_HEAD(start);

    bio_uninit(&job->meta_bio);
    up(&dc->in_flight);

    bio_uninit(&job->bio);
    for (unsigned int i = 0; i < job->nr_chunks; i++)
        metadata_written(dc->metadata, job->area, job->entries[i]->slot, job->masks[i], !status);
    metadata_put(dc->metadata, job->area);

    spin_lock(&cache->lock);
    for (unsigned int i = 0; i < job->nr_chunks; i++)
    {
        struct cache_entry *entry = job->entries[i];

        if (status && !entry->status)
            entry->status = status;
        if (!--entry->jobs)
            cache_finish_entry(cache, entry);
    }

    rb_erase(&job->node, &cache->blocks);
    job->active = false;
    list_splice_init(&job->queued, &waiting);
    list_add(&job->list, &cache->free_jobs);
    cache->nr_jobs--;

    list_for_each_entry_safe(next, tmp, &waiting, list)
    {
        list_del_init(&next->list);
        if (cache_place_job(cache, next))
            list_add_tail(&next->list, &start);
    }

    dirtied = cache->parity_dirtied;
    cache->parity_dirtied = false;
    cache_event(cache);
    spin_unlock(&cache->lock);
    dcorr_events_wake(&cache->events);

    // Parity entries that took the deltas of this job are written back by age, like any dirty entry
    if (dirtied)
        cache_schedule(cache);

    list_for_each_entry_safe(next, tmp, &start, list)
    {
        list_del_init(&next->list);
        queue_work(dc->io_wq, &next->submit_work);
    }

    if (status)
    {
        atomic64_inc(&cache->stats->write_errors);
        dcorr_error(dc->ti);
        DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_WRITEBACK_FAILED, "write back of %s at sector %llu (lower sector %llu, %u sectors) failed at its %s, status=%d\n",
                            layout_slot_parity(layout, slot) ? "parity" : "data",
                            (unsigned long long)(layout_crc_sector(layout, slot) + first),
                            (unsigned long long)(layout_slot_start(layout, slot) + first), nr_sectors,
                            meta_written ? "data" : "metadata", status);
    }
}

/// @brief Puts the CRCs of the street into the leading entries of its chunks in the metadata area
/// @details
/// Computes them from the pages of the entries, which do not change while they
/// are in CACHE_WRITING. Changes only the CRCs of the sectors of the street;
/// the entries of the neighbouring chunks and the CRCs of the other sectors of
/// these chunks stay as the area holds them, which is what the lower device
/// holds. Called just before meta_bio is sent, when no other write of these
/// metadata blocks is in flight: the job before it on them wrote from the
/// same memory. No read of the chunks is in flight either, and none starts
/// until the write back ends, so nobody reads the entries meanwhile.
static void cache_job_put_crcs(struct cache_job *job)
{
    const struct dcorr_layout *layout = &job->cache->dc->sb.layout;
    u64 salt_crc = job->cache->dc->sb.salt_crc;

    for (unsigned int c = 0; c < job->nr_chunks; c++)
    {
        struct cache_entry *entry = job->entries[c];
        // The logical sector of data, the lower one of parity
        sector_t sector = layout_crc_sector(layout, entry->slot);
        struct metadata_entry *md = metadata_area_entry(job->area, METADATA_LEAD, entry->slot);
        char *data = kmap_local_page(entry->page);
        unsigned int offset;

        for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
        {
            if (job->masks[c] & BIT(i))
                md->crc[i] = data_crc_sector(salt_crc, sector + i, data + (i << SECTOR_SHIFT));
        }
        kunmap_local(data);

        flush_dcache_page(metadata_block_page(job->area, METADATA_LEAD, entry->slot, &offset));
    }
}

/// @brief Sends the bios of a write back job
/// @details
/// Runs twice: first it puts the CRCs into the leading copy in RAM and sends
/// meta_bio, which writes those metadata blocks from there with FUA;
/// cache_job_meta_end_io runs it again once they are durable, and the data goes
/// then. A job with a metadata block that did not read ends at once, without
/// I/O.
///
/// Expected execution context - process, a worker of io_wq.
static void cache_job_submit(struct work_struct *work)
{
    struct cache_job *job = container_of(work, struct cache_job, submit_work);

    if (job->status)
    {
        cache_job_end(&job->end_work);
        return;
    }

    if (!job->meta_written)
    {
        cache_job_put_crcs(job);
        submit_bio(&job->meta_bio);
        return;
    }

    submit_bio_noacct(&job->bio);
}

/// @brief The work that ends a job: cache_job_end as a section of the completion path, see waits.h
static void cache_job_end_work(struct work_struct *work)
{
    bool cookie = dcorr_completion_begin();

    cache_job_end(work);
    dcorr_completion_end(cookie);
}

/// @brief The work that sends a job: cache_job_submit as a section of the completion path, see waits.h
static void cache_job_submit_work(struct work_struct *work)
{
    bool cookie = dcorr_completion_begin();

    cache_job_submit(work);
    dcorr_completion_end(cookie);
}

/// @brief Completion of the bio of the leading metadata blocks of a job
/// @details
/// On success the blocks are durable, so cache_job_submit runs again to send
/// the data. On error the data is not sent and the job ends with the error:
/// the device keeps the old data, which the trailing copy matches.
///
/// Expected execution context - softirq.
static void cache_job_meta_end_io(struct bio *bio)
{
    struct cache_job *job = container_of(bio, struct cache_job, meta_bio);

    if (bio->bi_status)
    {
        WRITE_ONCE(job->status, bio->bi_status);
        queue_work(job->cache->dc->io_wq, &job->end_work);
        return;
    }

    job->meta_written = true;
    queue_work(job->cache->dc->io_wq, &job->submit_work);
}

/// @brief Completion of the data bio of a job: ends the job, see cache_job_end
/// @details Expected execution context - softirq.
static void cache_job_data_end_io(struct bio *bio)
{
    struct cache_job *job = container_of(bio, struct cache_job, bio);

    if (bio->bi_status)
        WRITE_ONCE(job->status, bio->bi_status);
    queue_work(job->cache->dc->io_wq, &job->end_work);
}

/// @brief Takes a free job, waiting for one if needed
/// @details Expected execution context - the worker, may sleep.
static struct cache_job *cache_get_job(struct cache *cache)
{
    struct cache_job *job;

    spin_lock(&cache->lock);
    while (list_empty(&cache->free_jobs))
        cache_wait(cache);
    job = list_first_entry(&cache->free_jobs, struct cache_job, list);
    list_del_init(&job->list);
    cache->nr_jobs++;
    spin_unlock(&cache->lock);

    return job;
}

/// @brief Writes back one street
/// @details
/// The job holds the area given, got for it by the caller. It starts at once if
/// no job in flight overlaps its metadata blocks, and is queued otherwise, see
/// cache_place_job. A job with a metadata block that failed to read in both
/// copies fails without I/O, as the other entries of the block are not known
/// and it cannot be written.
/// @param cache   The cache of the device
/// @param area    The metadata area of the region of the street, held for the job
/// @param entries The entries of the chunks of the street, in order
/// @param masks   The sectors of the street in each chunk
/// @param nr      Number of chunks of the street
static void cache_submit_job(struct cache *cache, struct metadata_area *area, struct cache_entry *const *entries,
                             const u8 *masks, unsigned int nr)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    struct cache_job *job = cache_get_job(cache);
    u64 first = entries[0]->slot;
    u64 last = entries[nr - 1]->slot;
    bool start;

    job->cache = cache;
    job->area = area;
    job->block = layout_metadata_block_id(layout, first);
    job->last = layout_metadata_block_id(layout, last);
    job->nr_chunks = nr;
    job->nr_sectors = 0;
    job->meta_written = false;
    job->status = BLK_STS_OK;
    job->stripe_first = layout_member_slot(layout, first, 0);
    job->stripe_last = layout_member_slot(layout, last, 0);
    job->op = cache->in_op;
    INIT_LIST_HEAD(&job->queued);

    bio_init(&job->bio, dc->lower->bdev, job->bvecs, CACHE_STREET_CHUNKS, REQ_OP_WRITE);
    job->bio.bi_iter.bi_sector = layout_slot_start(layout, first) + __ffs(masks[0]);
    job->bio.bi_end_io = cache_job_data_end_io;
    for (unsigned int c = 0; c < nr; c++)
    {
        unsigned int len = hweight8(masks[c]);

        job->entries[c] = entries[c];
        job->masks[c] = masks[c];
        __bio_add_page(&job->bio, entries[c]->page, len << SECTOR_SHIFT, __ffs(masks[c]) << SECTOR_SHIFT);
        job->nr_sectors += len;
    }

    // The worker may wait here: the completions that give places back run in io_wq.
    dcorr_might_wait_completion();
    down(&dc->in_flight);

    bio_init(&job->meta_bio, dc->lower->bdev, job->meta_bvecs, CACHE_STREET_META_PAGES, REQ_OP_WRITE | REQ_FUA);
    job->meta_bio.bi_iter.bi_sector = layout_lead_metadata_block(layout, first);
    job->meta_bio.bi_end_io = cache_job_meta_end_io;
    metadata_lead_add_to_bio(area, &job->meta_bio, metadata_area_block(area, first),
                             metadata_area_block(area, last) + 1);

    for (unsigned int c = 0; c < nr; c++)
    {
        u64 slot = entries[c]->slot;

        if (metadata_block_bad(area, slot))
            job->status = BLK_STS_IOERR;
        else if (metadata_block_single(area, slot))
            DCORR_DEV_WARN_LIMIT(dc->ti, DCORR_LIMIT_WRITE_ONE_COPY, "the chunk at sector %llu (lower sector %llu) is written with one copy of its metadata\n",
                                 (unsigned long long)layout_crc_sector(layout, slot),
                                 (unsigned long long)layout_slot_start(layout, slot));
    }

    if (!layout_slot_parity(layout, first))
        atomic64_inc(&cache->stats->streets);

    spin_lock(&cache->lock);
    job->active = true;
    start = cache_place_job(cache, job);
    spin_unlock(&cache->lock);

    if (start)
        queue_work(dc->io_wq, &job->submit_work);
}

/// @brief The sectors of an entry its write back writes; the lock must be held
/// @details A chunk whose bit is clear is written whole, see cache_gather.
static u8 cache_street_mask(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    return written_test(cache->dc->written, entry->slot) ? entry->mask : 0xff;
}

/// @brief Whether an entry may join the chunks gathered for streets; the lock must be held
/// @details
/// A dirty entry joins before it is due by age; an entry picked by this pass of
/// the worker and not yet gathered is on the list of the picked ones. An entry
/// under write back already, or failed, does not.
static bool cache_joinable(struct cache_entry *entry)
{
    return entry && (entry->state == CACHE_DIRTY || (entry->state == CACHE_WRITING && !list_empty(&entry->list)));
}

/// @brief Whether two neighbouring chunks are one street across their border; the lock must be held
static bool cache_streets_join(struct cache *cache, struct cache_entry *left, struct cache_entry *right) __must_hold(&cache->lock)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;

    return layout_slot_region(layout, left->slot) == layout_slot_region(layout, right->slot) &&
           (cache_street_mask(cache, left) & BIT(DCORR_CHUNK_SECTORS - 1)) && (cache_street_mask(cache, right) & BIT(0));
}

/// @brief Counts a dirty entry, of data or of parity, as under write back; the lock must be held
static void cache_count_writing(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    if (layout_slot_parity(&cache->dc->sb.layout, entry->slot))
    {
        cache->nr_parity_dirty--;
        cache->nr_parity_writing++;
        return;
    }
    cache->nr_dirty--;
    cache->nr_writing++;
}

/// @brief Takes an entry for the write back of this pass; the lock must be held
static void cache_take_for_street(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    if (entry->state == CACHE_DIRTY)
    {
        entry->state = CACHE_WRITING;
        cache_count_writing(cache, entry);
    }
    list_del_init(&entry->list);
    entry->unwritten = !written_test(cache->dc->written, entry->slot);
    entry->prepared = false;
    entry->jobs = 0;
    entry->status = BLK_STS_OK;
}

/// @brief Gathers the neighbouring chunks that streets join with a picked entry, into gather
/// @details
/// From the entry, takes its neighbours on either side, in its region, as long
/// as a street goes on across the border: the last sector of the left chunk and
/// the first of the right one are both written back. Writes to the entries
/// taken wait until they leave CACHE_WRITING, so their masks and pages do not
/// change while they are written back.
///
/// The first write back of a chunk, whose bit in the bitmap of written chunks is
/// clear, writes it whole, the sectors not written from above as zeros: once
/// the bit is set they are read from the lower device, where they hold
/// whatever was there before the format. The zeros are written after the lock
/// is let go: a read of an entry under write back copies only the sectors in
/// its mask, and waits for the others.
///
/// The masks are copied into masks, as an entry whose streets have all been
/// sent may end, and be taken for another chunk, while the streets of the
/// others are still being found. Parity entries, whose masks are whole, are
/// gathered into arrays of their own, as the worker may write them back to
/// make room in the pool while it writes back gathered chunks of data.
///
/// Expected execution context - the worker.
/// @return Number of chunks gathered, in order
static unsigned int cache_gather(struct cache *cache, struct cache_entry *entry, struct cache_entry **gather,
                                 u8 *masks)
{
    struct cache_entry *first = entry;
    struct cache_entry *next;
    unsigned int nr = 0;

    spin_lock(&cache->lock);
    while (first->slot > 0 && cache_joinable(next = cache_find(cache, first->slot - 1)) &&
           cache_streets_join(cache, next, first))
        first = next;

    for (entry = first;; entry = next)
    {
        cache_take_for_street(cache, entry);
        gather[nr++] = entry;
        next = cache_find(cache, entry->slot + 1);
        if (nr == DCORR_MAX_REGION_CHUNKS || !cache_joinable(next) || !cache_streets_join(cache, entry, next))
            break;
    }
    spin_unlock(&cache->lock);

    for (unsigned int i = 0; i < nr; i++)
    {
        entry = gather[i];
        if (entry->unwritten && entry->mask != 0xff)
        {
            char *base = kmap_local_page(entry->page);

            for (unsigned int s = 0; s < DCORR_CHUNK_SECTORS; s++)
            {
                if (!(entry->mask & BIT(s)))
                    memset(base + (s << SECTOR_SHIFT), 0, SECTOR_SIZE);
            }
            kunmap_local(base);

            spin_lock(&cache->lock);
            entry->mask = 0xff;
            spin_unlock(&cache->lock);
        }
        masks[i] = entry->mask;
    }

    return nr;
}

/// @brief Finds the next street among gathered chunks
/// @details
/// A street is a run of sectors in the masks of neighbouring chunks: a clean
/// sector ends it, and so does the limit, cache->street_sectors sectors and
/// CACHE_STREET_CHUNKS chunks, which cuts it only at the border of a chunk.
/// Cut by the limit, it ends at the last border of a metadata block inside it,
/// if it has one: the street after it then shares no metadata block with it,
/// so their jobs need not go one after another, see cache_place_job.
/// @param chunks The masks of the gathered chunks, see cache_gather
/// @param base   The index in its region of the first of them; the others follow it in order, in the region
/// @param nr     Their number
/// @param c      Chunk to look from, set to the chunk after the street, or to its last one if it ends inside it
/// @param s      Sector to look from in it, set to where the search goes on
/// @param start  Set to the index of the first chunk of the street
/// @param masks  Set to the sectors of the street in each of its chunks
/// @return Number of chunks of the street, 0 if there is none left
static unsigned int cache_next_street(struct cache *cache, const u8 *chunks, unsigned int base, unsigned int nr,
                                      unsigned int *c, unsigned int *s, unsigned int *start, u8 *masks)
{
    unsigned int i = *c;
    unsigned int first = *s;
    unsigned int sectors = 0;
    unsigned int n = 0;

    while (i < nr && !(chunks[i] & ~(BIT(first) - 1) & 0xff))
    {
        i++;
        first = 0;
    }
    if (i == nr)
        return 0;
    first = __ffs(chunks[i] & ~(BIT(first) - 1));
    *start = i;

    for (;;)
    {
        unsigned int len = run_length(chunks[i], first, DCORR_CHUNK_SECTORS - first, true);
        unsigned int more;

        masks[n++] = sector_mask(first, len);
        sectors += len;
        if (first + len < DCORR_CHUNK_SECTORS)
        {
            *c = i;
            *s = first + len;
            return n;
        }

        more = i + 1 < nr ? run_length(chunks[i + 1], 0, DCORR_CHUNK_SECTORS, true) : 0;
        if (more && (n == CACHE_STREET_CHUNKS || sectors + more > cache->street_sectors))
        {
            // The chunks past the last border of a metadata block, all whole, go to the next street
            unsigned int past = (base + i + 1) % DCORR_CHUNKS_PER_METADATA_BLOCK;

            if (past < n)
                n -= past;
            *c = *start + n;
            *s = 0;
            return n;
        }
        if (!more)
        {
            *c = i + 1;
            *s = 0;
            return n;
        }
        i++;
        first = 0;
    }
}

/// @brief Gives up one street of entries in CACHE_WRITING before its job is sent
/// @details
/// The entries fail and keep their data, as after a failed write back; a
/// flush tries them again. An entry whose other streets are in flight ends
/// with them.
static void cache_drop_street(struct cache *cache, struct cache_entry *const *entries, unsigned int nr)
{
    spin_lock(&cache->lock);
    for (unsigned int i = 0; i < nr; i++)
    {
        entries[i]->status = BLK_STS_IOERR;
        if (!--entries[i]->jobs)
            cache_finish_entry(cache, entries[i]);
    }
    cache_event(cache);
    spin_unlock(&cache->lock);
    dcorr_events_wake(&cache->events);
}

/// @brief Gives up the write back of a picked entry not gathered yet, before any job is sent
/// @details The entry fails and keeps its data, as after a failed write back; a flush tries it again.
static void cache_abandon_entry(struct cache *cache, struct cache_entry *entry)
{
    spin_lock(&cache->lock);
    entry->jobs = 0;
    entry->status = BLK_STS_IOERR;
    cache_finish_entry(cache, entry);
    cache_event(cache);
    spin_unlock(&cache->lock);
    dcorr_events_wake(&cache->events);
}

/// @brief Makes the metadata of the chunks of a street ready for a write back that writes the leading copy first
/// @details
/// Done once for each entry, at its first street of the pass; its later
/// streets write other sectors of it. The reads of its chunk already in flight
/// are waited for first: new reads of its clean sectors wait while it is in
/// CACHE_WRITING, and a read that met a job could see the data of one version
/// of a sector and the CRC of another.
///
/// A chunk written back since the last flush of the lower device may hold its
/// old or its new data, and the trailing copy has the CRC of the old one; one
/// more write back would leave three versions for two copies. So if any chunk
/// of the street is such, the worker first waits for the jobs in flight and
/// runs cache_sync, which makes the data durable and puts its CRC into the
/// trailing copy; this is counted as a barrier, once for the street. Then
/// metadata_settle reads each chunk whose copies still differ in the sectors
/// to be written. A chunk never written back is not read: its old contents are
/// zeros whatever its copies hold.
///
/// That holds only while its bit is clear on the device too. A discard clears
/// a bit in RAM, and the device keeps it set until the next sync; a crash after
/// a write back that skipped the settle could then leave sectors matching
/// neither copy. So a chunk with its bit clear, while a clear is not yet
/// durable, needs the sync too.
///
/// If the sync of a barrier fails, nothing has become durable and the street
/// may not be written back: the error is returned, and the caller gives the
/// write back up. So it does if the flush before the first settle of the
/// table fails, see cache_flush_before_settle.
/// @return 0, or the error of the sync of the barrier or of the flush before a settle
static int cache_prepare_street(struct cache *cache, struct metadata_area *area, struct cache_entry *const *entries,
                                unsigned int nr)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    bool barrier = false;
    bool settle = false;
    int r;

    spin_lock(&cache->lock);
    for (unsigned int i = 0; i < nr; i++)
    {
        while (!entries[i]->prepared && cache_reads_on(cache, entries[i]->slot))
            cache_wait(cache);
    }
    spin_unlock(&cache->lock);

    for (unsigned int i = 0; i < nr; i++)
    {
        struct cache_entry *entry = entries[i];

        if (entry->prepared)
            continue;
        if (metadata_written_since_flush(metadata, area, entry->slot) ||
            (entry->unwritten && cache->clears != cache->synced_clears))
            barrier = true;
        if (!entry->unwritten)
            settle = true;
    }

    if (barrier)
    {
        cache_wait_until(cache, !cache_peek_jobs(cache));
        atomic64_inc(&cache->stats->barriers);
        r = cache_sync(cache, NULL, false);
        if (r)
            return r;
    }

    if (settle)
    {
        r = cache_flush_before_settle(cache);
        if (r)
            return r;
    }

    for (unsigned int i = 0; i < nr; i++)
    {
        struct cache_entry *entry = entries[i];

        if (entry->prepared)
            continue;
        if (!entry->unwritten)
            metadata_settle(metadata, area, entry->slot, entry->mask);
        entry->prepared = true;
    }

    return 0;
}

/// @brief Whether the leading metadata blocks of a street may be written from RAM, see metadata_may_write_lead
/// @details
/// Only a metadata block that failed to read in the leading copy and was filled
/// from the trailing one is checked, once, for the first chunk of the street in
/// it. The jobs in flight on the block are waited for first, as the check may
/// read the leading copy again into the memory they write from.
static bool cache_lead_writable(struct cache *cache, struct metadata_area *area, struct cache_entry *const *entries,
                                const u8 *masks, unsigned int nr)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    sector_t previous = 0;

    for (unsigned int i = 0; i < nr; i++)
    {
        u64 slot = entries[i]->slot;
        sector_t block = layout_metadata_block_id(layout, slot);

        if (i && block == previous)
            continue;
        previous = block;
        if (!metadata_block_filled(area, METADATA_LEAD, slot))
            continue;

        spin_lock(&cache->lock);
        while (cache_find_overlap(cache, block, block))
            cache_wait(cache);
        spin_unlock(&cache->lock);
        if (!metadata_may_write_lead(metadata, area, slot, masks[i]))
            return false;
    }

    return true;
}

/// @brief Writes back gathered chunks, one job per street
/// @details
/// The jobs of every entry are counted first, so that no entry ends before its
/// last street is sent. Before each street the areas are unpinned if too many
/// are busy, see cache_crowded_flush, and its chunks are made ready, see
/// cache_prepare_street. A street whose leading metadata blocks may not be
/// written from RAM, see cache_lead_writable, fails as one whose block failed
/// in both copies would, with its entries kept; the worker goes on with the
/// others. Once a sync fails, the street and those after it are given up.
/// @param chunks    Neighbouring chunks of one region, in order
/// @param chunk_masks The sectors to write of each, see cache_gather
/// @param nr        Their number
/// @param abandoned Increased by the chunks given up after a failed sync
/// @return 0, or the error of the sync of a barrier or of crowded areas
static int cache_write_back_chunks(struct cache *cache, struct cache_entry *const *chunks, const u8 *chunk_masks,
                                   unsigned int nr, unsigned int *abandoned)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    // Taken before any street is sent: an entry whose streets are all sent may end and take another chunk
    unsigned int base = layout_slot_index(&cache->dc->sb.layout, chunks[0]->slot);
    u8 masks[CACHE_STREET_CHUNKS];
    unsigned int counted = 0;
    unsigned int start;
    unsigned int n;
    unsigned int c = 0;
    unsigned int s = 0;
    int r = 0;

    spin_lock(&cache->lock);
    while ((n = cache_next_street(cache, chunk_masks, base, nr, &c, &s, &start, masks)))
    {
        for (unsigned int i = start; i < start + n; i++)
            chunks[i]->jobs++;
    }
    for (unsigned int i = 0; i < nr; i++)
    {
        if (WARN_ON_ONCE(!chunks[i]->jobs))
            cache_finish_entry(cache, chunks[i]);
    }
    spin_unlock(&cache->lock);

    c = 0;
    s = 0;
    while ((n = cache_next_street(cache, chunk_masks, base, nr, &c, &s, &start, masks)))
    {
        struct cache_entry *const *entries = chunks + start;
        struct metadata_area *area;

        if (!r)
            r = cache_crowded_flush(cache);
        if (r)
        {
            if (start + n > counted)
            {
                *abandoned += start + n - max(start, counted);
                counted = start + n;
            }
            cache_drop_street(cache, entries, n);
            continue;
        }

        area = metadata_get(metadata, entries[0]->slot);
        r = cache_prepare_street(cache, area, entries, n);
        if (r)
        {
            metadata_put(metadata, area);
            *abandoned += n;
            counted = start + n;
            cache_drop_street(cache, entries, n);
            continue;
        }

        if (!cache_lead_writable(cache, area, entries, masks, n))
        {
            metadata_put(metadata, area);
            atomic64_inc(&cache->stats->write_errors);
            dcorr_error(cache->dc->ti);
            cache_drop_street(cache, entries, n);
            continue;
        }

        cache_submit_job(cache, area, entries, masks, n);
    }

    return r;
}

/// @brief Whether a job in flight writes a member of the stripes from first to last; the lock must be held
/// @details
/// Stripes go by the slot of their member in column 0, see layout_member_slot.
/// A stripe operation waits for every job of its stripes; read-modify-write of
/// a stripe waits only for those of a stripe operation, with ops_only, as the
/// deltas of two writes of data add up in any order (D37, point 5).
static bool cache_stripes_busy(struct cache *cache, u64 first, u64 last, bool ops_only) __must_hold(&cache->lock)
{
    for (unsigned int i = 0; i < CACHE_JOBS; i++)
    {
        const struct cache_job *job = &cache->job_table[i];

        if (job->active && (job->op || !ops_only) && job->stripe_first <= last && job->stripe_last >= first)
            return true;
    }

    return false;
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
static void cache_pick_parity(struct cache *cache, struct list_head *picked, bool all) __must_hold(&cache->lock)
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
    }
}

static int cache_write_back_parity(struct cache *cache, unsigned int nr);

/// @brief Writes back picked parity entries with their dirty neighbours, in streets
/// @details Once a sync fails, those left are given up: their stripes are marked for their resync.
/// @return 0, or the error of a sync
static int cache_write_back_picked_parity(struct cache *cache, struct list_head *picked)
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
    /// @brief By read-modify-write: none of its stripes is marked for its resync
    CACHE_BATCH_RMW,

    /// @brief By a stripe operation: a stripe of it is marked, and none is stuck
    CACHE_BATCH_OP,

    /// @brief Its data without parity: all its stripes are stuck (D37, point 7)
    CACHE_BATCH_PLAIN,
};

/// @brief How the stripe of a slot is written back; the lock must be held
static enum cache_batch_kind cache_stripe_kind(struct cache *cache, u64 slot) __must_hold(&cache->lock)
{
    if (!cache_stripe_marked(cache, slot))
        return CACHE_BATCH_RMW;

    return cache_stripe_stuck(cache, slot) ? CACHE_BATCH_PLAIN : CACHE_BATCH_OP;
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
/// A batch is the run of stripes from the first whose kind goes together, see
/// cache_stripe_kind: stuck stripes apart, the others together, by a stripe
/// operation if one of them is marked for its resync, by read-modify-write
/// otherwise. It waits as cache_stripes_ready says, and its kind is found again
/// after each wait, as a completion may have marked a stripe meanwhile. Cut
/// short, a batch ends at the last border of a metadata block inside it, as a
/// street does, so that the streets of two batches share no metadata block,
/// see cache_next_street.
///
/// Expected execution context - the worker, may sleep.
/// @param rest The chunks gathered from the first of the batch on
/// @param n    The chunks of the batch, at most rest, set to those that go
/// @param kind Set to how the batch is written back
/// @return 0, or the error of a sync of the write back of parity entries
static int cache_batch_ready(struct cache *cache, struct cache_entry *const *chunks, unsigned int rest,
                             unsigned int *n, enum cache_batch_kind *kind) __must_hold(&cache->lock)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    u64 first = layout_member_slot(layout, chunks[0]->slot, 0);
    unsigned int want = *n;
    unsigned int fits;
    int r;

    do
    {
        bool plain = cache_stripe_kind(cache, chunks[0]->slot) == CACHE_BATCH_PLAIN;

        *kind = plain ? CACHE_BATCH_PLAIN : CACHE_BATCH_RMW;
        for (*n = 1; *n < want; (*n)++)
        {
            enum cache_batch_kind next = cache_stripe_kind(cache, chunks[*n]->slot);

            if ((next == CACHE_BATCH_PLAIN) != plain)
                break;
            if (next == CACHE_BATCH_OP)
                *kind = CACHE_BATCH_OP;
        }
        if (cache_stripe_kind(cache, chunks[0]->slot) == CACHE_BATCH_OP)
            *kind = CACHE_BATCH_OP;
        r = cache_stripes_ready(cache, first, *n, *kind != CACHE_BATCH_OP, !plain, &fits);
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

/// @brief Whether a chunk read for parity matches its CRCs, but in the sectors skipped
/// @details
/// A member read by a stripe operation, or the old data or the old parity read
/// by read-modify-write. A sector passes if it matches either copy of the
/// metadata, as for a read from above.
static bool cache_member_valid(struct cache *cache, u64 slot, const u8 *data, u8 skip)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    sector_t sector = layout_crc_sector(layout, slot);
    struct metadata_entry md[METADATA_COPIES];
    unsigned int mismatches = 0;
    bool written;

    if (metadata_copy_entries(cache->dc->metadata, slot, md, &written))
        return false;

    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        __le64 crc;

        if (skip & BIT(i))
            continue;
        crc = data_crc_sector(cache->dc->sb.salt_crc, sector + i, data + (i << SECTOR_SHIFT));
        if (crc != md[METADATA_LEAD].crc[i] && crc != md[METADATA_TRAIL].crc[i])
            mismatches++;
    }
    if (!mismatches)
        return true;

    atomic64_add(mismatches, &cache->stats->crc_mismatches);
    dcorr_error(cache->dc->ti);
    DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "CRC mismatch in %u sectors of the chunk at sector %llu (lower sector %llu), read for the parity of its stripe: the stripe is marked for its resync\n",
                        mismatches, (unsigned long long)sector, (unsigned long long)layout_slot_start(layout, slot));
    return false;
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
/// A member that fails its read or its CRC leaves its stripe stale: its parity
/// is not computed, and its data is written back without it (D37, point 7).
/// The areas of the metadata are unpinned first if too many are busy, as the
/// check of the CRCs takes them, see cache_crowded_flush.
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
    unsigned int data_columns = layout->columns - layout->parity_columns;
    unsigned int own = chunks ? layout_slot_column(layout, chunks[0]->slot) : UINT_MAX;
    const unsigned int bytes = DCORR_CHUNK_SECTORS << SECTOR_SHIFT;
    bool read[CACHE_STRIPE_BATCH];
    int r;

    for (unsigned int s = 0; s < n; s++)
    {
        cache->stale[s] = false;
        for (unsigned int i = 0; i < cache->parity_columns; i++)
            memzero_page(cache->parity[i * CACHE_STRIPE_BATCH + s]->page, 0, bytes);
    }

    for (unsigned int column = 0; column < data_columns; column++)
    {
        u64 member = layout_member_slot(layout, first, column);
        bool any = false;

        for (unsigned int s = 0; s < n; s++)
        {
            read[s] = written_test(dc->written, member + s) && (column != own || masks[s] != 0xff);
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
                dcorr_error(dc->ti);
                DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the read of %u members of stripes at lower sector %llu failed, err=%d: their parity is left stale\n",
                                    n, (unsigned long long)layout_slot_start(layout, member), r);
            }
            for (unsigned int s = 0; s < n; s++)
            {
                const u8 *data;

                if (!read[s] || cache->stale[s])
                    continue;
                data = page_address(cache->stripe_pages[s]);
                if (r || !cache_member_valid(cache, member + s, data, column == own ? masks[s] : 0))
                    cache->stale[s] = true;
            }
        }

        for (unsigned int s = 0; s < n; s++)
        {
            u8 *data;

            if (cache->stale[s] || (column != own && !read[s]))
                continue;

            data = page_address(cache->stripe_pages[s]);
            if (column == own)
            {
                u8 *entry = kmap_local_page(chunks[s]->page);

                if (!read[s])
                    memcpy(data, entry, bytes);
                else
                {
                    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
                    {
                        if (masks[s] & BIT(i))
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
    }

    return 0;
}

/// @brief Writes back a batch of stripes with a stripe operation over them
/// @details
/// The resync of marked stripes (D37, points 5 to 7). The worker takes the
/// parity entries of the stripes, see cache_take_parity; computes their whole
/// parity, see cache_stripe_compute; and writes back the chunks of data, if
/// any, then the parity, in streets, its jobs marked as those of a stripe
/// operation. A stripe whose parity cannot be computed stays marked and becomes
/// stuck, see cache->stuck, and its parity entries go back unwritten; the
/// others are no longer marked.
///
/// Expected execution context - the worker, may sleep.
/// @param first  The slot of the member in column 0 of the first stripe
/// @param chunks The chunks of data written back with the stripes, or NULL for a resync of them alone
/// @param n      Set to 0 if nothing of the batch was written back, as when the sync of crowded areas fails
/// @return 0, or the error of a sync
static int cache_write_back_op(struct cache *cache, u64 first, struct cache_entry *const *chunks, const u8 *masks,
                               unsigned int *n, unsigned int *abandoned)
{
    unsigned int dropped = 0;
    unsigned int stale = 0;
    int r;

    spin_lock(&cache->lock);
    cache_take_parity(cache, first, *n);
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

    spin_lock(&cache->lock);
    for (unsigned int s = 0; s < *n; s++)
    {
        if (!cache->stale[s])
            cache_clear_resync(cache, first + s);
        else
        {
            stale++;
            __set_bit(cache_stripe_index(cache, first + s), cache->stuck);
        }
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

    cache->in_op = true;
    r = chunks ? cache_write_back_chunks(cache, chunks, masks, *n, abandoned) : 0;

    for (unsigned int i = 0; i < cache->parity_columns; i++)
    {
        struct cache_entry **parity = cache->parity + i * CACHE_STRIPE_BATCH;
        unsigned int s = 0;

        while (s < *n)
        {
            unsigned int run = 0;

            if (cache->stale[s])
            {
                s++;
                continue;
            }
            while (s + run < *n && !cache->stale[s + run])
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
            dcorr_error(dc->ti);
            DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the read of the old data of %u chunks written back at lower sector %llu failed, err=%d: their stripes are recomputed\n",
                                *n, (unsigned long long)layout_slot_start(layout, chunks[0]->slot), r);
        }
    }

    for (unsigned int s = 0; s < *n; s++)
    {
        bad[s] = !chunks[s]->unwritten &&
                 (r || !cache_member_valid(cache, chunks[s]->slot, page_address(cache->stripe_pages[s]), (u8)~masks[s]));
        failed |= bad[s];
    }
    if (failed)
    {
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

/// @brief Writes back gathered chunks of data, with the parity of their stripes
/// @details
/// The chunks, neighbours in one data column, go in batches of at most
/// CACHE_STRIPE_BATCH stripes, see cache_batch_ready: by read-modify-write,
/// see cache_write_back_rmw; by a stripe operation for stripes marked for
/// their resync, see cache_write_back_op; or without parity for stripes stuck.
/// A batch given back by read-modify-write goes again, now by a stripe
/// operation. Once a sync fails, the chunks left
/// are given up, as in cache_write_back_chunks.
///
/// Expected execution context - the worker, may sleep.
/// @param nr        Number of chunks gathered in cache->gather, see cache_gather
/// @param abandoned Increased by the chunks of data given up after a failed sync
/// @return 0, or the error of a sync
static int cache_write_back_stripes(struct cache *cache, unsigned int nr, unsigned int *abandoned)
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

        spin_lock(&cache->lock);
        r = cache_batch_ready(cache, chunks + done, nr - done, &n, &kind);
        spin_unlock(&cache->lock);
        if (r)
            break;

        if (kind == CACHE_BATCH_OP)
            r = cache_write_back_op(cache, layout_member_slot(layout, chunks[done]->slot, 0), chunks + done,
                                    masks + done, &n, abandoned);
        else if (kind == CACHE_BATCH_PLAIN)
            r = cache_write_back_chunks(cache, chunks + done, masks + done, n, abandoned);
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
                dcorr_error(dc->ti);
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
            if (rr || !cache_member_valid(cache, batch[s]->slot, old, 0))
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
/// slots get their bits cleared as by a discard, see cache_clear_region, which
/// writes nothing but metadata, once no write back is in flight. The others go
/// by a stripe operation with no chunk of the cache, which reads their data
/// members and writes their parity only, see cache_write_back_op; one found
/// stuck stays marked. Each batch waits until nothing is in flight on its
/// stripes, see cache_stripes_ready, and its kind is found again after a wait.
/// A stripe marked meanwhile behind the batches, as a write back of its parity
/// failed, waits for the next flush.
///
/// Expected execution context - the worker, may sleep.
/// @return 0, or the error of a sync
static int cache_resync_marked(struct cache *cache)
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
            cache_clear_region(cache, cache_parity_slot(cache, first, i), n, false, &r);
        if (r)
            break;
        spin_lock(&cache->lock);
        for (unsigned int s = 0; s < n; s++)
            cache_clear_resync(cache, first + s);
        spin_unlock(&cache->lock);
        index += n;
    }

    return r;
}

/// @brief Whether the worker has to write back more to keep entries free
static bool cache_under_pressure(struct cache *cache) __must_hold(&cache->lock)
{
    return cache->nr_free + cache->nr_writing < CACHE_STOP_FREE;
}

/// @brief Settles the chunks that reads handed to the worker, see cache_queue_settle
/// @details
/// A chunk under write back, or written back since the last flush, is left:
/// its trailing copy is written by the next sync, or it is settled before its
/// next write back. Only the worker starts write backs, so neither changes
/// while it settles; a read of the chunk meanwhile takes either copy. If the
/// flush before the first settle of the table fails, the chunks are left.
///
/// Expected execution context - the worker, may sleep.
static void cache_settle_reads(struct cache *cache)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    u64 slots[CACHE_SETTLES];
    unsigned int nr;

    spin_lock(&cache->lock);
    nr = cache->nr_settles;
    memcpy(slots, cache->settles, nr * sizeof(slots[0]));
    cache->nr_settles = 0;
    spin_unlock(&cache->lock);

    for (unsigned int i = 0; i < nr; i++)
    {
        struct metadata_area *area;
        struct cache_entry *entry;
        bool busy;

        spin_lock(&cache->lock);
        entry = cache_find(cache, slots[i]);
        busy = entry && entry->state == CACHE_WRITING;
        spin_unlock(&cache->lock);
        if (busy)
            continue;

        if (cache_flush_before_settle(cache))
            return;

        area = metadata_get(metadata, slots[i]);
        if (!metadata_written_since_flush(metadata, area, slots[i]))
            metadata_settle(metadata, area, slots[i], 0xff);
        metadata_put(metadata, area);
    }
}

/// @brief The worker
/// @details
/// Carries out the discards first, see cache_discard_bios, and settles the
/// chunks that reads handed to it, see cache_settle_reads. Then writes back
/// the dirty entries, the oldest first: all of them for a flush,
/// a FUA write or a suspend, and otherwise those older than CACHE_AGE_MS and
/// as many as keep CACHE_STOP_FREE entries free or on their way to it; and so
/// the dirty parity entries, as many as keep part of their pool free, first,
/// so that no picked parity entry waits while the data is written back. A
/// flush or a suspend then recomputes the stripes marked for their resync, see
/// cache_resync_marked. Each
/// picked entry is written back with its dirty neighbours in streets, which
/// take them before they are due, see cache_gather. For all of them, once the
/// writes of data have ended, the parity entries that took their deltas are
/// written back too. A flush tries the failed entries again, and writes the
/// trailing copies of the metadata after the lower device has flushed, see
/// cache_sync; so does the worker when too many metadata areas are pinned.
/// Then it schedules itself for the next entry to come of age.
///
/// Once the sync of a barrier or of crowded areas fails, the lower device has
/// failed to flush, and the worker stops at its level: the entries it picked
/// and has not written back yet fail without I/O and keep their data, as
/// after a failed write back, so that the flushes fail and a flush tries them
/// again. The next pass of the worker tries the lower device again. Parity
/// entries given up so mark their stripes for their resync.
///
/// It runs on an ordered workqueue of its own, never in io_wq, so it may wait
/// for jobs, for places among the reads and jobs in flight and for reads in
/// flight: their completions run there.
void cache_worker(struct work_struct *work)
{
    struct cache *cache = container_of(to_delayed_work(work), struct cache, worker);
    struct cache_entry *entry;
    struct bio_list flushes;
    struct bio_list discards;
    LIST_HEAD(picked);
    LIST_HEAD(picked_parity);
    unsigned int abandoned = 0;
    bool cookie = dcorr_worker_begin();
    bool all;
    int r = 0;

    spin_lock(&cache->lock);
    discards = cache->discards;
    bio_list_init(&cache->discards);
    spin_unlock(&cache->lock);

    if (!bio_list_empty(&discards))
        cache_discard_bios(cache, &discards);

    cache_settle_reads(cache);

    spin_lock(&cache->lock);
    flushes = cache->flushes;
    bio_list_init(&cache->flushes);
    all = cache->write_all || !bio_list_empty(&flushes);
    if (!bio_list_empty(&flushes))
        cache_retry_failed(cache);

    while (!list_empty(&cache->dirty))
    {
        entry = list_first_entry(&cache->dirty, struct cache_entry, list);
        if (!all && !cache_under_pressure(cache) &&
            time_before(jiffies, entry->dirtied + msecs_to_jiffies(CACHE_AGE_MS)))
            break;

        list_move_tail(&entry->list, &picked);
        entry->state = CACHE_WRITING;
        cache->nr_dirty--;
        cache->nr_writing++;
    }
    cache_pick_parity(cache, &picked_parity, all);
    spin_unlock(&cache->lock);

    r = cache_write_back_picked_parity(cache, &picked_parity);

    while (!list_empty(&picked))
    {
        entry = list_first_entry(&picked, struct cache_entry, list);
        if (r)
        {
            list_del_init(&entry->list);
            cache_abandon_entry(cache, entry);
            abandoned++;
            continue;
        }
        r = cache_write_back_stripes(cache, cache_gather(cache, entry, cache->gather, cache->gather_masks),
                                     &abandoned);
    }

    if (all && !r)
    {
        // The deltas of the data just written back reach their parity entries as its jobs end
        cache_wait_until(cache, !cache_peek_data_writing(cache));
        spin_lock(&cache->lock);
        cache_pick_parity(cache, &picked_parity, true);
        spin_unlock(&cache->lock);
        r = cache_write_back_picked_parity(cache, &picked_parity);

        // The stripes marked by the write backs of parity that failed are recomputed too
        if (!r)
        {
            cache_wait_until(cache, !cache_peek_writing(cache));
            r = cache_resync_marked(cache);
        }
    }
    if (abandoned)
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_WRITEBACK_STOPPED, "write back stopped: the lower device failed to flush, err=%d, %u chunks kept in RAM\n",
                            r, abandoned);

    if (!bio_list_empty(&flushes))
        cache_complete_flushes(cache, &flushes);

    spin_lock(&cache->lock);
    if (!cache->suspended && (!list_empty(&cache->dirty) || !list_empty(&cache->parity_dirty)))
    {
        unsigned long due = ULONG_MAX;

        if (!list_empty(&cache->dirty))
            due = list_first_entry(&cache->dirty, struct cache_entry, list)->dirtied;
        if (!list_empty(&cache->parity_dirty))
        {
            unsigned long parity = list_first_entry(&cache->parity_dirty, struct cache_entry, list)->dirtied;

            if (due == ULONG_MAX || time_before(parity, due))
                due = parity;
        }
        due += msecs_to_jiffies(CACHE_AGE_MS);
        queue_delayed_work(cache->wq, &cache->worker,
                           time_after(due, jiffies) ? due - jiffies : 0);
    }
    spin_unlock(&cache->lock);

    dcorr_worker_end(cookie);
}

/// @brief Allocates the table of jobs and puts every job on the free list
/// @details Expected execution context - cache_create, may sleep.
/// @return 0, or -ENOMEM
int cache_alloc_jobs(struct cache *cache) __context_unsafe(/* the cache is not shared yet */)
{
    cache->job_table = kvcalloc(CACHE_JOBS, sizeof(*cache->job_table), GFP_KERNEL);
    if (!cache->job_table)
        return -ENOMEM;

    for (unsigned int i = 0; i < CACHE_JOBS; i++)
    {
        struct cache_job *job = &cache->job_table[i];

        INIT_WORK(&job->submit_work, cache_job_submit_work);
        INIT_WORK(&job->end_work, cache_job_end_work);
        list_add_tail(&job->list, &cache->free_jobs);
    }

    return 0;
}
