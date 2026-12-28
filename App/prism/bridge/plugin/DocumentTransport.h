#pragma once
#include "ScoreTransportLink.h"
#include <juce_audio_processors/juce_audio_processors.h>
#include <map>
#include <vector>

namespace qqprism_bridge {
class Document;
class DocumentTransport final : private juce::Timer {
public:
    explicit DocumentTransport(Document& d):document(d){}
    ~DocumentTransport() override;
    void modelChanged();
    void removing(juce::ARAPlaybackRegion*);
    void focus(const void* panel, juce::ARAPlaybackRegion*);
    bool hasLiveScore(juce::ARAPlaybackRegion*);
    std::optional<double> seek(juce::ARAPlaybackRegion*,double);
    std::optional<double> position(juce::ARAPlaybackRegion*);
private:
    struct Occurrence {
        juce::ARAPlaybackRegion* region;
        qqscore::ClipTimes clip;
        juce::uint64 binding;
    };
    struct Endpoint {
        juce::File file;
        std::unique_ptr<qqscore::ScoreTransportHost> host;
        std::vector<Occurrence> clips;
    };
    struct PendingSeek {
        double project,oldPosition;
        juce::uint64 block;
        juce::uint32 time;
    };
    void rebuild();
    bool contains(juce::ARAPlaybackRegion*) const;
    const Occurrence* activeClip(const Endpoint&,std::optional<double> project) const;
    std::optional<double> projectPosition();
    void timerCallback() override;
    Document& document;
    bool dirty=true;
    juce::uint64 nextBinding=1;
    std::optional<PendingSeek> pending;
    std::map<juce::String,Endpoint> endpoints;
    std::map<juce::ARAPlaybackRegion*,Occurrence> clips;
    std::map<const void*,juce::ARAPlaybackRegion*> selections;
};
}
