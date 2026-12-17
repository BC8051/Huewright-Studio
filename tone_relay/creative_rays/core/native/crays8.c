/* ToneRelay Creative Rays P7 — image-space light scattering core (C99, CPU oracle).
 *
 * The gather is P6's (GPU Gems 3 ch.13 generalised; see creative_p6/crays/native/crays.c for the
 * derivation), with two changes:
 *
 *  1. Per-pixel decay level: weights are tabulated for up to 32 decay scales and each pixel picks
 *     one (lvl map). The level is indexed by the ray coordinate, so it is constant along a radial or
 *     parallel ray and the multi-pass composition is still one smooth kernel per ray. This gives
 *     every beam its own length. With nlv == 1 and tau_scales[0] == 1 the result equals P6's
 *     cr_scatter bit for bit (same operation order).
 *  2. Row ranges instead of OpenMP: callers split rows across threads (Python releases the GIL in
 *     ctypes calls). The per-pixel arithmetic does not depend on the split, so any thread count gives
 *     identical output, and the same source builds with Apple clang / MSVC / gcc without OpenMP.
 *
 * Built with -O2/-O3, no fast-math, no FMA contraction: a given build replays bit-identically.
 */
#include <math.h>
#include <stdint.h>
#include <string.h>

#if defined(_WIN32)
#define CR_API __declspec(dllexport)
#else
#define CR_API __attribute__((visibility("default")))
#endif

static inline float ign(int x, int y, uint32_t seed)
{
    float ox = (float)(seed & 1023u) * 5.588238f;
    float oy = (float)((seed >> 10) & 1023u) * 5.588238f;
    float v = 0.06711056f * ((float)x + ox) + 0.00583715f * ((float)y + oy);
    v = v - (float)(int)v;            /* v >= 0: truncation == floor (no libm call) */
    v = 52.9829189f * v;
    return v - (float)(int)v;
}

#define CR_MAXN 256
#define CR_MAXLV 32


/* Gather body with a compile-time channel count NC (the default case passes the runtime C). */
#define CR_GATHER(NC)                                                                              \
    for (int y = y0; y < y1; ++y) {                                                                \
        float acc[16];                                                                             \
        for (int x = 0; x < W; ++x) {                                                              \
            int l = lvl ? lvl[(size_t)y * W + x] : 0;                                              \
            if (l >= nlv) l = nlv - 1;                                                             \
            const float *wl = wt[l];                                                               \
            float px = (float)x + .5f, py = (float)y + .5f;                                        \
            float dj = jitter * (ign(x, y, seed) - .5f) * step;                                    \
            float kj = parallel ? 0.f : expf(-dj);                                                 \
            for (int c = 0; c < (NC); ++c) acc[c] = 0.f;                                           \
            for (int i = 0; i < n; ++i) {                                                          \
                float qx, qy;                                                                      \
                if (parallel) {                                                                    \
                    float s_ = sc[i] + dj;                                                         \
                    qx = px + lx * s_;                                                             \
                    qy = py + ly * s_;                                                             \
                } else {                                                                           \
                    float k = kc[i] * kj;                                                          \
                    qx = lx + (px - lx) * k;                                                       \
                    qy = ly + (py - ly) * k;                                                       \
                }                                                                                  \
                float fx = qx - .5f, fy = qy - .5f;                                                \
                if (fx <= -1.f || fy <= -1.f || fx >= (float)W || fy >= (float)H) continue;        \
                int x0 = (int)fx, yy0 = (int)fy;                 /* exact floor, no libm */        \
                x0 -= (float)x0 > fx; yy0 -= (float)yy0 > fy;                                      \
                float ax = fx - (float)x0, ay = fy - (float)yy0;                                   \
                float w00 = (1.f - ax) * (1.f - ay), w10 = ax * (1.f - ay);                        \
                float w01 = (1.f - ax) * ay, w11 = ax * ay;                                        \
                int x1 = x0 + 1, yy1 = yy0 + 1;                                                    \
                int okx0 = x0 >= 0, okx1 = x1 < W, oky0 = yy0 >= 0, oky1 = yy1 < H;               \
                float w = wl[i];                                                                   \
                if (oky0 && okx0) { const float *p = src + ((size_t)yy0 * W + x0) * (NC); float ww = w * w00; for (int c = 0; c < (NC); ++c) acc[c] += ww * p[c]; } \
                if (oky0 && okx1) { const float *p = src + ((size_t)yy0 * W + x1) * (NC); float ww = w * w10; for (int c = 0; c < (NC); ++c) acc[c] += ww * p[c]; } \
                if (oky1 && okx0) { const float *p = src + ((size_t)yy1 * W + x0) * (NC); float ww = w * w01; for (int c = 0; c < (NC); ++c) acc[c] += ww * p[c]; } \
                if (oky1 && okx1) { const float *p = src + ((size_t)yy1 * W + x1) * (NC); float ww = w * w11; for (int c = 0; c < (NC); ++c) acc[c] += ww * p[c]; } \
            }                                                                                      \
            float iv = inv[l];                                                                     \
            for (int c = 0; c < (NC); ++c) dst[((size_t)y * W + x) * (NC) + c] = acc[c] * iv;      \
        }                                                                                          \
    }

