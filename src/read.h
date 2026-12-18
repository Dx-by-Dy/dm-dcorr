#ifndef READ_H
#define READ_H

#include <linux/bio.h>
#include <linux/workqueue.h>

#include "cache.h"
#include "layout.h"
#include "metadata.h"

struct dcorr_ctx;

/// @brief A read of the lower device, for a read from above that the cache does not serve
/// @details
/// Device mapper splits requests at chunk boundaries (ti->max_io_len), so each
/// bio passed to dcorr_map stays within one data chunk.
///
/// Lives in the per-bio data of that bio (ti->per_io_data_size), so it cannot
/// fail to allocate, and it is freed along with the bio: nothing may touch it
/// after bio_endio at the end of lower_read_complete. The entries of its chunk
/// are copied into it from the metadata cache, so nothing on the I/O path can
/// fail to allocate.
///
/// A lower read does not keep write backs of its chunk away by itself: the
/// cache does. It is in the tree of reads of the cache while in flight, and a
/// write back of the chunk waits for it.
///
/// Lifecycle:
///   1. lower_read_init     — copies the entries of the chunk, sends the bio below
///   2. lower_read_submit   — submits it to the lower device
///   3. lower_read_complete — checks the CRCs, completes the bio, or hands it to
///      the worker to rebuild, see cache_queue_rebuild, which completes it then
///
/// When the metadata block of the chunk did not read in either copy, the read
/// fails without any I/O: its CRCs are lost, so nothing would check a rebuild
/// (D42, point 6).
struct lower_read
{
    /// @brief Submits bio to the lower device, see lower_read_submit
    struct work_struct submit_work;

    /// @brief Leaves the tree of reads of the cache, checks the CRCs and completes bio, see lower_read_complete
    struct work_struct complete_work;

    /// @brief The context of the target
    struct dcorr_ctx *dc;

    /// @brief The bio passed to dcorr_map, sent to the lower device
    struct bio *bio;

    /// @brief bi_end_io of bio set by device mapper, restored to complete it
    bio_end_io_t *orig_end_io;

    /// @brief Status given to bio on completion
    /// @details An error of the lower device, a metadata block that did not read, or a CRC mismatch.
    blk_status_t status;

    /// @brief Logical sector where bio starts, relative to the start of the target
    sector_t sector;

    /// @brief The read in the tree of reads of the cache, see cache_read
    struct cache_read_node node;

    /// @brief In the reads the worker is to rebuild, see cache_queue_rebuild
    struct list_head rebuild;

    /// @brief bio failed on the lower device
    bool read_failed;

    /// @brief A sector of bio matched neither CRC of its chunk
    bool mismatched;

    /// @brief Index of the first sector of bio in its chunk
    u8 first_sector;

    /// @brief Number of sectors of bio
    u8 nr_sectors;

    /// @brief The fresh sectors of the chunk, written back since the last sync, see metadata_copy_entries (D51)
    u8 fresh;

    /// @brief The chunk was written back since the last flush of the lower device, see metadata_copy_entries
    bool written;

    /// @brief Copies of the entry of the chunk, by enum metadata_copy; a sector passes if it matches either, but a
    /// fresh one only the leading copy
    struct metadata_entry md[METADATA_COPIES];

    /// @brief bi_iter of bio before it is sent, as the lower device uses it up, for the check of the CRCs
    struct bvec_iter saved_iter;
};

void lower_read_init(struct lower_read *read, struct bio *bio, struct dcorr_ctx *dc);
void lower_read_fill(struct lower_read *read, const u8 *chunk);
void lower_read_end(struct lower_read *read, blk_status_t status);

#endif
