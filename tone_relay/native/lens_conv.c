/* ToneRelay Lens Blur F7 · aperture convolution kernels (CPU reference).
 *
 * Same contract as cv2.filter2D(src, -1, kernel, borderType=BORDER_REPLICATE)
 * with the anchor at the kernel centre: correlation, not convolution.  The
 * caller pads the source by the kernel half size (replicate) so every routine
 * here reads only valid memory and has no border branches.
 *
 *   padded src : (H + kh - 1) x (W + kw - 1) x C, float32, row-major
 *   dst        :  H x W x C, float32
 *
 * lc_direct  : plain multiply-add over every kernel tap (SIMD-friendly rows).
 * lc_span    : exact run decomposition.  Each kernel row is split by the
 *              caller into constant runs plus residual taps.  A run is one
 *              difference of a float64 row prefix sum, so a disk of radius r
 *              costs O(r) instead of O(r^2) per pixel.  No approximation is
 *              made beyond float rounding.
 *
 * Threads: OpenMP over output rows when compiled with -fopenmp.
 */
#include <stdlib.h>
#include <string.h>
#ifdef _OPENMP
#include <omp.h>
#endif

#if defined(_WIN32)
#define LC_EXPORT __declspec(dllexport)
#else
#define LC_EXPORT __attribute__((visibility("default")))
#endif

LC_EXPORT int lc_version(void) { return 5; }

static void set_threads(int threads) {
#ifdef _OPENMP
    if (threads > 0) omp_set_num_threads(threads);
#else
    (void)threads;
#endif
}

#define LC_CHUNK 512   /* output floats kept hot in L1 while every tap is applied */

LC_EXPORT void lc_direct(const float *src, int H, int W, int C,
                         const float *k, int kh, int kw, float *dst, int threads) {
    const long ps = (long)(W + kw - 1) * C;   /* padded row stride */
    const long n = (long)W * C;
    set_threads(threads);
    #pragma omp parallel for schedule(dynamic, 2)
    for (int y = 0; y < H; ++y) {
        float acc[LC_CHUNK];
        for (long t0 = 0; t0 < n; t0 += LC_CHUNK) {
            const long m = n - t0 < LC_CHUNK ? n - t0 : LC_CHUNK;
            for (long t = 0; t < m; ++t) acc[t] = 0.f;
            for (int j = 0; j < kh; ++j) {
                const float *row = src + (long)(y + j) * ps + t0;
                const float *kr = k + (long)j * kw;
                int i = 0;
                /* Four taps per pass: one accumulator round trip per four FMAs. */
                for (; i + 3 < kw; i += 4) {
                    const float v0 = kr[i], v1 = kr[i+1], v2 = kr[i+2], v3 = kr[i+3];
                    if (v0 == 0.f && v1 == 0.f && v2 == 0.f && v3 == 0.f) continue;
                    const float *s0 = row + (long)i * C, *s1 = s0 + C, *s2 = s1 + C, *s3 = s2 + C;
                    for (long t = 0; t < m; ++t)
                        acc[t] += v0 * s0[t] + v1 * s1[t] + v2 * s2[t] + v3 * s3[t];
                }
                for (; i < kw; ++i) {
                    const float v = kr[i];
                    if (v == 0.f) continue;
                    const float *s0 = row + (long)i * C;
                    for (long t = 0; t < m; ++t) acc[t] += v * s0[t];
                }
            }
            float *out = dst + (long)y * n + t0;
            for (long t = 0; t < m; ++t) out[t] = acc[t];
        }
    }
}

/* Same as lc_direct with float64 accumulation: float32 sums of ~10^3 taps
 * lose up to ~1e-6 relative, which the coverage division in the compositor
 * can amplify where density is small. */
