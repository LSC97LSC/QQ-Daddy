// Foreground-only, no process launch, keyboard/mouse emulation or prompts.
// Child emits one snapshot; the parent verifies the plan and may send one request.
#import <Cocoa/Cocoa.h>
#import <ApplicationServices/ApplicationServices.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>

static id attr(id object, NSString *key) {
    if(!object || CFGetTypeID((__bridge CFTypeRef)object)!=AXUIElementGetTypeID())return nil;
    CFTypeRef raw=nullptr;
    if(AXUIElementCopyAttributeValue((__bridge AXUIElementRef)object,(__bridge CFStringRef)key,&raw)!=kAXErrorSuccess)return nil;
    return CFBridgingRelease(raw);
}
static NSString* str(id s) {
    return [s isKindOfClass:NSString.class] && [s length]<=2048?s:@"";
}
static bool same(id a,id b) {
    return a && b && CFEqual((__bridge CFTypeRef)a,(__bridge CFTypeRef)b);
}
static bool enabled(id node) {
    return [attr(node,@"AXEnabled") isEqual:@YES];
}
static bool visit(id node, int depth, NSMutableArray* rows, NSMutableArray* buttons) {
    if (depth>18 || rows.count>=512)return false;
    if ([attr(node,@"AXHidden") isEqual:@YES])return true;
    NSString* role=str(attr(node,@"AXRole"));
    if(!role.length)return false;
    NSString* title=str(attr(node,@"AXTitle"));
    if(!title.length) title=str(attr(node,@"AXDescription"));
    id val=attr(node,@"AXValue");
    NSString* value=str(val);
    bool selected=[attr(node,@"AXSelected") isEqual:@YES];
    NSString* kind=role;
    if([role isEqual:@"AXButton"]){
        kind=@"ControlType.Button";
        if(([title isEqual:@"Export Audio"] || [title isEqual:@"导出音频"]) && enabled(node))
            [buttons addObject:node];
    } else if([role isEqual:@"AXTextField"] || [role isEqual:@"AXTextArea"])kind=@"ControlType.Edit";
    else if([role isEqual:@"AXComboBox"] || [role isEqual:@"AXPopUpButton"])kind=@"ControlType.ComboBox";
    else if([role isEqual:@"AXCheckBox"] || [role isEqual:@"AXRadioButton"]){
        if([val isEqual:@1] || [val isEqual:@0]){
            selected=[val boolValue];value=selected?@"On":@"Off";
        }
    }
    [rows addObject:@{@"kind":kind,@"text":title,@"value":value,@"selected":@(selected),
                      @"enabled":@(enabled(node)),@"id":str(attr(node,@"AXIdentifier"))}];
    id children=attr(node,@"AXChildren");
    if(children && ![children isKindOfClass:NSArray.class])return false;
    for(id child in children)if(!visit(child,depth+1,rows,buttons))return false;
    return true;
}
static bool front(NSRunningApplication *app) {
    return app && !app.terminated && app.active && app.processIdentifier==NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
}
static bool supported(NSString *bundle,NSString *version) {
    return [[bundle lowercaseString] isEqual:@"com.steinberg.cubase14"] && [version hasPrefix:@"14."];
}
static NSDictionary* snapshot(NSRunningApplication *app,id root,id* win,id* button){
    if(!front(app))return nil;
    id window=attr(root,@"AXFocusedWindow");
    id owner=attr(root,@"AXMainWindow");
    if(!window || !owner || same(owner,window) || [attr(window,@"AXMinimized") isEqual:@YES])return nil;
    NSString* title=str(attr(window,@"AXTitle"));
    if(![@[@"Export Audio Mixdown",@"导出音频缩混",@"音频缩混"] containsObject:title])return nil;
    NSString* parent=str(attr(owner,@"AXTitle"));
    if(!parent.length)return nil;
    NSMutableArray *rows=[NSMutableArray array],*buttons=[NSMutableArray array];
    if(!visit(window,0,rows,buttons) || buttons.count!=1 || !front(app) ||
        !same(window,attr(root,@"AXFocusedWindow")) || !same(owner,attr(root,@"AXMainWindow")))return nil;
    *win=window; *button=buttons.firstObject;
    return @{@"pid":@(app.processIdentifier),@"start":@(app.launchDate.timeIntervalSince1970),
             @"window":str(attr(window,@"AXIdentifier")),@"title":title,@"owner":parent,
             @"document":str(attr(owner,@"AXDocument")),@"document_modified":@([attr(owner,@"AXEdited") isEqual:@YES]),@"controls":rows};
}
int main(int argc,char** argv){
    @autoreleasepool {
        if(argc==2 && !strcmp(argv[1],"--self-test")){
            return supported(@"com.steinberg.cubase14",@"14.0.41") &&
                !supported(@"com.steinberg.cubase15",@"15.0") &&
                !supported(@"org.example.editor",@"14.0")?0:1;
        }
        bool project=argc==4 && !strcmp(argv[1],"--project");
        if(!project && (argc!=2 || strcmp(argv[1],"--inspect")))return 2;
        if(!AXIsProcessTrusted())return 10;
        NSRunningApplication *app=NSWorkspace.sharedWorkspace.frontmostApplication;
        if(!front(app)||!app.bundleURL||!app.launchDate||
           !supported(app.bundleIdentifier,[[NSBundle bundleWithURL:app.bundleURL] objectForInfoDictionaryKey:@"CFBundleShortVersionString"]))return 11;
        id root=CFBridgingRelease(AXUIElementCreateApplication(app.processIdentifier));
        AXUIElementSetMessagingTimeout((__bridge AXUIElementRef)root,0.25);
        if(project){
            if(app.processIdentifier!=atoi(argv[2]))return 11;
            id win=attr(root,@"AXFocusedWindow");
            if(!win || !same(win,attr(root,@"AXMainWindow")) ||
               [attr(win,@"AXMinimized") isEqual:@YES] || [attr(win,@"AXEdited") isEqual:@YES])return 12;
            NSString* raw=str(attr(win,@"AXDocument"));
            NSString* doc=[raw hasPrefix:@"file:"]?[NSURL URLWithString:raw].path:raw;
            NSString* target=[NSString stringWithUTF8String:argv[3]];
            if(!doc.length || !target.length || ![doc.stringByResolvingSymlinksInPath
                isEqual:target.stringByResolvingSymlinksInPath] || !front(app))return 12;
            return 0;
        }
        id window=nil,button=nil;
        NSDictionary* first=snapshot(app,root,&window,&button);
        if(!first)return 12;
        NSData* data=[NSJSONSerialization dataWithJSONObject:first options:NSJSONWritingSortedKeys error:nil];
        if(!data.length || data.length>700000)return 13;
        puts([data base64EncodedStringWithOptions:0].UTF8String);
        fflush(stdout);
        char cmd[32]={};
        if(!fgets(cmd,sizeof cmd,stdin)||strcmp(cmd,"invoke-once\n"))return 0;
        id current=nil,next=nil;
        NSDictionary* final=snapshot(app,root,&current,&next);
        if(!final || ![final isEqual:first] || !same(window,current) || !same(next,button) ||
           !enabled(next) || !front(app) || !same(current,attr(root,@"AXFocusedWindow")))return 14;
        if(AXUIElementPerformAction((__bridge AXUIElementRef)next,kAXPressAction)!=kAXErrorSuccess)return 15;
        puts("invoked");fflush(stdout);
        return 0;
    }
}
