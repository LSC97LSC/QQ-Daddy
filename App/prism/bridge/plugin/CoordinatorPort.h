#pragma once
#include <juce_core/juce_core.h>
#include <vector>

namespace qqprism_bridge
{
struct RegionBinding
{
    juce::String documentId, sourceId, modificationId, regionName, sequenceName;
    juce::String scoreFile, scoreRevision, analysisState, analysisError;
    juce::var projectGrid;
    double sourceStartS = 0, sourceDurationS = 0, durationS = 0, playbackStartS = 0, sampleRate = 0;
    juce::int64 sourceFrames = 0;
    int channels = 0;
};

struct SessionPaths
{
    juce::File sessionDir, wavFile, scoreFile;
    std::shared_ptr<juce::ChildProcess> analyzer;
    bool prismReference = false;
};

juce::File scoreAnalyzerExecutable();
juce::Result prepareSession(const RegionBinding&, SessionPaths&, bool needAnalyzer);
juce::Result launchSession(SessionPaths&);
juce::Result launchReference(SessionPaths&, const juce::File&, const juce::String& revision);
void requestClose(const SessionPaths&);
bool sessionIsActive(const SessionPaths&);

struct PanelPort
{
    juce::File dir;
    juce::String id;
    mutable juce::String advertisement;
    mutable std::vector<juce::String> keys;
    mutable juce::String gridKey;
    mutable juce::var currentGrid;
   #if !JUCE_WINDOWS
    std::shared_ptr<int> ownerLock;
   #endif
};
PanelPort registerPanel();
void advertisePanel(const PanelPort&, const std::vector<RegionBinding>&, int selectedIndex);
bool consumeOpenRequest(const PanelPort&, int& index);
void closePanel(const PanelPort&);
} // namespace qqprism_bridge
