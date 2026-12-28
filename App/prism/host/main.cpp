#include "HostCallbacks.h"
#include "ARA_API/ARAVST3.h"
#include "pluginterfaces/gui/iplugview.h"
#include "pluginterfaces/vst/ivstaudioprocessor.h"
#include "pluginterfaces/vst/ivsteditcontroller.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include "public.sdk/source/common/memorystream.h"
#include "public.sdk/source/vst/hosting/hostclasses.h"
#include "public.sdk/source/vst/hosting/module.h"
#include <windows.h>
#include <objbase.h>
#include <chrono>
#include <iomanip>
#include <iostream>
#include <memory>
#include <sstream>
#include <thread>

DEF_CLASS_IID(ARA::IMainFactory)
DEF_CLASS_IID(ARA::IPlugInEntryPoint2)

namespace fs = std::filesystem;
namespace V = Steinberg::Vst;
using namespace Steinberg;
using namespace ARA;
using Clock = std::chrono::steady_clock;

static void require(bool ok, const char* operation) {
    if (!ok) throw std::runtime_error(operation);
}

template<class F> struct Cleanup {
    F f;
    ~Cleanup() { f(); }
};
template<class F> static Cleanup<F> onExit(F fn) { return {fn}; }

static void writeFile(const fs::path& path, const void* data, size_t bytes) {
    std::ofstream f(path, std::ios::binary);
    f.exceptions(std::ios::badbit | std::ios::failbit);
    if (bytes) f.write(static_cast<const char*>(data), bytes);
    f.close();
}

static std::string jsonString(const std::string& utf8) {
    std::ostringstream out;
    out << '"';
    for (const unsigned char c : utf8) {
        if (c == '"' || c == '\\') out << '\\' << c;
        else if (c < 0x20) out << "\\u" << std::hex << std::setw(4) << std::setfill('0') << int(c);
        else out << c;
    }
    out << '"';
    return out.str();
}

struct VstCallbacks final : V::IComponentHandler, IPlugFrame {
    HWND parent{};
    tresult PLUGIN_API queryInterface(const TUID iid, void** out) override {
        if (!out) return kInvalidArgument;
        *out = nullptr;
        if (FUnknownPrivate::iidEqual(iid, V::IComponentHandler::iid) || FUnknownPrivate::iidEqual(iid, FUnknown::iid)) *out = static_cast<V::IComponentHandler*>(this);
        else if (FUnknownPrivate::iidEqual(iid, IPlugFrame::iid)) *out = static_cast<IPlugFrame*>(this);
        else return kNoInterface;
        addRef();
        return kResultOk;
    }
    uint32 PLUGIN_API addRef() override { return ++references; }
    uint32 PLUGIN_API release() override { return --references; }
    tresult PLUGIN_API beginEdit(V::ParamID) override { return kResultOk; }
    tresult PLUGIN_API performEdit(V::ParamID, V::ParamValue) override { return kResultOk; }
    tresult PLUGIN_API endEdit(V::ParamID) override { return kResultOk; }
    tresult PLUGIN_API restartComponent(int32) override { return kResultOk; }
    tresult PLUGIN_API resizeView(IPlugView* view, ViewRect* size) override {
        if (!view || !size) return kInvalidArgument;
        if (parent) {
            RECT rectangle{0,0,size->getWidth(),size->getHeight()};
            AdjustWindowRectEx(&rectangle,static_cast<DWORD>(GetWindowLongPtrW(parent,GWL_STYLE)),FALSE,
                               static_cast<DWORD>(GetWindowLongPtrW(parent,GWL_EXSTYLE)));
            SetWindowPos(parent,nullptr,0,0,rectangle.right-rectangle.left,rectangle.bottom-rectangle.top,
                         SWP_NOZORDER|SWP_NOACTIVATE|SWP_NOMOVE);
        }
        return view->onSize(size);
    }
private:
    std::atomic<uint32> references{1};
};

struct Options {
    fs::path wave, out;
    fs::path plugin = LR"(C:\Program Files\Common Files\VST3\Prism.vst3)";
    double wait=120, sourceStart=0, duration=-1, playbackStart=0;
    bool view=true;
    double sensitivity=-1;
    std::string profile="general";
};

