#include "ScoreModel.h"
#include <cmath>
namespace qqscore {
String tr(bool en,const char* english,const char* chinese) { return String::fromUTF8(en?english:chinese); }
var note(double start,double end,int key,double level) {
    var n(new DynamicObject());
    auto* v=n.getDynamicObject();v->setProperty("start_s",start);v->setProperty("end_s",end);
    v->setProperty("pitch_midi",key);v->setProperty("volume",level);return n;
}
static bool numeric(const var& v) {return v.isInt()||v.isInt64()||v.isDouble();}
bool valid(const var& s) {
    if (!s.isObject()||s["format"].toString()!="qq-score-1"||s["id"].toString().isEmpty()
        ||s["revision"].toString().isEmpty()||!numeric(s["duration"])) return false;
    const double d=s["duration"];
    if (!std::isfinite(d)||d<=0.||d>60.*60.*48.)return false;
    static const Identifier startKey("start_s"),endKey("end_s"),volumeKey("volume"),pitchKey("pitch_midi");
    for(auto key:{"original","notes"}) {
        const auto* a=s[key].getArray();if(!a||a->size()>120000)return false;
        for(const auto& n:*a) {
            const auto& start=n[startKey];
            const auto& end=n[endKey];
            const auto& volume=n[volumeKey];
            const auto& pitch=n[pitchKey];
            const double t=start,e=end,v=volume;const int p=pitch;
            if(!numeric(start)||!numeric(end)||!numeric(volume)||!pitch.isInt()
                ||!(t>=0&&e>t&&e<=d+.00001&&v>=0&&v<=1&&p>=0&&p<=127))return false;
        }
    }
    auto* a=s["anchors"].getArray(); if(!a||a->size()<2||a->size()>100000)return false;
    double b=-1,t=-1;
    for(const auto& r:*a) {
        double nb=r["beat"],nt=r["seconds"];
        if (!numeric(r["beat"])||!numeric(r["seconds"])||!std::isfinite(nt)||!std::isfinite(nb)
            ||nb<=b||nt<=t||(b<0&&(nb!=0||nt<0)))return false;
        if(b>=0){auto us=(nt-t)/(nb-b)*1000000.;if(us<1.||us>16777215.)return false;}
        b=nb;t=nt;
    }
    const auto grid=s["project_grid"];
    if(grid.isObject()&&grid.hasProperty("quarter_at_source_zero")){
        auto number=[](const var& x){return numeric(x)&&std::isfinite((double)x);};
        for(auto field:{"source_start_s","source_duration_s","project_start_s","project_duration_s","quarter_at_source_zero"})
            if(!number(grid[field]))return false;
        if((double)grid["source_duration_s"]<=0||(double)grid["project_duration_s"]<=0)return false;
        auto* tempo=grid["tempo"].getArray();auto* bars=grid["signatures"].getArray();
        if(!tempo||tempo->size()<2||tempo->size()>100000||!bars||bars->isEmpty()||bars->size()>100000)return false;
        for(int i=0;i<tempo->size();++i){auto& r=tempo->getReference(i);
            if(!number(r["beat"])||!number(r["seconds"]))return false;
            if(i){auto& l=tempo->getReference(i-1);const double dt=(double)r["seconds"]-(double)l["seconds"],dq=(double)r["beat"]-(double)l["beat"];
                if(dt<=0||dq<=0||dt/dq*1e6<1.||dt/dq*1e6>16777215.)return false;}
        }
        for(int i=0;i<bars->size();++i){auto& r=bars->getReference(i);const int n=r["numerator"],d=r["denominator"];
            if(!number(r["beat"])||!number(r["bar"])||n<1||n>255||d<1||d>32||(d&(d-1))!=0||
                (i&&(double)r["beat"]<=(double)bars->getReference(i-1)["beat"]))return false;
        }
    }
    auto* m=s["meter"].getArray();if(!m||m->size()!=2)return false;
    int num=(int)(*m)[0],den=(int)(*m)[1];return num>0&&num<=255&&den>0&&den<=32&&(den&(den-1))==0;
}
String prismEditKey(const var& score){
    return "a" + score["prism_reference"]["archive_sha256"].toString().toLowerCase();
}
var prismNotes(const var& score){
    const auto draft=score["prism_note_edits"][Identifier(prismEditKey(score))];
    return draft.isArray() ? draft : score["prism_reference"]["notes"];
}
static var copyFields(const var& source){
    var copy(new DynamicObject());
    if(auto* object=source.getDynamicObject())
        for(const auto& field:object->getProperties())copy.getDynamicObject()->setProperty(field.name,field.value);
    return copy;
}
var withPrismNotes(const var& score,const var& notes){
    auto updated=copyFields(score);
    auto drafts=copyFields(score["prism_note_edits"]);
    drafts.getDynamicObject()->setProperty(Identifier(prismEditKey(score)),notes);
    updated.getDynamicObject()->setProperty("prism_note_edits",drafts);
    return updated;
}
var prismReferenceScore(const var& score){
    const auto reference=score["prism_reference"];
    auto digest=[](const String& value){return value.length()==64&&value.containsOnly("0123456789abcdefABCDEF");};
    const auto audio=reference["audio_sha256"].toString(), archive=reference["archive_sha256"].toString();
    if(reference["format"].toString()!="qq-prism-reference-1"||reference["engine"].toString()!="Prism"||
        !digest(audio)||!digest(archive)||!score["audio_sha256"].toString().equalsIgnoreCase(audio)||
        !reference["notes"].isArray())return {};
    var projected(new DynamicObject());auto* data=projected.getDynamicObject();
    for(const auto& field:score.getDynamicObject()->getProperties())data->setProperty(field.name,field.value);
    data->removeProperty("prism_reference");
    for(auto key:{"pitch_native","pitch_map","pitch_preview","prism_defaults"}){
        if(reference.hasProperty(key))data->setProperty(key,reference[key]);
        else data->removeProperty(key);
    }
    data->setProperty("notes",prismNotes(score));data->setProperty("original",reference["notes"]);
    data->setProperty("title",score["title"].toString()+" - A Prism");
    return valid(projected)?scoreWithLocks(projected):var();
}
bool installedPrism(){
    const auto override=SystemStats::getEnvironmentVariable("QQ_DADDY_PRISM_PATH","__unset__");
    Array<File> candidates;
    if(override!="__unset__"){
        if(!File::isAbsolutePath(override))return false;
        candidates.add(File(override));
    }else{
       #if JUCE_WINDOWS
        const auto root=SystemStats::getEnvironmentVariable("CommonProgramFiles",{});
        const auto local=SystemStats::getEnvironmentVariable("LOCALAPPDATA",{});
        if(File::isAbsolutePath(root))candidates.add(File(root).getChildFile("VST3/Prism.vst3"));
        if(File::isAbsolutePath(local))candidates.add(File(local).getChildFile("Programs/Common/VST3/Prism.vst3"));
       #elif JUCE_MAC
        candidates.add(File("/Library/Audio/Plug-Ins/VST3/Prism.vst3"));
        candidates.add(File::getSpecialLocation(File::userApplicationDataDirectory).getChildFile("Audio/Plug-Ins/VST3/Prism.vst3"));
       #endif
    }
    for(const auto& candidate:candidates){
        File bundle=candidate;
        if(candidate.existsAsFile())bundle=candidate.getParentDirectory().getParentDirectory().getParentDirectory();
       #if JUCE_WINDOWS
        const auto module=bundle.getChildFile("Contents/x86_64-win/Prism.vst3");
       #else
        const auto module=bundle.getChildFile("Contents/MacOS/Prism");
       #endif
        if(!bundle.getFileName().equalsIgnoreCase("Prism.vst3")||(candidate.existsAsFile()&&candidate!=module))continue;
        if(!module.existsAsFile()||module.getSize()<64)continue;
        const auto manifest=bundle.getChildFile("Contents/Resources/moduleinfo.json");
        if(manifest.existsAsFile()){
            if(manifest.getSize()>1024*1024)continue;
            const auto meta=JSON::parse(manifest.loadFileAsString());
            if(meta["Name"].toString()!="Prism")continue;
            const auto factory=meta["Factory Info"];
            if(factory.hasProperty("Vendor")&&factory["Vendor"].toString()!="Aurally Sound")continue;
            if(meta.hasProperty("Classes")){
                const auto* classes=meta["Classes"].getArray();
                if(!classes||!std::any_of(classes->begin(),classes->end(),[](const var& c){
                    return c["Name"].toString()=="Prism"&&c["Category"].toString()=="Audio Module Class"&&
                           c["CID"].toString().equalsIgnoreCase("ABCDEF019182FAEB41736E645072736D");
                }))continue;
            }
        }
        auto stream=module.createInputStream();if(!stream)continue;
       #if JUCE_WINDOWS
        if(stream->readShort()!=0x5a4d||!stream->setPosition(0x3c))continue;
        const auto pe=stream->readInt();
        if(pe<0x40||pe>=stream->getTotalLength()-6||!stream->setPosition(pe)||stream->readInt()!=0x4550)continue;
        if((uint16)stream->readShort()!=0x8664)continue;
       #elif JUCE_MAC
        const auto magic=(uint32)stream->readIntBigEndian();
        const uint32 arch=
         #if JUCE_ARM
            0x0100000c;
         #else
            0x01000007;
         #endif
        if(magic==0xcffaedfeu){if((uint32)stream->readInt()!=arch)continue;}
        else if(magic==0xcafebabeu||magic==0xcafebabfu){
            const auto count=stream->readIntBigEndian();bool match=false;
            if(count<1||count>64)continue;
            for(int i=0;i<count;++i){
                const auto offset=8+i*(magic==0xcafebabfu?32:20);
                if(!stream->setPosition(offset))break;
                if((uint32)stream->readIntBigEndian()==arch){match=true;break;}
            }
            if(!match)continue;
        }else continue;
       #else
        continue;
       #endif
        return true;
    }
    return false;
}
File audioForScore(const var& score,const File& openedFile){
    const String original=score["audio"].toString();
    auto sibling=[&](String relative)->File{
        if(relative.isEmpty()||File::isAbsolutePath(relative))return {};
        auto file=openedFile.getParentDirectory().getChildFile(relative);
        return file.existsAsFile()?file:File();
    };
    if(auto file=sibling(score["audio_relative"].toString());file!=File())return file;
    if(auto file=sibling(original);file!=File())return file;
    if(File::isAbsolutePath(original))return File(original);
    return {};
}
var copyForNoteEdit(const var& score){
    // Source imagery and the conductor are immutable during note edits.
    var result(new DynamicObject());
    for(const auto& property:score.getDynamicObject()->getProperties())
        result.getDynamicObject()->setProperty(property.name,property.name==Identifier("notes")?property.value.clone():property.value);
    return result;
}
var read(const File& file) {
    if(!file.hasFileExtension("qqscore")||file.getSize()<=0||file.getSize()>256*1024*1024)return {};
    auto s=JSON::parse(file.loadFileAsString());return valid(s)?s:var();
}
static void writeScoreJson(OutputStream& out, const var& value) {
    if (auto* object = value.getDynamicObject()) {
        out.writeByte('{');
        bool first = true;
        for (const auto& field : object->getProperties()) {
            if (!first) out.writeByte(',');
            first = false;
            writeScoreJson(out, field.name.toString());
            out.writeByte(':');
            writeScoreJson(out, field.value);
        }
        out.writeByte('}');
    } else if (auto* array = value.getArray()) {
        out.writeByte('[');
        for (int i = 0; i < array->size(); ++i) {
            if (i != 0) out.writeByte(',');
            writeScoreJson(out, array->getReference(i));
        }
        out.writeByte(']');
    } else if (value.isString()) {
        const auto str = value.toString();
        const auto* start = str.toRawUTF8();
        const auto* end = start;
        while (*end && static_cast<unsigned char>(*end) >= 0x20 && *end != '"' && *end != '\\')
            ++end;
        if (*end == 0) {
            out.writeByte('"');
            out.write(start, static_cast<size_t>(end - start));
            out.writeByte('"');
        } else {
            JSON::writeToStream(out, value, true);
        }
    } else {
        JSON::writeToStream(out, value, true);
    }
}
static bool writeScoreFile(TemporaryFile& temp, const File& file, const var& score,
                           const NoteFileCache* last=nullptr,NoteFileCache* next=nullptr) {
    var stored=score;
    if(score.hasProperty("audio_relative")||!File::isAbsolutePath(score["audio"].toString())){
        stored=var(new DynamicObject());
        for(const auto& field:score.getDynamicObject()->getProperties())stored.getDynamicObject()->setProperty(field.name,field.value);
        stored.getDynamicObject()->setProperty("file",file.getFileName());
    }
    MemoryBlock uncached;
    auto& bytes=next?next->bytes:uncached;
    {
        MemoryOutputStream out(bytes,false);
        if(last)out.preallocate(last->bytes.getSize());
        out.writeByte('{');
        bool first=true;
        for(const auto& field:stored.getDynamicObject()->getProperties()){
            if(!first)out.writeByte(',');
            first=false;
            writeScoreJson(out,field.name.toString());
            out.writeByte(':');
            const size_t offset=out.getDataSize();
            // Only reuse read-only recognition, conductor and waveform data.
            // Notes, frozen notes and Prism edit drafts always encode from the new revision.
            static const std::array<Identifier,10> fixed={"anchors","meter","waveform","original",
                "pitch_preview","pitch_native","pitch_map","project_grid","recognition_banks","prism_reference"};
            const bool reusable=next && std::find(fixed.begin(),fixed.end(),field.name)!=fixed.end()
                                      && (field.value.isObject()||field.value.isArray());
            const NoteFileCache::Field* cached=nullptr;
            if(last && reusable)for(const auto& entry:last->fields){
                if(entry.name==field.name && (field.value.isArray()
                    ? entry.source.getArray()==field.value.getArray()
                    : entry.source.getDynamicObject()==field.value.getDynamicObject())){
                    cached=&entry;break;
                }
            }
            if(cached)out.write(static_cast<const char*>(last->bytes.getData())+cached->offset,cached->length);
            else writeScoreJson(out,field.value);
            if(reusable)next->fields.push_back({field.name,field.value,offset,out.getDataSize()-offset});
        }
        out.writeByte('}');
    }
    // The caller already provided a fresh sibling temporary file for atomic replacement.
    const auto& pending=temp.getFile();
    return pending.appendData(bytes.getData(),bytes.getSize())
        && pending.getSize()==static_cast<int64>(bytes.getSize());
}
PreparedScore prepareProfileWrite(const File& file, const var& score, const String& previous) {
    PreparedScore out;
    out.file=file; out.id=score["id"].toString(); out.revision=score["revision"].toString(); out.previous=previous;
    MemoryBlock data;
    if (!file.hasFileExtension("qqscore") || file.getSize()<=0 || file.getSize()>256LL*1024*1024 ||
        !file.loadFileAsData(data)) {
        out.status=Result::fail("The score file could not be read."); return out;
    }
    const auto current=JSON::parse(String::createStringFromData(data.getData(),(int)data.getSize()));
    if (!valid(current) || current["id"].toString()!=out.id || current["revision"].toString()!=previous) {
        out.status=Result::fail("The score changed on disk. Reopen it before editing."); return out;
    }
    out.originalBytes.swapWith(data);
    out.temporary=std::make_unique<TemporaryFile>(file);
    if (!writeScoreFile(*out.temporary,file,score)) out.status=Result::fail("Could not prepare the QQ score.");
    return out;
}
static bool stillMatches(const File& file, const MemoryBlock& expected) {
    auto input=file.createInputStream();
    if (!input || input->getTotalLength()!=static_cast<int64>(expected.getSize())) return false;
    const auto* bytes=static_cast<const char*>(expected.getData());
    std::array<char,32768> block;
    for (size_t pos=0; pos<expected.getSize();) {
        const int count=static_cast<int>(std::min(block.size(),expected.getSize()-pos));
        if (input->read(block.data(),count)!=count || std::memcmp(block.data(),bytes+pos,count)!=0) return false;
        pos+=static_cast<size_t>(count);
    }
    return true;
}
Result saveRevision(const File& file,const var& score,const String& previous,PreparedScore* prepared,NoteFileCache* noteCache) {
    if(!valid(score)||!file.hasFileExtension("qqscore"))return Result::fail("Invalid QQ score");
    const auto id=score["id"].toString();
    InterProcessLock lock("QQScore-"+id);
    if (prepared) {
        if (prepared->status.failed()) return prepared->status;
        if (prepared->file!=file || prepared->id!=id || prepared->previous!=previous ||
            prepared->revision!=score["revision"].toString() || !prepared->temporary)
            return Result::fail("The prepared profile no longer matches this score.");
        // A competing editor must never hold up the host's message thread.
        prepared->retry=false;
        if (!lock.enter(0)) {prepared->retry=true;return Result::fail("Score is being edited");}
        const ScopeGuard release { [&lock] { lock.exit(); } };
        if (!stillMatches(file,prepared->originalBytes))
            return Result::fail("The score changed on disk. Reopen it before editing.");
        if (prepared->temporary->getFile().replaceFileIn(file)) return Result::ok();
        // Some file indexers briefly lock a score. Retry from a timer, never sleep inside the editor.
        prepared->retry=true;
        return Result::fail("Could not save the QQ score");
    }
    const InterProcessLock::ScopedLockType guard(lock);
    if(!guard.isLocked())return Result::fail("Score is being edited");
    const bool warm=noteCache && noteCache->file==file && noteCache->id==id
                    && noteCache->revision==previous && !noteCache->bytes.isEmpty();
    if(warm){
        if(!stillMatches(file,noteCache->bytes))
            return Result::fail("The score changed on disk. Reopen it before editing.");
    }else if(file.exists()) {
        auto current=read(file);
        if(current["id"].toString()!=id||current["revision"].toString()!=previous)
            return Result::fail("The score changed on disk. Reopen it before editing.");
    } else if(previous.isNotEmpty()) return Result::fail("The score file moved. Open it at its new location.");
    TemporaryFile temp(file);
    NoteFileCache next;
    if (!writeScoreFile(temp,file,score,warm?noteCache:nullptr,noteCache?&next:nullptr)
        || !temp.overwriteTargetFileWithTemporary())
        return Result::fail("Could not save the QQ score");
    if(noteCache){
        if(next.bytes.getSize()<=16*1024*1024){
            next.file=file;next.id=id;next.revision=score["revision"].toString();
            *noteCache=std::move(next);
        }else *noteCache={};
    }
    return Result::ok();
}
static int segment(const Array<var>& a,const char* key,double x) {
    int lo=0,hi=a.size()-1;
    while(hi-lo>1){int mid=lo+(hi-lo)/2;if((double)a[mid][key]<=x)lo=mid;else hi=mid;}return lo;
}
static double map(const var& s,double x,const char* from,const char* to) {
    auto& a=*s["anchors"].getArray();int i=segment(a,from,x);auto& l=a.getReference(i);auto& r=a.getReference(i+1);
    double p=l[from],q=r[from],u=l[to],v=r[to];return u+(x-p)*(v-u)/(q-p);
}
double secondsToBeat(const var& s,double v){return map(s,v,"seconds","beat");}
double beatToSeconds(const var& s,double v){return map(s,v,"beat","seconds");}
bool NoteRange::contains(const var& n) const {
    const double onset = n["start_s"];
    const int pitch = n["pitch_midi"];
    return double(n["end_s"]) > start && onset < end && pitch >= lowest && pitch <= highest;
}
var restoredNotes(const var& score, const std::optional<NoteRange>& range) {
    if (!range) return score["original"].clone();
    Array<var> result;
    for (const auto& n : *score["notes"].getArray())
        if (!range->contains(n)) result.add(n);
    for (const auto& n : *score["original"].getArray())
        if (range->contains(n)) result.add(n.clone());
    std::stable_sort(result.begin(), result.end(), [](const var& a, const var& b) {
        return static_cast<double>(a["start_s"]) < static_cast<double>(b["start_s"]);
    });
    return var(std::move(result));
}
Result writeMidi(const File& file,const var& s) {
    if(!valid(s))return Result::fail("Invalid QQ score");
    constexpr int ppq=960;
    auto& anchors=*s["anchors"].getArray();auto& meter=*s["meter"].getArray();
    const auto grid=s["project_grid"];
    const auto* projectTempo=grid["tempo"].getArray();
    const auto* meters=grid["signatures"].getArray();
    const bool project=projectTempo&&projectTempo->size()>=2&&meters&&!meters->isEmpty();
    auto& tempo=project?*projectTempo:anchors;
    // A MIDI file dropped at project time zero must use the same quarter-note origin as the host.
    const int initial=segment(tempo,"seconds",0.);
    auto& left=tempo.getReference(initial);auto& right=tempo.getReference(initial+1);
    const double quarterAtZero=(double)left["beat"]-(double)left["seconds"]*
        ((double)right["beat"]-(double)left["beat"])/((double)right["seconds"]-(double)left["seconds"]);
    const auto tick=[&](double quarter){return std::round((quarter-quarterAtZero)*ppq);};
    const double phase=project?(double)grid["quarter_at_source_zero"]:0.;
    const double start=project?jmax(0.,(double)grid["source_start_s"]):0.;
    const double end=project?jmin((double)s["duration"],(double)grid["source_start_s"]+(double)grid["source_duration_s"]):(double)s["duration"];
    MidiMessageSequence conductor,notes;
    if(project){
        int first=0;
        while(first+1<meters->size()&&(double)meters->getReference(first+1)["beat"]<=quarterAtZero)++first;
        for(int i=first;i<meters->size();++i){
            auto& row=meters->getReference(i);
            auto message=MidiMessage::timeSignatureMetaEvent(row["numerator"],row["denominator"]);
            message.setTimeStamp(i==first?0:tick(row["beat"]));conductor.addEvent(message);
        }
    }else conductor.addEvent(MidiMessage::timeSignatureMetaEvent((int)meter[0],(int)meter[1]));
    for(int i=initial;i<tempo.size()-1;++i){
        auto& a=tempo.getReference(i);auto& b=tempo.getReference(i+1);
        auto us=roundToInt(1e6*((double)b["seconds"]-(double)a["seconds"])/((double)b["beat"]-(double)a["beat"]));
        auto m=MidiMessage::tempoMetaEvent(us);m.setTimeStamp(i==initial?0:tick(a["beat"]));conductor.addEvent(m);
    }
    std::vector<MidiMessage> edges;
    edges.reserve(size_t(s["notes"].size())*2);
    for(const auto& n:*s["notes"].getArray()){
        const double begin=jmax(start,(double)n["start_s"]),finish=jmin(end,(double)n["end_s"]);
        if(finish<=begin)continue;
        const double firstTick=tick(phase+secondsToBeat(s,begin)),lastTick=tick(phase+secondsToBeat(s,finish));
        if(lastTick<=0 && project)continue;
        int key=n["pitch_midi"];auto on=MidiMessage::noteOn(1,key,(uint8) jlimit(1,127,roundToInt(127.*(double)n["volume"])));
        auto off=MidiMessage::noteOff(1,key);on.setTimeStamp(jmax(0.,firstTick));off.setTimeStamp(jmax(on.getTimeStamp()+1,lastTick));
        edges.push_back(std::move(on));edges.push_back(std::move(off));
    }
    // A touching pair must release A before retriggering B at the same tick,
    // even if edits placed B earlier in the score's storage order.
    std::stable_sort(edges.begin(),edges.end(),[](const MidiMessage& a,const MidiMessage& b){
        if(a.getTimeStamp()!=b.getTimeStamp())return a.getTimeStamp()<b.getTimeStamp();
        return a.isNoteOff() && b.isNoteOn();
    });
    for(auto& edge:edges)notes.addEvent(std::move(edge));
    MidiFile midi;midi.setTicksPerQuarterNote(ppq);midi.addTrack(conductor);midi.addTrack(notes);
    TemporaryFile tmp(file);{auto out=tmp.getFile().createOutputStream();if(!out||!midi.writeTo(*out,1))return Result::fail("Could not write MIDI");out->flush();}
    return tmp.overwriteTargetFileWithTemporary()?Result::ok():Result::fail("Could not commit MIDI file");
}
}
