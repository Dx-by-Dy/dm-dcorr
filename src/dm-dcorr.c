#include <linux/bitmap.h>
#include <linux/module.h>
#include <linux/mutex.h>

#include "dm-dcorr.h"
#include "cache.h"
#include "layout.h"
#include "log.h"
#include "waits.h"
#include "metadata.h"
#include "read.h"
#include "written.h"
#include "stripe_log.h"
#include "gf.h"
#include "pools.h"

#define CREATE_TRACE_POINTS
#include "trace.h"

MODULE_LICENSE("GPL");
MODULE_AUTHOR("Alexey Smirnov");
MODULE_DESCRIPTION("Device mapper target that detects damaged data with a CRC64 per sector");

/// @brief The tables created since the module was loaded, which number them in the trace, see dcorr_ctx.trace_id
static atomic_t dcorr_tables = ATOMIC_INIT(0);

/// @brief Guards dcorr_claims
static DEFINE_MUTEX(dcorr_claims_lock);

/// @brief Refuses a value given at load to a parameter that only tells a size the build chose
static int dcorr_param_fixed(const char *value, const struct kernel_param *kp)
{
    return -EPERM;
}

static const struct kernel_param_ops dcorr_size_ops = {
    .set = dcorr_param_fixed,
    .get = param_get_ulong,
};

static const struct kernel_param_ops dcorr_flag_ops = {
    .set = dcorr_param_fixed,
    .get = param_get_bool,
};

// The sizes of the pools, see pools.h, read only, for the tests
static bool small_pools = POOLS_SMALL;
static unsigned long cache_entries = CACHE_ENTRIES;
static unsigned long cache_jobs = CACHE_JOBS;
static unsigned long cache_settles = CACHE_SETTLES;
static unsigned long metadata_areas = METADATA_AREAS;
static unsigned long parity_entries = PARITY_ENTRIES;
static unsigned long max_in_flight = MAX_IN_FLIGHT;
module_param_cb(small_pools, &dcorr_flag_ops, &small_pools, 0444);
MODULE_PARM_DESC(small_pools, "Built with the smallest pools, for the tests (read only)");
module_param_cb(cache_entries, &dcorr_size_ops, &cache_entries, 0444);
MODULE_PARM_DESC(cache_entries, "Entries of the cache of a device, a chunk each (read only)");
module_param_cb(cache_jobs, &dcorr_size_ops, &cache_jobs, 0444);
MODULE_PARM_DESC(cache_jobs, "Write back jobs of a device (read only)");
module_param_cb(cache_settles, &dcorr_size_ops, &cache_settles, 0444);
MODULE_PARM_DESC(cache_settles, "Chunks reads may hand to the worker to settle (read only)");
module_param_cb(metadata_areas, &dcorr_size_ops, &metadata_areas, 0444);
MODULE_PARM_DESC(metadata_areas, "Metadata areas of a device in RAM (read only)");
module_param_cb(parity_entries, &dcorr_size_ops, &parity_entries, 0444);
MODULE_PARM_DESC(parity_entries, "Parity entries of a device, never fewer than its parity columns (read only)");
module_param_cb(max_in_flight, &dcorr_size_ops, &max_in_flight, 0444);
MODULE_PARM_DESC(max_in_flight, "Lower reads and write back jobs of a device in flight at once (read only)");

#ifdef CONFIG_LOCKDEP
/// @brief The pseudo-locks of the waits lockdep does not see, see waits.h
struct lockdep_map dcorr_completion_map = { .name = "dcorr_completion" };
struct lockdep_map dcorr_worker_map = { .name = "dcorr_worker" };
#endif
/// @brief The targets of the module, see dcorr_claim
static struct list_head dcorr_claims __guarded_by(&dcorr_claims_lock) = LIST_HEAD_INIT(dcorr_claims);

/// @brief Puts the target in the list of the module, unless another device holds the same superblock
/// @details
/// Device mapper opens a lower device for all its devices with one holder, so
/// it would let two devices sit on one lower device, or on two that hold copies
/// of one format. Each device keeps its cache, its metadata and its bitmap in
/// RAM and writes them from there, so neither would see the writes of the
/// other, and each would overwrite the bitmap of the other. A format is known
/// by the UUID of its superblock, so a target is refused if another target
/// with the same UUID is in the list, unless it belongs to the same mapped
/// device and another table: a reload builds the new table while the old one
/// is live, and device mapper never lets both take I/O. A second target of the
/// same table is refused as well.
///
/// Expected execution context - the constructor of the target, may sleep.
/// @param dc The context of the target, with its superblock read
/// @return 0, or -EBUSY with ti->error set
static int dcorr_claim(struct dcorr_ctx *dc)
{
    struct dm_table *table = dc->ti->table;
    struct mapped_device *md = dm_table_get_md(table);
    char holder[2 * BDEVNAME_SIZE + 8];
    struct dcorr_ctx *other;
    int r = 0;

    mutex_lock(&dcorr_claims_lock);
    list_for_each_entry(other, &dcorr_claims, claim)
    {
        if (memcmp(other->sb.uuid, dc->sb.uuid, sizeof(dc->sb.uuid)))
            continue;
        if (dm_table_get_md(other->ti->table) == md && other->ti->table != table)
            continue;
        // Named by its disk, and printed once the lock is released: the name dmsetup gives takes a lock of
        // device mapper, never to be taken under this one.
        snprintf(holder, sizeof(holder), "%s on %pg", dm_table_device_name(other->ti->table), other->lower->bdev);
        r = -EBUSY;
        break;
    }
    if (!r)
        list_add(&dc->claim, &dcorr_claims);
    mutex_unlock(&dcorr_claims_lock);

    if (r)
    {
        DCORR_DEV_ERR(dc->ti, "the superblock %pUb is in use by device %s\n", dc->sb.uuid, holder);
        dc->ti->error = "Another device of dcorr uses this superblock";
    }
    return r;
}

