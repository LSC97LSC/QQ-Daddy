#include "ScoreModel.h"
#include <cmath>
#include <deque>
#include <map>
#include <set>
#include <tuple>

namespace qqscore {
namespace {
using NoteKey = std::tuple<double,double,int,double>;
NoteKey keyOf(const var& n) {
    return {double(n["start_s"]),double(n["end_s"]),int(n["pitch_midi"]),double(n["volume"])};
}

var withoutProtection(const var& n) {
    if(!n.hasProperty("qq_slot") && !n.hasProperty("qq_lock") && !n.hasProperty("qq_local")
       && !n.hasProperty("bar_from") && !n.hasProperty("bar_to") && !n.hasProperty("qq_overlay_only")
       && !n.hasProperty("qq_bar_keep") && !n.hasProperty("qq_bar_slot"))return n;
    auto clean=n.clone();
    for(auto k:{"qq_slot","qq_lock","qq_overlay_only","qq_local","bar_from","bar_to","qq_bar_keep","qq_bar_slot"})
        clean.getDynamicObject()->removeProperty(k);
    return clean;
}
var asFrozen(const var& n,const String& id) {
    auto frozen=withoutProtection(n).clone();
    frozen.getDynamicObject()->setProperty("qq_lock",id);
    return frozen;
}
var copyFields(const var& score) {
    var result(new DynamicObject);
    for(const auto& field:score.getDynamicObject()->getProperties())
        result.getDynamicObject()->setProperty(field.name,field.value);
    return result;
}

struct NoteProjection {
    Array<var> notes;
    Array<var> hidden;
    std::set<String> overlayOnly;
};

using Span=Range<double>;
using Bars=std::vector<Span>;
struct LockedBar { Span span; String id; };
struct FreezeMask {
    Bars spans;
    std::vector<LockedBar> voices;
    std::vector<double> ends;
    std::map<String,Span> byId;
};

// Work in project quarters so pickup bars, trimmed events and meter changes
// use exactly the same bar lines as the ruler. Return source seconds for clipping.
double barEdge(const var& score,double seconds,bool right){
    const auto& grid=score["project_grid"];
    const double phase=grid.getProperty("quarter_at_source_zero",0.);
    const double beat=secondsToBeat(score,seconds)+phase;
    // An end exactly on the downbeat belongs to the preceding bar.
    const double probe=beat+(right?-1.e-9:1.e-9);
    double origin=0.,limit=std::numeric_limits<double>::infinity();
    int numerator=score["meter"][0],denominator=score["meter"][1];
    if(auto* signatures=grid["signatures"].getArray();signatures && !signatures->isEmpty()){
        auto next=std::upper_bound(signatures->begin(),signatures->end(),probe,
            [](double b,const var& row){return b<double(row["beat"]);});
        const auto& signature=next==signatures->begin()?*next:*std::prev(next);
        origin=signature["beat"];numerator=signature["numerator"];denominator=signature["denominator"];
        if(next!=signatures->end())limit=(*next)["beat"];
    }
    const double width=4.*numerator/denominator;
    const double start=origin+std::floor((probe-origin)/width)*width;
    const double edge=right?std::min(limit,start+width):start;
    return jlimit(0.,double(score["duration"]),beatToSeconds(score,edge-phase));
}
FreezeMask frozenBars(const var& score,const Array<var>& locks,const std::set<String>& exempt={}){
    FreezeMask result;
    for(const auto& n:locks){
        const auto id=n["qq_lock"].toString();
        if(exempt.count(id))continue;
        Span span(barEdge(score,n["start_s"],false),barEdge(score,n["end_s"],true));
        if(span.isEmpty())continue;
        result.voices.push_back({span,id});
        result.byId.emplace(id,span);
    }
    std::sort(result.voices.begin(),result.voices.end(),[](const LockedBar& a,const LockedBar& b){return a.span.getStart()<b.span.getStart();});
    for(const auto& voice:result.voices){
        auto span=voice.span;
        result.ends.push_back(result.ends.empty()?span.getEnd():std::max(span.getEnd(),result.ends.back()));
        if(result.spans.empty() || span.getStart()>result.spans.back().getEnd()+1.e-9)result.spans.push_back(span);
        else result.spans.back()=result.spans.back().getUnionWith(span);
    }
    return result;
}
auto firstOverlap(const Bars& bars,double start){
    return std::lower_bound(bars.begin(),bars.end(),start,
        [](Span span,double t){return span.getEnd()<=t+1.e-9;});
}
var localPermissions(const FreezeMask& mask,const var& n){
    Array<var> ids;
    double start=n["start_s"],end=n["end_s"];
    const auto first=std::upper_bound(mask.ends.begin(),mask.ends.end(),start+1.e-9);
    for(size_t i=size_t(first-mask.ends.begin());i<mask.voices.size();++i){
        const auto& row=mask.voices[i];
        if(row.span.getStart()>=end-1.e-9)break;
        if(row.span.getEnd()>start+1.e-9)ids.add(row.id);
    }
    return ids.isEmpty()?var{}:var(std::move(ids));
}
Bars maskedForLocalNote(const FreezeMask& mask,const var& n,const Array<var>& ids){
    Bars allowed,denied;
    for(const auto& id:ids){
        if(auto it=mask.byId.find(id.toString());it!=mask.byId.end())allowed.push_back(it->second);
    }
    std::sort(allowed.begin(),allowed.end(),[](Span a,Span b){return a.getStart()<b.getStart();});
    const Span note(n["start_s"],n["end_s"]);
    for(auto it=firstOverlap(mask.spans,note.getStart());it!=mask.spans.end() && it->getStart()<note.getEnd();++it){
        const auto covered=it->getIntersectionWith(note);
        double pos=covered.getStart();
        for(const auto& span:allowed){
            if(span.getStart()>=covered.getEnd())break;
            if(span.getStart()>pos)denied.emplace_back(pos,span.getStart());
            pos=std::max(pos,span.getEnd());
            if(pos>=covered.getEnd())break;
        }
        if(pos<covered.getEnd())denied.emplace_back(pos,covered.getEnd());
    }
    return denied;
}
void addPiece(Array<var>* out,const var& n,double start,double end){
    if(!out || end-start<=1.e-9)return;
    auto piece=withoutProtection(n);
    if(start!=double(n["start_s"]) || end!=double(n["end_s"])){
        piece=piece.clone();
        piece.getDynamicObject()->setProperty("start_s",start);
        piece.getDynamicObject()->setProperty("end_s",end);
    }
    out->add(piece);
}
void separateAtBars(const var& n,const Bars& bars,Array<var>* outside,Array<var>* inside){
    double pos=n["start_s"];const double end=n["end_s"];
    for(auto it=firstOverlap(bars,pos);it!=bars.end() && it->getStart()<end-1.e-9;++it){
        addPiece(outside,n,pos,std::min(end,it->getStart()));
        const double until=std::min(end,it->getEnd());
        addPiece(inside,n,std::max(pos,it->getStart()),until);
        pos=until;
    }
    addPiece(outside,n,pos,end);
}

NoteProjection project(const var& score,const var& take,bool collectHidden=false) {
    NoteProjection result;
    Array<var> locks;
    std::map<String,int> byId;
    if(const auto* saved=score["locked_notes"].getArray())for(const auto& n:*saved) {
        const auto id=n["qq_lock"].toString();
        if(id.isEmpty() || !byId.emplace(id,locks.size()).second)continue; // old silent-bar masks
        locks.add(n.hasProperty("bar_from")?asFrozen(n,id):n);
    }
    const auto* rows=take.getArray();
    if(!rows)return result;
    std::vector<int> match(size_t(rows->size()),-1);
    std::vector<bool> used(size_t(locks.size()),false);
    std::set<String> oldSource;
    for(int i=0;i<rows->size();++i) {
        const auto& n=rows->getReference(i);
        const auto it=byId.find(n["qq_slot"].toString());
        if(it!=byId.end() && !used[it->second]){
            match[i]=it->second;
            used[it->second]=true;
            // Up to 1.4.55 the original take has a native slot but no bar tags.
            if(!bool(n["qq_overlay_only"]) && !bool(n["qq_bar_slot"]))oldSource.insert(it->first);
        }
    }
    const auto mask=frozenBars(score,locks,oldSource);
    std::map<NoteKey,std::deque<int>> exact;
    for(int i=0;i<locks.size();++i)if(!used[i])exact[keyOf(locks[i])].push_back(i);
    for(int i=0;i<rows->size();++i){
        const auto& n=rows->getReference(i);
        const bool synthetic=bool(n["qq_overlay_only"]);
        int index=match[i];
        if(index<0){
            if(synthetic)continue;
            auto it=exact.find(keyOf(n));
            if(it!=exact.end() && !it->second.empty()){
                index=it->second.front();it->second.pop_front();used[index]=true;
            }
        }
        if(index<0){
            auto* hidden=collectHidden?&result.hidden:nullptr;
            if(const auto* ids=n["qq_bar_keep"].getArray())
                separateAtBars(n,maskedForLocalNote(mask,n,*ids),&result.notes,hidden);
            else separateAtBars(n,mask.spans,&result.notes,hidden);
        }
        else{
            result.notes.add(locks[index]);
            if(synthetic)result.overlayOnly.insert(locks[index]["qq_lock"].toString());
        }
    }
    for(int i=0;i<locks.size();++i)if(!used[i]){
        result.notes.add(locks[i]);
        result.overlayOnly.insert(locks[i]["qq_lock"].toString());
    }
    return result;
}

// Save exactly the audible sequence in the current mode. A frozen voice borrowed from
// another take has a temporary slot and cannot leave a ghost when released elsewhere.
var saveVisible(const var& score,const var& edited,bool reference,const NoteProjection& previous) {
    Array<var> take,locks;
    std::set<String> used;
    Array<var> frozen;
    for(const auto& n:*edited.getArray())if(n.hasProperty("qq_lock"))frozen.add(n);
    const auto bars=frozenBars(score,frozen);
    for(const auto& n:*edited.getArray()){
        auto id=n["qq_lock"].toString();
        if(id.isEmpty()){
            auto local=withoutProtection(n);
            if(auto keep=localPermissions(bars,n);keep.isArray()){
                local=local.clone();
                local.getDynamicObject()->setProperty("qq_bar_keep",keep);
            }
            take.add(local);continue;
        }
        if(!used.insert(id).second)id=Uuid().toDashedString();
        locks.add(asFrozen(n,id));
        auto slot=withoutProtection(n).clone();
        slot.getDynamicObject()->setProperty("qq_slot",id);
        slot.getDynamicObject()->setProperty("qq_bar_slot",true);
        if(previous.overlayOnly.count(id))slot.getDynamicObject()->setProperty("qq_overlay_only",true);
        take.add(slot);
    }
    // Keep the preset's obscured data in its take during edits. On thaw the
    // audible result is adopted in this mode; other modes' takes stay intact.
    for(const auto& hidden:previous.hidden)separateAtBars(hidden,bars.spans,nullptr,&take);
    auto next=reference?withPrismNotes(score,take):copyFields(score);
    if(!reference)next.getDynamicObject()->setProperty("notes",take);
    if(locks.isEmpty())next.getDynamicObject()->removeProperty("locked_notes");
    else next.getDynamicObject()->setProperty("locked_notes",locks);
    return next;
}
}

var scoreWithLocks(const var& score) {
    if(!score.isObject() || !score["notes"].isArray())return score;
    if(!score["locked_notes"].isArray()){
        const auto& rows=*score["notes"].getArray();
        if(std::none_of(rows.begin(),rows.end(),[](const var& n){return n.hasProperty("qq_slot") || n.hasProperty("qq_local") || n.hasProperty("qq_bar_keep");}))
            return score;
    }
    auto visible=copyFields(score);
    visible.getDynamicObject()->setProperty("notes",project(score,score["notes"]).notes);
    return visible;
}
var applyVisibleNoteEdit(const var& score,const var& edited,bool reference) {
    NoteProjection previous;
    if(score["locked_notes"].isArray())
        previous=project(score,reference?prismNotes(score):score["notes"],true);
    return saveVisible(score,edited,reference,previous);
}
var toggleNoteProtection(const var& score,const var& shown,const Array<int>& selection,bool reference) {
    const bool freeze=std::any_of(selection.begin(),selection.end(),[&](int i){return !shown[i].hasProperty("qq_lock");});
    Array<var> edited=*shown.getArray();
    for(int i:selection){
        const auto& n=edited.getReference(i);
        if(!freeze)edited.set(i,withoutProtection(n));
        else if(!n.hasProperty("qq_lock"))edited.set(i,asFrozen(n,Uuid().toDashedString()));
    }
    return applyVisibleNoteEdit(score,edited,reference);
}
}
