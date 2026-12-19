#ifndef METADATA_H
#define METADATA_H

#include <linux/bio.h>
#include <linux/blkdev.h>
#include <linux/build_bug.h>
#include <linux/list.h>
#include <linux/rbtree.h>
#include <linux/spinlock.h>
#include <linux/types.h>
#include <linux/wait.h>
#include <linux/workqueue.h>

#include "events.h"
#include "layout.h"
#include "pools.h"
#include "stats.h"
#include "superblock.h"
#include "trace.h"

/// @brief Bytes of a metadata block
#define METADATA_BLOCK_BYTES (DCORR_METADATA_BLOCK_SECTORS * SECTOR_SIZE)

/// @brief Bytes of one copy of the metadata area of a region of the largest size, which an area in RAM takes
#define METADATA_AREA_BYTES (DCORR_MAX_REGION_METADATA_BLOCKS * METADATA_BLOCK_BYTES)

/// @brief Pages of one copy of an area in RAM
#define METADATA_AREA_PAGES DIV_ROUND_UP(METADATA_AREA_BYTES, PAGE_SIZE)

/// @brief The copies of the metadata of a region
enum metadata_copy
{
    /// @brief Next to the data, written with each write back of a chunk
    METADATA_LEAD,

    /// @brief In the next region, written after the lower device has flushed
    METADATA_TRAIL,

    METADATA_COPIES,
};

/// @brief The worker of the data cache writes the trailing copies once this many areas are busy,
/// see metadata_crowded
#define METADATA_CROWDED (METADATA_AREAS / 2)

static_assert(PAGE_SIZE % METADATA_BLOCK_BYTES == 0, "a metadata block must not cross a page");
// A read in dcorr_map waits for an area, and only a sync frees a pinned one. The worker of the data cache
// syncs before a chunk once METADATA_CROWDED areas are busy, see metadata_crowded, so the areas it holds
// and pins stay about that many, and a read finds one only if there are more. With one area, and so a
// METADATA_CROWDED of 0, that area stays pinned after the last write back until the next flush, and a
// read of another region waits for ever: found by the smallest pools.
static_assert(METADATA_CROWDED >= 1 && METADATA_AREAS > METADATA_CROWDED, "a read must always find an area");
#ifndef DCORR_SMALL_POOLS
static_assert(METADATA_AREAS * METADATA_COPIES * METADATA_AREA_BYTES == SZ_4M, "the areas take 4 MiB of RAM");
#endif

/// @brief Representation of one chunk's metadata stored on disk
/// @details
/// The entry of a chunk in the metadata area of its region, next to the
/// entries of its neighbours. Contains CRC64 for each data sector, computed in
/// order of increasing sector index. Both copies of the area hold it.
struct metadata_entry
{
    /// @brief CRC64 for each data sector of the chunk
    __le64 crc[DCORR_CHUNK_SECTORS];
};

static_assert(sizeof(struct metadata_entry) == DCORR_METADATA_ENTRY_BYTES, "the entry of a chunk has a fixed size");

/// @brief State of an area in RAM
enum metadata_state
{
    /// @brief On the free list, not in the tree
    METADATA_FREE,

    /// @brief Being read from the lower device; whoever needs it waits
    METADATA_LOADING,

    /// @brief Holds the metadata of its region, except the blocks in bad
    METADATA_VALID,
};

struct metadata_cache;
struct written_map;

/// @brief The metadata of one region, both copies, kept in RAM
/// @details
/// Its contents follow the lower device: both copies are read from it, and
/// after that only a write back changes the leading entries of its chunks, in
/// place, and writes the changed metadata block with FUA before the data. The
/// trailing copy keeps the CRCs of the data that is durable, so after a crash
/// each sector matches one of the two. metadata_write_trails copies the new entries
/// into the trailing copy and writes it once the lower device has flushed the
/// data. An area with chunks so written is pinned until then; any other one
/// nobody holds is dropped at any time without being written.
///
/// A discard marks the chunks whose bit it cleared, see metadata_zero, which
/// pins the area too: the sync that makes the clear durable zeroes their
/// entries in both copies, or puts the tombstone there, so that they match no
/// data (D44); a later sync replaces a tombstone by zeros, see
/// metadata_zero_tombs.
///
/// A chunk is not written back again before that flush, as its data could then
/// be any of three versions. A chunk whose copies differ for another reason, a
/// crash or a failed write back, is read by metadata_settle before it is
/// written back, so that the trailing copy holds the CRC of what is there.
///
/// A metadata block that failed to read in one copy is filled from the other in RAM,
/// so the area holds what one copy of the lower device does. Protected by the
/// lock of the metadata cache, except for the leading entries: such an entry is
/// read or changed only by whom the data cache keeps other I/O of that chunk
/// away from, or by metadata_write_trails, when no write back is in flight.
struct metadata_area
{
    /// @brief Node in the tree of the metadata cache, by region, while it is there
    struct rb_node node;

