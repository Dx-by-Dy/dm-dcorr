#include "dm-dcorr.h"
#include "trn_mr_rq.h"
#include "trn_p_rq.h"
#include "log.h"
#include "data_crc.h"

/// @brief Initializes struct trn_mr_rq
/// @details
/// Copies both entries of the chunk from the metadata cache, which reads the
/// metadata area of the region first if it is not in RAM.
///
/// Expected execution context - dcorr_map, may sleep: waits for the metadata
/// area of the region, see metadata_get, and never fails to allocate.
/// @param meta   Structure to initialize, inside part
/// @param part   Parent struct trn_p_rq for chunk transformation
/// @param dc     The context of the target
/// @return BLK_STS_OK, or BLK_STS_IOERR if the metadata sector of the chunk does not read in either copy
blk_status_t trn_mr_rq_init(struct trn_mr_rq *meta,
                            struct trn_p_rq *part,
                            struct dcorr_ctx *dc)
{
    DCORR_DEBUG("part=%p bio_sector=%llu\n", part, (unsigned long long)part->bio->bi_iter.bi_sector);

    meta->first_sector = (u8)(part->sector % DCORR_CHUNK_SECTORS);
    meta->nr_sectors = bio_sectors(part->bio);
    meta->part = part;

    DCORR_DEBUG("meta=%p first_sector=%u nr_sectors=%u\n",
                meta, meta->first_sector, meta->nr_sectors);

    return metadata_copy_entries(dc->metadata, part->sector, meta->md, &meta->written);
}

/// @brief Verifies CRC of read data against chunk metadata
/// @details
/// Runs as work in the transform_wq after successful completion
/// of the bio reading the data, completed via trn_p_rq_end_io.
///
/// Computes the CRC of each data sector of the bio, see data_crc_bio, and
/// compares it with both copies of the entry of the chunk: a sector passes if
/// it matches either. Every sector of the bio is checked, so that
/// crc_mismatches counts the damaged sectors, not the reads. On a mismatch,
/// sets the status of the part and logs the first damaged sector and how many
/// there are. A sector that matched only the leading copy hands the chunk to
/// the worker to settle, see cache_queue_settle, unless the chunk was written
/// back since the last flush: the next sync writes its trailing copy.
///
/// Expected execution context - process.
/// @param meta Metadata transformation structure
void check_crc(struct trn_mr_rq *meta)
{
    struct trn_p_rq *part = meta->part;

    DCORR_DEBUG("part=%p first_sector=%u nr_sectors=%u\n",
                part, meta->first_sector, meta->nr_sectors);

    const struct metadata_entry *lead = &meta->md[METADATA_LEAD];
    const struct metadata_entry *trail = &meta->md[METADATA_TRAIL];
    __le64 crc[DCORR_CHUNK_SECTORS];
    unsigned int mismatches = 0;
    sector_t first_mismatch = 0;
    bool lead_only = false;

    data_crc_bio(part->dc->sb.salt_crc, part->sector, part->bio, meta->saved_iter, crc);

    for (unsigned int i = 0; i < meta->nr_sectors; i++)
    {
        unsigned int sector_idx = meta->first_sector + i;
        bool lead_ok = lead->crc[sector_idx] == crc[i];
        bool trail_ok = trail->crc[sector_idx] == crc[i];

        DCORR_DEBUG("sector=%llu, sector_idx=%u, lead_crc=%llu, trail_crc=%llu, computed_crc=%llu\n",
                    (unsigned long long)(part->sector + i),
                    sector_idx,
                    (unsigned long long)le64_to_cpu(lead->crc[sector_idx]),
                    (unsigned long long)le64_to_cpu(trail->crc[sector_idx]),
                    (unsigned long long)le64_to_cpu(crc[i]));

        if (!lead_ok && !trail_ok)
        {
            if (!mismatches)
                first_mismatch = part->sector + i;
            mismatches++;
        }
        if (lead_ok && !trail_ok)
            lead_only = true;
    }

    if (lead_only && !meta->written)
        cache_queue_settle(part->dc->cache, part->sector / DCORR_CHUNK_SECTORS);

    if (mismatches)
    {
        atomic64_add(mismatches, &part->dc->stats.crc_mismatches);
        dcorr_error(part->dc->ti);
        DCORR_DEV_ERR_LIMIT(part->dc->ti, "CRC mismatch in %u of %u sectors read at sector %llu, the first at sector %llu\n",
                            mismatches, meta->nr_sectors, (unsigned long long)part->sector,
                            (unsigned long long)first_mismatch);

        part->status = BLK_STS_IOERR;

        // Entry point for recovery after CRC mismatch
    }
}
