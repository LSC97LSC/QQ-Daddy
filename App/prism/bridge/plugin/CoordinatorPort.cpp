#include "CoordinatorPort.h"
#include <juce_cryptography/juce_cryptography.h>
#if JUCE_WINDOWS
 #include <windows.h>
#else
 #include <unistd.h>
 #include <fcntl.h>
 #include <sys/file.h>
#endif
#include <algorithm>
#include <cmath>
#include <memory>
#include <sstream>
#include <locale>

namespace qqprism_bridge
{
using namespace juce;
namespace
{
constexpr int maxMessageBytes = 65536;
File rootFor(const String& environmentVariable, const String& defaultPath)
{
    const auto path = SystemStats::getEnvironmentVariable(environmentVariable, defaultPath);
    return File::isAbsolutePath(path) ? File(path) : File();
}
File analyzerFile()
{
    const auto configured = SystemStats::getEnvironmentVariable("QQ_DADDY_ANALYZER", {});
    if (configured.isNotEmpty())
        return File::isAbsolutePath(configured) ? File(configured) : File();
    const auto module = File::getSpecialLocation(File::currentExecutableFile);
   #if JUCE_WINDOWS
    const String executable = "QQ Daddy CLI.exe";
    const auto bundle = module.getParentDirectory().getSiblingFile("Resources").getChildFile(executable);
    if (bundle.existsAsFile()) return bundle;
    // A DAW may scan the portable edition's Plug-ins folder directly.
    const auto portable = module.getParentDirectory().getParentDirectory().getParentDirectory().getParentDirectory().getParentDirectory();
    if (portable.getChildFile("QQ Daddy Lite.exe").existsAsFile() && portable.getChildFile(executable).existsAsFile())
        return portable.getChildFile(executable);
    const String value = R"(\Software\Microsoft\Windows\CurrentVersion\Uninstall\{82903194-D52C-4127-ACA4-CC925EC33C11}_is1\InstallLocation)";
    for (const auto* hive : {"HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"})
        for (auto view : {WindowsRegistry::WoW64_64bit, WindowsRegistry::WoW64_32bit})
        {
            const auto path = WindowsRegistry::getValue(String(hive) + value, {}, view);
            if (File::isAbsolutePath(path))
            {
                const auto exe = File(path).getChildFile(executable);
                if (exe.existsAsFile()) return exe;
            }
        }
   #else
    const String executable = "QQ Daddy CLI";
    for (const auto& location : {module.getParentDirectory().getSiblingFile("Resources"),
              File::getSpecialLocation(File::globalApplicationsDirectory).getChildFile("QQ Daddy.app/Contents/MacOS")})
        if (location.getChildFile(executable).existsAsFile()) return location.getChildFile(executable);
   #endif
    return module.getSiblingFile(executable);
}
File tempRoot()
{
   #if JUCE_WINDOWS
    return rootFor("PRISM_AGENT_BRIDGE_TEMP_DIR", R"(D:\Codex\Temp\PrismAgentBridge)");
   #else
    return rootFor("PRISM_AGENT_BRIDGE_TEMP_DIR", File::getSpecialLocation(File::userApplicationDataDirectory).getChildFile("Caches/QQDaddy/IPC").getFullPathName());
   #endif
}
bool isToken(const String& s, int n)
{
    return s.length() == n && s.containsOnly("0123456789abcdefABCDEF");
}
bool sane(const RegionBinding& b)
{
    return isToken(b.documentId.removeCharacters("-"), 32)
        && b.sourceId.isNotEmpty() && b.modificationId.isNotEmpty()
        && b.sourceId.length() <= 4096 && b.modificationId.length() <= 4096
        && std::isfinite(b.sourceStartS) && b.sourceStartS >= 0
        && std::isfinite(b.durationS) && b.durationS > 0
        && std::isfinite(b.playbackStartS) && std::isfinite(b.sampleRate)
        && b.sampleRate > 0 && b.sourceFrames > 0 && (b.channels == 1 || b.channels == 2);
}
var object() { return var(new DynamicObject()); }
void put(var& v, const Identifier& key, const var& value) { v.getDynamicObject()->setProperty(key, value); }
var bindingJson(const RegionBinding& b)
{
    auto o = object();
    put(o, "document_id", b.documentId); put(o, "source_id", b.sourceId);
    put(o, "modification_id", b.modificationId); put(o, "region_name", b.regionName);
    put(o, "sequence_name", b.sequenceName); put(o, "source_start_s", b.sourceStartS);
    put(o, "source_duration_s", b.sourceDurationS); put(o, "duration_s", b.durationS); put(o, "playback_start_s", b.playbackStartS);
    put(o, "sample_rate_hz", b.sampleRate); put(o, "frames", b.sourceFrames);
    put(o, "channels", b.channels);
    return o;
}
String bindingKey(const RegionBinding& b)
{
    auto canonical = JSON::toString(bindingJson(b), true, 17);
    return SHA256(canonical.toUTF8()).toHexString();
}
bool storeText(const File& file, const String& value)
{
    TemporaryFile temp(file);
    return temp.getFile().replaceWithText(value, false, false, "\n") && temp.overwriteTargetFileWithTemporary();
}
bool store(const File& file, const var& value) { return storeText(file, JSON::toString(value, true, 17)); }
var readSmall(const File& file)
{
    const auto bytes = file.getSize();
    if (bytes <= 0 || bytes > maxMessageBytes) return {};
    return JSON::parse(file.loadFileAsString());
}
void identifyOwner(var& o)
{
   #if JUCE_WINDOWS
    FILETIME created {}, exited {}, kernel {}, user {};
    ULARGE_INTEGER birthday {};
    if (GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user))
    {
        birthday.LowPart = created.dwLowDateTime;
        birthday.HighPart = created.dwHighDateTime;
    }
    put(o, "owner_pid", static_cast<int>(GetCurrentProcessId()));
    put(o, "owner_created", String::toHexString(static_cast<int64>(birthday.QuadPart)));
   #else
    put(o, "owner_pid", static_cast<int>(getpid()));
   #endif
}
}

