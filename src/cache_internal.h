#ifndef CACHE_INTERNAL_H
#define CACHE_INTERNAL_H

// What the files of the cache share: cache.c, writeback.c and sync.c

#include <linux/bio.h>
#include <linux/blkdev.h>
#include <linux/list.h>
#include <linux/mutex.h>
#include <linux/rbtree.h>
#include <linux/spinlock.h>
#include <linux/wait.h>
#include <linux/workqueue.h>

#include "cache.h"
#include "dm-dcorr.h"
#include "events.h"
#include "layout.h"
#include "pools.h"
#include "stats.h"
#include "trace.h"

/// @brief Write back starts when this share of the entries is in use
#define CACHE_START_PERCENT 50

/// @brief Write back goes on until no more than this share would stay in use
#define CACHE_STOP_PERCENT 45

/// @brief Dirty data older than this is written back without waiting for a flush
#define CACHE_AGE_MS 1000

/// @brief How often the flush of a resume is sent before the table is shut, see cache_open
/// @details A drive that fails to write a sector from its cache names it and goes on without it at the next flush.
#define CACHE_OPEN_FLUSHES 3

/// @brief Most chunks a street may touch, so the segments of the data bio of a job
#define CACHE_STREET_CHUNKS 128

/// @brief Most stripes one stripe operation computes, so the chunks it reads of a column at once
#define CACHE_STRIPE_BATCH CACHE_STREET_CHUNKS

/// @brief Most data columns of one stripe a stripe operation rebuilds that the trace follows, see struct cache_op_trace
#define CACHE_OP_REBUILDS 2

/// @brief Most pages the leading metadata blocks of a street lie on, so the segments of its metadata bio
#define CACHE_STREET_META_PAGES                                                                     \
    (DIV_ROUND_UP((CACHE_STREET_CHUNKS / DCORR_CHUNKS_PER_METADATA_BLOCK + 1) * DCORR_METADATA_BLOCK_SECTORS * \
                      SECTOR_SIZE,                                                                  \
                  PAGE_SIZE) +                                                                      \
     1)

/// @brief Free entries below which the worker writes back under pressure
#define CACHE_START_FREE (CACHE_ENTRIES * (100 - CACHE_START_PERCENT) / 100)

/// @brief Free entries, counting those under write back, that end the pressure
#define CACHE_STOP_FREE (CACHE_ENTRIES * (100 - CACHE_STOP_PERCENT) / 100)

struct dcorr_ctx;
struct cache_job;
struct new_parity;
struct new_parity_pool;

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

    /// @brief A parity entry in the tree with nothing to write back, kept for the deltas of the writes of data in
    /// flight on its stripe, see cache_parity_settle
    CACHE_CLEAN,
};

/// @brief One chunk of data in the cache
/// @details
/// The page holds the data sectors of the chunk at their place in the chunk.
/// Only the sectors in mask hold data written from above; the others were
/// never read, so the lower device has their contents. Protected by the lock
/// of the cache.
struct cache_entry
{
    /// @brief Node in the tree of the cache, ordered by slot number, while not CACHE_FREE
    struct rb_node node;

    /// @brief Node in the free, dirty or failed list; empty while CACHE_WRITING
    struct list_head list;

    /// @brief Slot number of the chunk, see layout_slot
    u64 slot;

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

    /// @brief Data: its delta is in the pending pages of the parity entries of its stripe, see
    /// cache_write_back_rmw
    bool rmw;

    /// @brief Parity: the page holds a whole parity, from a stripe operation, not a delta
    bool whole;

    /// @brief Parity: pending holds deltas not yet added to the page
    bool deltas;

    /// @brief Parity: the writes of data in flight whose delta is in pending; the delta is added once the last one
    /// has succeeded, see cache_parity_settle
    unsigned int writers;

    /// @brief Parity: the deltas of the writes of data in flight, by their coefficients; zero otherwise
    struct page *pending;

