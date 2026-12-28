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
struct ScorePeerKeyRouter {
    static LRESULT CALLBACK route(HWND window, UINT message, WPARAM key, LPARAM detail, UINT_PTR id, DWORD_PTR data) {
        auto& view = *reinterpret_cast<ScoreView*>(data);
        auto& consumed = view.consumedKeys;
        if (message == WM_NCDESTROY) RemoveWindowSubclass(window,route,id);
        if (message == WM_KILLFOCUS) consumed.fill(false);
        if (message == WM_CHAR && key >= 1 && key <= 26 && consumed[key-1]) return 0;
        if (key >= 'A' && key <= 'Z') {
            auto& held = consumed[key-'A'];
            if (message == WM_KEYUP && held) { held = false; return 0; }
            if (message == WM_KEYDOWN && (GetKeyState(VK_CONTROL)&0x8000) && !(GetKeyState(VK_MENU)&0x8000)) {
                auto* focus = Component::getCurrentlyFocusedComponent();
                if (focus && focus->getTopLevelComponent()==view.getTopLevelComponent() &&
                    !dynamic_cast<TextEditor*>(focus) && !focus->findParentComponentOfClass<TextEditor>() &&
                    !Component::getCurrentlyModalComponent()) {
                    const auto flags = ModifierKeys::ctrlModifier | ((GetKeyState(VK_SHIFT)&0x8000)?ModifierKeys::shiftModifier:0);
                    if (view.editorShortcut(KeyPress(int(key), flags, 0))) { held = true; return 0; }
                    if (held && (detail & (LPARAM(1)<<30))) return 0;
                }
            }
        }
        return DefSubclassProc(window,message,key,detail);
    }
};
void ScoreView::attachHistoryPeer(void* handle) {
    if(handle==historyPeer) return;
    const auto id=reinterpret_cast<UINT_PTR>(this);
    if(historyPeer)RemoveWindowSubclass(static_cast<HWND>(historyPeer),ScorePeerKeyRouter::route,id);
    historyPeer=handle;
    if(handle && !SetWindowSubclass(static_cast<HWND>(handle),ScorePeerKeyRouter::route,id,reinterpret_cast<DWORD_PTR>(this)))historyPeer=nullptr;
}
#endif
void ScoreView::parentHierarchyChanged(){
   #if JUCE_WINDOWS
    auto* peer=getPeer();attachHistoryPeer(peer?peer->getNativeHandle():nullptr);
   #endif
}
}
