#include "Plugin.h"
#include "ScoreModel.h"
#include "MonitorState.h"
#include "DocumentTransport.h"
#include "ProjectGrid.h"
#include <cmath>

namespace qqprism_bridge {
using namespace juce;
static String key(ARAPlaybackRegion& r){return String::fromUTF8(r.getAudioModification()->getPersistentID().c_str());}

void Document::setMidiRegion(ARAPlaybackRegion* region,bool reference){
    auto sheet=region?scoreFor(*region):var{};
    sheet=reference?qqscore::prismReferenceScore(sheet):qqscore::scoreWithLocks(sheet);
    midiRegion=sheet.isObject()?region:nullptr;
    midiReference=reference;
    if(!midiRegion){midiSource->publish(nullptr,{});return;}
    midiSource->publish(region,std::make_unique<MidiSchedule>(sheet,region->getStartInAudioModificationTime(),
        region->getDurationInAudioModificationTime(),region->getStartInPlaybackTime(),region->getDurationInPlaybackTime()));
    announceMidiSource(sessionId,midiSource);
}
void Document::clearMonitor(const void* owner,ARAPlaybackRegion* region){
    const auto current=std::atomic_load(&renderModel->audition);
    if(!current)return;
    std::shared_ptr<MonitorMap> next;
    for(const auto& entry:*current){
        if((!region || entry.first==region) && (!owner || entry.second->owner==owner)){
            if(!next)next=std::make_shared<MonitorMap>(*current);
            next->erase(entry.first);
        }
    }
    if (next) {
        std::atomic_store(&renderModel->audition,std::shared_ptr<const MonitorMap>(next->empty()?nullptr:next));
        if (!isEditing) for (const auto& entry : *current)
            if (!next->count(entry.first))
                entry.second->region->notifyContentChanged(ARAContentUpdateScopes::samplesAreAffected(),true);
    }
}
Result Document::setMonitor(const void* owner,ARAPlaybackRegion* region,float dry,float guide,bool reference){
    if(!std::isfinite(dry)||!std::isfinite(guide)||dry<0||guide<0||dry>2||guide>2)return Result::fail("Invalid monitor level");
    if(!region){clearMonitor(owner);return Result::ok();}
    if(isEditing)return Result::fail("The audio event is changing.");
    if(!scoreTransport||!scoreTransport->hasLiveScore(region))return Result::fail("The selected audio event is no longer available.");
    auto sheet=scoreFor(*region);
    if(!sheet.isObject())return Result::fail("The event has no score.");
    if(dry==1.f&&guide==0.f){clearMonitor(nullptr,region);return Result::ok();}
    if(guide>0&&!monitorPiano)monitorPiano=std::make_shared<qqscore::GuidePiano>();
    auto current=std::atomic_load(&renderModel->audition);
    std::shared_ptr<const MonitorState> old;
    if(current)if(auto item=current->find(region);item!=current->end())old=item->second;
    const auto revision=sheet["revision"].toString();
    const auto notes = reference ? qqscore::prismNotes(sheet) : sheet["notes"];
    const bool sameNotes = old && old->reference == reference && old->sourceNotes.getArray() == notes.getArray();
    if(old && sameNotes && old->owner==owner && old->revision==revision && old->dry==dry && old->guide==guide)
        return Result::ok();
    if(guide>0) {
        sheet=reference?qqscore::prismReferenceScore(sheet):qqscore::scoreWithLocks(sheet);
        if(!sheet.isObject())return Result::fail("The selected score is unavailable.");
    }
    auto next=std::make_shared<MonitorState>();next->reference=reference;
    next->owner=owner;next->region=region;next->revision=revision;next->dry=dry;next->guide=guide;next->piano=monitorPiano;
    next->sourceNotes = notes;
    if(guide>0) next->notes = sameNotes && old->notes && old->revision==revision
        ? old->notes : std::make_shared<const qqscore::MonitorNotes>(sheet);
    auto tracks=current?std::make_shared<MonitorMap>(*current):std::make_shared<MonitorMap>();
    (*tracks)[region]=next;
    std::atomic_store(&renderModel->audition,std::shared_ptr<const MonitorMap>(tracks));
    if (!old || old->dry!=dry || old->guide!=guide || old->notes!=next->notes)
        region->notifyContentChanged(ARAContentUpdateScopes::samplesAreAffected(),true);
    return Result::ok();
}
void Document::refreshMonitorFor(ARAPlaybackRegion& r){
    const auto tracks=std::atomic_load(&renderModel->audition);
    if(!tracks)return;
    auto it=tracks->find(&r);if(it==tracks->end())return;
    const auto& m=it->second;
    if(setMonitor(m->owner,&r,m->dry,m->guide,m->reference).failed())clearMonitor(m->owner,&r);
}

void Document::publishScoreChange(ARAPlaybackRegion& region){
    getDocument()->getDocumentController()->notifyDocumentDataChanged();
    region.getAudioModification()->notifyContentChanged(ARAContentUpdateScopes::notesAreAffected(),true);
    for(auto* instance:region.getAudioModification()->getPlaybackRegions()){
        refreshMonitorFor(*instance);
        if(midiRegion==instance)setMidiRegion(instance,midiReference);
        instance->notifyContentChanged(ARAContentUpdateScopes::notesAreAffected(),true);
    }
}

var Document::scoreFor(ARAPlaybackRegion& r) {
    auto found=scores.find(key(r));return found==scores.end()?var():found->second;
}
void Document::refreshScoreFile(ARAPlaybackRegion& r) {
    auto k=key(r);auto it=scores.find(k);if(it==scores.end())return;
    auto path=it->second["file"].toString();if(!File::isAbsolutePath(path))return;
    File f(path);if(!f.existsAsFile()||scoreStamps[k]==f.getLastModificationTime())return;
    auto disk=qqscore::read(f);scoreStamps[k]=f.getLastModificationTime();
    if(disk.isObject()&&disk["id"].toString()==it->second["id"].toString()&&disk["revision"].toString()!=it->second["revision"].toString()){
        disk.getDynamicObject()->setProperty("file",path);it->second=disk;publishScoreChange(r);
    }
}
std::shared_ptr<qqscore::ScoreHistory> Document::historyFor(ARAPlaybackRegion& region) {
    auto score = scoreFor(region);
    if (!score.isObject()) return {};
    auto& history = sessionHistories[key(region)];
    if (!history) history = std::make_shared<qqscore::ScoreHistory>();
    if (history->revision != score["revision"].toString() || history->scoreId != score["id"].toString())
        history->advance(qqscore::NoteEdit::replace, {}, score);
    return history;
}
// A clone gets its own revision, editable score and undo history. Content-addressed
// pitch/profile files and source audio can still be read from their existing location.
static var forkScore(const var& source) {
    auto copy = source.clone();
    auto* obj = copy.getDynamicObject();
    const auto id = Uuid().toDashedString();
    obj->setProperty("id", id);
    obj->setProperty("revision", Uuid().toDashedString());
    const auto original = source["file"].toString();
    obj->removeProperty("file");
    if (File::isAbsolutePath(original) && File(original).existsAsFile()) {
        const auto file = File(original).getSiblingFile("Copy-" + id + ".qqscore");
        obj->setProperty("file", file.getFullPathName());
        if (qqscore::saveRevision(file, copy, {}).failed())
            obj->removeProperty("file");
    }
    return copy;
}

ARAAudioModification* Document::doCreateAudioModification(ARAAudioSource* source,
        ARA::ARAAudioModificationHostRef ref, const ARAAudioModification* original) {
    auto* created = ARADocumentControllerSpecialisation::doCreateAudioModification(source, ref, original);
    if (original) {
        // The host supplies the new persistent ID after construction.
        auto parent = scores.find(String::fromUTF8(original->getPersistentID().c_str()));
        if (parent != scores.end()) pendingCopies.emplace(created, parent->second);
        else if (auto it = pendingCopies.find(original); it != pendingCopies.end())
            pendingCopies.emplace(created, it->second);
    }
    return created;
}

static String sequenceName(ARAPlaybackRegion& region) {
    auto* sequence = region.getRegionSequence();
    return sequence && sequence->getName() ? String::fromUTF8(sequence->getName()) : String();
}

static bool sameCubaseCopyFamily(const String& first, const String& second) {
    auto family = first.upToLastOccurrenceOf(".", false, false);
    auto suffix = first.fromLastOccurrenceOf(".", false, false);
    auto other = second.fromLastOccurrenceOf(".", false, false);
    return family.length() == 36 && family.removeCharacters("-").length() == 32 &&
           family.removeCharacters("-").containsOnly("0123456789abcdefABCDEF") &&
           second.startsWith(family + ".") && first != second &&
           suffix.isNotEmpty() && other.isNotEmpty() && suffix.containsOnly("0123456789") &&
           other.containsOnly("0123456789") && other == second.substring(family.length()+1);
}

void Document::finishScoreCopies() {
    bool changed = false;
    for (const auto& [mod, parent] : pendingCopies) {
        const auto id = String::fromUTF8(mod->getPersistentID().c_str());
        if (id.isNotEmpty() && !scores.count(id)) {
            scores.emplace(id, forkScore(parent));
            changed = true;
        }
    }
    pendingCopies.clear();
    if (checkCopyRegions && !scores.empty()) {
        // Cubase can reopen an old duplicate without a clone callback. Require a
        // unique parent modification on the exact source, track and source range.
        for (auto* sequence : getDocument()->getRegionSequences())
            for (auto* region : sequence->getPlaybackRegions()) {
                auto target = key(*region);
                auto name = sequenceName(*region);
                if (scores.count(target) || !name.endsWith(" (D)")) continue;
                auto parentName = name.dropLastCharacters(4);
                auto* source = region->getAudioModification()->getAudioSource();
                String parentId;
                bool ambiguous = false;
                for (auto* mod : source->getAudioModifications()) {
                    auto donor = String::fromUTF8(mod->getPersistentID().c_str());
                    if (!sameCubaseCopyFamily(donor, target)) continue;
                    for (auto* item : mod->getPlaybackRegions()) {
                        auto* other = static_cast<ARAPlaybackRegion*>(item);
                        if (sequenceName(*other) != parentName ||
                            other->getStartInAudioModificationTime() != region->getStartInAudioModificationTime() ||
                            other->getDurationInAudioModificationTime() != region->getDurationInAudioModificationTime())
                            continue;
                        if (parentId.isNotEmpty() && parentId != donor) ambiguous = true;
                        parentId = donor;
                    }
                }
                if (auto it = scores.find(parentId); !ambiguous && it != scores.end()) {
                    scores.emplace(target, forkScore(it->second));
                    changed = true;
                }
            }
    }
    checkCopyRegions = false;
    if (changed) {
        transportModelChanged();
        getDocument()->getDocumentController()->notifyDocumentDataChanged();
    }
}

void Document::willDestroyAudioModification(ARAAudioModification* modification) {
    pendingCopies.erase(modification);
    sessionHistories.erase(String::fromUTF8(modification->getPersistentID().c_str()));
}

Result Document::editScore(ARAPlaybackRegion& r,const var& edited,const String& previous,qqscore::PreparedScore* prepared,qqscore::NoteEdit action,bool reference){
    auto& current=scores[key(r)];
    if(!qqscore::valid(edited)||current["id"].toString()!=edited["id"].toString()||current["revision"].toString()!=previous)
        return Result::fail("The score changed. Reload before editing.");
    auto history = historyFor(r);
    const auto takeKey=reference?qqscore::prismEditKey(current):String{};
    if (!history || !history->stackFor(takeKey).canApply(action)) return Result::fail("No matching edit history.");
    auto path=current["file"].toString();
    if(prepared || (File::isAbsolutePath(path)&&File(path).existsAsFile())){
        auto* cache=action==qqscore::NoteEdit::replace?nullptr:&noteFileCache;
        auto saved=qqscore::saveRevision(File(path),edited,previous,prepared,cache);if(saved.failed())return saved;
        scoreStamps[key(r)]=File(path).getLastModificationTime();
    }
    history->advance(action,current,edited,takeKey,reference?qqscore::prismNotes(current):var{});
    current=edited;publishScoreChange(r);
    return Result::ok();
}
var Document::projectGrid(ARAPlaybackRegion& region,double duration){
    if(auto it=grids.find(&region);it!=grids.end())return it->second;
    const qqscore::ClipTimes clip{region.getStartInAudioModificationTime(),region.getDurationInAudioModificationTime(),
                                   region.getStartInPlaybackTime(),region.getDurationInPlaybackTime()};
    std::vector<qqscore::TempoEntry> tempos;
    std::vector<qqscore::MeterEntry> signatures;
    if(auto* sequence=region.getRegionSequence())if(auto* context=sequence->getMusicalContext()){
        {
            ARA::PlugIn::HostContentReader<ARA::kARAContentTypeTempoEntries> reader(context);
            if(reader.getEventCount()<=99998)for(const auto row:reader)tempos.push_back({row.timePosition,row.quarterPosition});
        }
        {
            ARA::PlugIn::HostContentReader<ARA::kARAContentTypeBarSignatures> reader(context);
            if(reader.getEventCount()<=100000)for(const auto row:reader)signatures.push_back({row.position,row.numerator,row.denominator});
        }
    }
    String origin="ara-musical-context";
    if(tempos.size()<2){
        // This snapshot is a local constant-tempo fallback. A missing PPQ must never invent a project phase.
        if(!transport->valid.load(std::memory_order_acquire)||!transport->hasPpq.load())return {};
        const auto bpm=transport->bpm.load(), seconds=transport->seconds.load(), beat=transport->ppq.load();
        if(!(bpm>0)||!std::isfinite(beat)||!std::isfinite(seconds))return {};
        tempos={{seconds,beat},{seconds+60./bpm,beat+1.}};origin="transport-snapshot";
    }
    if(signatures.empty()){
        const auto numerator=transport->numerator.load(),denominator=transport->denominator.load();
        if(numerator<=0||denominator<=0)return {};
        const auto beat=transport->hasBarStart.load()?transport->barStart.load():0.;
        auto bar=transport->barCount.load();
        if(bar<0)bar=roundToInt(beat*denominator/(4.*numerator));
        signatures.push_back({beat,numerator,denominator,bar+1});
    }
    auto grid=qqscore::makeProjectGrid(clip,duration,tempos,signatures,origin);
    if(grid.isObject())grids[&region]=grid;
    return grid;
}
var Document::scoreForView(ARAPlaybackRegion& region){
    auto score=scoreFor(region);
    if(!score.isObject())return {};
    return qqscore::scoreOnGrid(score,projectGrid(region,score["duration"]));
}
Result Document::acceptAnalysis(ARAPlaybackRegion& region,const RegionBinding& b,const SessionPaths& paths){
    if(scoreFor(region).isObject())return Result::ok();
    auto score=qqscore::read(paths.scoreFile);
    if(!score.isObject())return Result::fail("The independent analyzer did not produce a readable QQ score.");
    const double expected=b.sourceFrames/b.sampleRate;
    if(std::abs((double)score["duration"]-expected)>std::max(.005,1./b.sampleRate))
        return Result::fail("The analysed duration does not match the event's ARA audio source.");
    const auto previous=score["revision"].toString();
    score=qqscore::scoreOnGrid(score,projectGrid(region,expected));
    auto* obj=score.getDynamicObject();
    obj->setProperty("file",paths.scoreFile.getFullPathName());obj->setProperty("audio",paths.wavFile.getFullPathName());
    if(b.regionName.isNotEmpty())obj->setProperty("title",b.regionName);
    obj->setProperty("revision",Uuid().toDashedString());
    auto result=qqscore::saveRevision(paths.scoreFile,score,previous);
    if(result.failed())return result;
    scores[key(region)]=score;scoreStamps[key(region)]=paths.scoreFile.getLastModificationTime();
    transportModelChanged();
    publishScoreChange(region);
    return Result::ok();
}
Result Document::recoverScore(ARAPlaybackRegion& region,const SessionPaths& paths,var previous){
    // Rebuild missing side files only on an explicit open. Project notes are authoritative.
    auto score=qqscore::scoreOnGrid(previous,projectGrid(region,previous["duration"])).clone();
    auto* object=score.getDynamicObject();
    object->setProperty("file",paths.scoreFile.getFullPathName());
    object->setProperty("audio",paths.wavFile.getFullPathName());
    object->setProperty("revision",Uuid().toDashedString());
    const auto result=qqscore::saveRevision(paths.scoreFile,score,{});
    if(result.failed())return result;
    scores[key(region)]=score;scoreStamps[key(region)]=paths.scoreFile.getLastModificationTime();
    transportModelChanged();publishScoreChange(region);
    return Result::ok();
}

void Document::setViewOptions(bool follow, bool maximize) {
    if (followsCursor == follow && autoMaximizes == maximize) return;
    followsCursor = follow;
    autoMaximizes = maximize;
    getDocument()->getDocumentController()->notifyDocumentDataChanged();
}

bool Document::doStoreObjectsToStream(ARAOutputStream& output,const ARAStoreObjectsFilter* filter){
    auto prefix=encodeSessionState(sessionId.toStdString());
    if(!prefix||!output.write(prefix->data(),prefix->size()))return false;
    const bool storeOptions = (!filter || filter->shouldStoreDocumentData()) && (followsCursor || autoMaximizes);
    if(scores.empty() && !storeOptions)return true;
    var root(new DynamicObject());auto* obj=root.getDynamicObject();obj->setProperty("format","qq-project-scores-1");
    var rows{Array<var>()};
    auto add=[&](const String& id,const var& score){
        var row(new DynamicObject());auto* data=row.getDynamicObject();data->setProperty("modification",id);
        data->setProperty("score",score);rows.getArray()->add(row);
    };
    if(filter){
        for(const auto* mod:filter->getAudioModificationsToStore()){
            const auto id=String::fromUTF8(mod->getPersistentID().c_str());
            if(auto it=scores.find(id);it!=scores.end())add(id,it->second);
        }
    }else for(const auto& entry:scores)add(entry.first,entry.second);
    if(rows.getArray()->isEmpty() && !storeOptions)return true;
    if (storeOptions) {
        obj->setProperty("followCursor", followsCursor);
        obj->setProperty("autoMaximize", autoMaximizes);
    }
    obj->setProperty("regions",rows);
    const auto json=JSON::toString(root,true);const auto bytes=json.getNumBytesAsUTF8();
    const auto* data=json.toRawUTF8();
    if(bytes<=32*1024*1024){
        const auto hash=SHA256(data,bytes).getRawData();
        return output.write("QQSCORE1",8)&&output.write(hash.getData(),32)&&output.write(data,bytes);
    }
    // Multiple long analysed events can exceed the legacy plain-JSON limit. Preserve all data losslessly.
    if(bytes>256*1024*1024)return false;
    MemoryOutputStream packed;
    {GZIPCompressorOutputStream zip(packed,3,GZIPCompressorOutputStream::windowBitsGZIP);
     if(!zip.write(data,bytes))return false;}
    if(packed.getDataSize()>128*1024*1024)return false;
    auto hash=SHA256(packed.getData(),packed.getDataSize()).getRawData();
    return output.write("QQSCOREZ",8)&&output.writeInt((int)bytes)&&output.write(hash.getData(),32)
        &&output.write(packed.getData(),packed.getDataSize());
}
bool Document::doRestoreObjectsFromStream(ARAInputStream& input,const ARARestoreObjectsFilter* filter){
    const bool whole=!filter||filter->shouldRestoreDocumentData();
    SessionStateBytes bytes{};const auto total=input.getTotalLength();
    if(total<(int64)bytes.size()||input.read(bytes.data(),(int)bytes.size())!=(int)bytes.size())return true;
    auto id=decodeSessionState(bytes.data(),bytes.size());if(id.status!=SessionStateStatus::ok)return true;
    if(total==(int64)bytes.size()){if(whole){sessionId=String(id.uuid);followsCursor=false;autoMaximizes=false;}return true;}
    char magic[8];if(input.read(magic,8)!=8)return true;
    const bool compressed=std::memcmp(magic,"QQSCOREZ",8)==0;
    if(!compressed&&std::memcmp(magic,"QQSCORE1",8)!=0){status="Legacy project. Use the MIDI track or analyse the audio to create a QQ score.";return true;}
    const int expected=compressed?input.readInt():0;
    const auto size=total-(int64)bytes.size()-(compressed?44:40);
    if(size<=0||size>(compressed?128:32)*1024*1024||(compressed&&(expected<=0||expected>256*1024*1024)))return true;
    MemoryBlock digest(32),payload((size_t)size);if(input.read(digest.getData(),32)!=32||input.read(payload.getData(),(int)size)!=size)return true;
    if(SHA256(payload).getRawData()!=digest)return true;
    if(compressed){
        MemoryInputStream encoded(payload,false);
        GZIPDecompressorInputStream unpack(&encoded,false,GZIPDecompressorInputStream::gzipFormat);
        MemoryBlock clear((size_t)expected);
        char extra;
        if(unpack.read(clear.getData(),expected)!=expected||unpack.read(&extra,1)!=0)return true;
        payload.swapWith(clear);
    }
    auto root=JSON::parse(String::fromUTF8(static_cast<const char*>(payload.getData()),(int)payload.getSize()));
    if (whole) unmatchedArchives.clear();
    std::map<String,var> incoming;
    auto add=[&](String archived,const var& score){
        if(archived.isEmpty()||!qqscore::valid(score))return;
        if(filter){
            auto* mod=filter->getAudioModificationToRestoreStateWithID(archived.toRawUTF8());
            if (!mod) { unmatchedArchives.insert(archived); return; }
            auto current = String::fromUTF8(mod->getPersistentID().c_str());
            if (current != archived) {
                incoming[current] = forkScore(score);
                return;
            }
        }
        incoming[archived]=score;
    };
    if(qqscore::valid(root))add(root["id"].toString().toUpperCase()+".1",root);
    else if(root["format"].toString()=="qq-project-scores-1"&&root["regions"].isArray()){
        for(const auto& row:*root["regions"].getArray())add(row["modification"].toString(),row["score"]);
    }else return true;
    if(whole) {
        sessionId=String(id.uuid);
        followsCursor = bool(root.getProperty("followCursor",false));
        autoMaximizes = bool(root.getProperty("autoMaximize",false));
    }
    checkCopyRegions = true;
    for(const auto& entry:incoming){scores[entry.first]=entry.second;scoreStamps.erase(entry.first);}
    transportModelChanged();
    return true;
}
}
