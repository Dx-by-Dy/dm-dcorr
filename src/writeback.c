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

/// @brief Lower write of one street of an entry
/// @details
/// Writes the leading metadata sector of the chunk with FUA, from the metadata
/// area of its region in RAM, which the job holds until it ends, and once that
/// is durable the data, from the page of the entry. So after a crash the
/// trailing copy still has the CRC of the old data, and the leading one that
/// of the new. Both bios are embedded in the job, and the jobs come from a
/// table allocated in cache_create, so nothing is allocated.
struct cache_job
{
    /// @brief Bio over the street in the page of the entry
    struct bio bio;

    /// @brief The only segment of bio
    struct bio_vec bvec;

    /// @brief Bio that writes the leading metadata sector of the chunk from the area, with FUA
    struct bio meta_bio;

    /// @brief The only segment of meta_bio
    struct bio_vec meta_bvec;

    /// @brief Sends meta_bio, and bio once meta_bio has completed, see cache_job_submit
    struct work_struct submit_work;

    /// @brief Ends the job once its bios have completed, see cache_job_end
    struct work_struct end_work;

    /// @brief Entry written back
    struct cache_entry *entry;

    /// @brief Cache of the entry
    struct cache *cache;

    /// @brief Metadata area of the region of the chunk, held by the job
    struct metadata_area *area;

    /// @brief Node in the list of free jobs, or in the queued list of the job in flight on its sector
    struct list_head list;

    /// @brief Node in the tree of jobs in flight of the cache, while in flight
    struct rb_node node;

    /// @brief Number of the metadata sector of the chunk: the chunk divided by DCORR_CHUNKS_PER_METADATA_SECTOR
    sector_t sector;

    /// @brief While in flight, jobs of the same metadata sector waiting for it, see cache_submit_job
    struct list_head queued;

    /// @brief CRCs of the sectors of the street, at their index in the chunk
    __le64 crc[DCORR_CHUNK_SECTORS];

    /// @brief First sector of the street in the chunk
    u8 first;

    /// @brief Number of sectors of the street
    u8 sectors;

    /// @brief meta_bio has completed, so cache_job_submit sends the data
    bool meta_written;

    /// @brief Status of the job: its metadata sector failed to read in both copies, or a bio failed
    blk_status_t status;
};

static int cache_job_cmp(const void *sector, const struct rb_node *node)
{
    return cache_cmp(*(const sector_t *)sector, rb_entry(node, struct cache_job, node)->sector);
}

static bool cache_job_less(struct rb_node *a, const struct rb_node *b)
{
    return rb_entry(a, struct cache_job, node)->sector < rb_entry(b, struct cache_job, node)->sector;
}

/// @brief Finds the job in flight on a metadata sector; the lock must be held
static struct cache_job *cache_find_sector(struct cache *cache, sector_t sector)
{
    return rb_entry_safe(rb_find(&sector, &cache->sectors, cache_job_cmp), struct cache_job, node);
}

/// @brief Puts a job into the tree of jobs in flight; the lock must be held and its sector must not be there
static void cache_insert_sector(struct cache *cache, struct cache_job *job)
{
    rb_add(&job->node, &cache->sectors, cache_job_less);
}

/// @brief Hands the place of a job in the tree of jobs in flight to the first job queued on it
/// @details The lock must be held. The other queued jobs go on waiting for next.
static void cache_pass_sector(struct cache *cache, struct cache_job *job, struct cache_job *next)
{
    list_del_init(&next->list);
    list_splice_init(&job->queued, &next->queued);
    rb_replace_node(&job->node, &next->node, &cache->sectors);
}

