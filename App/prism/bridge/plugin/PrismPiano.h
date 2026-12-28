#pragma once
#include <juce_audio_basics/juce_audio_basics.h>

namespace qqscore {
class GuidePiano final {
public:
    static constexpr double releaseDuration(double) noexcept { return 0.095; }

    // Additive piano. A note can be entered at any sample after a seek or loop.
    void addNote(juce::AudioBuffer<float>& output, int destination, int count, double rate,
                 double sourceTime, double start, double end, int pitch, float velocity,
                 float gain, double sourcePerProjectSecond = 1.) const noexcept;
};
}
