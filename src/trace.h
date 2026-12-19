/* SPDX-License-Identifier: GPL-2.0 */
/*
 * The tracepoints of the protocol of parity and of the log (D40): each event is
 * the step of an action of model/Parity.tla, with its parameters and what the
 * driver saw; and those of the blocks of the bitmaps, checked against
 * model/Bitmaps.tla, and of the copies of the metadata, checked against
 * model/Copies.tla. They are in every build and off until turned on in tracefs, as
 * the fixture of the tests does; tools/tlc.py --trace checks a trace against
 * the models. A field that an event does not have is -1.
 */
#undef TRACE_SYSTEM
#define TRACE_SYSTEM dcorr

#if !defined(DCORR_TRACE_H) || defined(TRACE_HEADER_MULTI_READ)
#define DCORR_TRACE_H

#include <linux/tracepoint.h>

#ifndef DCORR_TRACE_ENUMS
#define DCORR_TRACE_ENUMS

/// @brief The events of a stripe, see the actions of model/Parity.tla
enum dcorr_trace_stripe
{
    DCORR_TRACE_WRITE,
    DCORR_TRACE_LOG_SET,
    DCORR_TRACE_LOG_CLEAR,
    DCORR_TRACE_LOADED,
    DCORR_TRACE_START_RMW,
    DCORR_TRACE_RMW_READ,
    DCORR_TRACE_DATA_DONE,
    DCORR_TRACE_START_PLAIN,
    DCORR_TRACE_START_DEFER,
    DCORR_TRACE_DEFER_READ,
    DCORR_TRACE_START_PARITY,
    DCORR_TRACE_PAR_READ,
    DCORR_TRACE_PAR_DONE,
    DCORR_TRACE_START_OP,
    DCORR_TRACE_OP_READ,
    DCORR_TRACE_OP_READ_DONE,
    DCORR_TRACE_OP_COMPUTE,
    DCORR_TRACE_OP_WRITE,
    DCORR_TRACE_RESYNC_EMPTY,
    DCORR_TRACE_MARK_RESYNC,
    DCORR_TRACE_REBUILD,
    DCORR_TRACE_REPAIR_DONE,
    DCORR_TRACE_DISCARD_REQ,
    DCORR_TRACE_DISCARD,
    DCORR_TRACE_DISCARD_FAILS,
    DCORR_TRACE_OUTSIDE,
};

/// @brief The events of a block of the log of dirty stripes
enum dcorr_trace_log
{
    DCORR_TRACE_LOG_WRITE,
    DCORR_TRACE_LOG_DONE,
};

/// @brief The events of a table
enum dcorr_trace_table
{
    DCORR_TRACE_RESUME,
    DCORR_TRACE_SET_D,
    DCORR_TRACE_GUARD,
    DCORR_TRACE_SYNC_START,
    DCORR_TRACE_SYNC_BITS,
    DCORR_TRACE_SYNC_CLEAR,
    DCORR_TRACE_SYNC_LOG,
    DCORR_TRACE_FLUSH,
    DCORR_TRACE_TAKE_OVER,
    DCORR_TRACE_SUSPEND,
    DCORR_TRACE_MARKS_TAKEN,
};

/// @brief The events of a block of a bitmap, see model/Bitmaps.tla
enum dcorr_trace_block
{
    DCORR_TRACE_BLOCK_WRITE,
    DCORR_TRACE_BLOCK_DONE,
    DCORR_TRACE_BIT_SET,
    DCORR_TRACE_BIT_CLEAR,
};

/// @brief The events of a metadata block, see model/Copies.tla
enum dcorr_trace_copy
{
    DCORR_TRACE_COPY_LOAD,
    DCORR_TRACE_COPY_AGAIN,
    DCORR_TRACE_COPY_REFUSED,
    DCORR_TRACE_COPY_WRITE,
    DCORR_TRACE_COPY_DONE,
};

