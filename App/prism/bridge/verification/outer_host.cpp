#include "changing_grid.h"
#include "HostCallbacks.h"
#include "BridgeState.h"
#include "ARA_API/ARAVST3.h"
#include "pluginterfaces/gui/iplugview.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include "public.sdk/source/common/memorystream.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/module.h"
#include <windows.h>
#include <tlhelp32.h>
#include <objbase.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <iomanip>
#include <iostream>
#include <map>
#include <mutex>
#include <sstream>
#include <thread>

DEF_CLASS_IID(ARA::IMainFactory)
DEF_CLASS_IID(ARA::IPlugInEntryPoint2)

namespace fs = std::filesystem;
namespace V = Steinberg::Vst;
using namespace Steinberg;
using namespace ARA;
using Clock = std::chrono::steady_clock;

static constexpr char product[] = "QQ Daddy";
static constexpr char factoryID[] = "com.qingaudio.qqaidaddy.ara.factory.1";
static constexpr char documentID[] = "com.qingaudio.qqaidaddy.ara.document.1";
static constexpr double sourceStart = 6.5, duration = 2.0, playbackStart = 12.0;
static constexpr int blockSize = 479; // Intentionally not aligned with region bounds or the sample rate.

static void check(bool ok, const char* message)
{
    if (!ok) throw std::runtime_error(message);
}
template<class F> struct OnExit { F f; ~OnExit() { f(); } };
template<class F> static OnExit<F> finally(F f) { return {std::move(f)}; }

static std::string quote(const std::string& s)
{
    std::ostringstream out;
    out << '"';
    for (const unsigned char c : s)
    {
        if (c == '\\' || c == '"') out << '\\' << c;
        else if (c < 32) out << "\\u" << std::hex << std::setw(4) << std::setfill('0') << int(c);
        else out << c;
    }
    out << '"';
    return out.str();
}

static void writeBytes(const fs::path& path, const void* ptr, size_t length)
{
    std::ofstream out(path, std::ios::binary);
    out.exceptions(std::ios::badbit | std::ios::failbit);
    if (length) out.write(static_cast<const char*>(ptr), length);
    out.close();
}
static void publish(const fs::path& path, const std::string& text)
{
    auto temporary = path;
    temporary += L".partial";
    writeBytes(temporary, text.data(), text.size());
    fs::rename(temporary, path);
}
static ArchiveAccess::Bytes readArchive(const fs::path& in)
{
    auto n = fs::file_size(in);
    check(n <= 32u * 1024u * 1024u + 128u, "Test input exceeds the maximum supported QQ score archive size.");
    ArchiveAccess::Bytes data(static_cast<size_t>(n));
    std::ifstream f(in, std::ios::binary);
    f.exceptions(std::ios::badbit | std::ios::failbit);
    if (n) f.read(reinterpret_cast<char*>(data.data()), n);
    return data;
}
static void pump()
{
    MSG msg{};
    while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE))
    {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
}

// Scope observations to this host process. Other concurrent test hosts can have their own workers.
class ChildWatch
{
public:
    ChildWatch() : thread([this] {
        while (!stopping.load())
        {
            collect();
            std::this_thread::sleep_for(std::chrono::milliseconds(15));
        }
    }) {}
    ~ChildWatch() { stopping.store(true); thread.join(); }
    std::string json()
    {
        collect();
        std::lock_guard<std::mutex> guard(lock);
        std::ostringstream s;
        s << '[';
        bool first = true;
        for (const auto& item : children)
        {
            if (!first) s << ',';
            first = false;
            s << "{\"pid\":" << item.first << ",\"image\":" << quote(item.second) << "}";
        }
        return s.str() + "]";
    }
private:
    void collect()
    {
        const auto snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if (snap == INVALID_HANDLE_VALUE) return;
        const auto close = finally([&]{ CloseHandle(snap); });
        PROCESSENTRY32W entry{};
        entry.dwSize = sizeof(entry);
        if (!Process32FirstW(snap, &entry)) return;
        do
        {
            if (entry.th32ParentProcessID == GetCurrentProcessId())
            {
                std::lock_guard<std::mutex> guard(lock);
                children.emplace(entry.th32ProcessID, fs::path(entry.szExeFile).u8string());
            }
        } while (Process32NextW(snap, &entry));
    }
    std::atomic_bool stopping{false};
    std::mutex lock;
    std::map<DWORD, std::string> children;
    std::thread thread;
};

