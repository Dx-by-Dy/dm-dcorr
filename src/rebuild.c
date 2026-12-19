#include <linux/bio.h>
#include <linux/blkdev.h>

#include "dm-dcorr.h"
#include "cache_internal.h"
#include "data_crc.h"
#include "gf.h"
#include "log.h"
#include "metadata.h"
#include "new_parity.h"
#include "read.h"
#include "waits.h"
#include "written.h"

/*
 * The rebuild at a read (D42). A read from above whose lower read failed, or
 * whose sectors failed their CRC, is handed to the worker, which rebuilds it
 * as a stripe operation: once nothing is in flight on its stripe and no parity
 * entry of it holds anything, the parity on the device encodes the data on the
 * device. The worker reads every member of the stripe again, finds the
 * erasures, the sectors of the range of the read that fail their read or
 * their CRC, solves the code for those of the chunk read at each offset, and
 * takes a value only if a copy of the CRC of the chunk accepts it, trying
 * each choice of the parities in turn, as a stale one may pass its own CRC
 * by the trailing copy in a stripe marked for its resync. Of a fresh chunk,
 * written back since the last sync, only the leading copy counts, for the
 * members read as for the value taken: the trailing one may still accept the
 * data before a write the drive lost, and a parity a refused flush dropped
 * gives that data back (D51). The read
 * gets the data, and the sectors rebuilt are written in place, without parity
 * and without the bit of the log: the parity encodes them already.
 *
 * In a stripe with deferred members (D39) the parity on the device encodes
 * their old data: a member not deferred is solved with them among the
 * unknowns, within the strict protection m - D; a deferred one is solved from
 * the parity of new data in RAM, which encodes the deferred members alone, the
 * others as zeros, and is never lost (D42, point 3).
 *
 * In a stripe marked for its resync, whose parity may lag behind its data, a
 * value is taken only if both copies of the CRC of the chunk accept it: they
 * differ while a write back of the chunk is not synced, and the trailing one
 * may then accept the data before it (D42, point 4). Or if the leading copy
 * accepts it and the sector was written back since the last sync: the leading
 * copy then holds the CRC of what the device holds, which after a crash it may
 * not. With one copy lost the read fails until the scrub, as one whose
 * metadata is lost in both copies does, unless the copy left is the leading
 * one of a sector so written: the trailing one cannot show that the other agrees.
 *
 * In a marked stripe the parity on the device may still encode the data of a
 * member that a discard cleared since (D44), so a sector that the first try
 * does not rebuild, with the cleared members as zeros, is tried three times
 * more: with all of them among the unknowns, if the parities suffice; each by
 * its entry: as zeros if its CRCs are zeros in both copies, known with its
 * data below if a copy of its CRC accepts it, unchecked if a copy holds the
 * tombstone, which the sync leaves there while the parity may still encode
 * that data, and an unknown if not, as when it is damaged below, fails its
 * read or has its metadata lost; and the same with those with a tombstone
 * among the unknowns too, as the parity may no longer encode it. A wrong try is
 * safe, as the CRC of the chunk read rejects what it gives. These members are
 * read quietly: an error of theirs is no error of the device, as no read from
 * above wants their data.
 *
 * A stripe operation, a resync or a catch-up, rebuilds the same way a member
 * it reads that fails, and writes it in place before it computes the parity,
 * see cache_op_rebuild (D42, point 4).
 *
 * The trace (D40) has Rebuild once the worker decided, with the other members
 * it found erased where it solved, the cleared members unknown at the third
 * try among them, and RepairDone after the write in place; a stripe operation
 * has them in OpReadDone. The model counts a member damaged anywhere as an
 * erasure, and holds one value for each write, both copies accepting the last
 * two until the next sync: a rebuild that passes with more members erased
 * than parities, at different offsets, one whose CRCs are lost, one that fails
 * in a marked stripe with a copy lost, and one that takes a value in a marked
 * stripe where a data member written back since the last sync has copies of
 * its CRC that agree, as the same data written again, are Outside it. So is
 * one that passes by the second try with the cleared members, or the fourth
 * with those with a tombstone, and the erasures more than the parities, at
 * different offsets, and one whose third or fourth try has a cleared member
 * unknown with its metadata lost.
 */

/// @brief Whether the worker may rebuild a read now, see cache_rebuild_ready
enum cache_rebuild_ready
{
    /// @brief Nothing in flight on its stripe and no parity entry of it in the cache
    CACHE_REBUILD_NOW,

    /// @brief Its chunk has an entry in the cache: after the write back of it
    CACHE_REBUILD_LATER,

