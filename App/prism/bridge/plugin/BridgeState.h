#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <utility>

namespace qqprism_bridge
{
// The project stores a session reference only. Its external analysis/edits are
// available only when the coordinator still has the corresponding sidecar.
// v1: magic[8], little-endian version u16, length u16, RFC-order UUID[16],
// and little-endian CRC-32 of the first 28 bytes (IEEE, as in zlib).
inline constexpr std::size_t sessionStateSize = 32;
using SessionStateBytes = std::array<std::uint8_t, sessionStateSize>;
enum class SessionStateStatus { ok, empty, invalid, unsupportedVersion };

struct DecodedSession
{
    SessionStateStatus status;
    std::string uuid; // Canonical lowercase dashed UUID on success, otherwise empty.
};

namespace state_detail
{
inline constexpr std::array<std::uint8_t, 8> magic { 'Q', 'P', 'R', 'M', 'R', 'E', 'F', 0 };

inline std::uint32_t checksum(const std::uint8_t* p, std::size_t n) noexcept
{
    std::uint32_t crc = 0xffffffffu;
    for (std::size_t i = 0; i < n; ++i)
    {
        crc ^= p[i];
        for (int bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ ((crc & 1u) ? 0xedb88320u : 0u);
    }
    return crc ^ 0xffffffffu;
}

inline int hexValue(char c) noexcept
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

inline bool separatorBefore(std::size_t byteIndex) noexcept
{
    return byteIndex == 4 || byteIndex == 6 || byteIndex == 8 || byteIndex == 10;
}
}

// At creation, pass e.g. juce::Uuid().toDashedString().toStdString().
// A malformed/zero UUID is rejected so it cannot select a different sidecar.
inline std::optional<SessionStateBytes> encodeSessionState(std::string_view uuid) noexcept
{
    if (uuid.size() != 36)
        return std::nullopt;

    SessionStateBytes bytes {};
    std::copy(state_detail::magic.begin(), state_detail::magic.end(), bytes.begin());
    bytes[8] = 1;
    bytes[10] = static_cast<std::uint8_t>(bytes.size());
    bool nonzero = false;
    std::size_t pos = 0;
    for (std::size_t i = 0; i < 16; ++i)
    {
        if (state_detail::separatorBefore(i) && uuid[pos++] != '-')
            return std::nullopt;
        const auto high = state_detail::hexValue(uuid[pos++]);
        const auto low = state_detail::hexValue(uuid[pos++]);
        if (high < 0 || low < 0)
            return std::nullopt;
        bytes[12 + i] = static_cast<std::uint8_t>((high << 4) | low);
        nonzero |= bytes[12 + i] != 0;
    }
    if (!nonzero)
        return std::nullopt;
    const auto crc = state_detail::checksum(bytes.data(), 28);
    for (unsigned i = 0; i < 4; ++i)
        bytes[28 + i] = static_cast<std::uint8_t>(crc >> (8u * i));
    return bytes;
}

// The caller may continue opening its document on any non-ok result. This
// routine reads at most 32 bytes, performs no I/O and starts no worker.
inline DecodedSession decodeSessionState(const void* data, std::size_t size)
{
    if (size == 0)
        return { SessionStateStatus::empty, {} };
    if (data == nullptr || size < 10)
        return { SessionStateStatus::invalid, {} };
    const auto* p = static_cast<const std::uint8_t*>(data);
    if (!std::equal(state_detail::magic.begin(), state_detail::magic.end(), p))
        return { SessionStateStatus::invalid, {} };
    if (p[8] != 1 || p[9] != 0)
        return { SessionStateStatus::unsupportedVersion, {} };
    if (size != sessionStateSize || p[10] != sessionStateSize || p[11] != 0)
        return { SessionStateStatus::invalid, {} };
    const auto crc = state_detail::checksum(p, 28);
    for (unsigned i = 0; i < 4; ++i)
        if (p[28 + i] != static_cast<std::uint8_t>(crc >> (8u * i)))
            return { SessionStateStatus::invalid, {} };
    if (std::all_of(p + 12, p + 28, [](auto byte) { return byte == 0; }))
        return { SessionStateStatus::invalid, {} };

    constexpr char digits[] = "0123456789abcdef";
    std::string uuid;
    uuid.reserve(36);
    for (std::size_t i = 0; i < 16; ++i)
    {
        if (state_detail::separatorBefore(i))
            uuid.push_back('-');
        uuid.push_back(digits[p[12 + i] >> 4]);
        uuid.push_back(digits[p[12 + i] & 15]);
    }
    return { SessionStateStatus::ok, std::move(uuid) };
}
}
