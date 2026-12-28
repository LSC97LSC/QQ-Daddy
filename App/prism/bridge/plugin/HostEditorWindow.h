#pragma once

#if JUCE_WINDOWS
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <shellapi.h>
#include <dwmapi.h>

namespace qqprism_bridge
{
// The ARA view may also be embedded in the project window. Only act on a
// separate, resizable editor identified by its own caption and native ancestry.
inline HWND floatingEditorWindow(HWND view)
{
    const auto frame = GetAncestor(view, GA_ROOT);
    if (!frame || frame == view || !IsWindowVisible(frame) || IsIconic(frame))
        return nullptr;
    DWORD process = 0;
    GetWindowThreadProcessId(frame, &process);
    const auto style = GetWindowLongPtrW(frame, GWL_STYLE);
    const bool sizedFrame = (style & WS_THICKFRAME) != 0;
    const bool ownedPopup = (style & WS_POPUP) != 0 && GetWindow(frame, GW_OWNER) != nullptr;
    if (process != GetCurrentProcessId() || (!sizedFrame && !ownedPopup))
        return nullptr;
    wchar_t caption[256]{};
    GetWindowTextW(frame, caption, 256);
    const juce::String title(caption);
    if (!title.equalsIgnoreCase("QQ Daddy") && !title.equalsIgnoreCase("Extension: QQ Daddy")
        && title != juce::String::fromUTF8("扩展：QQ Daddy"))
        return nullptr;
    RECT content{}, outer{};
    if (!GetClientRect(view, &content) || !GetClientRect(frame, &outer)
        || outer.right <= 0 || outer.bottom <= 0 || content.right < outer.right * 0.75
        || content.bottom < outer.bottom * 0.65)
        return nullptr;
    return frame;
}

inline bool closeFloatingEditor(HWND view) {
    if (auto frame = floatingEditorWindow(view))
        return PostMessageW(frame,WM_CLOSE,0,0)!=FALSE;
    return false;
}

// Recover the normal placement as well when an older host saved a screen-sized normal frame.
inline void restoreFloatingEditor(HWND view) {
    const auto frame = floatingEditorWindow(view);
    if (!frame) return;
    if (IsZoomed(frame)) ShowWindow(frame, SW_RESTORE);
    RECT r{};
    MONITORINFO monitor{sizeof(MONITORINFO)};
    if (!GetWindowRect(frame,&r) || !GetMonitorInfoW(MonitorFromWindow(frame,MONITOR_DEFAULTTONEAREST),&monitor))return;
    const auto work=monitor.rcWork;
    const auto w=work.right-work.left,h=work.bottom-work.top;
    const bool fillsWork=r.right-r.left>=w-4 && r.bottom-r.top>=h-4;
    if(!fillsWork && r.top>=work.top && r.top<work.bottom-24 && r.right>work.left+40 && r.left<work.right-40)return;
    const int width=juce::jmin<int>(w,fillsWork?w*4/5:r.right-r.left);
    const int height=juce::jmin<int>(h,fillsWork?h*4/5:r.bottom-r.top);
    const int x=fillsWork?work.left+(w-width)/2:juce::jlimit<int>(work.left,work.right-width,r.left);
    const int y=fillsWork?work.top+(h-height)/2:juce::jlimit<int>(work.top,work.bottom-height,r.top);
    SetWindowPos(frame,nullptr,x,y,width,height,SWP_NOZORDER|SWP_NOACTIVATE);
}
inline RECT fittedWorkArea(const MONITORINFO& monitor, bool bottomAutoHides) {
    auto target=monitor.rcWork;
    const auto gap=monitor.rcMonitor.bottom-target.bottom;
    if (bottomAutoHides && gap>=0 && gap<=2) target.bottom=monitor.rcMonitor.bottom;
    return target;
}
inline RECT outerFrameForVisibleArea(RECT target, RECT outer, RECT visible) {
    return {target.left+outer.left-visible.left, target.top+outer.top-visible.top,
            target.right+outer.right-visible.right, target.bottom+outer.bottom-visible.bottom};
}
class FloatingFrame {
    HWND last = nullptr;
    RECT fitted{};
public:
    bool isFloating(void* view) const { return floatingEditorWindow(static_cast<HWND>(view)) != nullptr; }
    void close(void* view) { closeFloatingEditor(static_cast<HWND>(view)); }
    void restore(void* view) {
        last = nullptr;
        fitted = {};
        restoreFloatingEditor(static_cast<HWND>(view));
    }
    bool maximize(void* view) {
        const auto frame = floatingEditorWindow(static_cast<HWND>(view));
        if (!frame) { last = nullptr; return false; }
        if (frame != last) {
            last = frame;
            fitted = {};
            if (!IsZoomed(frame)) ShowWindow(frame, SW_MAXIMIZE);
        }
        if (!IsZoomed(frame)) { fitted = {}; return false; }
        MONITORINFO monitor{sizeof(MONITORINFO)};
        if (!GetMonitorInfoW(MonitorFromWindow(frame, MONITOR_DEFAULTTONEAREST), &monitor)) return true;
        bool bottomAutoHides=false;
        const auto gap=monitor.rcMonitor.bottom-monitor.rcWork.bottom;
        if (gap>0 && gap<=2) {
            APPBARDATA bar{sizeof(APPBARDATA)};
            bar.uEdge = ABE_BOTTOM;
            bar.rc = monitor.rcMonitor;
            bottomAutoHides=SHAppBarMessage(ABM_GETAUTOHIDEBAREX, &bar)!=0;
        }
        const auto target=fittedWorkArea(monitor,bottomAutoHides);
        if (EqualRect(&target, &fitted)) return true;
        RECT real{}, visible{};
        if (!GetWindowRect(frame, &real)) return true;
        if (FAILED(DwmGetWindowAttribute(frame, DWMWA_EXTENDED_FRAME_BOUNDS, &visible, sizeof(visible))))
            visible = real;
        // DWM reports the visible frame; GetWindowRect also includes invisible resize borders.
        const auto bounds=outerFrameForVisibleArea(target,real,visible);
        if (EqualRect(&target, &visible) || SetWindowPos(frame, nullptr, bounds.left, bounds.top,
                                                        bounds.right-bounds.left, bounds.bottom-bounds.top,
                                                        SWP_NOZORDER | SWP_NOACTIVATE))
            fitted = target;
        return true;
    }
};
}
#elif JUCE_MAC
namespace qqprism_bridge {
class FloatingFrame {
public:
    bool isFloating(void*) const;
    void close(void*);
    void restore(void*);
    bool maximize(void*);
private:
    void* last = nullptr;
    juce::Rectangle<double> normal, fitted;
};
}
#endif