struct Options
{
    fs::path bundle, wav, out, restore, temp, data;
    int hold = 0;
    bool changingGrid = false;
    int trackCount = 1;
    V::ProcessModes mode = V::kOffline;
};
static Options options(int argc, wchar_t** argv)
{
    check(argc >= 4, "Usage: bridge-outer-test BRIDGE_VST3 SOURCE_WAV NEW_RUN_DIR [--restore FILE] [--hold SECONDS] [--temp DIR] [--data DIR] [--mode offline|realtime]");
    Options o{fs::absolute(argv[1]), fs::absolute(argv[2]), fs::absolute(argv[3])};
    o.temp = o.out / "coordinator-temp";
    o.data = o.out / "coordinator-data";
    for (int i = 4; i < argc; ++i)
    {
        const std::wstring flag = argv[i];
        check(++i < argc, "Option value missing.");
        if (flag == L"--grid") { check(std::wstring(argv[i]) == L"changing","Unknown grid fixture."); o.changingGrid=true; }
        else if (flag == L"--tracks") { o.trackCount=std::stoi(argv[i]);check(o.trackCount>=1 && o.trackCount<=4,"Use 1 to 4 tracks."); }
        else if (flag == L"--restore") o.restore = fs::absolute(argv[i]);
        else if (flag == L"--temp") o.temp = fs::absolute(argv[i]);
        else if (flag == L"--data") o.data = fs::absolute(argv[i]);
        else if (flag == L"--hold") { o.hold = std::stoi(argv[i]); check(o.hold >= 0 && o.hold <= 3600, "Invalid hold."); }
        else if (flag == L"--mode")
        {
            const std::wstring value = argv[i];
            check(value == L"offline" || value == L"realtime", "Use offline or realtime.");
            o.mode = value == L"offline" ? V::kOffline : V::kRealtime;
        }
        else throw std::runtime_error("Unknown option.");
    }
    check(o.bundle.filename() == L"QQ Daddy.vst3", "Test accepts only the QQ Daddy.vst3 bundle.");
    return o;
}

struct Callbacks final : V::IComponentHandler, IPlugFrame
{
    std::atomic<uint32> refs{1};
    tresult PLUGIN_API queryInterface(const TUID iid, void** out) override
    {
        if (!out) return kInvalidArgument;
        *out = nullptr;
        if (FUnknownPrivate::iidEqual(iid, V::IComponentHandler::iid) || FUnknownPrivate::iidEqual(iid, FUnknown::iid))
            *out = static_cast<V::IComponentHandler*>(this);
        else if (FUnknownPrivate::iidEqual(iid, IPlugFrame::iid)) *out = static_cast<IPlugFrame*>(this);
        else return kNoInterface;
        addRef(); return kResultOk;
    }
    uint32 PLUGIN_API addRef() override { return ++refs; }
    uint32 PLUGIN_API release() override { return --refs; }
    tresult PLUGIN_API beginEdit(V::ParamID) override { return kResultOk; }
    tresult PLUGIN_API performEdit(V::ParamID, V::ParamValue) override { return kResultOk; }
    tresult PLUGIN_API endEdit(V::ParamID) override { return kResultOk; }
    tresult PLUGIN_API restartComponent(int32) override { return kResultOk; }
    tresult PLUGIN_API resizeView(IPlugView* view, ViewRect* size) override
    {
        return view && size ? view->onSize(size) : kInvalidArgument;
    }
};

