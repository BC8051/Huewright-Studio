#pragma once
#include "raw.hpp"
namespace tr {
// Studio FP32 diagnostics, distinct from SceneFrame::clipping (observed sites).
struct HighlightSummary {
    size_t partial{}, fully_clipped{}, recovered{}, unreliable{};
};
bool studio_highlight_available() noexcept;
void set_studio_filter_threads(int threads);
void studio_highlights(SceneFrame& camera_rgb, const SensorFrame& sensor, float strength,
                       const std::function<bool()>& cancelled = {});
}