/// @brief Takes the target out of the list of the module, see dcorr_claim
static void dcorr_unclaim(struct dcorr_ctx *dc)
{
    mutex_lock(&dcorr_claims_lock);
    list_del(&dc->claim);
    mutex_unlock(&dcorr_claims_lock);
}

/// @brief Takes the bitmap of the table this one replaces, if that one could not write all of it, and the pin marks it
/// kept
/// @details
/// See written_take_over and metadata_take_marks_over (D27, D52). The table replaced is the other target in the list
/// with the same UUID and mapped device, suspended by now; one whose
/// constructor has not returned yet is left, and so is a table loaded after
/// this one, which has never read its bitmap. It is destroyed only after this
/// resume, and takes itself out of the list first, so the lock of the list
/// keeps it. The cache is told that clears may not be durable, see
/// cache_clears_unsynced. The message comes once the lock is released, see
/// dcorr_claim.
///
/// Expected execution context - preresume of the first resume, may sleep.
static void dcorr_take_bitmap(struct dcorr_ctx *dc)
{
    struct mapped_device *md = dm_table_get_md(dc->ti->table);
    struct dcorr_ctx *other;
    u64 blocks = 0;
    u64 marks = 0;

    mutex_lock(&dcorr_claims_lock);
    list_for_each_entry(other, &dcorr_claims, claim)
    {
        // Pairs with the release in dcorr_ctr: a context set there has its bitmap.
        if (other == dc || smp_load_acquire(&other->ti->private) != other ||
            dm_table_get_md(other->ti->table) != md || memcmp(other->sb.uuid, dc->sb.uuid, sizeof(dc->sb.uuid)))
            continue;
        blocks = written_take_over(dc->written, other->written);
        marks = metadata_take_marks_over(dc->metadata, other->metadata);
        if (blocks || marks)
            break;
    }
    mutex_unlock(&dcorr_claims_lock);

    if (marks)
    {
        trace_dcorr_table(dc->trace_id, DCORR_TRACE_MARKS_TAKEN, -1, -1, -1, -1, 0, 0, 0, -1);
        DCORR_DEV_WARN(dc->ti, "took the pin marks of %llu chunks from the table it replaces, whose last sync failed; the next sync writes their trailing metadata\n",
                       (unsigned long long)marks);
    }
    if (!blocks)
        return;
    trace_dcorr_table(dc->trace_id, DCORR_TRACE_TAKE_OVER, -1, -1, -1, -1, 0, 0, 0, -1);
    cache_clears_unsynced(dc->cache);
    DCORR_DEV_WARN(dc->ti, "took the bitmap of the table it replaces, which failed to write %llu of its blocks; the next sync writes them\n",
                   (unsigned long long)blocks);
}

/// @brief Whether a range of logical sectors touches a read only range of the bitmap
/// @details Its chunks take neighbouring slots inside an interleave unit only (D45), so it is taken unit by unit.
static bool dcorr_range_read_only(struct dcorr_ctx *dc, sector_t sector, sector_t end)
{
    const struct dcorr_layout *layout = &dc->sb.layout;
    sector_t chunk = sector / DCORR_CHUNK_SECTORS;
    sector_t last = (end - 1) / DCORR_CHUNK_SECTORS;

    while (chunk <= last)
    {
        u64 slot = layout_slot(layout, chunk * DCORR_CHUNK_SECTORS);
        u64 nr = min_t(u64, last - chunk + 1, layout_unit_left(layout, slot));

        if (written_range_read_only(dc->written, slot, slot + nr - 1))
            return true;
        chunk += nr;
        cond_resched();
    }
    return false;
}

/// @brief Refuses a write, a discard or a write zeroes that touches a read only range, and all of a table shut
/// @details
/// For a table shut see cache_open. A read only range is a block of the bitmap invalid in both copies: whether its
/// chunks were ever written is not known, so nothing may change them.
/// @return Whether the bio is refused; it is counted and logged then
static bool dcorr_refused(struct dm_target *ti, struct bio *bio)
{
    struct dcorr_ctx *dc = ti->private;
    const struct dcorr_layout *layout = &dc->sb.layout;
    sector_t sector = bio->bi_iter.bi_sector;

    if (cache_shut(dc->cache))
    {
        atomic64_inc(&dc->stats.refused_writes);
        DCORR_DEV_ERR_LIMIT(ti, DCORR_LIMIT_SHUT, "a request that writes refused: the lower device refused to flush at the last resume\n");
        return true;
    }
    if (!dcorr_range_read_only(dc, sector, bio_end_sector(bio)))
        return false;

    atomic64_inc(&dc->stats.refused_writes);
    DCORR_DEV_ERR_LIMIT(ti, DCORR_LIMIT_REFUSED, "%s at sector %llu (lower sector %llu) refused: it touches a block of the bitmap invalid in both copies\n",
                        bio_op(bio) == REQ_OP_WRITE ? "write" : bio_op(bio) == REQ_OP_DISCARD ? "discard" : "write zeroes",
                        (unsigned long long)sector, (unsigned long long)layout_data_sector(layout, sector));
    return true;
}

