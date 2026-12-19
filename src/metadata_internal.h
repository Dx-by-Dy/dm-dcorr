#ifndef METADATA_INTERNAL_H
#define METADATA_INTERNAL_H

// What the two files of the metadata cache share: metadata.c and metadata_trail.c

#include <linux/blk_types.h>
#include <linux/mm.h>

#include "metadata.h"

/// @brief Address of a metadata block in the pages of one copy of an area, or of the scratch area
/// @details The pages come from the direct map, and a block never crosses a page.
static inline void *metadata_block_address(struct page *const *pages, unsigned int index)
{
    unsigned int byte = index * METADATA_BLOCK_BYTES;

    return page_address(pages[byte / PAGE_SIZE]) + byte % PAGE_SIZE;
}

/// @brief Copies both entries of a slot, by enum metadata_copy; the lock must be held
/// @details A copy whose metadata block failed to read is replaced with the other one.
static inline void metadata_entries_locked(const struct metadata_area *area, u64 slot,
                                           struct metadata_entry md[METADATA_COPIES])
{
    unsigned int index = metadata_area_block(area, slot);

    for (unsigned int copy = 0; copy < METADATA_COPIES; copy++)
    {
        enum metadata_copy from = test_bit(index, area->bad[copy]) ? !copy : copy;

        md[copy] = *metadata_area_entry(area, from, slot);
    }
}

// metadata.c
void metadata_trace_loaded(struct metadata_area *area, enum metadata_copy copy, unsigned int index);
sector_t metadata_copy_start(const struct metadata_area *area, enum metadata_copy copy);
int metadata_io(struct metadata_area *area, enum metadata_copy copy, struct page *const *pages,
                unsigned int first, unsigned int end, blk_opf_t opf);
bool metadata_put_locked(struct metadata_cache *mc, struct metadata_area *area) __must_hold(&mc->lock);

// metadata_trail.c
void metadata_take_kept_locked(struct metadata_cache *mc, struct metadata_area *area) __must_hold(&mc->lock);

#endif