/// @brief The events of a chunk with its CRCs or its data, see model/Copies.tla
enum dcorr_trace_entry
{
    DCORR_TRACE_ENTRY_LOAD,
    DCORR_TRACE_ENTRY_SET,
    DCORR_TRACE_ZERO_MARK,
    DCORR_TRACE_CHUNK_READ,
    DCORR_TRACE_CHUNK_WRITE,
    DCORR_TRACE_CHUNK_END,
};

#endif

/*
 * An event of a stripe: m is its member, 1 to k for data and k + 1 to k + m
 * for parity; read whether a write back reads first, or a rebuild read the
 * stripe, as at Rebuild and at OpReadDone of a member that failed its read;
 * ok whether a read passed its CRC, a write succeeded or a rebuild took its
 * value; members, of StartOp, the bits of the data members the operation
 * writes, and of Rebuild and OpReadDone, those of the other members the
 * rebuild found erased, parity included, bit 0 for member 1.
 */
TRACE_EVENT(dcorr_stripe,
            TP_PROTO(unsigned int dev, enum dcorr_trace_stripe e, u64 stripe, int m, int read, int ok, u64 members),
            TP_ARGS(dev, e, stripe, m, read, ok, members),
            TP_STRUCT__entry(__field(unsigned int, dev) __field(unsigned int, e) __field(u64, stripe) __field(int, m)
                                 __field(int, read) __field(int, ok) __field(u64, members)),
            TP_fast_assign(__entry->dev = dev; __entry->e = e; __entry->stripe = stripe; __entry->m = m;
                           __entry->read = read; __entry->ok = ok; __entry->members = members;),
            TP_printk("e=%s dev=%u stripe=%llu m=%d read=%d ok=%d members=%llx",
                      __print_symbolic(__entry->e,
                                       { DCORR_TRACE_WRITE, "Write" }, { DCORR_TRACE_LOG_SET, "LogSet" },
                                       { DCORR_TRACE_LOG_CLEAR, "LogClear" }, { DCORR_TRACE_LOADED, "Loaded" },
                                       { DCORR_TRACE_START_RMW, "StartRMW" }, { DCORR_TRACE_RMW_READ, "RmwRead" },
                                       { DCORR_TRACE_DATA_DONE, "DataDone" },
                                       { DCORR_TRACE_START_PLAIN, "StartPlain" },
                                       { DCORR_TRACE_START_DEFER, "StartDefer" },
                                       { DCORR_TRACE_DEFER_READ, "DeferRead" },
                                       { DCORR_TRACE_START_PARITY, "StartParity" },
                                       { DCORR_TRACE_PAR_READ, "ParRead" }, { DCORR_TRACE_PAR_DONE, "ParDone" },
                                       { DCORR_TRACE_START_OP, "StartOp" }, { DCORR_TRACE_OP_READ, "OpRead" },
                                       { DCORR_TRACE_OP_READ_DONE, "OpReadDone" },
                                       { DCORR_TRACE_OP_COMPUTE, "OpCompute" }, { DCORR_TRACE_OP_WRITE, "OpWrite" },
                                       { DCORR_TRACE_RESYNC_EMPTY, "ResyncEmpty" },
                                       { DCORR_TRACE_MARK_RESYNC, "MarkResync" },
                                       { DCORR_TRACE_REBUILD, "Rebuild" },
                                       { DCORR_TRACE_REPAIR_DONE, "RepairDone" },
                                       { DCORR_TRACE_DISCARD_REQ, "DiscardReq" }, { DCORR_TRACE_DISCARD, "Discard" },
                                       { DCORR_TRACE_DISCARD_FAILS, "DiscardFails" },
                                       { DCORR_TRACE_OUTSIDE, "Outside" }),
                      __entry->dev, (unsigned long long)__entry->stripe, __entry->m, __entry->read, __entry->ok,
                      (unsigned long long)__entry->members));