/// @brief Sends a read that the cache does not serve to the lower device
/// @details
/// The read is in the tree of reads of the cache by now, see cache_read. It
/// takes a place among the reads and jobs in flight, waiting if MAX_IN_FLIGHT
/// are in flight, and the lower read in its per-bio data is submitted from io_wq.
static void dcorr_map_read(struct dcorr_ctx *dc, struct lower_read *read, struct bio *bio)
{
    if (down_trylock(&dc->in_flight))
    {
        atomic64_inc(&dc->stats.map_waits);
        dcorr_might_wait_completion();
        down(&dc->in_flight);
    }

    lower_read_init(read, bio, dc);
    queue_work(dc->io_wq, &read->submit_work);
}

/// @brief Handles incoming bio requests
/// @details
/// Called by the DM subsystem for each incoming bio. DM splits requests at chunk
/// boundaries, so the bio stays within one chunk.
///
/// An empty flush goes to the cache, which writes back everything dirty and
/// flushes the lower device before completing it. Device mapper sends one for
/// each REQ_PREFLUSH, and the data of such a bio comes afterwards without the flag.
///
/// A write goes into the cache, see cache_write, unless its chunk lies in a
/// block of the bitmap invalid in both copies: such a range is read only, and
/// the write fails. A read takes from the cache what it holds, and gives zeros
/// for a chunk never written, see cache_read; the rest is put into the tree of
/// reads of the cache and goes to the lower device, see dcorr_map_read.
/// It waits if MAX_IN_FLIGHT reads and jobs are in flight, which blocks the
/// submitter as a full request queue of a disk would, and while the metadata
/// area of its region is read, see metadata_get. Waiting belongs here and in
/// the worker of the cache, never in io_wq: its workers run the completions
/// that give places back. dcorr_map never waits for a lower bio of its own,
/// which stays on current->bio_list until it returns: the metadata area is read
/// by a worker of the metadata cache.
///
/// A discard is not split at chunks, only by the limits of the queue, see
/// dcorr_io_hints. Its whole chunks go to the cache, which clears their bits in
/// the bitmap of written chunks, so they read as zeros; the partial chunks at
/// its ends are left as they are, and one with no whole chunk completes at
/// once. It is refused if it touches a read only range, and never passed down.
///
/// A write zeroes is not split at chunks either: its partial chunks are
/// written as zeros through the cache, its whole chunks cleared as by a
/// discard, see cache_write_zeroes. Device mapper sends it only while the
/// lower device has write zeroes, see dcorr_io_hints. It is refused if it
/// touches a read only range.
///
/// Other operations are refused: device mapper sends none of them, as the
/// target does not offer them, and remapping one would bypass the CRC.
/// @param ti  DM target
/// @param bio Incoming bio request
/// @return DM_MAPIO_SUBMITTED for READ, WRITE, DISCARD, WRITE_ZEROES and an empty flush.
///         DM_MAPIO_KILL for anything else.
static int dcorr_map(struct dm_target *ti, struct bio *bio)
{
    struct dcorr_ctx *dc = ti->private;
    struct lower_read *read = dm_per_bio_data(bio, ti->per_io_data_size);

    DCORR_DEBUG("bio=%p op=%u sector=%llu size=%u\n", bio, bio_op(bio),
                (unsigned long long)bio->bi_iter.bi_sector, bio->bi_iter.bi_size);

    if (bio->bi_opf & REQ_PREFLUSH)
    {
        if (WARN_ON_ONCE(bio_has_data(bio)))
            return DM_MAPIO_KILL;
        // What was read since the resume may not be durable, and the device refuses to make it so
        if (cache_shut(dc->cache))
            return DM_MAPIO_KILL;
        // A table read only has written nothing: the lower device flushes what it holds (D53)
        if (cache_writes_nothing(dc->cache))
        {
            bio_set_dev(bio, dc->lower->bdev);
            return DM_MAPIO_REMAPPED;
        }
        cache_flush(dc->cache, bio);
        return DM_MAPIO_SUBMITTED;
    }

    bio->bi_iter.bi_sector = dm_target_offset(ti, bio->bi_iter.bi_sector);

    switch (bio_op(bio))
    {
    case REQ_OP_READ:
        if (!cache_read(dc->cache, bio, &read->node))
            dcorr_map_read(dc, read, bio);
        return DM_MAPIO_SUBMITTED;

    case REQ_OP_WRITE:
        if (dcorr_refused(ti, bio))
            return DM_MAPIO_KILL;
        cache_write(dc->cache, bio);
        return DM_MAPIO_SUBMITTED;

    case REQ_OP_DISCARD:
        atomic64_inc(&dc->stats.discards);
        if (DIV_ROUND_UP(bio->bi_iter.bi_sector, DCORR_CHUNK_SECTORS) >= bio_end_sector(bio) / DCORR_CHUNK_SECTORS)
        {
            bio_endio(bio);
            return DM_MAPIO_SUBMITTED;
        }
        if (dcorr_refused(ti, bio))
            return DM_MAPIO_KILL;
        cache_discard(dc->cache, bio);
        return DM_MAPIO_SUBMITTED;

    case REQ_OP_WRITE_ZEROES:
        if (dcorr_refused(ti, bio))
            return DM_MAPIO_KILL;
        cache_write_zeroes(dc->cache, bio);
        return DM_MAPIO_SUBMITTED;

    default:
        DCORR_DEV_ERR_LIMIT(ti, DCORR_LIMIT_UNSUPPORTED_OP, "unsupported bio op=%u\n", bio_op(bio));
        return DM_MAPIO_KILL;
    }
}

