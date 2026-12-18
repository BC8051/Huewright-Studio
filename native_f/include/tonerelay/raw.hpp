#pragma once
#include <array>
#include <cstdint>
#include <functional>
#include <span>
#include <string>
#include <vector>
namespace tr {
enum class Cfa { bayer, xtrans };
struct Layout {
    Cfa type;
    // Channel indexes R,G,B,G2; pattern origin is the first active DN.
    std::array<uint8_t,36> phase{};
    unsigned period() const;
    unsigned at(size_t x,size_t y) const;
    void validate() const;
};
struct SensorFrame {
    size_t width{}, height{}, stride{}, raw_width{}, raw_height{}, left{}, top{};
    Layout layout{};
    std::vector<uint16_t> dn;
    std::array<float,4> black{}, white{}, wb{};
    std::array<std::array<double,3>,3> xyz_to_camera{};
    std::string make, model, container, decoder, unpacker;
    unsigned bit_depth{};
    double iso{}, shutter{}, aperture{};
    int flip{};
    void validate() const;
};
enum class HighlightMode { checkpoint_b, studio };
enum class EncodingDomain { scene_linear };
struct SceneFrame {
    size_t width{}, height{};
    EncodingDomain domain = EncodingDomain::scene_linear;
    std::string color_space = "linear sRGB";
    std::string white_point = "D65";
    std::vector<float> rgb;
    std::vector<uint8_t> clipping;          // observed sensor sites, RGB bitmask
    std::vector<uint8_t> inferred_clipping; // Studio observed/inferred RGB bitmask
    std::vector<uint8_t> highlight_flags;   // partial=1, full=2, recovered=4, unreliable=8
};
struct StageTrace {
    // Bounds in final oriented coordinates; opt-in bounded QA only.
    unsigned x{},y{},width{},height{};
    std::vector<float> normalized_wb,demosaiced,post_highlight;
};
using Matrix = std::array<std::array<double,3>,3>;
struct Stages {
    // normalize and interpolate sum elapsed times across workers, not stage wall time.
    double normalize{}, interpolate{}, highlight{}, color{}, strip_wall{};
    unsigned workers_used{1};
    size_t strip_scratch_estimated_bytes{}, consumed_dn_bytes{};
};
struct CpuOptions {
    unsigned workers{1};
    unsigned strip_rows{128};
    bool reference_horizontal{false};
};
Matrix working_matrix(Matrix xyz_to_camera);
SceneFrame develop(const SensorFrame&, bool edge=true, Stages* = nullptr,
                   const std::function<bool()>& cancelled={}, float recovery=.8f,
                   HighlightMode highlight_mode=HighlightMode::checkpoint_b,
                   StageTrace* trace=nullptr, CpuOptions cpu={});
// Explicitly consume only the owned DN allocation after all strip workers join.
// Other sensor metadata remains available. A borrowed source is never cleared.
SceneFrame develop_owned(SensorFrame&&, bool edge=true, Stages* = nullptr,
                         const std::function<bool()>& cancelled={}, float recovery=.8f,
                         HighlightMode highlight_mode=HighlightMode::checkpoint_b,
                         StageTrace* trace=nullptr, CpuOptions cpu={});
}
