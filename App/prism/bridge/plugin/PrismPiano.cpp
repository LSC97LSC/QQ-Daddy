#include "PrismPiano.h"
#include <algorithm>
#include <array>
#include <cmath>

namespace qqscore {
void GuidePiano::addNote(juce::AudioBuffer<float>& output, int destination, int count,
                         double rate, double sourceTime, double start, double end,
                         int pitch, float velocity, float gain, double speed) const noexcept {
    if (count <= 0 || rate <= 0 || speed <= 0 || end <= start || velocity <= 0 || gain <= 0)
        return;
    const double firstTime = (sourceTime - start) / speed;
    const double keyOff = (end - start) / speed;
    const int first = (int) juce::jlimit(0., (double)count, std::ceil(-firstTime * rate));
    const int last = (int) juce::jlimit(0., (double)count, std::ceil((keyOff + releaseDuration(rate) - firstTime) * rate));
    if (last <= first) return;
    const double age = std::max(0., firstTime + first / rate);
    const double hz = 440. * std::exp2((pitch - 69.) / 12.);
    constexpr std::array<double,7> partials { 1., .48, .24, .14, .088, .05, .033 };
    struct Partial { double phaseSin, phaseCos, stepSin, stepCos, strength, decay; };
    std::array<Partial,partials.size()> voices{};
    size_t total = 0;
    for (size_t i = 0; i < partials.size(); ++i) {
        const double n = (double)i + 1.;
        const double frequency = hz * n * std::sqrt(1. + .000035 * (n * n - 1.));
        if (frequency > rate * .47) break;
        const double omega = juce::MathConstants<double>::twoPi * frequency;
        const double decay = .62 + .31 * n + .13 * n * n + hz / 3500.;
        const double level = partials[i] * std::pow(.35 + .65 * velocity, .35 * i) * std::exp(-age * decay);
        voices[total++] = { std::sin(age*omega), std::cos(age*omega), std::sin(omega/rate),
                            std::cos(omega/rate), level, std::exp(-decay/rate) };
    }
    const double level = .23 * gain * velocity;
    for (int i = first; i < last; ++i) {
        const double t = firstTime + i / rate;
        const double attack = juce::jlimit(0.,1.,t / .004);
        const double release = juce::jlimit(0.,1.,1. - (t - keyOff) / releaseDuration(rate));
        double sum = 0;
        for (size_t j = 0; j < total; ++j) {
            auto& v = voices[j];
            sum += v.phaseSin * v.strength;
            const double nextSin = v.phaseSin * v.stepCos + v.phaseCos * v.stepSin;
            v.phaseCos = v.phaseCos * v.stepCos - v.phaseSin * v.stepSin;
            v.phaseSin = nextSin;
            v.strength *= v.decay;
        }
        const auto sample = (float)(level * attack * release * release * sum);
        for (int ch = 0; ch < output.getNumChannels(); ++ch)
            output.addSample(ch,destination+i,sample);
    }
}
}