/// @brief Reads the optional arguments of the table, after the lower device
/// @details
/// In the way of device mapper: their number, then pairs of a name and a
/// value, `defer_parity <D>` and `new_parity_mb <N>` (D39), in any order; one
/// given twice takes its last value. D is checked against the parity columns
/// once the superblock is read, see dcorr_ctr.
/// @param ti DM target, whose error is set on failure
/// @param dc The context, whose defaults are set before
/// @param as The arguments after the lower device
/// @return 0, or -EINVAL
static int dcorr_read_options(struct dm_target *ti, struct dcorr_ctx *dc, struct dm_arg_set *as)
{
    static const struct dm_arg group = {0, 4, "Invalid number of optional arguments"};
    static const struct dm_arg defer = {0, DCORR_MAX_COLUMNS, "Invalid defer_parity"};
    static const struct dm_arg pool = {0, DCORR_NEW_PARITY_MB_MAX, "Invalid new_parity_mb"};
    unsigned int n;
    int r;

    if (!as->argc)
        return 0;

    r = dm_read_arg_group(&group, as, &n, &ti->error);
    if (r)
        return r;

    while (n)
    {
        const char *name = dm_shift_arg(as);

        if (n < 2)
        {
            ti->error = "An optional argument without its value";
            return -EINVAL;
        }
        n -= 2;
        if (!strcasecmp(name, "defer_parity"))
            r = dm_read_arg(&defer, as, &dc->defer_parity, &ti->error);
        else if (!strcasecmp(name, "new_parity_mb"))
            r = dm_read_arg(&pool, as, &dc->new_parity_mb, &ti->error);
        else
        {
            ti->error = "Unknown optional argument";
            r = -EINVAL;
        }
        if (r)
            return r;
    }

    return 0;
}

