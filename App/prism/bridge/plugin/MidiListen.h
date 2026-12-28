#pragma once
#include <juce_audio_basics/juce_audio_basics.h>
#include <array>
#include <bitset>
#include <memory>
#include <vector>

namespace qqprism_bridge {
// All times in the schedule are absolute project seconds, including clip trim and stretch.
struct MidiSchedule {
    struct Edge { double time; int key, velocity; };
    std::vector<Edge> edges;
    std::array<std::vector<Edge>,128> keys;
    MidiSchedule(const juce::var& score,double sourceStart,double sourceLength,double projectStart,double projectLength);
};
struct MidiSource {
    juce::CriticalSection lock;
    std::unique_ptr<MidiSchedule> schedule;
    const void* region=nullptr;
    uint64_t generation=0;
    uint64_t previewSerial=0;
    int previewPitch=0,previewVelocity=0;
    double previewUntilMs=0;
    void preview(int key,float level);
    void publish(const void*,std::unique_ptr<MidiSchedule>);
};
void announceMidiSource(const juce::String& document,const std::shared_ptr<MidiSource>& source);
std::pair<juce::String,std::shared_ptr<MidiSource>> findMidiSource(const juce::String& document);
class MidiSender {
public:
    void silence(juce::MidiBuffer&);
    void render(juce::MidiBuffer&,const MidiSource*,const juce::AudioPlayHead::PositionInfo&,double rate,int frames);
private:
    std::bitset<128> held;
    const MidiSource* source=nullptr;
    uint64_t generation=0;
    juce::int64 expected=0;
    double lastRate=0;
    const MidiSource* previewSource=nullptr;
    uint64_t lastPreview=0;
    int previewKey=-1, remaining=0;
    void note(juce::MidiBuffer&,int offset,int key,int velocity);
};
}