/// @brief Ends the write back of an entry once its last job is done; the lock must be held
/// @details
/// A written entry is freed, and the bit of its chunk set in the bitmap of
/// written chunks, before a read can miss the entry and go below. A failed one
/// keeps its data and waits for a retry, its bit as it was.
static void cache_finish_entry(struct cache *cache, struct cache_entry *entry)
{
    cache->nr_writing--;

    if (entry->status)
    {
        entry->state = CACHE_FAILED;
        list_add_tail(&entry->list, &cache->failed);
        cache->nr_failed++;
        return;
    }

    written_set(cache->dc->written, entry->chunk * DCORR_CHUNK_SECTORS);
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
/// the job among the parts in flight. It records the outcome for the metadata,
/// which pins the area until the next flush; the sectors of a job that
/// succeeded go into the trailing copy then. Lets the metadata area go first,
/// so that it can be dropped once the write backs are over and it is not
/// pinned. Starts the next job of the metadata sector, if one is queued, which
/// takes its place in the tree of jobs in flight. The last job of an entry
/// frees it, or marks it failed. Nothing touches the job once it is free.
///
/// Expected execution context - process, a worker of transform_wq.
static void cache_job_end(struct work_struct *work)
{
    struct cache_job *job = container_of(work, struct cache_job, end_work);
    struct cache_entry *entry = job->entry;
    struct cache *cache = job->cache;
    struct dcorr_ctx *dc = cache->dc;
    blk_status_t status = job->status;
    sector_t chunk = entry->chunk;
    sector_t sector = chunk * DCORR_CHUNK_SECTORS + job->first;
    unsigned int nr_sectors = job->sectors;
    bool meta_written = job->meta_written;
    struct cache_job *next;

    bio_uninit(&job->meta_bio);
    up(&dc->parts_in_flight);

    bio_uninit(&job->bio);
    metadata_written(dc->metadata, job->area, chunk * DCORR_CHUNK_SECTORS, sector_mask(job->first, job->sectors),
                     !status);
    metadata_put(dc->metadata, job->area);

    spin_lock(&cache->lock);
    if (status && !entry->status)
        entry->status = status;
    list_add(&job->list, &cache->free_jobs);
    cache->nr_jobs--;

    next = list_first_entry_or_null(&job->queued, struct cache_job, list);
    if (next)
        cache_pass_sector(cache, job, next);
    else
        rb_erase(&job->node, &cache->sectors);

    if (!--entry->jobs)
        cache_finish_entry(cache, entry);

    cache_event(cache);
    spin_unlock(&cache->lock);
    dcorr_events_wake(&cache->events);

    if (next)
        queue_work(dc->transform_wq, &next->submit_work);

    if (status)
    {
        atomic64_inc(&cache->stats->write_errors);
        dcorr_error(dc->ti);
        DCORR_DEV_ERR_LIMIT(dc->ti, "write back at sector %llu (%u sectors) failed at its %s, status=%d\n",
                            (unsigned long long)sector, nr_sectors, meta_written ? "data" : "metadata", status);
    }
}

/// @brief Puts the CRCs of the street into the leading entry of the chunk in the metadata area
/// @details
/// Changes only the CRCs of the sectors of the street; the entries of the
/// neighbouring chunks and the CRCs of the other sectors of this chunk stay as
/// the area holds them, which is what the lower device holds. Called just
/// before meta_bio is sent, when no other write of the metadata sector is in
/// flight: the job before it on the sector wrote from the same memory. No read
/// of the chunk is in flight either, and none starts until the write back ends,
/// so nobody reads the entry meanwhile.
static void cache_job_put_crcs(struct cache_job *job)
{
    sector_t sector = job->entry->chunk * DCORR_CHUNK_SECTORS;
    struct metadata_entry *md = metadata_area_entry(job->area, METADATA_LEAD, sector);
    unsigned int offset;

    for (unsigned int i = job->first; i < job->first + job->sectors; i++)
        md->crc[i] = job->crc[i];

    flush_dcache_page(metadata_sector_page(job->area, METADATA_LEAD, sector, &offset));
}

/// @brief Sends the bios of a write back job
/// @details
/// Runs twice: first it puts the CRCs into the leading copy in RAM and sends
/// meta_bio, which writes that sector from there with FUA;
/// cache_job_meta_end_io runs it again once the sector is durable, and the
/// data goes then. A job whose metadata sector did not read ends at once,
/// without I/O.
///
/// Expected execution context - process, a worker of transform_wq.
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

/// @brief Completion of the bio of the leading metadata sector of a job
/// @details
/// On success the sector is durable, so cache_job_submit runs again to send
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
        queue_work(job->cache->dc->transform_wq, &job->end_work);
        return;
    }

    job->meta_written = true;
    queue_work(job->cache->dc->transform_wq, &job->submit_work);
}

