#ifndef GF_H
#define GF_H

#include <linux/types.h>

/*
 * The code of the parity, D38: Reed-Solomon over GF(2^8) with the polynomial
 * x^8 + x^4 + x^3 + x^2 + 1 (0x11d), whose parity rows are a Cauchy matrix
 * scaled so that the first row is all ones.
 *
 * Parity member i, from 0 to m - 1, has the point x_i = i; data member j, from
 * 0 to k - 1, the point y_j = m + j. The coefficient of data member j in parity
 * i is
 *
 *   a_ij = (x_0 + y_j) / (x_i + y_j) = y_j / (i ^ y_j)
 *
 * so a_0j = 1 and parity 0 is the XOR of the data. Byte b of parity i is the
 * sum over j of a_ij times byte b of data member j; a data member whose bit in
 * the bitmap of written chunks is clear counts as zeros. The tests compute the
 * same in Python from this definition.
 */

/// @brief The polynomial of the field, D38
#define GF_POLYNOMIAL 0x11d

void gf_init(void);
u8 gf_coef(unsigned int parity_columns, unsigned int parity, unsigned int data);
void gf_mul_add(u8 *dst, const u8 *src, u8 coef, size_t len);
u8 gf_mul(u8 a, u8 b);
int gf_invert(u8 *matrix, u8 *inverse, unsigned int n);

#endif
