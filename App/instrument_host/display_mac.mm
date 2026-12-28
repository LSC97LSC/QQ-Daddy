// Private view rendering. No screen capture, window enumeration outside this
// helper, input events, App activation, or persistent audio-thread callbacks.
#import <Cocoa/Cocoa.h>
#import <QuartzCore/QuartzCore.h>
#include <cstring>
@interface QDPreviewPanel : NSPanel
@end
@implementation QDPreviewPanel
- (BOOL)canBecomeKeyWindow { return NO; }
- (BOOL)canBecomeMainWindow { return NO; }
- (void)orderWindow:(NSWindowOrderingMode)place relativeTo:(NSInteger)other {
    if (place==NSWindowOut) [super orderWindow:place relativeTo:other];
}
- (void)makeKeyAndOrderFront:(id)sender {}
@end
namespace qdd {
static QDPreviewPanel* panel;
bool prepareMacEditor(){
    @autoreleasepool {
        @try {
            if(![NSThread isMainThread]) return false;
            [NSApplication sharedApplication];
            if (![NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited] &&
                NSApp.activationPolicy!=NSApplicationActivationPolicyProhibited) return false;
            [NSApp finishLaunching];
            return true;
        } @catch(NSException*) {return false;}
    }
}
int runEditor(int(*body)(const char*,const char*),const char* path,const char* cid) {
    @autoreleasepool {
        @try { return prepareMacEditor() ? body(path,cid) : 21; }
        @catch(NSException*) { return 21; }
    }
}
void* createHost(){
    @autoreleasepool {
        @try {
            if(panel || ![NSThread isMainThread])return nullptr;
            panel=[[QDPreviewPanel alloc] initWithContentRect:NSMakeRect(-18000,-18000,800,600)
                       styleMask:NSWindowStyleMaskBorderless|NSWindowStyleMaskNonactivatingPanel
                       backing:NSBackingStoreBuffered defer:NO];
            [panel setReleasedWhenClosed:NO];
            panel.ignoresMouseEvents=YES;
            panel.excludedFromWindowsMenu=YES;
            panel.animationBehavior=NSWindowAnimationBehaviorNone;
            panel.contentView=[[NSView alloc] initWithFrame:NSMakeRect(0,0,800,600)];
            return (__bridge void*)panel.contentView;
        } @catch(NSException*){return nullptr;}
    }
}
void disposeHost(void*) {
    @autoreleasepool {
        @try { [panel orderOut:nil];[panel close]; } @catch(NSException*){}
        panel=nil;
    }
}
bool resizeHost(void* host,int w,int h) {
    @autoreleasepool {
        if(![NSThread isMainThread] || host!=(__bridge void*)panel.contentView)return false;
        @try { [panel setContentSize:NSMakeSize(w,h)]; return !panel.visible; }
        @catch(NSException*) {return false;}
    }
}
bool drawHost(void* host,int w,int h,unsigned char* bgra){
    @autoreleasepool {
        @try {
            NSView* parent=(__bridge NSView*)host;
            if(![NSThread isMainThread] || !parent || parent!=panel.contentView || panel.visible ||
               !parent.subviews.count || w!=NSWidth(parent.bounds) || h!=NSHeight(parent.bounds))return false;
            [parent layoutSubtreeIfNeeded];
            [parent displayIfNeeded];
            [CATransaction flush];
            NSBitmapImageRep* rep=[parent bitmapImageRepForCachingDisplayInRect:parent.bounds];
            if(!rep || rep.pixelsWide>2*w || rep.pixelsHigh>2*h || !rep.bitmapData)return false;
            std::memset(rep.bitmapData,0,rep.bytesPerPlane);
            [parent cacheDisplayInRect:parent.bounds toBitmapImageRep:rep];
            CGImageRef image=rep.CGImage;
            if(!image)return false;
            CGColorSpaceRef space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
            if(!space)return false;
            CGContextRef ctx=CGBitmapContextCreate(bgra,w,h,8,w*4,space,
                static_cast<uint32_t>(kCGImageAlphaPremultipliedFirst)|static_cast<uint32_t>(kCGBitmapByteOrder32Little));
            CGColorSpaceRelease(space);
            if(!ctx)return false;
            CGContextDrawImage(ctx,CGRectMake(0,0,w,h),image);
            CGContextRelease(ctx);
            return !panel.visible;
        } @catch(NSException*){return false;}
    }
}
} // namespace qdd
