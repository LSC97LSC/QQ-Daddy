#pragma once
#include <array>
#include <cstdint>

// One private, volatile IPC mapping. The worker writes its host's original
// Prism audio output into it. No PCM data is part of this header or the bundle.
namespace prismguide {
constexpr std::uint32_t format = 1;
constexpr int sampleRate = 44100;
constexpr std::array<int, 4> roots{42, 54, 66, 78};
constexpr int maxFrames = 9 * sampleRate;
constexpr int intervalFrames = 10 * sampleRate;
constexpr int firstFrame = sampleRate / 2;
constexpr int durationFrames = intervalFrames * static_cast<int>(roots.size());
constexpr char signature[] = "QQPG001";
enum class State : std::uint32_t { requested, complete, failed };

struct Exchange {
    char magic[sizeof(signature)];
    std::uint32_t version;
    State state;
    char error[256];
    std::uint32_t frames[roots.size()];
    float mono[roots.size()][maxFrames];
};
}
