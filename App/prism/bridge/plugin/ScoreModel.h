#pragma once
#include <optional>
#include <juce_audio_basics/juce_audio_basics.h>
#include <juce_cryptography/juce_cryptography.h>
namespace qqscore {
using namespace juce;
bool valid(const var&);
var read(const File&);
var copyForNoteEdit(const var&);
var prismReferenceScore(const var&);
bool installedPrism();
File audioForScore(const var&,const File& openedFile);
struct PreparedScore {
    File file;
    String id, previous, revision;
    MemoryBlock originalBytes;
    std::unique_ptr<TemporaryFile> temporary;
    Result status = Result::ok();
    bool retry=false;
    unsigned attempts=0;
};
PreparedScore prepareProfileWrite(const File&, const var&, const String& previous);
Result saveRevision(const File&, const var&, const String& previous, PreparedScore* prepared = nullptr);
Result writeMidi(const File&, const var&);
var note(double start, double end, int key, double level);
String tr(bool en, const char* english, const char* chinese);
double secondsToBeat(const var&, double);
double beatToSeconds(const var&, double);
struct NoteRange {
    double start, end;
    int lowest, highest;
    bool contains(const var& note) const;
};
var restoredNotes(const var& score, const std::optional<NoteRange>&);
}
