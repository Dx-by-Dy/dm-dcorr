#ifndef CACHE_H
#define CACHE_H

#include <linux/bio.h>
#include <linux/rbtree.h>
#include <linux/types.h>

struct dcorr_ctx;
struct cache;
struct lower_read;

/// @brief A read of the lower device in flight, in the tree of reads of the cache
/// @details
/// Lives in the per-bio data of the read, so registering it allocates nothing.
/// A write back of the chunk waits until no read of it is in flight, so that
/// a read never sees the data of one version and the CRC of another.
struct cache_read_node
{
    /// @brief Node in the tree of reads, ordered by slot number; slots may repeat
    struct rb_node node;

    /// @brief Slot number of the chunk read
    u64 slot;
};

struct cache *cache_create(struct dcorr_ctx *dc);
void cache_destroy(struct cache *cache);
void cache_write(struct cache *cache, struct bio *bio);
void cache_write_zeroes(struct cache *cache, struct bio *bio);
bool cache_read(struct cache *cache, struct bio *bio, struct cache_read_node *lower);
void cache_read_done(struct cache *cache, struct cache_read_node *lower);
void cache_queue_settle(struct cache *cache, u64 slot);
void cache_queue_rebuild(struct cache *cache, struct lower_read *read);
void cache_flush(struct cache *cache, struct bio *bio);
void cache_discard(struct cache *cache, struct bio *bio);
void cache_open(struct cache *cache);
bool cache_shut(const struct cache *cache);
bool cache_writes_nothing(const struct cache *cache);
void cache_suspend(struct cache *cache);
void cache_resume(struct cache *cache);
void cache_clears_unsynced(struct cache *cache);
void cache_resync_logged(struct cache *cache);
void cache_forget_logged(struct cache *cache);
void cache_counters(struct cache *cache, unsigned long *dirty, unsigned long *failed, unsigned long *resync,
                    unsigned long *deferred);
int cache_defer_enable(struct cache *cache, unsigned int mb);

#endif
