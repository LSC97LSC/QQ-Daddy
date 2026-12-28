// Isolated VST3 state inspector. No DAW, audio driver or MIDI port is opened.
#include "public.sdk/source/common/memorystream.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/plugprovider.h"
#include "public.sdk/source/vst/hosting/processdata.h"
#include "public.sdk/source/vst/hosting/parameterchanges.h"
#include "public.sdk/source/vst/vstpresetfile.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#ifdef _WIN32
#include <windows.h>
#else
#include <CoreFoundation/CoreFoundation.h>
#include <codecvt>
#include <locale>
#endif
#include "pluginterfaces/vst/ivstunits.h"
#include "public.sdk/source/vst/hosting/eventlist.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <map>
#include <sstream>
#include <vector>

namespace fs = std::filesystem;
using namespace Steinberg;
using namespace Steinberg::Vst;

static void check(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}

static std::string utf8(const TChar* characters, size_t size) {
    auto length = std::find(characters, characters + size, 0) - characters;
    if (length == 0) return {};
#ifdef _WIN32
    auto text = reinterpret_cast<const wchar_t*>(characters);
    int count = WideCharToMultiByte(CP_UTF8, 0, text, int(length), nullptr, 0, nullptr, nullptr);
    std::string output(count, '\0');
    WideCharToMultiByte(CP_UTF8, 0, text, int(length), output.data(), count, nullptr, nullptr);
    return output;
#else
    auto text = reinterpret_cast<const char16_t*>(characters);
    return std::wstring_convert<std::codecvt_utf8_utf16<char16_t>,char16_t>().to_bytes(text,text+length);
#endif
}

static std::string quote(const std::string& input) {
    std::ostringstream out;
    out << '"';
    for (unsigned char ch : input) {
        if (ch == '"' || ch == '\\') out << '\\' << ch;
        else if (ch < 32) out << "\\u" << std::hex << std::setfill('0') << std::setw(4) << int(ch);
        else out << ch;
    }
    out << '"';
    return out.str();
}

static void pump(unsigned milliseconds) {
    auto end = std::chrono::steady_clock::now() + std::chrono::milliseconds(milliseconds);
    do {
#ifdef _WIN32
        MSG msg{};
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        Sleep(4);
#else
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.004, false);
#endif
    } while (std::chrono::steady_clock::now() < end);
}

static void sendChanges(IComponent& component, IEditController& controller,
                        const std::map<ParamID, double>& edits) {
    FUnknownPtr<IAudioProcessor> proc(&component);
    check(bool(proc), "No VST3 audio processor");
    constexpr int32 frames = 256;
    ProcessSetup setup{kRealtime, kSample32, frames, 48000};
    check(proc->setupProcessing(setup) == kResultOk, "Plugin rejected processing setup");
    for (auto dir : {kInput,kOutput})
        for (int32 b=0; b<component.getBusCount(kAudio,dir); ++b)
            component.activateBus(kAudio,dir,b,b==0);
    if (component.getBusCount(kEvent,kInput)>0) component.activateBus(kEvent,kInput,0,true);
    HostProcessData block;
    check(block.prepare(component, frames, kSample32), "Cannot allocate plugin buffers");
    block.numSamples = frames;
    block.processMode = kRealtime;
    for (int b = 0; b < block.numInputs; ++b) {
        auto& bus = block.inputs[b];
        for (int ch = 0; ch < bus.numChannels; ++ch) std::fill_n(bus.channelBuffers32[ch], frames, 0.f);
    }
    check(component.setActive(true) == kResultOk, "Could not activate processor");
    proc->setProcessing(true);
    ParameterChanges changes(static_cast<int32>(edits.size()));
    for (auto [id, value] : edits) {
        check(controller.setParamNormalized(id, value) == kResultOk, "Controller rejected parameter");
        int32 index = 0;
        auto* queue = changes.addParameterData(id, index);
        check(queue && queue->addPoint(0, value, index) == kResultOk, "Cannot queue parameter change");
    }
    block.inputParameterChanges = &changes;
    // Not a sleep. A controller can acknowledge an edit before its processor commits state.
    EventList empty(8), responses(128);
    ParameterChanges outgoing(128);
    ProcessContext context{};
    context.sampleRate=setup.sampleRate;
    context.tempo=120;
    context.state=ProcessContext::kTempoValid|ProcessContext::kProjectTimeMusicValid;
    block.inputEvents=&empty; block.outputEvents=&responses;
    block.outputParameterChanges=&outgoing; block.processContext=&context;
    tresult status=kResultOk;
    for (int i=0;i<40 && status==kResultOk;++i) {
        context.projectTimeSamples=i*frames;
        context.projectTimeMusic=i*frames/24000.;
        responses.clear(); outgoing.clearQueue();
        status=proc->process(block);
        block.inputParameterChanges=nullptr;
        if (i%8==7) pump(4);
    }
    block.inputParameterChanges = nullptr;
    proc->setProcessing(false);
    component.setActive(false);
    block.unprepare();
    check(status == kResultOk, "Processor rejected parameter changes");
    pump(120);
}