/// @brief Creates the target
/// @details
/// Expects the path to the lower device, formatted by dcorrsetup, then the
/// optional arguments of dcorr_read_options. The superblock gives the layout,
/// and the length of the target must be the capacity it records, as dcorrsetup
/// table prints it.
///
/// Sequentially allocates and initializes all resources: work queue,
/// lower device, the superblock and its claim, see dcorr_claim, the bitmap
/// of written chunks, read on the first resume, the metadata cache and the
/// data cache.
///
/// On error at any stage, frees all previously allocated resources
/// in reverse order of allocation.
/// @param ti   DM target
/// @param argc Argument count
/// @param argv Arguments: argv[0] — path to lower device, then the optional ones
/// @return 0 on success, negative error code on failure
static int dcorr_ctr(struct dm_target *ti, unsigned int argc, char **argv)
{
    struct dm_arg_set as = {.argc = argc, .argv = argv};
    struct dcorr_ctx *dc;
    int r;

    if (argc < 1)
    {
        ti->error = "Invalid argument count: expected <device> [<#opt_args> <opt_args>...]";
        DCORR_DEV_ERR(ti, "expected the lower device\n");
        return -EINVAL;
    }

    DCORR_DEBUG("argc=%u, argv[0]=%s\n", argc, argv[0]);

    dc = kzalloc_obj(*dc, GFP_KERNEL);
    if (!dc)
    {
        ti->error = "Cannot allocate the context of the target";
        DCORR_DEV_ERR(ti, "kzalloc of the context failed\n");
        return -ENOMEM;
    }

    dc->new_parity_mb = DCORR_NEW_PARITY_MB;
    dc->trace_id = atomic_inc_return(&dcorr_tables);
    dm_consume_args(&as, 1);
    r = dcorr_read_options(ti, dc, &as);
    if (!r && as.argc)
    {
        ti->error = "Invalid argument count: expected <device> [<#opt_args> <opt_args>...]";
        r = -EINVAL;
    }
    if (r)
    {
        DCORR_DEV_ERR(ti, "bad arguments: %s\n", ti->error);
        kfree(dc);
        return r;
    }

    dc->io_wq = alloc_workqueue("dcorr_io", WQ_UNBOUND | WQ_MEM_RECLAIM, 0);
    if (!dc->io_wq)
    {
        ti->error = "alloc_workqueue failed";
        DCORR_DEV_ERR(ti, "alloc_workqueue failed\n");
        r = -ENOMEM;
        goto err_free;
    }

    sema_init(&dc->in_flight, MAX_IN_FLIGHT);
    dc->ti = ti;
    INIT_WORK(&dc->event_work, dcorr_event_work);
    dcorr_limits_init(dc->limits);

    r = dm_set_target_max_io_len(ti, DCORR_CHUNK_SECTORS);
    if (r)
    {
        ti->error = "dm_set_target_max_io_len failed";
        DCORR_DEV_ERR(ti, "dm_set_target_max_io_len failed, err=%d\n", r);
        goto err_destroy_wq;
    }
    ti->per_io_data_size = sizeof(struct lower_read);
    ti->num_flush_bios = 1;
    ti->flush_supported = true;
    ti->num_discard_bios = 1;
    ti->discards_supported = true;
    ti->num_write_zeroes_bios = 1;

    r = dm_get_device(ti, argv[0], dm_table_get_mode(ti->table), &dc->lower);
    if (r)
    {
        ti->error = "dm_get_device failed";
        DCORR_DEV_ERR(ti, "dm_get_device failed, dev=%s err=%d\n", argv[0], r);
        goto err_destroy_wq;
    }

    // Everything the driver reads or writes below is whole blocks of 4 KiB at their borders, see layout.h
    if (bdev_logical_block_size(dc->lower->bdev) > DCORR_METADATA_BLOCK_SECTORS << SECTOR_SHIFT)
    {
        ti->error = "The lower device must have logical blocks of at most 4 KiB";
        DCORR_DEV_ERR(ti, "the lower device has logical blocks of %u bytes, the metadata is written in blocks of 4096\n",
                      bdev_logical_block_size(dc->lower->bdev));
        r = -EINVAL;
        goto err_put_device;
    }

    r = superblock_read(ti, dc->lower->bdev, &dc->sb);
    if (r)
        goto err_put_device;

    if (ti->len != dc->sb.layout.capacity)
    {
        ti->error = "The length must be the capacity in the superblock, see dcorrsetup table";
        DCORR_DEV_ERR(ti, "length %llu, the superblock gives %llu\n", (unsigned long long)ti->len,
                      (unsigned long long)dc->sb.layout.capacity);
        r = -EINVAL;
        goto err_put_device;
    }

    dc->guarded = bitmap_zalloc(dc->sb.layout.groups, GFP_KERNEL);
    if (!dc->guarded)
    {
        ti->error = "bitmap of the groups under guard alloc failed";
        r = -ENOMEM;
        goto err_put_device;
    }

    if (dc->defer_parity > dc->sb.layout.parity_columns)
    {
        ti->error = "defer_parity must be at most the parity columns";
        DCORR_DEV_ERR(ti, "defer_parity %u, the device has %u parity columns\n", dc->defer_parity,
                      dc->sb.layout.parity_columns);
        r = -EINVAL;
        goto err_put_device;
    }

    r = dcorr_claim(dc);
    if (r)
        goto err_put_device;

    dc->written = written_create(ti, dc->lower->bdev, &dc->sb, &dc->stats,
                                 dm_table_get_mode(ti->table) & BLK_OPEN_WRITE);
    if (IS_ERR(dc->written))
    {
        r = PTR_ERR(dc->written);
        DCORR_DEV_ERR(ti, "written_create failed, err=%d\n", r);
        goto err_unclaim;
    }

    dc->log = stripe_log_create(ti, dc->lower->bdev, &dc->sb, &dc->stats,
                                dm_table_get_mode(ti->table) & BLK_OPEN_WRITE);
    if (IS_ERR(dc->log))
    {
        r = PTR_ERR(dc->log);
        DCORR_DEV_ERR(ti, "stripe_log_create failed, err=%d\n", r);
        goto err_destroy_written;
    }

    dc->metadata = metadata_cache_create(ti, dc->lower->bdev, &dc->sb, &dc->stats, dc->written);
    if (IS_ERR(dc->metadata))
    {
        ti->error = "metadata cache alloc failed";
        r = PTR_ERR(dc->metadata);
        DCORR_DEV_ERR(ti, "metadata_cache_create failed, err=%d\n", r);
        goto err_destroy_log;
    }

    dc->cache = cache_create(dc);
    if (IS_ERR(dc->cache))
    {
        ti->error = "cache alloc failed";
        r = PTR_ERR(dc->cache);
        DCORR_DEV_ERR(ti, "cache_create failed, err=%d\n", r);
        goto err_destroy_metadata;
    }

    if (dc->defer_parity)
    {
        r = cache_defer_enable(dc->cache, dc->new_parity_mb);
        if (r)
        {
            ti->error = "pool of the parity of new data alloc failed";
            DCORR_DEV_ERR(ti, "the pool of the parity of new data of %u MiB failed to allocate, err=%d\n",
                          dc->new_parity_mb, r);
            cache_destroy(dc->cache);
            goto err_destroy_metadata;
        }
    }

    // After everything above: dcorr_take_bitmap reads the context of another table once this is set.
    smp_store_release(&ti->private, dc);

    DCORR_DEV_INFO(ti, "mapped on dev=%s, disk capacity=%llu sec, available capacity=%llu sec\n",
                   argv[0],
                   (unsigned long long)get_capacity(dc->lower->bdev->bd_disk),
                   (unsigned long long)ti->len);

    return 0;

err_destroy_metadata:
    metadata_cache_destroy(dc->metadata);
err_destroy_log:
    stripe_log_destroy(dc->log);
err_destroy_written:
    written_destroy(dc->written);
err_unclaim:
    dcorr_unclaim(dc);
err_put_device:
    dm_put_device(ti, dc->lower);
err_destroy_wq:
    destroy_workqueue(dc->io_wq);
err_free:
    bitmap_free(dc->guarded);
    kfree(dc);
    return r;
}

