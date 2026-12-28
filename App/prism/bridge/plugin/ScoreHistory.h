#pragma once
#include <juce_core/juce_core.h>
#include <vector>

namespace qqscore {
enum class NoteEdit { edit, undo, redo, replace };

struct ScoreHistory {
    std::vector<juce::var> undo, redo;
    juce::String revision, scoreId;

    bool canApply(NoteEdit action) const {
        return (action != NoteEdit::undo || !undo.empty())
            && (action != NoteEdit::redo || !redo.empty());
    }
    void advance(NoteEdit action, const juce::var& before, const juce::var& after) {
        switch (action) {
            case NoteEdit::edit:
                if (undo.size() >= 48) undo.erase(undo.begin());
                undo.push_back(before["notes"]);
                redo.clear();
                break;
            case NoteEdit::undo:
                redo.push_back(before["notes"]);
                undo.pop_back();
                break;
            case NoteEdit::redo:
                undo.push_back(before["notes"]);
                redo.pop_back();
                break;
            case NoteEdit::replace:
                undo.clear();
                redo.clear();
                break;
        }
        scoreId = after["id"].toString();
        revision = after["revision"].toString();
    }
};
} // namespace qqscore
