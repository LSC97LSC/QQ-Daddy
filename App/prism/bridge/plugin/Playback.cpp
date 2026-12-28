#include "Plugin.h"
#include "MonitorState.h"
#include "EditNoteVoice.h"
#include <algorithm>
#include <cmath>
#include <map>

namespace qqprism_bridge
{
using namespace juce;

class EditRenderer final : public ARAEditorRenderer
{
public:
    explicit EditRenderer(Document& d) : ARAEditorRenderer(d.getDocumentController()), doc(d) {
        doc.editRenderers.push_back(this);
    }
    ~EditRenderer() override {
        auto& renderers=doc.editRenderers;
        renderers.erase(std::remove(renderers.begin(),renderers.end(),this),renderers.end());
    }
    bool owns(ARAPlaybackRegion& region) const {
        const auto& direct=getPlaybackRegions();
        const auto& tracks=getRegionSequences();
        return std::find(direct.begin(),direct.end(),&region)!=direct.end()
            || std::find(tracks.begin(),tracks.end(),region.getRegionSequence())!=tracks.end();
    }
    void prepareToPlay(double r,int,int,AudioProcessor::ProcessingPrecision,AlwaysNonRealtime) override { rate=r; }
    bool processBlock(AudioBuffer<float>& out,AudioProcessor::Realtime realtime,
                      const AudioPlayHead::PositionInfo&) noexcept override {
        if (realtime==AudioProcessor::Realtime::yes) voice->render(out,0,out.getNumSamples(),rate);
        return true;
    }
    std::shared_ptr<qqscore::EditNoteVoice> voice=std::make_shared<qqscore::EditNoteVoice>();
private:
    Document& doc;
    double rate=0;
};

ARAEditorRenderer* Document::doCreateEditorRenderer() { return new EditRenderer(*this); }
std::weak_ptr<qqscore::EditNoteVoice> Document::previewNote(ARAPlaybackRegion& region,int pitch,
                                                           float velocity,float gain,unsigned& ticket) {
    for(auto* renderer:editRenderers) if(renderer->owns(region)) {
        ticket=renderer->voice->trigger(pitch,velocity,gain);
        return renderer->voice;
    }
    return {};
}

class Playback final : public ARAPlaybackRenderer
{
public:
    explicit Playback(Document& doc)
        : ARAPlaybackRenderer(doc.getDocumentController()), model(doc.renderModel)
    {
        const ScopedWriteLock guard(model->lock);
        model->renderers.push_back(this);
    }
    ~Playback() override
    {
        const ScopedWriteLock guard(model->lock);
        auto& entries = model->renderers;
        entries.erase(std::remove(entries.begin(), entries.end(), this), entries.end());
        regions.clear();
        readers.clear();
        thread.stopThread(-1);
    }

    void prepareToPlay(double sampleRate, int, int, AudioProcessor::ProcessingPrecision,
                       AlwaysNonRealtime alwaysOffline) override
    {
        const ScopedWriteLock guard(model->lock);
        outputRate = sampleRate;
        allowRealtime = alwaysOffline == AlwaysNonRealtime::no;
        if (allowRealtime) thread.startThread();
        scratch.setSize(2, readSize);
        refresh();
    }
    void releaseResources() override
    {
        const ScopedWriteLock guard(model->lock);
        outputRate = 0.0;
        regions.clear();
        readers.clear();
        thread.stopThread(-1);
    }

    void refresh()
    {
        if (outputRate <= 0) return;
        decltype(readers) active;
        std::vector<Region> updated;
        for (auto* region : getPlaybackRegions())
        {
            auto* source = region->getAudioModification()->getAudioSource();
            if (source->getChannelCount() < 1 || source->getChannelCount() > 2
                || !(source->getSampleRate() > 0) || source->getSampleCount() <= 0) continue;
            auto& slot = active[source];
            if (!slot)
            {
                auto old = readers.find(source);
                if (old != readers.end() && old->second->direct->isValid()) slot = old->second;
                else
                {
                    slot = std::make_shared<Reader>();
                    slot->direct = std::make_unique<ARAAudioSourceReader>(source);
                    if (allowRealtime)
                    {
                        slot->prefetch = std::make_unique<BufferingAudioReader>(new ARAAudioSourceReader(source),
                            thread, jlimit(32768, 384000, roundToInt(source->getSampleRate() * 2)));
                        // Prime the first region at its actual source offset before playback.
                        // The audio callback keeps a zero timeout.
                        AudioBuffer<float> firstSample(source->getChannelCount(), 1);
                        const auto start = jlimit<int64>(0, source->getSampleCount() - 1,
                            std::llround(region->getStartInAudioModificationTime() * source->getSampleRate()));
                        slot->prefetch->setReadTimeout(200);
                        slot->prefetch->read(&firstSample, 0, 1, start, true, true);
                        slot->prefetch->setReadTimeout(0);
                    }
                }
            }
            const auto duration=region->getDurationInPlaybackTime();
            const auto sourceLength=region->getDurationInAudioModificationTime();
            if(!(duration>0)||!(sourceLength>0))continue;
            const auto range = region->getSampleRange(outputRate, ARAPlaybackRegion::IncludeHeadAndTail::no);
            updated.push_back({range, region->getStartInPlaybackTime(),
                               region->getStartInAudioModificationTime(), sourceLength/duration, source->getSampleRate(),
                               source->getSampleCount(), source->getChannelCount(), slot.get(),region});
        }
        regions.swap(updated);
        readers.swap(active);
    }

