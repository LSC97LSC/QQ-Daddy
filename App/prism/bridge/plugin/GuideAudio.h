#pragma once
#include "MonitorNotes.h"
#include "EditNoteVoice.h"
#include <juce_audio_utils/juce_audio_utils.h>

namespace qqscore {
class GuideAudio final : public juce::AudioSource {
public:
    explicit GuideAudio(juce::AudioTransportSource& t): transport(t) {}
    EditNoteVoice edits;
    void setNotes(const juce::var& score) {
        std::atomic_store(&notes,std::make_shared<const MonitorNotes>(score));
    }
    juce::Result setLevels(float audio, float guide) {
        originalGain.store(audio);pianoGain.store(guide);return juce::Result::ok();
    }
    void prepareToPlay(int size,double rate)override{sampleRate=rate;transport.prepareToPlay(size,rate);}
    void releaseResources()override{transport.releaseResources();}
    void getNextAudioBlock(const juce::AudioSourceChannelInfo& info)override{
        const bool playing=transport.isPlaying();
        const double start=transport.getCurrentPosition();
        transport.getNextAudioBlock(info);
        const auto gain=originalGain.load();
        if(gain!=1.f)info.buffer->applyGain(info.startSample,info.numSamples,gain);
        edits.render(*info.buffer, info.startSample, info.numSamples, sampleRate);
        const auto level=pianoGain.load();
        if(!playing||level<=0||sampleRate<=0)return;
        auto song=std::atomic_load(&notes);
        if(song)song->add(piano,*info.buffer,info.startSample,info.numSamples,sampleRate,start,level);
    }
private:
    juce::AudioTransportSource& transport;
    double sampleRate=0;
    std::atomic<float> originalGain{1},pianoGain{0};
    GuidePiano piano;
    std::shared_ptr<const MonitorNotes> notes;
};
}