static void run(const fs::path& dir, const fs::path& modulePath, const std::string& cid) {
    std::string why;
    auto module = VST3::Hosting::Module::create(modulePath.u8string(), why);
    if (!module) throw std::runtime_error("Could not load VST3: " + why);
    auto host = owned(new HostApplication);
    const auto& factory = module->getFactory();
    factory.setHostContext(host);
    PluginContextFactory::instance().setPluginContext(host);
    for (const auto& info : factory.classInfos()) {
        if (info.category() != kVstAudioEffectClass || info.ID().toString() != cid) continue;
        PlugProvider provider(factory, info, true);
        check(provider.initialize(), "Cannot initialize this VST3 class");
        auto component = owned(provider.getComponent());
        auto controller = owned(provider.getController());
        check(component && controller, "This plugin does not expose a VST3 controller");
        std::ifstream input(dir / "input.vstpreset", std::ios::binary);
        std::vector<char> data{std::istreambuf_iterator<char>(input), {}};
        auto uid = FUID::fromTUID(info.ID().data());
        MemoryStream source(data.data(), data.size());
        if (!fs::exists(dir / "default")) check(!data.empty() && PresetFile::loadPreset(&source, uid, component, controller),
              "Plugin rejected the saved preset state");
        pump(180);
        std::map<ParamID,double> edits;
        std::ifstream req(dir / "changes.txt");
        ParamID id;
        double value;
        while (req >> id >> value) {
            check(std::isfinite(value) && value >= 0 && value <= 1, "Invalid normalized value");
            check(edits.emplace(id,value).second, "Repeated parameter ID");
        }
        std::map<ParamID, ParameterInfo> params;
        auto count = controller->getParameterCount();
        check(count >= 0 && count <= 262144, "Unexpected plugin parameter count");
        for (int32 i = 0; i < count; ++i) {
            ParameterInfo p{};
            check(controller->getParameterInfo(i, p) == kResultOk && params.emplace(p.id,p).second,
                  "Invalid parameter information or duplicate VST3 ParamID");
        }
        for (auto [pid, v] : edits) {
            auto it = params.find(pid);
            check(it != params.end() && !(it->second.flags & ParameterInfo::kIsReadOnly) &&
                  !(it->second.flags & ParameterInfo::kIsHidden), "Parameter unavailable or read-only");
        }
        if (!edits.empty()) sendChanges(*component, *controller, edits);
        if (!edits.empty() || fs::exists(dir / "snapshot")) {
            MemoryStream target;
            check(PresetFile::savePreset(&target, uid, component, controller), "Could not save plugin state");
            std::ofstream f(dir / "edited.vstpreset", std::ios::binary);
            f.write(target.getData(), target.getSize());
            check(f.good(), "Could not write plugin state");
        }
        std::ofstream out(dir / "result.json", std::ios::binary);
        out << "{\"plugin\":" << quote(info.name()) << ",\"cid\":" << quote(cid)
            << ",\"vendor\":" << quote(info.vendor()) << ",\"version\":" << quote(info.version())
            << ",\"programs\":[";
        FUnknownPtr<IUnitInfo> units(controller.get());
        bool comma=false;
        int shown=0;
        if (units && fs::exists(dir / "programs")) {
            auto count=units->getProgramListCount();
            check(count>=0 && count<=1024,"Invalid program list count");
            for(int32 li=0;li<count;++li) {
                ProgramListInfo list{};
                if(units->getProgramListInfo(li,list)!=kResultOk) continue;
                check(list.programCount>=0 && list.programCount<=65536,"Invalid program count");
                int64 selector=-1;
                for (const auto& [pid,p] : params) {
                    if (!(p.flags & ParameterInfo::kIsProgramChange)) continue;
                    for(int32 k=0;k<units->getUnitCount() && k<4096;++k){
                        UnitInfo u{};
                        if(units->getUnitInfo(k,u)==kResultOk && u.id==p.unitId && u.programListId==list.id &&
                           p.stepCount==list.programCount-1) selector=selector==-1 ? int64(pid) : -2;
                    }
                }
                for(int32 pi=0;pi<list.programCount && shown<65536;pi++) {
                    String128 name{};
                    if(units->getProgramName(list.id,pi,name)!=kResultOk) continue;
                    if(comma) out << ',';
                    comma=true; ++shown;
                    out << "{\"bank\":" << quote(utf8(list.name,128)) << ",\"list_id\":" << list.id
                        << ",\"index\":" << pi << ",\"count\":" << list.programCount
                        << ",\"selector\":" << selector << ",\"name\":" << quote(utf8(name,128)) << "}";
                }
            }
        }
        out << "],\"rows\":[";
        bool first = true;
        for (const auto& [pid,p] : params) {
            auto current = controller->getParamNormalized(pid);
            if (!std::isfinite(current)) continue;
            String128 display{};
            controller->getParamStringByValue(pid, current, display);
            if (!first) out << ',';
            first = false;
            out << "{\"id\":" << pid << ",\"name\":" << quote(utf8(p.title,128))
                << ",\"unit\":" << quote(utf8(p.units,128)) << ",\"unit_id\":" << p.unitId
                << ",\"value\":" << std::setprecision(17) << current
                << ",\"display\":" << quote(utf8(display,128)) << ",\"steps\":" << p.stepCount
                << ",\"program_change\":" << ((p.flags & ParameterInfo::kIsProgramChange)?"true":"false")
                << ",\"default\":" << (std::isfinite(p.defaultNormalizedValue)?p.defaultNormalizedValue:0)
                << ",\"read_only\":" << ((p.flags & ParameterInfo::kIsReadOnly)?"true":"false")
                << ",\"hidden\":" << ((p.flags & ParameterInfo::kIsHidden)?"true":"false")
                << ",\"automatable\":" << ((p.flags & ParameterInfo::kCanAutomate)?"true":"false") << "}";
        }
        out << "]}";
        check(out.good(), "Could not write parameter list");
        return;
    }
    throw std::runtime_error("The VST3 module does not contain the preset class ID");
}