    /// @brief Its chunk failed to write back, or the table is shut with data or parity of the stripe in RAM: the
    /// read fails
    CACHE_REBUILD_REFUSED,
};

/// @brief Hands a read with an erasure to the worker, which rebuilds and completes it
/// @details Expected execution context - process, lower_read_complete.
void cache_queue_rebuild(struct cache *cache, struct lower_read *read)
{
    spin_lock(&cache->lock);
    list_add_tail(&read->rebuild, &cache->rebuilds);
    spin_unlock(&cache->lock);
    cache_kick(cache);
}

/// @brief Waits until the stripe of a slot may be rebuilt
/// @details
/// As for a stripe operation, see cache_stripes_ready: the worker waits for the
/// jobs in flight on the stripe, and writes back the dirty parity entries, so
/// that the parity on the device encodes the data on the device, unless the
/// stripe is marked for its resync. Only the worker starts write backs, so this
/// holds until it goes on. A write back that fails to sync marks the stripes it
/// gives up, whose parity entries then hold nothing, so the loop goes on. A
/// table shut writes nothing back, see cache_open: with an entry left by a
/// suspend that failed the parity on the device may not be that of the data.
///
/// Expected execution context - the worker, may sleep.
/// @param slot The slot of the chunk read
static enum cache_rebuild_ready cache_rebuild_ready(struct cache *cache, u64 slot)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    u64 first = layout_member_slot(layout, slot, 0);
    enum cache_rebuild_ready ready;

    spin_lock(&cache->lock);
    for (;;)
    {
        struct cache_entry *entry;
        LIST_HEAD(picked);
        bool dirty = false;
        bool busy;

        entry = cache_find(cache, slot);
        if (entry)
        {
            ready = entry->state == CACHE_FAILED || cache->shut ? CACHE_REBUILD_REFUSED : CACHE_REBUILD_LATER;
            break;
        }

        busy = cache_stripes_busy(cache, first, first, false);
        for (unsigned int i = 0; i < cache->parity_columns; i++)
        {
            entry = cache_find(cache, cache_parity_slot(cache, slot, i));
            if (!entry)
                continue;
            dirty |= entry->state == CACHE_DIRTY;
            busy |= entry->state != CACHE_DIRTY;
        }
        if (!busy && !dirty)
        {
            ready = CACHE_REBUILD_NOW;
            break;
        }
        if (cache->shut)
        {
            ready = CACHE_REBUILD_REFUSED;
            break;
        }
        if (busy)
        {
            cache_wait(cache);
            continue;
        }

        cache_pick_parity(cache, &picked, true);
        spin_unlock(&cache->lock);
        cache_write_back_picked_parity(cache, &picked);
        spin_lock(&cache->lock);
    }
    spin_unlock(&cache->lock);

    return ready;
}

/// @brief Reads or writes sectors of a chunk on the lower device from or into a page at their place in the chunk
/// @return 0, or the error of the I/O
static int cache_rebuild_io(struct cache *cache, u64 slot, struct page *page, unsigned int first,
                            unsigned int sectors, enum req_op op)
{
    struct bio_vec bvec;
    struct bio bio;
    int r;

    bio_init(&bio, cache->dc->lower->bdev, &bvec, 1, op);
    bio.bi_iter.bi_sector = layout_slot_start(&cache->dc->sb.layout, slot) + first;
    __bio_add_page(&bio, page, sectors << SECTOR_SHIFT, first << SECTOR_SHIFT);
    r = dcorr_submit_bio_wait(&bio);
    bio_uninit(&bio);

    return r;
}

