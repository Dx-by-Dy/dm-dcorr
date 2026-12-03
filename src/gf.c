#include <linux/bug.h>
#include <linux/cache.h>
#include <linux/string.h>

#include "gf.h"

/// @brief The product of every two elements, built by gf_init: 64 KiB
static u8 gf_mul_table[256][256] __ro_after_init;

/// @brief The inverse of every non-zero element, built by gf_init
static u8 gf_inv_table[256] __ro_after_init;

/// @brief Builds the tables of the field from the powers of its generator, 2
/// @details Called once when the module loads, before any table of the target exists.
void __init gf_init(void)
{
    u8 exp[255];
    u8 log[256];
    unsigned int x = 1;

    for (unsigned int i = 0; i < 255; i++)
    {
        exp[i] = (u8)x;
        log[x] = (u8)i;
        x <<= 1;
        if (x & 0x100)
            x ^= GF_POLYNOMIAL;
    }
    // 2 generates the field: its powers come back to 1 only after all 255 non-zero elements
    WARN_ON(x != 1);

    for (unsigned int a = 1; a < 256; a++)
    {
        for (unsigned int b = 1; b < 256; b++)
            gf_mul_table[a][b] = exp[(log[a] + log[b]) % 255];
        gf_inv_table[a] = exp[(255 - log[a]) % 255];
    }
}

/// @brief The coefficient of a data member in a parity, D38
/// @param parity_columns m, the parity members of a stripe
/// @param parity         Index of the parity member, from 0 to m - 1
/// @param data           Index of the data member, from 0 to k - 1
/// @return y / (parity ^ y), y = m + data; 1 for parity 0
u8 gf_coef(unsigned int parity_columns, unsigned int parity, unsigned int data)
{
    unsigned int y = parity_columns + data;

    // k + m is at most 64, so every point is a byte and parity ^ y is never zero
    return gf_mul_table[y][gf_inv_table[parity ^ y]];
}

/// @brief Adds a multiple of a block to another: dst += coef * src, byte by byte
void gf_mul_add(u8 *dst, const u8 *src, u8 coef, size_t len)
{
    const u8 *row = gf_mul_table[coef];

    if (coef == 0)
        return;
    if (coef == 1)
    {
        for (size_t i = 0; i < len; i++)
            dst[i] ^= src[i];
        return;
    }
    for (size_t i = 0; i < len; i++)
        dst[i] ^= row[src[i]];
}
