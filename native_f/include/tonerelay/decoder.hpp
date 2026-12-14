#pragma once
#include "raw.hpp"
#include "embedded.hpp"
#include <filesystem>
namespace tr {
struct DecodeStages { double open{}, unpack{}, copy{}, preview{}; };
SensorFrame decode(const std::filesystem::path&, DecodeStages* = nullptr, EmbeddedPreview* = nullptr);
}
