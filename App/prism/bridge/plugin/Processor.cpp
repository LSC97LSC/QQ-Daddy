#include "Plugin.h"
#include "DocumentTransport.h"
#include "ScoreModel.h"
#include <juce_cryptography/juce_cryptography.h>
#include <algorithm>
#include <cmath>

namespace qqprism_bridge
{
using namespace juce;

Document::Document(const ARA::PlugIn::PlugInEntry* entry, const ARA::ARADocumentControllerHostInstance* instance)
    : ARADocumentControllerSpecialisation(entry, instance), scoreTransport(std::make_unique<DocumentTransport>(*this)) {}

RegionBinding Document::binding(ARAPlaybackRegion& region)
{
    auto* mod = region.getAudioModification();
    auto* src = mod->getAudioSource();
    const auto regionName = region.getEffectiveName();
    const auto sequenceName = region.getRegionSequence()->getName();
    RegionBinding b;
    b.documentId = sessionId;
    b.sourceId = String::fromUTF8(src->getPersistentID().c_str());
    b.modificationId = String::fromUTF8(mod->getPersistentID().c_str());
    b.regionName = regionName ? String::fromUTF8(regionName) : String();
    b.sequenceName = sequenceName ? String::fromUTF8(sequenceName) : String();
    b.sourceStartS = region.getStartInAudioModificationTime();
    b.sourceDurationS = region.getDurationInAudioModificationTime();
    b.durationS = region.getDurationInPlaybackTime();
    b.playbackStartS = region.getStartInPlaybackTime();
    b.sampleRate = src->getSampleRate();
    b.channels = src->getChannelCount();
    b.sourceFrames = src->getSampleCount();
    const auto saved=scoreFor(region);
    const auto error=analysisErrors.find(&region);
    b.scoreFile=saved["file"].toString();b.scoreRevision=saved["revision"].toString();
    if(error!=analysisErrors.end()){ b.analysisState="error"; b.analysisError=error->second; }
    else {
        const auto percent=analysisPercent(&region);
        b.analysisState=percent==-3?"queued":percent!=-1?"analysing":saved.isObject()?"ready":"idle";
    }
    if (b.analysisState=="idle" && b.sourceId!=b.modificationId &&
        (scores.count(b.sourceId) || unmatchedArchives.count(b.sourceId))) {
        b.analysisState="binding_mismatch";
        b.analysisError=String::fromUTF8("找到谱面，但未匹配到当前事件 / Score binding mismatch. ")
            +String("modification_id=")+b.modificationId+", archived="+b.sourceId;
    }
    return b;
}

class SourceExport
{
public:
    SourceExport(ARAPlaybackRegion& region, RegionBinding bindingIn, SessionPaths pathsIn)
        : target(&region), binding(std::move(bindingIn)), paths(std::move(pathsIn)),
          temp(paths.wavFile), reader(region.getAudioModification()->getAudioSource()),
          buffer(binding.channels, framesPerRead) {}

    Result begin()
    {
        std::unique_ptr<OutputStream> output = temp.getFile().createOutputStream();
        if (!output) return Result::fail("Cannot create the source WAV in the session directory.");
        WavAudioFormat wav;
        const auto options = AudioFormatWriterOptions().withSampleRate(binding.sampleRate)
            .withNumChannels(binding.channels).withBitsPerSample(32)
            .withSampleFormat(AudioFormatWriterOptions::SampleFormat::floatingPoint);
        writer = wav.createWriterFor(output, options);
        return writer ? Result::ok() : Result::fail("Cannot create a floating-point WAV writer.");
    }

    Result advance()
    {
        if (!reader.isValid()) return Result::fail("The source changed during export.");
        for (int batch = 0; batch != 4 && position < binding.sourceFrames; ++batch)
        {
            const int count = (int) std::min<int64>(framesPerRead, binding.sourceFrames - position);
            if (!reader.read(buffer.getArrayOfWritePointers(), binding.channels, position, count))
                return Result::fail("The DAW could not supply the selected source samples.");
            if (!writer->writeFromAudioSampleBuffer(buffer, 0, count))
                return Result::fail("Writing source WAV failed.");
            position += count;
        }
        if (position == binding.sourceFrames)
        {
            if (!writer->flush()) return Result::fail("Flushing source WAV failed.");
            writer.reset();
            if (!temp.overwriteTargetFileWithTemporary()) return Result::fail("Could not commit source WAV.");
        }
        return Result::ok();
    }

