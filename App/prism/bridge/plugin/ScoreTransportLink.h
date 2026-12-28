#pragma once

#include <juce_core/juce_core.h>
#include <memory>
#include <optional>

namespace qqscore {

// Source seconds refer to the full recording shown in a QQ score.
struct ClipTimes {
    double sourceStart{}, sourceDuration{}, projectStart{}, projectDuration{};
    bool valid() const noexcept;
    std::optional<double> projectForSeek(double source) const noexcept;
    std::optional<double> sourceAt(double project) const noexcept;
};

enum class LinkState { disconnected, connected, ambiguous };
struct LinkedPosition {
    LinkState state=LinkState::disconnected;
    // -1 hides the line when the project cursor is outside the bound event.
    std::optional<double> sourceSeconds;
    bool playing=false;
    juce::String monitorError;
};

class ScoreTransportClient {
public:
    ScoreTransportClient();
    ~ScoreTransportClient();
    void setScore(const juce::String& scoreId, const juce::File& scoreFile);
    LinkedPosition read();
    LinkState seek(double sourceSeconds);
    LinkState setPlaying(bool play);
    LinkState setMonitor(float originalLinear,float pianoLinear,bool reference=false);
    void releaseMonitor();
private:
    class Impl;
    std::unique_ptr<Impl> impl;
};

struct TransportRequest {
    struct Monitor { float original{},piano{}; juce::uint64 revision{}; bool reference{}; };
    std::optional<double> seek;
    std::optional<bool> play;
    std::optional<Monitor> monitor;
    bool releaseMonitor=false;
};

// One publisher per live ARA document and score, even with multiple editor windows.
class ScoreTransportHost {
public:
    ScoreTransportHost(const juce::String& scoreId, const juce::File& scoreFile);
    ~ScoreTransportHost();
    // A binding of zero advertises an ambiguous/unsupported selection. A new binding
    // cancels any pending command addressed to an earlier occurrence of the clip.
    TransportRequest exchange(juce::uint64 binding, const ClipTimes&, std::optional<double> sourceSeconds, bool playing);
    void monitorResult(juce::uint64 revision,const juce::Result&);
private:
    class Impl;
    std::unique_ptr<Impl> impl;
};

}
