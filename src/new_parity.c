#include <linux/err.h>
#include <linux/gfp.h>
#include <linux/highmem.h>
#include <linux/mm.h>
#include <linux/slab.h>

#include "dcorr-format.h"
#include "new_parity.h"

// The data columns of a stripe fit the bits of new_parity.columns
static_assert(DCORR_MAX_COLUMNS <= 64);

static int new_parity_cmp(const void *stripe, const struct rb_node *node)
{
    u64 a = *(const u64 *)stripe;
    u64 b = rb_entry(node, struct new_parity, node)->stripe;

    return a < b ? -1 : a > b;
}

static bool new_parity_less(struct rb_node *a, const struct rb_node *b)
{
    return rb_entry(a, struct new_parity, node)->stripe < rb_entry(b, struct new_parity, node)->stripe;
}

/// @brief Frees the pool with its pages
void new_parity_destroy(struct new_parity_pool *pool)
{
    if (!pool)
        return;

    if (pool->pages)
    {
        for (unsigned long i = 0; i < pool->nr_entries * pool->parity_columns; i++)
        {
            if (pool->pages[i])
                __free_page(pool->pages[i]);
        }
    }
    kvfree(pool->pages);
    kvfree(pool->entries);
    kfree(pool);
}

/// @brief Allocates the pool of the parity of new data whole, its pages zero
/// @details
/// Its entries are as many as mb MiB holds of m pages each, none with mb = 0.
///
/// Expected execution context - process, may sleep.
/// @return The pool, or ERR_PTR(-ENOMEM)
struct new_parity_pool *new_parity_create(unsigned int parity_columns, unsigned int mb)
{
    struct new_parity_pool *pool = kzalloc_obj(*pool, GFP_KERNEL);
    unsigned long pages;

    if (!pool)
        return ERR_PTR(-ENOMEM);

    pool->tree = RB_ROOT;
    INIT_LIST_HEAD(&pool->free);
    INIT_LIST_HEAD(&pool->used);
    pool->parity_columns = parity_columns;
    pool->nr_entries = ((unsigned long)mb << (20 - PAGE_SHIFT)) / parity_columns;
    pages = pool->nr_entries * parity_columns;

    pool->entries = kvcalloc(pool->nr_entries, sizeof(*pool->entries), GFP_KERNEL);
    pool->pages = kvcalloc(pages, sizeof(*pool->pages), GFP_KERNEL);
    if ((pool->nr_entries && !pool->entries) || (pages && !pool->pages))
        goto error;

    for (unsigned long i = 0; i < pages; i++)
    {
        pool->pages[i] = alloc_page(GFP_KERNEL | __GFP_ZERO);
        if (!pool->pages[i])
            goto error;
    }

    for (unsigned long i = 0; i < pool->nr_entries; i++)
    {
        struct new_parity *entry = &pool->entries[i];

        RB_CLEAR_NODE(&entry->node);
        entry->pages = pool->pages + i * parity_columns;
        list_add_tail(&entry->list, &pool->free);
    }

    return pool;

error:
    new_parity_destroy(pool);
    return ERR_PTR(-ENOMEM);
}

/// @brief The entry of a stripe, or NULL
struct new_parity *new_parity_find(struct new_parity_pool *pool, u64 stripe)
{
    return rb_entry_safe(rb_find(&stripe, &pool->tree, new_parity_cmp), struct new_parity, node);
}

/// @brief The entry in use with the lowest stripe from a stripe on, or NULL
struct new_parity *new_parity_next(struct new_parity_pool *pool, u64 stripe)
{
    struct rb_node *node = pool->tree.rb_node;
    struct new_parity *next = NULL;

    while (node)
    {
        struct new_parity *entry = rb_entry(node, struct new_parity, node);

        if (entry->stripe < stripe)
            node = node->rb_right;
        else
        {
            next = entry;
            node = node->rb_left;
        }
    }

    return next;
}

/// @brief Takes a free entry for a stripe that has none, the newest by age; the caller saw that one is free
/// @param stripe The number of the stripe, see cache_stripe_index
/// @param first  The slot of its member in column 0
struct new_parity *new_parity_take(struct new_parity_pool *pool, u64 stripe, u64 first)
{
    struct new_parity *entry = list_first_entry(&pool->free, struct new_parity, list);

    list_move_tail(&entry->list, &pool->used);
    entry->stripe = stripe;
    entry->first = first;
    entry->columns = 0;
    rb_add(&entry->node, &pool->tree, new_parity_less);
    WRITE_ONCE(pool->nr_used, pool->nr_used + 1);

    return entry;
}

/// @brief Gives an entry back to the pool, its pages zeroed
void new_parity_free(struct new_parity_pool *pool, struct new_parity *entry)
{
    for (unsigned int i = 0; i < pool->parity_columns; i++)
        memzero_page(entry->pages[i], 0, PAGE_SIZE);
    rb_erase(&entry->node, &pool->tree);
    RB_CLEAR_NODE(&entry->node);
    list_move(&entry->list, &pool->free);
    WRITE_ONCE(pool->nr_used, pool->nr_used - 1);
}