/// @brief Reads a member of the stripe of a read again, into the page of its column
/// @details
/// The sectors in range that fail their CRC, or all of them if the read fails
/// or the metadata of the chunk is lost in both copies, are its erasures. Those
/// of another member than the one read are errors found now: counted, logged,
/// and their group goes under guard; those of the member read were counted by
/// its read.
/// @param own   Whether it is the member read
/// @param range The sectors of the read
/// @param md     Set to the copies of the entry of the chunk
/// @param lost   Set if the metadata of the chunk is lost in both copies
/// @param copies Set to the copies of it held, see metadata_copy_entries
/// @param fresh  Set to its sectors written back since the last sync, see metadata_copy_entries
/// @param again  Set to its sectors whose copies of the CRC agree though it was written back since the last sync,
///               as the same data written again may
/// @return Its erasures, a bit for each sector of the chunk
static u8 cache_rebuild_member(struct cache *cache, u64 member, struct page *page, bool own, u8 range,
                               struct metadata_entry md[METADATA_COPIES], bool *lost, u8 *copies, u8 *fresh, u8 *again)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    sector_t sector = layout_crc_sector(layout, member);
    const u8 *data = page_address(page);
    unsigned int mismatches = 0;
    u8 erased = 0;
    bool written;
    int r;

    *again = 0;
    *lost = metadata_copy_entries(dc->metadata, member, md, &written, copies, fresh) != BLK_STS_OK;
    if (*lost)
        return range;
    for (unsigned int i = 0; written && i < DCORR_CHUNK_SECTORS; i++)
    {
        if (md[METADATA_LEAD].crc[i] == md[METADATA_TRAIL].crc[i])
            *again |= BIT(i);
    }

    r = cache_rebuild_io(cache, member, page, 0, DCORR_CHUNK_SECTORS, REQ_OP_READ);
    if (r)
    {
        if (!own)
        {
            atomic64_inc(&cache->stats->read_errors);
            dcorr_error(dc->ti, layout_slot_group(layout, member));
            DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "the read of the chunk at lower sector %llu failed, err=%d, read to rebuild a member of its stripe\n",
                                (unsigned long long)layout_slot_start(layout, member), r);
        }
        return range;
    }

    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        __le64 crc;

        if (!(range & BIT(i)))
            continue;
        crc = data_crc_sector(dc->sb.salt_crc, sector + i, data + (i << SECTOR_SHIFT));
        if (crc != md[METADATA_LEAD].crc[i] && ((*fresh & BIT(i)) || crc != md[METADATA_TRAIL].crc[i]))
        {
            erased |= BIT(i);
            mismatches++;
        }
    }

    if (mismatches && !own)
    {
        atomic64_add(mismatches, &cache->stats->crc_mismatches);
        dcorr_error(dc->ti, layout_slot_group(layout, member));
        DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_STRIPE_MEMBER, "CRC mismatch in %u sectors of the chunk at sector %llu (lower sector %llu), read to rebuild a member of its stripe\n",
                            mismatches, (unsigned long long)sector,
                            (unsigned long long)layout_slot_start(layout, member));
    }

    return erased;
}

/// @brief Solves the code for the member read at one offset of its chunk, into the page of its column
/// @details
/// The unknowns are the data members erased at the offset, the member read
/// among them, n of them, solved with the n parities given. With A the
/// coefficients of the unknowns in those parities and c the row of the member
/// read in the inverse of A, the member is the sum over the parities p of c_p
/// times p, plus the sum over the data members d known of (the sum over p of
/// c_p times the coefficient of d in p) times d: the parities less the data
/// known, solved for the member. A data member whose bit in the bitmap of
/// written chunks is clear counts as zeros (D38).
/// @param pages   The page of each column, read again
/// @param erased  The erasures of each column
/// @param zero    Whether each column counts as zeros
/// @param own     The column of the member read
/// @param i       The offset, a sector of the chunk
/// @param unknown The data columns erased at the offset, in order
/// @param at      The index of own among them
/// @param n       Their number
/// @param parity  The parities to solve with, n indices from 0 to m - 1
static void cache_rebuild_sector(struct cache *cache, struct page *const *pages, const u8 *erased, const bool *zero,
                                 unsigned int own, unsigned int i, const u8 *unknown, unsigned int at,
                                 unsigned int n, const u8 *parity)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    unsigned int m = layout->parity_columns;
    unsigned int data_columns = layout->columns - m;
    u8 *out = (u8 *)page_address(pages[own]) + (i << SECTOR_SHIFT);
    u8 *a = cache->rebuild_matrix;
    u8 *inverse = cache->rebuild_inverse;

    for (unsigned int r = 0; r < n; r++)
    {
        for (unsigned int u = 0; u < n; u++)
            a[r * n + u] = gf_coef(m, parity[r], unknown[u]);
    }
    memset(out, 0, SECTOR_SIZE);
    // A Cauchy matrix scaled by rows and columns: every square part of it is invertible
    if (WARN_ON_ONCE(gf_invert(a, inverse, n)))
        return;
    for (unsigned int r = 0; r < n; r++)
    {
        const u8 *p = (const u8 *)page_address(pages[data_columns + parity[r]]) + (i << SECTOR_SHIFT);

        if (!zero[data_columns + parity[r]])
            gf_mul_add(out, p, inverse[at * n + r], SECTOR_SIZE);
    }
    for (unsigned int c = 0; c < data_columns; c++)
    {
        u8 coef = 0;

        if ((erased[c] & BIT(i)) || zero[c])
            continue;
        for (unsigned int r = 0; r < n; r++)
            coef ^= gf_mul(inverse[at * n + r], gf_coef(m, parity[r], c));
        gf_mul_add(out, (const u8 *)page_address(pages[c]) + (i << SECTOR_SHIFT), coef, SECTOR_SIZE);
    }
}

