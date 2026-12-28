#pragma once
#include "EditNoteVoice.h"
#include <juce_audio_devices/juce_audio_devices.h>

namespace qqscore {
// Used only if the host has no active editor audio callback (for example, a suspended engine).
class LocalEditPreview final : private juce::AudioSource, private juce::Timer {
public:
    juce::String play(int pitch, float velocity, float gain) {
        if (!devices.getCurrentAudioDevice()) {
            const auto error = devices.initialiseWithDefaultDevices(0, 2);
            if (error.isNotEmpty()) return error;
            player.setSource(this);
            devices.addAudioCallback(&player);
        }
        voice.trigger(pitch, velocity, gain);
        startTimer(2000);
        return {};
    }
    ~LocalEditPreview() override { stopTimer(); close(); }
private:
    void close() {
        devices.removeAudioCallback(&player);
        player.setSource(nullptr);
        devices.closeAudioDevice();
    }
    void timerCallback() override { stopTimer(); close(); }
    void prepareToPlay(int,double newRate) override { rate = newRate; }
    void releaseResources() override {}
    void getNextAudioBlock(const juce::AudioSourceChannelInfo& block) override {
        block.clearActiveBufferRegion();
        voice.render(*block.buffer, block.startSample, block.numSamples, rate);
    }
    EditNoteVoice voice;
    juce::AudioDeviceManager devices;
    juce::AudioSourcePlayer player;
    double rate = 0;
};
}
