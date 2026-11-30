#ifndef DM_DCORR_H
#define DM_DCORR_H

#include <linux/device-mapper.h>
#include <linux/list.h>
#include <linux/semaphore.h>
#include <linux/types.h>
#include <linux/workqueue.h>

#include "log.h"
#include "stats.h"
#include "superblock.h"

/// @brief Number of lower reads and write back jobs that may be in flight at once
/// @details
/// A bio-based device has no request queue with tags, so without a limit the
/// submitters fill memory with reads and jobs. 4096 of them are 16 MiB of data,
/// far more than a disk queue of 256 requests takes, so ordinary load never
/// reaches it.
#define MAX_IN_FLIGHT 4096

struct cache;
struct metadata_cache;
struct written_map;

/// @brief The context of a target
/// @details
/// Created in dcorr_ctr and stored in ti->private. Holds everything the I/O
/// of the device needs: the lower device, the workqueue of the I/O, the
/// cache, the metadata cache, the bitmap of written chunks and the counters.
struct dcorr_ctx
{
    /// @brief Write back cache that every write goes through
    struct cache *cache;

    /// @brief The lower device
    struct dm_dev *lower;

    /// @brief The layout and the salt, from the superblock of the lower device
    struct superblock_info sb;

    /// @brief In the list of the targets of the module, by the UUID of their superblock, see dcorr_claim
    struct list_head claim;

    /// @brief Work queue where the lower reads and the write back jobs are submitted and completed
    struct workqueue_struct *io_wq;

    /// @brief Metadata areas of the regions kept in RAM
    struct metadata_cache *metadata;

    /// @brief The bitmap of written chunks, all of it in RAM
    struct written_map *written;

    /// @brief Free places for lower reads and write back jobs in flight, MAX_IN_FLIGHT at most
    /// @details Taken in dcorr_map for a read and by the worker for a job; given back in
    /// lower_read_complete before bio_endio, and in cache_job_end.
    struct semaphore in_flight;

    /// @brief The counters of dmsetup status
    struct dcorr_stats stats;

    /// @brief The target, for its name in the log and its table
    struct dm_target *ti;

    /// @brief Bit 0 is set by the first error of the device, see dcorr_error
    unsigned long errors_seen;

    /// @brief Raises the device mapper event of the first error, from process context
    struct work_struct event_work;

    /// @brief The rate limits of the messages of the device, one per place in the code, see dcorr_ratelimit
    struct ratelimit_state limits[DCORR_LIMIT_COUNT];
};

#endif