/// @brief Solves one erased sector of the chunk read for a try, and checks it against the copies of its CRC
/// @details
/// Each choice of as many parities not erased at the offset as unknowns
/// there is tried in turn, in the order of their columns, until a value
/// passes: a parity may be stale and still pass its CRC by the trailing copy,
/// in a stripe marked for its resync, and the next choice then gives the
/// right value. With no bound, by decision of the user on 2026-12-11, see
/// TODO_OPTIMIZATION.md. The value is taken if a copy of the CRC accepts it,
/// the leading one for a sector written back since the last sync (D51);
/// in a stripe marked for its resync if the leading copy accepts it and
/// either the trailing one does too or the sector was written back since the
/// last sync, so that the leading copy holds the CRC of what the device
/// holds (D42, point 4). The trailing copy alone never decides there.
/// @param md     The copies of the entry of the chunk read
/// @param copies The copies of it held, see metadata_copy_entries
/// @param fresh  Its sectors written back since the last sync
/// @param erased The erasures of each column for the try
/// @param zero   Whether each column counts as zeros for the try
/// @return Whether the sector is rebuilt, in the page of its column
static bool cache_rebuild_take(struct cache *cache, u64 slot, const struct metadata_entry md[METADATA_COPIES],
                               u8 copies, u8 fresh, bool marked, const u8 *erased, const bool *zero, unsigned int i)
{
    const struct dcorr_layout *layout = &cache->dc->sb.layout;
    unsigned int m = layout->parity_columns;
    unsigned int data_columns = layout->columns - m;
    unsigned int own = layout_slot_column(layout, slot);
    const u8 *data = page_address(cache->stripe_pages[own]);
    sector_t sector = layout_crc_sector(layout, slot) + i;
    u8 unknown[DCORR_MAX_COLUMNS];
    u8 good[DCORR_MAX_COLUMNS];
    u8 choice[DCORR_MAX_COLUMNS];
    u8 parity[DCORR_MAX_COLUMNS];
    unsigned int n = 0;
    unsigned int g = 0;
    unsigned int at = 0;

    for (unsigned int c = 0; c < data_columns; c++)
    {
        if (!(erased[c] & BIT(i)))
            continue;
        if (c == own)
            at = n;
        unknown[n++] = c;
    }
    for (unsigned int p = 0; p < m; p++)
    {
        if (!(erased[data_columns + p] & BIT(i)))
            good[g++] = p;
    }
    if (g < n)
        return false;

    // The choices of n of the g parities not erased, as indices into good, the first one first
    for (unsigned int r = 0; r < n; r++)
        choice[r] = r;
    for (;;)
    {
        bool lead;
        bool trail;
        __le64 crc;
        int r;

        for (r = 0; r < n; r++)
            parity[r] = good[choice[r]];
        cache_rebuild_sector(cache, cache->stripe_pages, erased, zero, own, i, unknown, at, n, parity);
        crc = data_crc_sector(cache->dc->sb.salt_crc, sector, data + (i << SECTOR_SHIFT));
        lead = (copies & BIT(METADATA_LEAD)) && crc == md[METADATA_LEAD].crc[i];
        trail = (copies & BIT(METADATA_TRAIL)) && crc == md[METADATA_TRAIL].crc[i];
        // The trailing copy may accept the data before a write back not synced, and in a marked stripe after a
        // crash the leading one data that never reached the device
        if (marked ? lead && (trail || (fresh & BIT(i))) : lead || (trail && !(fresh & BIT(i))))
            return true;

        // The next choice: the last index that can still move moves, those after it follow it
        for (r = n - 1; r >= 0 && choice[r] == g - n + r; r--)
            ;
        if (r < 0)
            return false;
        choice[r]++;
        for (unsigned int s = r + 1; s < n; s++)
            choice[s] = choice[s - 1] + 1;
    }
}

