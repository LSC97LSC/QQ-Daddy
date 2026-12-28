#pragma once
#include <ARA_Library/Dispatch/ARAHostDispatch.h>
#include <array>

// A tempo step within the audible event and two different meters on either side of it.
class ChangingGrid final : public ARA::Host::ContentAccessControllerInterface {
    std::array<ARA::ARAContentTempoEntry,4> tempo{{{0.,0.},{10.,20.},{12.75,24.125},{15.25,29.125}}};
    std::array<ARA::ARAContentBarSignature,3> meters{{{4,4,0.},{3,4,20.},{6,8,26.}}};
    bool isTempo(ARA::ARAContentReaderHostRef r) const noexcept {
        return reinterpret_cast<const void*>(r)==tempo.data();
    }
public:
    bool isMusicalContextContentAvailable(ARA::ARAMusicalContextHostRef,ARA::ARAContentType t) noexcept override {
        return t==ARA::kARAContentTypeTempoEntries || t==ARA::kARAContentTypeBarSignatures;
    }
    ARA::ARAContentGrade getMusicalContextContentGrade(ARA::ARAMusicalContextHostRef,ARA::ARAContentType) noexcept override {return ARA::kARAContentGradeApproved;}
    ARA::ARAContentReaderHostRef createMusicalContextContentReader(ARA::ARAMusicalContextHostRef,ARA::ARAContentType t,const ARA::ARAContentTimeRange*) noexcept override {
        return reinterpret_cast<ARA::ARAContentReaderHostRef>(t==ARA::kARAContentTypeTempoEntries?
             static_cast<void*>(tempo.data()):static_cast<void*>(meters.data()));
    }
    bool isAudioSourceContentAvailable(ARA::ARAAudioSourceHostRef,ARA::ARAContentType) noexcept override{return false;}
    ARA::ARAContentGrade getAudioSourceContentGrade(ARA::ARAAudioSourceHostRef,ARA::ARAContentType) noexcept override{return ARA::kARAContentGradeInitial;}
    ARA::ARAContentReaderHostRef createAudioSourceContentReader(ARA::ARAAudioSourceHostRef,ARA::ARAContentType,const ARA::ARAContentTimeRange*) noexcept override{return nullptr;}
    ARA::ARAInt32 getContentReaderEventCount(ARA::ARAContentReaderHostRef r) noexcept override{return static_cast<ARA::ARAInt32>(isTempo(r)?tempo.size():meters.size());}
    const void* getContentReaderDataForEvent(ARA::ARAContentReaderHostRef r,ARA::ARAInt32 i) noexcept override {
        if(i<0||i>=getContentReaderEventCount(r))return nullptr;
        return isTempo(r)?static_cast<const void*>(&tempo[(size_t)i]):static_cast<const void*>(&meters[(size_t)i]);
    }
    void destroyContentReader(ARA::ARAContentReaderHostRef) noexcept override {}
};