/* An event of a block of the log of dirty stripes, numbered as stripe_log_locate does */
TRACE_EVENT(dcorr_log,
            TP_PROTO(unsigned int dev, enum dcorr_trace_log e, u64 block, int ok),
            TP_ARGS(dev, e, block, ok),
            TP_STRUCT__entry(__field(unsigned int, dev) __field(unsigned int, e) __field(u64, block) __field(int, ok)),
            TP_fast_assign(__entry->dev = dev; __entry->e = e; __entry->block = block; __entry->ok = ok;),
            TP_printk("e=%s dev=%u block=%llu ok=%d",
                      __print_symbolic(__entry->e, { DCORR_TRACE_LOG_WRITE, "LogWrite" },
                                       { DCORR_TRACE_LOG_DONE, "LogDone" }),
                      __entry->dev, (unsigned long long)__entry->block, __entry->ok));

/*
 * An event of a block of a bitmap, numbered over all groups: BlockWrite with
 * the copy sent to the device, 1 for the leading and 2 for the trailing one,
 * and its generation; BlockDone with the copy and ok, as the driver takes note
 * of its end; BitSet and BitClear with the bit changed in RAM, of the bitmap of
 * written chunks only, as the log has LogSet and LogClear. They say what was
 * done, not at which step of the sync, so they outlive its order.
 */
TRACE_EVENT(dcorr_block,
            TP_PROTO(unsigned int dev, enum dcorr_trace_block e, bool log, u64 block, int copy, s64 generation, int ok,
                     int bit),
            TP_ARGS(dev, e, log, block, copy, generation, ok, bit),
            TP_STRUCT__entry(__field(unsigned int, dev) __field(unsigned int, e) __field(bool, log) __field(u64, block)
                                 __field(int, copy) __field(s64, generation) __field(int, ok) __field(int, bit)),
            TP_fast_assign(__entry->dev = dev; __entry->e = e; __entry->log = log; __entry->block = block;
                           __entry->copy = copy; __entry->generation = generation; __entry->ok = ok;
                           __entry->bit = bit;),
            TP_printk("e=%s dev=%u log=%d block=%llu copy=%d generation=%lld ok=%d bit=%d",
                      __print_symbolic(__entry->e, { DCORR_TRACE_BLOCK_WRITE, "BlockWrite" },
                                       { DCORR_TRACE_BLOCK_DONE, "BlockDone" }, { DCORR_TRACE_BIT_SET, "BitSet" },
                                       { DCORR_TRACE_BIT_CLEAR, "BitClear" }),
                      __entry->dev, __entry->log, (unsigned long long)__entry->block, __entry->copy,
                      (long long)__entry->generation, __entry->ok, __entry->bit));

/*
 * The copy of a block of a bitmap taken at the first resume of a table: lead
 * and trail, the generations of the copies read, -1 for one not valid;
 * generation, that of the block in RAM now, 0 if neither was; first, the copy
 * to be written first with the next change; dirty, whether the next sync
 * writes the block; writable, whether the table may.
 */
TRACE_EVENT(dcorr_take,
            TP_PROTO(unsigned int dev, bool log, u64 block, s64 lead, s64 trail, s64 generation, int first, bool dirty,
                     bool writable),
            TP_ARGS(dev, log, block, lead, trail, generation, first, dirty, writable),
            TP_STRUCT__entry(__field(unsigned int, dev) __field(bool, log) __field(u64, block) __field(s64, lead)
                                 __field(s64, trail) __field(s64, generation) __field(int, first) __field(bool, dirty)
                                     __field(bool, writable)),
            TP_fast_assign(__entry->dev = dev; __entry->log = log; __entry->block = block; __entry->lead = lead;
                           __entry->trail = trail; __entry->generation = generation; __entry->first = first;
                           __entry->dirty = dirty; __entry->writable = writable;),
            TP_printk("e=BlockTake dev=%u log=%d block=%llu lead=%lld trail=%lld generation=%lld first=%d dirty=%d writable=%d",
                      __entry->dev, __entry->log, (unsigned long long)__entry->block, (long long)__entry->lead,
                      (long long)__entry->trail, (long long)__entry->generation, __entry->first, __entry->dirty,
                      __entry->writable));

