#include <linux/bitops.h>
#include <linux/bug.h>

#include "dm-dcorr.h"
#include "log.h"
#include "trace.h"

/// @brief Prints a message of the device, named as dmsetup names it
/// @details
/// The name is looked up for each message, so a rename shows at once; if the
/// device has none, major:minor stands for it. Called through the DCORR_DEV_
/// macros of log.h, from process context with no spinlock held, as the lookup
/// takes a mutex of device mapper. That mutex guards only the name, so it
/// never waits for I/O.
void dcorr_log(struct dm_target *ti, enum dcorr_level level, const char *fmt, ...)
{
    char name[DM_NAME_LEN];
    struct va_format vaf;
    va_list args;

    if (dm_copy_name_and_uuid(dm_table_get_md(ti->table), name, NULL))
        strscpy(name, dm_table_device_name(ti->table));

    va_start(args, fmt);
    vaf.fmt = fmt;
    vaf.va = &args;
    switch (level)
    {
    case DCORR_LEVEL_ERR:
        pr_err("[ERROR] " DM_MSG_PREFIX " %s: %pV", name, &vaf);
        break;
    case DCORR_LEVEL_WARN:
        pr_warn("[WARN] " DM_MSG_PREFIX " %s: %pV", name, &vaf);
        break;
    case DCORR_LEVEL_INFO:
        pr_info("[INFO] " DM_MSG_PREFIX " %s: %pV", name, &vaf);
        break;
    }
    va_end(args);
}

/// @brief Sets up the rate limits of the messages of a device, see dcorr_ratelimit
/// @param limits DCORR_LIMIT_COUNT states, in the context of the device
void dcorr_limits_init(struct ratelimit_state *limits)
{
    unsigned int i;

    for (i = 0; i < DCORR_LIMIT_COUNT; i++)
        ratelimit_state_init(&limits[i], DEFAULT_RATELIMIT_INTERVAL, DEFAULT_RATELIMIT_BURST);
}

/// @brief Whether a message of a place in the code that I/O can repeat may be printed now
/// @details
/// The limit is that of the place in the device: 10 messages in 5 s, the
/// default of the kernel. Static states, one per place for all devices, would
/// let a failing device hide the first errors of the others. Any context.
/// Before the constructor returns there is no context yet; no such message
/// comes then, as they all come from I/O, and one would be printed.
/// @param ti The target of the device
/// @param limit The place in the code
/// @param func The function of the place, named when messages were suppressed
bool dcorr_ratelimit(struct dm_target *ti, enum dcorr_limit limit, const char *func)
{
    struct dcorr_ctx *dc = READ_ONCE(ti->private);

    return !dc || ___ratelimit(&dc->limits[limit], func);
}

/// @brief Raises the device mapper event of the first error
void dcorr_event_work(struct work_struct *work)
{
    struct dcorr_ctx *dc = container_of(work, struct dcorr_ctx, event_work);

    dm_table_event(dc->ti->table);
}

/// @brief Records that the device met an error: of the lower device, or damaged data or metadata
/// @details
/// The first one since the table was created raises a device mapper event,
/// which dmsetup wait and dmeventd see; the counters of dmsetup status tell
/// what it was. Later errors raise none, so that a failing device does not
/// keep the waiters busy. Any context: the event is raised from a work item,
/// as dm_table_event takes a mutex. Before the constructor returns there is
/// no context yet, and nothing to raise.
///
/// The group of the error goes under guard until the table goes: no member of
/// its stripes is deferred any more, and the worker catches up first those
/// deferred already (D39, point 5), see dcorr_ctx.guarded.
/// @param ti    The target of the device
/// @param group The group where the error lies: of the slot, the region or the block of a bitmap that failed, or
/// DCORR_ALL_GROUPS
void dcorr_error(struct dm_target *ti, u64 group)
{
    struct dcorr_ctx *dc = READ_ONCE(ti->private);
    u64 groups;
    bool guarded = false;

    if (!dc)
        return;

    if (!test_and_set_bit(0, &dc->errors_seen))
        schedule_work(&dc->event_work);

    groups = dc->sb.layout.groups;
    if (group != DCORR_ALL_GROUPS)
        guarded = !WARN_ON_ONCE(group >= groups) && !test_and_set_bit(group, dc->guarded);
    else
        for (u64 g = 0; g < groups; g++)
            guarded |= !test_and_set_bit(g, dc->guarded);

    // After the bit of the group, which the worker reads once it sees this one, see dcorr_ctx.catch_up_first
    if (guarded)
    {
        set_bit(0, &dc->catch_up_first);
        trace_dcorr_table(dc->trace_id, DCORR_TRACE_GUARD, -1, -1, -1,
                          group == DCORR_ALL_GROUPS ? -1 : (s64)group, 0, 0, 0, -1);
    }
}