/// @brief Reads a data member whose bit in the bitmap of written chunks is clear, for the third try of a rebuild
/// @details
/// Quietly: a read from above never wants its data, so neither a failed read
/// nor a CRC that fails is an error of the device. A sector whose CRCs are
/// zeros in both copies counts as zeros, as the parity encodes it then or
/// the CRC of the chunk rebuilt rejects what it gives (D44); it is not read
/// if no other sector needs it. The other sectors of range are known if a
/// copy of their CRC accepts their data, or unchecked if a copy holds the
/// tombstone, as the parity may still encode that data, and unknowns of the
/// try if not or if the read fails.
/// @param member The slot of the member
/// @param page   The page of its column
/// @param range  The sectors wanted
/// @param known  Set to the sectors of range whose data a copy of their CRC accepts or a tombstone leaves
///               unchecked, in the page
/// @param zeros  Set to the sectors of range whose CRCs are zeros in both copies
/// @param tombs  Set to the sectors of range, not zeros, whose CRC is the tombstone in a copy, read or not
/// @param again  Set to the known sectors whose copies of the CRC agree though it was written back since the last
///               sync, see cache_rebuild_member
/// @return Whether its metadata is lost in both copies
static bool cache_rebuild_cleared(struct cache *cache, u64 member, struct page *page, u8 range, u8 *known, u8 *zeros,
                                  u8 *tombs, u8 *again)
{
    struct dcorr_ctx *dc = cache->dc;
    sector_t sector = layout_crc_sector(&dc->sb.layout, member);
    struct metadata_entry md[METADATA_COPIES];
    const u8 *data = page_address(page);
    bool written;

    *known = 0;
    *zeros = 0;
    *tombs = 0;
    *again = 0;
    if (metadata_copy_entries(dc->metadata, member, md, &written, NULL, NULL) != BLK_STS_OK)
        return true;
    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        if (!(range & BIT(i)))
            continue;
        if (!md[METADATA_LEAD].crc[i] && !md[METADATA_TRAIL].crc[i])
            *zeros |= BIT(i);
        else if (metadata_crc_tomb(md[METADATA_LEAD].crc[i]) || metadata_crc_tomb(md[METADATA_TRAIL].crc[i]))
            *tombs |= BIT(i);
    }
    if (!(range & ~*zeros) || cache_rebuild_io(cache, member, page, 0, DCORR_CHUNK_SECTORS, REQ_OP_READ))
        return false;

    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        __le64 crc;

        if (!(range & ~*zeros & BIT(i)))
            continue;
        if (*tombs & BIT(i))
        {
            *known |= BIT(i);
            continue;
        }
        crc = data_crc_sector(dc->sb.salt_crc, sector + i, data + (i << SECTOR_SHIFT));
        if (crc != md[METADATA_LEAD].crc[i] && crc != md[METADATA_TRAIL].crc[i])
            continue;
        *known |= BIT(i);
        if (written && md[METADATA_LEAD].crc[i] == md[METADATA_TRAIL].crc[i])
            *again |= BIT(i);
    }

    return false;
}