    /// @brief The event that starts its write back in the trace (D40), set by the kind of the write back, see
    /// cache_trace_start
    enum dcorr_trace_stripe trace_start;

    /// @brief Its write back reads first, an event of its own after trace_start, not emitted yet
    bool trace_read;

    /// @brief Where the trace of its write back is, see enum cache_trace_state
    u8 trace_state;
};

/// @brief The reads of the members of a stripe by a stripe operation, emitted once its parity is computed (D40)
struct cache_op_trace
{
    /// @brief The data columns read that passed their CRCs, bit c for column c, in the order of the columns
    u64 read;

    /// @brief The data columns among those whose read failed, rebuilt and written in place (D42, point 4)
    u64 rebuilt;

    /// @brief Those of the columns rebuilt whose write in place failed
    u64 unrepaired;

    /// @brief The other members the rebuild of each column rebuilt found erased, in the order of the columns, then
    /// those of the rebuild of the column bad, see struct cache_rebuild_result
    u64 others[CACHE_OP_REBUILDS + 1];

    /// @brief The data column whose read failed and could not be rebuilt, after those, or -1
    int bad;

    /// @brief The model cannot follow the stripe: a read that failed of the member the operation writes back, which
    /// the model has not, the rest of a chunk written back in part or a deferred member written again; more columns
    /// rebuilt than CACHE_OP_REBUILDS; or a rebuild the model cannot follow, see struct cache_rebuild_result
    bool outside;
};

/// @brief Where the trace of the write back of an entry is (D40)
enum cache_trace_state
{
    /// @brief Nothing emitted: given up before its first job, it marks its stripe, see cache_trace_end
    CACHE_TRACE_PENDING,

    /// @brief Its start emitted, with its first job, or for parity as it was taken: its end is emitted where the code
    /// counts it
    CACHE_TRACE_STARTED,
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

    /// @brief Entries that are not free, by slot number
    struct rb_root tree __guarded_by(&lock);

    /// @brief Reads of the lower device in flight, struct cache_read_node by slot number
    struct rb_root reads __guarded_by(&lock);

    /// @brief Write back jobs in flight, at most one per metadata block, by the number of their first block
    struct rb_root blocks __guarded_by(&lock);

    /// @brief Free entries
    struct list_head free __guarded_by(&lock);

    /// @brief Dirty entries, the oldest first
    struct list_head dirty __guarded_by(&lock);

    /// @brief Free parity entries, their pages zero
    struct list_head parity_free __guarded_by(&lock);

    /// @brief Dirty parity entries, the oldest first
    struct list_head parity_dirty __guarded_by(&lock);

    /// @brief Entries whose write back failed
    struct list_head failed __guarded_by(&lock);

    /// @brief Free write back jobs
    struct list_head free_jobs __guarded_by(&lock);

    unsigned long nr_free __guarded_by(&lock);
    unsigned long nr_dirty __guarded_by(&lock);
    unsigned long nr_writing __guarded_by(&lock);
    unsigned long nr_failed __guarded_by(&lock);

    /// @brief A write back of data failed since the worker took the flushes from above it serves, whatever came over
    /// the entry since: those flushes fail, as the data written over a failed entry may be only in RAM (finding 54)
    bool erred __guarded_by(&lock);
    unsigned long nr_parity_free __guarded_by(&lock);
    unsigned long nr_parity_dirty __guarded_by(&lock);
    unsigned long nr_parity_writing __guarded_by(&lock);

    /// @brief Write back jobs in flight, the queued ones among them
    unsigned int nr_jobs __guarded_by(&lock);

    /// @brief Flushes and FUA writes waiting for the worker
    struct bio_list flushes __guarded_by(&lock);

    /// @brief Discards waiting for the worker, see cache_discard
    struct bio_list discards __guarded_by(&lock);

    /// @brief Changes whenever a discard clears a bit of the bitmap of written chunks
    /// @details Changed and read only by the worker, or in postsuspend once it is cancelled.
    u64 clears;

    /// @brief The value of clears the last sync made durable, see cache_prepare_metadata
    u64 synced_clears;