static double number(const wchar_t* value) {
    size_t complete{};
    const double result=std::stod(value,&complete);
    require(complete==std::wcslen(value) && std::isfinite(result), "Expected a finite number.");
    return result;
}

static Options options(int argc, wchar_t** argv) {
    if (argc<3) throw std::runtime_error("Usage: prism-archive-host WAV NEW_OUTPUT_DIR [--wait SECONDS] [--source-start S] [--duration S] [--playback-start S] [--no-view] [--plugin BUNDLE]");
    Options o;
    o.wave=fs::absolute(argv[1]); o.out=fs::absolute(argv[2]);
    for (int i=3; i<argc; ++i) {
        const std::wstring flag=argv[i];
        if (flag==L"--no-view") { o.view=false; continue; }
        require(i+1<argc, "Missing option value.");
        const auto* value=argv[++i];
        if (flag==L"--wait") o.wait=number(value);
        else if (flag==L"--profile") {
            const std::wstring profile=value;
            require(profile==L"general" || profile==L"guitar dist" || profile==L"ac piano","Unknown Prism algorithm.");
            o.profile=std::string(profile.begin(),profile.end());
        }
        else if (flag==L"--sensitivity") {
            o.sensitivity=number(value);
            require(o.sensitivity>=0 && o.sensitivity<=1,"Sensitivity must be between 0 and 1.");
        }
        else if (flag==L"--plugin") o.plugin=fs::absolute(value);
        else if (flag==L"--source-start") o.sourceStart=number(value);
        else if (flag==L"--duration") { o.duration=number(value); require(o.duration>0, "Duration must be positive."); }
        else if (flag==L"--playback-start") o.playbackStart=number(value);
        else throw std::runtime_error("Unknown option.");
    }
    require(o.wait>=0 && o.sourceStart>=0, "Wait and source start must be nonnegative.");
    return o;
}

static void modelResults(Host::DocumentController& dc, ARAAudioSourceRef source, ARAAudioModificationRef mod,
                         ARAPlaybackRegionRef reg, const fs::path& out) {
    const ARAContentType types[]{kARAContentTypeNotes,kARAContentTypeTempoEntries,kARAContentTypeBarSignatures,
                                 kARAContentTypeStaticTuning,kARAContentTypeKeySignatures,kARAContentTypeSheetChords};
    std::ofstream data(out/"ara-notes.tsv"), flags(out/"content-availability.tsv");
    data.exceptions(std::ios::badbit | std::ios::failbit);
    flags.exceptions(std::ios::badbit | std::ios::failbit);
    data<<"scope\tfrequency_hz\tpitch_number\tvolume\tstart_s\tattack_duration_s\tnote_duration_s\tsignal_duration_s\n"<<std::setprecision(15);
    flags<<"scope\tara_content_type\tavailable\n";
    for (const auto t:types) {
        const bool available[]{dc.isAudioSourceContentAvailable(source,t),dc.isAudioModificationContentAvailable(mod,t),dc.isPlaybackRegionContentAvailable(reg,t)};
        for (size_t i=0; i<3; ++i) {
            const char* names[]{"source","modification","playback_region"};
            flags<<names[i]<<'\t'<<int(t)<<'\t'<<available[i]<<'\n';
            if (t!=kARAContentTypeNotes || !available[i]) continue;
            const auto r = i==0?dc.createAudioSourceContentReader(source,t,nullptr):i==1?dc.createAudioModificationContentReader(mod,t,nullptr):dc.createPlaybackRegionContentReader(reg,t,nullptr);
            if (!r) continue;
            const auto readerDone=onExit([&]{dc.destroyContentReader(r);});
            const int count=dc.getContentReaderEventCount(r);
            for (int j=0; j<count; ++j) {
                const auto* n=static_cast<const ARAContentNote*>(dc.getContentReaderDataForEvent(r,j));
                if (n) data<<names[i]<<'\t'<<n->frequency<<'\t'<<n->pitchNumber<<'\t'<<n->volume<<'\t'<<n->startPosition<<'\t'<<n->attackDuration<<'\t'<<n->noteDuration<<'\t'<<n->signalDuration<<'\n';
            }
        }
    }
}