    bool processBlock(AudioBuffer<float>& out, AudioProcessor::Realtime realtime,
                      const AudioPlayHead::PositionInfo& pos) noexcept override
    {
        out.clear();
        ScopedTryReadLock guard(model->lock);
        if (!guard.isLocked() || outputRate <= 0 || !pos.getIsPlaying()) return true;
        auto frame = pos.getTimeInSamples();
        if (!frame) return true;
        const Range<int64> block = Range<int64>::withStartAndLength(*frame, out.getNumSamples());
        const auto tracks=realtime==AudioProcessor::Realtime::yes?std::atomic_load(&model->audition):std::shared_ptr<const MonitorMap>{};
        for (const auto& region : regions)
        {
            const auto active = block.getIntersectionWith(region.range);
            if (active.isEmpty()) continue;
            auto* reader = realtime == AudioProcessor::Realtime::yes && region.reader->prefetch
                ? static_cast<AudioFormatReader*>(region.reader->prefetch.get()) : region.reader->direct.get();
            const MonitorState* audition=nullptr;
            if(tracks) if(auto it=tracks->find(region.identity);it!=tracks->end())audition=it->second.get();
            const bool editing=audition!=nullptr;
            const float dry=editing?audition->dry:1.f;
            if(dry>0)render(out,*reader,region,active,*frame,dry);
            if(editing&&audition->guide>0&&audition->notes&&audition->piano){
                const double t=region.sourceStart+(active.getStart()/outputRate-region.playbackStart)*region.speed;
                audition->notes->add(*audition->piano,out,(int)(active.getStart()-*frame),(int)active.getLength(),outputRate,t,audition->guide,region.speed);
            }
        }
        return true;
    }

private:
    struct Reader
    {
        std::unique_ptr<ARAAudioSourceReader> direct;
        std::unique_ptr<BufferingAudioReader> prefetch;
    };
    struct Region
    {
        Range<int64> range;
        double playbackStart, sourceStart, speed, rate;
        int64 frames;
        int channels;
        Reader* reader;
        ARAPlaybackRegion* identity;
    };
    static constexpr int readSize = 8192;
    void render(AudioBuffer<float>& output, AudioFormatReader& reader, const Region& region,
                Range<int64> range, int64 blockStart,float gain) noexcept
    {
        const double ratio = region.rate * region.speed / outputRate;
        const double offset = region.sourceStart * region.rate
            + ((double) range.getStart() - region.playbackStart * outputRate) * ratio;
        int done = 0;
        const int length = (int) range.getLength();
        const int destOffset = (int) (range.getStart() - blockStart);
        while (done < length)
        {
            const double here = offset + done * ratio;
            if (here < -1e-7) { ++done; continue; }
            if (here >= (double) region.frames) break;
            const int64 first = (int64) std::floor(jmax(0.0, here) + 1e-9);
            const int count = jmin(length - done, jmax(1, (int) jmin((double) length,
                std::floor((readSize - 2) / ratio))));
            const double last = offset + (done + count - 1) * ratio;
            const int needed = (int) jmin<int64>(region.frames - first,
                jlimit<int64>(1, readSize, (int64) std::floor(last + 1e-9) + 2 - first));
            if (needed > 0 && reader.read(scratch.getArrayOfWritePointers(), region.channels, first, needed))
            {
                for (int i = 0; i < count; ++i)
                {
                    const double sourceFrame = offset + (done + i) * ratio;
                    if (sourceFrame >= (double) region.frames) break;
                    const double local = jmax(0.0, sourceFrame - (double) first);
                    const auto base = jmin(needed - 1, (int) std::floor(local + 1e-9));
                    const auto next = jmin(base + 1, needed - 1);
                    const float fraction = (float) jlimit(0.0, 1.0, local - base);
                    auto sample = [&](int channel)
                    {
                        auto* p = scratch.getReadPointer(channel);
                        return gain*(p[base] + fraction * (p[next] - p[base]));
                    };
                    const int dst = destOffset + done + i;
                    if (output.getNumChannels() == 1 && region.channels == 2)
                        output.addSample(0, dst, (sample(0) + sample(1)) * 0.5f);
                    else
                        for (int ch = 0; ch < output.getNumChannels(); ++ch)
                            output.addSample(ch, dst, sample(jmin(ch, region.channels - 1)));
                }
            }
            done += count;
        }
    }

    void willAddPlaybackRegion(ARA::PlugIn::PlaybackRegion*) noexcept override { model->lock.enterWrite(); }
    void didAddPlaybackRegion(ARA::PlugIn::PlaybackRegion*) noexcept override { refresh(); model->lock.exitWrite(); }
    void willRemovePlaybackRegion(ARA::PlugIn::PlaybackRegion*) noexcept override { model->lock.enterWrite(); }
    void didRemovePlaybackRegion(ARA::PlugIn::PlaybackRegion*) noexcept override { refresh(); model->lock.exitWrite(); }
    std::shared_ptr<RenderModel> model;
    TimeSliceThread thread{"QQ Daddy audio read-ahead"};
    std::map<ARAAudioSource*, std::shared_ptr<Reader>> readers;
    std::vector<Region> regions;
    AudioBuffer<float> scratch;
    double outputRate = 0;
    bool allowRealtime = false;
};

ARAPlaybackRenderer* Document::doCreatePlaybackRenderer() { return new Playback(*this); }
void Document::willBeginEditing(ARADocument*)
{
    renderModel->lock.enterWrite();
    isEditing = true;
}
void Document::didEndEditing(ARADocument*)
{
    for (auto* renderer : renderModel->renderers) renderer->refresh();
    isEditing = false;
    renderModel->lock.exitWrite();
    finishScoreCopies();
}
}