    /// @brief The worker waits for the reads in flight on chunks a discard cleared, see cache_zero_cleared
    bool discard_waits __guarded_by(&lock);

    /// @brief Slot numbers of chunks that reads found settled in the leading copy only, for the worker to settle
    u64 settles[CACHE_SETTLES] __guarded_by(&lock);

    /// @brief How many of settles are in use
    unsigned int nr_settles __guarded_by(&lock);

    /// @brief Reads with an erasure for the worker to rebuild, struct lower_read by its node rebuild (D42)
    struct list_head rebuilds __guarded_by(&lock);

    /// @brief The lower device refused the flushes of the last resume, so nothing is written to it, see cache_open
    /// @details Changed only in preresume, when no request of the device and no worker runs.
    bool shut;

    /// @brief The table may not write to the lower device: it writes nothing there, see cache_writes_nothing (D53)
    bool read_only;

    /// @brief The worker writes back everything dirty, set during a suspend
    bool write_all __guarded_by(&lock);

    /// @brief The device is suspended: the worker does not schedule itself
    bool suspended __guarded_by(&lock);

    /// @brief An event whenever an entry or a job is given back or changes state, and when a
    /// read of a chunk under write back completes; the waits for no write back in flight are on its
    /// queue too
    struct dcorr_events events;

    /// @brief CACHE_ENTRIES entries
    struct cache_entry *entries;

    /// @brief nr_parity_entries parity entries, apart from the entries of data
    /// @details A parity entry lives from the write back of data that gives it a
    /// delta, or the stripe operation that gives it a whole parity, to the end of
    /// its own write back; writes from above never take one, so the worker always
    /// gets those of one stripe once it writes the dirty ones back.
    struct cache_entry *parity_entries;

    /// @brief PARITY_ENTRIES, and never fewer than m, so that one stripe always fits
    unsigned long nr_parity_entries;

    /// @brief The stripes marked for their resync, a bit each, see cache_stripe_index
    /// @details
    /// A stripe whose parity on the device no delta may follow (D37, point 6): a
    /// write back of one of its members failed, or its old data or old parity
    /// failed its CRC or its read, or a discard cleared a member, or a stripe
    /// operation left it stale. Read-modify-write of it stops; the next write back
    /// of one of its members recomputes it by a stripe operation, which clears the
    /// bit; so does a flush or a suspend, see cache_resync_marked. The bits change
    /// and are read under the lock; the pointer never changes.
    unsigned long *resync;

    /// @brief The marked stripes that cannot be recomputed, a bit each, as cache->resync
    /// @details
    /// A stripe operation found a member not in the cache that fails its read or
    /// its CRC (D37, point 7). The data of the stripe is written back without
    /// parity, and no stripe operation tries it again until a write back of one
    /// of its members succeeds, or a discard clears one, which clears the bit.
    unsigned long *stuck;

    /// @brief The stripes marked in cache->resync, stuck ones included
    unsigned long nr_resync __guarded_by(&lock);

    /// @brief Whether the worker is to recompute the marked stripes without waiting for a flush, as the log of
    /// dirty stripes marked some at the first resume, see cache_resync_logged
    bool resync_due __guarded_by(&lock);

    /// @brief The stripes that may hold a tombstone in the entry of a member discarded, a bit each, as cache->resync
    /// @details
    /// Set by the sync that writes one, see cache_tomb, and at the first resume
    /// for every stripe in the log of dirty stripes, as one written before a
    /// crash may be there; cleared once the sync has its tombstones replaced
    /// by zeros, see cache_zero_tombs (D44). Only the worker, preresume before
    /// it runs, or postsuspend once it is cancelled, uses it.
    unsigned long *tombs;

    /// @brief Scratch of the sync, a bit for each stripe with an entry in the cache, as cache->resync
    /// @details Set and cleared again under the lock by cache_clear_log, zero otherwise.
    unsigned long *busy;


    /// @brief CACHE_JOBS jobs
    struct cache_job *job_table;