static void processBlock(V::IAudioProcessor& processor, double sampleRate, int64 samplePosition, bool playing=true,
                         double tempo=120,int numerator=4,int denominator=4,bool constantTempoMap=true,
                         float* captureMono=nullptr) {
    constexpr int frames=512;
    float input[2][frames]{}, output[2][frames]{};
    float* inChannels[]{input[0],input[1]};
    float* outChannels[]{output[0],output[1]};
    V::AudioBusBuffers in{},out{};
    in.numChannels=out.numChannels=2; in.channelBuffers32=inChannels; out.channelBuffers32=outChannels; in.silenceFlags=3;
    V::ProcessContext ctx{};
    ctx.state=playing?V::ProcessContext::kPlaying:0;
    ctx.projectTimeSamples=samplePosition; ctx.sampleRate=sampleRate;
    if(tempo>0) {ctx.state|=V::ProcessContext::kTempoValid;ctx.tempo=tempo;}
    if(numerator>0 && denominator>0) {
        ctx.state|=V::ProcessContext::kTimeSigValid; ctx.timeSigNumerator=numerator; ctx.timeSigDenominator=denominator;
    }
    if(constantTempoMap && tempo>0) {
        ctx.state|=V::ProcessContext::kProjectTimeMusicValid;
        ctx.projectTimeMusic=(tempo/60.0)*samplePosition/sampleRate;
    }
    V::ProcessData pd{};
    pd.processMode=V::kRealtime; pd.symbolicSampleSize=V::kSample32; pd.numSamples=frames;
    pd.numInputs=pd.numOutputs=1; pd.inputs=&in; pd.outputs=&out; pd.processContext=&ctx;
    require(processor.process(pd)==kResultOk,"VST3 process() failed.");
    if (captureMono) std::copy_n(output[0], frames, captureMono);
}

static ArchiveAccess::Bytes captureArchive(Host::DocumentController& dc) {
    ArchiveAccess::Bytes bytes;
    const auto writer=reinterpret_cast<ARAArchiveWriterHostRef>(&bytes);
    const bool ok = dc.supportsPartialPersistency() ? dc.storeObjectsToArchive(writer,nullptr) : dc.storeDocumentToArchive(writer);
    require(ok && !bytes.empty(),"Prism did not produce an ARA archive.");
    return bytes;
}

static size_t saveArchive(Host::DocumentController& dc, const fs::path& out) {
    const auto bytes=captureArchive(dc);
    std::cerr<<"ARA store success=1 bytes="<<bytes.size()<<"\n";
    writeFile(out/"document.ara",bytes.data(),bytes.size());
    return bytes.size();
}