/// @brief Rebuilds the sectors of a chunk that are erasures into the page of its column, and writes them in place
/// @details
/// Each member of the stripe is read again, see cache_rebuild_member; one
/// whose bit in the bitmap of written chunks is clear counts as zeros and is
/// not read. The sectors in range that now pass are taken as read, the
/// others are solved for, see cache_rebuild_take, and taken only if a copy
/// of the CRC of the chunk accepts them, both in a stripe marked for its
/// resync or the leading one for a sector written back since the last sync
/// (D42, point 4). Those
/// rebuilt are written in place, each run of them apart, as the range may have
/// gaps; a failed write is an error of its own, and
/// leaves the chunk damaged, which the next read rebuilds again (D42, point 5).
/// A table that writes nothing, shut or read only, does not write them, see
/// cache_writes_nothing, and each read of the chunk rebuilds it again (D53).
///
/// In a marked stripe a sector that this first try does not rebuild is tried
/// with the cleared data members among the unknowns, then each by its entry,
/// see cache_rebuild_cleared, read once a sector needs them, then the same
/// with those with a tombstone among the unknowns too (D44).
///
/// In a stripe with deferred members (D42, point 3), a member not deferred is
/// solved from the parity on the device with the deferred members as unknowns
/// at every offset, not read; a deferred member from the parity of new data,
/// copied into the pages of the parity columns, with only the deferred members
/// read, those cleared by a discard since among the unknowns, as the parity
/// of new data still encodes their data, and the others as zeros. Nothing
/// writes back meanwhile, as only the worker starts write backs, so the entry
/// of the pool stays as it is.
///
/// The caller emits the trace, see struct cache_rebuild_result.
///
/// Expected execution context - the worker, may sleep, with nothing in flight on the stripe and no parity entry of
/// it holding anything, and the areas of the metadata unpinned if too many were busy, see cache_crowded_flush.
/// @param slot   The slot of the chunk, whose bit in the bitmap of written chunks is set
/// @param range  The sectors of the chunk wanted
/// @param marked Whether its stripe is marked for its resync
/// @param result Set to what was done
/// @return 0 once the sectors of range are in cache->stripe_pages at the column of the chunk, or -EIO if a sector
/// could not be rebuilt
int cache_rebuild_chunk(struct cache *cache, u64 slot, u8 range, bool marked, struct cache_rebuild_result *result)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    unsigned int columns = layout->columns;
    unsigned int own = layout_slot_column(layout, slot);
    unsigned int data_columns = columns - layout->parity_columns;
    struct page *const *pages = cache->stripe_pages;
    struct new_parity_pool *pool = cache_new_parity(cache);
    struct new_parity *entry = pool ? new_parity_find(pool, cache_stripe_index(cache, slot)) : NULL;
    u64 deferred = entry ? entry->columns : 0;
    bool from_new = deferred & BIT_ULL(own);
    struct metadata_entry own_md[METADATA_COPIES];
    u8 erased[DCORR_MAX_COLUMNS];
    bool zero[DCORR_MAX_COLUMNS];
    u8 try_erased[DCORR_MAX_COLUMNS];
    bool try_zero[DCORR_MAX_COLUMNS];
    u8 known[DCORR_MAX_COLUMNS];
    u8 zeros[DCORR_MAX_COLUMNS];
    u8 tombs[DCORR_MAX_COLUMNS];
    u64 cleared = 0;
    u64 entombed = 0;
    u64 cleared_lost = 0;
    u64 named = 0;
    u8 own_copies = 0;
    u8 own_fresh = 0;
    u8 again = 0;
    u8 below_again = 0;
    bool below = false;
    bool third_lost = false;
    bool second = false;
    unsigned int first;
    unsigned int last;
    int r;

    *result = (struct cache_rebuild_result){};

    for (unsigned int c = 0; c < columns; c++)
    {
        u64 member = layout_member_slot(layout, slot, c);
        struct metadata_entry md[METADATA_COPIES];
        u8 member_again;
        u8 copies;
        u8 fresh;
        bool lost;

        erased[c] = 0;
        if (from_new && c >= data_columns)
        {
            memcpy_page(pages[c], 0, entry->pages[c - data_columns], 0, DCORR_CHUNK_SECTORS << SECTOR_SHIFT);
            zero[c] = false;
            continue;
        }
        // Not read: zeros in the parity of new data, or unknowns of the parity on the device
        if (c < data_columns && from_new != !!(deferred & BIT_ULL(c)))
        {
            zero[c] = from_new;
            continue;
        }
        zero[c] = !written_test(dc->written, member);
        if (zero[c])
        {
            if (c < data_columns)
                cleared |= BIT_ULL(c);
            continue;
        }
        erased[c] = cache_rebuild_member(cache, member, pages[c], c == own, range, c == own ? own_md : md, &lost,
                                         &copies, &fresh, &member_again);
        if (c < data_columns)
            again |= member_again;
        if (c == own)
        {
            own_copies = copies;
            own_fresh = fresh;
        }
        // Without its CRCs nothing would check what is rebuilt (D42, point 6)
        if (c == own && lost)
        {
            result->outside = true;
            return -EIO;
        }
    }

    for (unsigned int c = 0; c < columns; c++)
        if (c != own && (erased[c] & erased[own]))
            result->others |= BIT_ULL(c);
    // The deferred members cleared by a discard are unknowns of the parity of new data, which encodes their data
    // until the resync (D44); the parity on the device encodes the old data of all the deferred members
    for (unsigned int c = 0; c < data_columns; c++)
    {
        if (from_new ? !(cleared & BIT_ULL(c)) : !(deferred & BIT_ULL(c)))
            continue;
        erased[c] = 0xff;
        zero[c] = false;
    }
    if (from_new || !marked)
        cleared = 0;

    for (unsigned int i = 0; i < DCORR_CHUNK_SECTORS; i++)
    {
        if (!(erased[own] & BIT(i)))
            continue;
        if (cache_rebuild_take(cache, slot, own_md, own_copies, own_fresh, marked, erased, zero, i))
            continue;
        if (!cleared)
            goto failed;

        // The second try: the cleared members among the unknowns, if the parities suffice
        for (unsigned int c = 0; c < columns; c++)
        {
            bool tried = cleared & BIT_ULL(c);

            try_erased[c] = erased[c] | (tried ? BIT(i) : 0);
            try_zero[c] = zero[c] && !tried;
        }
        if (cache_rebuild_take(cache, slot, own_md, own_copies, own_fresh, marked, try_erased, try_zero, i))
        {
            second = true;
            continue;
        }

        // The third try: each cleared member by its entry, zeros, known with its data below, unchecked with a
        // tombstone, or an unknown
        if (!below)
        {
            for (unsigned int c = 0; c < data_columns; c++)
            {
                u8 member_again;

                if (!(cleared & BIT_ULL(c)))
                    continue;
                if (cache_rebuild_cleared(cache, layout_member_slot(layout, slot, c), pages[c], erased[own],
                                          &known[c], &zeros[c], &tombs[c], &member_again))
                    cleared_lost |= BIT_ULL(c);
                below_again |= member_again;
            }
            below = true;
        }
        // Then the fourth: those with a tombstone among the unknowns too, as the parity may no longer encode their
        // data below
        for (unsigned int fourth = 0; fourth < 2; fourth++)
        {
            u64 tombs_tried = 0;

            for (unsigned int c = 0; c < columns; c++)
            {
                bool tried = cleared & BIT_ULL(c);
                bool tomb = fourth && tried && (tombs[c] & BIT(i));
                bool unknown = tried && (!((known[c] | zeros[c]) & BIT(i)) || tomb);

                try_erased[c] = erased[c] | (unknown ? BIT(i) : 0);
                try_zero[c] = zero[c] && !(tried && (known[c] & BIT(i))) && !unknown;
                if (tomb)
                    tombs_tried |= BIT_ULL(c);
                else if (unknown)
                    named |= BIT_ULL(c);
                // Its CRCs lost, the model may hold them zeros and take it as zeros
                third_lost |= unknown && !tomb && (cleared_lost & BIT_ULL(c));
            }
            if (fourth && !tombs_tried)
                goto failed;
            if (cache_rebuild_take(cache, slot, own_md, own_copies, own_fresh, marked, try_erased, try_zero, i))
            {
                entombed |= tombs_tried;
                break;
            }
            if (fourth)
                goto failed;
        }
        again |= below_again & BIT(i);
    }

    if (!erased[own])
        return 0;

    // The parity of new data solves for any deferred members lost; the parity on the device for at most m unknowns,
    // with the cleared members at the second try, those not known at the third and those with a tombstone at the
    // fourth. In a marked stripe a data member written back since the last sync whose copies of the CRC agree may
    // hold the same data written again, one value for the driver and two for the model.
    result->others |= named;
    result->outside |= (!from_new && hweight64(result->others | deferred | (second ? cleared : 0) | entombed) + 1 >
                                         layout->parity_columns) ||
                       (marked && (again & erased[own])) || third_lost;
    result->rebuilt = erased[own];
    if (cache_writes_nothing(cache))
        return 0;
    // Each run of the sectors rebuilt apart: those between, outside the range, may not have been read
    r = 0;
    for (first = 0; first < DCORR_CHUNK_SECTORS && !r; first = last)
    {
        if (!(erased[own] & BIT(first)))
        {
            last = first + 1;
            continue;
        }
        for (last = first; last < DCORR_CHUNK_SECTORS && (erased[own] & BIT(last)); last++)
            ;
        r = cache_rebuild_io(cache, slot, pages[own], first, last - first, REQ_OP_WRITE);
    }
    result->repaired = !r;
    if (r)
    {
        atomic64_inc(&cache->stats->write_errors);
        dcorr_error(dc->ti, layout_slot_group(layout, slot));
        DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_REBUILD_WRITE, "the write in place of %u sectors rebuilt in the chunk at sector %llu (lower sector %llu) failed, err=%d: they stay damaged on the lower device\n",
                            hweight8(erased[own]), (unsigned long long)layout_crc_sector(layout, slot),
                            (unsigned long long)layout_slot_start(layout, slot), r);
    }

    return 0;

