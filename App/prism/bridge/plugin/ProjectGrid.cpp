#include "ProjectGrid.h"
#include <algorithm>
#include <cmath>

namespace qqscore {
namespace {
var point(double seconds, double beat) {
    var row(new DynamicObject());
    row.getDynamicObject()->setProperty("seconds",seconds);
    row.getDynamicObject()->setProperty("beat",beat);
    return row;
}
double quarter(const std::vector<TempoEntry>& map,double seconds) {
    auto it = std::upper_bound(map.begin(),map.end(),seconds,
                                [](double at,const TempoEntry& entry){return at<entry.seconds;});
    const auto hi=std::clamp(it,map.begin()+1,map.end()-1);
    const auto& l=*(hi-1); const auto& r=*hi;
    return l.beat + (seconds-l.seconds)*(r.beat-l.beat)/(r.seconds-l.seconds);
}
}
var makeProjectGrid(const ClipTimes& clip,double duration,const std::vector<TempoEntry>& map,
                    const std::vector<MeterEntry>& meters,const String& origin) {
    if (!clip.valid()||!std::isfinite(duration)||duration<=0||map.size()<2||map.size()>99998
        ||meters.empty()||meters.size()>100000) return {};
    for(size_t i=0;i<map.size();++i){
        const auto& row=map[i];
        if(!std::isfinite(row.seconds)||!std::isfinite(row.beat))return {};
        if(i && (row.seconds<=map[i-1].seconds||row.beat<=map[i-1].beat))return {};
    }
    const double speed=clip.projectDuration/clip.sourceDuration;
    const double zero=clip.projectStart-clip.sourceStart*speed, end=zero+duration*speed;
    const double first=quarter(map,zero);
    Array<var> anchors,tempo,signatures;
    anchors.add(point(0.,0.));
    for(const auto& r:map){
        tempo.add(point(r.seconds,r.beat));
        if(r.seconds>zero && r.seconds<end)anchors.add(point((r.seconds-zero)/speed,r.beat-first));
    }
    anchors.add(point(duration,quarter(map,end)-first));
    var meter; juce::int64 bar=meters.front().bar;
    for(size_t i=0;i<meters.size();++i){
        const auto& r=meters[i];
        if(!std::isfinite(r.beat)||r.numerator<=0||r.numerator>255||r.denominator<=0||
              r.denominator>32||(r.denominator&(r.denominator-1))!=0)return {};
        if(i){
            const auto& prior=meters[i-1];
            if(r.beat<=prior.beat)return {};
            bar+=static_cast<int64>(std::llround((r.beat-prior.beat)*prior.denominator/(4.*prior.numerator)));
        }
        var row(new DynamicObject());
        auto* data=row.getDynamicObject();
        data->setProperty("beat",r.beat);data->setProperty("numerator",r.numerator);
        data->setProperty("denominator",r.denominator);data->setProperty("bar",bar);signatures.add(row);
        if(!i||r.beat<=first)meter=var(Array<var>{r.numerator,r.denominator});
    }
    var grid(new DynamicObject());auto* g=grid.getDynamicObject();
    g->setProperty("origin",origin);g->setProperty("source_start_s",clip.sourceStart);
    g->setProperty("source_duration_s",clip.sourceDuration);g->setProperty("project_start_s",clip.projectStart);
    g->setProperty("project_duration_s",clip.projectDuration);g->setProperty("quarter_at_source_zero",first);
    g->setProperty("source_anchors",var(std::move(anchors)));g->setProperty("source_meter",meter);
    g->setProperty("tempo",var(std::move(tempo)));g->setProperty("signatures",var(std::move(signatures)));
    return grid;
}
var scoreOnGrid(const var& score,const var& grid) {
    if(!score.isObject()||!grid.isObject())return score;
    var projected(new DynamicObject());
    auto* data=projected.getDynamicObject();
    for(const auto& property:score.getDynamicObject()->getProperties())
        data->setProperty(property.name,property.value);
    data->setProperty("anchors",grid["source_anchors"]);data->setProperty("meter",grid["source_meter"]);
    data->setProperty("project_grid",grid);
    return projected;
}
}