struct PlaybackRequests final : Host::PlaybackControllerInterface
{
    double position=-1.;
    void requestStartPlayback() noexcept override {}
    void requestStopPlayback() noexcept override {}
    void requestSetPlaybackPosition(ARATimePosition time) noexcept override {position=time;}
    void requestSetCycleRange(ARATimePosition,ARATimeDuration) noexcept override {}
    void requestEnableCycle(bool) noexcept override {}
};
struct RenderResult
{
    uint64_t frames{}, nonzero{}, errors{}, outputHash=14695981039346656037ULL;
    double maximumError{};
    int64 firstBadFrame{-1};
};
static RenderResult checkDry(V::IAudioProcessor& processor, const Wave& wave, V::ProcessModes mode)
{
    // All input samples are zero. Audibility in this output therefore comes from the renderer.
    // A block on either side also detects region-end leakage from the surrounding source.
    const int64 first = std::llround(playbackStart * wave.rate);
    const int64 end = first + std::llround(duration * wave.rate);
    const int64 source = std::llround(sourceStart * wave.rate);
    RenderResult result;
    const auto wallStart = Clock::now();
    for (int64 pos = first - 137; pos < end + 293; pos += blockSize)
    {
        const auto count = static_cast<int32>(std::min<int64>(blockSize, end + 293 - pos));
        float input[2][blockSize]{}, output[2][blockSize]{};
        float* inCh[2]{input[0], input[1]};
        float* outCh[2]{output[0], output[1]};
        V::AudioBusBuffers in{}, out{};
        in.numChannels = out.numChannels = 2;
        in.silenceFlags = 3;
        in.channelBuffers32 = inCh;
        out.channelBuffers32 = outCh;
        V::ProcessContext ctx{};
        ctx.state = V::ProcessContext::kPlaying | V::ProcessContext::kTempoValid | V::ProcessContext::kTimeSigValid;
        ctx.projectTimeSamples = pos;
        ctx.sampleRate = wave.rate;
        ctx.tempo = 120;
        ctx.timeSigNumerator = 4;
        ctx.timeSigDenominator = 4;
        V::ProcessData data{};
        data.processMode = mode;
        data.symbolicSampleSize = V::kSample32;
        data.numInputs = data.numOutputs = 1;
        data.inputs = &in; data.outputs = &out;
        data.numSamples = count;
        data.processContext = &ctx;
        check(processor.process(data) == kResultOk, "VST3 audio processor rejected process().");
        for (int i = 0; i < count; ++i)
            for (int ch = 0; ch < 2; ++ch)
            {
                const auto at = pos + i;
                const float expected = at >= first && at < end ? wave.sample(source + at - first, std::min(ch, wave.channels - 1)) : 0.0f;
                const float actual = (out.silenceFlags & (uint64_t(1) << ch)) != 0 ? 0.0f : output[ch][i];
                uint32_t bits{};
                std::memcpy(&bits,&actual,sizeof(bits));
                result.outputHash=(result.outputHash^bits)*1099511628211ULL;
                if (expected != 0.0f) ++result.nonzero;
                if (!std::isfinite(actual) || actual != expected)
                {
                    ++result.errors;
                    if (result.firstBadFrame < 0) result.firstBadFrame = at;
                    result.maximumError = std::max(result.maximumError, std::isfinite(actual) ? std::abs(double(actual) - expected) : 1e99);
                }
            }
        result.frames += count;
        if (mode == V::kRealtime)
            std::this_thread::sleep_until(wallStart + std::chrono::duration<double>(double(result.frames) / wave.rate));
    }
    return result;
}

