#include "dm-dcorr.h"
#include "read.h"
#include "data_crc.h"
#include "log.h"
#include "waits.h"

/// @brief Checks the CRCs of the data read against both copies of the entry of the chunk
/// @details
/// Computes the CRC of each data sector of the bio, see data_crc_bio, and
/// compares it with both copies of the entry of the chunk: a sector passes if
/// it matches either, but a fresh one, written back since the last sync, only
/// if it matches the leading copy, which holds the CRC of what that write back
/// put below; the trailing copy may still accept the data before a write the
/// drive lost or a refused flush dropped (D51). Every sector of the bio is checked, so that
/// crc_mismatches counts the damaged sectors, not the reads. On a mismatch,
/// sets the status of the read and logs the first damaged sector and how many
/// there are. A sector that matched only the leading copy hands the chunk to
/// the worker to settle, see cache_queue_settle, unless the chunk was written
/// back since the last flush: the next sync writes its trailing copy.
///
/// Expected execution context - process.
static void lower_read_check(struct lower_read *read)
{
    const struct metadata_entry *lead = &read->md[METADATA_LEAD];
    const struct metadata_entry *trail = &read->md[METADATA_TRAIL];
    __le64 crc[DCORR_CHUNK_SECTORS];
    unsigned int mismatches = 0;
    sector_t first_mismatch = 0;
    bool lead_only = false;

    DCORR_DEBUG("read=%p first_sector=%u nr_sectors=%u\n", read, read->first_sector, read->nr_sectors);

    data_crc_bio(read->dc->sb.salt_crc, read->sector, read->bio, read->saved_iter, crc);

    for (unsigned int i = 0; i < read->nr_sectors; i++)
    {
        unsigned int sector_idx = read->first_sector + i;
        bool lead_ok = lead->crc[sector_idx] == crc[i];
        bool trail_ok = !(read->fresh & BIT(sector_idx)) && trail->crc[sector_idx] == crc[i];

        DCORR_DEBUG("sector=%llu, sector_idx=%u, lead_crc=%llu, trail_crc=%llu, computed_crc=%llu\n",
                    (unsigned long long)(read->sector + i),
                    sector_idx,
                    (unsigned long long)le64_to_cpu(lead->crc[sector_idx]),
                    (unsigned long long)le64_to_cpu(trail->crc[sector_idx]),
                    (unsigned long long)le64_to_cpu(crc[i]));

        if (!lead_ok && !trail_ok)
        {
            if (!mismatches)
                first_mismatch = read->sector + i;
            mismatches++;
        }
        if (lead_ok && !trail_ok)
            lead_only = true;
    }

    if (lead_only && !read->written)
        cache_queue_settle(read->dc->cache, read->node.slot);

    if (mismatches)
    {
        const struct dcorr_layout *layout = &read->dc->sb.layout;

        atomic64_add(mismatches, &read->dc->stats.crc_mismatches);
        dcorr_error(read->dc->ti, layout_slot_group(&read->dc->sb.layout, read->node.slot));
        DCORR_DEV_ERR_LIMIT(read->dc->ti, DCORR_LIMIT_CRC_MISMATCH, "CRC mismatch in %u of %u sectors read at sector %llu (lower sector %llu), the first at sector %llu (lower sector %llu)\n",
                            mismatches, read->nr_sectors, (unsigned long long)read->sector,
                            (unsigned long long)layout_data_sector(layout, read->sector),
                            (unsigned long long)first_mismatch,
                            (unsigned long long)layout_data_sector(layout, first_mismatch));

        read->status = BLK_STS_IOERR;
        read->mismatched = true;
    }
}

/// @brief Copies the sectors of a read from a chunk into its bio
/// @param chunk The data of the whole chunk of the read
void lower_read_fill(struct lower_read *read, const u8 *chunk)
{
    unsigned int offset = read->first_sector << SECTOR_SHIFT;
    struct bvec_iter iter;
    struct bio_vec bv;

    __bio_for_each_segment(bv, read->bio, iter, read->saved_iter)
    {
        memcpy_to_bvec(&bv, chunk + offset);
        offset += bv.bv_len;
    }
}

/// @brief Hands the bio of a read back to device mapper with a status
/// @details This frees the read, as it lives in the per-bio data of its bio.
void lower_read_end(struct lower_read *read, blk_status_t status)
{
    struct bio *bio = read->bio;

    bio->bi_end_io = read->orig_end_io;
    bio->bi_status = status;
    bio_endio(bio);
}

