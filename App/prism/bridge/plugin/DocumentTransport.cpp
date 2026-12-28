#include "DocumentTransport.h"
#include "Plugin.h"
#include "MonitorState.h"
#include <cmath>

namespace qqprism_bridge {
using namespace juce;
using qqscore::ClipTimes;

DocumentTransport::~DocumentTransport(){
    stopTimer();
    for(auto& e:endpoints)document.clearMonitor(e.second.host.get());
}
void DocumentTransport::modelChanged() {
    dirty=true;
    if(!isTimerRunning())startTimerHz(30);
}
void DocumentTransport::removing(ARAPlaybackRegion* region){
    document.clearMonitor(nullptr,region);
    for(auto it=selections.begin();it!=selections.end();){
        if(it->second==region)it=selections.erase(it);else ++it;
    }
    clips.erase(region);
    modelChanged();
}
void DocumentTransport::focus(const void* panel,ARAPlaybackRegion* selected){
    if(selected)selections[panel]=selected;else selections.erase(panel);
}

void DocumentTransport::rebuild() {
    if(!dirty||document.isEditing)return;
    dirty=false;
    auto previous=std::move(clips);
    clips.clear();
    for(auto& entry:endpoints)entry.second.clips.clear();
    auto* model=document.getDocument();
    if(!model)return;
    auto* controller=model->getDocumentController()->getHostPlaybackController();
    for(auto* sequence:model->getRegionSequences())for(auto* region:sequence->getPlaybackRegions()){
        auto score=document.scoreFor(*region);
        if(!score.isObject())continue;
        ClipTimes c{region->getStartInAudioModificationTime(),region->isTimestretchEnabled()?
            region->getDurationInAudioModificationTime():region->getDurationInPlaybackTime(),
            region->getStartInPlaybackTime(),region->getDurationInPlaybackTime()};
        // QQ does not advertise tempo-reflecting warp. A nonlinear map cannot be
        // inferred from the start and duration supplied for a linear region.
        if(region->isTimeStretchReflectingTempo())c.sourceDuration=0;
        const auto old=previous.find(region);
        const bool same=old!=previous.end()&&old->second.clip.sourceStart==c.sourceStart
            &&old->second.clip.sourceDuration==c.sourceDuration&&old->second.clip.projectStart==c.projectStart
            &&old->second.clip.projectDuration==c.projectDuration;
        // Rebuilding after an unrelated edit should not interrupt an active audition.
        Occurrence occurrence{region,c,same?old->second.binding:nextBinding++};
        clips.emplace(region,occurrence);
        if(!controller)continue;
        const auto id=score["id"].toString();
        auto path=score["file"].toString();
        File file=File::isAbsolutePath(path)?File(path):File();
        if(!file.existsAsFile())file=File();
        auto& entry=endpoints[id];
        if(!entry.host||entry.file!=file){
            if(entry.host)document.clearMonitor(entry.host.get());
            entry.file=file;
            entry.host=std::make_unique<qqscore::ScoreTransportHost>(id,file);
        }
        entry.clips.push_back(occurrence);
    }
    for(auto it=endpoints.begin();it!=endpoints.end();){
        if(!it->second.clips.empty()){++it;continue;}
        document.clearMonitor(it->second.host.get());it=endpoints.erase(it);
    }
}
bool DocumentTransport::contains(ARAPlaybackRegion* region) const {
    return region && clips.find(region)!=clips.end();
}
bool DocumentTransport::hasLiveScore(ARAPlaybackRegion* region){
    if(document.isEditing||!region)return false;
    rebuild();
    return contains(region);
}
const DocumentTransport::Occurrence* DocumentTransport::activeClip(const Endpoint& endpoint,std::optional<double> project) const{
    if(endpoint.clips.size()==1)return &endpoint.clips.front();
    const Occurrence* choice=nullptr;
    for(auto& clip:endpoint.clips)for(auto& selected:selections){
        if(selected.second!=clip.region)continue;
        if(choice&&choice!=&clip)return nullptr;
        choice=&clip;
    }
    if(choice||!project)return choice;
    for(auto& clip:endpoint.clips){
        // Intervals are half-open here so abutting repeats select the later event.
        if(*project<clip.clip.projectStart||*project>=clip.clip.projectStart+clip.clip.projectDuration)continue;
        if(choice)return nullptr;
        choice=&clip;
    }
    return choice;
}
std::optional<double> DocumentTransport::projectPosition(){
    const auto& t=*document.transport;
    const auto block=t.blocks.load(std::memory_order_acquire);
    const bool valid=t.valid.load(std::memory_order_acquire);
    const double real=t.seconds.load(std::memory_order_relaxed);
    if(pending){
        // Some hosts suspend the renderer while stopped. Keep the requested
        // location until the first fresh transport context arrives. A delayed
        // pre-seek block must not briefly move the UI back to the old location.
        if(valid&&block!=pending->block){
            auto elapsed=Time::getMillisecondCounter()-pending->time;
            bool arrived=std::abs(real-pending->project)<.025;
            bool stationaryMove=!t.playing.load() && std::abs(real-pending->oldPosition)>.00001;
            if(arrived||stationaryMove||elapsed>250)pending.reset();
        }
        if(pending)return pending->project;
    }
    return valid?std::optional<double>(real):std::nullopt;
}
std::optional<double> DocumentTransport::seek(ARAPlaybackRegion* region,double source){
    if(document.isEditing||!region)return {};
    rebuild();
    if(!contains(region))return {};
    const auto clip=clips.at(region).clip;
    auto project=clip.projectForSeek(source);
    auto* controller=document.getDocument()->getDocumentController()->getHostPlaybackController();
    if(!project||!controller)return {};
    auto& transport=*document.transport;
    pending=PendingSeek{*project,transport.seconds.load(),transport.blocks.load(),Time::getMillisecondCounter()};
    controller->requestSetPlaybackPosition(*project);
    return clip.sourceAt(*project);
}
std::optional<double> DocumentTransport::position(ARAPlaybackRegion* region){
    if(document.isEditing||!region)return {};
    rebuild();
    if(!contains(region))return {};
    auto project=projectPosition();
    return project?clips.at(region).clip.sourceAt(*project):std::nullopt;
}
void DocumentTransport::timerCallback(){
    if(document.isEditing)return;
    rebuild();
    if(endpoints.empty()){stopTimer();return;}
    auto project=projectPosition();
    const bool playing=document.transport->playing.load();
    struct Command { String score; ARAPlaybackRegion* region; qqscore::TransportRequest request; uint64 binding; };
    std::vector<Command> commands;
    for(auto& entry:endpoints){
        auto& endpoint=entry.second;
        auto* active=activeClip(endpoint,project);
        const auto clip=active?active->clip:ClipTimes{};
        auto source=project?clip.sourceAt(*project):std::nullopt;
        auto request=endpoint.host->exchange(active?active->binding:0,clip,source,playing);
        if(request.releaseMonitor)document.clearMonitor(endpoint.host.get());
        if(active&&(request.seek||request.play||request.monitor))
            commands.push_back({entry.first,active->region,request,active->binding});
    }
    // Host calls may re-enter editing and rebuild the document. Finish traversing
    // our routing table before making any requests into the host.
    for(auto& [score,region,request,binding]:commands){
        if(document.isEditing)break;
        rebuild();
        auto it=endpoints.find(score);
        if(it==endpoints.end())continue;
        auto* active=activeClip(it->second,projectPosition());
        if(!active||active->region!=region||active->binding!=binding)continue;
        if(request.monitor){
            auto* owner=it->second.host.get();
            auto m=*request.monitor;
            auto result=document.setMonitor(owner,region,m.original,m.piano,m.reference);
            if(result.failed())document.clearMonitor(owner);
            owner->monitorResult(m.revision,result);
        }
        if(request.seek)seek(region,*request.seek);
        if(request.play){
            auto* host=document.getDocument()->getDocumentController()->getHostPlaybackController();
            if(host){if(*request.play)host->requestStartPlayback();else host->requestStopPlayback();}
        }
    }
}
void Document::transportModelChanged(){grids.clear();if(scoreTransport)scoreTransport->modelChanged();}
void Document::setTransportSelection(const void* panel,ARAPlaybackRegion* region){scoreTransport->focus(panel,region);}
std::optional<double> Document::seekScore(ARAPlaybackRegion* region,double source){return scoreTransport->seek(region,source);}
std::optional<double> Document::scorePosition(ARAPlaybackRegion* region){return scoreTransport->position(region);}
void Document::doUpdateMusicalContextContent(ARAMusicalContext*,ARAContentUpdateScopes){grids.clear();}
void Document::didAddPlaybackRegionToRegionSequence(ARARegionSequence*,ARAPlaybackRegion*){checkCopyRegions=true;transportModelChanged();}
void Document::willRemovePlaybackRegionFromRegionSequence(ARARegionSequence*,ARAPlaybackRegion* region){if(midiRegion==region)setMidiRegion(nullptr,false);grids.erase(region);if(scoreTransport)scoreTransport->removing(region);}
void Document::didUpdatePlaybackRegionProperties(ARAPlaybackRegion* region){transportModelChanged();if(midiRegion==region)setMidiRegion(region,midiReference);}
}