    /// @brief Node in the free list or in the LRU; empty while in use or loading
    struct list_head list;

    /// @brief Node in the list of pinned areas, while pinned
    struct list_head pin_list;

    /// @brief Number of the region whose metadata the area holds
    sector_t region;

    /// @brief State of the area
    enum metadata_state state;

    /// @brief Holders of the area, a pin among them: it is not dropped while anyone holds it
    unsigned int users;

    /// @brief Some metadata blocks failed to read in both copies. The next to get the area when nobody
    /// holds it reads it again.
    bool failed;

    /// @brief Some chunks were written back since the last flush of the lower device, or wait for their entries to be
    /// zeroed; the area holds itself until a sync whose last flush succeeds, see metadata_unpin_synced, or a suspend
    /// whose sync failed keeps its pin marks, see metadata_keep_marks
    bool pinned;

    /// @brief Metadata blocks of each copy that failed to read, and of the trailing copy that failed to
    /// write; reads take such a block from the other copy
    DECLARE_BITMAP(bad[METADATA_COPIES], DCORR_MAX_REGION_METADATA_BLOCKS);

    /// @brief Of the bad blocks, those that failed to read and were filled from the other copy in RAM,
    /// so that RAM may lack a CRC the lower device holds there; see metadata_may_write
    DECLARE_BITMAP(filled[METADATA_COPIES], DCORR_MAX_REGION_METADATA_BLOCKS);

    /// @brief Chunks with a write back since the last flush of the lower device, failed or not.
    /// Their data may not be durable, so they are not written back again before a flush.
    DECLARE_BITMAP(written, DCORR_MAX_REGION_CHUNKS);

    /// @brief Of the written chunks, those with a write back that failed: their data is not known,
    /// and their trailing copy stays
    DECLARE_BITMAP(write_failed, DCORR_MAX_REGION_CHUNKS);

    /// @brief Sectors of each written chunk whose write back succeeded, which the trailing copy takes
    u8 sectors[DCORR_MAX_REGION_CHUNKS];

    /// @brief Chunks whose bit a discard cleared since the last flush of the lower device, see metadata_zero.
    /// Their entries are zeroed in both copies by the sync that makes the clear durable.
    DECLARE_BITMAP(zeroed, DCORR_MAX_REGION_CHUNKS);

    /// @brief The metadata, METADATA_AREA_BYTES of each copy
    struct page *pages[METADATA_COPIES][METADATA_AREA_PAGES];

    /// @brief Reads the area from the lower device
    struct work_struct load_work;

    /// @brief The cache of the area
    struct metadata_cache *mc;
};

/// @brief The pin marks of an area, kept by the metadata cache once the area is dropped (D52)
/// @details
/// The marks of struct metadata_area that say which chunks were written back
/// since the last flush, which of them failed and which sectors succeeded, and
/// which chunks a discard cleared, whose entries wait to be zeroed. A suspend
/// whose sync failed keeps them here, see metadata_keep_marks, as its areas go
/// and the CRCs are read again at the next resume; the area of the region takes
/// them when it is read, see metadata_take_kept_locked, and a reload hands them
/// to the next table as the bitmap is, see metadata_take_marks_over. They go once
/// a sync whose last flush succeeds has written the area, see
/// metadata_unpin_synced.
struct metadata_marks
{
    /// @brief Whether the record holds the marks of a region
    bool used;

    /// @brief The region
    sector_t region;

    /// @brief As in struct metadata_area
    DECLARE_BITMAP(written, DCORR_MAX_REGION_CHUNKS);

    /// @brief As in struct metadata_area
    DECLARE_BITMAP(write_failed, DCORR_MAX_REGION_CHUNKS);

    /// @brief As in struct metadata_area
    u8 sectors[DCORR_MAX_REGION_CHUNKS];

