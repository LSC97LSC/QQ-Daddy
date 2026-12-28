#pragma once
#include "MonitorNotes.h"
#include <juce_audio_processors/juce_audio_processors.h>

namespace qqprism_bridge {
struct MonitorState {
    const void* owner{};
    juce::ARAPlaybackRegion* region{};
    juce::String revision;
    juce::var sourceNotes; // Keeps the immutable note list alive while this render snapshot is in use.
    std::shared_ptr<const qqscore::MonitorNotes> notes;
    std::shared_ptr<const qqscore::GuidePiano> piano;
    float dry=1,guide=0;
    bool reference=false;
};
}
