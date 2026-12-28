#pragma once
#include "Wave.h"
#include "ARA_Library/Dispatch/ARAHostDispatch.h"
#include <atomic>
#include <cstdio>

class AudioAccess final : public ARA::Host::AudioAccessControllerInterface {
    struct Reader { const Wave& wave; bool wide; };
public:
    std::atomic<uint64_t> readers{}, reads{}, frames{};
    ARA::ARAAudioReaderHostRef createAudioReaderForSource(ARA::ARAAudioSourceHostRef source, bool wide) noexcept override {
        auto* reader = new (std::nothrow) Reader{*reinterpret_cast<const Wave*>(source), wide};
        if (reader) ++readers;
        return reinterpret_cast<ARA::ARAAudioReaderHostRef>(reader);
    }
    bool readAudioSamples(ARA::ARAAudioReaderHostRef ref, ARA::ARASamplePosition start,
                          ARA::ARASampleCount count, void* const buffers[]) noexcept override {
        const auto& reader = *reinterpret_cast<const Reader*>(ref);
        if (count < 0 || (count && start > INT64_MAX - (count - 1))) return false;
        ++reads;
        frames += count;
        for (int ch = 0; ch < reader.wave.channels; ++ch) {
            if (!buffers[ch]) return false;
            if (reader.wide) {
                auto* out = static_cast<double*>(buffers[ch]);
                for (int64_t i=0; i<count; ++i) out[i] = reader.wave.sample(start+i, ch);
            } else {
                auto* out = static_cast<float*>(buffers[ch]);
                for (int64_t i=0; i<count; ++i) out[i] = reader.wave.sample(start+i, ch);
            }
        }
        return true;
    }
    void destroyAudioReader(ARA::ARAAudioReaderHostRef ref) noexcept override { delete reinterpret_cast<Reader*>(ref); }
};

class ArchiveAccess final : public ARA::Host::ArchivingControllerInterface {
public:
    const char* id = nullptr;
    using Bytes = std::vector<ARA::ARAByte>;
    ARA::ARASize getArchiveSize(ARA::ARAArchiveReaderHostRef ref) noexcept override {
        return reinterpret_cast<const Bytes*>(ref)->size();
    }
    bool readBytesFromArchive(ARA::ARAArchiveReaderHostRef ref, ARA::ARASize position, ARA::ARASize length, ARA::ARAByte buffer[]) noexcept override {
        const auto& data = *reinterpret_cast<const Bytes*>(ref);
        if (position > data.size() || length > data.size() - position) return false;
        if (length) std::memcpy(buffer, data.data()+position, length);
        return true;
    }
    bool writeBytesToArchive(ARA::ARAArchiveWriterHostRef ref, ARA::ARASize position, ARA::ARASize length, const ARA::ARAByte buffer[]) noexcept override {
        if (position > SIZE_MAX - length) return false;
        auto& data = *reinterpret_cast<Bytes*>(ref);
        try {
            if (position + length > data.size()) data.resize(position + length);
            if (length) std::memcpy(data.data()+position, buffer, length);
            return true;
        } catch (...) { return false; }
    }
    void notifyDocumentArchivingProgress(float) noexcept override {}
    void notifyDocumentUnarchivingProgress(float) noexcept override {}
    ARA::ARAPersistentID getDocumentArchiveID(ARA::ARAArchiveReaderHostRef) noexcept override { return id; }
};

class ModelUpdates final : public ARA::Host::ModelUpdateControllerInterface {
public:
    int progressEvents{}, contentEvents{};
    bool completed=false;
    float lastProgressValue{};
    void notifyAudioSourceAnalysisProgress(ARA::ARAAudioSourceHostRef, ARA::ARAAnalysisProgressState state, float value) noexcept override {
        ++progressEvents;
        completed=(state==ARA::kARAAnalysisProgressCompleted);
        lastProgressValue=value;
        std::fprintf(stderr, "analysis_progress state=%d value=%.4f\n", int(state), value);
    }
    void notifyAudioSourceContentChanged(ARA::ARAAudioSourceHostRef, const ARA::ARAContentTimeRange*, ARA::ContentUpdateScopes) noexcept override { ++contentEvents; }
    void notifyAudioModificationContentChanged(ARA::ARAAudioModificationHostRef, const ARA::ARAContentTimeRange*, ARA::ContentUpdateScopes) noexcept override { ++contentEvents; }
    void notifyPlaybackRegionContentChanged(ARA::ARAPlaybackRegionHostRef, const ARA::ARAContentTimeRange*, ARA::ContentUpdateScopes) noexcept override { ++contentEvents; }
    void notifyDocumentDataChanged() noexcept override { ++contentEvents; }
};

// Fixed host timing for an isolated WAV. These events are inputs to Prism.
class MusicalContextAccess final : public ARA::Host::ContentAccessControllerInterface {
    const ARA::ARAContentTempoEntry tempo[2]{{0.0,0.0}, {1.0,2.0}};
    const ARA::ARAContentBarSignature meter{4,4,0.0};
    const ARA::ARAContentType tempoType=ARA::kARAContentTypeTempoEntries, meterType=ARA::kARAContentTypeBarSignatures;
public:
    bool isMusicalContextContentAvailable(ARA::ARAMusicalContextHostRef, ARA::ARAContentType t) noexcept override {
        return t == tempoType || t == meterType;
    }
    ARA::ARAContentGrade getMusicalContextContentGrade(ARA::ARAMusicalContextHostRef, ARA::ARAContentType) noexcept override { return ARA::kARAContentGradeApproved; }
    ARA::ARAContentReaderHostRef createMusicalContextContentReader(ARA::ARAMusicalContextHostRef, ARA::ARAContentType t, const ARA::ARAContentTimeRange*) noexcept override {
        return reinterpret_cast<ARA::ARAContentReaderHostRef>(const_cast<ARA::ARAContentType*>(t == tempoType ? &tempoType : &meterType));
    }
    bool isAudioSourceContentAvailable(ARA::ARAAudioSourceHostRef, ARA::ARAContentType) noexcept override { return false; }
    ARA::ARAContentGrade getAudioSourceContentGrade(ARA::ARAAudioSourceHostRef, ARA::ARAContentType) noexcept override { return ARA::kARAContentGradeInitial; }
    ARA::ARAContentReaderHostRef createAudioSourceContentReader(ARA::ARAAudioSourceHostRef, ARA::ARAContentType, const ARA::ARAContentTimeRange*) noexcept override { return nullptr; }
    ARA::ARAInt32 getContentReaderEventCount(ARA::ARAContentReaderHostRef ref) noexcept override {
        return *reinterpret_cast<const ARA::ARAContentType*>(ref) == tempoType ? 2 : 1;
    }
    const void* getContentReaderDataForEvent(ARA::ARAContentReaderHostRef ref, ARA::ARAInt32 i) noexcept override {
        if (*reinterpret_cast<const ARA::ARAContentType*>(ref) == tempoType) return i >= 0 && i < 2 ? &tempo[i] : nullptr;
        return i == 0 ? &meter : nullptr;
    }
    void destroyContentReader(ARA::ARAContentReaderHostRef) noexcept override {}
};