/// @brief Destroys the target and frees all resources
/// @details
/// Before destroying the work queue, waits for completion of all
/// current work via flush_workqueue to ensure no resource access
/// after their release.
/// @param ti DM target
static void dcorr_dtr(struct dm_target *ti)
{
    struct dcorr_ctx *dc = ti->private;
    u64 unwritten;

    DCORR_DEBUG("dc=%p\n", dc);

    // First, so that no other table looks at the bitmap, see dcorr_take_bitmap.
    dcorr_unclaim(dc);
    cancel_work_sync(&dc->event_work);
    cache_destroy(dc->cache);
    flush_workqueue(dc->io_wq);
    destroy_workqueue(dc->io_wq);
    unwritten = written_unwritten(dc->written);
    if (unwritten)
        DCORR_DEV_ERR(ti, "%llu blocks of the bitmap are lost, as the last sync failed to write them: the chunks first written since the last good flush will read as zeros\n",
                      (unsigned long long)unwritten);
    unwritten = metadata_kept_chunks(dc->metadata);
    if (unwritten)
        DCORR_DEV_ERR(ti, "the pin marks of %llu chunks are lost, as the last sync failed: the trailing metadata of the chunks written back since the last good flush may accept their data before, and the entries of the chunks discarded are not zeroed\n",
                      (unsigned long long)unwritten);
    metadata_cache_destroy(dc->metadata);
    stripe_log_destroy(dc->log);
    written_destroy(dc->written);
    dm_put_device(ti, dc->lower);
    bitmap_free(dc->guarded);
    kfree(dc);
}

/// @brief Writes back the cache once device mapper has no bio of the device in flight
/// @details
/// Device mapper calls it before a table is replaced or destroyed, so nothing
/// written is left behind in the cache, but chunks whose write back fails.
/// Then forgets the metadata in RAM: the next resume reads each area again,
/// one request per region, which costs little and takes in what the device
/// holds; copies that differ after a failed sync are settled before a write
/// back, as after a crash. The bitmap stays, and is not read again: after a
/// sync that failed it holds bits the device does not, and the table that
/// replaces this one takes it then, see dcorr_take_bitmap. One read by a table
/// shut is forgotten, see bitmap_blocks_forget.
/// @param ti DM target
static void dcorr_postsuspend(struct dm_target *ti)
{
    struct dcorr_ctx *dc = ti->private;

    cache_suspend(dc->cache);
    metadata_drop(dc->metadata);
    bitmap_blocks_forget(&dc->written->blocks);
    if (bitmap_blocks_forget(&dc->log->blocks))
        cache_forget_logged(dc->cache);
}

/// @brief Flushes the lower device, then reads the bitmaps of written chunks and of dirty stripes on the first resume
/// @details
/// The flush comes before anything is read, at every resume, so that what the
/// table reads is durable; a table whose flushes are refused is shut until the
/// next resume, see cache_open (D50).
///
/// See bitmap_blocks_load_once: on a reload the old table is suspended by now.
/// If its suspend failed to write its bitmap of written chunks, this table
/// takes it instead, see dcorr_take_bitmap. The bitmap of dirty stripes is
/// always read from the device, which holds every bit the old table relied on,
/// and the stripes whose bit is set are marked for their resync, see
/// cache_resync_logged (D37, point 9). The areas whose pin marks a suspend that
/// failed kept, or this table took over, are read last, which pins them in a
/// table that may write, see metadata_load_kept (D52).
/// @param ti DM target
/// @return 0, or an error that fails the resume
static int dcorr_preresume(struct dm_target *ti)
{
    struct dcorr_ctx *dc = ti->private;
    struct bitmap_blocks *maps[] = {&dc->written->blocks, &dc->log->blocks};
    bool fresh = !dc->log->blocks.loaded;
    int r;

    cache_open(dc->cache);
    metadata_allow_pins(dc->metadata, !cache_writes_nothing(dc->cache));
    dcorr_take_bitmap(dc);
    r = bitmap_blocks_load_once(maps, ARRAY_SIZE(maps), cache_shut(dc->cache));
    if (!r && fresh)
    {
        const struct dcorr_layout *layout = &dc->sb.layout;

        trace_dcorr_table(dc->trace_id, DCORR_TRACE_RESUME, layout->columns - layout->parity_columns,
                          layout->parity_columns, READ_ONCE(dc->defer_parity), -1,
                          layout_group_slots(layout), (u64)layout->column_regions * layout->region_chunks,
                          DCORR_BITMAP_BLOCK_BITS, -1);
        cache_resync_logged(dc->cache);
    }
    // The areas with pin marks kept or taken over, pinned for the next sync (D52)
    if (!r)
        metadata_load_kept(dc->metadata);
    return r;
}

/// @brief Lets the cache write back by age again
/// @param ti DM target
static void dcorr_resume(struct dm_target *ti)
{
    struct dcorr_ctx *dc = ti->private;

    cache_resume(dc->cache);
}

