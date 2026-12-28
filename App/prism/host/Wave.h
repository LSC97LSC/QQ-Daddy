#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

// ARA allows requests extending beyond the source. Keep zero padding in the
// callback, so a final block is valid even when it straddles the WAV end.
class Wave {
public:
    int channels = 0;
    unsigned rate = 0;
    int64_t frames = 0;
    std::vector<float> samples;

    Wave(unsigned sampleRate, int64_t frameCount)
        : channels(1), rate(sampleRate), frames(frameCount) {}

    explicit Wave(const std::filesystem::path& path) {
        std::ifstream file(path, std::ios::binary);
        file.exceptions(std::ios::badbit | std::ios::failbit);
        const auto size = std::filesystem::file_size(path);
        uint8_t header[12];
        file.read(reinterpret_cast<char*>(header), sizeof header);
        if (std::memcmp(header, "RIFF", 4) || std::memcmp(header+8, "WAVE", 4))
            throw std::runtime_error("Expected a RIFF WAVE file.");
        uint16_t format = 0, bits = 0, block = 0;
        uint64_t dataOffset = 0, dataBytes = 0;
        const uint64_t riffEnd = 8ull + u32(header + 4);
        if (riffEnd > size) throw std::runtime_error("Truncated RIFF file.");
        for (uint64_t offset = 12; offset + 8 <= riffEnd;) {
            uint8_t chunk[8];
            file.seekg(offset);
            file.read(reinterpret_cast<char*>(chunk), sizeof chunk);
            const uint32_t bytes = u32(chunk + 4);
            const uint64_t start = offset + 8;
            if (start + bytes > riffEnd) throw std::runtime_error("Invalid RIFF chunk size.");
            if (!std::memcmp(chunk, "fmt ", 4)) {
                if (bytes < 16) throw std::runtime_error("Short WAV format chunk.");
                uint8_t fmt[40]{};
                file.read(reinterpret_cast<char*>(fmt), std::min<size_t>(bytes, sizeof fmt));
                format = u16(fmt); channels = u16(fmt+2); rate = u32(fmt+4);
                block = u16(fmt+12); bits = u16(fmt+14);
                if (format == 0xfffe && bytes >= 40) {
                    const uint8_t suffix[14]{0,0,0,0,0x10,0,0x80,0,0,0xaa,0,0x38,0x9b,0x71};
                    if (std::memcmp(fmt + 26, suffix, 14) != 0)
                        throw std::runtime_error("Unsupported extensible WAV encoding.");
                    format = u16(fmt+24);
                }
            } else if (!std::memcmp(chunk, "data", 4) && !dataOffset) {
                dataOffset = start; dataBytes = bytes;
            }
            offset = start + bytes + (bytes & 1);
        }
        if (!dataOffset || !dataBytes || !(channels == 1 || channels == 2) || !rate ||
            !((format == 1 && (bits == 16 || bits == 24 || bits == 32)) || (format == 3 && bits == 32)) ||
            block != channels * (bits / 8) || (dataBytes % block))
            throw std::runtime_error("Use mono/stereo PCM16/24/32 or IEEE float32 WAV with whole sample frames.");
        frames = dataBytes / block;
        samples.resize(static_cast<size_t>(frames) * channels);
        file.seekg(dataOffset);
        const auto sampleBytes = bits / 8;
        std::vector<uint8_t> raw(16384 * sampleBytes);
        for (size_t cursor = 0; cursor < samples.size();) {
            const size_t count = std::min<size_t>(16384, samples.size() - cursor);
            file.read(reinterpret_cast<char*>(raw.data()), count * sampleBytes);
            for (size_t i = 0; i < count; ++i) {
                const auto* s = raw.data() + i * sampleBytes;
                if (format == 3) std::memcpy(&samples[cursor+i], s, 4);
                else if (bits == 16) samples[cursor+i] = static_cast<int16_t>(u16(s)) / 32768.0f;
                else if (bits == 24) {
                    int32_t v = s[0] | (s[1] << 8) | (s[2] << 16);
                    if (v & 0x800000) v -= 0x1000000;
                    samples[cursor+i] = v / 8388608.0f;
                } else samples[cursor+i] = static_cast<int32_t>(u32(s)) / 2147483648.0f;
                if (!std::isfinite(samples[cursor+i])) throw std::runtime_error("WAV contains non-finite samples.");
            }
            cursor += count;
        }
    }

    float sample(int64_t frame, int channel) const noexcept {
        return frame < 0 || frame >= frames || samples.empty() ? 0.0f : samples[static_cast<size_t>(frame) * channels + channel];
    }
private:
    static uint16_t u16(const uint8_t* b) { return b[0] | (uint16_t(b[1]) << 8); }
    static uint32_t u32(const uint8_t* b) { return u16(b) | (uint32_t(u16(b + 2)) << 16); }
};
