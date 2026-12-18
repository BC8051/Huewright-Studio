/* ToneRelay Lens Blur · native CPU core (product candidate, from F7 research).
 *
 * Plain C99, no dependencies, no global state, no threads: the caller splits
 * the output into row bands [y0, y1) and runs bands concurrently (ctypes
 * releases the GIL). Every function only writes its own rows.
 *
 * Contract of the correlation routines: identical to
 *     cv2.filter2D(src, -1, kernel, borderType=cv2.BORDER_REPLICATE)
 * (correlation, centred anchor). The caller replicate-pads the source by the
 * kernel half size, so no routine reads outside its arguments:
 *     padded src : (H + kh - 1) x (W + kw - 1) x C float32
 *     dst        :  H x W x C float32
 *
 * Accuracy: float64 accumulation (direct64) or float64 row prefix sums
 * (span). Float32 accumulation and FFT failed the F7 render gate (4 and 679
 * RGB16 codes) because the compositor divides by coverage.
 *
 * Build with floating-point contraction disabled (-ffp-contract=off, MSVC
 * /fp:precise) so the per-node compositing passes reproduce NumPy float32
 * results bit for bit on every platform.
 */
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#if defined(_WIN32)
#define LC_EXPORT __declspec(dllexport)
#else
#define LC_EXPORT __attribute__((visibility("default")))
#endif

#if defined(__x86_64__) || defined(_M_X64)
#if defined(_MSC_VER)
#include <intrin.h>
#endif
#endif

#define LC_ABI 1
#define LC_CHUNK 256

enum { LC_X86_AVX2 = 1, LC_X86_FMA = 2, LC_ARM_NEON = 4, LC_BUILT_AVX2 = 8 };

LC_EXPORT int lc_abi(void) { return LC_ABI; }

/* CPU capabilities of this machine, plus how this library was compiled. */
LC_EXPORT int lc_features(void) {
    int f = 0;
#if defined(__AVX2__)
    f |= LC_BUILT_AVX2;
#endif
#if defined(__x86_64__) || defined(_M_X64)
#if defined(_MSC_VER)
    int r[4];
    __cpuid(r, 0);
    if (r[0] >= 7) {
        __cpuid(r, 1);
        const int osxsave = (r[2] >> 27) & 1, fma = (r[2] >> 12) & 1;
        unsigned long long xcr = osxsave ? _xgetbv(0) : 0;
        if ((xcr & 6) == 6) {
            if (fma) f |= LC_X86_FMA;
            __cpuidex(r, 7, 0);
            if ((r[1] >> 5) & 1) f |= LC_X86_AVX2;
        }
    }
#else
    __builtin_cpu_init();
    if (__builtin_cpu_supports("avx2")) f |= LC_X86_AVX2;
    if (__builtin_cpu_supports("fma")) f |= LC_X86_FMA;
#endif
#elif defined(__aarch64__) || defined(_M_ARM64)
    f |= LC_ARM_NEON;   /* Advanced SIMD is mandatory on AArch64. */
#endif
    return f;
}

/* ---------------------------------------------------------------- correlation */

LC_EXPORT void lc_direct64(const float *src, int H, int W, int C, const float *k, int kh, int kw,
                           float *dst, int y0, int y1) {
    const long ps = (long)(W + kw - 1) * C, n = (long)W * C;
    double acc[LC_CHUNK];
    if (y0 < 0) y0 = 0;
    if (y1 > H) y1 = H;
    for (int y = y0; y < y1; ++y) {
        for (long t0 = 0; t0 < n; t0 += LC_CHUNK) {
            const long m = n - t0 < LC_CHUNK ? n - t0 : LC_CHUNK;
            for (long t = 0; t < m; ++t) acc[t] = 0.;
            for (int j = 0; j < kh; ++j) {
                const float *row = src + (long)(y + j) * ps + t0;
                const float *kr = k + (long)j * kw;
                int i = 0;
                for (; i + 1 < kw; i += 2) {
                    const double v0 = kr[i], v1 = kr[i + 1];
                    if (v0 == 0. && v1 == 0.) continue;
                    const float *s0 = row + (long)i * C, *s1 = s0 + C;
                    for (long t = 0; t < m; ++t) acc[t] += v0 * (double)s0[t] + v1 * (double)s1[t];
                }
                for (; i < kw; ++i) {
                    const double v = kr[i];
                    if (v == 0.) continue;
                    const float *s0 = row + (long)i * C;
                    for (long t = 0; t < m; ++t) acc[t] += v * (double)s0[t];
                }
            }
            float *out = dst + (long)y * n + t0;
            for (long t = 0; t < m; ++t) out[t] = (float)acc[t];
        }
    }
}

/* runs: nr x {row j, start a, end b}: rv * sum(src[a..b-1]);  taps: nt x {row j, column i}: tv * src.
 * Returns 0, or -1 if the band's prefix buffer cannot be allocated. */
