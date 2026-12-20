/* ToneRelay colour core · native CPU 3D LUT for the interactive preview (2.4.1).
 *
 * Plain C99, no dependencies, no global state, no threads: the caller splits
 * the image into row bands [y0, y1) and runs bands concurrently (ctypes
 * releases the GIL). Every call only writes its own rows.
 *
 * Contract: bit for bit the float32 result of tone_relay.color.apply_cube()
 * (tetrahedral interpolation) on an RGB16 image, optionally followed by
 * tone_relay.color.to_u16(). The per-code cell index and fraction tables are
 * computed by NumPy in the caller (color_native.py), so the only arithmetic
 * here is the four-corner blend, written in apply_cube's operation order.
 *
 * Build with floating-point contraction disabled (-ffp-contract=off, MSVC
 * /fp:precise): a fused multiply-add would change the last bit.
 */
#include <stdint.h>
#include <stddef.h>

#if defined(_MSC_VER)
#pragma fp_contract(off)
#endif

#if defined(_WIN32)
#define CC_EXPORT __declspec(dllexport)
#else
#define CC_EXPORT __attribute__((visibility("default")))
#endif

#define CC_ABI 1

enum { CC_FLOAT_RGB = 0, CC_U16_RGB = 1, CC_U16_RGBX = 2 };

CC_EXPORT int cc_abi(void) { return CC_ABI; }

/* np.rint(np.clip(v, 0, 1) * 65535) as uint16. Adding 2^23 rounds a float32 in
 * [0, 2^23) to an integer in the current mode (round half to even), which is
 * what np.rint does. NaN maps to 0. */
static uint16_t cc_code(float v) {
    float t;
    if (!(v >= 0.0f)) return 0;
    if (v > 1.0f) v = 1.0f;
    t = v * 65535.0f + 8388608.0f;
    return (uint16_t)(int)(t - 8388608.0f);
}

/* src        : RGB16 rows, `src_stride` bytes apart, W pixels wide
 * cube       : n * n * n * 3 float32, indexed [r][g][b][channel]
 * cell, frac : 65536 entries each: lattice cell and position inside it per code
 * dst        : rows `dst_stride` bytes apart; layout chosen by `mode`           */
CC_EXPORT void cc_lut_rows(const uint16_t *src, ptrdiff_t src_stride, int W, int y0, int y1,
                           const float *cube, int n, const int32_t *cell, const float *frac,
                           void *dst, ptrdiff_t dst_stride, int mode) {
    const int nr = n * n, far = nr + n + 1;
    int y, x;
    for (y = y0; y < y1; y++) {
        const uint16_t *s = (const uint16_t *)((const char *)src + (ptrdiff_t)y * src_stride);
        char *row = (char *)dst + (ptrdiff_t)y * dst_stride;
        float *df = (float *)row;
        uint16_t *du = (uint16_t *)row;
        for (x = 0; x < W; x++, s += 3) {
            const float r = frac[s[0]], g = frac[s[1]], b = frac[s[2]];
            const int origin = (cell[s[0]] * n + cell[s[1]]) * n + cell[s[2]];
            const int largest = (r >= g && r >= b) ? nr : (g >= b ? n : 1);
            const int smallest = (b <= g && b <= r) ? 1 : (g <= r ? n : nr);
            const int mid = far - largest - smallest;
            float hi = r > g ? r : g, low = r < g ? r : g, middle;
            float w0, w1, w2;
            const float *p0 = cube + 3 * (size_t)origin;
            const float *p1 = p0 + 3 * largest;
            const float *p2 = p1 + 3 * mid;
            const float *p3 = p0 + 3 * far;
            float m0, m1, m2;
            if (b > hi) hi = b;
            if (b < low) low = b;
            middle = r + g;
            middle = middle + b;
            middle = middle - hi;
            middle = middle - low;
            w0 = 1.0f - hi;
            w1 = hi - middle;
            w2 = middle - low;
            m0 = p0[0] * w0; m1 = p0[1] * w0; m2 = p0[2] * w0;
            m0 = m0 + p1[0] * w1; m1 = m1 + p1[1] * w1; m2 = m2 + p1[2] * w1;
            m0 = m0 + p2[0] * w2; m1 = m1 + p2[1] * w2; m2 = m2 + p2[2] * w2;
            m0 = m0 + p3[0] * low; m1 = m1 + p3[1] * low; m2 = m2 + p3[2] * low;
            if (mode == CC_FLOAT_RGB) {
                df[0] = m0; df[1] = m1; df[2] = m2;
                df += 3;
            } else if (mode == CC_U16_RGB) {
                du[0] = cc_code(m0); du[1] = cc_code(m1); du[2] = cc_code(m2);
                du += 3;
            } else {
                du[0] = cc_code(m0); du[1] = cc_code(m1); du[2] = cc_code(m2); du[3] = 65535;
                du += 4;
            }
        }
    }
}

/* RGB16 -> RGBX16 (alpha 65535) without a LUT: an identity cube frame. */
CC_EXPORT void cc_pack_rows(const uint16_t *src, ptrdiff_t src_stride, int W, int y0, int y1,
                            uint16_t *dst, ptrdiff_t dst_stride) {
    int y, x;
    for (y = y0; y < y1; y++) {
        const uint16_t *s = (const uint16_t *)((const char *)src + (ptrdiff_t)y * src_stride);
        uint16_t *d = (uint16_t *)((char *)dst + (ptrdiff_t)y * dst_stride);
        for (x = 0; x < W; x++, s += 3, d += 4) {
            d[0] = s[0]; d[1] = s[1]; d[2] = s[2]; d[3] = 65535;
        }
    }
}

/* Provisional white-balance preview: a 3x3 matrix in linear light on an sRGB RGB16 image.
 * to_linear : 65536 float32, linear value of every code
 * matrix    : 9 float32, row major
 * to_code   : 65536 uint16, sRGB code of every 16-bit linear level (the result is clipped to [0, 1]) */
CC_EXPORT void cc_matrix_rows(const uint16_t *src, ptrdiff_t src_stride, int W, int y0, int y1,
                              const float *to_linear, const float *matrix, const uint16_t *to_code,
                              uint16_t *dst, ptrdiff_t dst_stride) {
    int y, x, c;
    for (y = y0; y < y1; y++) {
        const uint16_t *s = (const uint16_t *)((const char *)src + (ptrdiff_t)y * src_stride);
        uint16_t *d = (uint16_t *)((char *)dst + (ptrdiff_t)y * dst_stride);
        for (x = 0; x < W; x++, s += 3, d += 3) {
            const float r = to_linear[s[0]], g = to_linear[s[1]], b = to_linear[s[2]];
            for (c = 0; c < 3; c++) {
                float v = matrix[3 * c] * r + matrix[3 * c + 1] * g + matrix[3 * c + 2] * b;
                if (!(v >= 0.0f)) v = 0.0f;
                if (v > 1.0f) v = 1.0f;
                d[c] = to_code[(int)(v * 65535.0f + 0.5f)];
            }
        }
    }
}