    /// @brief As in struct metadata_area
    DECLARE_BITMAP(zeroed, DCORR_MAX_REGION_CHUNKS);
};

/// @brief The metadata areas of a device kept in RAM
/// @details
/// Everything is allocated in metadata_cache_create. An area is read from the
/// lower device the first time a chunk of its region needs it, and stays until
/// it is the least recently used one that nobody holds and another region needs
/// a place, or the device is suspended.
struct metadata_cache
{
    /// @brief Protects everything below, the areas and their trailing copies in RAM,
    /// not the leading copies, see struct metadata_area
    spinlock_t lock;

    /// @brief Areas that hold or are loading a region, by region
    struct rb_root tree __guarded_by(&lock);

    /// @brief Free areas
    struct list_head free __guarded_by(&lock);

    /// @brief Valid areas nobody holds, the least recently used first
    struct list_head lru __guarded_by(&lock);

    /// @brief Pinned areas
    struct list_head pinned __guarded_by(&lock);

    /// @brief Areas someone holds, the loading and the pinned among them
    unsigned int nr_busy __guarded_by(&lock);

    /// @brief METADATA_AREAS records of the pin marks of areas dropped by a suspend whose sync failed, see struct
    /// metadata_marks. Each is of an area pinned when the suspend came, and a table that may write reads the areas of
    /// all of them at its resume, which pins them again, see metadata_load_kept: so there are never more regions with
    /// marks than areas. Allocated with the cache, so that a suspend never fails to keep them.
    struct metadata_marks *kept __guarded_by(&lock);

    /// @brief Whether an area that takes kept marks is pinned: the table may write to the lower device, see
    /// metadata_allow_pins. A table read only or shut holds them in the records alone, as it never syncs.
    bool may_pin __guarded_by(&lock);

    /// @brief An event whenever an area is loaded or let go
    struct dcorr_events events;

    /// @brief METADATA_AREAS areas
    struct metadata_area *areas;

    /// @brief One copy of an area, where metadata_write_trails and metadata_settle build what they write
    struct page *scratch[METADATA_AREA_PAGES];

    /// @brief The data of a chunk, read by metadata_settle
    struct page *chunk_page;

    /// @brief Workqueue of the loads, which wait for their reads
    struct workqueue_struct *wq;

    /// @brief The target, for its name in the log and its errors, see dcorr_error
    struct dm_target *ti;

    /// @brief The lower device
    struct block_device *bdev;

    /// @brief The layout and the salt, owned by the context of the target
    const struct superblock_info *sb;

    /// @brief The counters of the device, owned by the context of the target
    struct dcorr_stats *stats;

    /// @brief The bitmap of written chunks, owned by the context of the target, see metadata_may_write
    struct written_map *written;
};

struct dm_target;

struct metadata_cache *metadata_cache_create(struct dm_target *ti, struct block_device *bdev,
                                             const struct superblock_info *sb, struct dcorr_stats *stats,
                                             struct written_map *written);
void metadata_cache_destroy(struct metadata_cache *mc);
struct metadata_area *metadata_get(struct metadata_cache *mc, u64 slot);
void metadata_put(struct metadata_cache *mc, struct metadata_area *area);
blk_status_t metadata_copy_entries(struct metadata_cache *mc, u64 slot, struct metadata_entry md[METADATA_COPIES],
                                   bool *written, u8 *copies, u8 *fresh);
void metadata_written(struct metadata_cache *mc, struct metadata_area *area, u64 slot, u8 mask, bool ok);
bool metadata_written_since_flush(struct metadata_cache *mc, struct metadata_area *area, u64 slot);
void metadata_zero(struct metadata_cache *mc, struct metadata_area *area, const unsigned long *chunks);
void metadata_settle(struct metadata_cache *mc, struct metadata_area *area, u64 slot, u8 mask);
bool metadata_may_write_lead(struct metadata_cache *mc, struct metadata_area *area, u64 slot, u8 mask);
bool metadata_crowded(struct metadata_cache *mc);
void metadata_lead_add_to_bio(struct metadata_area *area, struct bio *bio, unsigned int first, unsigned int end);
bool metadata_zero_tombs(struct metadata_cache *mc, struct metadata_area *area, const unsigned long *chunks,
                         bool *alone);

/// @brief Whether the entry of a chunk a discard cleared gets the tombstone at the sync, rather than zeros (D44)
/// @details Called by the sync for each such chunk, without the lock of the metadata cache.
/// @param ctx  The context given to metadata_write_trails
/// @param slot The slot of the chunk
typedef bool (*metadata_tomb_fn)(void *ctx, u64 slot);

