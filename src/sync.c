#include <linux/blkdev.h>

#include "dm-dcorr.h"
#include "cache_internal.h"
#include "metadata.h"
#include "written.h"
#include "stripe_log.h"
#include "log.h"
#include "trace.h"

/// @brief Flushes the lower device, counting a failure
/// @return 0, or the error of the flush
static int cache_flush_lower(struct cache *cache)
{
    int r = blkdev_issue_flush(cache->dc->lower->bdev);

    trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_FLUSH, -1, -1, -1, -1, 0, 0, 0, !r);
    if (r)
    {
        atomic64_inc(&cache->stats->flush_errors);
        dcorr_error(cache->dc->ti, DCORR_ALL_GROUPS);
        return r;
    }
    return 0;
}

/// @brief Flushes the lower device at a resume, before the table reads anything, or shuts the table (D50)
/// @details
/// What a table reads may be only in the cache of the drive: written by an
/// earlier table before a restart of the host, or by this one before a suspend
/// whose sync failed. A settle, a write back or a bit of the log that took it
/// for durable would leave a chunk with no CRC of its data, or a stripe
/// written to unmarked, once the drive lost it. After this flush all of it is
/// durable.
///
/// A drive that refuses a flush may drop what it could not write and go on
/// without it, so the flush is sent again, CACHE_OPEN_FLUSHES times in all.
/// If all are refused, the table is shut until its next resume: it serves
/// reads, and writes nothing to the lower device, as what it reads may be gone
/// later. Requests that write fail in dcorr_map, the worker only rebuilds
/// reads, with nothing written in place, and a suspend does not sync.
///
/// Expected execution context - preresume, before anything is read; no request and no worker runs, may sleep.
void cache_open(struct cache *cache)
{
    unsigned int refused = 0;

    while (refused < CACHE_OPEN_FLUSHES && cache_flush_lower(cache))
        refused++;
    cache->shut = refused == CACHE_OPEN_FLUSHES;
    if (cache->shut)
        DCORR_DEV_ERR(cache->dc->ti, "the lower device refused %u flushes at the resume: the device only reads until it is suspended and resumed again\n",
                      refused);
    else if (refused)
        DCORR_DEV_WARN(cache->dc->ti, "the lower device refused %u flushes at the resume, the next one succeeded: it may have lost writes\n",
                       refused);
}

/// @brief Whether the table is shut: it writes nothing to the lower device, see cache_open
bool cache_shut(const struct cache *cache)
{
    return cache->shut;
}

/// @brief Whether the table writes nothing to the lower device: shut, or read only (D53)
/// @details
/// A table read only, loaded without the right to write, is what one loads to
/// look at a device without changing it. As a table shut, it settles nothing,
/// gives the reader what it rebuilds and writes it nowhere, and its suspend
/// does not sync; it marks the stripes of the log in RAM, so that a rebuild
/// there takes the rule of a stripe marked, but runs no resync, see
/// cache_resync_logged. Writes from above do not reach it, and a flush from
/// above goes to the lower device as it is, see dcorr_map.
bool cache_writes_nothing(const struct cache *cache)
{
    return cache->shut || cache->read_only;
}