/// @brief Completion of the data bio of a job: ends the job, see cache_job_end
/// @details Expected execution context - softirq.
static void cache_job_data_end_io(struct bio *bio)
{
    struct cache_job *job = container_of(bio, struct cache_job, bio);

    if (bio->bi_status)
        WRITE_ONCE(job->status, bio->bi_status);
    queue_work(job->cache->dc->transform_wq, &job->end_work);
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

/// @brief Writes back one street of an entry
/// @details
/// Gets the metadata area of the region of the chunk first, which may wait
/// while it is read.
///
/// The jobs of one metadata sector go one after another: a job puts its CRCs
/// into the area in RAM and writes the sector from there, so a second job at
/// once would change the memory under the write of the first, and the device
/// below could get the CRCs of data not yet written. This holds for the jobs
/// of one entry and for those of the neighbouring chunks that share the sector.
/// The job starts at once if no job of its sector is in flight, and is queued
/// on the job in flight otherwise; the end of the job before it starts it.
///
/// The CRCs are computed here, from the page of the entry, which does not
/// change while it is in CACHE_WRITING; they go into the area when the job
/// starts, see cache_job_put_crcs. A job whose metadata sector failed to read
/// in both copies fails without I/O, as the other entries of the sector are not
/// known and it cannot be written.
static void cache_submit_job(struct cache *cache, struct cache_entry *entry,
                             unsigned int first, unsigned int sectors)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    struct cache_job *job = cache_get_job(cache);
    sector_t chunk_sector = entry->chunk * DCORR_CHUNK_SECTORS;
    sector_t sector = chunk_sector + first;
    struct cache_job *head;
    struct page *page;
    unsigned int offset;
    bool start;
    char *data;

    job->entry = entry;
    job->cache = cache;
    job->area = metadata_get(dc->metadata, chunk_sector);
    job->sector = entry->chunk / DCORR_CHUNKS_PER_METADATA_SECTOR;
    job->first = first;
    job->sectors = sectors;
    job->meta_written = false;
    job->status = BLK_STS_OK;
    INIT_LIST_HEAD(&job->queued);

    bio_init(&job->bio, dc->lower->bdev, &job->bvec, 1, REQ_OP_WRITE);
    job->bio.bi_iter.bi_sector = layout_data_sector(layout, sector);
    job->bio.bi_end_io = cache_job_data_end_io;
    __bio_add_page(&job->bio, entry->page, sectors << SECTOR_SHIFT, first << SECTOR_SHIFT);

    // The worker may wait here: the completions that give places back run in transform_wq.
    down(&dc->parts_in_flight);

    data = kmap_local_page(entry->page);
    for (unsigned int i = first; i < first + sectors; i++)
        job->crc[i] = data_crc_sector(dc->sb.salt_crc, chunk_sector + i, data + (i << SECTOR_SHIFT));
    kunmap_local(data);

    page = metadata_sector_page(job->area, METADATA_LEAD, sector, &offset);
    bio_init(&job->meta_bio, dc->lower->bdev, &job->meta_bvec, 1, REQ_OP_WRITE | REQ_FUA);
    job->meta_bio.bi_iter.bi_sector = layout_lead_metadata_sector(layout, sector);
    job->meta_bio.bi_end_io = cache_job_meta_end_io;
    __bio_add_page(&job->meta_bio, page, SECTOR_SIZE, offset);

    if (metadata_sector_bad(job->area, sector))
        job->status = BLK_STS_IOERR;
    else if (metadata_sector_single(job->area, sector))
        DCORR_DEV_WARN_LIMIT(dc->ti, "the chunk at sector %llu is written with one copy of its metadata\n",
                             (unsigned long long)chunk_sector);

    spin_lock(&cache->lock);
    head = cache_find_sector(cache, job->sector);
    start = !head;
    if (start)
        cache_insert_sector(cache, job);
    else
        list_add_tail(&job->list, &head->queued);
    spin_unlock(&cache->lock);

    if (start)
        queue_work(dc->transform_wq, &job->submit_work);
}

/// @brief Makes the metadata of a chunk ready for a write back that writes the leading copy first
/// @details
/// A chunk written back since the last flush of the lower device may hold its
/// old or its new data, and the trailing copy has the CRC of the old one; one
/// more write back would leave three versions for two copies. So the worker
/// first waits for the jobs in flight and runs cache_sync, which makes the data
/// durable and puts its CRC into the trailing copy; this is counted as a
/// barrier. Then metadata_settle reads the chunk if its copies still differ in
/// the sectors to be written. A chunk never written back is not read: its old
/// contents are zeros whatever its copies hold.
///
/// That holds only while its bit is clear on the device too. A discard clears
/// a bit in RAM, and the device keeps it set until the next sync; a crash after
/// a write back that skipped the settle could then leave sectors matching
/// neither copy. So a chunk with its bit clear, while a clear is not yet
/// durable, waits for a sync too, counted as a barrier.
///
/// If the sync of a barrier fails, nothing has become durable and the chunk
/// may not be written back: the error is returned, and the caller gives the
/// write back up. So it does if the flush before the first settle of the
/// table fails, see cache_flush_before_settle.
/// @param unwritten Whether the bit of the chunk in the bitmap of written chunks is clear
/// @return 0, or the error of the sync of the barrier or of the flush before a settle
static int cache_prepare_metadata(struct cache *cache, struct cache_entry *entry, bool unwritten)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    sector_t sector = entry->chunk * DCORR_CHUNK_SECTORS;
    struct metadata_area *area = metadata_get(metadata, sector);
    int r = 0;

    if (metadata_written_since_flush(metadata, area, sector) ||
        (unwritten && cache->clears != cache->synced_clears))
    {
        cache_wait_until(cache, !READ_ONCE(cache->nr_jobs));
        atomic64_inc(&cache->stats->barriers);
        r = cache_sync(cache, NULL, false);
    }

    if (!r && !unwritten)
    {
        r = cache_flush_before_settle(cache);
        if (!r)
            metadata_settle(metadata, area, sector, entry->mask);
    }
    metadata_put(metadata, area);

    return r;
}

