#ifndef NEW_PARITY_H
#define NEW_PARITY_H

#include <linux/list.h>
#include <linux/rbtree.h>
#include <linux/types.h>

struct page;

/// @brief The parity of new data of one stripe: its m parities over its deferred members alone (D39, point 2)
/// @details
/// The other data members count as zeros. Lives from the first deferred write
/// back of a member of its stripe to the stripe operation that catches the
/// stripe up, or recomputes it after a failure.
struct new_parity
{
    /// @brief Node in the tree of the pool, by stripe, while in use
    struct rb_node node;

    /// @brief Node in the free list of the pool, or in its list by age while in use
    struct list_head list;

    /// @brief The number of the stripe, see cache_stripe_index
    u64 stripe;

    /// @brief The slot of the member of the stripe in column 0, see layout_member_slot
    u64 first;

    /// @brief The data columns deferred in the stripe, a bit each
    u64 columns;

    /// @brief m pages, parity i in page i; zero while free
    struct page **pages;
};

/// @brief The pool of the parity of new data of a device, apart from the cache and the parity entries
/// @details
/// Only the worker of the cache takes and gives back its entries and reads
/// them, or postsuspend once the worker is cancelled, so it has no lock of its
/// own; nr_used is read by dmsetup status without one.
struct new_parity_pool
{
    /// @brief Entries in use, by stripe
    struct rb_root tree;

    /// @brief Free entries
    struct list_head free;

    /// @brief Entries in use, the oldest first: the order of the catch-up
    struct list_head used;

    /// @brief All entries: the size of the pool over m pages each
    unsigned long nr_entries;

    /// @brief Entries in use
    unsigned long nr_used;

    /// @brief m, the pages of an entry
    unsigned int parity_columns;

    /// @brief nr_entries entries
    struct new_parity *entries;

    /// @brief nr_entries times m pages
    struct page **pages;
};

struct new_parity_pool *new_parity_create(unsigned int parity_columns, unsigned int mb);
void new_parity_destroy(struct new_parity_pool *pool);
struct new_parity *new_parity_find(struct new_parity_pool *pool, u64 stripe);
struct new_parity *new_parity_next(struct new_parity_pool *pool, u64 stripe);
struct new_parity *new_parity_take(struct new_parity_pool *pool, u64 stripe, u64 first);
void new_parity_free(struct new_parity_pool *pool, struct new_parity *entry);

/// @brief The oldest entry in use, or NULL
static inline struct new_parity *new_parity_oldest(struct new_parity_pool *pool)
{
    return list_first_entry_or_null(&pool->used, struct new_parity, list);
}

/// @brief Whether half of the pool or more is in use, so that the catch-up runs at once
static inline bool new_parity_crowded(struct new_parity_pool *pool)
{
    return pool->nr_entries && pool->nr_used * 2 >= pool->nr_entries;
}

#endif
