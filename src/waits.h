#ifndef WAITS_H
#define WAITS_H

// Lockdep annotations of the waits lockdep does not see by itself, after
// dma_fence_begin_signalling() in drivers/dma-buf/dma-fence.c.
//
// A wait for an event, a counter or a semaphore of the driver is no lock to
// lockdep, so a deadlock through one is not reported until it happens. Each
// kind of wait gets a pseudo-lock instead, a lockdep_map with no lock behind
// it. The code that has to run for such a wait to end is a signalling section,
// which holds the map for reading; the wait takes the map for writing and
// lets it go at once. Lockdep then reports:
//
// - a wait inside a section of its own map, as recursive locking: the code
//   that has to end the wait would be waiting for itself;
// - a lock held across the wait that a section takes, as a circular
//   dependency: the section would wait for the lock, and the lock for the wait.
//
// The maps:
//
// - completion: the works of io_wq and the loads of the metadata cache, which
//   give back places in flight, jobs and entries, and complete reads and loads.
//   Every wait of the driver takes it, but for its own lower bios, see
//   dcorr_submit_bio_wait. The completions of bios in interrupt context are
//   not sections, as they cannot sleep anyway, which might_sleep checks.
// - worker: the worker of the cache, which starts the write backs that free
//   entries. The waits for a free entry and for a cache with nothing dirty take
//   it as well.
//
// A section begins with the work and ends when it returns. A wait takes its maps
// only once every spinlock is dropped: a section takes the spinlocks too, and a
// spinlock held only to be dropped before sleeping is no deadlock.
//
// Without CONFIG_LOCKDEP all of it is empty.

#include <linux/bio.h>
#include <linux/bug.h>
#include <linux/kernel.h>
#include <linux/lockdep.h>
#include <linux/sched.h>

#ifdef CONFIG_LOCKDEP
extern struct lockdep_map dcorr_completion_map;
extern struct lockdep_map dcorr_worker_map;

/// @brief Begins a signalling section of a map
/// @return A cookie for dcorr_section_end: true if the section was already open, as when
///         a work calls the function of another one
static inline bool dcorr_section_begin(struct lockdep_map *map)
{
    if (lock_is_held_type(map, 1))
        return true;
    // A read trylock: what is held before the section does not count as taken before the map
    lock_acquire(map, 0, 1, 1, 1, NULL, _RET_IP_);
    return false;
}

/// @brief Ends a signalling section begun by dcorr_section_begin
static inline void dcorr_section_end(struct lockdep_map *map, bool cookie)
{
    if (!cookie)
        lock_release(map, _RET_IP_);
}

/// @brief Tells lockdep that the caller may wait for a section of the map
static inline void dcorr_might_wait_for(struct lockdep_map *map)
{
    lock_map_acquire(map);
    lock_map_release(map);
}

/// @brief Begins a section of the completion path
/// @details Expected execution context - a work of io_wq, or a load of the metadata cache.
static inline bool dcorr_completion_begin(void)
{
    return dcorr_section_begin(&dcorr_completion_map);
}

static inline void dcorr_completion_end(bool cookie)
{
    dcorr_section_end(&dcorr_completion_map, cookie);
}

/// @brief Begins a section of the worker of the cache
static inline bool dcorr_worker_begin(void)
{
    return dcorr_section_begin(&dcorr_worker_map);
}

static inline void dcorr_worker_end(bool cookie)
{
    dcorr_section_end(&dcorr_worker_map, cookie);
}

/// @brief Tells lockdep that the caller may wait for the completion path
static inline void dcorr_might_wait_for_completion(void)
{
    dcorr_might_wait_for(&dcorr_completion_map);
}

/// @brief Tells lockdep that the caller may wait for the worker of the cache
static inline void dcorr_might_wait_for_worker(void)
{
    dcorr_might_wait_for(&dcorr_worker_map);
}
#else
static inline bool dcorr_completion_begin(void)
{
    return false;
}

static inline void dcorr_completion_end(bool cookie)
{
}

static inline bool dcorr_worker_begin(void)
{
    return false;
}

static inline void dcorr_worker_end(bool cookie)
{
}

static inline void dcorr_might_wait_for_completion(void)
{
}

static inline void dcorr_might_wait_for_worker(void)
{
}
#endif

/// @brief Before a wait that the completion path ends; no spinlock may be held
static inline void dcorr_might_wait_completion(void)
{
    might_sleep();
    dcorr_might_wait_for_completion();
}

/// @brief Before a wait that the worker of the cache, and then the completion path, end; no spinlock may be held
static inline void dcorr_might_wait_worker(void)
{
    might_sleep();
    dcorr_might_wait_for_worker();
    dcorr_might_wait_for_completion();
}

/// @brief Submits a lower bio of the driver and waits for it
/// @details
/// Inside the submit_bio of a device stacked on this one, as in dcorr_map, the
/// bio would stay on current->bio_list until that submit_bio returns, so the
/// wait would never end: warns instead of hanging silently. The lower device
/// takes no map, as its completion depends on nothing of the driver.
static inline int dcorr_submit_bio_wait(struct bio *bio)
{
    WARN_ON_ONCE(current->bio_list);
    return submit_bio_wait(bio);
}

#endif
