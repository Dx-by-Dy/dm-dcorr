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
#include "data_crc.h"
#include "log.h"
#include "waits.h"
#include "new_parity.h"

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

/// @brief The event of the read of a write back that starts with start
static enum dcorr_trace_stripe cache_trace_read_event(enum dcorr_trace_stripe start)
{
    return start == DCORR_TRACE_START_RMW     ? DCORR_TRACE_RMW_READ
           : start == DCORR_TRACE_START_DEFER ? DCORR_TRACE_DEFER_READ
                                              : DCORR_TRACE_PAR_READ;
}

/// @brief Emits the start of the write back of the entries of a street not started yet, before its job is sent
/// @details
/// The events of a write back that succeeds are emitted when its first job is
/// sent, after the bits of its stripes are durable in the log (D40): its start,
/// see cache_entry.trace_start, and a read that passed. A write back of parity
/// has emitted its start already, as it was taken, see cache_trace_parity_taken;
/// here only its read. A read that failed is emitted where the code finds it,
/// and the end of the write back where the code counts it, see cache_trace_end.
void cache_trace_start(struct cache *cache, struct cache_entry *const *entries, unsigned int nr)
{
    for (unsigned int i = 0; i < nr; i++)
    {
        struct cache_entry *entry = entries[i];
        enum dcorr_trace_stripe start = entry->trace_start;
        bool reads = start == DCORR_TRACE_START_RMW || start == DCORR_TRACE_START_DEFER ||
                     start == DCORR_TRACE_START_PARITY;

        if (entry->trace_state == CACHE_TRACE_PENDING)
        {
            entry->trace_state = CACHE_TRACE_STARTED;
            cache_trace(cache, start, entry->slot, reads ? entry->trace_read : -1, -1);
        }
        if (reads && entry->trace_read)
            cache_trace(cache, cache_trace_read_event(start), entry->slot, -1, 1);
        entry->trace_read = false;
    }
}

/// @brief Emits the start of the write back of a parity entry as it is taken for it; the lock must be held
/// @details
/// From then on the deltas of new writes of data wait in its pending page, so
/// its start is the step StartParity of the model, which takes what the entry
/// holds (D40); its read, if it reads, is emitted with its first job or where
/// it fails. The parity a stripe operation computed starts before the streets
/// of its column, see cache_write_back_op. The bit of its stripe is in the log already, set before the write
/// of data whose delta it holds, and stays until the entry is written.
void cache_trace_parity_taken(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    cache_trace_kind(entry, DCORR_TRACE_START_PARITY,
                     !entry->whole && written_test(cache->dc->written, entry->slot));
    entry->trace_state = CACHE_TRACE_STARTED;
    cache_trace(cache, DCORR_TRACE_START_PARITY, entry->slot, entry->trace_read, -1);
}