/// @brief Gives up the write back of an entry in CACHE_WRITING before any of its jobs is sent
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

/// @brief Whether the leading metadata sector of an entry may be written from RAM, see metadata_may_write_lead
/// @details
/// Only a sector that failed to read in the leading copy and was filled from
/// the trailing one is checked. The jobs in flight on the sector, of the
/// neighbouring chunks, are waited for first, as the check may read the
/// leading copy again into the memory they write from.
static bool cache_lead_writable(struct cache *cache, struct cache_entry *entry)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    sector_t sector = entry->chunk * DCORR_CHUNK_SECTORS;
    struct metadata_area *area = metadata_get(metadata, sector);
    bool writable = true;

    if (metadata_sector_filled(area, METADATA_LEAD, sector))
    {
        spin_lock(&cache->lock);
        while (cache_find_sector(cache, entry->chunk / DCORR_CHUNKS_PER_METADATA_SECTOR))
            cache_wait(cache);
        spin_unlock(&cache->lock);
        writable = metadata_may_write_lead(metadata, area, sector, entry->mask);
    }
    metadata_put(metadata, area);

    return writable;
}

/// @brief Writes back an entry in CACHE_WRITING, one job per street
/// @details
/// Writes to the entry wait until it leaves CACHE_WRITING, so its mask and its
/// page do not change while the jobs are in flight. So do new reads of its
/// clean sectors, so the reads of the chunk already in flight are waited for
/// before the first job: a read that met a job could see the data of one
/// version of a sector and the CRC of another. Then the metadata of the chunk
/// is made ready, see cache_prepare_metadata.
///
/// The first write back of a chunk, whose bit in the bitmap of written chunks is
/// clear, writes it whole, the sectors not written from above as zeros: once
/// the bit is set they are read from the lower device, where they hold
/// whatever was there before the format.
///
/// A write back whose leading metadata sector may not be written from RAM, see
/// cache_lead_writable, fails as one whose sector failed in both copies would,
/// with the entry kept; the worker goes on with the others.
/// @return 0, or the error of the sync of a barrier, when the write back is given up
static int cache_write_back_entry(struct cache *cache, struct cache_entry *entry)
{
    bool unwritten;
    unsigned int first;
    unsigned int run;
    unsigned int jobs = 0;
    u8 mask;
    int r;

    spin_lock(&cache->lock);
    unwritten = !written_test(cache->dc->written, entry->chunk * DCORR_CHUNK_SECTORS);
    if (unwritten && entry->mask != 0xff)
    {
        char *base = kmap_local_page(entry->page);

        for (first = 0; first < DCORR_CHUNK_SECTORS; first++)
        {
            if (!(entry->mask & BIT(first)))
                memset(base + (first << SECTOR_SHIFT), 0, SECTOR_SIZE);
        }
        kunmap_local(base);
        entry->mask = 0xff;
    }
    mask = entry->mask;
    spin_unlock(&cache->lock);

    for (first = 0; first < DCORR_CHUNK_SECTORS; first += run)
    {
        run = run_length(mask, first, DCORR_CHUNK_SECTORS - first, mask & BIT(first));
        if (mask & BIT(first))
            jobs++;
    }

    spin_lock(&cache->lock);
    entry->jobs = jobs;
    entry->status = BLK_STS_OK;
    while (cache_reads_on(cache, entry->chunk))
        cache_wait(cache);
    spin_unlock(&cache->lock);

    r = cache_prepare_metadata(cache, entry, unwritten);
    if (r)
    {
        cache_abandon_entry(cache, entry);
        return r;
    }

    if (!cache_lead_writable(cache, entry))
    {
        atomic64_inc(&cache->stats->write_errors);
        dcorr_error(cache->dc->ti);
        cache_abandon_entry(cache, entry);
        return 0;
    }

    for (first = 0; first < DCORR_CHUNK_SECTORS; first += run)
    {
        run = run_length(mask, first, DCORR_CHUNK_SECTORS - first, mask & BIT(first));
        if (mask & BIT(first))
            cache_submit_job(cache, entry, first, run);
    }

    return 0;
}