static std::string run(const Options& o, ChildWatch& watch)
{
    const Wave audio(o.wav);
    check(double(audio.frames) / audio.rate >= sourceStart + duration, "Test source too short for [6.5,8.5).");
    check(_wputenv_s(L"PRISM_AGENT_BRIDGE_TEMP_DIR", o.temp.c_str()) == 0, "Set temporary IPC root failed.");
    check(_wputenv_s(L"PRISM_AGENT_BRIDGE_DATA_DIR", o.data.c_str()) == 0, "Set private data root failed.");
    check(_wputenv_s(L"PRISM_AGENT_BRIDGE_HEADLESS", L"1") == 0, "Set headless worker mode failed.");
    check(SUCCEEDED(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED)), "COM initialization failed.");
    const auto uninitCOM = finally([]{ CoUninitialize(); });
    std::string error;
    const auto module = VST3::Hosting::Module::create(o.bundle.u8string(), error);
    if (!module) throw std::runtime_error("Bridge bundle did not load: " + error);
    auto& pf = module->getFactory();
    auto host = owned(new V::HostApplication());
    pf.setHostContext(host);
    const auto unsubHost = finally([&]{ pf.setHostContext(nullptr); });
    IPtr<IMainFactory> mainFactory;
    IPtr<V::IComponent> component;
    for (const auto& info : pf.classInfos())
    {
        if (info.name() != product) continue;
        if (info.category() == kARAMainFactoryClass) mainFactory = pf.createInstance<IMainFactory>(info.ID());
        if (info.category() == kVstAudioEffectClass) component = pf.createInstance<V::IComponent>(info.ID());
    }
    check(mainFactory && component, "QQ Daddy ARA/effect classes not found.");
    const auto* af = mainFactory->getFactory();
    check(af && std::string(af->factoryID) == factoryID && std::string(af->documentArchiveID) == documentID,
          "Unexpected ARA factory and document identity.");
    const auto generation = std::min<ARAAPIGeneration>(af->highestSupportedApiGeneration, kARAAPIGeneration_2_0_Final);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAInterfaceConfiguration, assertFunctionAddress)> config{generation, nullptr};
    af->initializeARAWithConfiguration(&config);
    const auto uninitARA = finally([&]{ af->uninitializeARA(); });
    AudioAccess access; ArchiveAccess archive; archive.id = af->documentArchiveID;
    MusicalContextAccess tempo; ChangingGrid changing; ModelUpdates updates;
    Host::ContentAccessControllerInterface* grid=o.changingGrid?static_cast<Host::ContentAccessControllerInterface*>(&changing):&tempo;
    PlaybackRequests requests;
    Host::DocumentControllerHostInstance hostDC{&access, &archive, grid, &updates, &requests};
    const SizedStruct<ARA_STRUCT_MEMBER(ARADocumentProperties, name)> docProps{"Bridge outer host test"};
    const auto* instance = af->createDocumentControllerWithDocument(&hostDC, &docProps);
    check(instance != nullptr, "Bridge document creation failed.");
    Host::DocumentController dc(instance);
    const auto endDoc = finally([&]{ dc.destroyDocumentController(); });
    check(dc.supportsPartialPersistency(), "ARA2 partial persistence is required for this test.");
    const ARAColor color{.1f, .6f, .5f};
    const auto name = o.wav.filename().u8string();
    int contextHost{}, sequenceHost{}, modHost{}, regionHost{};
    dc.beginEditing();
    const SizedStruct<ARA_STRUCT_MEMBER(ARAMusicalContextProperties, color)> contextProps{"120 BPM / 4-4", 0, &color};
    const auto context = dc.createMusicalContext(reinterpret_cast<ARAMusicalContextHostRef>(&contextHost), &contextProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARARegionSequenceProperties, color)> sequenceProps{"Test track", 0, context, &color};
    const auto sequence = dc.createRegionSequence(reinterpret_cast<ARARegionSequenceHostRef>(&sequenceHost), &sequenceProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioSourceProperties, channelArrangement)> sourceProps{
        name.c_str(), "bridge.fixture.source.1", audio.frames, double(audio.rate), audio.channels, kARAFalse, kARAChannelArrangementUndefined, nullptr};
    const auto src = dc.createAudioSource(reinterpret_cast<ARAAudioSourceHostRef>(const_cast<Wave*>(&audio)), &sourceProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioModificationProperties, persistentID)> modProps{name.c_str(), "bridge.fixture.modification.1"};
    const auto mod = dc.createAudioModification(src, reinterpret_cast<ARAAudioModificationHostRef>(&modHost), &modProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAPlaybackRegionProperties, color)> regionProps{
        kARAPlaybackTransformationNoChanges, sourceStart, duration, playbackStart, duration, context, sequence, name.c_str(), &color};
    const auto region = dc.createPlaybackRegion(mod, reinterpret_cast<ARAPlaybackRegionHostRef>(&regionHost), &regionProps);
    struct Extra { int seqHost{},modHost{},regionHost{}; ARARegionSequenceRef seq{}; ARAAudioModificationRef mod{}; ARAPlaybackRegionRef region{}; };
    std::vector<Extra> extra(static_cast<size_t>(o.trackCount-1));
    int number=1;
    for(auto& track:extra){
        const auto suffix=std::to_string(++number), label="Track "+suffix, id="bridge.fixture.modification."+suffix;
        auto sp=sequenceProps;sp.name=label.c_str();sp.orderIndex=number;track.seq=dc.createRegionSequence(reinterpret_cast<ARARegionSequenceHostRef>(&track.seqHost),&sp);
        auto mp=modProps;mp.persistentID=id.c_str();track.mod=dc.createAudioModification(src,reinterpret_cast<ARAAudioModificationHostRef>(&track.modHost),&mp);
        auto rp=regionProps;rp.regionSequenceRef=track.seq;rp.name=label.c_str();
        track.region=dc.createPlaybackRegion(track.mod,reinterpret_cast<ARAPlaybackRegionHostRef>(&track.regionHost),&rp);
    }
    bool restored = false;
    if (!o.restore.empty())
    {
        auto data = readArchive(o.restore);
        restored = dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&data), nullptr);
    }
    dc.endEditing();
    const auto cleanGraph = finally([&]{
        dc.enableAudioSourceSamplesAccess(src, false);
        dc.beginEditing();
        for(auto& t:extra){dc.destroyPlaybackRegion(t.region);dc.destroyAudioModification(t.mod);dc.destroyRegionSequence(t.seq);}
        dc.destroyPlaybackRegion(region); dc.destroyAudioModification(mod);
        dc.destroyAudioSource(src); dc.destroyRegionSequence(sequence); dc.destroyMusicalContext(context); dc.endEditing();
    });
    dc.enableAudioSourceSamplesAccess(src, true);
    check(o.restore.empty() || restored, "Bridge did not reopen this project state.");
    check(component->initialize(host) == kResultOk, "VST3 component initialization failed.");
    const auto stopComponent = finally([&]{ component->terminate(); component = nullptr; });
    FUnknownPtr<V::IAudioProcessor> proc(component);
    FUnknownPtr<IPlugInEntryPoint2> araEntry(component);
    check(proc && araEntry, "Missing bridge ARA/VST3 entry point.");
    const auto roles = kARAPlaybackRendererRole | kARAEditorRendererRole | kARAEditorViewRole;
    const auto* ext = araEntry->bindToDocumentControllerWithRoles(dc.getRef(), roles, roles);
    check(ext && ext->playbackRendererInterface && ext->editorViewInterface, "Binding bridge roles failed.");
    Host::PlaybackRenderer renderer(ext); Host::EditorRenderer preview(ext); Host::EditorView editor(ext);
    renderer.addPlaybackRegion(region);
    if (ext->editorRendererInterface) preview.addRegionSequence(sequence);
    const auto unbind = finally([&]{ if (ext->editorRendererInterface) preview.removeRegionSequence(sequence); renderer.removePlaybackRegion(region); });
    const ARAContentTimeRange clip{playbackStart, duration};
    const SizedStruct<ARA_STRUCT_MEMBER(ARAViewSelection, timeRange)> selection{1u, &region, 1u, &sequence, &clip};
    if(extra.empty()) editor.notifySelection(&selection);
    else {
        const SizedStruct<ARA_STRUCT_MEMBER(ARAViewSelection, timeRange)> all{0u,nullptr,0u,nullptr,nullptr};
        editor.notifySelection(&all);
    }
    Callbacks callbacks;
    FUnknownPtr<V::IEditController> combined(component);
    IPtr<V::IEditController> controller = combined;
    if (!controller)
    {
        TUID cid{};
        check(component->getControllerClassId(cid) == kResultOk, "Missing VST3 controller class.");
        controller = pf.createInstance<V::IEditController>(VST3::UID(cid));
        check(controller && controller->initialize(host) == kResultOk, "VST3 controller initialization failed.");
    }
    const auto stopController = finally([&]{ if (!combined) controller->terminate(); controller = nullptr; });
    controller->setComponentHandler(&callbacks);
    const auto detachHandler = finally([&]{ controller->setComponentHandler(nullptr); });
    FUnknownPtr<V::IConnectionPoint> sourceConn(component), editConn(controller);
    if (!combined && sourceConn && editConn) { sourceConn->connect(editConn); editConn->connect(sourceConn); }
    const auto disconnect = finally([&]{ if (!combined && sourceConn && editConn) { editConn->disconnect(sourceConn); sourceConn->disconnect(editConn); } });
    V::SpeakerArrangement layout = V::SpeakerArr::kStereo;
    check(proc->setBusArrangements(&layout, 1, &layout, 1) == kResultOk, "Bridge rejected stereo layout.");
    V::ProcessSetup setup{o.mode, V::kSample32, blockSize, double(audio.rate)};
    check(proc->setupProcessing(setup) == kResultOk, "VST3 setupProcessing failed.");
    component->activateBus(V::kAudio, V::kInput, 0, true);
    component->activateBus(V::kAudio, V::kOutput, 0, true);
    check(component->setActive(true) == kResultOk, "Activating bridge failed.");
    const auto deactivate = finally([&]{ component->setActive(false); });
    const auto processResult = proc->setProcessing(true);
    const auto stopProcessing = finally([&]{ if (processResult == kResultOk) proc->setProcessing(false); });

    const auto window = CreateWindowExW(WS_EX_NOACTIVATE, L"STATIC", L"QQ bridge hidden ARA test", WS_POPUP | WS_CLIPCHILDREN,
                                        0, 0, 1024, 768, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    check(window, "Could not create hidden native VST3 editor parent.");
    const auto closeWindow = finally([&]{ DestroyWindow(window); });
    auto view = owned(controller->createView(V::ViewType::kEditor));
    check(view && view->isPlatformTypeSupported(kPlatformTypeHWND) == kResultOk, "No compatible editor.");
    view->setFrame(&callbacks);
    const auto detachFrame = finally([&]{ view->setFrame(nullptr); });
    check(view->attached(window, kPlatformTypeHWND) == kResultOk, "Attaching bridge editor failed.");
    const auto closeView = finally([&]{ view->removed(); });
    ViewRect size{};
    check(view->canResize() == kResultTrue, "Host frame cannot resize the ARA view.");
    for (ViewRect wanted : {ViewRect(0,0,900,480), ViewRect(0,0,1920,1000), ViewRect(0,0,610,340)}) {
        check(view->checkSizeConstraint(&wanted)==kResultTrue && view->onSize(&wanted)==kResultOk,
              "Host resize request rejected.");
        check(view->getSize(&size)==kResultOk && size.getWidth()==wanted.getWidth()
              && size.getHeight()==wanted.getHeight(),"Editor failed to follow the outer frame.");
    }
    if(extra.empty()) editor.notifySelection(&selection);
    const auto start = Clock::now();
    while (Clock::now() - start < std::chrono::milliseconds(700))
    {
        pump(); dc.notifyModelUpdates(); std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    const auto result = checkDry(*proc, audio, o.mode);
    ArchiveAccess::Bytes state;
    check(dc.storeObjectsToArchive(reinterpret_cast<ARAArchiveWriterHostRef>(&state), nullptr), "ARA store failed.");
    const auto decoded = qqprism_bridge::decodeSessionState(state.data(), std::min(state.size(), qqprism_bridge::SessionStateBytes{}.size()));
    check(decoded.status == qqprism_bridge::SessionStateStatus::ok, "Saved outer ARA state did not contain a valid bridge reference.");
    writeBytes(o.out / "document.ara", state.data(), state.size());
    MemoryStream vstState;
    const auto vstResult = component->getState(&vstState);
    if (vstResult == kResultOk) writeBytes(o.out / "component.bin", vstState.getData(), static_cast<size_t>(vstState.getSize()));
    const auto report = [&] {
        std::ostringstream s;
        s << std::boolalpha << std::setprecision(16)
          << "{\n\"product\":" << quote(af->plugInName) << ",\"version\":" << quote(af->version)
          << ",\"factory_id\":" << quote(af->factoryID) << ",\"archive_id\":" << quote(af->documentArchiveID)
          << ",\"bundle\":" << quote(o.bundle.u8string()) << ",\"worker_bundled\":" << fs::exists(o.bundle / "Contents" / "Resources" / "PrismBridgeWorker.exe")
          << ",\"original_prism_loaded_in_host\":" << (GetModuleHandleW(L"Prism.vst3") != nullptr)
          << ",\"audio\":" << quote(o.wav.u8string()) << ",\"sample_rate\":" << audio.rate << ",\"source_channels\":" << audio.channels
          << ",\"source_start_s\":" << sourceStart << ",\"duration_s\":" << duration << ",\"playback_start_s\":" << playbackStart
          << ",\"render_mode\":" << quote(o.mode == V::kRealtime ? "realtime" : "offline")
          << ",\"checked_frames\":" << result.frames << ",\"expected_nonzero_channel_samples\":" << result.nonzero
          << ",\"mismatched_channel_samples\":" << result.errors << ",\"max_absolute_error\":" << result.maximumError
          << ",\"first_bad_project_frame\":" << result.firstBadFrame
          << ",\"readers\":" << access.readers.load() << ",\"sample_reads\":" << access.reads.load()
          << ",\"restored\":" << restored << ",\"restore_file\":" << quote(o.restore.u8string())
          << ",\"state_bytes\":" << state.size() << ",\"document_uuid\":" << quote(decoded.uuid)
          << ",\"vst_component_state_result\":" << vstResult << ",\"vst_component_state_bytes\":" << vstState.getSize()
          << ",\"editor_attached\":true,\"pid\":" << GetCurrentProcessId()
          << ",\"temp_root\":" << quote(o.temp.u8string()) << ",\"data_root\":" << quote(o.data.u8string())
          << ",\"child_processes_seen\":" << watch.json() << "}\n";
        return s.str();
    };
    publish(o.out / "ready.json", report());
    if (o.hold > 0)
    {
        auto audit = [&](const fs::path& file) {
            const auto dry = checkDry(*proc, audio, o.mode);
            ArchiveAccess::Bytes now;
            check(dc.storeObjectsToArchive(reinterpret_cast<ARAArchiveWriterHostRef>(&now), nullptr), "Second outer ARA store failed.");
            if(o.changingGrid){
                writeBytes(o.out / "analysed-document.ara",now.data(),now.size());
                const SizedStruct<ARA_STRUCT_MEMBER(ARAStoreObjectsFilter,audioModificationRefs)> selected{kARAFalse,0u,nullptr,1u,&mod};
                ArchiveAccess::Bytes partial;
                check(dc.storeObjectsToArchive(reinterpret_cast<ARAArchiveWriterHostRef>(&partial),&selected),"ARA modification-only store failed.");
                writeBytes(o.out / "modification.ara",partial.data(),partial.size());
            }
            std::ostringstream observedNotes;
            observedNotes<<std::setprecision(17)<<"[";
            if(dc.isPlaybackRegionContentAvailable(region,kARAContentTypeNotes)){
                const auto reader=dc.createPlaybackRegionContentReader(region,kARAContentTypeNotes,nullptr);
                if(reader){
                    const auto count=dc.getContentReaderEventCount(reader);
                    for(int i=0;i<count;++i){const auto* n=static_cast<const ARAContentNote*>(dc.getContentReaderDataForEvent(reader,i));
                        if(i)observedNotes<<",";
                        observedNotes<<"["<<n->startPosition<<","<<n->noteDuration<<","<<n->pitchNumber<<"]";}
                    dc.destroyContentReader(reader);
                }
            }
            observedNotes<<"]";
            std::ostringstream summary;
            summary << std::boolalpha << "{\"checked_frames\":" << dry.frames
                    << ",\"expected_nonzero_channel_samples\":" << dry.nonzero
                    << ",\"mismatched_channel_samples\":" << dry.errors
                    << ",\"max_absolute_error\":" << dry.maximumError
                    << ",\"output_hash\":\"" << std::hex << dry.outputHash << std::dec << "\",\"host_seek_s\":" << requests.position
                    << ",\"outer_state_bytes\":" << now.size() << ",\"state_byte_identical\":" << (now == state)
                    << ",\"project_notes\":" << observedNotes.str() << ",\"children_seen\":" << watch.json() << "}\n";
            publish(file, summary.str());
        };
        const auto limit = Clock::now() + std::chrono::seconds(o.hold);
        bool audited = false;
        while (Clock::now() < limit && !fs::exists(o.out / "stop"))
        {
            if (!audited && fs::exists(o.out / "audit"))
            {
                audit(o.out / "audit.json");
                audited = true;
            }
            for(const char* name:{"listen-B","listen-A","return-B"}){
                const auto resultFile=o.out/(std::string(name)+".json");
                if(fs::exists(o.out/name)&&!fs::exists(resultFile))audit(resultFile);
            }
            pump(); dc.notifyModelUpdates(); std::this_thread::sleep_for(std::chrono::milliseconds(8));
        }
        audit(o.out / "after-hold.json");
    }
    return report();
}

#include "live_tap_host.inc"

int wmain(int argc, wchar_t** argv)
{
    try
    {
        if(argc==5 && std::wstring(argv[1])==L"--audio-taps")return testInserts(argv[2],std::stoi(argv[3]),std::stoi(argv[4]));
        const auto o = options(argc, argv);
        check(fs::create_directory(o.out), "Use a new, unused run directory.");
        ChildWatch watch;
        const auto report = run(o, watch);
        publish(o.out / "result.json", report);
        publish(o.out / "teardown.json", "{\"child_processes_seen\":" + watch.json() + ",\"completed\":true}\n");
        return 0;
    }
    catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
}