LC_EXPORT void lc_direct64(const float *src, int H, int W, int C,
                           const float *k, int kh, int kw, float *dst, int threads) {
    const long ps = (long)(W + kw - 1) * C;
    const long n = (long)W * C;
    set_threads(threads);
    #pragma omp parallel for schedule(dynamic, 2)
    for (int y = 0; y < H; ++y) {
        double acc[LC_CHUNK];
        for (long t0 = 0; t0 < n; t0 += LC_CHUNK) {
            const long m = n - t0 < LC_CHUNK ? n - t0 : LC_CHUNK;
            for (long t = 0; t < m; ++t) acc[t] = 0.;
            for (int j = 0; j < kh; ++j) {
                const float *row = src + (long)(y + j) * ps + t0;
                const float *kr = k + (long)j * kw;
                int i = 0;
                for (; i + 1 < kw; i += 2) {
                    const double v0 = kr[i], v1 = kr[i+1];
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

/* runs:  nr x {row j, start a, end b} (int32), rv: nr values  (sum src[a..b-1])
 * taps:  nt x {row j, column i} (int32),        tv: nt values */
LC_EXPORT int lc_span(const float *src, int H, int W, int C, int kh, int kw,
                      const int *runs, const double *rv, int nr,
                      const int *taps, const float *tv, int nt,
                      float *dst, int threads) {
    const int Hp = H + kh - 1, Wp = W + kw - 1;
    const long ps = (long)Wp * C, qs = (long)(Wp + 1) * C, n = (long)W * C;
    double *prefix = (double *)malloc(sizeof(double) * qs * Hp);
    if (!prefix) return -1;
    set_threads(threads);
    #pragma omp parallel
    {
        #pragma omp for schedule(static)
        for (int y = 0; y < Hp; ++y) {
            const float *s = src + (long)y * ps;
            double *p = prefix + (long)y * qs;
            for (int c = 0; c < C; ++c) p[c] = 0.;
            for (long t = 0; t < ps; ++t) p[t + C] = p[t] + (double)s[t];
        }
        double *acc = (double *)malloc(sizeof(double) * n);
        #pragma omp for schedule(dynamic, 4)
        for (int y = 0; y < H; ++y) {
            if (!acc) continue;
            memset(acc, 0, sizeof(double) * n);
            for (int r = 0; r < nr; ++r) {
                const double *p = prefix + (long)(y + runs[3*r]) * qs;
                const double *pb = p + (long)runs[3*r + 2] * C, *pa = p + (long)runs[3*r + 1] * C;
                const double v = rv[r];
                for (long t = 0; t < n; ++t) acc[t] += v * (pb[t] - pa[t]);
            }
            for (int q = 0; q < nt; ++q) {
                const float *s = src + (long)(y + taps[2*q]) * ps + (long)taps[2*q + 1] * C;
                const double v = tv[q];
                for (long t = 0; t < n; ++t) acc[t] += v * s[t];
            }
            float *out = dst + (long)y * n;
            for (long t = 0; t < n; ++t) out[t] = (float)acc[t];
        }
        free(acc);
    }
    free(prefix);
    return 0;
}

/* ------------------------------------------------------------------------
 * Per-node compositing passes of bokeh_renderer.composite (split is None).
 * These reproduce the NumPy float32 expressions operation by operation, so
 * they must not be contracted into fused multiply-adds.
 * Strides are in elements; rows of the ROI views may be non-contiguous.
 * ---------------------------------------------------------------------- */
#if defined(__clang__)
#define LC_EXACT_BEGIN _Pragma("clang fp contract(off)")
#define LC_EXACT_ATTR
#elif defined(__GNUC__)
#define LC_EXACT_BEGIN
#define LC_EXACT_ATTR __attribute__((optimize("fp-contract=off")))
#else
#define LC_EXACT_BEGIN
#define LC_EXACT_ATTR
#endif

/* mass/tail = basis(radii); data[:3] = light * mass; data[3] = mass; data[4] = tail */
LC_EXPORT LC_EXACT_ATTR void lc_node_prepare(const float *light, long ls, const float *radii, long rs,
                                             int H, int W, float left, float node, float right,
                                             float rn, float nl, float *data) {
    LC_EXACT_BEGIN
    for (int y = 0; y < H; ++y) {
        const float *l = light + (long)y * ls, *r = radii + (long)y * rs;
        float *d = data + (long)y * W * 5;
        for (int x = 0; x < W; ++x) {
            const float v = r[x];
            float total = (right - v) / rn;
            total = total < 0.f ? 0.f : (total > 1.f ? 1.f : total);
            float rise = (v - left) / nl;
            rise = rise > 0.f ? rise : 0.f;
            const float mass = total < rise ? total : rise;
            d[5*x] = l[3*x] * mass; d[5*x+1] = l[3*x+1] * mass; d[5*x+2] = l[3*x+2] * mass;
            d[5*x+3] = mass; d[5*x+4] = total;
        }
    }
    (void)node;
}

/* density/alpha/color from the filtered layer. Returns the number of pixels
 * that are not yet valid with 0 < alpha < .9999 (the "missing" set). */
LC_EXPORT LC_EXACT_ATTR long lc_node_resolve(const float *layer, int H, int W, const unsigned char *valid, long vs,
                                             float *color, float *alpha) {
    LC_EXACT_BEGIN
    long missing = 0;
    const float tiny = 1e-6f, nearly = .9999f;
    for (int y = 0; y < H; ++y) {
        const float *L = layer + (long)y * W * 5;
        const unsigned char *ok = valid + (long)y * vs;
        float *c = color + (long)y * W * 3, *a = alpha + (long)y * W;
        for (int x = 0; x < W; ++x) {
            const float density = L[5*x+3] > 0.f ? L[5*x+3] : 0.f;
            const float tail = L[5*x+4] > tiny ? L[5*x+4] : tiny;
            float al = density / tail;
            al = al < 0.f ? 0.f : (al > 1.f ? 1.f : al);
            const float den = density > tiny ? density : tiny;
            if (density < tiny) {
                c[3*x] = c[3*x+1] = c[3*x+2] = 0.f; al = 0.f;
            } else {
                c[3*x] = L[5*x] / den; c[3*x+1] = L[5*x+1] / den; c[3*x+2] = L[5*x+2] / den;
            }
            a[x] = al;
            if (!ok[x] && al > 0.f && al < nearly) ++missing;
        }
    }
    return missing;
}

/* alpha[~valid & alpha>0] = 1; result += (color - result) * alpha; valid |= alpha > 0 */
LC_EXPORT LC_EXACT_ATTR void lc_node_blend(float *result, long qs, unsigned char *valid, long vs,
                                           const float *color, const float *alpha, int H, int W) {
    LC_EXACT_BEGIN
    for (int y = 0; y < H; ++y) {
        float *q = result + (long)y * qs;
        unsigned char *ok = valid + (long)y * vs;
        const float *c = color + (long)y * W * 3, *a = alpha + (long)y * W;
        for (int x = 0; x < W; ++x) {
            float al = a[x];
            if (al > 0.f) {
                if (!ok[x]) al = 1.f;
                for (int ch = 0; ch < 3; ++ch) {
                    const float diff = c[3*x+ch] - q[3*x+ch];
                    const float step = diff * al;
                    q[3*x+ch] = q[3*x+ch] + step;
                }
                ok[x] = 1;
            } else {
                /* alpha == 0: NumPy still adds (color - result) * 0, which is +0 or -0;
                 * x + (+-0) == x for every finite x, NaN cannot occur here. */
            }
        }
    }
}