CR_API int cr_version(void) { return 8001; }

/* parallel != 0: (lx, ly) is the unit direction towards the light.
 * parallel == 0: (lx, ly) is the virtual source in buffer pixels.
 * lvl may be NULL (all pixels level 0). Rows [y0, y1). */
CR_API void cr_scatter_rows(const float *src, float *dst, int W, int H, int C,
                            float lx, float ly, int parallel, float ext, int n, float tau,
                            uint32_t seed, float jitter, const unsigned char *lvl,
                            const float *tau_scales, int nlv, int y0, int y1)
{
    if (n < 1) n = 1;
    if (n > CR_MAXN) n = CR_MAXN;
    if (C > 16 || C < 1) return;
    if (nlv < 1) nlv = 1;
    if (nlv > CR_MAXLV) nlv = CR_MAXLV;
    if (y0 < 0) y0 = 0;
    if (y1 > H) y1 = H;
    float wt[CR_MAXLV][CR_MAXN];
    float inv[CR_MAXLV], sc[CR_MAXN], kc[CR_MAXN];
    for (int i = 0; i < n; ++i) {
        sc[i] = ext * ((float)i + .5f) / (float)n;
        kc[i] = expf(-sc[i]);
    }
    for (int l = 0; l < nlv; ++l) {
        float t = tau * (tau_scales ? tau_scales[l] : 1.f);
        float it = t > 0.f ? 1.f / t : 0.f;
        float s = 0.f;
        for (int i = 0; i < n; ++i) { wt[l][i] = expf(-sc[i] * it); s += wt[l][i]; }
        inv[l] = s > 0.f ? 1.f / s : 0.f;
    }
    float step = ext / (float)n;
    switch (C) {
    case 1: CR_GATHER(1); break;
    case 2: CR_GATHER(2); break;
    case 3: CR_GATHER(3); break;
    case 4: CR_GATHER(4); break;
    case 6: CR_GATHER(6); break;
    default: CR_GATHER(C); break;
    }
}

/* Ray coordinates for rows [y0, y1): u = angle around the virtual source (radial) or signed
 * transverse distance (parallel); v = distance from the virtual source (radial) or along-ray
 * position (parallel), both in buffer pixels. v may be NULL. */
CR_API void cr_ray_coord_rows(float *u, float *v, int W, int H, float lx, float ly, int parallel,
                              int y0, int y1)
{
    (void)H;
    for (int y = y0; y < y1; ++y)
        for (int x = 0; x < W; ++x) {
            float px = (float)x + .5f, py = (float)y + .5f;
            size_t i = (size_t)y * W + x;
            if (parallel) {
                u[i] = px * (-ly) + py * lx;
                if (v) v[i] = -(px * lx + py * ly);
            } else {
                u[i] = atan2f(py - ly, px - lx);
                if (v) v[i] = hypotf(px - lx, py - ly);
            }
        }
}

