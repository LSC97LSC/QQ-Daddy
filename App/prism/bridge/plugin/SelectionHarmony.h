#pragma once
#include <juce_audio_basics/juce_audio_basics.h>
#include <initializer_list>

namespace qqscore {
namespace harmony {
constexpr int mask(std::initializer_list<int> intervals) {
    int result=0;
    for(auto interval:intervals) result|=1<<interval;
    return result;
}

// Table order breaks ties between equally complete inversions.
struct Shape { int intervals; const char* suffix; };
constexpr Shape shapes[] = {
    {mask({0,4,7}),""}, {mask({0,3,7}),"m"}, {mask({0,3,6}),"dim"},
    {mask({0,4,8}),"aug"}, {mask({0,2,7}),"sus2"}, {mask({0,5,7}),"sus4"},
    {mask({0,4,7,10}),"7"}, {mask({0,4,7,11}),"maj7"}, {mask({0,3,7,10}),"m7"},
    {mask({0,3,7,11}),"m(maj7)"}, {mask({0,3,6,10}),"m7b5"}, {mask({0,3,6,9}),"dim7"},
    {mask({0,4,7,9}),"6"}, {mask({0,3,7,9}),"m6"}, {mask({0,5,7,10}),"7sus4"},
    {mask({0,2,4,7}),"add9"}, {mask({0,2,3,7}),"m(add9)"}, {mask({0,4,5,7}),"add11"},
    {mask({0,2,4,7,10}),"9"}, {mask({0,2,4,7,11}),"maj9"}, {mask({0,2,3,7,10}),"m9"},
    {mask({0,2,4,7,9}),"6/9"}, {mask({0,3,4,7,10}),"7#9"}, {mask({0,1,4,7,10}),"7b9"},
    {mask({0,4,6,7,11}),"maj7#11"},
    {mask({0,2,3,5,7,10}),"m11"}, {mask({0,2,4,5,7,10}),"11"},
    {mask({0,2,4,5,7,9,10}),"13"}, {mask({0,2,4,7,9,10}),"13"},
};

// A third and a seventh establish the quality of a shell voicing.
// Altered fifths in diminished and augmented chords are defining tones.
inline bool mayOmitFifth(int intervals){
    return (intervals & mask({7})) && (intervals & mask({3,4})) && (intervals & mask({10,11}));
}
}

struct SelectionChord {
    juce::String symbol;
    juce::String omittedFifth;

    juce::String omissionLabel(bool english) const {
        if(omittedFifth.isEmpty()) return {};
        return (english?juce::String("Omitted 5th: "):juce::String::fromUTF8("省五音 "))+omittedFifth;
    }
};

inline SelectionChord selectionHarmony(const juce::BigInteger& pitches,bool english) {
    const int lowest=pitches.findNextSetBit(0);
    if(lowest<0) return {};
    auto name=[](int pitch){return juce::MidiMessage::getMidiNoteName(pitch,true,false,4);};
    int classes=0;
    for(int p=lowest;p>=0;p=pitches.findNextSetBit(p+1)) classes|=1<<(p%12);
    const int bass=lowest%12;
    if(classes==(1<<bass))
        return {juce::MidiMessage::getMidiNoteName(lowest,true,pitches.findNextSetBit(lowest+1)<0,4),{}};
    const int doubled=classes|(classes<<12);
    // Prefer a complete match even when it is an inversion. Within each pass,
    // a root-position interpretation takes precedence (e.g. C6 versus Am7).
    for(bool omitFifth:{false,true}){
        SelectionChord inversion;
        for(const auto& shape:harmony::shapes){
            if(omitFifth && !harmony::mayOmitFifth(shape.intervals)) continue;
            const int wanted=omitFifth ? shape.intervals & ~harmony::mask({7}) : shape.intervals;
            for(int offset=0;offset<12;++offset){
                const int root=(bass+offset)%12;
                if(((doubled>>root)&0xfff)!=wanted) continue;
                SelectionChord match{name(root)+shape.suffix,omitFifth?name((root+7)%12):juce::String{}};
                if(root==bass) return match;
                if(inversion.symbol.isEmpty()){
                    match.symbol+="/"+name(bass);
                    inversion=match;
                }
                break;
            }
        }
        if(inversion.symbol.isNotEmpty())return inversion;
    }
    const int others=classes&~(1<<bass);
    if((others&(others-1))==0){
        for(int i=0;i<12;++i) if(others==(1<<i)) return {name(bass)+juce::String::fromUTF8(" · ")+name(i),{}};
    }
    return {english?"Unidentified":juce::String::fromUTF8("未识别"),{}};
}

inline juce::String selectionVoices(const juce::BigInteger& pitches){
    juce::StringArray notes;
    for(int p=pitches.findNextSetBit(0);p>=0;p=pitches.findNextSetBit(p+1))
        notes.add(juce::MidiMessage::getMidiNoteName(p,true,true,4));
    return notes.joinIntoString("  ");
}
}