/// @brief Whether the worker has to write back more to keep entries free
static bool cache_under_pressure(struct cache *cache)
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
    sector_t chunks[CACHE_SETTLES];
    unsigned int nr;

    spin_lock(&cache->lock);
    nr = cache->nr_settles;
    memcpy(chunks, cache->settles, nr * sizeof(chunks[0]));
    cache->nr_settles = 0;
    spin_unlock(&cache->lock);

    for (unsigned int i = 0; i < nr; i++)
    {
        sector_t sector = chunks[i] * DCORR_CHUNK_SECTORS;
        struct metadata_area *area;
        struct cache_entry *entry;
        bool busy;

        spin_lock(&cache->lock);
        entry = cache_find(cache, chunks[i]);
        busy = entry && entry->state == CACHE_WRITING;
        spin_unlock(&cache->lock);
        if (busy)
            continue;

        if (cache_flush_before_settle(cache))
            return;

        area = metadata_get(metadata, sector);
        if (!metadata_written_since_flush(metadata, area, sector))
            metadata_settle(metadata, area, sector, 0xff);
        metadata_put(metadata, area);
    }
}

/// @brief The worker
/// @details
/// Carries out the discards first, see cache_discard_bios, and settles the
/// chunks that reads handed to it, see cache_settle_reads. Then writes back
/// the dirty entries, the oldest first: all of them for a flush,
/// a FUA write or a suspend, and otherwise those older than CACHE_AGE_MS and
/// as many as keep CACHE_STOP_FREE entries free or on their way to it. A flush
/// tries the failed entries again, and writes the trailing copies of the
/// metadata after the lower device has flushed, see cache_sync; so does the
/// worker when too many metadata areas are pinned. Then it schedules itself
/// for the next entry to come of age.
///
/// Once the sync of a barrier or of crowded areas fails, the lower device has
/// failed to flush, and the worker stops at its level: the entries it picked
/// and has not written back yet fail without I/O and keep their data, as
/// after a failed write back, so that the flushes fail and a flush tries them
/// again. The next pass of the worker tries the lower device again.
///
/// It runs on an ordered workqueue of its own, never in transform_wq, so it may
/// wait for jobs, for places among the parts in flight and for reads in flight:
/// their completions run there.
void cache_worker(struct work_struct *work)
{
    struct cache *cache = container_of(to_delayed_work(work), struct cache, worker);
    struct cache_entry *entry;
    struct cache_entry *next;
    struct bio_list flushes;
    struct bio_list discards;
    LIST_HEAD(picked);
    unsigned int abandoned = 0;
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
    spin_unlock(&cache->lock);

    list_for_each_entry_safe(entry, next, &picked, list)
    {
        list_del_init(&entry->list);
        if (!r)
            r = cache_crowded_flush(cache);
        if (!r)
            r = cache_write_back_entry(cache, entry);
        else
            cache_abandon_entry(cache, entry);
        if (r)
            abandoned++;
    }
    if (abandoned)
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, "write back stopped: the lower device failed to flush, err=%d, %u chunks kept in RAM\n",
                            r, abandoned);

    if (!bio_list_empty(&flushes))
        cache_complete_flushes(cache, &flushes);

    spin_lock(&cache->lock);
    if (!cache->suspended && !list_empty(&cache->dirty))
    {
        unsigned long due;

        entry = list_first_entry(&cache->dirty, struct cache_entry, list);
        due = entry->dirtied + msecs_to_jiffies(CACHE_AGE_MS);
        queue_delayed_work(cache->wq, &cache->worker,
                           time_after(due, jiffies) ? due - jiffies : 0);
    }
    spin_unlock(&cache->lock);
}

/// @brief Allocates the table of jobs and puts every job on the free list
/// @details Expected execution context - cache_create, may sleep.
/// @return 0, or -ENOMEM
int cache_alloc_jobs(struct cache *cache)
{
    cache->job_table = kvcalloc(CACHE_JOBS, sizeof(*cache->job_table), GFP_KERNEL);
    if (!cache->job_table)
        return -ENOMEM;

    for (unsigned int i = 0; i < CACHE_JOBS; i++)
    {
        struct cache_job *job = &cache->job_table[i];

        INIT_WORK(&job->submit_work, cache_job_submit);
        INIT_WORK(&job->end_work, cache_job_end);
        list_add_tail(&job->list, &cache->free_jobs);
    }

    return 0;
}
