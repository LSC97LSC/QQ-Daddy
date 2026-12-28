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
    var pending:String?
}
let cpu=physicalArch()
let modelKeys=["drumsep5","drumsep6","htdemucs","karaoke","sw6"]
let parts=modelKeys+["runtime-"+cpu,"worker-"+cpu]
let appName="QQ Daddy.app"
let appID="com.qingaudio.qqdaddy"
let resources="Contents/Resources"
let resourceFolder="Install QQ Daddy Resources.app"
let mainFolder="Install QQ Daddy.app"
let plugs=["VST3/QQ Daddy.vst3","Components/QQ Daddy.component"]
let version="1.4.64"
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
    var title:String {isLite ? "QQ Daddy Lite "+version : isResources ? "QQ Daddy Resources "+cver : "QQ Daddy "+version}
    init(root:URL, home:URL, global:URL) throws {
        self.home=home
        self.global=global
        self.root=root
        role=properties(root)["QQInstallerRole"] as? String ?? ""
        guard ["full","resources","lite","complete"].contains(role) else {throw problem("Invalid QQ Daddy installer")}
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
    func save(_ dest:URL,_ pending:URL?=nil) throws {
        try mkdir(state.parent)
        try JSONEncoder().encode(Settings(folder:dest.path,pending:pending?.lastPathComponent)).write(to:state,options:.atomic)
    }
    var pending:URL? {
        guard let s=saved?.pending,s.hasPrefix(".QQ-Daddy-Pending-"),!s.contains("/"),let _=UUID(uuidString:String(s.suffix(36))) else {return nil}
        let url=previous.child(s)
        return url.exists && !url.link ? url : nil
    }
    func locate(_ k:String)->URL? {
        let p=root.parent
        var dirs=[root.child(resources+"/Data"),p.child("StemResources"),p.child(resourceFolder+"/"+resources+"/Data"),p.child(mainFolder+"/"+resources+"/Data")]
        if let outer=outer {
            dirs += [outer,outer.child("StemResources"),outer.child(resources+"/Data"),outer.child(resourceFolder+"/"+resources+"/Data"),outer.child(mainFolder+"/"+resources+"/Data")]
        }
        if let u=pending {dirs.append(u)}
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
    // A saved app already contains the exact signed file inventory. Never merge an
    // entire old runtime into a newer bundle. Reuse only the resources on the list.
    func reuse(_ old:URL,_ app:URL) throws {
        let blob=try String(contentsOf:root.child(resources+"/"+cpu+".list"),encoding:.utf8)
        let base=old.child(resources)
        let end=app.child(resources)
        // An architecture-specific extension can be rebuilt even when all stem models
        // stay unchanged. Only allow the sealed replacement named by the manifest hash.
        let bridge = root.child(resources + "/RuntimeUpdate/" + cpu)
        var last=""
        for line in blob.split(separator:"\n") {
            let path=String(line.dropFirst(66))
            guard !path.hasPrefix("/"),!path.split(separator:"/").contains("..") else {throw problem("Invalid resource path")}
            let src=base.child(path),dst=end.child(path)
            guard src.exists && !src.link && !dst.exists && !dst.link && src.resolvingSymlinksInPath().path.hasPrefix(base.resolvingSymlinksInPath().path+"/") else {throw problem("Not reusable: "+path)}
            if last != dst.parent.path {try mkdir(dst.parent);last=dst.parent.path}
            let digest = String(line.prefix(64))
            let update = bridge.child(digest + ".bin")
            if path.contains("/diffq/bitpack.") && path.hasSuffix("-darwin.so") && update.exists {
                guard digest.count == 64 && digest.allSatisfy({ $0.isHexDigit }) && !update.link else {
                    throw problem("Invalid runtime update")
                }
                try fm.copyItem(at:update,to:dst)
            } else {
                try fm.copyItem(at:src,to:dst)
            }
        }
        // Signature verification checks the exact expected bytes, including all models.
        try verify(app)
    }
    func stageOnly(_ keys:[String],_ dest:URL) throws -> String {
        let folder=try uniqueDir(dest,"Pending")
        var keep=false
        defer {if !keep {try? fm.removeItem(at:folder)}}
        for k in keys {
            guard let source=locate(k) else {throw problem(L("请选择完整的安装数据。","Select the complete installation data."))}
            progress(L("正在准备 ","Preparing ")+k)
            let to=folder.child(k+".qqdata")
            try fm.copyItem(at:source,to:to)
            try checked(k,to)
        }
        try save(dest,folder)
        keep=true
        return isResources ? L("分轨资源已就绪。请运行本体安装器，完成后再打开 QQ Daddy。","Resources are ready. Run the main installer to finish.") : L("本体已准备好。请运行 Resources 安装器完成安装。","Main package staged. Run the Resources installer to finish.")
    }
    func install(_ dest:URL) throws -> String {
        guard !dest.pathComponents.contains(where:{$0.lowercased().hasSuffix(".app")}) else {throw problem(L("请选择应用所在的文件夹。","Select the folder that will contain the app."))}
        try mkdir(dest)
        try mkdir(state.parent)
        let lock=state.parent.child("setup.lock").path.withCString{open($0,O_RDWR|O_CREAT|O_NOFOLLOW,0o600)}
        guard lock>=0 else {throw problem("Cannot open setup.lock")}
        defer {close(lock)}
        guard flock(lock,LOCK_EX|LOCK_NB)==0 else {throw problem(L("另一个安装器正在运行。","Another installer is running."))}
        let work=try uniqueDir(dest)
        defer {try? fm.removeItem(at:work)}
        let app=dest.child(appName)
        let old=app.exists ? app : previous.child(appName)
        let key=(isLite ? "lite-" : "full-")+cpu
        let validOld=properties(old)["CFBundleIdentifier"] as? String == appID && !old.link && !old.child(resources+"/edition-lite").exists
        let gotAll=parts.allSatisfy{locate($0) != nil}
        if isResources && !gotAll {throw problem(L("请保留 StemResources 文件夹，或选择其位置。","Keep the StemResources folder beside the installer or select its location."))}
        if app.link || (app.exists && properties(app)["CFBundleIdentifier"] as? String != appID) {throw problem(L("目标目录已有同名的其他应用。","Another application has the same name."))}
        if isResources && locate(key)==nil {
            if validOld && properties(old)["CFBundleShortVersionString"] as? String==version && app.exists && (try? verify(old)) != nil {
                return L("当前应用和分轨资源已通过完整性验证，无需重装。","Installed application and resources verified. No reinstall needed.")
            }
            return try stageOnly(parts,dest)
        }
        if !isLite && !isResources && !gotAll && !validOld {return try stageOnly([key],dest)}
        guard locate(key) != nil else {throw problem(L("请重新解压安装包。","Extract the installation package again."))}
        var payload=try unpack(key,work)
        var next=payload.child("Applications/"+appName)
        guard properties(next)["CFBundleIdentifier"] as? String == appID, properties(next)["CFBundleShortVersionString"] as? String==version, next.child(resources+"/edition-lite").exists==isLite else {throw problem("Package identity mismatch")}
        var reused=false
        if !isLite && validOld && !isResources {
            progress(L("正在检查已安装的分轨资源…","Checking installed resources…"))
            do {try reuse(old,next);reused=true}
            catch {
                if !gotAll {return try stageOnly([key],dest)}
                try fm.removeItem(at:payload.parent)
                payload=try unpack(key,work)
                next=payload.child("Applications/"+appName)
            }
        }
        if !isLite && !reused {
            for part in parts {
                let piece=try unpack(part,work)
                try run("/usr/bin/ditto",[piece.path,next.child(resources).path])
                try fm.removeItem(at:piece.parent)
            }
        }
        progress(L("正在验证主程序和插件…","Checking the application and plug-ins…"))
        try verify(next)
        var items=[(next,app)]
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
        progress(L("正在安装…","Installing…"))
        var staged=[(URL,URL,URL)](), committed=[(URL,URL?)]()
        defer {for (draft,_,_) in staged {if draft.parent.lastPathComponent.hasPrefix(".QQ-Daddy-Stage-") {try? fm.removeItem(at:draft.parent)}}}
        for (src,target) in items {
            try mkdir(target.parent)
            let temp=try uniqueDir(target.parent)
            let draft=temp.child(target.lastPathComponent)
            let backup=target.parent.child(".QQ-Daddy-Backup-"+UUID().uuidString)
            staged.append((draft,target,backup))
            if target==app {try fm.moveItem(at:src,to:draft)}
            else {try fm.copyItem(at:src,to:draft)}
            try verify(draft)
        }
        let pendingBefore=pending
        do {
            for (draft,target,backup) in staged {
                let exists=target.exists
                if exists {try fm.moveItem(at:target,to:backup)}
                committed.append((target,exists ? backup:nil))
                try fm.moveItem(at:draft,to:target)
            }
            try save(dest)
        } catch {
            for (target,backup) in committed.reversed() {
                if target.exists {try? fm.moveItem(at:target,to:target.parent.child(".QQ-Daddy-Incomplete-"+UUID().uuidString))}
                if let b=backup {try? fm.moveItem(at:b,to:target)}
            }
            throw error
        }
        // Consume only our own verified temporary payloads; never remove user data.
        if let dir=pendingBefore, let urls=try? fm.contentsOfDirectory(at:dir,includingPropertiesForKeys:nil), !urls.isEmpty,
           urls.allSatisfy({f in f.pathExtension=="qqdata" && (try? checked(f.deletingPathExtension().lastPathComponent,f)) != nil}) {
            for f in urls {try? fm.removeItem(at:f)}
            _=dir.path.withCString{rmdir($0)}
        }
        return L("安装完成。","Installed.")+(reused ? L("已复用分轨资源。"," Reused installed resources."):"")+"\n"+app.path
    }
}

final class Panel:NSObject, NSApplicationDelegate {
    var setup:Installer!
    let window=NSWindow(contentRect:NSRect(x:0,y:0,width:548,height:330),styleMask:[.titled,.closable],backing:.buffered,defer:false)
    let status=NSTextField(wrappingLabelWithString:"")
    let path=NSTextField()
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
        _=label(setup.title,270,34,24)
        let a=cpu=="arm64" ? "Apple Silicon" : "Intel"
        let detail=setup.isLite ? L("包含主程序、VST3 和 AU，无需分轨资源。","Includes the app, VST3 and AU. No stem resources needed.") :
            setup.isResources ? L("准备分轨资源。若同时检测到本体，将一起安装。","Prepares resources and installs the application if available.") :
            L("自动复用兼容资源。首次安装请将两个安装器解压到同一文件夹。","Reuses compatible resources. Extract both installers to the same folder for first use.")
        _=label(a+"   ·   "+detail,211,54)
        _=label(L("安装到此文件夹","Install in this folder"),182)
        path.stringValue=setup.previous.path
        path.frame=NSRect(x:28,y:148,width:380,height:26);view.addSubview(path)
        func button(_ b:NSButton,_ t:String,_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ f:Selector){
            b.frame=NSRect(x:x,y:y,width:w,height:34);b.title=t;b.bezelStyle = .rounded
            b.target=self;b.action=f;view.addSubview(b)
        }
        button(choose,L("更改…","Change…"),410,144,114,#selector(selectPath))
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
    @objc func selectData() {
        let p=NSOpenPanel()
        p.canChooseDirectories=true;p.canChooseFiles=true
        p.message=L("选择解压后的另一个安装器、它所在的文件夹，或 StemResources 文件夹。","Choose the other extracted installer, its folder, or StemResources.")
        if p.runModal() == .OK, let u=p.url {setup.outer=u;status.stringValue=u.path}
    }
    func toggle(_ on:Bool) {
        busy=on
        for b in [choose,from,go]{b.isEnabled = !on}
        path.isEditable = !on;window.standardWindowButton(.closeButton)?.isEnabled = !on
        if on {spin.startAnimation(nil)} else {spin.stopAnimation(nil)}
    }
    @objc func start() {
        guard !busy else {return}
        let value=NSString(string:path.stringValue).expandingTildeInPath
        guard value.hasPrefix("/") else {status.stringValue=L("请先选择安装目录。","Select a destination first.");return}
        let dest=URL(fileURLWithPath:value,isDirectory:true).standardizedFileURL.resolvingSymlinksInPath()
        let names=["cubase","nuendo","qq host","qq daddy","qq score editor","logic pro","ableton live","studio one","reaper","bitwig studio","ace studio","pro tools","fl studio","garageband","fender studio"]
        if let app=NSWorkspace.shared.runningApplications.first(where:{app in
            let n=(app.localizedName ?? "").lowercased()
            return app.processIdentifier != ProcessInfo.processInfo.processIdentifier && names.contains(where:{n.hasPrefix($0)})
        }) {status.stringValue=L("请保存工程并退出 ","Save your project and quit ")+(app.localizedName ?? "DAW");return}
        toggle(true)
        setup.progress={s in DispatchQueue.main.async {self.status.stringValue=s}}
        DispatchQueue.global(qos:.userInitiated).async {
            let result=Result{try self.setup.install(dest)}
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
let args=CommandLine.arguments
let fixture=URL(fileURLWithPath:args[1],isDirectory:true)
precondition(fixture.lastPathComponent.hasPrefix("qq-install-test-") && fixture.exists)
let setup=try Installer(root:URL(fileURLWithPath:args[2]),home:fixture.child("home"),global:fixture.child("system"))
print(cpu,setup.title,"default",setup.previous.path)
let target=args[3]=="previous" ? setup.previous : fixture.child(args[3])
precondition(target.standardizedFileURL.path.hasPrefix(fixture.path+"/"))
do { print(try setup.install(target)) } catch {print(error);exit(1)}
#else
let delegate=Panel()
let app=NSApplication.shared
app.setActivationPolicy(.regular)
app.delegate=delegate
app.run()
#endif
