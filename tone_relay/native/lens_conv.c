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

LC_EXPORT int lc_version(void) { return 3; }

static void set_threads(int threads) {
#ifdef _OPENMP
    if (threads > 0) omp_set_num_threads(threads);
#else
    (void)threads;
#endif
}

LC_EXPORT void lc_direct(const float *src, int H, int W, int C,
                         const float *k, int kh, int kw, float *dst, int threads) {
    const long ps = (long)(W + kw - 1) * C;   /* padded row stride */
    const long n = (long)W * C;
    set_threads(threads);
    #pragma omp parallel for schedule(dynamic, 4)
    for (int y = 0; y < H; ++y) {
        float *out = dst + (long)y * n;
        memset(out, 0, sizeof(float) * n);
        for (int j = 0; j < kh; ++j) {
            const float *row = src + (long)(y + j) * ps;
            const float *kr = k + (long)j * kw;
            for (int i = 0; i < kw; ++i) {
                const float v = kr[i];
                if (v == 0.f) continue;
                const float *s = row + (long)i * C;
                for (long t = 0; t < n; ++t) out[t] += v * s[t];
            }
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
