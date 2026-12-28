#pragma once
#include "ScoreModel.h"
#include "ScoreTransportLink.h"
#include <vector>

namespace qqscore {
struct TempoEntry { double seconds, beat; };
struct MeterEntry { double beat; int numerator, denominator; juce::int64 bar = 1; };

juce::var makeProjectGrid(const ClipTimes&, double sourceLength, const std::vector<TempoEntry>&,
                          const std::vector<MeterEntry>&, const juce::String& origin);
juce::var scoreOnGrid(const juce::var& score, const juce::var& grid);
}
