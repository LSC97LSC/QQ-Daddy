#include <juce_gui_basics/juce_gui_basics.h>
#include "HostEditorWindow.h"
#import <AppKit/AppKit.h>

namespace qqprism_bridge {
namespace {
NSWindow* editorWindow(void* handle) {
    NSView* view = (__bridge NSView*)handle;
    NSWindow* window = [view window];
    if (!window || !window.isVisible || window.isMiniaturized || !window.contentView) return nil;
    NSString* title = window.title;
    if (!([title caseInsensitiveCompare:@"QQ Daddy"] == NSOrderedSame ||
          [title caseInsensitiveCompare:@"Extension: QQ Daddy"] == NSOrderedSame ||
          [title isEqualToString:@"扩展：QQ Daddy"])) return nil;
    const auto viewSize = [view convertRect:view.bounds toView:window.contentView].size;
    const auto content = window.contentView.bounds.size;
    return content.width > 0 && content.height > 0 && viewSize.width >= .75 * content.width &&
           viewSize.height >= .65 * content.height ? window : nil;
}
juce::Rectangle<double> rect(NSRect r) { return {r.origin.x, r.origin.y, r.size.width, r.size.height}; }
NSRect native(juce::Rectangle<double> r) { return NSMakeRect(r.getX(), r.getY(), r.getWidth(), r.getHeight()); }
}
bool FloatingFrame::isFloating(void* view) const { return editorWindow(view) != nil; }
void FloatingFrame::close(void* view) {
    NSWindow* window = editorWindow(view);
    if (window && (window.styleMask & NSWindowStyleMaskClosable)) [window performClose:nil];
}
bool FloatingFrame::maximize(void* view) {
    NSWindow* window = editorWindow(view);
    if (!window || !window.screen) { last = nullptr; return false; }
    if (window.styleMask & NSWindowStyleMaskFullScreen) return true;
    const auto target = rect(window.screen.visibleFrame);
    if (last != (__bridge void*)window) {
        last = (__bridge void*)window;
        normal = rect(window.frame);
        fitted = {};
    }
    if (target != fitted) {
        [window setFrame:native(target) display:YES];
        fitted = target;
    }
    return rect(window.frame) == target;
}
void FloatingFrame::restore(void* view) {
    NSWindow* window = editorWindow(view);
    if (window && window.screen && last == (__bridge void*)window && !normal.isEmpty() &&
        !(window.styleMask & NSWindowStyleMaskFullScreen)) {
        auto work = rect(window.screen.visibleFrame);
        if (normal == fitted) normal = work.withSizeKeepingCentre(work.getWidth()*.8,work.getHeight()*.8);
        [window setFrame:native(normal.constrainedWithin(work)) display:YES];
    }
    last = nullptr;
    fitted = {};
    normal = {};
}
}