File scoreAnalyzerExecutable(){ return analyzerFile(); }

Result prepareSession(const RegionBinding& b, SessionPaths& paths, bool needAnalyzer)
{
    if (!sane(b)) return Result::fail("The selected ARA audio source or event range is invalid.");
    const auto analyzer = analyzerFile();
    if (needAnalyzer && !analyzer.existsAsFile())
        return Result::fail(CharPointer_UTF8("找不到 QQ Daddy 独立分析引擎。 / QQ Daddy CLI was not found in the installation."));
   #if JUCE_WINDOWS
    const auto scoreRoot=analyzer.getSiblingFile("Scores");
   #else
    const auto scoreRoot=File::getSpecialLocation(File::userApplicationDataDirectory).getChildFile("Application Support/QQ Daddy/Scores");
   #endif
    const auto folder = rootFor("PRISM_AGENT_BRIDGE_DATA_DIR",scoreRoot.getFullPathName());
    if (folder == File()) return Result::fail("Invalid score directory.");
    paths.sessionDir = folder.getChildFile("documents").getChildFile(b.documentId.removeCharacters("-").toLowerCase())
                             .getChildFile(bindingKey(b)).getChildFile(Uuid().toString());
    auto result = paths.sessionDir.createDirectory();
    if (result.failed()) return result;
    paths.wavFile = paths.sessionDir.getChildFile("source.wav");
    paths.scoreFile = paths.sessionDir.getChildFile("Review.qqscore");
    auto meta = bindingJson(b);
    put(meta, "schema", "qq-daddy.binding.v1");
    put(meta, "session_id", paths.sessionDir.getFileName());
    put(meta, "binding_key", bindingKey(b));
    identifyOwner(meta);
    return store(paths.sessionDir.getChildFile("binding.json"), meta) ? Result::ok()
            : Result::fail("Could not write the selected audio event's identity.");
}

Result launchSession(SessionPaths& paths)
{
    const auto analyzer = analyzerFile();
    if (!analyzer.existsAsFile() || paths.wavFile.getSize() < 44)
        return Result::fail("Could not locate the independent analyzer or its audio.");
    auto process = std::make_shared<ChildProcess>();
    const StringArray args{analyzer.getFullPathName(), "--analyze-audio", paths.wavFile.getFullPathName(),
                           paths.scoreFile.getFullPathName(), "--progress"};
    if (!process->start(args, 0)) return Result::fail("Could not start the QQ Daddy independent analyzer.");
    paths.analyzer = std::move(process);
    return Result::ok();
}

