// Native, non-elevated macOS installer. The payloads are previously sealed components.
// Never run an inner pkg script or write to an existing bundle during assembly.
import AppKit
import CryptoKit
import Darwin

let fm = FileManager.default
let zh = Locale.preferredLanguages.first?.hasPrefix("zh") ?? false
func L(_ cn:String,_ en:String)->String { zh ? cn : en }
func problem(_ text:String)->NSError { NSError(domain:"QQ Daddy Setup",code:1,userInfo:[NSLocalizedDescriptionKey:text]) }
extension URL {
    func child(_ path:String)->URL { appendingPathComponent(path) }
    var exists:Bool { fm.fileExists(atPath:path) }
    var parent:URL { deletingLastPathComponent() }
    var link:Bool { (try? fm.destinationOfSymbolicLink(atPath:path)) != nil }
}
func mkdir(_ url:URL) throws {
    try fm.createDirectory(at:url,withIntermediateDirectories:true)
}
func uniqueDir(_ base:URL,_ label:String="Stage") throws -> URL {
    let p=base.child(".QQ-Daddy-\(label)-\(UUID().uuidString)")
    try fm.createDirectory(at:p,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
    return p
}
func hash(_ f:URL) throws -> String {
    let h=try FileHandle(forReadingFrom:f)
    defer { try? h.close() }
    var digest=SHA256()
    while let block=try h.read(upToCount:1048576), !block.isEmpty { digest.update(data:block) }
    return digest.finalize().map{String(format:"%02x",$0)}.joined()
}
func run(_ bin:String,_ args:[String]) throws {
    let p=Process()
    p.executableURL=URL(fileURLWithPath:bin)
    p.arguments=args
    p.standardOutput=FileHandle.nullDevice
    try p.run()
    p.waitUntilExit()
    guard p.terminationStatus==0 else { throw problem(L("安装校验失败，请检查磁盘空间和安装包。","Installation failed. Check free space and the package.")+" (\(bin) \(p.terminationStatus))") }
}
func verify(_ bundle:URL) throws {
    try run("/usr/bin/codesign",["--verify","--deep","--strict",bundle.path])
}
func properties(_ bundle:URL)->[String:Any] {
    (NSDictionary(contentsOf:bundle.child("Contents/Info.plist")) as? [String:Any]) ?? [:]
}
func physicalArch()->String {
    var flag:Int32=0
    var size=MemoryLayout<Int32>.size
    if sysctlbyname("hw.optional.arm64",&flag,&size,nil,0)==0 && flag==1 {return "arm64"}
    #if arch(arm64)
    return "arm64"
    #else
    if sysctlbyname("sysctl.proc_translated",&flag,&size,nil,0)==0 && flag==1 {return "arm64"}
    return "x86_64"
    #endif
}
struct Package:Decodable {
    let bytes:Int64
    let sha256:String
}
struct Settings:Codable {
    var folder:String
    var resourceFolder:String?
    var previousResourceFolder:String?
}
// An isolated Intel fixture must exercise its own payload even on Apple Silicon.
// The production installer always follows the physical Mac.
#if INSTALL_TEST && arch(x86_64)
let cpu="x86_64"
#else
let cpu=physicalArch()
#endif
let modelKeys=["drumsep5","drumsep6","htdemucs","karaoke","sw6"]
let parts=modelKeys+["runtime-"+cpu,"worker-"+cpu]
let appName="QQ Daddy.app"
let appID="com.qingaudio.qqdaddy"
let resources="Contents/Resources"
let resourceFolder="Install QQ Daddy Resources.app"
let mainFolder="Install QQ Daddy.app"
let plugs=["VST3/QQ Daddy.vst3","Components/QQ Daddy.component"]
let version="1.5.37"
let cver="1.0.0"

final class Installer {
    let home:URL, global:URL, root:URL, state:URL
    let role:String
    let index:[String:Package]
    let saved:Settings?
    var outer:URL?
    var progress:(String)->Void = { print($0) }
    var isLite:Bool {role=="lite"}
    var isResources:Bool {role=="resources"}
    var title:String {isLite ? "QQ Daddy Lite "+version : isResources ? "QQ Daddy Resources "+cver+" · "+version : "QQ Daddy "+version}
    init(root:URL, home:URL, global:URL) throws {
        self.home=home
        self.global=global
        self.root=root
        role=properties(root)["QQInstallerRole"] as? String ?? ""
        guard ["full","resources","lite"].contains(role) else {throw problem("Invalid QQ Daddy installer")}
        index=try JSONDecoder().decode([String:Package].self,from:Data(contentsOf:root.child(resources+"/payload.json")))
        let prefs=home.child("Library/Application Support/Qing Audio/QQ Daddy")
        state=prefs.child(role=="lite" ? "lite-install.json" : "full-install.json")
        saved=(try? Data(contentsOf:state)).flatMap{try? JSONDecoder().decode(Settings.self,from:$0)}
    }
    var previous:URL {
        if let path=saved?.folder, path.hasPrefix("/") {return URL(fileURLWithPath:path,isDirectory:true)}
        let apps=global.child("Applications")
        let mine=home.child("Applications")
        if mine.child(appName).exists && !apps.child(appName).exists {return mine}
        return apps
    }
    var previousResources:URL {
        if let path=saved?.resourceFolder,path.hasPrefix("/") {return URL(fileURLWithPath:path,isDirectory:true)}
        return state.parent
    }
    func save(_ dest:URL,_ location:URL) throws {
        try mkdir(state.parent)
        var next=Settings(folder:dest.path)
        if !isLite {
            next.resourceFolder=location.path
            next.previousResourceFolder=location.path==saved?.resourceFolder ? saved?.previousResourceFolder : saved?.resourceFolder
        }
        try JSONEncoder().encode(next).write(to:state,options:.atomic)
    }
    func locate(_ k:String)->URL? {
        let p=root.parent
        var dirs=[root.child(resources+"/Data"),p.child("StemResources"),p.child(resourceFolder+"/"+resources+"/Data"),p.child(mainFolder+"/"+resources+"/Data")]
        if let outer=outer {
            dirs += [outer,outer.child("StemResources"),outer.child(resources+"/Data"),outer.child(resourceFolder+"/"+resources+"/Data"),outer.child(mainFolder+"/"+resources+"/Data")]
        }
        return dirs.map{$0.child(k+".qqdata")}.first{$0.exists && !$0.link}
    }
    func checked(_ k:String, _ file:URL) throws {
        guard let spec=index[k],!file.link,(try fm.attributesOfItem(atPath:file.path)[.size] as? NSNumber)?.int64Value==spec.bytes,try hash(file)==spec.sha256 else {
            throw problem(L("数据校验失败，请重新取得安装包。","Damaged package. Obtain a fresh copy.")+" "+k)
        }
    }
    func unpack(_ key:String,_ dir:URL) throws -> URL {
        guard let source=locate(key) else {throw problem(L("缺少安装数据","Missing installer data")+" "+key)}
        progress(L("正在验证和展开 ","Verifying and expanding ")+key)
        let pkg=dir.child(key+".pkg")
        try fm.copyItem(at:source,to:pkg)
        try checked(key,pkg)
        let target=dir.child(key)
        try run("/usr/sbin/pkgutil",["--expand-full",pkg.path,target.path])
        try fm.removeItem(at:pkg)
        return target.child("Payload")
    }
    // Resources live outside the signed app, on the volume selected by the user.
    // Only the inventory embedded by the builder authorizes a member for reuse.
    func inventory() throws -> [(String,String)] {
        let blob=try String(contentsOf:root.child(resources+"/"+cpu+".list"),encoding:.utf8)
        var rows=[(String,String)](), unique=Set<String>()
        for line in blob.split(separator:"\n") {
            let path=String(line.dropFirst(66)), digest=String(line.prefix(64))
            guard digest.count==64,digest.allSatisfy({ $0.isHexDigit }),
                  path.hasPrefix("Models/") || path.hasPrefix("Stem Engine/"),
                  !path.split(separator:"/").contains(".."), unique.insert(path).inserted
                  else {throw problem("Invalid resource inventory")}
            rows.append((path,digest))
        }
        guard !rows.isEmpty else {throw problem("Missing resource inventory")}
        return rows
    }
    func validateResources(_ tree:URL,_ rows:[(String,String)]) throws {
        let prefix=tree.resolvingSymlinksInPath().path+"/"
        guard !tree.link,tree.exists else {throw problem("Resource folder unavailable")}
        for (path,digest) in rows {
            let f=tree.child(path)
            guard f.exists,!f.link,f.resolvingSymlinksInPath().path.hasPrefix(prefix),
                  try hash(f)==digest else {throw problem("Resource verification failed: "+path)}
        }
    }
    func reuse(_ source:URL,_ draft:URL,_ rows:[(String,String)]) throws {
        let prefix=source.resolvingSymlinksInPath().path+"/"
        for (path,digest) in rows {
            var src=source.child(path)
            if path.hasPrefix("Stem Engine/") || path.hasPrefix("Models/MSST/") {
                let patch=root.child(resources+"/RuntimeUpdate/"+cpu+"/"+digest+".bin")
                if patch.exists && !patch.link {src=patch}
            }
            guard src.exists,!src.link,(src.resolvingSymlinksInPath().path.hasPrefix(prefix) ||
                src.resolvingSymlinksInPath().path.hasPrefix(root.resolvingSymlinksInPath().path+"/")) else {throw problem("Not reusable: "+path)}
            let dst=draft.child(path)
            try mkdir(dst.parent)
            try fm.copyItem(at:src,to:dst)
        }
        try validateResources(draft,rows)
    }
    func install(_ dest:URL, _ resourceParent:URL) throws -> String {
        let resourceDir=resourceParent.child("QQ Daddy Resources")
        let app=dest.child(appName)
        let paths=isLite ? [dest] : (isResources ? [resourceParent] : [dest,resourceParent])
        guard !paths.contains(where:{$0.pathComponents.contains(where:{$0.lowercased().hasSuffix(".app")})}),
              isLite || !(dest.path+"/").hasPrefix(resourceDir.path+"/")
              else {throw problem(L("请分别选择应用和资源的上级文件夹。","Select parent folders for the app and resources."))}
        for folder in paths where folder.path.hasPrefix("/Volumes/") {
            // A main-only upgrade must not require an unplugged existing library.
            if role=="full" && folder==resourceParent && folder != dest &&
               folder.path==saved?.resourceFolder && !parts.allSatisfy({locate($0) != nil}) {continue}
            let components=folder.pathComponents
            guard components.count>2,URL(fileURLWithPath:"/Volumes").child(components[2]).exists else {
                throw problem(L("请连接所选磁盘，或更改安装位置。","Connect the selected drive or choose another location."))
            }
        }
        if !isResources {try mkdir(dest)}
        try mkdir(state.parent)
        let lock=state.parent.child("setup.lock").path.withCString{Darwin.open($0,O_RDWR|O_CREAT|O_NOFOLLOW,0o600)}
        guard lock>=0 else {throw problem("Cannot open setup.lock")}
        defer {close(lock)}
        guard flock(lock,LOCK_EX|LOCK_NB)==0 else {throw problem(L("另一个安装器正在运行。","Another installer is running."))}
        let old=app.exists ? app : previous.child(appName)
        let validOld=properties(old)["CFBundleIdentifier"] as? String == appID && !old.link && !old.child(resources+"/edition-lite").exists
        let legacy=validOld && old.child(resources+"/Models/DrumSep5/drumsep.onnx").exists
        let gotAll=parts.allSatisfy{locate($0) != nil}
        if isResources && !gotAll {throw problem(L("分轨资源缺失，请重新解压 Resources 安装包或选择数据位置。","Extract the Resources installer again or locate its data."))}
        if !isResources && (app.link || (app.exists && properties(app)["CFBundleIdentifier"] as? String != appID)) {throw problem(L("目标目录已有同名的其他应用。","Another application has the same name."))}
        var staged=[(URL,URL,URL)](), committed=[(URL,URL?)]()
        var scratch=[URL]()
        defer {for dir in scratch {try? fm.removeItem(at:dir)}}
        var ready=false, reused=false
        if !isLite {
            let rows=try inventory()
            let marker=".qq-daddy-stems"
            let original=previousResources.child("QQ Daddy Resources")
            let existing=resourceDir.exists
            let known=existing && !resourceDir.link && resourceDir.child(marker).exists && !resourceDir.child(marker).link
            if resourceDir.link || (existing && !known) {
                throw problem(L("此位置有未知的同名文件夹，请另选资源目录。","Unrecognized QQ Daddy Resources folder. Choose a different location."))
            }
            progress(L("正在检查分轨资源…","Checking stem resources…"))
            if known, (try? validateResources(resourceDir,rows)) != nil {
                ready=true
                reused=true
            } else if gotAll || legacy || original.child(marker).exists {
                try mkdir(resourceParent)
                let work=try uniqueDir(resourceParent)
                scratch.append(work)
                var draft=work.child("data")
                let src=legacy ? old.child(resources) : original
                if !isResources && src.exists && !src.link {
                    do {try reuse(src,draft,rows);reused=true}
                    catch {if !gotAll {throw problem(L("分轨资源不完整，请用 Resources 安装器修复。","Please repair incomplete resources with Resources Setup."))}}
                }
                if !reused {
                    guard gotAll else {throw problem("Incomplete resource package")}
                    draft=work.child("fresh")
                    try mkdir(draft)
                    for part in parts {
                        let piece=try unpack(part,work)
                        try run("/usr/bin/ditto",[piece.path,draft.path])
                        try fm.removeItem(at:piece.parent)
                    }
                    try validateResources(draft,rows)
                }
                // Preserve optional downloads. The old tree is also retained for rollback.
                if known {
                    let song=resourceDir.child("Models/Song")
                    if song.exists && !song.link && song.resolvingSymlinksInPath().path.hasPrefix(resourceDir.path+"/") {
                        for file in try fm.contentsOfDirectory(at:song,includingPropertiesForKeys:[.isRegularFileKey]) {
                            let dst=draft.child("Models/Song").child(file.lastPathComponent)
                            if !dst.exists, !file.link, (try file.resourceValues(forKeys:[.isRegularFileKey])).isRegularFile==true {
                                try fm.copyItem(at:file,to:dst)
                            }
                        }
                    }
                }
                try Data(cver.utf8).write(to:draft.child(marker),options:.atomic)
                staged.append((draft,resourceDir,resourceParent.child(".QQ-Daddy-Backup-"+UUID().uuidString)))
                ready=true
            }
        }
        var items=[(URL,URL)]()
        if !isResources {
            let work=try uniqueDir(dest)
            scratch.append(work)
            let key=(isLite ? "lite-" : "full-")+cpu
            let payload=try unpack(key,work)
            let next=payload.child("Applications/"+appName)
            guard properties(next)["CFBundleIdentifier"] as? String == appID,
                  properties(next)["CFBundleShortVersionString"] as? String==version,
                  next.child(resources+"/edition-lite").exists==isLite else {throw problem("Package identity mismatch")}
            if !isLite {
                let sealed=try String(contentsOf:next.child(resources+"/external-stems.list"),encoding:.utf8)
                let expected=try inventory().map{ $0.1+"  "+$0.0 }
                guard Set(sealed.split(separator:"\n").map(String.init)) == Set(expected) else {throw problem("Incompatible resource inventory")}
            }
            progress(L("正在验证主程序和插件…","Checking the application and plug-ins…"))
            try verify(next)
            items.append((next,app))
            for plugin in plugs {
                let rel="Library/Audio/Plug-Ins/"+plugin
                let src=payload.child(rel)
                try verify(src)
                let system=global.child(rel),user=home.child(rel)
                let targets=[system,user].filter{$0.exists || $0.link}
                for target in (targets.isEmpty ? [user] : targets) {
                    if target.exists {
                        let info=properties(target)
                        guard !target.link, let ident=info["CFBundleIdentifier"] as? String, ident==properties(src)["CFBundleIdentifier"] as? String else {throw problem("Unexpected plug-in: "+target.path)}
                        if info["CFBundleShortVersionString"] as? String==version && (try? verify(target)) != nil && (try? run("/usr/bin/diff",["-qr",src.path,target.path])) != nil {continue}
                    }
                    items.append((src,target))
                }
            }
        }
        progress(L("正在安装…","Installing…"))
        for (src,target) in items {
            try mkdir(target.parent)
            let temp=try uniqueDir(target.parent)
            scratch.append(temp)
            let draft=temp.child(target.lastPathComponent)
            let backup=target.parent.child(".QQ-Daddy-Backup-"+UUID().uuidString)
            staged.append((draft,target,backup))
            if target==app {try fm.moveItem(at:src,to:draft)}
            else {try fm.copyItem(at:src,to:draft)}
            try verify(draft)
        }
        do {
            for (draft,target,backup) in staged {
                let exists=target.exists
                if exists {try fm.moveItem(at:target,to:backup)}
                committed.append((target,exists ? backup:nil))
                try fm.moveItem(at:draft,to:target)
            }
            try save(dest,resourceParent)
        } catch {
            for (target,backup) in committed.reversed() {
                if target.exists {try? fm.moveItem(at:target,to:target.parent.child(".QQ-Daddy-Incomplete-"+UUID().uuidString))}
                if let b=backup {try? fm.moveItem(at:b,to:target)}
            }
            throw error
        }
        if isResources {
            let label=L("分轨资源已就绪。","Stem resources installed.")+"\n"+resourceDir.path
            return label+(app.child(resources+"/external-stems.list").exists ? "" : L("\n请安装本版本体。","\nInstall the matching application."))
        }
        let summary=L("安装完成。","Installed.")+"\n"+app.path
        if isLite {return summary}
        if !ready {return summary+L("\n请连接资源盘或运行 Resources 安装器完成分轨配置。","\nReconnect the resource drive or run Resources Setup to enable separation.")}
        return summary+"\n"+(reused ? L("已复用分轨资源。","Reused stem resources. "):"")+resourceDir.path
    }
}

final class Panel:NSObject, NSApplicationDelegate {
    var setup:Installer!
    let window=NSWindow(contentRect:NSRect(x:0,y:0,width:548,height:403),styleMask:[.titled,.closable],backing:.buffered,defer:false)
    let status=NSTextField(wrappingLabelWithString:"")
    let path=NSTextField()
    let stemPath=NSTextField()
    let chooseStems=NSButton()
    let go=NSButton()
    let choose=NSButton()
    let from=NSButton()
    let spin=NSProgressIndicator()
    var busy=false
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    func applicationShouldTerminate(_ sender:NSApplication)->NSApplication.TerminateReply {busy ? .terminateCancel : .terminateNow}
    func applicationDidFinishLaunching(_ n:Notification) {
        do { setup=try Installer(root:Bundle.main.bundleURL,home:fm.homeDirectoryForCurrentUser,global:URL(fileURLWithPath:"/")) }
        catch {NSAlert(error:error).runModal();NSApp.terminate(nil);return}
        window.title=L("安装 ","Install ")+setup.title
        window.isReleasedWhenClosed=false
        let view=window.contentView!
        func label(_ s:String,_ y:CGFloat,_ h:CGFloat=23,_ size:CGFloat=13)->NSTextField {
            let t=NSTextField(wrappingLabelWithString:s)
            t.frame=NSRect(x:28,y:y,width:492,height:h)
            t.font=NSFont.systemFont(ofSize:size,weight:size>=18 ? .semibold : .regular)
            view.addSubview(t);return t
        }
        _=label(setup.title,343,34,24)
        let a=cpu=="arm64" ? "Apple Silicon" : "Intel"
        let detail=setup.isLite ? L("包含主程序、VST3 和 AU，无需分轨资源。","Includes the app, VST3 and AU. No stem resources needed.") :
            setup.isResources ? L("单独安装分轨资源，保留本体所在位置。","Install resources without changing the app location.") :
            L("首次安装请同时取得本体与分轨资源。可分盘安装，更新时复用兼容资源。","Get both the app and Resources for the first install. Select separate drives if needed. Updates reuse compatible resources.")
        _=label(a+"   ·   "+detail,284,54)
        _=label(L("应用所在文件夹","Application folder"),255)
        path.stringValue=setup.previous.path
        path.frame=NSRect(x:28,y:221,width:380,height:26);view.addSubview(path)
        func button(_ b:NSButton,_ t:String,_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ f:Selector){
            b.frame=NSRect(x:x,y:y,width:w,height:34);b.title=t;b.bezelStyle = .rounded
            b.target=self;b.action=f;view.addSubview(b)
        }
        button(choose,L("更改…","Change…"),410,217,114,#selector(selectPath))
        path.isEditable = !setup.isResources
        choose.isEnabled = !setup.isResources
        if !setup.isLite {
            _=label(L("分轨资源位置（将在这里创建 QQ Daddy Resources）","Stem location (creates QQ Daddy Resources inside)"),182)
            stemPath.stringValue=setup.previousResources.path
            stemPath.frame=NSRect(x:28,y:148,width:380,height:26);view.addSubview(stemPath)
            button(chooseStems,L("更改…","Change…"),410,144,114,#selector(selectStemPath))
        }
        if !setup.isLite {button(from,L("选择安装数据…","Locate installer data…"),22,20,215,#selector(selectData))}
        button(go,L("安装","Install"),400,20,126,#selector(start));go.keyEquivalent="\r"
        status.stringValue=L("请先保存工程并退出 DAW、QQ Host 和 QQ Daddy。","Save projects and quit all DAWs, QQ Host and QQ Daddy first.")
        status.frame=NSRect(x:28,y:70,width:492,height:57);view.addSubview(status)
        spin.style = .spinning;spin.frame=NSRect(x:360,y:24,width:22,height:22);spin.isDisplayedWhenStopped=false;view.addSubview(spin)
        window.center();window.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true)
    }
    @objc func selectPath() {
        let p=NSOpenPanel()
        p.canChooseDirectories=true;p.canChooseFiles=false;p.canCreateDirectories=true
        p.directoryURL=URL(fileURLWithPath:path.stringValue)
        if p.runModal() == .OK, let u=p.url {path.stringValue=u.path}
    }
    @objc func selectStemPath() {
        let p=NSOpenPanel()
        p.canChooseDirectories=true;p.canChooseFiles=false;p.canCreateDirectories=true
        p.directoryURL=URL(fileURLWithPath:stemPath.stringValue)
        if p.runModal() == .OK, let u=p.url {stemPath.stringValue=u.path}
    }
    @objc func selectData() {
        let p=NSOpenPanel()
        p.canChooseDirectories=true;p.canChooseFiles=true
        p.message=L("选择解压后的另一个安装器、它所在的文件夹，或 StemResources 文件夹。","Choose the other extracted installer, its folder, or StemResources.")
        if p.runModal() == .OK, let u=p.url {setup.outer=u;status.stringValue=u.path}
    }
    func toggle(_ on:Bool) {
        busy=on
        for b in [chooseStems,from,go]{b.isEnabled = !on}
        choose.isEnabled = !on && !setup.isResources;stemPath.isEditable = !on;path.isEditable = !on && !setup.isResources;window.standardWindowButton(.closeButton)?.isEnabled = !on
        if on {spin.startAnimation(nil)} else {spin.stopAnimation(nil)}
    }
    @objc func start() {
        guard !busy else {return}
        let value=NSString(string:path.stringValue).expandingTildeInPath
        guard value.hasPrefix("/") else {status.stringValue=L("请先选择安装目录。","Select a destination first.");return}
        let dest=URL(fileURLWithPath:value,isDirectory:true).standardizedFileURL.resolvingSymlinksInPath()
        let requested=setup.isLite ? value : NSString(string:stemPath.stringValue).expandingTildeInPath
        guard requested.hasPrefix("/") else {status.stringValue=L("请选择资源位置。","Select the resource folder.");return}
        let location=URL(fileURLWithPath:requested,isDirectory:true).standardizedFileURL.resolvingSymlinksInPath()
        let names=["cubase","nuendo","qq host","qq daddy","qq score editor","logic pro","ableton live","studio one","reaper","bitwig studio","ace studio","pro tools","fl studio","garageband","fender studio"]
        if let app=NSWorkspace.shared.runningApplications.first(where:{app in
            let n=(app.localizedName ?? "").lowercased()
            return app.processIdentifier != ProcessInfo.processInfo.processIdentifier && names.contains(where:{n.hasPrefix($0)})
        }) {status.stringValue=L("请保存工程并退出 ","Save your project and quit ")+(app.localizedName ?? "DAW");return}
        toggle(true)
        setup.progress={s in DispatchQueue.main.async {self.status.stringValue=s}}
        DispatchQueue.global(qos:.userInitiated).async {
            let result=Result{try self.setup.install(dest,location)}
            DispatchQueue.main.async {
                self.toggle(false)
                let alert=NSAlert()
                alert.messageText=self.setup.title
                switch result {
                case .success(let text):
                    alert.informativeText=text;alert.runModal();NSApp.terminate(nil)
                case .failure(let error):
                    alert.alertStyle = .warning
                    alert.informativeText=error.localizedDescription+"\n"+L("若无写入权限，请改选个人应用程序目录 ~/Applications 或联系管理员。","For permission errors choose ~/Applications or ask the administrator.")
                    self.status.stringValue=error.localizedDescription;alert.runModal()
                }
            }
        }
    }
}

#if INSTALL_TEST
if CommandLine.arguments.dropFirst().elementsEqual(["--check-test-target"]) {print(cpu);exit(0)}
let args=CommandLine.arguments
let fixture=URL(fileURLWithPath:args[1],isDirectory:true)
precondition(fixture.lastPathComponent.hasPrefix("qq-install-test-") && fixture.exists)
let setup=try Installer(root:URL(fileURLWithPath:args[2]),home:fixture.child("home"),global:fixture.child("system"))
print(cpu,setup.title,"default",setup.previous.path)
let target=args[3]=="previous" ? setup.previous : fixture.child(args[3])
precondition(target.standardizedFileURL.path.hasPrefix(fixture.path+"/"))
let selection=args.count>4 ? fixture.child(args[4]) : setup.previousResources
precondition(selection.standardizedFileURL.path.hasPrefix(fixture.path+"/"))
do { print(try setup.install(target,selection)) } catch {print(error);exit(1)}
#else
// Exercise the actual signed executable without starting an installation.
if CommandLine.arguments.dropFirst().elementsEqual(["--check-compatibility"]) {
    do {
        let bundle=Bundle.main.bundleURL
        let setup=try Installer(root:bundle,home:fm.homeDirectoryForCurrentUser,global:URL(fileURLWithPath:"/"))
        guard let minimum=properties(bundle)["LSMinimumSystemVersion"] as? String,
              properties(bundle)["CFBundleShortVersionString"] as? String == version,
              setup.index[(setup.isLite ? "lite-" : "full-")+cpu] != nil else {
            throw problem("Invalid installer metadata")
        }
        print("QQ Daddy",version,setup.role,cpu,minimum)
        exit(0)
    } catch {
        print(error)
        exit(1)
    }
}
let delegate=Panel()
let app=NSApplication.shared
app.setActivationPolicy(.regular)
app.delegate=delegate
app.run()
#endif