/*
 * An event of a metadata block, numbered as by layout_metadata_block_id: its
 * two copies read into RAM, CopyLoad with lead and trail, whether each read;
 * a copy that did not read and reads again, CopyAgain; one that may not be
 * written from RAM, CopyRefused, see metadata_may_write; a copy sent, CopyWrite
 * with fua, and its end as the driver takes note of it, CopyDone with ok.
 * copy is 1 for the leading one and 2 for the trailing one.
 */
TRACE_EVENT(dcorr_copy,
            TP_PROTO(unsigned int dev, enum dcorr_trace_copy e, u64 block, int copy, int lead, int trail, int fua,
                     int ok),
            TP_ARGS(dev, e, block, copy, lead, trail, fua, ok),
            TP_STRUCT__entry(__field(unsigned int, dev) __field(unsigned int, e) __field(u64, block)
                                 __field(int, copy) __field(int, lead) __field(int, trail) __field(int, fua)
                                     __field(int, ok)),
            TP_fast_assign(__entry->dev = dev; __entry->e = e; __entry->block = block; __entry->copy = copy;
                           __entry->lead = lead; __entry->trail = trail; __entry->fua = fua; __entry->ok = ok;),
            TP_printk("e=%s dev=%u block=%llu copy=%d lead=%d trail=%d fua=%d ok=%d",
                      __print_symbolic(__entry->e, { DCORR_TRACE_COPY_LOAD, "CopyLoad" },
                                       { DCORR_TRACE_COPY_AGAIN, "CopyAgain" },
                                       { DCORR_TRACE_COPY_REFUSED, "CopyRefused" },
                                       { DCORR_TRACE_COPY_WRITE, "CopyWrite" }, { DCORR_TRACE_COPY_DONE, "CopyDone" }),
                      __entry->dev, (unsigned long long)__entry->block, __entry->copy, __entry->lead, __entry->trail,
                      __entry->fua, __entry->ok));

/*
 * An event of a chunk, by its slot and its metadata block; mask are the
 * sectors it is about, crcs the CRCs of all its sectors. EntryLoad, its entry
 * in a copy that read, of a chunk whose bit is set, before the CopyLoad or the
 * CopyAgain of its block; EntrySet, CRCs put into its entry in a copy in RAM,
 * before the CopyWrite that sends them; ZeroMark, its entry to be zeroed by
 * the next sync; ChunkRead, its data read to settle it, with the CRCs of the
 * data, or ok of 0; ChunkWrite, its data sent by a write back, and ChunkEnd,
 * the write back over.
 */
TRACE_EVENT(dcorr_entry,
            TP_PROTO(unsigned int dev, enum dcorr_trace_entry e, u64 slot, u64 block, int copy, u8 mask, int ok,
                     const __le64 *crcs),
            TP_ARGS(dev, e, slot, block, copy, mask, ok, crcs),
            TP_STRUCT__entry(__field(unsigned int, dev) __field(unsigned int, e) __field(u64, slot)
                                 __field(u64, block) __field(int, copy) __field(u8, mask) __field(int, ok)
                                     __array(u64, crcs, 8)),
            TP_fast_assign(__entry->dev = dev; __entry->e = e; __entry->slot = slot; __entry->block = block;
                           __entry->copy = copy; __entry->mask = mask; __entry->ok = ok;
                           crcs ? memcpy(__entry->crcs, (__force const u64 *)crcs, sizeof(__entry->crcs))
                                : memset(__entry->crcs, 0, sizeof(__entry->crcs));),
            TP_printk("e=%s dev=%u slot=%llu block=%llu copy=%d mask=%u ok=%d crcs=%llx,%llx,%llx,%llx,%llx,%llx,%llx,%llx",
                      __print_symbolic(__entry->e, { DCORR_TRACE_ENTRY_LOAD, "EntryLoad" },
                                       { DCORR_TRACE_ENTRY_SET, "EntrySet" }, { DCORR_TRACE_ZERO_MARK, "ZeroMark" },
                                       { DCORR_TRACE_CHUNK_READ, "ChunkRead" },
                                       { DCORR_TRACE_CHUNK_WRITE, "ChunkWrite" },
                                       { DCORR_TRACE_CHUNK_END, "ChunkEnd" }),
                      __entry->dev, (unsigned long long)__entry->slot, (unsigned long long)__entry->block,
                      __entry->copy, __entry->mask, __entry->ok,
                      le64_to_cpup((__force __le64 *)&__entry->crcs[0]), le64_to_cpup((__force __le64 *)&__entry->crcs[1]),
                      le64_to_cpup((__force __le64 *)&__entry->crcs[2]), le64_to_cpup((__force __le64 *)&__entry->crcs[3]),
                      le64_to_cpup((__force __le64 *)&__entry->crcs[4]), le64_to_cpup((__force __le64 *)&__entry->crcs[5]),
                      le64_to_cpup((__force __le64 *)&__entry->crcs[6]), le64_to_cpup((__force __le64 *)&__entry->crcs[7])));