/// @brief Flushes the lower device, writes the bitmap, completes the flushes from above, then writes the
/// trailing copies
/// @details
/// No write back job may be in flight, and none may start until it returns.
/// Once the lower device has flushed, the data written back is durable, and
/// the first copy of each block of the bitmap with new bits is written, then
/// the lower device is flushed again, see written_write_first: a bit on the
/// device means durable data, and the bits cleared before the sync are clear on
/// the device, as synced_clears records. The flushes from above complete then: with
/// BLK_STS_IOERR if failed is set, as a flush promises that nothing is left
/// only in RAM, or if a flush or a block of the bitmap failed. Then the
/// trailing copies of the metadata of the chunks written back before get the
/// CRCs of that durable data, the entries of the chunks discarded zeros or the
/// tombstone, and the tombstones of the stripes recomputed zeros, see
/// cache_tomb and cache_zero_tombs (D44), the other copies of the blocks of the bitmap are
/// written, and the lower device is flushed once more, so that both copies are
/// durable before a chunk is written back again; with nothing written there it
/// is not, so that a sync with nothing new leaves the lower device alone once
/// the flushes from above complete. With the trailing copies go the first
/// copies of the blocks of the log of dirty stripes whose bits were cleared, as
/// their stripes wait for nothing, see cache_clear_log; once that flush is done
/// their other copies are written with FUA, which the next change of the block
/// waits for, see stripe_log_write_second. If a flush before fails, no
/// trailing copy is written, as the data may not be on the device: the areas
/// stay pinned and their chunks marked as written since the last flush, so
/// that the next sync writes their trailing copies once the lower device
/// flushes again, and until then none of those chunks is written back. The
/// same if the last flush fails, as the trailing copies and the zeroed entries
/// may not be on the device then: the pin marks go only once it succeeds, see
/// metadata_unpin_synced (D52, point 3).
///
/// Expected execution context - the worker, or postsuspend once the worker is
/// cancelled; may sleep.
/// @param cache   The cache of the device
/// @param flushes Flush and FUA bios from above to complete, or NULL
/// @param failed  Whether chunks are left that failed to write back
/// @return 0, or the error of a flush of the lower device
int cache_sync(struct cache *cache, struct bio_list *flushes, bool failed)
{
    struct metadata_cache *metadata = cache->dc->metadata;
    struct written_map *written = cache->dc->written;
    struct stripe_log *log = cache->dc->log;
    u64 clears = cache->clears;
    unsigned int sent;
    blk_status_t status;
    struct bio *bio;
    int r;

    // The other copies of the log of the sync before, so that a flush from above leaves the log alone too
    stripe_log_wait(log);
    r = cache_flush_lower(cache);
    trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_SYNC_START, -1, -1, -1, -1, 0, 0, 0, !r);
    if (!r)
    {
        r = written_write_first(written);
        if (r > 0)
            r = cache_flush_lower(cache);
        else if (r < 0)
            DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_SYNC_BITMAP, "the bitmap of written chunks failed to write, err=%d\n",
                                r);
        trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_SYNC_BITS, -1, -1, -1, -1, 0, 0, 0, !r);
    }
    if (!r)
        cache->synced_clears = clears;
    status = failed ? BLK_STS_IOERR : errno_to_blk_status(r);
    while (flushes && (bio = bio_list_pop(flushes)))
    {
        bio->bi_status = status;
        bio_endio(bio);
    }

    if (r)
    {
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_SYNC_FLUSH, "lower flush or bitmap failed, err=%d, trailing metadata kept for the next sync\n",
                            r);
        written_abort(written);
        return r;
    }

    // The parity of the stripes written back and the bits of their members are durable now
    cache_clear_log(cache);

    sent = metadata_write_trails(metadata, cache_tomb, cache);
    sent += cache_zero_tombs(cache);
    sent += written_write_second(written);
    sent += stripe_log_write_first(log);
    trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_SYNC_CLEAR, -1, -1, -1, -1, 0, 0, 0, -1);
    if (!sent)
    {
        // Nothing to make durable: the pin marks go, as after a last flush that succeeds
        metadata_unpin_synced(metadata);
        stripe_log_trace_flushed(log, true);
        trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_SYNC_LOG, -1, -1, -1, -1, 0, 0, 0, -1);
        return 0;
    }

    r = cache_flush_lower(cache);
    stripe_log_trace_flushed(log, !r);
    trace_dcorr_table(cache->dc->trace_id, DCORR_TRACE_SYNC_LOG, -1, -1, -1, -1, 0, 0, 0, -1);
    if (r)
    {
        stripe_log_abort(log);
        DCORR_DEV_ERR_LIMIT(cache->dc->ti, DCORR_LIMIT_SYNC_TRAIL_FLUSH, "lower flush after the trailing metadata failed, err=%d, trailing metadata kept for the next sync\n",
                            r);
        return r;
    }
    metadata_unpin_synced(metadata);
    stripe_log_write_second(log);

    return 0;
}

/// @brief Waits for all write backs, then completes the flushes and FUA writes
/// @details
/// A flush succeeds only if no entry is left that failed to write back, no
/// write back failed since the worker took it, and the lower device flushed:
/// it promises that the data is on the device. A write from above over an
/// entry that failed takes it off the count of the failed ones, but its data
/// may be only in RAM when the flush completes, so the pass remembers the
/// failure itself, see cache->erred (finding 54).
void cache_complete_flushes(struct cache *cache, struct bio_list *flushes)
{
    bool failed;

    cache_wait_until(cache, !cache_peek_writing(cache));

    spin_lock(&cache->lock);
    failed = cache->nr_failed || cache->erred;
    spin_unlock(&cache->lock);

    cache_sync(cache, flushes, failed);
}

/// @brief Takes the pins off the metadata areas when too many are busy, before the next write back
/// @details
/// A write back holds the area of its chunk, and pins it when it completes,
/// until the trailing copy is written. So once half the areas are busy, the
/// worker waits for the jobs in flight and runs cache_sync, which unpins them
/// all; otherwise the areas could run out with the worker waiting for one. If
/// that sync fails, the pins stay, and the worker stops writing back. A table
/// shut pins nothing and does not sync.
/// @return 0, or the error of the sync
int cache_crowded_flush(struct cache *cache)
{
    if (cache_writes_nothing(cache) || !metadata_crowded(cache->dc->metadata))
        return 0;

    cache_wait_until(cache, !cache_peek_jobs(cache));
    atomic64_inc(&cache->stats->crowded_flushes);
    return cache_sync(cache, NULL, false);
}
