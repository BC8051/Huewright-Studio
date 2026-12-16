/* F6 Renderer Arena CPU kernels. Research only.
 *
 * bokehme_scatter: line-by-line CPU port of BokehMe's classical renderer
 *   (classical_renderer/scatter.py, Apache-2.0, JuewenPeng/BokehMe @8b3ed55).
 *   Same soft disk weight (0.5+0.5 tanh(4(r-d)))/(r^2+0.2), same support,
 *   same defocus dilation (int truncation, max). Sequential loops replace
 *   CUDA atomics; summation order differs, so float results differ in ulps.
 *
 * layered_scatter: independent implementation of the Dr.Bokeh rendering
 *   equations from the paper (arXiv 2308.08843, Sec. 3): per-layer normalized
 *   scatter with a soft in-layer occlusion term O(y,x) and alpha-weighted
 *   energy, plus the layer's defocused coverage V. No code from the
 *   unlicensed DrBokeh-Src repository was read or used.
 */
#include <math.h>
#include <string.h>

void bokehme_scatter(int h, int w, const float *image /* h*w*3 */, const float *defocus /* h*w px, signed */,
                     float *bokeh_cum /* h*w*3 */, float *weight_cum /* h*w */, int *dilate /* h*w, init trunc(defocus) */)
{
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float d = defocus[y * w + x];
            float r = fabsf(d);
            int R = (int)r + 1;
            const float *px = image + 3 * (y * w + x);
            for (int dy = -R; dy <= R; ++dy) {
                int ny = y + dy;
                if (ny < 0 || ny >= h) continue;
                for (int dx = -R; dx <= R; ++dx) {
                    int nx = x + dx;
                    if (nx < 0 || nx >= w) continue;
                    float dist = sqrtf((float)(dy * dy + dx * dx));
                    float wt = (0.5f + 0.5f * tanhf(4.f * (r - dist))) / (r * r + 0.2f);
                    int o = ny * w + nx;
                    if (r >= dist && (int)d > dilate[o]) dilate[o] = (int)d;
                    weight_cum[o] += wt;
                    bokeh_cum[3 * o] += wt * px[0];
                    bokeh_cum[3 * o + 1] += wt * px[1];
                    bokeh_cum[3 * o + 2] += wt * px[2];
                }
            }
        }
    }
}

/* One layer of the Dr.Bokeh-style renderer.
 * rgb: layer colour (straight), alpha: coverage, disp: relative disparity
 * d = disparity - focus (unitless), K: px of CoC radius per unit d.
 * Outputs (accumulated, caller divides): num (h*w*3), den (h*w),
 * vis_num/vis_den: defocused coverage V = sum a s/(r^2+.2) / sum s/(r^2+.2).
 * occlusion: 1 enables the soft in-layer occlusion term O(y, x). */
void layered_scatter(int h, int w, const float *rgb, const float *alpha, const float *disp, float K, int occlusion,
                     float *num, float *den, float *vis_num, float *vis_den)
{
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            int i = y * w + x;
            float dy_ = disp[i];
            float r = fabsf(K * dy_);
            int R = (int)r + 1;
            float a = alpha[i];
            const float *c = rgb + 3 * i;
            for (int oy = -R; oy <= R; ++oy) {
                int ny = y + oy;
                if (ny < 0 || ny >= h) continue;
                for (int ox = -R; ox <= R; ++ox) {
                    int nx = x + ox;
                    if (nx < 0 || nx >= w) continue;
                    float dist = sqrtf((float)(oy * oy + ox * ox));
                    float s = (0.5f + 0.5f * tanhf(4.f * (r - dist))) / (r * r + 0.2f);
                    if (s < 1e-9f) continue;
                    int o = ny * w + nx;
                    vis_den[o] += s;
                    vis_num[o] += s * a;
                    float occ = 1.f;
                    if (occlusion) {
                        /* y behind an in-focus x is blocked; a defocused x
                         * (large |d_x|) blocks nothing. Paper Eq. 7 intent. */
                        float dx_ = disp[o];
                        occ = 1.f - expf(-3.f * dx_ * dx_) * (0.5f - 0.5f * tanhf(10.f * (dy_ - dx_ + 0.1f)));
                    }
                    float wt = s * a * occ;
                    den[o] += wt;
                    num[3 * o] += wt * c[0];
                    num[3 * o + 1] += wt * c[1];
                    num[3 * o + 2] += wt * c[2];
                }
            }
        }
    }
}
