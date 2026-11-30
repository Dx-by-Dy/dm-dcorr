#ifndef CACHE_INTERNAL_H
#define CACHE_INTERNAL_H

// What the files of the cache share: cache.c, writeback.c and sync.c

#include <linux/bio.h>
#include <linux/blkdev.h>
#include <linux/list.h>
#include <linux/rbtree.h>
#include <linux/spinlock.h>
#include <linux/wait.h>
#include <linux/workqueue.h>

#include "cache.h"
#include "events.h"
#include "layout.h"
#include "stats.h"

/// @brief Size of the data the cache holds, allocated whole in dcorr_ctr
#define CACHE_SIZE_BYTES (64UL << 20)

/// @brief Number of entries, one chunk of data each
#define CACHE_ENTRIES (CACHE_SIZE_BYTES / (DCORR_CHUNK_SECTORS * SECTOR_SIZE))

/// @brief Write back starts when this share of the entries is in use
#define CACHE_START_PERCENT 50

/// @brief Write back goes on until no more than this share would stay in use
#define CACHE_STOP_PERCENT 45

/// @brief Dirty data older than this is written back without waiting for a flush
#define CACHE_AGE_MS 1000

/// @brief Number of write back jobs, so of lower writes of the cache, in flight at once
#define CACHE_JOBS 256

/// @brief Chunks that reads may hand to the worker to settle before it runs, see cache_queue_settle
#define CACHE_SETTLES 64

/// @brief Most chunks a street may touch, so the segments of the data bio of a job
#define CACHE_STREET_CHUNKS 128

/// @brief Most pages the leading metadata sectors of a street lie on, so the segments of its metadata bio
#define CACHE_STREET_META_PAGES \
    (DIV_ROUND_UP((CACHE_STREET_CHUNKS / DCORR_CHUNKS_PER_METADATA_SECTOR + 1) * SECTOR_SIZE, PAGE_SIZE) + 1)

/// @brief Free entries below which the worker writes back under pressure
#define CACHE_START_FREE (CACHE_ENTRIES * (100 - CACHE_START_PERCENT) / 100)

/// @brief Free entries, counting those under write back, that end the pressure
#define CACHE_STOP_FREE (CACHE_ENTRIES * (100 - CACHE_STOP_PERCENT) / 100)

struct dcorr_ctx;
struct cache_job;

/// @brief State of a cache entry
enum cache_state
{
    /// @brief On the free list, not in the tree
    CACHE_FREE,

    /// @brief Holds data not yet written back, on the dirty list in order of age
    CACHE_DIRTY,

    /// @brief Its data is being written back; writes to it and reads of its clean sectors wait,
    /// reads of its dirty sectors still use it
    CACHE_WRITING,

    /// @brief Its write back failed; the data stays, and a flush retries it
    CACHE_FAILED,
};

/// @brief One chunk of data in the cache
/// @details
/// The page holds the data sectors of the chunk at their place in the chunk.
/// Only the sectors in mask hold data written from above; the others were
/// never read, so the lower device has their contents. Protected by the lock
/// of the cache.
struct cache_entry
{
    /// @brief Node in the tree of the cache, ordered by chunk, while not CACHE_FREE
    struct rb_node node;

    /// @brief Node in the free, dirty or failed list; empty while CACHE_WRITING
    struct list_head list;

    /// @brief Number of the chunk: its first logical sector divided by DCORR_CHUNK_SECTORS
    sector_t chunk;

    /// @brief Time in jiffies when the entry became dirty
    unsigned long dirtied;

    /// @brief The data of the chunk
    struct page *page;

    /// @brief Bit i is set if sector i of the chunk holds data written from above
    u8 mask;

    /// @brief Write back jobs of the entry not yet done: the streets it is in
    u8 jobs;

    /// @brief Its bit in the bitmap of written chunks was clear when the write back took it, so it is written whole
    bool unwritten;

    /// @brief Made ready for this write back, at its first street, see cache_prepare_street
    bool prepared;

    /// @brief State of the entry
    enum cache_state state;

    /// @brief First error of the jobs of the current write back
    blk_status_t status;
};

/// @brief Write back cache of a device
/// @details
/// Writes are copied into entries and complete at once; a worker writes them
/// back to the lower device. Everything that can be needed on the I/O path is
/// allocated in cache_create.
///
/// The spinlock protects the trees, the lists, the counters and the entries.
/// It is held only for a lookup and a copy of at most one chunk, never across
/// I/O or a wait. Whoever has to wait (dcorr_map for an entry, the worker for a
/// job) records events, drops the lock and waits for events to change.
struct cache
{
    /// @brief Protects everything below but the counters of waits
    spinlock_t lock;

    /// @brief Entries that are not free, by chunk
    struct rb_root tree;

    /// @brief Reads of the lower device in flight, struct cache_read_node by chunk
    struct rb_root reads;

    /// @brief Write back jobs in flight, at most one per metadata sector, by the number of the sector
    struct rb_root sectors;

    /// @brief Free entries
    struct list_head free;

    /// @brief Dirty entries, the oldest first
    struct list_head dirty;

    /// @brief Entries whose write back failed
    struct list_head failed;

    /// @brief Free write back jobs
    struct list_head free_jobs;

    unsigned long nr_free;
    unsigned long nr_dirty;
    unsigned long nr_writing;
    unsigned long nr_failed;

