#include "tonerelay/compat_display.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>
#include <type_traits>

namespace tr {
namespace {
// Studio 0993c18: raw_develop._analysis_image and raw_engine.display_rgb,
// not the Legacy ProPhoto transform. Keep luma and the pixel path in FP32.
constexpr size_t analysis_side = 416;
constexpr std::array<double, 15> probabilities{
    .005, .02, .05, .10, .18, .28, .39, .50, .61, .72, .82, .90, .96, .985, .997
};
using RGB = std::array<float, 3>;

float luma(const float* p) {
    return std::fma(p[2], .0721750f, std::fma(p[1], .7151522f, p[0] * .2126729f));
}

float decode(float s) {
    return s <= .04045f ? s / 12.92f : std::pow((s + .055f) / 1.055f, 2.4f);
}

float encode(float s) {
    return s <= .0031308f ? 12.92f * s : 1.055f * std::pow(s, 1.f / 2.4f) - .055f;
}

void check_size(size_t w, size_t h, size_t samples) {
    if (!w || !h || w > 20000 || h > 20000 || h > 120000000 / w || samples != w*h*3)
        throw std::invalid_argument("invalid packed RGB dimensions or backing buffer");
}

// An output cell covers a contiguous interval of source cells. Weights are
// normalized overlaps; tiny floating boundary slivers are excluded as in AREA.
struct Tap { size_t offset; float weight; };
using Weights = std::vector<std::vector<Tap>>;
Weights area_weights(size_t n, size_t dest, size_t stride) {
    Weights rows(dest);
    const double scale = 1. / (double(dest) / n);
    for (size_t i=0; i<dest; ++i) {
        double begin = i*scale, end = std::min(begin+scale, double(n));
        double width = std::min(scale, n-begin);
        for (size_t p=size_t(begin); p<end; ++p) {
            double overlap = std::min(end, double(p+1)) - std::max(begin, double(p));
            if (overlap > .001) rows[i].push_back({p*stride, float(overlap / width)});
        }
    }
    return rows;
}

size_t rounded_size(double value) {
    return std::max<size_t>(1, size_t(std::nearbyint(value)));
}

template<class T>
std::vector<float> analysis(std::span<const T> pixels, size_t w, size_t h, double aspect=0) {
    // Portrait uses swapped axes, not a rotation. Keep the original allocation.
    size_t dx = 3, dy = 3*w;
    if (h > w) {
        std::swap(w,h);
        std::swap(dx,dy);
    }
    auto src = pixels.data();
    if (aspect > 0) {
        if (double(w)/h > aspect) {
            size_t inner = rounded_size(h*aspect);
            src += ((w-inner)/2)*dx;
            w = inner;
        } else {
            size_t inner = rounded_size(w/aspect);
            src += ((h-inner)/2)*dy;
            h = inner;
        }
    }
    const size_t x0 = size_t(w*.02), y0 = size_t(h*.02);
    src += x0*dx + y0*dy;
    w -= 2*x0;
    h -= 2*y0;
    const double scale = std::min(1., double(analysis_side)/w);
    const size_t ow = rounded_size(w*scale), oh = rounded_size(h*scale);
    const auto xt = area_weights(w,ow,dx), yt = area_weights(h,oh,dy);
    const bool integer = w%ow == 0 && h%oh == 0;
    const float inverse_area = 1.f / float((w/ow)*(h/oh));
    const bool half = w == 2*ow && h == 2*oh;
    std::vector<float> samples(ow*oh);
    std::vector<RGB> row(ow);
    for (size_t y=0; y<oh; ++y) {
        std::fill(row.begin(),row.end(),RGB{});
        for (const auto& v : yt[y]) {
            auto line = src + v.offset;
            for (size_t x=0; x<ow; ++x) {
                // Exact integer ratios use box sums before a single division.
                if (integer) {
                    for (const auto& u : xt[x])
                        for (size_t c=0; c<3; ++c) row[x][c] += line[u.offset+c];
                } else {
                    RGB sum{};
                    for (const auto& u : xt[x])
                        for (size_t c=0; c<3; ++c) sum[c] += line[u.offset+c] * u.weight;
                    for (size_t c=0; c<3; ++c) row[x][c] += sum[c]*v.weight;
                }
            }
        }
        for (size_t x=0; x<ow; ++x) {
            for (float& value : row[x]) {
                if (integer) value *= inverse_area;
                if constexpr (std::is_same_v<T,uint8_t>) {
                    // Resize into uint8 *before* inverse transfer, including
                    // AREA's half-up rule in the exact 2x2 integer case.
                    value = decode((half ? std::floor(value+.5f) : std::nearbyint(value)) / 255.f);
                }
            }
            float light = luma(row[x].data());
            if (!std::isfinite(light)) throw std::invalid_argument("non-finite tone analysis");
            samples[y*ow+x] = std::max(light,0.f);
        }
    }
    std::sort(samples.begin(),samples.end());
    return samples;
}

// NumPy 2: scalar q follows FP32 input precision; the list of q's is FP64.
// The adjacent-sample difference is formed in the source dtype in both cases.
template<class F>
F quantile(const std::vector<float>& data, F q) {
    F z = q * F(data.size()-1);
    size_t i = size_t(z);
    F t = z - F(i);
    float a = data[i], b = data[std::min(i+1,data.size()-1)], delta = b-a;
    return t >= F(.5) ? b-delta*(F(1)-t) : a+delta*t;
}

float interpolate(const ToneState& state, float light) {
    if (state.x.empty()) return light * float(state.gain);
    auto right = std::upper_bound(state.x.begin(),state.x.end(),double(light));
    if (right == state.x.end()) return float(state.y.back());
    size_t i = size_t(right-state.x.begin())-1;
    double slope = (state.y[i+1]-state.y[i])/(state.x[i+1]-state.x[i]);
    return float(state.y[i] + (double(light)-state.x[i])*slope);
}
}

ToneState prepare_tone(const SceneFrame& scene, std::span<const uint8_t> reference,
                       size_t ref_width, size_t ref_height, std::optional<double> baseline_ev,
                       float shadows) {
    check_size(scene.width,scene.height,scene.rgb.size());
    if (scene.domain != EncodingDomain::scene_linear || scene.color_space != "linear sRGB" ||
        scene.white_point != "D65")
        throw std::invalid_argument("Studio display expects scene-linear sRGB D65");
    if (!std::isfinite(shadows) || (baseline_ev && !std::isfinite(*baseline_ev)))
        throw std::invalid_argument("non-finite tone controls");
    if (!reference.empty() || ref_width || ref_height) check_size(ref_width,ref_height,reference.size());
    const double aspect = reference.empty() ? 0. :
        double(std::max(ref_width,ref_height)) / std::min(ref_width,ref_height);
    auto sample = analysis<float>(scene.rgb,scene.width,scene.height,aspect);
    double p98 = quantile(sample,.98f);
    ToneState state;
    state.shadows = shadows;
    state.gain = baseline_ev ? std::exp2(std::clamp(*baseline_ev,-2.,3.))
                             : std::clamp(.76/std::max(.045,p98),.42,5.2);
    if (reference.empty()) return state;

    auto target = analysis(reference,ref_width,ref_height);
    if (target.back()-target.front() < .025f) return state;
    std::vector<double> x, y;
    for (double q : probabilities) {
        double v = quantile(sample,q);
        if (x.empty() || x.back() != v) {
            x.push_back(v);
            y.push_back(quantile(target,q));
        }
    }
    if (x.size()<5 || x.back()-x.front() <= .001) return state;
    size_t first = size_t(std::upper_bound(x.begin(),x.end(),1.e-6)-x.begin());
    if (x.size()-first < 3) return state;
    state.x.push_back(0.);
    state.y.push_back(0.);
    double running = 0;
    for (size_t i=first; i<x.size(); ++i) {
        // np.clip returns the upper bound if the lower bound exceeds it.
        double limited = std::min(std::max(y[i],x[i]*.08),std::min(.968,x[i]*32));
        running = std::max(running,limited);
        state.x.push_back(x[i]);
        state.y.push_back(.98*running + .02*std::clamp(x[i]*state.gain,0.,1.));
    }
    state.x.push_back(x.back() + std::max(.18,.5*x.back()));
    state.y.push_back(.999);
    return state;
}

void display_row(const ToneState& tone, std::span<const float> linear_rgb,
                 std::span<uint16_t> rgb16, std::span<float> display_linear, std::span<float> encoded) {
    const auto n = linear_rgb.size();
    if (!n || n%3 || n != rgb16.size() || (!display_linear.empty() && display_linear.size()!=n) ||
        (!encoded.empty() && encoded.size()!=n))
        throw std::invalid_argument("mismatched display row buffers");
    if (tone.x.size()!=tone.y.size() || (!tone.x.empty() && tone.x.front()!=0.) ||
        !std::isfinite(tone.gain) || !std::isfinite(tone.shadows))
        throw std::invalid_argument("invalid tone state");
    for (size_t i=0; i<tone.x.size(); ++i)
        if (!std::isfinite(tone.x[i]) || !std::isfinite(tone.y[i]) ||
            (i && tone.x[i] <= tone.x[i-1]))
            throw std::invalid_argument("invalid tone knots");
    for (size_t i=0; i<n; i+=3) {
        float light = std::max(luma(linear_rgb.data()+i),0.f);
        float target = interpolate(tone,light);
        if (tone.shadows != 0)
            target += float(tone.shadows*.085) * std::sqrt(std::clamp(target,0.f,.26f))
                      * std::clamp(1.f-target/.32f,0.f,1.f);
        if (tone.x.empty() && target>.64f) target = .64f + .36f * -std::expm1(-(target-.64f)/.36f);
        float scale = target/std::max(light,1.e-7f);
        RGB chroma;
        for (size_t c=0; c<3; ++c) chroma[c] = linear_rgb[i+c]*scale-target;
        auto [lo,hi] = std::minmax_element(chroma.begin(),chroma.end());
        float mix = std::min({1.f,target/std::max(-*lo,1.e-6f),(1.f-target)/std::max(*hi,1.e-6f)});
        for (size_t c=0; c<3; ++c) {
            float value = std::clamp(target + chroma[c]*mix,0.f,1.f);
            if (!std::isfinite(value)) throw std::invalid_argument("non-finite display pixel");
            float srgb = encode(value);
            if (!display_linear.empty()) display_linear[i+c] = value;
            if (!encoded.empty()) encoded[i+c] = srgb;
            rgb16[i+c] = uint16_t(std::nearbyint(srgb*65535.f));
        }
    }
}
}