    /// @brief DCORR_MAX_REGION_CHUNKS places where the worker gathers the chunks of streets, see cache_gather
    struct cache_entry **gather;

    /// @brief The masks of the gathered chunks, taken when they are gathered, see cache_next_street
    u8 *gather_masks;

    /// @brief DCORR_MAX_REGION_CHUNKS places where the worker gathers parity entries, and their masks
    struct cache_entry **parity_gather;
    u8 *parity_gather_masks;

    /// @brief A parity entry became dirty in a completion, which then schedules the worker, see cache_job_end
    bool parity_dirtied __guarded_by(&lock);

    /// @brief The worker is in a stripe operation: the jobs it sends are marked, see cache_stripes_busy
    /// @details Changed and read only by the worker.
    bool in_op;

    /// @brief Most sectors of a street: max_sectors of the lower device, at most CACHE_STREET_CHUNKS chunks
    unsigned int street_sectors;

    /// @brief The parity columns, m: the parity entries of a stripe
    unsigned int parity_columns;

    /// @brief CACHE_STRIPE_BATCH pages, where a stripe operation reads the chunks of one column
    struct page **stripe_pages;

    /// @brief The segments of the bio that reads them
    struct bio_vec *stripe_bvecs;

    /// @brief The parity entries of the stripes of a stripe operation, parity i of stripe s at
    /// [i * CACHE_STRIPE_BATCH + s]
    struct cache_entry **parity;

    /// @brief The masks of the parity entries for their streets, all sectors
    u8 *parity_masks;

    /// @brief The stripes of a stripe operation whose parity cannot be computed, see cache_stripe_compute
    bool *stale;

    /// @brief The reads of the members of each stripe of a stripe operation, for the trace, see struct cache_op_trace
    struct cache_op_trace *op_trace;

    /// @brief Scratch of the rebuild, see cache_rebuild_sector: the m * m coefficients of the parities read in the
    /// unknown members, and their inverse
    u8 *rebuild_matrix;
    u8 *rebuild_inverse;

    /// @brief The pool of the parity of new data, NULL until D is first set above 0 (D39), see cache_defer_enable
    /// @details Set once, under new_parity_lock, and read by the worker with smp_load_acquire; see struct
    /// new_parity_pool for who uses its entries.
    struct new_parity_pool *new_parity;

    /// @brief Serializes the allocation of the pool of the parity of new data
    struct mutex new_parity_lock;

    /// @brief The entries of the parity of new data of the stripes of a stripe operation or of a deferred write
    /// back, by stripe of the batch; NULL for a stripe that has none, or whose entry the operation does not use
    struct new_parity **batch_new;

    /// @brief Ordered workqueue of the worker, separate from the completions
    struct workqueue_struct *wq;

    /// @brief The worker: write back by age and pressure, flushes, suspend
    struct delayed_work worker;

    /// @brief The context of the target, for the lower device and the places in flight
    struct dcorr_ctx *dc;

    /// @brief The counters of the device, owned by its context
    struct dcorr_stats *stats;
};

/// @brief The slot of parity member i of the stripe of a slot
static inline u64 cache_parity_slot(struct cache *cache, u64 slot, unsigned int i)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;

    return layout_member_slot(layout, slot, layout->columns - layout->parity_columns + i);
}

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

/// @brief Order of two slots or metadata blocks, for the trees of the cache
static inline int cache_cmp(u64 a, u64 b)
{
    return a < b ? -1 : a > b;
}

/// @brief Records that waiters may go on; the lock must be held, wake them after dropping it
static inline void cache_event(struct cache *cache) __must_hold(&cache->lock)
{
    dcorr_event(&cache->events);
}

/// @brief Waits for the next event of the cache; called with the lock held, returns with it held
static inline void cache_wait(struct cache *cache) __must_hold(&cache->lock)
{
    dcorr_events_wait(&cache->events, &cache->lock);
}