#ifdef PRISM_BRIDGE_WORKER
#include "WorkerSession.h"
#include "PrismGuideWriter.h"
static int run(Options o, WorkerSession* worker, PrismGuideWriter* guide = nullptr) {
    const Wave audio = guide ? Wave(prismguide::sampleRate, prismguide::durationFrames) : Wave(o.wave);
#else
static int run(Options o) {
    const Wave audio(o.wave);
#endif
    const double totalSeconds=double(audio.frames)/audio.rate;
    if (o.duration<0) o.duration=totalSeconds-o.sourceStart;
    require(o.duration>0 && o.sourceStart+o.duration<=totalSeconds+1e-9, "Region lies outside source.");
    require(std::abs(o.playbackStart) + o.duration + o.wait < double(INT64_MAX) / audio.rate, "Playback time outside supported sample range.");
#ifdef PRISM_BRIDGE_WORKER
    if (!guide)
#endif
        require(fs::create_directory(o.out), "Choose a new output directory; existing files are never overwritten.");
    const auto com=CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    require(SUCCEEDED(com),"Could not initialize COM.");
    const auto endCOM=onExit([]{CoUninitialize();});
    const auto bundledRuntime=o.plugin/"Contents"/"x86_64-win"/"onnxruntime.dll";
    const HMODULE ort=LoadLibraryExW(bundledRuntime.c_str(), nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    require(ort!=nullptr,"Could not load the ONNX Runtime included in the Prism bundle.");
    const auto unloadORT=onExit([&]{FreeLibrary(ort);});
    wchar_t runtimeFile[32768]{};
    if (GetModuleFileNameW(ort,runtimeFile,32768)) std::cerr<<"ONNX Runtime "<<fs::path(runtimeFile).u8string()<<"\n";
    std::string error;
    const auto module=VST3::Hosting::Module::create(o.plugin.u8string(),error);
    if (!module) throw std::runtime_error("VST3 load failed: "+error);
    auto& pf=module->getFactory();
    auto host=owned(new V::HostApplication());
    pf.setHostContext(host);
    const auto releaseContext=onExit([&]{pf.setHostContext(nullptr);});
    IPtr<IMainFactory> mainFactory;
    IPtr<V::IComponent> component;
    for (const auto& ci:pf.classInfos()) {
        if (ci.name()!="Prism") continue;
        if (ci.category()==kARAMainFactoryClass) mainFactory=pf.createInstance<IMainFactory>(ci.ID());
        if (ci.category()==kVstAudioEffectClass) component=pf.createInstance<V::IComponent>(ci.ID());
    }
    require(mainFactory && component, "No Prism ARA factory/component.");
    const ARAFactory* af=mainFactory->getFactory();
    require(af && af->version, "No ARA factory.");
    std::cerr<<"factory "<<af->plugInName<<" "<<af->version<<" archive "<<af->documentArchiveID<<"\n";
    require(std::string(af->version)=="1.0.1", "This host was verified with Prism 1.0.1.");
    const auto generation=std::min<ARAAPIGeneration>(af->highestSupportedApiGeneration,kARAAPIGeneration_2_0_Final);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAInterfaceConfiguration,assertFunctionAddress)> config{generation,nullptr};
    af->initializeARAWithConfiguration(&config);
    const auto uninitARA=onExit([&]{af->uninitializeARA();});
    AudioAccess access; ArchiveAccess archive; archive.id=af->documentArchiveID;
    MusicalContextAccess tempo; ModelUpdates updates;
    Host::DocumentControllerHostInstance hdc{&access,&archive,&tempo,&updates,nullptr};
    const SizedStruct<ARA_STRUCT_MEMBER(ARADocumentProperties,name)> props{"Prism Pitch Access"};
    auto* document=af->createDocumentControllerWithDocument(&hdc,&props);
    require(document,"ARA document creation failed.");
    Host::DocumentController dc(document);
    const auto endDocument=onExit([&]{dc.destroyDocumentController();});
    const ARAContentType notes=kARAContentTypeNotes;
    const auto licensed=dc.isLicensedForCapabilities(false,1,&notes,kARAPlaybackTransformationNoChanges);
    std::cerr<<"unattended_analysis_license="<<licensed<<"\n";
    require(licensed,"Prism did not authorize unattended analysis.");
    const ARAColor color{.35f,.65f,.85f};
    const std::string name=o.wave.filename().u8string();
    int contextHost{},sequenceHost{},modHost{},regionHost{};
    dc.beginEditing();
    const SizedStruct<ARA_STRUCT_MEMBER(ARAMusicalContextProperties,color)> contextProps{"120 BPM / 4-4",0,&color};
    const auto context=dc.createMusicalContext(reinterpret_cast<ARAMusicalContextHostRef>(&contextHost),&contextProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARARegionSequenceProperties,color)> seqProps{"Test track",0,context,&color};
    const auto seq=dc.createRegionSequence(reinterpret_cast<ARARegionSequenceHostRef>(&sequenceHost),&seqProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioSourceProperties,channelArrangement)> audioProps{name.c_str(),"prism-pitch-access.source.1",audio.frames,double(audio.rate),audio.channels,kARAFalse,kARAChannelArrangementUndefined,nullptr};
    const auto src=dc.createAudioSource(reinterpret_cast<ARAAudioSourceHostRef>(const_cast<Wave*>(&audio)),&audioProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioModificationProperties,persistentID)> modProps{name.c_str(),"prism-pitch-access.modification.1"};
    const auto mod=dc.createAudioModification(src,reinterpret_cast<ARAAudioModificationHostRef>(&modHost),&modProps);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAPlaybackRegionProperties,color)> regProps{kARAPlaybackTransformationNoChanges,o.sourceStart,o.duration,o.playbackStart,o.duration,context,seq,name.c_str(),&color};
    const auto reg=dc.createPlaybackRegion(mod,reinterpret_cast<ARAPlaybackRegionHostRef>(&regionHost),&regProps);
    if (o.sensitivity >= 0) {
        // Restore only the track settings into this isolated Prism instance, before analysis.
        std::ostringstream xml;
        xml << "<PitchViewer><PitchGroup GroupName=\"Test track\" StemDisplayName=\"Test track\" ShowMidi=\"1\" ShowNotes=\"0\" PitchAlgoName=\"" << o.profile << "\" Profile=\"" << o.profile << "\" NoteStart=\"" << std::setprecision(12) << o.sensitivity << "\"/></PitchViewer>";
        const auto group=xml.str();
        ArchiveAccess::Bytes settings{4,0,0,0};
        settings.insert(settings.end(),group.begin(),group.end());
        settings.insert(settings.end(),9,0); // terminated XML, zero archived modifications
        require(dc.supportsPartialPersistency() && dc.restoreObjectsFromArchive(
            reinterpret_cast<ARAArchiveReaderHostRef>(&settings),nullptr),"Prism declined the track settings.");
    }
#ifdef PRISM_BRIDGE_WORKER
    if (guide) {
        auto heldNotes = guide->makeScore(name);
        require(dc.supportsPartialPersistency() && dc.restoreObjectsFromArchive(
            reinterpret_cast<ARAArchiveReaderHostRef>(&heldNotes),nullptr),
            "Prism declined the piano audition setup.");
    }
#endif
    dc.endEditing();
    const auto cleanGraph=onExit([&]{
        dc.enableAudioSourceSamplesAccess(src,false);
        dc.beginEditing(); dc.destroyPlaybackRegion(reg); dc.destroyAudioModification(mod); dc.destroyAudioSource(src);
        dc.destroyRegionSequence(seq); dc.destroyMusicalContext(context); dc.endEditing();
    });
    dc.enableAudioSourceSamplesAccess(src,true);
    const int algoCount=dc.getProcessingAlgorithmsCount();
    std::cerr<<"processingAlgorithms="<<algoCount<<"\n";
    for (int i=0; i<algoCount; ++i) {
        const auto* a=dc.getProcessingAlgorithmProperties(i);
        if (a) std::cerr<<"algorithm["<<i<<"] id="<<a->persistentID<<" name="<<a->name<<"\n";
    }
    if (algoCount>0) std::cerr<<"sourceAlgorithm="<<dc.getProcessingAlgorithmForAudioSource(src)<<"\n";
    require(component->initialize(host)==kResultOk,"VST3 component initialization failed.");
    const auto endComponent=onExit([&]{component->terminate(); component=nullptr;});
    FUnknownPtr<V::IAudioProcessor> proc(component);
    FUnknownPtr<IPlugInEntryPoint2> araEntry(component);
    require(proc && araEntry,"Missing processor or ARA VST3 entry point.");
    const auto roles=kARAPlaybackRendererRole|kARAEditorRendererRole|kARAEditorViewRole;
    const auto* ext=araEntry->bindToDocumentControllerWithRoles(dc.getRef(),roles,roles);
    require(ext && ext->playbackRendererInterface && ext->editorViewInterface,"ARA binding failed.");
    Host::PlaybackRenderer renderer(ext); Host::EditorRenderer preview(ext); Host::EditorView editor(ext);
    renderer.addPlaybackRegion(reg);
    if (ext->editorRendererInterface) preview.addRegionSequence(seq);
    const auto removeRegion=onExit([&]{if (ext->editorRendererInterface) preview.removeRegionSequence(seq); renderer.removePlaybackRegion(reg);});
    const ARAContentTimeRange time{o.playbackStart,o.duration};
    const SizedStruct<ARA_STRUCT_MEMBER(ARAViewSelection,timeRange)> selection{1u,&reg,1u,&seq,&time};
    editor.notifySelection(&selection);

    VstCallbacks callbacks;
    FUnknownPtr<V::IEditController> combined(component);
    IPtr<V::IEditController> controller=combined;
    if (!controller) {
        TUID id{};
        require(component->getControllerClassId(id)==kResultOk,"No VST3 controller class.");
        controller=pf.createInstance<V::IEditController>(VST3::UID(id));
        require(controller && controller->initialize(host)==kResultOk,"VST3 controller initialization failed.");
    }
    const auto endController=onExit([&]{if (!combined) controller->terminate(); controller=nullptr;});
    controller->setComponentHandler(&callbacks);
    const auto removeHandler=onExit([&]{controller->setComponentHandler(nullptr);});
    FUnknownPtr<V::IConnectionPoint> cconn(component), econn(controller);
    if (!combined && cconn && econn) { cconn->connect(econn); econn->connect(cconn); }
    const auto disconnect=onExit([&]{if (!combined && cconn && econn) { econn->disconnect(cconn); cconn->disconnect(econn); }});
    V::SpeakerArrangement layout=V::SpeakerArr::kStereo;
    require(proc->setBusArrangements(&layout,1,&layout,1)==kResultOk,"Prism did not accept stereo buses.");
    V::ProcessSetup setup{V::kRealtime,V::kSample32,512,double(audio.rate)};
    require(proc->setupProcessing(setup)==kResultOk,"VST3 setupProcessing failed.");
    component->activateBus(V::kAudio,V::kInput,0,true); component->activateBus(V::kAudio,V::kOutput,0,true);
    require(component->setActive(true)==kResultOk,"VST3 setActive failed.");
    const auto deactivate=onExit([&]{component->setActive(false);});
    const auto processing=proc->setProcessing(true);
    const auto stop=onExit([&]{if (processing==kResultOk) proc->setProcessing(false);});
#ifdef PRISM_BRIDGE_WORKER
    if (guide) {
        // Wait for the restored note model to become visible to the same
        // public ARA reader used by normal playback before requesting PCM.
        dc.requestAudioSourceContentAnalysis(src,1,&notes);
        const auto timeout = Clock::now() + std::chrono::seconds(3);
        bool ready = false;
        int64_t prime = 0;
        while (!ready && Clock::now() < timeout) {
            MSG msg{};
            while (PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) { TranslateMessage(&msg); DispatchMessageW(&msg); }
            dc.notifyModelUpdates();
            if (dc.isPlaybackRegionContentAvailable(reg, notes)) {
                if (const auto reader = dc.createPlaybackRegionContentReader(reg,notes,nullptr)) {
                    ready = dc.getContentReaderEventCount(reader) == static_cast<int>(prismguide::roots.size());
                    dc.destroyContentReader(reader);
                }
            }
            processBlock(*proc,prismguide::sampleRate,prime,true);
            prime += 512;
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
        require(ready,"Prism did not publish the four piano audition notes.");
        guide->render(*proc);
        return 0;
    }
#endif
    IPtr<IPlugView> view;
    bool attached=false;
    const auto closeView=onExit([&]{if (view) { if (attached) view->removed(); view->setFrame(nullptr); view=nullptr; } if (callbacks.parent) DestroyWindow(callbacks.parent);});
    if (o.view) {
        view=owned(controller->createView(V::ViewType::kEditor));
        require(view && view->isPlatformTypeSupported(kPlatformTypeHWND)==kResultOk,"No Windows VST3 editor.");
#ifdef PRISM_BRIDGE_WORKER
        callbacks.parent=worker->createParent();
#else
        callbacks.parent=CreateWindowExW(WS_EX_NOACTIVATE,L"STATIC",L"Prism Archive Host",WS_POPUP|WS_CLIPCHILDREN,0,0,1024,700,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
#endif
        require(callbacks.parent,"Hidden editor parent could not be created.");
        view->setFrame(&callbacks);
        attached=view->attached(callbacks.parent,kPlatformTypeHWND)==kResultOk;
        require(attached,"Prism editor could not attach to the hidden host window.");
        ViewRect size{};
        if (view->getSize(&size)==kResultOk) callbacks.resizeView(view,&size);
        editor.notifySelection(&selection);
#ifdef PRISM_BRIDGE_WORKER
        worker->viewAttached();
#endif
    }
    std::cerr<<"hidden_editor_attached="<<attached<<" source_frames="<<audio.frames<<" rate="<<audio.rate<<"\n";
    dc.requestAudioSourceContentAnalysis(src,1,&notes);
    const auto start=Clock::now();
    auto nextBlock=start;
    const auto deadline=start+std::chrono::duration<double>(o.wait);
    auto readySince=Clock::time_point::max();
    bool complete=false;
    int64 playback=static_cast<int64>(std::llround(o.playbackStart*audio.rate));
    size_t blocks{};
    do {
        MSG msg{};
        while (PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) { TranslateMessage(&msg); DispatchMessageW(&msg); }
#ifdef PRISM_BRIDGE_WORKER
        if (!worker->alive()) return 2;
#endif
        dc.notifyModelUpdates();
        const auto now=Clock::now();
        const bool updatesDelivered=updates.completed || (updates.progressEvents==0 && updates.contentEvents>0);
        if (updatesDelivered && dc.isPlaybackRegionContentAvailable(reg, notes)) {
            if (readySince==Clock::time_point::max()) readySince=now;
            if (now-readySince>=std::chrono::milliseconds(200)) {
                complete=true;
                break;
            }
        } else readySince=Clock::time_point::max();
        if (now>=nextBlock) {
            processBlock(*proc,double(audio.rate),playback);
            ++blocks; playback+=512;
            nextBlock=now+std::chrono::microseconds(512000000ull/audio.rate);
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    } while (Clock::now()<deadline);
    const double elapsed=std::chrono::duration<double>(Clock::now()-start).count();
    const bool incomplete=dc.isAudioSourceContentAnalysisIncomplete(src,notes);
    const bool regionAvailable=dc.isPlaybackRegionContentAvailable(reg,notes);
    std::cerr<<"reads="<<access.reads<<" readers="<<access.readers<<" frames_requested="<<access.frames
             <<" process_blocks="<<blocks<<" progress_events="<<updates.progressEvents<<" content_events="<<updates.contentEvents
             <<" analysis_incomplete="<<incomplete<<" region_notes_available="<<regionAvailable<<" status="<<(complete?"complete":"timeout")<<"\n";
    modelResults(dc,src,mod,reg,o.out);
    const auto archiveBytes=saveArchive(dc,o.out);
    MemoryStream state;
    const auto stateResult=component->getState(&state);
    std::cerr<<"component_state result="<<stateResult<<" bytes="<<state.getSize()<<"\n";
    if (stateResult==kResultOk) writeFile(o.out/"component.state",state.getData(),state.getSize());
    MemoryStream controllerState;
    const auto controllerResult=controller->getState(&controllerState);
    if (controllerResult==kResultOk && controllerState.getSize()) writeFile(o.out/"controller.state",controllerState.getData(),controllerState.getSize());
    std::ofstream meta(o.out/"host.json");
    meta.exceptions(std::ios::badbit | std::ios::failbit);
    meta<<std::setprecision(17)<<std::boolalpha
        <<"{\n  \"schema\": \"prism-archive-host/v1\",\n  \"plugin\": \"Prism\", \"plugin_version\": "<<jsonString(af->version)
        <<", \"bundle\": "<<jsonString(o.plugin.u8string())<<",\n  \"document_archive_id\": "<<jsonString(af->documentArchiveID)
        <<", \"archive_size_bytes\": "<<archiveBytes<<",\n  \"onnx_runtime_path\": "<<jsonString(fs::path(runtimeFile).u8string())
        <<",\n  \"source\": {\"path\": "<<jsonString(o.wave.u8string())<<", \"sample_rate_hz\": "<<audio.rate
        <<", \"sample_frames\": "<<audio.frames<<", \"channels\": "<<audio.channels<<"},"
        <<"\n  \"source_start_s\": "<<o.sourceStart<<", \"playback_start_s\": "<<o.playbackStart<<", \"region_duration_s\": "<<o.duration
        <<",\n  \"ara_notes_tsv_start_domain\": \"source_seconds_observed_prism_1.0.1\","
        <<" \"playback_mapping\": \"playback_start_s + source_time_s - source_start_s\","
        <<" \"raw_note_rows_are_clipped\": false"
        <<",\n  \"hidden_editor_attached\": "<<attached<<", \"host_tempo_bpm\": 120, \"host_meter\": [4,4],"
        <<"\n  \"status\": "<<jsonString(complete?"complete":"timeout")<<", \"wait_limit_s\": "<<o.wait<<", \"elapsed_wait_s\": "<<elapsed
        <<",\n  \"model_updates\": {\"progress_events\": "<<updates.progressEvents<<", \"last_progress_completed\": "<<updates.completed
        <<", \"last_progress_value\": "<<updates.lastProgressValue
        <<", \"content_events\": "<<updates.contentEvents<<"},\n  \"audio_readers_created\": "<<access.readers.load()
        <<", \"audio_read_calls\": "<<access.reads.load()<<", \"audio_frames_requested\": "<<access.frames.load()
        <<", \"vst_process_blocks\": "<<blocks<<",\n  \"source_analysis_incomplete\": "<<incomplete
        <<", \"playback_region_notes_available\": "<<regionAvailable<<",\n  \"ara_processing_algorithms\": [";
    for (int i=0; i<algoCount; ++i) {
        const auto* a=dc.getProcessingAlgorithmProperties(i);
        if (i) meta<<", ";
        if (a) meta<<"{\"index\": "<<i<<", \"id\": "<<jsonString(a->persistentID)<<", \"name\": "<<jsonString(a->name)<<"}";
        else meta<<"null";
    }
    meta<<"], \"ara_source_algorithm_index\": ";
    if (algoCount>0) meta<<dc.getProcessingAlgorithmForAudioSource(src); else meta<<"null";
    meta<<",\n  \"component_state_result\": "<<stateResult<<", \"component_state_bytes\": "<<state.getSize()
        <<", \"controller_state_result\": "<<controllerResult<<", \"controller_state_bytes\": "<<controllerState.getSize()
        <<",\n  \"vst_parameters\": [";
    for (int i=0; i<controller->getParameterCount(); ++i) {
        V::ParameterInfo info{};
        if (i) meta<<", ";
        if (controller->getParameterInfo(i,info)!=kResultOk) { meta<<"null"; continue; }
        const auto pTitle=fs::path(std::u16string(info.title)).u8string();
        meta<<"{\"id\": "<<info.id<<", \"title\": "<<jsonString(pTitle)<<", \"normalized\": "<<controller->getParamNormalized(info.id)<<"}";
    }
    meta<<"]\n}\n";
    meta.close();
#ifdef PRISM_BRIDGE_WORKER
    if (complete) {
        LiveDocument session{dc,src,mod,reg,editor,selection,*proc,audio.rate,playback,o.out,updates,
                             document,component.get(),controller.get(),view.get(),callbacks.parent,audio};
        worker->serve(session,o);
    }
#endif
    return complete?0:2;
}

int wmain(int argc, wchar_t** argv) {
#ifdef PRISM_BRIDGE_WORKER
    if (argc == 3 && std::wstring_view(argv[1]) == L"--prism-guide-bank") {
        try {
            PrismGuideWriter guide(argv[2]);
            try {
                Options o;
                o.view = false;
                o.wave = L"QQ guide.wav";
                return run(o, nullptr, &guide);
            } catch (const std::exception& e) { guide.fail(e); return 1; }
        } catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
    }
    return workerMain(argc,argv,[](Options o,WorkerSession& worker){return run(std::move(o),&worker);});
#else
    try { return run(options(argc,argv)); }
    catch (const std::exception& e) { std::cerr<<"error: "<<e.what()<<"\n"; return 1; }
#endif
}