failed:
    // The model does not see a copy lost, and may take the value both of its copies accept
    result->others |= named;
    result->outside = (marked && hweight8(own_copies) == 1) || third_lost;
    return -EIO;
}

/// @brief Rebuilds the sectors of a read that are erasures, gives the read its data and writes them in place
/// @details
/// See cache_rebuild_chunk, for the sectors of the read. The trace has Rebuild
/// once the worker decided, and RepairDone after the write in place.
///
/// Expected execution context - the worker, may sleep, with its stripe ready, see cache_rebuild_ready.
/// @param rebuilt Set to the sectors rebuilt
/// @return BLK_STS_OK, or BLK_STS_IOERR if a sector could not be rebuilt
static blk_status_t cache_rebuild(struct cache *cache, struct lower_read *read, unsigned int *rebuilt)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    u64 slot = read->node.slot;
    struct cache_rebuild_result result;
    bool marked;

    *rebuilt = 0;
    if (!written_test(dc->written, slot))
    {
        // Discarded since the read was sent: it reads as zeros, as it would now
        lower_read_fill(read, page_address(ZERO_PAGE(0)));
        return BLK_STS_OK;
    }

    if (cache_crowded_flush(cache))
        return BLK_STS_IOERR;
    // Nothing is in flight on the stripe, so nothing marks it meanwhile
    spin_lock(&cache->lock);
    marked = cache_stripe_marked(cache, slot);
    spin_unlock(&cache->lock);

    if (cache_rebuild_chunk(cache, slot, sector_mask(read->first_sector, read->nr_sectors), marked, &result))
    {
        if (result.outside)
            cache_trace_stripe(cache, DCORR_TRACE_OUTSIDE, slot);
        else
            cache_trace_erased(cache, DCORR_TRACE_REBUILD, slot, true, false, result.others);
        return BLK_STS_IOERR;
    }

    lower_read_fill(read, page_address(cache->stripe_pages[layout_slot_column(layout, slot)]));
    if (!result.rebuilt)
        return BLK_STS_OK;

    if (result.outside)
        cache_trace_stripe(cache, DCORR_TRACE_OUTSIDE, slot);
    else
        cache_trace_erased(cache, DCORR_TRACE_REBUILD, slot, true, true, result.others);
    cache_trace(cache, DCORR_TRACE_REPAIR_DONE, slot, -1, result.repaired);
    *rebuilt = hweight8(result.rebuilt);

    return BLK_STS_OK;
}