Result launchReference(SessionPaths& paths, const File& score, const String& revision)
{
    const auto analyzer = analyzerFile();
    if (!analyzer.existsAsFile() || !score.existsAsFile())
        return Result::fail("QQ Daddy CLI or the saved score could not be found.");
    paths.sessionDir = score.getParentDirectory();
    paths.scoreFile = score;
    paths.prismReference = true;
    auto process = std::make_shared<ChildProcess>();
    if (!process->start(StringArray{analyzer.getFullPathName(), "--prism-reference",
                                   score.getFullPathName(), revision}, 0))
        return Result::fail("Could not start Prism reference capture.");
    paths.analyzer = std::move(process);
    return Result::ok();
}

void requestClose(const SessionPaths& paths)
{
    if (sessionIsActive(paths)) paths.analyzer->kill();
}
bool sessionIsActive(const SessionPaths& paths)
{
    return paths.analyzer && paths.analyzer->isRunning();
}

PanelPort registerPanel()
{
    PanelPort panel;
    const auto temp = tempRoot();
    if (temp == File()) return panel;
    panel.id = Uuid().toString();
    panel.dir = temp.getChildFile("panels").getChildFile(panel.id);
    if (panel.dir.getChildFile("inbox").createDirectory().failed()
        || panel.dir.getChildFile("out").createDirectory().failed()) return {};
   #if !JUCE_WINDOWS
    const auto path=panel.dir.getChildFile("owner.lock").getFullPathName();
    const auto fd=::open(path.toRawUTF8(),O_RDWR|O_CREAT|O_CLOEXEC,0600);
    if(fd<0)return {};
    panel.ownerLock=std::shared_ptr<int>(new int(fd),[](int* owned){::close(*owned);delete owned;});
    if(::flock(fd,LOCK_EX|LOCK_NB)!=0)return {};
   #endif
    return panel;
}
void advertisePanel(const PanelPort& panel, const std::vector<RegionBinding>& regions, int selectedIndex)
{
    if (panel.dir == File()) return;
    auto value = object();
    put(value, "schema", "prism-bridge.panel.v1"); put(value, "panel_id", panel.id);
    identifyOwner(value); put(value, "selected_index", selectedIndex);
    Array<var> entries;
    std::vector<String> keys;
    for (const auto& b : regions)
    {
        auto item = bindingJson(b);
        const auto key = bindingKey(b);
        put(item, "analysis_state", b.analysisState); put(item, "score_file", b.scoreFile);
        put(item,"score_revision",b.scoreRevision);
        if(b.projectGrid.isObject()){
            const auto gridFile=panel.dir.getChildFile("grid-"+key+".json");
            if(key!=panel.gridKey||panel.currentGrid.getDynamicObject()!=b.projectGrid.getDynamicObject())
                if(store(gridFile,b.projectGrid)){panel.gridKey=key;panel.currentGrid=b.projectGrid;}
            if(key==panel.gridKey&&panel.currentGrid.getDynamicObject()==b.projectGrid.getDynamicObject())
                put(item,"grid_file",gridFile.getFullPathName());
        }
        if(b.analysisError.isNotEmpty())put(item,"analysis_error",b.analysisError);
        put(item, "binding_key", key); entries.add(item); keys.push_back(key);
    }
    put(value, "regions", var(entries));
    const auto json = JSON::toString(value, true, 17);
    if (panel.advertisement != json && storeText(panel.dir.getChildFile("panel.json"), json))
    {
        panel.advertisement = json;
        panel.keys = std::move(keys);
    }
}
bool consumeOpenRequest(const PanelPort& panel, int& index)
{
    if (panel.dir == File()) return false;
    const auto out = panel.dir.getChildFile("out");
    for (const auto& file : panel.dir.getChildFile("inbox").findChildFiles(File::findFiles, false, "*.open"))
    {
        const auto id = file.getFileNameWithoutExtension();
        if (! isToken(id, 32)) continue;
        const auto claimed = out.getChildFile(id + ".seen");
        if (! file.moveFileTo(claimed)) continue;
        const auto req = readSmall(claimed);
        const auto idx = static_cast<int>(req["index"]);
        const bool valid = req.isObject() && req["panel_id"].toString() == panel.id
                        && req["index"].isInt() && idx >= 0 && static_cast<size_t>(idx) < panel.keys.size()
                        && req["binding_key"].toString() == panel.keys[static_cast<size_t>(idx)];
        auto reply = object();
        put(reply, "accepted", valid); put(reply, "index", idx);
        store(out.getChildFile(id + ".json"), reply);
        if (valid) { index = idx; return true; }
    }
    return false;
}
void closePanel(const PanelPort& panel)
{
    if (panel.dir != File()) storeText(panel.dir.getChildFile("closed.json"), "{\"closed\":true}\n");
}
} // namespace qqprism_bridge