    var recoveredScore;
    ARAPlaybackRegion* target;
    RegionBinding binding;
    SessionPaths paths;
    int64 position = 0;
private:
    static constexpr int framesPerRead = 16384;
    TemporaryFile temp;
    ARAAudioSourceReader reader;
    AudioBuffer<float> buffer;
    std::unique_ptr<AudioFormatWriter> writer;
};

Document::~Document()
{
    stopTimer();
    midiSource->publish(nullptr,{});
    scoreTransport.reset();
    exportJob.reset();
    for (const auto& slot : watches) requestClose(slot.second.paths);
}

void Document::open(ARAPlaybackRegion& region)
{
    if (isEditing || busy(&region)) return;
    analysisErrors.erase(&region);
    auto saved=scoreFor(region);
    auto exists=[](const var& value){
        const auto path=value.toString();return File::isAbsolutePath(path)&&File(path).existsAsFile();
    };
    if(saved.isObject()&&exists(saved["file"])&&qqscore::audioForScore(saved,File(saved["file"].toString())).existsAsFile()){
        messages[&region]=CharPointer_UTF8("已载入已有谱面。 / Saved score loaded.");return;
    }
    waiting.push_back({&region,binding(region),false});
    startNext();
}
void Document::cancelAnalysis(ARAPlaybackRegion& region)
{
    for (auto* item : region.getAudioModification()->getPlaybackRegions()) {
        auto* sibling = static_cast<ARAPlaybackRegion*>(item);
        dropInput(sibling);
        auto active = watches.find(sibling);
        if (active != watches.end()) {
            requestClose(active->second.paths);
            watches.erase(active);
        }
        analysisErrors.erase(sibling);
        messages[sibling] = CharPointer_UTF8("分析已取消 / Analysis cancelled");
    }
    startNext();
}
void Document::startNext() {
    // Source readers are stepped on the ARA model thread. Up to two independent
    // analysis workers may run while other tracks remain editable.
    while (!exportJob && watches.size()<2 && !waiting.empty()) {
        auto item=waiting.front(); waiting.pop_front();
        auto now=binding(*item.region);
        if (now.sourceId!=item.binding.sourceId || now.modificationId!=item.binding.modificationId) {
            analysisErrors[item.region]="Audio changed before analysis."; continue;
        }
        if(item.reference) startReference(*item.region); else startAnalysis(*item.region);
    }
    if(exportJob) startTimer(10);
    else if(!watches.empty() || !waiting.empty()) startTimer(140);
    else stopTimer();
}
void Document::startAnalysis(ARAPlaybackRegion& region) {
    auto saved=scoreFor(region);
    auto fail=[&](const String& message){analysisErrors[&region]=message;};
    auto b = binding(region);
    if (b.channels < 1 || b.channels > 2 || b.sourceFrames <= 0 || !(b.sampleRate > 0)
        || b.durationS <= 0 || !std::isfinite(b.sampleRate)
        || !region.getAudioModification()->getAudioSource()->isSampleAccessEnabled())
    { fail("The selected source must have readable mono or stereo audio."); return; }
    // The worker reads ordinary RIFF WAVE. Never silently downmix or truncate a source.
    if (b.sourceFrames > (0xffffffffLL - 65536) / (b.channels * 4))
    { fail("Source exceeds the RIFF WAV size limit."); return; }
    SessionPaths paths;
    auto result = prepareSession(b, paths, !saved.isObject());
    if (result.failed()) { fail(result.getErrorMessage()); return; }
    auto job = std::make_shared<SourceExport>(region, std::move(b), paths);
    job->recoveredScore=std::move(saved);
    result = job->begin();
    if (result.failed()) { fail(result.getErrorMessage()); return; }
    exportJob = std::move(job);
    messages[&region] = "Exporting the selected ARA audio source.";
    startTimer(10);
}

void Document::timerCallback()
{
    if (isEditing) return;
    const auto now=Time::getMillisecondCounter();
    if(now-lastPoll>=120 || !exportJob) { lastPoll=now; updateNotesAndTransport(); }
    if (!exportJob) { startNext(); return; }
    auto& job = *exportJob;
    bool stillBound = false;
    for (auto* sequence : getDocument()->getRegionSequences())
        for (auto* region : sequence->getPlaybackRegions())
            if (region == job.target)
            {
                const auto now = binding(*region);
                stillBound = now.documentId == job.binding.documentId && now.sourceId == job.binding.sourceId
                    && now.modificationId == job.binding.modificationId && now.sourceStartS == job.binding.sourceStartS
                    && now.sourceDurationS==job.binding.sourceDurationS && now.playbackStartS == job.binding.playbackStartS && now.durationS == job.binding.durationS;
            }
    auto result = stillBound ? job.advance() : Result::fail("The selected region changed before export completed.");
    if (result.wasOk() && job.position < job.binding.sourceFrames) return;
    if (result.wasOk())
    {
        if(job.recoveredScore.isObject())
            result=recoverScore(*job.target,job.paths,job.recoveredScore);
        else{
            result=launchSession(job.paths);
            if(result.wasOk())watch(*job.target,job.binding,job.paths);
        }
    }
    if(result.wasOk())
        messages[job.target]=job.recoveredScore.isObject()?CharPointer_UTF8("已从工程恢复谱面 / Project score recovered"):
                                             CharPointer_UTF8("正在独立分析音频… / Analysing audio…");
    else if(stillBound) messages[job.target]=result.getErrorMessage();
    if(result.failed()&&stillBound)analysisErrors[job.target]=result.getErrorMessage();
    exportJob.reset();
    startNext();
}

void Document::dropInput(ARAPlaybackRegion* region) {
    if(exportJob && exportJob->target==region) exportJob.reset();
    waiting.erase(std::remove_if(waiting.begin(),waiting.end(),[&](const auto& q){return q.region==region;}),waiting.end());
}
String Document::currentStatus(ARAPlaybackRegion* region) const {
    if(auto i=analysisErrors.find(region);i!=analysisErrors.end())return i->second;
    if(auto i=messages.find(region);i!=messages.end())return i->second;
    return status;
}
int Document::analysisPercent(ARAPlaybackRegion* region) const {
    if (!region) return -1;
    const auto mod=region->getAudioModification();
    if (exportJob && exportJob->target->getAudioModification()==mod)
        return static_cast<int>(10 * exportJob->position / exportJob->binding.sourceFrames);
    for (auto& w : watches) if(w.first->getAudioModification()==mod)
        return w.second.paths.prismReference ? -2 : w.second.percent;
    for (auto& q : waiting) if(q.region->getAudioModification()==mod) return -3;
    return -1;
}
String Document::monitorKey(ARAPlaybackRegion& region) {
    auto* sequence=region.getRegionSequence();
    if(!sequence)return sessionId+"/"+String::fromUTF8(region.getAudioModification()->getPersistentID().c_str());
    auto& id=monitoringKeys[sequence];
    if(id.isEmpty()){
        auto name=sequence->getName();
        id=sessionId+"/"+String(sequence->getOrderIndex())+"/"+(name?String::fromUTF8(name):String());
    }
    return id;
}

Processor::Processor()
    : AudioProcessor(BusesProperties().withInput("Input", AudioChannelSet::stereo(), true)
                                      .withOutput("Output", AudioChannelSet::stereo(), true)) {}

void Processor::didBindToARA() noexcept
{
    AudioProcessorARAExtension::didBindToARA();
    triggerAsyncUpdate();
    // Only rendering roles publish the real host transport. This state is memory-only.
    ARA::PlugIn::DocumentController* controller = nullptr;
    if (auto* render = getPlaybackRenderer()) controller = render->getDocumentController();
    else if (auto* editorRender = getEditorRenderer()) controller = editorRender->getDocumentController();
    if (controller) {
        auto* doc=Document::getSpecialisedDocumentController<Document>(controller);
        transport=doc->transport;
        directMidi=doc->midiSource;
    }
}

void Processor::prepareToPlay(double rate, int blockSize)
{
    audioTap.prepare(rate,getTotalNumInputChannels());
    triggerAsyncUpdate();
    prepareToPlayForARA(rate, blockSize, getMainBusNumOutputChannels(), getProcessingPrecision());
}

bool Processor::isBusesLayoutSupported(const BusesLayout& layout) const
{
    auto output = layout.getMainOutputChannelSet();
    return (output == AudioChannelSet::stereo() || output == AudioChannelSet::mono())
        && output == layout.getMainInputChannelSet();
}

void Processor::processBlock(AudioBuffer<float>& buffer, MidiBuffer& midi)
{
    midi.clear();
    if (isPlaybackRenderer() || isEditorRenderer())
    {
        const auto* head = getPlayHead();
        const auto info = head ? head->getPosition().orFallback(AudioPlayHead::PositionInfo{}) : AudioPlayHead::PositionInfo{};
        const auto time = info.getTimeInSeconds();
        const auto frame = info.getTimeInSamples();
        if (transport && isRealtime()==Realtime::yes && (time || (frame && getSampleRate() > 0)))
        {
            transport->seconds.store(time ? *time : (double)*frame / getSampleRate(), std::memory_order_relaxed);
            transport->playing.store(info.getIsPlaying(), std::memory_order_relaxed);
            const auto quarters = info.getPpqPosition();
            const auto lastBar = info.getPpqPositionOfLastBarStart();
            if (quarters) transport->ppq.store(*quarters, std::memory_order_relaxed);
            if (lastBar) transport->barStart.store(*lastBar, std::memory_order_relaxed);
            transport->hasPpq.store(quarters.hasValue(), std::memory_order_relaxed);
            transport->hasBarStart.store(lastBar.hasValue(), std::memory_order_relaxed);
            transport->barCount.store(info.getBarCount().orFallback(-1), std::memory_order_relaxed);
            if (const auto tempo = info.getBpm()) transport->bpm.store(*tempo, std::memory_order_relaxed);
            if (const auto meter = info.getTimeSignature())
            {
                transport->numerator.store(meter->numerator, std::memory_order_relaxed);
                transport->denominator.store(meter->denominator, std::memory_order_relaxed);
            }
            transport->valid.store(true, std::memory_order_release);
            transport->blocks.fetch_add(1,std::memory_order_release);
        }
        processBlockForARA(buffer, isRealtime(), info);
        bool owns=false;
        if(auto* renderer=getPlaybackRenderer();renderer && directMidi && isRealtime()==Realtime::yes){
            auto* doc=Document::getSpecialisedDocumentController<Document>(renderer->getDocumentController());
            ScopedTryReadLock regions(doc->renderModel->lock);
            const ScopedTryLock source(directMidi->lock);
            if(regions.isLocked() && source.isLocked() && directMidi->region){
                const auto& list=renderer->getPlaybackRegions();
                owns=std::find(list.begin(),list.end(),directMidi->region)!=list.end();
            }
        }
        sender.render(midi,owns?directMidi.get():nullptr,info,getSampleRate(),buffer.getNumSamples());
    } else {
        if(isRealtime()==Realtime::yes)audioTap.push(buffer,getSampleRate());
        if(!relayActive.load(std::memory_order_acquire)){sender.silence(midi);return;}
        auto src=std::atomic_load(&relayMidi);
        const auto* head=getPlayHead();
        const auto pos=head?head->getPosition().orFallback(AudioPlayHead::PositionInfo{}):AudioPlayHead::PositionInfo{};
        sender.render(midi,isRealtime()==Realtime::yes?src.get():nullptr,pos,getSampleRate(),buffer.getNumSamples());
    }
}

void Processor::setListenName(String value) {
    {const ScopedLock guard(pairingLock);alias=value.trim().substring(0,100);}
    audioTap.rename(listenName());
    updateHostDisplay(ChangeDetails().withNonParameterStateChanged(true));
}
// Read earlier MIDI-only state as well as a named channel insert.
String Processor::midiRelayId(){const ScopedLock lock(pairingLock);return pairedDocument;}
bool Processor::connectMidiRelay(){
    auto selected=findMidiSource({});
    if(!selected.second)return false;
    const ScopedLock lock(pairingLock);
    pairedDocument=selected.first;
    relayActive.store(true);
    std::atomic_store(&relayMidi,selected.second);
    updateHostDisplay(ChangeDetails().withNonParameterStateChanged(true));
    startTimer(500);
    return true;
}
void Processor::disconnectMidiRelay(){
    stopTimer();
    const ScopedLock lock(pairingLock);
    pairedDocument.clear();
    relayActive.store(false);
    std::atomic_store(&relayMidi,std::shared_ptr<MidiSource>{});
    updateHostDisplay(ChangeDetails().withNonParameterStateChanged(true));
}
void Processor::timerCallback(){
    const ScopedLock lock(pairingLock);
    if(pairedDocument.isEmpty())return;
    auto selected=findMidiSource(pairedDocument);
    std::atomic_store(&relayMidi,selected.second);
}
void Processor::getStateInformation(MemoryBlock& data) {
    data.reset();
    const ScopedLock lock(pairingLock);
    if(alias.isEmpty() && pairedDocument.isEmpty())return;
    MemoryOutputStream stream(data,false);
    stream.writeString(alias.isEmpty()?"QQMIDIOUT1":"QQCHANNEL2");stream.writeString(pairedDocument);
    if(alias.isNotEmpty())stream.writeString(alias);
}
void Processor::setStateInformation(const void* bytes,int size){
    if(size<=0 || size>1024)return;
    MemoryInputStream stream(bytes,(size_t)size,false);
    const auto schema=stream.readString();
    if(schema!="QQMIDIOUT1" && schema!="QQCHANNEL2")return;
    const auto id=stream.readString();
    if((id.isNotEmpty() && id.length()!=36) || id.containsAnyOf(" /\\\t\n"))return;
    auto name=schema=="QQCHANNEL2"?stream.readString().trim().substring(0,100):String();
    {const ScopedLock lock(pairingLock);pairedDocument=id;alias=name;relayActive.store(id.isNotEmpty());}
    triggerAsyncUpdate();
    if(id.isNotEmpty())startTimer(500);
}
}

juce::AudioProcessor* JUCE_CALLTYPE createPluginFilter() { return new qqprism_bridge::Processor; }
const ARA::ARAFactory* JUCE_CALLTYPE createARAFactory()
{
    return juce::ARADocumentControllerSpecialisation::createARAFactory<qqprism_bridge::Document>();
}