/// @brief Rebuilds the reads with an erasure that the completions handed to the worker, and completes them
/// @details
/// Each waits until its stripe may be rebuilt, see cache_rebuild_ready; one
/// whose chunk has an entry in the cache goes back to the list, for a pass
/// after the write back of the entry.
///
/// Expected execution context - the worker, may sleep.
void cache_rebuild_reads(struct cache *cache)
{
    struct dcorr_ctx *dc = cache->dc;
    const struct dcorr_layout *layout = &dc->sb.layout;
    LIST_HEAD(reads);
    LIST_HEAD(later);

    spin_lock(&cache->lock);
    list_splice_init(&cache->rebuilds, &reads);
    spin_unlock(&cache->lock);

    while (!list_empty(&reads))
    {
        struct lower_read *read = list_first_entry(&reads, struct lower_read, rebuild);
        enum cache_rebuild_ready ready = cache_rebuild_ready(cache, read->node.slot);
        blk_status_t status = BLK_STS_IOERR;
        unsigned int rebuilt = 0;

        if (ready == CACHE_REBUILD_LATER)
        {
            list_move_tail(&read->rebuild, &later);
            continue;
        }
        list_del_init(&read->rebuild);

        if (ready == CACHE_REBUILD_NOW)
            status = cache_rebuild(cache, read, &rebuilt);
        else
            cache_trace_erased(cache, DCORR_TRACE_REBUILD, read->node.slot, false, false, 0);
        if (status)
        {
            atomic64_inc(&cache->stats->rebuild_failed);
            DCORR_DEV_ERR_LIMIT(dc->ti, DCORR_LIMIT_REBUILD_FAILED, "the read at sector %llu (lower sector %llu, %u sectors) could not be rebuilt from the parity of its stripe%s\n",
                                (unsigned long long)read->sector,
                                (unsigned long long)layout_data_sector(layout, read->sector), read->nr_sectors,
                                ready == CACHE_REBUILD_REFUSED ? ", which may not match its data now" : "");
        }
        if (!status && rebuilt)
        {
            atomic64_add(rebuilt, &cache->stats->rebuilt);
            DCORR_DEV_WARN_LIMIT(dc->ti, DCORR_LIMIT_REBUILT, "rebuilt %u sectors of the read at sector %llu (lower sector %llu) from the parity of its stripe%s\n",
                                 rebuilt, (unsigned long long)read->sector,
                                 (unsigned long long)layout_data_sector(layout, read->sector),
                                 cache_writes_nothing(cache) ? "" : ", and wrote them in place");
        }
        lower_read_end(read, status);
    }

    if (!list_empty(&later))
    {
        spin_lock(&cache->lock);
        list_splice(&later, &cache->rebuilds);
        spin_unlock(&cache->lock);
    }
}
