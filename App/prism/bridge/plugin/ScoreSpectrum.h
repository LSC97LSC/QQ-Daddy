#pragma once
#include <juce_audio_formats/juce_audio_formats.h>
#include <juce_dsp/juce_dsp.h>
#include <juce_graphics/juce_graphics.h>

namespace qqscore {
// File analysis stays off the UI and audio threads. A new viewport supersedes old work.
class ScoreSpectrum final : private juce::Thread {
public:
    ScoreSpectrum() : Thread("QQ score spectrum") {}
    ~ScoreSpectrum() override { signalThreadShouldExit(); notify(); stopThread(-1); }
    void request(const juce::String& path, double start, double duration, int pixels);
    bool takeChange() { return changed.exchange(false); }
    void paint(juce::Graphics&, juce::Rectangle<int>, double start, double duration, int low, int high);
private:
    struct Tile {juce::String path; double start=0, duration=0; int width=0; juce::Image image;};
    juce::CriticalSection lock;
    Tile wanted, ready;
    std::atomic<unsigned> serial{0};
    std::atomic<bool> changed{false};
    void run() override;
    juce::Image render(const Tile&, unsigned);
};
}