/// @brief Emits the end of the write back of an entry, as it ends; the lock must be held
/// @details
/// A write back started ends with whether it succeeded, or, if it was to read
/// and its read was not emitted, with the failure of the read: a read that
/// failed, or a write back of parity given up after it was taken. One given up
/// before its first job, after a failed sync or write of the log, is the step
/// MarkResync of the model if it marked its stripe or gave up a write of a
/// stripe operation; a stripe marked already has nothing to step.
/// @param newly_marked Whether its end marked its stripe for its resync
void cache_trace_end(struct cache *cache, struct cache_entry *entry, bool newly_marked) __must_hold(&cache->lock)
{
    bool parity = layout_slot_parity(&cache->dc->sb.layout, entry->slot);

    if (entry->trace_state == CACHE_TRACE_STARTED && entry->trace_read)
        cache_trace(cache, cache_trace_read_event(entry->trace_start), entry->slot, -1, 0);
    else if (entry->trace_state == CACHE_TRACE_STARTED)
        cache_trace(cache, parity ? DCORR_TRACE_PAR_DONE : DCORR_TRACE_DATA_DONE, entry->slot, -1, !entry->status);
    else if (entry->trace_state == CACHE_TRACE_PENDING && entry->status &&
             (newly_marked || entry->trace_start == DCORR_TRACE_OP_WRITE))
        cache_trace_stripe(cache, DCORR_TRACE_MARK_RESYNC, entry->slot);
    entry->trace_read = false;
    entry->trace_state = CACHE_TRACE_PENDING;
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
void cache_finish_entry(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    bool newly = false;

    if (layout_slot_parity(&cache->dc->sb.layout, entry->slot))
    {
        cache_finish_parity(cache, entry);
        return;
    }

    cache->nr_writing--;

    if (entry->status)
        newly = cache_mark_resync(cache, entry->slot);
    cache_trace_end(cache, entry, newly);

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
        cache->erred = true;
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
        dcorr_error(dc->ti, layout_slot_group(layout, slot));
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

/// @brief Emits the events of a write back job on its leading metadata blocks, if the tracepoint is on
static void cache_job_trace_lead(struct cache_job *job, enum dcorr_trace_copy e, int fua, int ok)
{
    metadata_trace_copies(job->area, e, METADATA_LEAD, metadata_area_block(job->area, job->entries[0]->slot),
                          metadata_area_block(job->area, job->entries[job->nr_chunks - 1]->slot) + 1, fua, ok);
}

/// @brief Emits an event of each chunk of a write back job, with its leading entry, if the tracepoint is on
static void cache_job_trace_chunks(struct cache_job *job, enum dcorr_trace_entry e)
{
    for (unsigned int c = 0; c < job->nr_chunks; c++)
    {
        u64 slot = job->entries[c]->slot;

        metadata_trace_entry(job->area, e, metadata_area_chunk(job->area, slot), METADATA_LEAD, job->masks[c], -1,
                             metadata_area_entry(job->area, METADATA_LEAD, slot));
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
        cache_job_trace_chunks(job, DCORR_TRACE_ENTRY_SET);
        cache_job_trace_lead(job, DCORR_TRACE_COPY_WRITE, 1, -1);
        submit_bio(&job->meta_bio);
        return;
    }

    cache_job_trace_lead(job, DCORR_TRACE_COPY_DONE, -1, 1);
    cache_job_trace_chunks(job, DCORR_TRACE_CHUNK_WRITE);
    submit_bio_noacct(&job->bio);
}

/// @brief The work that ends a job: cache_job_end as a section of the completion path, see waits.h
static void cache_job_end_work(struct work_struct *work)
{
    struct cache_job *job = container_of(work, struct cache_job, end_work);
    bool cookie = dcorr_completion_begin();

    if (!job->meta_written)
        cache_job_trace_lead(job, DCORR_TRACE_COPY_DONE, -1, 0);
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
void cache_take_for_street(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock)
{
    if (entry->state == CACHE_DIRTY)
    {
        entry->state = CACHE_WRITING;
        cache_count_writing(cache, entry);
        if (layout_slot_parity(&cache->dc->sb.layout, entry->slot))
            cache_trace_parity_taken(cache, entry);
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
/// Chunks of data are gathered inside the interleave unit of the entry only
/// (D45): the next units of its column are its neighbours too, but they hold
/// logical chunks k units further on, and taken with it they would run that
/// column ahead of the others, its stripes filling the parity pool with the
/// delta of one member each. Bounded so, the write backs go unit by unit in
/// their order of age, which a write in a row makes the logical order, and the
/// k units of one index bring their deltas to the same parity entries.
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
unsigned int cache_gather(struct cache *cache, struct cache_entry *entry, struct cache_entry **gather,
                          u8 *masks)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    struct cache_entry *first = entry;
    struct cache_entry *next;
    unsigned int nr = 0;
    u64 low = 0;
    u64 high = U64_MAX;

    if (!layout_slot_parity(layout, entry->slot))
    {
        low = layout_unit_first(layout, entry->slot);
        high = entry->slot + layout_unit_left(layout, entry->slot) - 1;
    }

    spin_lock(&cache->lock);
    while (first->slot > low && cache_joinable(next = cache_find(cache, first->slot - 1)) &&
           cache_streets_join(cache, next, first))
        first = next;

    for (entry = first;; entry = next)
    {
        cache_take_for_street(cache, entry);
        gather[nr++] = entry;
        if (nr == DCORR_MAX_REGION_CHUNKS || entry->slot == high)
            break;
        next = cache_find(cache, entry->slot + 1);
        if (!cache_joinable(next) || !cache_streets_join(cache, entry, next))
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
void cache_abandon_entry(struct cache *cache, struct cache_entry *entry)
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
/// write back up. What was there before this resume is durable since its
/// flush, see cache_open.
/// @return 0, or the error of the sync of the barrier
static int cache_prepare_street(struct cache *cache, struct metadata_area *area, struct cache_entry *const *entries,
                                unsigned int nr)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    bool barrier = false;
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
    }

    if (barrier)
    {
        cache_wait_until(cache, !cache_peek_jobs(cache));
        atomic64_inc(&cache->stats->barriers);
        r = cache_sync(cache, NULL, false);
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
/// others. The bits of the stripes of a street are made durable in the log of
/// dirty stripes before it is sent, see stripe_log_set. Once a sync or a write
/// of the log fails, the street and those after it are given up.
/// @param chunks    Neighbouring chunks of one region, in order
/// @param chunk_masks The sectors to write of each, see cache_gather
/// @param nr        Their number
/// @param abandoned Increased by the chunks given up after a failed sync
/// @return 0, or the error of the sync of a barrier or of crowded areas, or of a write of the log
int cache_write_back_chunks(struct cache *cache, struct cache_entry *const *chunks, const u8 *chunk_masks,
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
            dcorr_error(cache->dc->ti, layout_slot_group(&cache->dc->sb.layout, entries[0]->slot));
            cache_drop_street(cache, entries, n);
            continue;
        }

        // The stripes of the street are dirty in the log on the device before it is sent (D37, point 1)
        r = stripe_log_set(cache->dc->log, cache_stripe_index(cache, entries[0]->slot), n, NULL);
        if (r)
        {
            metadata_put(metadata, area);
            *abandoned += n;
            counted = start + n;
            cache_drop_street(cache, entries, n);
            continue;
        }

        cache_trace_start(cache, entries, n);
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
bool cache_stripes_busy(struct cache *cache, u64 first, u64 last, bool ops_only) __must_hold(&cache->lock)
{
    for (unsigned int i = 0; i < CACHE_JOBS; i++)
    {
        const struct cache_job *job = &cache->job_table[i];

        if (job->active && (job->op || !ops_only) && job->stripe_first <= last && job->stripe_last >= first)
            return true;
    }

    return false;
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
/// while it settles; a read of the chunk meanwhile takes either copy. A table
/// that writes nothing, shut or read only, leaves them all, see
/// cache_writes_nothing (D53).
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
    if (cache_writes_nothing(cache))
        return;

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

        area = metadata_get(metadata, slots[i]);
        if (!metadata_written_since_flush(metadata, area, slots[i]))
            metadata_settle(metadata, area, slots[i], 0xff);
        metadata_put(metadata, area);
    }
}

/// @brief The worker
/// @details
/// Carries out the discards first, see cache_discard_bios, settles the
/// chunks that reads handed to it, see cache_settle_reads, and rebuilds the
/// reads with an erasure, see cache_rebuild_reads. Then writes back
/// the dirty entries, the oldest first: all of them for a flush,
/// a FUA write or a suspend, and otherwise those older than CACHE_AGE_MS and
/// as many as keep CACHE_STOP_FREE entries free or on their way to it; and so
/// the dirty parity entries, as many as keep part of their pool free, first,
/// so that no picked parity entry waits while the data is written back. A
/// flush or a suspend then recomputes the stripes marked for their resync, see
/// cache_resync_marked. Once a group has gone under guard or D has been
/// lowered, the worker first catches up the stripes that may not keep their
/// deferred members, see cache_catch_up_first. Each picked entry is written
/// back with its dirty neighbours in streets, which take them before they are
/// due, see cache_gather; once half of the pool of the parity of new data is
/// in use, the worker catches up stripes before it goes on, see
/// cache_catch_up. For all of them, once the writes of data have ended, the
/// parity entries that took their deltas are written back too. A flush tries the failed entries again, and writes the
/// trailing copies of the metadata after the lower device has flushed, see
/// cache_sync; so does the worker when too many metadata areas are pinned.
/// Once the flushes are completed, the worker catches up the stripes with
/// deferred members while it has nothing else to do, or all of them for a
/// suspend (D39, point 6). Then it schedules itself for the next entry to come
/// of age, or, with stripes left to catch up and nothing dirty, after
/// CACHE_AGE_MS.
///
/// Once the sync of a barrier or of crowded areas fails, the lower device has
/// failed to flush, and the worker stops at its level: the entries it picked
/// and has not written back yet fail without I/O and keep their data, as
/// after a failed write back, so that the flushes fail and a flush tries them
/// again. The next pass of the worker tries the lower device again. Parity
/// entries given up so mark their stripes for their resync.
///
/// In a table that writes nothing, shut or read only, it only rebuilds reads,
/// see cache_writes_nothing: no request that writes comes, and what a suspend
/// that failed left in RAM stays there for the next resume.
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
    struct new_parity_pool *pool;
    bool write_all;
    bool resync;
    bool all;
    int r = 0;

    spin_lock(&cache->lock);
    discards = cache->discards;
    bio_list_init(&cache->discards);
    spin_unlock(&cache->lock);

    if (!bio_list_empty(&discards))
        cache_discard_bios(cache, &discards);

    cache_settle_reads(cache);
    cache_rebuild_reads(cache);
    if (cache_writes_nothing(cache))
        goto out;

    spin_lock(&cache->lock);
    flushes = cache->flushes;
    bio_list_init(&cache->flushes);
    // The pass serves these flushes: a write back that fails from here on fails them, see cache_complete_flushes
    if (!bio_list_empty(&flushes))
        cache->erred = false;
    write_all = cache->write_all;
    all = write_all || !bio_list_empty(&flushes);
    resync = all || cache->resync_due;
    cache->resync_due = false;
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

    // A group gone under guard or a lower D: such stripes are caught up before any other write back
    if (!r && test_and_clear_bit(0, &cache->dc->catch_up_first))
    {
        r = cache_catch_up_first(cache);
        if (r)
            set_bit(0, &cache->dc->catch_up_first);
    }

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
        if (!r)
            r = cache_catch_up(cache, CACHE_CATCH_UP_CROWDED);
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
    if (!all && resync && !r)
    {
        // The stripes the log of dirty stripes marked at the first resume, see cache_resync_logged
        cache_wait_until(cache, !cache_peek_writing(cache));
        r = cache_resync_marked(cache);
    }
    if (abandoned)
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_WRITEBACK_STOPPED, "write back stopped: the lower device failed to flush, or to write the bitmap of dirty stripes, err=%d, %u chunks kept in RAM\n",
                            r, abandoned);

    if (!bio_list_empty(&flushes))
        cache_complete_flushes(cache, &flushes);

    // Once the device has failed to flush, the next pass tries the lower device again
    if (!r)
        r = cache_catch_up(cache, write_all ? CACHE_CATCH_UP_ALL : CACHE_CATCH_UP_IDLE);

    pool = cache_new_parity(cache);
    spin_lock(&cache->lock);
    // A read left for the write back of its chunk, which may end with nothing else for the worker to do
    if (!list_empty(&cache->rebuilds))
        queue_delayed_work(cache->wq, &cache->worker, msecs_to_jiffies(CACHE_AGE_MS));
    if (!cache->suspended && list_empty(&cache->dirty) && list_empty(&cache->parity_dirty) && pool &&
        pool->nr_used)
        queue_delayed_work(cache->wq, &cache->worker, msecs_to_jiffies(CACHE_AGE_MS));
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

out:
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