/// @brief Counters of the cache read without its lock, for the conditions of cache_wait_until
/// @details The analysis of locks is off in them: a wait checks its condition again after each wake up.
static inline unsigned long cache_peek_dirty(struct cache *cache) __context_unsafe(/* the condition of a wait */)
{
    return READ_ONCE(cache->nr_dirty) + READ_ONCE(cache->nr_parity_dirty);
}

static inline unsigned long cache_peek_writing(struct cache *cache) __context_unsafe(/* the condition of a wait */)
{
    return READ_ONCE(cache->nr_writing) + READ_ONCE(cache->nr_parity_writing);
}

static inline unsigned long cache_peek_data_writing(struct cache *cache) __context_unsafe(/* the condition of a wait */)
{
    return READ_ONCE(cache->nr_writing);
}

static inline unsigned int cache_peek_jobs(struct cache *cache) __context_unsafe(/* the condition of a wait */)
{
    return READ_ONCE(cache->nr_jobs);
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
        dcorr_might_wait_completion();                        \
        wait_event((cache)->events.wait, condition);          \
        spin_lock(&(cache)->lock);                            \
        spin_unlock(&(cache)->lock);                          \
    } while (0)

/// @brief The pool of the parity of new data, NULL before D was first set above 0
static inline struct new_parity_pool *cache_new_parity(struct cache *cache)
{
    // Pairs with cache_defer_enable, which publishes the pool once it is whole
    return smp_load_acquire(&cache->new_parity);
}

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
struct cache_entry *cache_find(struct cache *cache, u64 slot) __must_hold(&cache->lock);
void cache_insert(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock);
void cache_clear_parity(struct cache *cache, u64 slot, u64 nr, int *sync);
bool cache_reads_on(struct cache *cache, u64 slot) __must_hold(&cache->lock);
void cache_retry_failed(struct cache *cache);
void cache_discard_bios(struct cache *cache, struct bio_list *discards);

// writeback.c
int cache_alloc_jobs(struct cache *cache);
void cache_worker(struct work_struct *work);
void cache_finish_entry(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock);
void cache_take_for_street(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock);
unsigned int cache_gather(struct cache *cache, struct cache_entry *entry, struct cache_entry **gather,
                          u8 *masks);
void cache_abandon_entry(struct cache *cache, struct cache_entry *entry);
int cache_write_back_chunks(struct cache *cache, struct cache_entry *const *chunks, const u8 *chunk_masks,
                            unsigned int nr, unsigned int *abandoned);
bool cache_stripes_busy(struct cache *cache, u64 first, u64 last, bool ops_only) __must_hold(&cache->lock);

// parity.c
u64 cache_stripe_index(struct cache *cache, u64 slot);
u64 cache_stripes(struct cache *cache);
bool cache_stripe_stuck(struct cache *cache, u64 slot) __must_hold(&cache->lock);
void cache_clear_resync(struct cache *cache, u64 slot) __must_hold(&cache->lock);
bool cache_tomb(void *ctx, u64 slot);
unsigned int cache_zero_tombs(struct cache *cache);
bool cache_stripe_marked(struct cache *cache, u64 slot) __must_hold(&cache->lock);
bool cache_parity_settle(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock);
bool cache_mark_resync(struct cache *cache, u64 slot) __must_hold(&cache->lock);
void cache_finish_parity(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock);
void cache_pick_parity(struct cache *cache, struct list_head *picked, bool all) __must_hold(&cache->lock);
int cache_write_back_picked_parity(struct cache *cache, struct list_head *picked);
int cache_write_back_stripes(struct cache *cache, unsigned int nr, unsigned int *abandoned);
int cache_resync_marked(struct cache *cache);
void cache_clear_log(struct cache *cache);

/// @brief How far the worker catches up the stripes with deferred parity, see cache_catch_up
enum cache_catch_up_mode
{
    /// @brief While half of the pool of the parity of new data or more is in use
    CACHE_CATCH_UP_CROWDED,

