#include <linux/bug.h>
#include <linux/errno.h>
#include <linux/minmax.h>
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

/// @brief The product of two elements of the field
u8 gf_mul(u8 a, u8 b)
{
    return gf_mul_table[a][b];
}

/// @brief Inverts a square matrix of the field, by Gauss-Jordan elimination
/// @details
/// The rebuild (D42) solves for the unknown members of a stripe with as many
/// parities as unknowns: the matrix of their coefficients, a square submatrix
/// of the Cauchy matrix of the code, scaled by column, is never singular. The
/// matrix is overwritten.
/// @param matrix  n * n elements, row by row
/// @param inverse Set to its n * n elements
/// @param n       The order, at most the parity columns
/// @return 0, or -EINVAL if the matrix is singular
int gf_invert(u8 *matrix, u8 *inverse, unsigned int n)
{
    memset(inverse, 0, n * n);
    for (unsigned int i = 0; i < n; i++)
        inverse[i * n + i] = 1;

    for (unsigned int col = 0; col < n; col++)
    {
        unsigned int pivot = col;
        u8 scale;

        while (pivot < n && !matrix[pivot * n + col])
            pivot++;
        if (pivot == n)
            return -EINVAL;
        if (pivot != col)
        {
            for (unsigned int j = 0; j < n; j++)
            {
                swap(matrix[pivot * n + j], matrix[col * n + j]);
                swap(inverse[pivot * n + j], inverse[col * n + j]);
            }
        }

        scale = gf_inv_table[matrix[col * n + col]];
        for (unsigned int j = 0; j < n; j++)
        {
            matrix[col * n + j] = gf_mul_table[scale][matrix[col * n + j]];
            inverse[col * n + j] = gf_mul_table[scale][inverse[col * n + j]];
        }

        for (unsigned int row = 0; row < n; row++)
        {
            u8 factor = matrix[row * n + col];

            if (row == col || !factor)
                continue;
            for (unsigned int j = 0; j < n; j++)
            {
                matrix[row * n + j] ^= gf_mul_table[factor][matrix[col * n + j]];
                inverse[row * n + j] ^= gf_mul_table[factor][inverse[col * n + j]];
            }
        }
    }

    return 0;
}