/* ------------------------------------------------------------------ composite (stage D)
 * Fused per-pixel composite, the CPU oracle of the GPU kernel. Matches engine.composite's numpy path
 * up to float rounding and OpenCV's fixed-point bilinear weights (tested within tolerance):
 *   base  = decode(img)                               (LUT for u8/u16, float = linear)
 *   guide = srgb(Y(base))
 *   add   = max(guide · A + B, 0) ⊙ gain              (A, B: 6-channel work-res coefficients, bilinear,
 *                                                     border replicate, pixel-centre mapping)
 *   add   = material_protect(base, add, mp)          (color.material_protect)
 *   out   = shoulder(base, add) | screen             (color.shoulder: coherent + per-channel residual)
 *   encode: 0 = float linear, 1 = u16 sRGB, 2 = u8 sRGB (display), 3 = float added light (out - base)
 */
static inline float cr_srgb_exact(float x)
{
    if (x <= 0.f) return 0.f;
    if (x >= 1.f) return 1.f;
    return x <= .0031308f ? x * 12.92f : 1.055f * powf(x, 1.f / 2.4f) - .055f;
}

/* linear → sRGB by a 16385-entry table with linear interpolation (max error ≈ 1e-6 encoded, i.e.
 * below 0.1 of a 16-bit code); filled once by cr_init (called from the binding before any use). */
#define CR_LUTN 16384
static float cr_enc_lut[CR_LUTN + 1];
static int cr_ready = 0;

CR_API void cr_init(void)
{
    if (cr_ready) return;
    for (int i = 0; i <= CR_LUTN; ++i) cr_enc_lut[i] = cr_srgb_exact((float)i / (float)CR_LUTN);
    cr_ready = 1;
}

static inline float cr_srgb(float x)
{
    if (x <= 0.f) return 0.f;
    if (x >= 1.f) return 1.f;
    float f = x * (float)CR_LUTN;
    int i = (int)f;
    float t = f - (float)i;
    return cr_enc_lut[i] + t * (cr_enc_lut[i + 1] - cr_enc_lut[i]);
}

static inline float cr_soft(float a, float budget, float kf)
{
    float knee = kf * budget, roll = budget - knee;
    float over = a - knee;
    if (over <= 0.f) return a;                      /* below the knee: unchanged (expm1(-0) = 0) */
    float q = roll > 1e-8f ? over / roll : 0.f;
    return knee + roll * -expm1f(-q);
}

