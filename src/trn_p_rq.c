#include "dm-dcorr.h"
#include "trn_p_rq.h"
#include "log.h"

/// @brief Function completing the structure lifecycle
/// @details
/// Called when the data bio completes, or at once by submit_work when the
/// part failed before any I/O.
///
/// TRANSFORM_READ: leaves the tree of reads of the cache and on a successful
/// read verifies the CRCs with check_crc; a failed one is logged here, as the
/// name of the device cannot be looked up in the completion of the bio.
///
/// Finally gives back the place of the part among the parts in flight, and
/// hands bio back to device mapper with the status of the part.
/// This frees the part, as it lives in the per-bio data of bio.
///
/// Expected execution context - process.
/// @param work Pointer to work_struct embedded in part->complete_work
static void complete_work(struct work_struct *work)
{
    struct trn_p_rq *part = container_of(work, struct trn_p_rq, complete_work);
    struct bio *bio = part->bio;

    DCORR_DEBUG("part=%p, type=%d, index=%lu\n", part, part->type, part->index);

    switch (part->type)
    {
    case TRANSFORM_READ:
        cache_read_done(part->dc->cache, &part->lower_read);
        if (!part->status)
            check_crc(&part->meta.read);
        else if (part->read_failed)
            DCORR_DEV_ERR_LIMIT(part->dc->ti, "read at sector %llu (%u sectors) failed on the lower device, status=%d\n",
                                (unsigned long long)part->sector, part->meta.read.nr_sectors, part->status);
        break;
    }

    up(&part->dc->parts_in_flight);

    bio->bi_end_io = part->orig_end_io;
    bio->bi_status = part->status;
    bio_endio(bio);
}

/// @brief Work handler: submits bio to device
/// @details
/// Runs from transform_wq once. A part whose metadata sector did not read
/// completes at once, without I/O; otherwise the read submits its data bio.
///
/// Expected execution context - process.
/// @param work Pointer to work_struct embedded in part->submit_work
static void submit_work(struct work_struct *work)
{
    struct trn_p_rq *part = container_of(work, struct trn_p_rq, submit_work);

    DCORR_DEBUG("part=%p type=%d, index=%lu\n", part, part->type, part->index);

    if (part->status)
    {
        complete_work(&part->complete_work);
        return;
    }

    submit_bio_noacct(part->bio);
}

/// @brief Initializes struct trn_p_rq and prepares bio for the lower device
/// @details
/// Initializes fields and the metadata structure depending on transformation
/// type. A read copies the entry of its chunk from the metadata cache here.
///
/// Initializes save_iter field of meta for TRANSFORM_READ.
///
/// Redirects bio to the physical sector on the lower device, and its
/// completion to trn_p_rq_end_io.
///
/// Expected execution context - process. A read may sleep while the metadata
/// area of its region is read, see metadata_get. Never fails to allocate.
/// @param part   Structure to initialize, the per-bio data of bio
/// @param bio    Bio with chunk data, bi_sector relative to the start of the target
/// @param dc     The context of the target
/// @param type   Transformation type, TRANSFORM_READ
void trn_p_rq_init(struct trn_p_rq *part,
                   struct bio *bio,
                   struct dcorr_ctx *dc,
                   enum trn_p_type type)
{
    DCORR_DEBUG("part=%p, bio=%p, type=%d\n", part, bio, type);

    part->sector = bio->bi_iter.bi_sector;
    part->index = layout_slot_start(&dc->sb.layout, bio->bi_iter.bi_sector);
    part->dc = dc;
    part->bio = bio;
    part->type = type;
    part->read_failed = false;

    switch (part->type)
    {
    case TRANSFORM_READ:
        part->status = trn_mr_rq_init(&part->meta.read, part, dc);
        part->meta.read.saved_iter = bio->bi_iter;
        break;
    }

    INIT_WORK(&part->submit_work, submit_work);
    INIT_WORK(&part->complete_work, complete_work);

    part->orig_end_io = bio->bi_end_io;
    bio->bi_end_io = trn_p_rq_end_io;
    bio->bi_private = part;
    bio->bi_iter.bi_sector = layout_data_sector(&dc->sb.layout, bio->bi_iter.bi_sector);
    bio_set_dev(bio, dc->lower->bdev);

    DCORR_DEBUG("part=%p type=%d, index=%lu\n", part, part->type, part->index);
    DCORR_DEBUG_BIO(bio);
}

/// @brief Handler for completion of the data bio
/// @details
/// On bio error, captures status in the part, then starts complete_work. A
/// failed read is counted here, and logged by complete_work.
///
/// Expected execution context - softirq.
/// @param bio Completed bio
void trn_p_rq_end_io(struct bio *bio)
{
    struct trn_p_rq *part = bio->bi_private;

    DCORR_DEBUG("bio=%p, status=%d, sector=%llu\n", bio, bio->bi_status, (unsigned long long)bio->bi_iter.bi_sector);

    if (bio->bi_status != BLK_STS_OK)
    {
        WRITE_ONCE(part->status, bio->bi_status);
        if (part->type == TRANSFORM_READ)
        {
            part->read_failed = true;
            atomic64_inc(&part->dc->stats.read_errors);
            dcorr_error(part->dc->ti);
        }
    }

    queue_work(part->dc->transform_wq, &part->complete_work);
}
