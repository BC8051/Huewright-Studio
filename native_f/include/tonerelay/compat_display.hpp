#pragma once
#include "tonerelay/raw.hpp"
#include <optional>

namespace tr {
// Checkpoint C, Studio FP32 only. Empty knots select the gain + shoulder path.
// A prepared state owns no frame or preview memory and can be shared read-only.
struct ToneState {
    double gain = 1.;
    float shadows = 0;
    std::vector<double> x, y;
};

// reference: optional packed 8-bit sRGB preview, after embedded ICC conversion.
// Input remains scene-linear sRGB D65; the reference supplies tone statistics only.
ToneState prepare_tone(const SceneFrame& scene,
                       std::span<const uint8_t> reference = {},
                       size_t ref_width = 0, size_t ref_height = 0,
                       std::optional<double> baseline_ev = std::nullopt, float shadows = 0);

// All buffers must be separate packed RGB rows of 3*width samples; omit optional
// diagnostic rows to quantize directly into a caller-owned reusable TIFF row.
void display_row(const ToneState& tone, std::span<const float> linear_rgb,
                 std::span<uint16_t> rgb16, std::span<float> display_linear = {},
                 std::span<float> encoded = {});
}