/// @brief Reports the state of the target to dmsetup
/// @details
/// STATUSTYPE_INFO (dmsetup status) gives the counters of struct dcorr_stats
/// and the numbers of dirty and failed entries of the cache, positional, in
/// the order and with the meaning that "Interface" in docs/en/ARCHITECTURE.md
/// lists; a new counter is added at the end. STATUSTYPE_TABLE (dmsetup table)
/// gives the lower device as major:minor, then the optional arguments that
/// differ from their defaults, D as it is now, so that the line loads again.
/// STATUSTYPE_IMA gives nothing yet.
/// @param ti           DM target
/// @param type         What to report
/// @param status_flags Flags of the request, unused
/// @param result       Buffer for the text
/// @param maxlen       Size of the buffer
static void dcorr_status(struct dm_target *ti, status_type_t type,
                         unsigned int status_flags, char *result, unsigned int maxlen)
{
    struct dcorr_ctx *dc = ti->private;
    struct dcorr_stats *stats = &dc->stats;
    unsigned long dirty, failed, resync, deferred;
    unsigned int sz = 0;

    switch (type)
    {
    case STATUSTYPE_INFO:
        cache_counters(dc->cache, &dirty, &failed, &resync, &deferred);
        DMEMIT("%llu %llu %llu %llu %lu %lu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %llu %lu %llu %llu %llu %llu %llu %llu %lu %u %llu %llu %u",
               (unsigned long long)atomic64_read(&stats->map_waits),
               (unsigned long long)atomic64_read(&stats->free_waits),
               (unsigned long long)atomic64_read(&stats->busy_waits),
               (unsigned long long)atomic64_read(&stats->read_waits),
               dirty, failed,
               (unsigned long long)atomic64_read(&stats->metadata_loads),
               (unsigned long long)atomic64_read(&stats->metadata_waits),
               (unsigned long long)atomic64_read(&stats->trail_errors),
               (unsigned long long)atomic64_read(&stats->crowded_flushes),
               (unsigned long long)atomic64_read(&stats->barriers),
               (unsigned long long)atomic64_read(&stats->settle_reads),
               (unsigned long long)atomic64_read(&stats->settle_mismatches),
               (unsigned long long)atomic64_read(&stats->unwritten_reads),
               (unsigned long long)atomic64_read(&stats->read_only_blocks),
               (unsigned long long)atomic64_read(&stats->single_blocks),
               (unsigned long long)atomic64_read(&stats->bad_superblocks),
               (unsigned long long)atomic64_read(&stats->bitmap_write_errors),
               (unsigned long long)atomic64_read(&stats->refused_writes),
               (unsigned long long)atomic64_read(&stats->discards),
               (unsigned long long)atomic64_read(&stats->discarded_chunks),
               (unsigned long long)atomic64_read(&stats->read_errors),
               (unsigned long long)atomic64_read(&stats->crc_mismatches),
               (unsigned long long)atomic64_read(&stats->write_errors),
               (unsigned long long)atomic64_read(&stats->metadata_read_errors),
               (unsigned long long)atomic64_read(&stats->flush_errors),
               (unsigned long long)atomic64_read(&stats->streets),
               (unsigned long long)atomic64_read(&stats->stripe_ops),
               (unsigned long long)atomic64_read(&stats->stale_stripes),
               (unsigned long long)atomic64_read(&stats->rmw_chunks),
               (unsigned long long)atomic64_read(&stats->rmw_parity),
               (unsigned long long)atomic64_read(&stats->parity_waits),
               resync,
               (unsigned long long)atomic64_read(&stats->log_writes),
               (unsigned long long)atomic64_read(&stats->log_errors),
               (unsigned long long)atomic64_read(&stats->deferred_chunks),
               (unsigned long long)atomic64_read(&stats->defer_reads),
               (unsigned long long)atomic64_read(&stats->catch_ups),
               (unsigned long long)atomic64_read(&stats->new_parity_full),
               deferred,
               bitmap_weight(dc->guarded, dc->sb.layout.groups),
               (unsigned long long)atomic64_read(&stats->rebuilt),
               (unsigned long long)atomic64_read(&stats->rebuild_failed),
               cache_shut(dc->cache));
        break;
    case STATUSTYPE_TABLE:
    {
        unsigned int defer = READ_ONCE(dc->defer_parity);
        unsigned int n = (defer ? 2 : 0) + (dc->new_parity_mb != DCORR_NEW_PARITY_MB ? 2 : 0);

        DMEMIT("%s", dc->lower->name);
        if (n)
            DMEMIT(" %u", n);
        if (defer)
            DMEMIT(" defer_parity %u", defer);
        if (dc->new_parity_mb != DCORR_NEW_PARITY_MB)
            DMEMIT(" new_parity_mb %u", dc->new_parity_mb);
        break;
    }
    case STATUSTYPE_IMA:
        result[0] = '\0';
        break;
    }
}