/// @brief Ends a lower read
/// @details
/// Called when the bio completes, or at once by lower_read_submit when the read
/// failed before any I/O. Leaves the tree of reads of the cache and on a
/// successful read checks the CRCs, see lower_read_check; a failed one is
/// logged here, as the name of the device cannot be looked up in the completion
/// of the bio.
///
/// Then gives back the place of the read among the reads and jobs in flight.
/// A read with an erasure, a sector that failed its CRC or a read that failed
/// on the lower device, goes to the worker, which rebuilds it from the other
/// members of its stripe and completes it (D42); any other is handed back to
/// device mapper with its status, see lower_read_end.
///
/// Expected execution context - process, a worker of io_wq.
static void lower_read_complete(struct work_struct *work)
{
    struct lower_read *read = container_of(work, struct lower_read, complete_work);

    DCORR_DEBUG("read=%p\n", read);

    cache_read_done(read->dc->cache, &read->node);
    if (!read->status)
        lower_read_check(read);
    else if (read->read_failed)
        DCORR_DEV_ERR_LIMIT(read->dc->ti, DCORR_LIMIT_READ_FAILED, "read at sector %llu (lower sector %llu, %u sectors) failed on the lower device, status=%d\n",
                            (unsigned long long)read->sector,
                            (unsigned long long)layout_data_sector(&read->dc->sb.layout, read->sector),
                            read->nr_sectors, read->status);

    up(&read->dc->in_flight);

    if (read->read_failed || read->mismatched)
        cache_queue_rebuild(read->dc->cache, read);
    else
        lower_read_end(read, read->status);
}

/// @brief Submits the bio of a lower read
/// @details
/// Runs from io_wq once. A read whose metadata block did not read completes at
/// once, without I/O.
///
/// Expected execution context - process, a worker of io_wq.
static void lower_read_submit(struct work_struct *work)
{
    struct lower_read *read = container_of(work, struct lower_read, submit_work);

    DCORR_DEBUG("read=%p\n", read);

    if (read->status)
    {
        lower_read_complete(&read->complete_work);
        return;
    }

    submit_bio_noacct(read->bio);
}

/// @brief The work that completes a read: lower_read_complete as a section of the completion path, see waits.h
/// @details The read is freed by then, and the cookie lives on the stack.
static void lower_read_complete_work(struct work_struct *work)
{
    bool cookie = dcorr_completion_begin();

    lower_read_complete(work);
    dcorr_completion_end(cookie);
}

/// @brief The work that sends a read: lower_read_submit as a section of the completion path, see waits.h
static void lower_read_submit_work(struct work_struct *work)
{
    bool cookie = dcorr_completion_begin();

    lower_read_submit(work);
    dcorr_completion_end(cookie);
}

/// @brief Completion of the bio of a lower read
/// @details
/// On error, records the status in the read and counts it; it is logged by
/// lower_read_complete, which runs next.
///
/// Expected execution context - softirq.
static void lower_read_end_io(struct bio *bio)
{
    struct lower_read *read = bio->bi_private;

    DCORR_DEBUG("bio=%p, status=%d, sector=%llu\n", bio, bio->bi_status, (unsigned long long)bio->bi_iter.bi_sector);

    if (bio->bi_status != BLK_STS_OK)
    {
        WRITE_ONCE(read->status, bio->bi_status);
        read->read_failed = true;
        atomic64_inc(&read->dc->stats.read_errors);
        dcorr_error(read->dc->ti, layout_slot_group(&read->dc->sb.layout, read->node.slot));
    }

    queue_work(read->dc->io_wq, &read->complete_work);
}

/// @brief Sets up a lower read and sends its bio to the lower device
/// @details
/// Copies both entries of the chunk from the metadata cache, which reads the
/// metadata area of the region first if it is not in RAM, and saves the
/// iterator of the bio for the check of the CRCs. Redirects bio to the physical
/// sector on the lower device, and its completion to lower_read_end_io.
///
/// Expected execution context - dcorr_map, may sleep while the metadata area of
/// its region is read, see metadata_get. Never fails to allocate.
/// @param read The per-bio data of bio, its node put into the tree of reads by cache_read
/// @param bio  Read within one chunk, bi_sector relative to the start of the target
/// @param dc   The context of the target
void lower_read_init(struct lower_read *read, struct bio *bio, struct dcorr_ctx *dc)
{
    DCORR_DEBUG("read=%p, bio=%p\n", read, bio);

    read->sector = bio->bi_iter.bi_sector;
    read->dc = dc;
    read->bio = bio;
    read->read_failed = false;
    read->mismatched = false;
    read->first_sector = (u8)(read->sector % DCORR_CHUNK_SECTORS);
    read->nr_sectors = bio_sectors(bio);
    read->status = metadata_copy_entries(dc->metadata, read->node.slot, read->md, &read->written, NULL, &read->fresh);
    read->saved_iter = bio->bi_iter;

    INIT_WORK(&read->submit_work, lower_read_submit_work);
    INIT_WORK(&read->complete_work, lower_read_complete_work);

    read->orig_end_io = bio->bi_end_io;
    bio->bi_end_io = lower_read_end_io;
    bio->bi_private = read;
    bio->bi_iter.bi_sector = layout_data_sector(&dc->sb.layout, bio->bi_iter.bi_sector);
    bio_set_dev(bio, dc->lower->bdev);

    DCORR_DEBUG_BIO(bio);
}
