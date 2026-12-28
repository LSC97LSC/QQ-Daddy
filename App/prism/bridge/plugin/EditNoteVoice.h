#pragma once
#include "PrismPiano.h"

namespace qqscore {
// Gestures publish on the message thread. The audio thread owns both sounding voices.
class EditNoteVoice {
public:
    unsigned trigger(int pitch, float velocity, float gain) {
        const juce::SpinLock::ScopedLockType guard(lock);
        pending = {pitch, velocity, gain, 0};
        queued = true;
        return ++ticket;
    }
    bool withdraw(unsigned id) {
        const juce::SpinLock::ScopedLockType guard(lock);
        if (!queued || ticket != id) return false;
        queued = false;
        return true;
    }
    void render(juce::AudioBuffer<float>& out, int first, int count, double rate) noexcept {
        if (rate <= 0 || count <= 0) return;
        {
            const juce::SpinLock::ScopedTryLockType guard(lock);
            if (guard.isLocked() && queued) {
                tail = active;
                tailEnd = juce::jmin(keyLength, tail.time);
                active = pending;
                queued = false;
            }
        }
        mix(active, keyLength, out, first, count, rate);
        mix(tail, tailEnd, out, first, count, rate);
    }
private:
    struct Voice { int pitch = 0; float velocity = 0, gain = 0; double time = 0; };
    static constexpr double keyLength = .24;
    void mix(Voice& v,double end,juce::AudioBuffer<float>& out,int first,int count,double rate) noexcept {
        if (v.gain <= 0 || v.time >= end + GuidePiano::releaseDuration(rate)) return;
        piano.addNote(out, first, count, rate, v.time, 0., end, v.pitch, v.velocity, v.gain);
        v.time += count/rate;
    }
    GuidePiano piano;
    juce::SpinLock lock;
    unsigned ticket = 0;
    bool queued = false;
    Voice pending, active, tail;
    double tailEnd = 0;
};
}