CR_API void cr_composite_rows(const void *img, int img_type, int W, int H, const float *lut,
                              const float *AB, int fw, int fh, float sx, float sy,
                              const float *gain, float mp, int screen, float strength,
                              int out_type, void *out, int y0, int y1)
{
    const float LR = .2126f, LG = .7152f, LB = .0722f;
    const float headroom = .985f, kf = .55f;
    (void)H;
    for (int y = y0; y < y1; ++y) {
        float fy = ((float)y + .5f) * sy - .5f;
        if (fy < 0.f) fy = 0.f;
        if (fy > (float)(fh - 1)) fy = (float)(fh - 1);
        int iy0 = (int)fy; int iy1 = iy0 + 1 < fh ? iy0 + 1 : fh - 1; float ay = fy - (float)iy0;
        for (int x = 0; x < W; ++x) {
            size_t i3 = ((size_t)y * W + x) * 3;
            float b[3];
            if (img_type == 0) { const unsigned char *p = (const unsigned char *)img + i3; b[0] = lut[p[0]]; b[1] = lut[p[1]]; b[2] = lut[p[2]]; }
            else if (img_type == 1) { const unsigned short *p = (const unsigned short *)img + i3; b[0] = lut[p[0]]; b[1] = lut[p[1]]; b[2] = lut[p[2]]; }
            else { const float *p = (const float *)img + i3; b[0] = p[0]; b[1] = p[1]; b[2] = p[2]; }
            float fx = ((float)x + .5f) * sx - .5f;
            if (fx < 0.f) fx = 0.f;
            if (fx > (float)(fw - 1)) fx = (float)(fw - 1);
            int ix0 = (int)fx; int ix1 = ix0 + 1 < fw ? ix0 + 1 : fw - 1; float ax = fx - (float)ix0;
            const float *q00 = AB + ((size_t)iy0 * fw + ix0) * 6, *q10 = AB + ((size_t)iy0 * fw + ix1) * 6;
            const float *q01 = AB + ((size_t)iy1 * fw + ix0) * 6, *q11 = AB + ((size_t)iy1 * fw + ix1) * 6;
            float w00 = (1.f - ax) * (1.f - ay), w10 = ax * (1.f - ay), w01 = (1.f - ax) * ay, w11 = ax * ay;
            float guide = cr_srgb(b[0] * LR + b[1] * LG + b[2] * LB);
            float a[3];
            for (int c = 0; c < 3; ++c) {
                float A = w00 * q00[c] + w10 * q10[c] + w01 * q01[c] + w11 * q11[c];
                float B = w00 * q00[c + 3] + w10 * q10[c + 3] + w01 * q01[c + 3] + w11 * q11[c + 3];
                float v = guide * A + B;
                a[c] = (v > 0.f ? v : 0.f) * gain[c];
            }
            float Ya = a[0] * LR + a[1] * LG + a[2] * LB;
            if (!(a[0] > 0.f || a[1] > 0.f || a[2] > 0.f)) {      /* no light here: output = base */
                if (out_type == 0) { float *d = (float *)out + i3; d[0] = b[0]; d[1] = b[1]; d[2] = b[2]; }
                else if (out_type == 3) { float *d = (float *)out + i3; d[0] = d[1] = d[2] = 0.f; }
                else if (out_type == 1) { unsigned short *d = (unsigned short *)out + i3; for (int c = 0; c < 3; ++c) d[c] = (unsigned short)(cr_srgb(b[c]) * 65535.f + .5f); }
                else { unsigned char *d = (unsigned char *)out + i3; for (int c = 0; c < 3; ++c) d[c] = (unsigned char)(cr_srgb(b[c]) * 255.f + .5f); }
                continue;
            }
            if (mp > 0.f && Ya > 0.f) {
                float e0 = cr_srgb(b[0]), e1 = cr_srgb(b[1]), e2 = cr_srgb(b[2]);
                float mx = e0 > e1 ? (e0 > e2 ? e0 : e2) : (e1 > e2 ? e1 : e2);
                float mn = e0 < e1 ? (e0 < e2 ? e0 : e2) : (e1 < e2 ? e1 : e2);
                float chroma = (mx - mn) / (mx > 1e-4f ? mx : 1e-4f);
                float vis = (mx - .12f) / .2f; vis = vis < 0.f ? 0.f : (vis > 1.f ? 1.f : vis);
                float t = (chroma - .35f) / .3f; t = t < 0.f ? 0.f : (t > 1.f ? 1.f : t);
                float m = mp * t * t * (3.f - 2.f * t) * vis;
                if (m > 0.f) {
                    float Yd = Ya > 1e-8f ? Ya : 1e-8f;
                    float cc[3] = {a[0] / Yd, a[1] / Yd, a[2] / Yd};
                    float bc[3] = {b[0] * cc[0], b[1] * cc[1], b[2] * cc[2]};
                    float Yi = bc[0] * LR + bc[1] * LG + bc[2] * LB;
                    float g = Yi > 1e-8f ? Ya / Yi : 0.f;
                    if (g > 2.5f) g = 2.5f;
                    float rest = Ya - Yi * g; if (rest < 0.f) rest = 0.f;
                    for (int c = 0; c < 3; ++c) a[c] = a[c] + m * (bc[c] * g + cc[c] * rest - a[c]);
                }
            }
            float o[3];
            if (screen) {
                for (int c = 0; c < 3; ++c) {
                    float bb = b[c] < 0.f ? 0.f : (b[c] > 1.f ? 1.f : b[c]);
                    float aa = a[c] < 0.f ? 0.f : (a[c] > 1.f ? 1.f : a[c]);
                    o[c] = 1.f - (1.f - bb) * (1.f - aa);
                }
            } else if (strength <= 0.f) {
                for (int c = 0; c < 3; ++c) o[c] = b[c] + a[c];
            } else {
                float peak = b[0] > b[1] ? (b[0] > b[2] ? b[0] : b[2]) : (b[1] > b[2] ? b[1] : b[2]);
                float budget = headroom - peak; if (budget < 0.f) budget = 0.f;
                float am = a[0] > a[1] ? (a[0] > a[2] ? a[0] : a[2]) : (a[1] > a[2] ? a[1] : a[2]);
                if (am < 0.f) am = 0.f;
                float lim = cr_soft(am, budget, kf);
                float scale = am > 1e-9f ? lim / am : 1.f;
                scale = 1.f - strength * (1.f - scale);
                for (int c = 0; c < 3; ++c) {
                    float o1 = b[c] + a[c] * scale;
                    float res = a[c] - (o1 - b[c]); if (res < 0.f) res = 0.f;
                    res *= strength;
                    float bud = headroom - o1; if (bud < 0.f) bud = 0.f;
                    o[c] = o1 + cr_soft(res, bud, kf);
                }
            }
            if (out_type == 0) { float *d = (float *)out + i3; d[0] = o[0]; d[1] = o[1]; d[2] = o[2]; }
            else if (out_type == 3) { float *d = (float *)out + i3; d[0] = o[0] - b[0]; d[1] = o[1] - b[1]; d[2] = o[2] - b[2]; }
            else if (out_type == 1) { unsigned short *d = (unsigned short *)out + i3; for (int c = 0; c < 3; ++c) d[c] = (unsigned short)(cr_srgb(o[c]) * 65535.f + .5f); }
            else { unsigned char *d = (unsigned char *)out + i3; for (int c = 0; c < 3; ++c) d[c] = (unsigned char)(cr_srgb(o[c]) * 255.f + .5f); }
        }
    }
}

