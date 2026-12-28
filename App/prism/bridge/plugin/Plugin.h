#pragma once

#include <juce_audio_formats/juce_audio_formats.h>
#include <juce_audio_processors/juce_audio_processors.h>
#include "BridgeState.h"
#include "ScoreHistory.h"
#include "ScoreModel.h"
#include "MidiListen.h"
#include "LiveAudioTap.h"
#include "CoordinatorPort.h"
#include <atomic>
#include <map>
#include <set>
#include <deque>
#include <optional>

namespace qqscore { struct PreparedScore; class GuidePiano; class EditNoteVoice; }
namespace qqprism_bridge
{
class Playback;
class EditRenderer;
class SourceExport;
struct MonitorState;
class DocumentTransport;
using MonitorMap=std::map<juce::ARAPlaybackRegion*,std::shared_ptr<const MonitorState>>;
struct RenderModel
{
    juce::ReadWriteLock lock;
    std::vector<Playback*> renderers;
    std::shared_ptr<const MonitorMap> audition;
};
struct Transport
{
    std::atomic<double> seconds{0}, bpm{0}, ppq{0}, barStart{0};
    std::atomic<int> barCount{-1};
    std::atomic<bool> hasPpq{false},hasBarStart{false};
    std::atomic<int> numerator{0}, denominator{0};
    std::atomic<bool> playing{false}, valid{false};
    std::atomic<juce::uint64> blocks{0};
};

class Document final : public juce::ARADocumentControllerSpecialisation, private juce::Timer
{
public:
    Document(const ARA::PlugIn::PlugInEntry*, const ARA::ARADocumentControllerHostInstance*);
    ~Document() override;
    juce::String sessionId = juce::Uuid().toDashedString();
    juce::String status;
    bool followsCursor = false, autoMaximizes = false;
    void setViewOptions(bool follow, bool maximize);
    std::weak_ptr<qqscore::EditNoteVoice> previewNote(juce::ARAPlaybackRegion&, int, float, float, unsigned&);
    std::vector<EditRenderer*> editRenderers;
    juce::var scoreForView(juce::ARAPlaybackRegion&);
    juce::var scoreFor(juce::ARAPlaybackRegion&);
    juce::Result editScore(juce::ARAPlaybackRegion&,const juce::var&,const juce::String&,qqscore::PreparedScore* = nullptr, qqscore::NoteEdit = qqscore::NoteEdit::replace,bool reference=false);
    std::shared_ptr<qqscore::ScoreHistory> historyFor(juce::ARAPlaybackRegion&);
    void refreshScoreFile(juce::ARAPlaybackRegion&);
    std::optional<double> seekScore(juce::ARAPlaybackRegion*,double sourceSeconds);
    std::optional<double> scorePosition(juce::ARAPlaybackRegion*);
    void setTransportSelection(const void* panel,juce::ARAPlaybackRegion*);
    std::shared_ptr<RenderModel> renderModel = std::make_shared<RenderModel>();
    std::shared_ptr<Transport> transport = std::make_shared<Transport>();
    juce::Result setMonitor(const void* owner,juce::ARAPlaybackRegion*,float dry,float guide,bool reference=false);
    void clearMonitor(const void* owner,juce::ARAPlaybackRegion* region=nullptr);
    void refreshMonitorFor(juce::ARAPlaybackRegion&);
    std::shared_ptr<MidiSource> midiSource=std::make_shared<MidiSource>();
    juce::ARAPlaybackRegion* midiRegion=nullptr;
    bool midiReference=false;
    void setMidiRegion(juce::ARAPlaybackRegion*,bool reference);
    bool isEditing = false;
    void open(juce::ARAPlaybackRegion&);
    void cancelAnalysis(juce::ARAPlaybackRegion&);
    void createReference(juce::ARAPlaybackRegion&);
    RegionBinding binding(juce::ARAPlaybackRegion&);
    bool busy(juce::ARAPlaybackRegion* region) const { return analysisPercent(region)!=-1; }
    juce::String currentStatus(juce::ARAPlaybackRegion*) const;
    int analysisPercent(juce::ARAPlaybackRegion*) const;
    juce::String monitorKey(juce::ARAPlaybackRegion&);

private:
    std::unique_ptr<DocumentTransport> scoreTransport;
    void transportModelChanged();
    juce::var projectGrid(juce::ARAPlaybackRegion&,double duration);
    std::map<juce::ARAPlaybackRegion*,juce::var> grids;
    void doUpdateMusicalContextContent(juce::ARAMusicalContext*,juce::ARAContentUpdateScopes) override;
    void didAddPlaybackRegionToRegionSequence(juce::ARARegionSequence*,juce::ARAPlaybackRegion*) override;
    void willRemovePlaybackRegionFromRegionSequence(juce::ARARegionSequence*,juce::ARAPlaybackRegion*) override;
    void didUpdatePlaybackRegionProperties(juce::ARAPlaybackRegion*) override;
    std::shared_ptr<const qqscore::GuidePiano> monitorPiano;
    std::map<juce::String, juce::var> scores;
    std::set<juce::String> unmatchedArchives;
    std::map<juce::String, juce::Time> scoreStamps;
    qqscore::NoteFileCache noteFileCache;
    std::map<juce::String, std::shared_ptr<qqscore::ScoreHistory>> sessionHistories;
    juce::ARAAudioModification* doCreateAudioModification(juce::ARAAudioSource*,
            ARA::ARAAudioModificationHostRef, const juce::ARAAudioModification*) override;
    std::map<const juce::ARAAudioModification*, juce::var> pendingCopies;
    bool checkCopyRegions = false;
    void finishScoreCopies();
    void willDestroyAudioModification(juce::ARAAudioModification*) override;
    void publishScoreChange(juce::ARAPlaybackRegion&);
    juce::Result recoverScore(juce::ARAPlaybackRegion&,const SessionPaths&,juce::var);
    juce::Result acceptAnalysis(juce::ARAPlaybackRegion&, const RegionBinding&, const SessionPaths&);
    struct NoteWatch { RegionBinding binding; SessionPaths paths; int percent = 10; };
    std::map<juce::ARAPlaybackRegion*, NoteWatch> watches;
    std::map<juce::ARAPlaybackRegion*, juce::String> analysisErrors;
    void watch(juce::ARAPlaybackRegion&, const RegionBinding&, const SessionPaths&);
    void updateNotesAndTransport();
    void willDestroyPlaybackRegion(juce::ARAPlaybackRegion*) override;
    void doUpdateAudioSourceContent(juce::ARAAudioSource*, juce::ARAContentUpdateScopes) override;
    bool doIsPlaybackRegionContentAvailable(const ARA::PlugIn::PlaybackRegion*, ARA::ARAContentType) override;
    ARA::ARAContentGrade doGetPlaybackRegionContentGrade(const ARA::PlugIn::PlaybackRegion*, ARA::ARAContentType) override;
    ARA::PlugIn::ContentReader* doCreatePlaybackRegionContentReader(ARA::PlugIn::PlaybackRegion*,
                    ARA::ARAContentType, const ARA::ARAContentTimeRange*) override;
    void willBeginEditing(juce::ARADocument*) override;
    void didEndEditing(juce::ARADocument*) override;
    juce::ARAEditorRenderer* doCreateEditorRenderer() override;
    juce::ARAPlaybackRenderer* doCreatePlaybackRenderer() override;
    bool doRestoreObjectsFromStream(juce::ARAInputStream&, const juce::ARARestoreObjectsFilter*) override;
    bool doStoreObjectsToStream(juce::ARAOutputStream&, const juce::ARAStoreObjectsFilter*) override;
    void timerCallback() override;
    std::shared_ptr<SourceExport> exportJob;
    struct Request { juce::ARAPlaybackRegion* region; RegionBinding binding; bool reference; };
    std::deque<Request> waiting;
    std::map<juce::ARAPlaybackRegion*,juce::String> messages;
    std::map<juce::ARARegionSequence*,juce::String> monitoringKeys;
    void willDestroyRegionSequence(juce::ARARegionSequence* sequence) override { monitoringKeys.erase(sequence); }
    void startNext();
    void startAnalysis(juce::ARAPlaybackRegion&);
    void startReference(juce::ARAPlaybackRegion&);
    void dropInput(juce::ARAPlaybackRegion*);
    juce::uint32 lastPoll=0;
};

class Processor final : public juce::AudioProcessor, public juce::AudioProcessorARAExtension, private juce::Timer, private juce::AsyncUpdater
{
public:
    Processor();
    ~Processor() override { cancelPendingUpdate(); stopTimer(); }
    LiveAudioTap audioTap;
    juce::String listenName() { const juce::ScopedLock lock(pairingLock); return alias.isEmpty()?trackName:alias; }
    void setListenName(juce::String);
    juce::String trackName;
    void updateTrackProperties(const TrackProperties& props) override {
        trackName=props.name.value_or(juce::String()); audioTap.rename(listenName());
    }
    void handleAsyncUpdate() override {
        if(getARAClientExtensions() && (getPlaybackRenderer()||getEditorRenderer()||getEditorView()))audioTap.disable();
        else audioTap.enable(listenName());
    }
    bool connectMidiRelay();
    juce::String midiRelayId();
    void disconnectMidiRelay();
    void processBlockBypassed(juce::AudioBuffer<float>& audio,juce::MidiBuffer& midi) override {
        juce::AudioProcessor::processBlockBypassed(audio,midi); midi.clear(); sender.silence(midi);
    }
    void prepareToPlay(double rate, int blockSize) override;
    void releaseResources() override { audioTap.prepare(0,0); releaseResourcesForARA(); }
    void processBlock(juce::AudioBuffer<float>&, juce::MidiBuffer&) override;
    bool isBusesLayoutSupported(const BusesLayout&) const override;
    juce::AudioProcessorEditor* createEditor() override;
    bool hasEditor() const override { return true; }
    const juce::String getName() const override { return "QQ Daddy"; }
    bool acceptsMidi() const override { return false; }
    bool producesMidi() const override { return true; }
    double getTailLengthSeconds() const override { return 0.0; }
    int getNumPrograms() override { return 1; }
    int getCurrentProgram() override { return 0; }
    void setCurrentProgram(int) override {}
    const juce::String getProgramName(int index) override { return index == 0 ? "Default" : juce::String{}; }
    void changeProgramName(int, const juce::String&) override {}
    void getStateInformation(juce::MemoryBlock&) override;
    void setStateInformation(const void*, int) override;
    juce::AudioProcessorARAExtension* getARAClientExtensions() override { return this; }
private:
    std::atomic<bool> relayActive{false};
    MidiSender sender;
    std::shared_ptr<MidiSource> directMidi, relayMidi;
    juce::CriticalSection pairingLock;
    juce::String pairedDocument,alias;
    void timerCallback() override;
    void didBindToARA() noexcept override;
    std::shared_ptr<Transport> transport;
};
}
