#pragma once
#include <cstddef>
#include <cstdint>
#include <span>
#include <vector>
namespace tr {
struct EmbeddedPreview {
    size_t width{},height{};
    std::vector<uint8_t> rgb;
};
EmbeddedPreview studio_jpeg_preview(std::span<const unsigned char>);
}