    /// @brief Write back jobs in flight, the queued ones among them
    unsigned int nr_jobs;

    /// @brief Flushes and FUA writes waiting for the worker
    struct bio_list flushes;

    /// @brief Discards waiting for the worker, see cache_discard
    struct bio_list discards;

    /// @brief Changes whenever a discard clears a bit of the bitmap of written chunks
    /// @details Changed and read only by the worker, or in postsuspend once it is cancelled.
    u64 clears;

    /// @brief The value of clears the last sync made durable, see cache_prepare_metadata
    u64 synced_clears;

    /// @brief The worker waits for the reads in flight on chunks a discard cleared, see cache_clear_region
    bool discard_waits;

    /// @brief Chunks that reads found settled in the leading copy only, for the worker to settle
    sector_t settles[CACHE_SETTLES];

    /// @brief How many of settles are in use
    unsigned int nr_settles;

    /// @brief The lower device has flushed since the table was created, see cache_flush_lower
    /// @details Changed and read only by the worker, or in postsuspend once it is cancelled.
    bool lower_flushed;

    /// @brief The worker writes back everything dirty, set during a suspend
    bool write_all;

    /// @brief The device is suspended: the worker does not schedule itself
    bool suspended;

    /// @brief An event whenever an entry or a job is given back or changes state, and when a
    /// read of a chunk under write back completes; the waits for no write back in flight are on its
    /// queue too
    struct dcorr_events events;

    /// @brief CACHE_ENTRIES entries
    struct cache_entry *entries;

    /// @brief CACHE_JOBS jobs
    struct cache_job *job_table;

    /// @brief DCORR_REGION_CHUNKS places where the worker gathers the chunks of streets, see cache_gather
    struct cache_entry **gather;

    /// @brief The masks of the gathered chunks, taken when they are gathered, see cache_next_street
    u8 *gather_masks;

    /// @brief Most sectors of a street: max_sectors of the lower device, at most CACHE_STREET_CHUNKS chunks
    unsigned int street_sectors;

    /// @brief Ordered workqueue of the worker, separate from the completions
    struct workqueue_struct *wq;

    /// @brief The worker: write back by age and pressure, flushes, suspend
    struct delayed_work worker;

    /// @brief The context of the target, for the lower device and the places in flight
    struct dcorr_ctx *dc;

    /// @brief The counters of the device, owned by its context
    struct dcorr_stats *stats;
};

/// @brief Mask of a run of sectors of a chunk
static inline u8 sector_mask(unsigned int first, unsigned int sectors)
{
    return (u8)(((1U << sectors) - 1) << first);
}

/// @brief Length of the run of sectors from first that are all in mask, or all not in it
/// @param mask    Mask of the entry
/// @param first   First sector of the run, within the chunk
/// @param sectors Most sectors the run may have
/// @param set     Whether the run is of sectors in mask
static inline unsigned int run_length(u8 mask, unsigned int first, unsigned int sectors, bool set)
{
    unsigned int n = 0;

    while (n < sectors && !!(mask & BIT(first + n)) == set)
        n++;

    return n;
}

/// @brief Order of two chunks or metadata sectors, for the trees of the cache
static inline int cache_cmp(sector_t a, sector_t b)
{
    return a < b ? -1 : a > b;
}

/// @brief Records that waiters may go on; the lock must be held, wake them after dropping it
static inline void cache_event(struct cache *cache)
{
    dcorr_event(&cache->events);
}

/// @brief Waits for the next event of the cache; called with the lock held, returns with it held
static inline void cache_wait(struct cache *cache)
{
    dcorr_events_wait(&cache->events, &cache->lock);
}

/// @brief Waits, without the lock, until a condition on the counters of the cache holds
/// @details
/// The completion of a job lowers nr_jobs and nr_writing, and sets the bit of
/// its chunk in the bitmap of written chunks, in one hold of the lock: the
/// condition can hold before that hold ends. So the lock is taken once after
/// the wait, and whoever goes on after it, a sync above all, sees all that
/// the completions did. By reading: no test catches the window.
#define cache_wait_until(cache, condition)                    \
    do                                                        \
    {                                                         \
        wait_event((cache)->events.wait, condition);          \
        spin_lock(&(cache)->lock);                            \
        spin_unlock(&(cache)->lock);                          \
    } while (0)

/// @brief Runs the worker now
static inline void cache_kick(struct cache *cache)
{
    mod_delayed_work(cache->wq, &cache->worker, 0);
}

/// @brief Runs the worker once the oldest dirty entry is old enough, unless it is due sooner
static inline void cache_schedule(struct cache *cache)
{
    queue_delayed_work(cache->wq, &cache->worker, msecs_to_jiffies(CACHE_AGE_MS));
}

// cache.c
struct cache_entry *cache_find(struct cache *cache, sector_t chunk);
bool cache_reads_on(struct cache *cache, sector_t chunk);
void cache_retry_failed(struct cache *cache);
void cache_discard_bios(struct cache *cache, struct bio_list *discards);

// writeback.c
int cache_alloc_jobs(struct cache *cache);
void cache_worker(struct work_struct *work);

// sync.c
int cache_flush_before_settle(struct cache *cache);
int cache_sync(struct cache *cache, struct bio_list *flushes, bool failed);
void cache_complete_flushes(struct cache *cache, struct bio_list *flushes);
int cache_crowded_flush(struct cache *cache);

#endif