#ifdef QQD_DISPLAY
#ifdef _WIN32
#include "display_win.inc"
#else
#include "display_mac.inc"
#endif
#endif
#include "offline_render.inc"

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
#else
int main(int argc, char** argv) {
#endif
#ifdef QQD_DISPLAY
#ifdef _WIN32
    if (argc==4 && !wcscmp(argv[1],L"--display")) return qdd::launch(argv[2],argv[3]);
    if (argc!=5 || wcscmp(argv[1],L"--private") || !qdd::privateDesktop(argv[4])) return 26;
    SetProcessDPIAware();
#else
    if (argc!=4 || std::strcmp(argv[1],"--display")) return 26;
    return qdd::runEditor([](const char* path,const char* cid){
        return pipeRender(fs::path(path),fs::path(cid).u8string());
    },argv[2],argv[3]);
#endif
#ifdef _WIN32
    return pipeRender(fs::path(argv[2]),fs::path(argv[3]).u8string());
#endif
#else
    if (argc != 4) return 2;
    fs::path dir(argv[1]);
    if (dir=="--render") return pipeRender(fs::path(argv[2]),fs::path(argv[3]).u8string());
#ifdef _WIN32
    auto hr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
#endif
    try {
        run(dir, fs::path(argv[2]), fs::path(argv[3]).u8string());
    } catch (const std::exception& e) {
        std::ofstream(dir / "error.txt") << e.what();
#ifdef _WIN32
        if (SUCCEEDED(hr)) CoUninitialize();
#endif
        return 1;
    }
#ifdef _WIN32
    if (SUCCEEDED(hr)) CoUninitialize();
#endif
    return 0;
#endif
}
