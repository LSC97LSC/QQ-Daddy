#include "Plugin.h"
#include "ScoreModel.h"
#include <algorithm>
#include <cmath>

namespace qqprism_bridge
{
using namespace juce;

void Document::watch(ARAPlaybackRegion& region, const RegionBinding& b, const SessionPaths& paths)
{
    watches[&region] = {b, paths};
    startTimer(140);
}

void Document::createReference(ARAPlaybackRegion& region)
{
    if (isEditing || busy(&region)) return;
    analysisErrors.erase(&region);waiting.push_back({&region,binding(region),true});startNext();
}
void Document::startReference(ARAPlaybackRegion& region) {
    const auto score = scoreFor(region);
    const auto path = score["file"].toString();
    if (!File::isAbsolutePath(path)) { analysisErrors[&region]="Missing QQ score file."; return; }
    SessionPaths paths;
    auto result = launchReference(paths, File(path), score["revision"].toString());
    if (result.failed()) { analysisErrors[&region]=result.getErrorMessage(); return; }
    watch(region, binding(region), paths);
    messages[&region] = CharPointer_UTF8("正在生成 Prism 原版参照… / Capturing original Prism reference…");
}

void Document::willDestroyPlaybackRegion(ARAPlaybackRegion* region)
{
    if(midiRegion==region)setMidiRegion(nullptr,false);
    clearMonitor(nullptr,region);
    dropInput(region); messages.erase(region); analysisErrors.erase(region);
    grids.erase(region);
    if (auto it=watches.find(region); it!=watches.end()) {
        requestClose(it->second.paths);
        watches.erase(it);
    }
}

void Document::doUpdateAudioSourceContent(ARAAudioSource* source, ARAContentUpdateScopes flags)
{
    if (!flags.affectSamples()) return;
    for (auto* modification : source->getAudioModifications())
        for(auto* item : modification->getPlaybackRegions()) {
            auto* region=static_cast<ARAPlaybackRegion*>(item);
            if(busy(region)) { analysisErrors[region]="Audio changed during analysis.";dropInput(region); }
        }
    for (auto it=watches.begin(); it!=watches.end();) {
        if (it->first->getAudioModification()->getAudioSource()!=source) { ++it; continue; }
        requestClose(it->second.paths);
        analysisErrors[it->first]="Audio changed during analysis.";
        it=watches.erase(it);

    }
}

void Document::updateNotesAndTransport()
{
    for (auto it=watches.begin(); it!=watches.end();) {
        auto& [region, slot] = *it;
        if (sessionIsActive(slot.paths)) {
            if (slot.paths.prismReference) { ++it; continue; }
            const auto file = slot.paths.sessionDir.getChildFile("analysis-progress.txt");
            const auto bytes = file.getSize();
            if (bytes > 0 && bytes <= 2) {
                const auto text = file.loadFileAsString();
                if (text.containsOnly("0123456789"))
                    slot.percent = jlimit(slot.percent, 95, text.getIntValue());
            }
            ++it;
            continue;
        }
        const auto code=slot.paths.analyzer->getExitCode();
        if (slot.paths.prismReference) {
            refreshScoreFile(*region);
            const bool ready = code == 0 && scoreFor(*region)["prism_reference"].isObject();
            messages[region] = ready ? CharPointer_UTF8("原版参照已就绪。单击 B 切换到 A。 / Prism reference ready.")
                           : CharPointer_UTF8("生成参照失败。请核对 Prism 授权及谱面版本后重试。 / Prism reference failed. Check the license and score revision.");
            it=watches.erase(it);
            continue;
        }
        auto result=code==0 ? acceptAnalysis(*region,slot.binding,slot.paths)
                           : Result::fail("QQ Daddy audio analysis failed (exit " + String(code) + ").");
        if(result.failed())analysisErrors[region]=result.getErrorMessage();
        messages[region]=result.wasOk() ? CharPointer_UTF8("分析完成 100% / Analysis complete 100%") : result.getErrorMessage();
        it=watches.erase(it);
    }

}

bool Document::doIsPlaybackRegionContentAvailable(const ARA::PlugIn::PlaybackRegion* region, ARA::ARAContentType type)
{
    return type==ARA::kARAContentTypeNotes &&
        scoreFor(*const_cast<ARAPlaybackRegion*>(static_cast<const ARAPlaybackRegion*>(region))).isObject();
}
ARA::ARAContentGrade Document::doGetPlaybackRegionContentGrade(const ARA::PlugIn::PlaybackRegion*,
                                                                ARA::ARAContentType)
{
    return ARA::kARAContentGradeDetected;
}

class NoteReader final : public ARA::PlugIn::ContentReader
{
public:
    std::vector<ARA::ARAContentNote> events;
    ARA::ARAInt32 getEventCount() noexcept override { return (ARA::ARAInt32) events.size(); }
    const void* getDataForEvent(ARA::ARAInt32 index) noexcept override
    {
        return isPositiveAndBelow(index, (int)events.size()) ? &events[(size_t)index] : nullptr;
    }
};

ARA::PlugIn::ContentReader* Document::doCreatePlaybackRegionContentReader(ARA::PlugIn::PlaybackRegion* r,
    ARA::ARAContentType type, const ARA::ARAContentTimeRange* filter)
{
    if (!doIsPlaybackRegionContentAvailable(r, type)) return nullptr;
    auto* region = static_cast<ARAPlaybackRegion*>(r);
    auto result = std::make_unique<NoteReader>();
    const double sourceStart = region->getStartInAudioModificationTime();
    const double sourceEnd = sourceStart + region->getDurationInAudioModificationTime();
    const double playbackStart = region->getStartInPlaybackTime();
    if (!(sourceEnd > sourceStart) || region->getDurationInPlaybackTime() <= 0) return result.release();
    const double stretch=region->getDurationInPlaybackTime() / region->getDurationInAudioModificationTime();
    std::vector<ARA::ARAContentNote> sourceNotes;
    if(auto own=qqscore::scoreWithLocks(scoreFor(*region));own.isObject()){
        for(const auto& n:*own["notes"].getArray()){
            ARA::ARAContentNote e{};e.pitchNumber=(int)n["pitch_midi"];e.frequency=(float)(440.*std::pow(2.,(e.pitchNumber-69)/12.));
            e.volume=(float)n["volume"];e.startPosition=(double)n["start_s"];e.noteDuration=e.signalDuration=(double)n["end_s"]-e.startPosition;
            sourceNotes.push_back(e);
        }
        std::stable_sort(sourceNotes.begin(),sourceNotes.end(),[](auto& a,auto& b){return a.startPosition<b.startPosition;});
    }
    for (auto note : sourceNotes)
    {
        const auto originalStart = note.startPosition;
        const auto originalEnd = originalStart + jmax(note.signalDuration, note.noteDuration);
        if (originalStart >= sourceEnd || (originalEnd <= sourceStart && originalStart < sourceStart)) continue;
        const auto audibleStart = jmax(sourceStart, originalStart);
        auto clip = [&](double duration) { return (jlimit(audibleStart, sourceEnd, originalStart + duration) - audibleStart) * stretch; };
        note.attackDuration = clip(note.attackDuration);
        note.noteDuration = clip(note.noteDuration);
        note.signalDuration = clip(note.signalDuration);
        note.startPosition = playbackStart + (audibleStart - sourceStart) * stretch;
        if (filter && (note.startPosition >= filter->start + filter->duration
            || (note.startPosition + jmax(note.noteDuration, note.signalDuration) <= filter->start
                && note.startPosition < filter->start))) continue;
        result->events.push_back(note);
    }
    return result.release();
}
}