    /// @brief So, and also while the worker has nothing else to do
    CACHE_CATCH_UP_IDLE,

    /// @brief Every stripe, for a suspend
    CACHE_CATCH_UP_ALL,
};

int cache_catch_up(struct cache *cache, enum cache_catch_up_mode mode);
int cache_catch_up_first(struct cache *cache);

// rebuild.c

/// @brief What the rebuild of a chunk did, see cache_rebuild_chunk
struct cache_rebuild_result
{
    /// @brief The sectors solved for and taken, a bit for each sector of the chunk
    u8 rebuilt;

    /// @brief The other members found erased where it solved, parity included, and the cleared members unknown at
    /// the third or fourth try but for their tombstone (D44), bit c for column c
    u64 others;

    /// @brief Whether the model cannot follow it, so that its stripe is Outside in the trace (D42): a value taken
    /// with more members erased than parities, with the cleared members too at the second try or those with a
    /// tombstone at the fourth, or in a marked stripe where a data member written back since the last sync has copies
    /// of its CRC that agree; or a failure for the CRCs of the chunk lost, in both copies, or in one in a marked
    /// stripe; or a third or fourth try with a cleared member unknown for its metadata lost
    bool outside;

    /// @brief Whether the sectors rebuilt were written in place
    bool repaired;
};

int cache_rebuild_chunk(struct cache *cache, u64 slot, u8 range, bool marked, struct cache_rebuild_result *result);
void cache_rebuild_reads(struct cache *cache);

// sync.c
int cache_sync(struct cache *cache, struct bio_list *flushes, bool failed);
void cache_complete_flushes(struct cache *cache, struct bio_list *flushes);
int cache_crowded_flush(struct cache *cache);

/// @brief The number of a member in the trace (D40): 1 to k for data, k + 1 to k + m for parity
static inline int cache_trace_member(struct cache *cache, u64 slot)
{
    return layout_slot_column(&cache->dc->sb.layout, slot) + 1;
}

/// @brief Emits an event of the member of a slot, if the tracepoint is on
static inline void cache_trace(struct cache *cache, enum dcorr_trace_stripe e, u64 slot, int read, int ok)
{
    if (trace_dcorr_stripe_enabled())
        trace_dcorr_stripe(cache->dc->trace_id, e, cache_stripe_index(cache, slot), cache_trace_member(cache, slot),
                           read, ok, 0);
}

/// @brief Emits an event of the member of a slot with the other members a rebuild found erased, if the tracepoint is on
/// @param read    Whether a rebuild read the stripe
/// @param ok      Whether it took a value
/// @param members The other members found erased, bit c for column c, which is bit 0 for member 1
static inline void cache_trace_erased(struct cache *cache, enum dcorr_trace_stripe e, u64 slot, bool read, bool ok,
                                      u64 members)
{
    if (trace_dcorr_stripe_enabled())
        trace_dcorr_stripe(cache->dc->trace_id, e, cache_stripe_index(cache, slot), cache_trace_member(cache, slot),
                           read, ok, members);
}

/// @brief Emits an event of the stripe of a slot, of no member, if the tracepoint is on
static inline void cache_trace_stripe(struct cache *cache, enum dcorr_trace_stripe e, u64 slot)
{
    if (trace_dcorr_stripe_enabled())
        trace_dcorr_stripe(cache->dc->trace_id, e, cache_stripe_index(cache, slot), -1, -1, -1, 0);
}

/// @brief Sets the event that will start the write back of an entry, see cache_trace_start
static inline void cache_trace_kind(struct cache_entry *entry, enum dcorr_trace_stripe start, bool read)
{
    entry->trace_start = start;
    entry->trace_read = read;
}

void cache_trace_start(struct cache *cache, struct cache_entry *const *entries, unsigned int nr);
void cache_trace_parity_taken(struct cache *cache, struct cache_entry *entry) __must_hold(&cache->lock);
void cache_trace_end(struct cache *cache, struct cache_entry *entry, bool newly_marked) __must_hold(&cache->lock);

#endif
