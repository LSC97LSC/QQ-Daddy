#include "MidiListen.h"
#include <algorithm>
#include <cmath>
#include <mutex>

namespace qqprism_bridge {
using namespace juce;
MidiSchedule::MidiSchedule(const var& score,double start,double length,double dest,double duration) {
    if(!(length>0 && duration>0))return;
    const auto* notes=score["notes"].getArray();
    if(!notes)return;
    struct Note { double start,end; int velocity; };
    std::array<std::vector<Note>,128> byKey;
    for(const auto& n:*notes){
        int key=n["pitch_midi"];
        double begin=std::max(start,(double)n["start_s"]), end=std::min(start+length,(double)n["end_s"]);
        if(!isPositiveAndBelow(key,128)||!(end>begin))continue;
        byKey[key].push_back({dest+(begin-start)*duration/length,dest+(end-start)*duration/length,
                              jlimit(1,127,roundToInt((double)n["volume"]*127.))});
    }
    for(int key=0;key<128;++key){
        auto& seq=byKey[key];
        std::stable_sort(seq.begin(),seq.end(),[](auto a,auto b){return a.start<b.start;});
        for(size_t i=0;i<seq.size();++i){
            const auto& n=seq[i];
            const auto end=i+1<seq.size()?std::min(n.end,seq[i+1].start):n.end;
            if(end<=n.start)continue;
            keys[key].push_back({n.start,key,n.velocity});
            keys[key].push_back({end,key,0});
        }
        edges.insert(edges.end(),keys[key].begin(),keys[key].end());
    }
    std::stable_sort(edges.begin(),edges.end(),[](auto a,auto b){
        if(a.time!=b.time)return a.time<b.time;
        return a.velocity==0 && b.velocity!=0;
    });
}
void MidiSource::preview(int key,float level){
    const ScopedLock guard(lock);
    if(!schedule || !isPositiveAndBelow(key,128))return;
    previewPitch=key;previewVelocity=jlimit(1,127,roundToInt(level*127.f));
    previewUntilMs=Time::getMillisecondCounterHiRes()+190.;++previewSerial;
}
void MidiSource::publish(const void* r,std::unique_ptr<MidiSchedule> next){
    { const ScopedLock guard(lock); region=r; schedule.swap(next);previewUntilMs=0;++generation; }
}
namespace {
struct PublishedSource { String id; std::weak_ptr<MidiSource> source; };
std::vector<PublishedSource> published;
std::mutex registryLock;
}
void announceMidiSource(const String& id,const std::shared_ptr<MidiSource>& src){
    std::lock_guard<std::mutex> guard(registryLock);
    published.erase(std::remove_if(published.begin(),published.end(),[&](const auto& p){
        auto s=p.source.lock();return !s||s==src;
    }),published.end());
    published.push_back({id,src});
}
std::pair<String,std::shared_ptr<MidiSource>> findMidiSource(const String& id){
    std::lock_guard<std::mutex> guard(registryLock);
    std::pair<String,std::shared_ptr<MidiSource>> match;
    for(auto it=published.rbegin();it!=published.rend();++it){
        if(id.isNotEmpty()&&it->id!=id)continue;
        if(auto src=it->source.lock()){
            const ScopedLock guard(src->lock);
            if(!src->schedule)continue;
            if(match.second)return {}; // Duplicate open copies require a new explicit pairing.
            match={it->id,src};
            if(id.isEmpty())break; // The user explicitly selected the most recently armed source.
        }
    }
    return match;
}
void MidiSender::note(MidiBuffer& out,int offset,int key,int velocity){
    if(!velocity&&!held[key])return;
    out.addEvent(velocity?MidiMessage::noteOn(1,key,(uint8)velocity):MidiMessage::noteOff(1,key),offset);
    held.set(key,velocity!=0);
}
void MidiSender::silence(MidiBuffer& out){
    if(held.any())for(int k=0;k<128;++k)if(held[k])note(out,0,k,0);
    source=nullptr;previewKey=-1;remaining=0;
}
void MidiSender::render(MidiBuffer& out,const MidiSource* src,const AudioPlayHead::PositionInfo& pos,double rate,int frames){
    if(frames<=0)return;
    auto frame=pos.getTimeInSamples();
    if(!frame && rate>0)if(auto seconds=pos.getTimeInSeconds())frame=std::llround(*seconds*rate);
    if(!src || !(rate>0)){silence(out);return;}
    const ScopedTryLock guard(src->lock);
    if(!guard.isLocked() || !src->schedule){silence(out);return;}
    if(!pos.getIsPlaying()){
        if(source)silence(out);
        if(previewSource!=src){silence(out);lastPreview=0;previewSource=src;}
        if(lastPreview!=src->previewSerial){
            lastPreview=src->previewSerial;
            const double left=src->previewUntilMs-Time::getMillisecondCounterHiRes();
            if(left>0){
                silence(out);previewKey=src->previewPitch;remaining=jmax(1,roundToInt(left*.001*rate));
                note(out,0,previewKey,src->previewVelocity);
            }
        }
        if(previewKey>=0){
            if(remaining<frames){note(out,jmax(0,remaining),previewKey,0);previewKey=-1;}
            else remaining-=frames;
        }
        return;
    }
    if(!frame){silence(out);return;}
    if(previewKey>=0)silence(out);
    previewSource=src;lastPreview=src->previewSerial;
    const auto& seq=*src->schedule;
    const auto at=[&](const MidiSchedule::Edge& e){return (int64)std::llround(e.time*rate);};
    // An edge rounded onto the first frame belongs to this block, including after a seek.
    auto first=[&](const auto& edges){return std::lower_bound(edges.begin(),edges.end(),*frame,
        [&](const auto& edge,int64 sample){return at(edge)<sample;});};
    if(source!=src || expected!=*frame || generation!=src->generation || lastRate!=rate){
        silence(out);
        for(int k=0;k<128;++k){
            const auto& row=seq.keys[k];
            auto it=first(row);
            if(it!=row.begin() && (it==row.end() || at(*it)!=*frame)){
                const auto& prior=*std::prev(it);
                if(prior.velocity)note(out,0,k,prior.velocity);
            }
        }
    }
    for(auto it=first(seq.edges);it!=seq.edges.end();++it){
        auto offset=at(*it)-*frame;
        if(offset>=frames)break;
        note(out,(int)offset,it->key,it->velocity);
    }
    source=src;generation=src->generation;lastRate=rate;expected=*frame+frames;
}
}