unsigned int metadata_write_trails(struct metadata_cache *mc, metadata_tomb_fn tomb, void *ctx);
unsigned int metadata_write_tombs(struct metadata_cache *mc, struct metadata_area *area, metadata_tomb_fn tomb,
                                  void *ctx);
void metadata_unpin_synced(struct metadata_cache *mc);
void metadata_keep_marks(struct metadata_cache *mc);
void metadata_allow_pins(struct metadata_cache *mc, bool allow);
void metadata_load_kept(struct metadata_cache *mc);
u64 metadata_take_marks_over(struct metadata_cache *mc, struct metadata_cache *old);
u64 metadata_kept_chunks(struct metadata_cache *mc);
void metadata_drop(struct metadata_cache *mc);
void metadata_trace_copies(struct metadata_area *area, enum dcorr_trace_copy e, enum metadata_copy copy,
                           unsigned int first, unsigned int end, int fua, int ok);
void metadata_trace_entry(const struct metadata_area *area, enum dcorr_trace_entry e, unsigned int chunk,
                          enum metadata_copy copy, u8 mask, int ok, const struct metadata_entry *entry);

/// @brief Whether the CRC of a sector is the tombstone, see DCORR_METADATA_TOMBSTONE
static inline bool metadata_crc_tomb(__le64 crc)
{
    return crc == cpu_to_le64(DCORR_METADATA_TOMBSTONE);
}

/// @brief Index of a slot in the area of its region
static inline unsigned int metadata_area_chunk(const struct metadata_area *area, u64 slot)
{
    return layout_slot_index(&area->mc->sb->layout, slot);
}

/// @brief Index of the metadata block of a slot in the area of its region
static inline unsigned int metadata_area_block(const struct metadata_area *area, u64 slot)
{
    return metadata_area_chunk(area, slot) / DCORR_CHUNKS_PER_METADATA_BLOCK;
}

/// @brief Whether the metadata block of a slot failed to read in both copies
static inline bool metadata_block_bad(const struct metadata_area *area, u64 slot)
{
    unsigned int index = metadata_area_block(area, slot);

    return test_bit(index, area->bad[METADATA_LEAD]) && test_bit(index, area->bad[METADATA_TRAIL]);
}

/// @brief Whether the metadata block of a slot is bad in one copy only
static inline bool metadata_block_single(const struct metadata_area *area, u64 slot)
{
    unsigned int index = metadata_area_block(area, slot);

    return test_bit(index, area->bad[METADATA_LEAD]) != test_bit(index, area->bad[METADATA_TRAIL]);
}

/// @brief The page of a copy of an area that holds the metadata block of a slot
/// @param area   The area of the region of the slot
/// @param copy   Which copy
/// @param slot   The slot number
/// @param offset Set to the offset of the metadata block in the page
static inline struct page *metadata_block_page(const struct metadata_area *area, enum metadata_copy copy, u64 slot,
                                               unsigned int *offset)
{
    unsigned int byte = metadata_area_block(area, slot) * METADATA_BLOCK_BYTES;

    *offset = byte % PAGE_SIZE;
    return area->pages[copy][byte / PAGE_SIZE];
}

/// @brief The entry of a chunk of an area, by its index in the region, in a copy of the area
/// @details The pages of an area come from the direct map, so the address stays valid.
static inline struct metadata_entry *metadata_entry_at(const struct metadata_area *area, enum metadata_copy copy,
                                                       unsigned int chunk)
{
    unsigned int byte = chunk * DCORR_METADATA_ENTRY_BYTES;

    return page_address(area->pages[copy][byte / PAGE_SIZE]) + byte % PAGE_SIZE;
}

/// @brief The entry of a slot in a copy of the area of its region
static inline struct metadata_entry *metadata_area_entry(const struct metadata_area *area, enum metadata_copy copy,
                                                         u64 slot)
{
    return metadata_entry_at(area, copy, metadata_area_chunk(area, slot));
}

/// @brief Whether the metadata block of a slot was filled in RAM from the other copy
static inline bool metadata_block_filled(const struct metadata_area *area, enum metadata_copy copy, u64 slot)
{
    return test_bit(metadata_area_block(area, slot), area->filled[copy]);
}

#endif
