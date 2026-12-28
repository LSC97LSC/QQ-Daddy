#pragma once
#include "PrismPiano.h"
#include <juce_audio_basics/juce_audio_basics.h>
#include <algorithm>
#include <array>
#include <limits>
#include <vector>

namespace qqscore {
class MonitorNotes {
public:
    explicit MonitorNotes(const juce::var& score) {
        if(auto* notes=score["notes"].getArray()){
            events.reserve(notes->size());
            for(const auto& n:*notes)events.push_back({n["start_s"],n["end_s"],n["pitch_midi"],(float)n["volume"]});
            std::stable_sort(events.begin(),events.end(),[](const Event& a,const Event& b){return a.start<b.start;});
            // A new strike of the same key releases the preceding voice.
            std::array<double,128> nextStrike;nextStrike.fill(std::numeric_limits<double>::infinity());
            for(auto it=events.rbegin();it!=events.rend();++it){
                it->end=std::min(it->end,nextStrike[(size_t)it->pitch]);nextStrike[(size_t)it->pitch]=it->start;
            }
            double end=-1.;for(const auto& n:events){end=std::max(end,n.end);lastEnds.push_back(end);}
        }
    }
    void add(const GuidePiano& piano, juce::AudioBuffer<float>& output, int offset, int count, double rate, double sourceTime, float gain, double speed=1.)const noexcept {
        if(gain<=0||rate<=0||speed<=0)return;
        const auto release=GuidePiano::releaseDuration(rate)*speed;
        auto first=static_cast<size_t>(std::upper_bound(lastEnds.begin(),lastEnds.end(),sourceTime-release)-lastEnds.begin());
        double limit=sourceTime+speed*count/rate;
        for(size_t i=first;i<events.size()&&events[i].start<limit;++i){
            const auto& n=events[i];
            if(n.end+release>sourceTime)piano.addNote(output,offset,count,rate,sourceTime,n.start,n.end,n.pitch,n.velocity,gain,speed);
        }
    }
private:
    struct Event{double start,end;int pitch;float velocity;};
    std::vector<Event> events;
    std::vector<double> lastEnds;
};
}
