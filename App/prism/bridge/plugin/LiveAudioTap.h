#pragma once
#include <juce_audio_basics/juce_audio_basics.h>
#include <memory>

namespace qqprism_bridge {
struct TapState;
class TapService;

// Regular channel insert. Registration is on the message thread; only a requested
// window crosses the audio thread. The audio buffer itself is never modified.
class LiveAudioTap {
public:
    LiveAudioTap();
    ~LiveAudioTap();
    void enable(const juce::String& track);
    void rename(const juce::String& track);
    void disable();
    void prepare(double sampleRate, int channels);
    void push(const juce::AudioBuffer<float>&, double sampleRate) noexcept;
    juce::String instanceId() const;
    bool listening() const noexcept;
private:
    std::shared_ptr<TapState> state;
    std::shared_ptr<TapService> service;
};
}