/// @brief Takes a message of dmsetup message: `defer_parity <D>` sets D of deferred parity (D39)
/// @details
/// D goes from 0 to the parity columns of the device. The first D above 0
/// allocates the pool of the parity of new data, of the size the table gave,
/// kept until the table goes, see cache_defer_enable. A lower D has the
/// stripes over it caught up first (D39, point 3), see cache_catch_up_first.
/// @param ti     DM target
/// @param argc   Number of words of the message
/// @param argv   The words
/// @param result Buffer for an answer, unused
/// @param maxlen Size of the buffer
/// @return 0; -EINVAL for a message not understood or a value out of range; or -ENOMEM if the pool could not be
/// allocated, D left as it was
static int dcorr_message(struct dm_target *ti, unsigned int argc, char **argv, char *result, unsigned int maxlen)
{
    struct dcorr_ctx *dc = ti->private;
    unsigned int value;

    if (argc == 2 && !strcasecmp(argv[0], "defer_parity"))
    {
        if (kstrtouint(argv[1], 10, &value) || value > dc->sb.layout.parity_columns)
        {
            DCORR_DEV_ERR(ti, "defer_parity takes 0 to %u, got %s\n", dc->sb.layout.parity_columns, argv[1]);
            return -EINVAL;
        }
        if (value)
        {
            int r = cache_defer_enable(dc->cache, dc->new_parity_mb);

            if (r)
            {
                DCORR_DEV_ERR(ti, "the pool of the parity of new data of %u MiB failed to allocate, err=%d: D stays %u\n",
                              dc->new_parity_mb, r, READ_ONCE(dc->defer_parity));
                return r;
            }
        }
        // Fully ordered: the worker that sees catch_up_first sees the lower D
        if (value < xchg(&dc->defer_parity, value))
            set_bit(0, &dc->catch_up_first);
        trace_dcorr_table(dc->trace_id, DCORR_TRACE_SET_D, -1, -1, value, -1, 0, 0, 0, -1);
        return 0;
    }

    DCORR_DEV_ERR(ti, "unknown message %s with %u words\n", argc ? argv[0] : "", argc);
    return -EINVAL;
}

/// @brief Gives device mapper the lower device, the range of it the layout uses
/// @details
/// Device mapper stacks the limits of the lower device into those of the
/// target through it, before dcorr_io_hints, checks that the area lies on the
/// device, and offers write zeroes only if the lower device has it.
static int dcorr_iterate_devices(struct dm_target *ti, iterate_devices_callout_fn fn, void *data)
{
    struct dcorr_ctx *dc = ti->private;

    return fn(ti, dc->lower, 0, dc->sb.layout.lower_sectors, data);
}

/// @brief Sets the limits of the queue the target needs, over those of the lower device
/// @details
/// What the target does itself replaces what it took from the lower device:
/// - a chunk of 4 KiB is the smallest write that does not make the cache
///   merge, and the unit of the CRC work, so it is the physical block and the
///   minimal I/O, unless the lower device has larger ones; the alignment of the
///   lower device says nothing of the layout on top;
/// - the optimal I/O is the k interleave units of one index, which hold whole
///   stripes (D45), so that a filesystem aligns its stripe width to them; that
///   of the lower device says nothing of the layout on top;
/// - discards in whole chunks, of any length: device mapper does not split
///   them at max_io_len, only the block layer by these limits; they are not
///   passed down, so whatever the lower device allows does not matter;
/// - write zeroes of any length, carried out in the cache, see
///   cache_write_zeroes; device mapper turns it off when the lower device has
///   none, as then nothing says that zeroing is cheap there;
/// - no polling, as every request completes from a workqueue, and no stable
///   pages, as a write is copied into the cache.
///
/// The logical block of the device on top is that of the lower device, which
/// device mapper takes before this: 512 bytes or 4 KiB, as the constructor
/// refuses larger ones. Over 4 KiB every request from above is whole chunks.
/// A zoned lower device is refused by device mapper, as the target is not zoned.
static void dcorr_io_hints(struct dm_target *ti, struct queue_limits *limits)
{
    const struct dcorr_layout *layout = &((struct dcorr_ctx *)ti->private)->sb.layout;

    limits->physical_block_size = max_t(unsigned int, limits->physical_block_size, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
    limits->io_min = max_t(unsigned int, limits->io_min, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
    limits->io_opt = (layout->columns - layout->parity_columns) * layout->unit_chunks *
                     (DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
    limits->alignment_offset = 0;

    limits->discard_granularity = DCORR_CHUNK_SECTORS << SECTOR_SHIFT;
    limits->discard_alignment = 0;
    limits->max_hw_discard_sectors = UINT_MAX >> SECTOR_SHIFT;

    limits->max_write_zeroes_sectors = UINT_MAX >> SECTOR_SHIFT;
    limits->max_hw_wzeroes_unmap_sectors = 0;

    limits->features &= ~(BLK_FEAT_POLL | BLK_FEAT_STABLE_WRITES);
}

static struct target_type dcorr_target_type = {
    .name = "dcorr",
    .version = {1, 1, 0},
    .module = THIS_MODULE,
    .ctr = dcorr_ctr,
    .dtr = dcorr_dtr,
    .map = dcorr_map,
    .postsuspend = dcorr_postsuspend,
    .preresume = dcorr_preresume,
    .resume = dcorr_resume,
    .status = dcorr_status,
    .message = dcorr_message,
    .iterate_devices = dcorr_iterate_devices,
    .io_hints = dcorr_io_hints,
};

/// @brief Registers the DM target on module load
/// @return 0 on success, negative error code on failure
static int __init dcorr_init(void)
{
    int r;

    DCORR_DEBUG("loading\n");
    gf_init();
    r = dm_register_target(&dcorr_target_type);

    if (r)
        DCORR_ERR("dm_register_target failed, err=%d\n", r);
    else
        DCORR_INFO("module loaded\n");

    return r;
}

/// @brief Exit point for the DM target on module unload
static void __exit dcorr_exit(void)
{
    DCORR_DEBUG("unloading\n");
    dm_unregister_target(&dcorr_target_type);
    DCORR_INFO("module unloaded\n");
}

module_init(dcorr_init);
module_exit(dcorr_exit);
