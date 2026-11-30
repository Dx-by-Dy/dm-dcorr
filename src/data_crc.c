#include <linux/bio.h>
#include <linux/highmem.h>

#include "data_crc.h"

/// @brief Computes the CRC of each data sector of a range of a bio
/// @details
/// A sector may lie across two segments, so its CRC goes on from one segment
/// to the next. The range must hold whole sectors.
///
/// Expected execution context - process.
/// @param salt_crc The CRC of the salt, see data_crc_salt
/// @param sector   The logical sector at the start of the range
/// @param bio      The bio
/// @param iter     The range: bi_iter of a bio not yet submitted, or a copy of it taken before
/// @param crc      Where the CRC of each sector goes, in order, with room for all of them
void data_crc_bio(u64 salt_crc, sector_t sector, struct bio *bio, struct bvec_iter iter, __le64 *crc)
{
    u64 current_crc = data_crc_seed(salt_crc, sector);
    unsigned int in_sector = 0;
    struct bvec_iter pos_iter;
    struct bio_vec bvec;

    __bio_for_each_segment(bvec, bio, pos_iter, iter)
    {
        void *addr = kmap_local_page(bvec.bv_page);
        unsigned int pos = 0;

        while (pos < bvec.bv_len)
        {
            unsigned int len = min(bvec.bv_len - pos, SECTOR_SIZE - in_sector);

            current_crc = crc64_be(current_crc, addr + bvec.bv_offset + pos, len);
            pos += len;
            in_sector += len;

            if (in_sector == SECTOR_SIZE)
            {
                *crc++ = cpu_to_le64(current_crc);
                current_crc = data_crc_seed(salt_crc, ++sector);
                in_sector = 0;
            }
        }

        kunmap_local(addr);
    }
}