/*
 * An event of a table: Resume with k, m, d, the slots and the stripes of a
 * group and the stripes of a block of the log; SetD with d; Guard with the group, -1 for all; the steps of
 * the sync with ok; Flush, each flush of the lower device, with ok; TakeOver,
 * as the table takes the bitmap of written chunks of the one it replaces (D27),
 * which then has no BlockTake; Suspend, with ok of its last sync; MarksTaken, as
 * the table takes the pin marks the one it replaces kept (D52).
 */
TRACE_EVENT(dcorr_table,
            TP_PROTO(unsigned int dev, enum dcorr_trace_table e, int k, int m, int d, s64 group, u64 group_slots,
                     u64 group_stripes, u64 block_stripes, int ok),
            TP_ARGS(dev, e, k, m, d, group, group_slots, group_stripes, block_stripes, ok),
            TP_STRUCT__entry(__field(unsigned int, dev) __field(unsigned int, e) __field(int, k) __field(int, m)
                                 __field(int, d) __field(s64, group) __field(u64, group_slots)
                                     __field(u64, group_stripes) __field(u64, block_stripes) __field(int, ok)),
            TP_fast_assign(__entry->dev = dev; __entry->e = e; __entry->k = k; __entry->m = m; __entry->d = d;
                           __entry->group = group; __entry->group_slots = group_slots;
                           __entry->group_stripes = group_stripes;
                           __entry->block_stripes = block_stripes; __entry->ok = ok;),
            TP_printk("e=%s dev=%u k=%d m=%d d=%d group=%lld group_slots=%llu group_stripes=%llu block_stripes=%llu ok=%d",
                      __print_symbolic(__entry->e,
                                       { DCORR_TRACE_RESUME, "Resume" }, { DCORR_TRACE_SET_D, "SetD" },
                                       { DCORR_TRACE_GUARD, "Guard" }, { DCORR_TRACE_SYNC_START, "SyncStart" },
                                       { DCORR_TRACE_SYNC_BITS, "SyncBits" },
                                       { DCORR_TRACE_SYNC_CLEAR, "SyncClear" }, { DCORR_TRACE_SYNC_LOG, "SyncLog" },
                                       { DCORR_TRACE_FLUSH, "Flush" }, { DCORR_TRACE_TAKE_OVER, "TakeOver" },
                                       { DCORR_TRACE_SUSPEND, "Suspend" },
                                       { DCORR_TRACE_MARKS_TAKEN, "MarksTaken" }),
                      __entry->dev, __entry->k, __entry->m, __entry->d, (long long)__entry->group,
                      (unsigned long long)__entry->group_slots, (unsigned long long)__entry->group_stripes,
                      (unsigned long long)__entry->block_stripes, __entry->ok));

#endif /* DCORR_TRACE_H */

/* This part must be outside the guard */
#undef TRACE_INCLUDE_PATH
#define TRACE_INCLUDE_PATH .
#undef TRACE_INCLUDE_FILE
#define TRACE_INCLUDE_FILE trace
#include <trace/define_trace.h>
