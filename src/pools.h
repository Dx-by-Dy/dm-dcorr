#ifndef POOLS_H
#define POOLS_H

// The sizes of the pools of a device, all allocated in dcorr_ctr.
//
// Built with DCORR_SMALL_POOLS (make small, deploy/vm.sh reinit -s or test -s),
// each pool is as small as the code allows, so that a wait for a pool that a
// deadlock needs is reached in every test, not only under a load that empties
// the pool. The tests read the sizes from the parameters of the module, see
// dm-dcorr.c, and skip what needs the ordinary ones.

#include <linux/sizes.h>

#include "dcorr-format.h"

#ifndef DCORR_SMALL_POOLS

/// @brief Whether the pools are the smallest ones, for the parameter small_pools of the module
#define POOLS_SMALL false

/// @brief Entries of the cache, one chunk of data each: 64 MiB
#define CACHE_ENTRIES (SZ_64M / (DCORR_CHUNK_SECTORS * DCORR_SECTOR_SIZE))

/// @brief Write back jobs, so lower writes of the cache, in flight at once
#define CACHE_JOBS 256

/// @brief Chunks that reads may hand to the worker to settle before it runs, see cache_queue_settle
#define CACHE_SETTLES 64

/// @brief Metadata areas kept in RAM, both copies of a region each: 4 MiB
#define METADATA_AREAS 32

/// @brief Parity entries, apart from the entries of the cache, two pages each: 8 MiB; never fewer than m
#define PARITY_ENTRIES 1024

/// @brief Lower reads and write back jobs that may be in flight at once
/// @details
/// A bio-based device has no request queue with tags, so without a limit the
/// submitters fill memory with reads and jobs. 4096 of them are 16 MiB of data,
/// far more than a disk queue of 256 requests takes, so ordinary load never
/// reaches it.
#define MAX_IN_FLIGHT 4096

#else

#define POOLS_SMALL true
#define CACHE_ENTRIES 8UL
#define CACHE_JOBS 1
#define CACHE_SETTLES 1
#define METADATA_AREAS 2
#define PARITY_ENTRIES 1
#define MAX_IN_FLIGHT 2

#endif

#endif