/* ------------------------------------------------------------------ P8 composite
 * Coefficient map K (fh, fw, 14), guided-filter coefficients pre-multiplied (and per-light colour and
 * gain already summed over all lights) at work resolution:
 *   0-2 A_air, 3-5 B_air    air light (in-scattered beams + haze):  air = max(g·A + B, 0)
 *   6-8 A_s,   9-11 B_s     surface illumination per channel:       S   = max(g·A_s + B_s, 0)
 *   12  T                   view transmittance of the scene through the haze (≤ 1)
 *   13  F                   share of air in front of a near surface (depth-aware), used with the matte
 * Optional matte (mh, mw) at its own resolution (subject alpha): air ⊙= 1 − α·(1 − F) at full-resolution
 * matte edges, so the work-resolution field cannot leak light behind the subject.
 *   lit = base·T;  add = base ⊙ S + air  (surface light keeps material chroma; air is additive)
 *   P7 material protection on the air part; out = shoulder(lit, add) | screen.  `opacity` scales add.
 */
CR_API void cr_composite8_rows(const void *img, int img_type, int W, int H, const float *lut,
                               const float *K, int fw, int fh, const float *matte, int mw, int mh,
                               float opacity, float mp, int screen, float strength, int out_type, void *out,
                               int y0, int y1)
{
    const float LR = .2126f, LG = .7152f, LB = .0722f;
    const float headroom = .985f, kf = .55f;
    for (int y = y0; y < y1; ++y) {
        float fy = ((float)y + .5f) * ((float)fh / (float)H) - .5f;
        if (fy < 0.f) fy = 0.f;
        if (fy > (float)(fh - 1)) fy = (float)(fh - 1);
        int iy0 = (int)fy; int iy1 = iy0 + 1 < fh ? iy0 + 1 : fh - 1; float ay = fy - (float)iy0;
        float my = 0.f; int my0 = 0, my1 = 0;
        if (matte) {
            my = ((float)y + .5f) * ((float)mh / (float)H) - .5f;
            if (my < 0.f) my = 0.f;
            if (my > (float)(mh - 1)) my = (float)(mh - 1);
            my0 = (int)my; my1 = my0 + 1 < mh ? my0 + 1 : mh - 1; my -= (float)my0;
        }
        for (int x = 0; x < W; ++x) {
            size_t i3 = ((size_t)y * W + x) * 3;
            float b[3];
            if (img_type == 0) { const unsigned char *p = (const unsigned char *)img + i3; b[0] = lut[p[0]]; b[1] = lut[p[1]]; b[2] = lut[p[2]]; }
            else if (img_type == 1) { const unsigned short *p = (const unsigned short *)img + i3; b[0] = lut[p[0]]; b[1] = lut[p[1]]; b[2] = lut[p[2]]; }
            else { const float *p = (const float *)img + i3; b[0] = p[0]; b[1] = p[1]; b[2] = p[2]; }
            float fx = ((float)x + .5f) * ((float)fw / (float)W) - .5f;
            if (fx < 0.f) fx = 0.f;
            if (fx > (float)(fw - 1)) fx = (float)(fw - 1);
            int ix0 = (int)fx; int ix1 = ix0 + 1 < fw ? ix0 + 1 : fw - 1; float ax = fx - (float)ix0;
            const float *q00 = K + ((size_t)iy0 * fw + ix0) * 14, *q10 = K + ((size_t)iy0 * fw + ix1) * 14;
            const float *q01 = K + ((size_t)iy1 * fw + ix0) * 14, *q11 = K + ((size_t)iy1 * fw + ix1) * 14;
            float w00 = (1.f - ax) * (1.f - ay), w10 = ax * (1.f - ay), w01 = (1.f - ax) * ay, w11 = ax * ay;
            float k[14];
            for (int c = 0; c < 14; ++c) k[c] = w00 * q00[c] + w10 * q10[c] + w01 * q01[c] + w11 * q11[c];
            float guide = cr_srgb(b[0] * LR + b[1] * LG + b[2] * LB);
            float air[3], S[3];
            for (int c = 0; c < 3; ++c) {
                float v = guide * k[c] + k[c + 3]; air[c] = (v > 0.f ? v : 0.f) * opacity;
                float s = guide * k[c + 6] + k[c + 9]; S[c] = (s > 0.f ? s : 0.f) * opacity;
            }
            float T = k[12]; T = T < 0.f ? 0.f : (T > 1.f ? 1.f : T);
            T = 1.f - opacity * (1.f - T);
            float F = k[13]; F = F < 0.f ? 0.f : (F > 1.f ? 1.f : F);
            if (matte) {
                float mx = ((float)x + .5f) * ((float)mw / (float)W) - .5f;
                if (mx < 0.f) mx = 0.f;
                if (mx > (float)(mw - 1)) mx = (float)(mw - 1);
                int mx0 = (int)mx; int mx1 = mx0 + 1 < mw ? mx0 + 1 : mw - 1; float axm = mx - (float)mx0;
                float al = (1.f - axm) * (1.f - my) * matte[(size_t)my0 * mw + mx0] + axm * (1.f - my) * matte[(size_t)my0 * mw + mx1]
                         + (1.f - axm) * my * matte[(size_t)my1 * mw + mx0] + axm * my * matte[(size_t)my1 * mw + mx1];
                float keep = 1.f - al * (1.f - F);
                for (int c = 0; c < 3; ++c) air[c] *= keep;
            }
            float lit[3], a[3];
            for (int c = 0; c < 3; ++c) { lit[c] = b[c] * T; a[c] = b[c] * S[c] + air[c]; }
            float Ya = air[0] * LR + air[1] * LG + air[2] * LB;
            if (mp > 0.f && Ya > 0.f) {
                float e0 = cr_srgb(lit[0]), e1 = cr_srgb(lit[1]), e2 = cr_srgb(lit[2]);
                float mxe = e0 > e1 ? (e0 > e2 ? e0 : e2) : (e1 > e2 ? e1 : e2);
                float mne = e0 < e1 ? (e0 < e2 ? e0 : e2) : (e1 < e2 ? e1 : e2);
                float chroma = (mxe - mne) / (mxe > 1e-4f ? mxe : 1e-4f);
                float vis = (mxe - .12f) / .2f; vis = vis < 0.f ? 0.f : (vis > 1.f ? 1.f : vis);
                float t = (chroma - .35f) / .3f; t = t < 0.f ? 0.f : (t > 1.f ? 1.f : t);
                float m = mp * t * t * (3.f - 2.f * t) * vis;
                if (m > 0.f) {
                    float cc[3] = {air[0] / Ya, air[1] / Ya, air[2] / Ya};
                    float bc[3] = {lit[0] * cc[0], lit[1] * cc[1], lit[2] * cc[2]};
                    float Yi = bc[0] * LR + bc[1] * LG + bc[2] * LB;
                    float g = Yi > 1e-8f ? Ya / Yi : 0.f;
                    if (g > 2.5f) g = 2.5f;
                    float rest = Ya - Yi * g; if (rest < 0.f) rest = 0.f;
                    for (int c = 0; c < 3; ++c) a[c] += m * (bc[c] * g + cc[c] * rest - air[c]);
                }
            }
            float o[3];
            if (screen) {
                for (int c = 0; c < 3; ++c) {
                    float bb = lit[c] < 0.f ? 0.f : (lit[c] > 1.f ? 1.f : lit[c]);
                    float aa = a[c] < 0.f ? 0.f : (a[c] > 1.f ? 1.f : a[c]);
                    o[c] = 1.f - (1.f - bb) * (1.f - aa);
                }
            } else if (strength <= 0.f) {
                for (int c = 0; c < 3; ++c) o[c] = lit[c] + a[c];
            } else {
                float peak = lit[0] > lit[1] ? (lit[0] > lit[2] ? lit[0] : lit[2]) : (lit[1] > lit[2] ? lit[1] : lit[2]);
                float budget = headroom - peak; if (budget < 0.f) budget = 0.f;
                float am = a[0] > a[1] ? (a[0] > a[2] ? a[0] : a[2]) : (a[1] > a[2] ? a[1] : a[2]);
                if (am < 0.f) am = 0.f;
                float lim = cr_soft(am, budget, kf);
                float scale = am > 1e-9f ? lim / am : 1.f;
                scale = 1.f - strength * (1.f - scale);
                for (int c = 0; c < 3; ++c) {
                    float o1 = lit[c] + a[c] * scale;
                    float res = a[c] - (o1 - lit[c]); if (res < 0.f) res = 0.f;
                    res *= strength;
                    float bud = headroom - o1; if (bud < 0.f) bud = 0.f;
                    o[c] = o1 + cr_soft(res, bud, kf);
                }
            }
            if (out_type == 0) { float *d = (float *)out + i3; d[0] = o[0]; d[1] = o[1]; d[2] = o[2]; }
            else if (out_type == 3) { float *d = (float *)out + i3; d[0] = o[0] - b[0]; d[1] = o[1] - b[1]; d[2] = o[2] - b[2]; }
            else if (out_type == 1) { unsigned short *d = (unsigned short *)out + i3; for (int c = 0; c < 3; ++c) d[c] = (unsigned short)(cr_srgb(o[c]) * 65535.f + .5f); }
            else { unsigned char *d = (unsigned char *)out + i3; for (int c = 0; c < 3; ++c) d[c] = (unsigned char)(cr_srgb(o[c]) * 255.f + .5f); }
        }
    }
}
