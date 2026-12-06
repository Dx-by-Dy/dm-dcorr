#ifndef DM_DCORR_H
#define DM_DCORR_H

#include <linux/device-mapper.h>
#include <linux/list.h>
#include <linux/semaphore.h>
#include <linux/types.h>
#include <linux/workqueue.h>

#include "log.h"
#include "pools.h"
#include "stats.h"
#include "superblock.h"

struct cache;
struct metadata_cache;
struct written_map;
struct stripe_log;

/// @brief The size of the pool of the parity of new data by default, in MiB (D39)
#define DCORR_NEW_PARITY_MB 8

/// @brief The largest size of the pool of the parity of new data, in MiB
#define DCORR_NEW_PARITY_MB_MAX 1024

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

    /// @brief The bitmap of dirty stripes, the log of the stripes whose parity may not match their data
    struct stripe_log *log;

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

    /// @brief Groups under guard: a bit each, set by the first error of the group, see dcorr_error (D39, point 5)
    /// @details
    /// No member of a stripe of a group under guard is deferred, until the table
    /// goes: a resume keeps them. Set from any context with set_bit, read with
    /// test_bit.
    unsigned long *guarded;

    /// @brief Bit 0 is set once a group goes under guard or D is lowered, so that the worker catches up first the
    /// stripes that may no longer keep their deferred members, see cache_catch_up_first
    /// @details Set after the change it tells of, test_and_clear_bit by the worker before it reads it.
    unsigned long catch_up_first;

    /// @brief Raises the device mapper event of the first error, from process context
    struct work_struct event_work;

    /// @brief The rate limits of the messages of the device, one per place in the code, see dcorr_ratelimit
    struct ratelimit_state limits[DCORR_LIMIT_COUNT];

    /// @brief D of deferred parity (D39): the data members of a stripe that may be written without its parity
    /// @details From 0 to the parity columns, set by the table and by dmsetup message with xchg; read with READ_ONCE.
    unsigned int defer_parity;

    /// @brief The size of the pool of the parity of new data, in MiB, set by the table (D39)
    unsigned int new_parity_mb;

    /// @brief The number of the table in the events of the trace (D40), counted by the module from 1
    unsigned int trace_id;
};

#endif