LC_EXPORT int lc_span(const float *src, int H, int W, int C, int kh, int kw,
                      const int32_t *runs, const double *rv, int nr,
                      const int32_t *taps, const float *tv, int nt,
                      float *dst, int y0, int y1) {
    if (y0 < 0) y0 = 0;
    if (y1 > H) y1 = H;
    if (y1 <= y0) return 0;
    const int Wp = W + kw - 1, rows = y1 - y0 + kh - 1;
    const long ps = (long)Wp * C, qs = (long)(Wp + 1) * C, n = (long)W * C;
    double *prefix = (double *)malloc(sizeof(double) * (size_t)(qs * rows + n));
    if (!prefix) return -1;
    double *acc = prefix + qs * rows;
    for (int r = 0; r < rows; ++r) {
        const float *s = src + (long)(y0 + r) * ps;
        double *p = prefix + (long)r * qs;
        for (int c = 0; c < C; ++c) p[c] = 0.;
        for (long t = 0; t < ps; ++t) p[t + C] = p[t] + (double)s[t];
    }
    for (int y = y0; y < y1; ++y) {
        memset(acc, 0, sizeof(double) * (size_t)n);
        for (int r = 0; r < nr; ++r) {
            const double *p = prefix + (long)(y - y0 + runs[3 * r]) * qs;
            const double *pb = p + (long)runs[3 * r + 2] * C, *pa = p + (long)runs[3 * r + 1] * C;
            const double v = rv[r];
            for (long t = 0; t < n; ++t) acc[t] += v * (pb[t] - pa[t]);
        }
        for (int q = 0; q < nt; ++q) {
            const float *s = src + (long)(y + taps[2 * q]) * ps + (long)taps[2 * q + 1] * C;
            const double v = tv[q];
            for (long t = 0; t < n; ++t) acc[t] += v * (double)s[t];
        }
        float *out = dst + (long)y * n;
        for (long t = 0; t < n; ++t) out[t] = (float)acc[t];
    }
    free(prefix);
    return 0;
}

/* ------------------------------------------------------------- per-node passes
 * Same float32 operations, in the same order, as bokeh_renderer.composite.
 * Strides are in elements; ROI rows may be non-contiguous. */

/* mass/tail = basis(radii); data[:3] = light * mass; data[3] = mass; data[4] = tail */
LC_EXPORT void lc_node_prepare(const float *light, long ls, const float *radii, long rs, int W,
                               float left, float right, float rn, float nl, float *data, int y0, int y1) {
    for (int y = y0; y < y1; ++y) {
        const float *l = light + (long)y * ls, *r = radii + (long)y * rs;
        float *d = data + (long)y * W * 5;
        for (int x = 0; x < W; ++x) {
            const float v = r[x];
            float total = (right - v) / rn;
            total = total < 0.f ? 0.f : (total > 1.f ? 1.f : total);
            float rise = (v - left) / nl;
            rise = rise > 0.f ? rise : 0.f;
            const float mass = total < rise ? total : rise;
            d[5 * x] = l[3 * x] * mass;
            d[5 * x + 1] = l[3 * x + 1] * mass;
            d[5 * x + 2] = l[3 * x + 2] * mass;
            d[5 * x + 3] = mass;
            d[5 * x + 4] = total;
        }
    }
}

/* density, alpha and colour of a filtered layer. Returns how many not-yet-valid
 * pixels have 0 < alpha < .9999 (the compositor's "missing" set). */
LC_EXPORT long lc_node_resolve(const float *layer, int W, const unsigned char *valid, long vs,
                               float *color, float *alpha, int y0, int y1) {
    long missing = 0;
    const float tiny = 1e-6f, nearly = .9999f;
    for (int y = y0; y < y1; ++y) {
        const float *L = layer + (long)y * W * 5;
        const unsigned char *ok = valid + (long)y * vs;
        float *c = color + (long)y * W * 3, *a = alpha + (long)y * W;
        for (int x = 0; x < W; ++x) {
            const float density = L[5 * x + 3] > 0.f ? L[5 * x + 3] : 0.f;
            const float tail = L[5 * x + 4] > tiny ? L[5 * x + 4] : tiny;
            float al = density / tail;
            al = al < 0.f ? 0.f : (al > 1.f ? 1.f : al);
            const float den = density > tiny ? density : tiny;
            if (density < tiny) {
                c[3 * x] = c[3 * x + 1] = c[3 * x + 2] = 0.f;
                al = 0.f;
            } else {
                c[3 * x] = L[5 * x] / den;
                c[3 * x + 1] = L[5 * x + 1] / den;
                c[3 * x + 2] = L[5 * x + 2] / den;
            }
            a[x] = al;
            if (!ok[x] && al > 0.f && al < nearly) ++missing;
        }
    }
    return missing;
}

/* alpha[~valid & alpha>0] = 1; result += (color - result) * alpha; valid |= alpha > 0 */
LC_EXPORT void lc_node_blend(float *result, long qs, unsigned char *valid, long vs,
                             const float *color, const float *alpha, int W, int y0, int y1) {
    for (int y = y0; y < y1; ++y) {
        float *q = result + (long)y * qs;
        unsigned char *ok = valid + (long)y * vs;
        const float *c = color + (long)y * W * 3, *a = alpha + (long)y * W;
        for (int x = 0; x < W; ++x) {
            float al = a[x];
            if (al > 0.f) {           /* alpha == 0 adds +-0, which leaves every finite value unchanged */
                if (!ok[x]) al = 1.f;
                for (int ch = 0; ch < 3; ++ch) {
                    const float diff = c[3 * x + ch] - q[3 * x + ch];
                    const float step = diff * al;
                    q[3 * x + ch] = q[3 * x + ch] + step;
                }
                ok[x] = 1;
            }
        }
    }
}
