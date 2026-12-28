#include "ScoreView.h"
#if JUCE_WINDOWS
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <commctrl.h>
#endif
namespace qqscore {
using namespace juce;

#if JUCE_WINDOWS
namespace {
LRESULT CALLBACK routeScoreHistory(HWND window,UINT message,WPARAM key,LPARAM detail,
                                   UINT_PTR id,DWORD_PTR data) {
    auto& view=*reinterpret_cast<ScoreView*>(data);
    // TranslateMessage can queue WM_CHAR before JUCE sees WM_KEYDOWN. Handle
    // both halves of a local undo here, or the parent can also undo the project.
    if (message==WM_NCDESTROY) RemoveWindowSubclass(window,routeScoreHistory,id);
    const bool historyKey=message==WM_CHAR?key==26:key=='Z';
    const bool duplicateKey=(message==WM_CHAR?key==4:key=='D') && !(GetKeyState(VK_SHIFT)&0x8000) && view.hasEditableSelection();
    if ((message==WM_KEYDOWN || message==WM_KEYUP || message==WM_CHAR) &&
        (historyKey || duplicateKey) &&
        (GetKeyState(VK_CONTROL)&0x8000) && !(GetKeyState(VK_MENU)&0x8000)) {
        auto* focus=Component::getCurrentlyFocusedComponent();
        if(focus && focus->getTopLevelComponent()==view.getTopLevelComponent() &&
           !dynamic_cast<TextEditor*>(focus) && !focus->findParentComponentOfClass<TextEditor>() &&
           !Component::getCurrentlyModalComponent() && view.auditionScore().isObject()) {
            if(message==WM_KEYDOWN){
                const auto flags=ModifierKeys::ctrlModifier | ((GetKeyState(VK_SHIFT)&0x8000)?ModifierKeys::shiftModifier:0);
                view.editorShortcut(KeyPress(historyKey?'Z':'D',flags,0));
            }
            return 0;
        }
    }
    return DefSubclassProc(window,message,key,detail);
}
}
void ScoreView::attachHistoryPeer(void* handle) {
    if(handle==historyPeer) return;
    const auto id=reinterpret_cast<UINT_PTR>(this);
    if(historyPeer)RemoveWindowSubclass(static_cast<HWND>(historyPeer),routeScoreHistory,id);
    historyPeer=handle;
    if(handle && !SetWindowSubclass(static_cast<HWND>(handle),routeScoreHistory,id,reinterpret_cast<DWORD_PTR>(this)))historyPeer=nullptr;
}
#endif
void ScoreView::parentHierarchyChanged(){
   #if JUCE_WINDOWS
    auto* peer=getPeer();attachHistoryPeer(peer?peer->getNativeHandle():nullptr);
   #endif
}
}
