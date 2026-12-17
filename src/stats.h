#ifndef STATS_H
#define STATS_H

#include <linux/atomic.h>

/// @brief The counters of a device, shown by dmsetup status
/// @details
/// One place for all of them, named as in the table of "Interface" in
/// docs/en/ARCHITECTURE.md, which gives their order in dmsetup status, see
/// dcorr_status. The numbers of dirty and failed entries are not here: they are
/// states of the cache, not counters. Zeroed with the context of the target;
/// the files of the driver count into it through a pointer.
struct dcorr_stats
{
    /// @brief Reads that waited in dcorr_map for a place among the reads and jobs in flight
    atomic64_t map_waits;

    /// @brief Writes that waited for a free entry of the cache
    atomic64_t free_waits;

    /// @brief Writes that waited for an entry under write back
    atomic64_t busy_waits;

    /// @brief Reads of the lower device that waited for the write back of their chunk
    atomic64_t read_waits;

    /// @brief Metadata areas read from the lower device
    atomic64_t metadata_loads;

    /// @brief Waits for a metadata area to be let go, as all were in use
    atomic64_t metadata_waits;

    /// @brief Metadata blocks of the trailing copy that failed to write, or were left as their copy
    /// did not read and a chunk there matched only it, see metadata_may_write
    atomic64_t trail_errors;

    /// @brief Syncs the worker made by itself, as too many metadata areas were busy, see metadata_crowded
    atomic64_t crowded_flushes;

    /// @brief Syncs before a write back of a chunk written back since the last flush, or of a chunk whose
    /// bit is clear while a clear is not yet synced, see cache_prepare_metadata
    atomic64_t barriers;

    /// @brief Chunks read to settle them, before a write back or after a read, as their two copies of the
    /// metadata differed
    atomic64_t settle_reads;

    /// @brief Sectors so read that matched neither copy, or did not read
    atomic64_t settle_mismatches;

    /// @brief Chunks read as zeros without a read of the lower device, as never written
    atomic64_t unwritten_reads;

    /// @brief Blocks of the bitmap invalid in both copies when the device was created
    atomic64_t read_only_blocks;

    /// @brief Blocks of the bitmap with one valid copy then, repaired by the next sync
    atomic64_t single_blocks;

    /// @brief Copies of the superblock of groups 2 and on that are invalid or differ
    atomic64_t bad_superblocks;

    /// @brief Copies of blocks of the bitmap that failed to write
    atomic64_t bitmap_write_errors;

    /// @brief Writes, discards and write zeroes refused, in a read only range or by a table shut
    atomic64_t refused_writes;

    /// @brief Discards that reached the target, those covering no whole chunk among them
    atomic64_t discards;

    /// @brief Whole chunks the discards covered
    atomic64_t discarded_chunks;

    /// @brief Reads of data from the lower device that failed
    atomic64_t read_errors;

    /// @brief Sectors read from the lower device that matched neither CRC of their chunk
    atomic64_t crc_mismatches;

    /// @brief Write backs that failed, at the leading metadata block or at the data, or before it, as the
    /// leading block could not be written from RAM, see cache_lead_writable; and leading metadata blocks
    /// whose entries of discarded chunks could not be zeroed, see metadata_zero_leads
    atomic64_t write_errors;

    /// @brief Metadata blocks of a copy of the metadata that failed to read, counted at each read of the area
    atomic64_t metadata_read_errors;

    /// @brief Flushes of the lower device that failed
    atomic64_t flush_errors;

    /// @brief Streets of data written back: write back jobs sent, each over a run of dirty sectors of neighbouring
    /// chunks; those of parity are not counted
    atomic64_t streets;

    /// @brief Stripes whose parity a stripe operation computed and put into parity entries: the resync of stripes
    /// marked after a failure or a discard
    atomic64_t stripe_ops;

    /// @brief Stripes whose parity was left not matching their data: a member failed its CRC or its read in a
    /// stripe operation, or a write back of parity failed; the stripe stays marked for its resync
    atomic64_t stale_stripes;

    /// @brief Chunks of data written back by read-modify-write: their old data read, and their delta given to the
    /// parity entries of their stripe
    atomic64_t rmw_chunks;

    /// @brief Parity entries written back by read-modify-write: the old parity read, and their delta added to it
    atomic64_t rmw_parity;

    /// @brief Times the worker waited for the pool of parity entries
    atomic64_t parity_waits;

    /// @brief Copies of blocks of the bitmap of dirty stripes written, as bits were set or cleared
    atomic64_t log_writes;

    /// @brief Copies of blocks of the bitmap of dirty stripes that failed to write, and blocks of it read with a copy
    /// or both invalid
    atomic64_t log_errors;

    /// @brief Chunks of data written back with the parity of their stripe deferred (D39): the data alone, the parity
    /// of their new data kept in RAM
    atomic64_t deferred_chunks;

    /// @brief Chunks so written back that were read first: a member deferred already, written again, or a chunk
    /// written back in part
    atomic64_t defer_reads;

    /// @brief Stripes caught up: a stripe operation computed their parity with the deferred members taken from the
    /// parity of their new data
    atomic64_t catch_ups;

    /// @brief Chunks of data written back by read-modify-write with D above 0, as the pool of the parity of new data
    /// had no free entry
    atomic64_t new_parity_full;

    /// @brief Sectors of data rebuilt at a read from the other members of their stripe and its parity, and given to
    /// the read (D42)
    atomic64_t rebuilt;

    /// @brief Reads with an erasure that could not be rebuilt, and failed (D42)
    atomic64_t rebuild_failed;
};

#endif
