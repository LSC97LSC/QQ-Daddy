#pragma once
#include <juce_core/juce_core.h>
#include <vector>
#include <map>

namespace qqscore {
enum class NoteEdit { edit, undo, redo, replace };

struct NoteHistoryStack {
    std::vector<juce::var> undo, redo;

    bool canApply(NoteEdit action) const {
        return (action != NoteEdit::undo || !undo.empty())
            && (action != NoteEdit::redo || !redo.empty());
    }
    void advanceNotes(NoteEdit action, const juce::var& beforeNotes) {
        switch (action) {
            case NoteEdit::edit:
                if (undo.size() >= 48) undo.erase(undo.begin());
                undo.push_back(beforeNotes);
                redo.clear();
                break;
            case NoteEdit::undo:
                redo.push_back(beforeNotes);
                undo.pop_back();
                break;
            case NoteEdit::redo:
                undo.push_back(beforeNotes);
                redo.pop_back();
                break;
            case NoteEdit::replace:
                undo.clear();
                redo.clear();
                break;
        }
    }
};
struct ScoreHistory : NoteHistoryStack {
    bool preferPrism = false;
    juce::String revision, scoreId;
    std::map<juce::String,NoteHistoryStack> referenceStacks;
    NoteHistoryStack& stackFor(const juce::String& key){
        return key.isEmpty() ? static_cast<NoteHistoryStack&>(*this) : referenceStacks[key];
    }
    void advance(NoteEdit action,const juce::var& before,const juce::var& after,const juce::String& key={},const juce::var& referenceNotes={}){
        if(action==NoteEdit::replace)referenceStacks.clear();
        auto& stack=stackFor(key);
        juce::var snapshot=key.isEmpty()?before["notes"]:referenceNotes;
        bool includeLocks=action==NoteEdit::edit && before["locked_notes"].getArray()!=after["locked_notes"].getArray();
        if(action==NoteEdit::undo && !stack.undo.empty())includeLocks=stack.undo.back().getDynamicObject()!=nullptr;
        if(action==NoteEdit::redo && !stack.redo.empty())includeLocks=stack.redo.back().getDynamicObject()!=nullptr;
        if(includeLocks){
            juce::var state(new juce::DynamicObject);
            state.getDynamicObject()->setProperty("notes",snapshot);
            state.getDynamicObject()->setProperty("locks",before["locked_notes"]);
            snapshot=state;
        }
        stack.advanceNotes(action,snapshot);
        scoreId = after["id"].toString();
        revision = after["revision"].toString();
    }
};
} // namespace qqscore
