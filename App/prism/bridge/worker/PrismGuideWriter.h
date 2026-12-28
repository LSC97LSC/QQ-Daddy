#pragma once
#include "../PrismGuideFormat.h"
#include <algorithm>
#include <cstring>
#include <string_view>

// An ordinary ARA 2 restore of four held notes on silent source audio. Prism
// itself authorizes this instance, applies PlayMidi and renders its piano.
// No editor, song document, file-backed IPC, or external DAW is involved.
class PrismGuideWriter {
public:
    explicit PrismGuideWriter(std::wstring_view key) {
        if (key.size() != 32 || key.find_first_not_of(L"0123456789abcdef") != key.npos)
            throw std::runtime_error("Invalid piano session.");
        const auto name = std::wstring(L"Local\\QQDaddy_PrismGuide_") + std::wstring(key);
        mapping = OpenFileMappingW(FILE_MAP_WRITE | FILE_MAP_READ, FALSE, name.c_str());
        if (!mapping) throw std::runtime_error("The piano session closed.");
        exchange = static_cast<prismguide::Exchange*>(
            MapViewOfFile(mapping, FILE_MAP_WRITE | FILE_MAP_READ, 0, 0, sizeof(prismguide::Exchange)));
        if (!exchange || std::memcmp(exchange->magic, prismguide::signature, sizeof(prismguide::signature)) != 0
            || exchange->version != prismguide::format || exchange->state != prismguide::State::requested) {
            close(); throw std::runtime_error("Incompatible piano session.");
        }
    }
    PrismGuideWriter(const PrismGuideWriter&) = delete;
    ~PrismGuideWriter() { close(); }
    void fail(const std::exception& ex) const noexcept {
        strncpy_s(exchange->error, ex.what(), _TRUNCATE);
        exchange->state = prismguide::State::failed;
    }

    ArchiveAccess::Bytes makeScore(const std::string& sourceName) const {
        ArchiveAccess::Bytes result;
        auto number = [&](auto value) {
            const auto* p = reinterpret_cast<const ARA::ARAByte*>(&value);
            result.insert(result.end(), p, p + sizeof(value));
        };
        auto text = [&](const std::string& value) {
            result.insert(result.end(), value.begin(), value.end());
            result.push_back(0);
        };
        number(std::int32_t{4});
        text(R"(<PitchViewer><PitchGroup GroupName="Test track" StemDisplayName="Test track" ShowMidi="1" PitchAlgoName="general" Profile="general" NoteStart="0.6" PlayAudio="0" PlayMidi="1" MidiVol="1.0" MidiPan="0.0" NotesEdited="1"/></PitchViewer>)");
        number(std::int64_t{1});
        text("prism-pitch-access.modification.1"); text("prism-pitch-access.source.1");
        number(std::int32_t{1}); text(sourceName); text("prism-pitch-access.modification.1~0.00"); text("Test track");
        number(std::int32_t{0}); // A MIDI-only document without a PITCH matrix.
        number(static_cast<std::int64_t>(prismguide::roots.size()));
        for (size_t i = 0; i < prismguide::roots.size(); ++i) {
            const auto start = static_cast<float>(prismguide::firstFrame + i * prismguide::intervalFrames) / prismguide::sampleRate;
            number(start); number(start + static_cast<float>(prismguide::maxFrames) / prismguide::sampleRate);
            number(static_cast<std::uint8_t>(prismguide::roots[i])); number(1.0f); number(1.0f);
        }
        number(std::int64_t{0}); // No second editable note list.
        const double duration = double(prismguide::durationFrames) / prismguide::sampleRate;
        number(.6f); number(0.); number(duration); number(0.); number(duration);
        number(0.f); number(std::int32_t{0}); number(std::int32_t{-1});
        return result;
    }

    void render(V::IAudioProcessor& processor) const {
        using namespace prismguide;
        constexpr int blockSize = 512;
        float samples[blockSize]{};
        for (int pos = 0; pos < durationFrames; pos += blockSize) {
            processBlock(processor, sampleRate, pos, true, 120, 4, 4, true, samples);
            for (size_t i = 0; i < roots.size(); ++i) {
                const auto start = firstFrame + static_cast<int>(i) * intervalFrames;
                const auto left = std::max(pos, start);
                const auto right = std::min(pos + blockSize, start + maxFrames);
                if (left < right)
                    std::copy_n(samples + (left - pos), right - left, exchange->mono[i] + (left - start));
            }
        }
        for (size_t i = 0; i < roots.size(); ++i) {
            int end = maxFrames;
            while (end > 0 && exchange->mono[i][end-1] == 0.f) --end;
            if (end < sampleRate / 2 || end == maxFrames)
                throw std::runtime_error("Prism did not return a complete audible piano note.");
            exchange->frames[i] = static_cast<std::uint32_t>(end);
        }
        exchange->state = State::complete;
    }
private:
    void close() noexcept { if(exchange)UnmapViewOfFile(exchange); if(mapping)CloseHandle(mapping); }
    HANDLE mapping{};
    prismguide::Exchange* exchange{};
};
