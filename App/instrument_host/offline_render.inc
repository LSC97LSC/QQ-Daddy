// Dedicated one-shot offline processor. Interprocess data travels over pipes only.
// The process owns every plugin instance and never opens an audio device.
#include "public.sdk/source/vst/hosting/eventlist.h"
#include "pluginterfaces/vst/ivstprocesscontext.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <future>
#include <thread>
#include <sstream>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#else
#include <unistd.h>
#endif

namespace {
template<class T> T take() {
    T v{};
    check(std::fread(&v, sizeof(v), 1, stdin)==1, "Incomplete render input");
    return v;
}
static void renderStage(const char* stage) {
    if (std::getenv("QQ_DADDY_RENDER_TRACE")) {
        std::fprintf(stderr,"QD render: %s\n",stage);
        std::fflush(stderr);
    }
}
struct NotePoint { uint32_t at, pitch, velocity, id, channel; };
struct MidiCCPoint { uint32_t at, number, value, channel; ParamID id; };
struct Change { ParamID id; double value; std::string name; };

void renderOffline(FILE* pipe, const fs::path& modulePath, const std::string& cid) {
    auto magic=take<uint32_t>();
    bool inspect=magic==0x31504451;
    // Keep QDR1 and QDP1 byte-compatible. QDM1 and QDX1 carry one input
    // sample per frame. QDX1 requests a real mono-to-stereo processor.
    const bool monoIn=magic==0x314D4451 || magic==0x31584451;
    const int32 mainIn=monoIn?1:2, mainOut=magic==0x314D4451?1:2;
    // QDS2 is a continuous, paced instrument. Timestamped CCs follow the notes.
    // Send PCM in blocks and keep one processor alive across the entire phrase.
    const bool stream=magic==0x32534451;
    check(stream || inspect || monoIn || magic==0x31524451, "Unknown render protocol");
    auto rate=take<uint32_t>(), frames=take<uint32_t>(), isSynth=take<uint32_t>();
    auto stateBytes=take<uint32_t>(), eventCount=take<uint32_t>(), changeCount=take<uint32_t>();
    auto tempo=take<double>(), start=take<double>();
    check(rate>=8000 && rate<=192000 && frames>0 &&
          (stream ? (isSynth==1 && frames<=0x7fffffffu) : frames<=rate*65) &&
          stateBytes<=256*1024*1024 && eventCount<=200000 && changeCount<=128 &&
          std::isfinite(tempo) && tempo>0 && tempo<=1000 && std::isfinite(start) && start>=0 &&
          isSynth<=1 && !(monoIn && isSynth), "Invalid render limits");
    std::vector<char> data(stateBytes);
    check(std::fread(data.data(),1,stateBytes,stdin)==stateBytes,"Missing preset data");
    std::vector<NotePoint> notes;
    for (uint32_t i=0;i<eventCount;i++) {
        NotePoint n{take<uint32_t>(),take<uint32_t>(),take<uint32_t>(),take<uint32_t>(),take<uint32_t>()};
        check((!i || n.at>=notes.back().at) && n.at<frames && n.pitch<128 && n.velocity<128 &&
              n.channel<16 && n.id<200000,"Invalid MIDI event");
        notes.push_back(n);
    }
    std::vector<MidiCCPoint> controls;
    if(stream) {
        auto total=take<uint32_t>();
        check(total<=250000,"Too many MIDI CC points");
        controls.reserve(total);
        for(uint32_t i=0;i<total;i++) {
            MidiCCPoint cc{take<uint32_t>(),take<uint32_t>(),take<uint32_t>(),take<uint32_t>(),0};
            check(cc.at<frames && cc.number<120 && cc.value<128 && cc.channel<16 &&
                  (!i || cc.at>=controls.back().at),"Invalid MIDI CC point");
            controls.push_back(cc);
        }
    }
    std::vector<Change> changes;
    for (uint32_t i=0;i<changeCount;i++) {
        auto id=take<uint32_t>(); auto value=take<double>(); auto size=take<uint32_t>();
        check(size>0 && size<=512 && std::isfinite(value) && value>=0 && value<=1,"Invalid parameter edit");
        std::string name(size,' ');
        check(std::fread(name.data(),1,size,stdin)==size,"Invalid parameter label");
        changes.push_back({id,value,name});
    }
    std::vector<float> audio(stream?1024u:2*frames,0.f);
    if (!isSynth && !inspect) {
        const auto samples=static_cast<size_t>(frames)*mainIn;
        check(std::fread(audio.data(),sizeof(float),samples,stdin)==samples,"Incomplete audio");
        // Preserve the existing interleaved output wire format and the in-place delay flush.
        if (monoIn) for (size_t j=frames;j>0;--j) {
            audio[2*j-2]=audio[j-1];
            audio[2*j-1]=0.f;
        }
    }
#ifdef QQD_DISPLAY
    check((monoIn || magic==0x31524451) && !isSynth && frames<=rate*10,"Expected a short effect preview");
    auto at=take<uint32_t>(),settle=take<uint32_t>();
    check(at>0 && at<frames && settle<=2000,"Invalid display timing");
#endif
    std::string why;
    renderStage("module");
    auto host=owned(new HostApplication);
    auto module=VST3::Hosting::Module::create(modulePath.u8string(),why);
    if (!module) throw std::runtime_error("VST3 load failed: "+why);
    const auto& factory=module->getFactory();
    factory.setHostContext(host);
    PluginContextFactory::instance().setPluginContext(host);
    for (const auto& info:factory.classInfos()) {
        if (info.category()!=kVstAudioEffectClass || info.ID().toString()!=cid) continue;
#ifdef QQD_DISPLAY
        qdd::DisplayProvider provider(factory,info,true);
#else
        PlugProvider provider(factory,info,true);
#endif
        renderStage("initialize");
        check(provider.initialize(),"Failed to initialize VST3");
#ifdef QQD_DISPLAY
        if(cid=="ED57BD725C60467EA64DD2F400758B6F")provider.usePeerLink();
#endif
        auto c=owned(provider.getComponent()); auto ctrl=owned(provider.getController());
        check(c && ctrl,"VST3 component/controller unavailable");
        FUnknownPtr<IAudioProcessor> proc(c.get());
        check(bool(proc) && proc->canProcessSampleSize(kSample32)==kResultTrue,"VST3 lacks float32 processing");
        // Configure the sampler before restoring a bank. Reconfiguring
        // during asynchronous sample loading can block the controller.
        const int32 size=512;
        const auto mode=isSynth?kRealtime:kOffline;
        ProcessSetup setup{mode,kSample32,size,double(rate)};
        if (!inspect && isSynth) {
            renderStage("synth setup");
            check(proc->setupProcessing(setup)==kResultOk,"VST3 rejected instrument processing");
        }
#ifdef _WIN32
        // HALion Sonic 7.1.40 on Windows can abort in FreeLibrary after
        // playing a loaded bank. Keep a private pre-bank snapshot. Restoring
        // it while the controller is alive lets the sampler retire the bank.
        const bool resetBank=isSynth && !inspect && !data.empty() &&
                             cid=="8070628D8A894713A7FF69E89507DAEA";
        MemoryStream initialBank;
        if (resetBank) {
            renderStage("capture initial bank");
            auto uid=FUID::fromTUID(info.ID().data());
            check(PresetFile::savePreset(&initialBank,uid,c,ctrl) && initialBank.getSize()>0,
                  "HALion Sonic initial state unavailable");
        }
#endif
        if (!data.empty()) {
            MemoryStream preset(data.data(),data.size());
            auto uid=FUID::fromTUID(info.ID().data());
            renderStage("load preset");
            check(PresetFile::loadPreset(&preset,uid,c,ctrl),"VST3 rejected saved state");
            pump(isSynth?700:60);
        }
        if(inspect) {
            auto count=ctrl->getParameterCount();
            check(count>=0 && count<=262144,"Unexpected parameter count");
            std::ostringstream out;
            out << "QDP1[";
            bool first=true;
            for(int32 i=0;i<count;i++) {
                ParameterInfo pi{};
                if(ctrl->getParameterInfo(i,pi)!=kResultOk || !pi.title[0] ||
                   (pi.flags & ParameterInfo::kIsHidden)) continue;
                auto value=ctrl->getParamNormalized(pi.id);
                if(!std::isfinite(value)) continue;
                String128 display{};
                ctrl->getParamStringByValue(pi.id,value,display);
                if(!first) out << ',';
                first=false;
                out << "{\"id\":" << pi.id << ",\"name\":" << quote(utf8(pi.title,128))
                    << ",\"value\":" << std::setprecision(17) << value
                    << ",\"display\":" << quote(utf8(display,128))
                    << ",\"unit\":" << quote(utf8(pi.units,128))
                    << ",\"read_only\":" << ((pi.flags & ParameterInfo::kIsReadOnly)?"true":"false") << "}";
            }
            out << "]";
            auto json=out.str();
            check(std::fwrite(json.data(),1,json.size(),pipe)==json.size(),"Output pipe unavailable");
            return;
        }
        renderStage("bus setup");
        if (!isSynth) {
            // The component state is restored, but buses are still inactive.
            // Preserve optional bus arrangements, then deactivate auxiliary inputs.
            const auto nIn=c->getBusCount(kAudio,kInput), nOut=c->getBusCount(kAudio,kOutput);
            check(nIn>0 && nIn<=256 && nOut>0 && nOut<=256,"Missing or excessive VST3 audio buses");
            auto channels=[&](BusDirection dir) {
                BusInfo b{};
                return c->getBusInfo(kAudio,dir,0,b)==kResultOk ? b.channelCount : -1;
            };
            if (monoIn || channels(kInput)!=mainIn || channels(kOutput)!=mainOut) {
                renderStage("main bus negotiation");
                auto layouts=[&](BusDirection dir,int32 n,int32 width) {
                    std::vector<SpeakerArrangement> buses(n);
                    buses[0]=width==1?SpeakerArr::kMono:SpeakerArr::kStereo;
                    for(int32 i=1;i<n;++i) {
                        check(proc->getBusArrangement(dir,i,buses[i])==kResultOk,
                              "Unconfirmed auxiliary bus layout");
                    }
                    return buses;
                };
                auto ins=layouts(kInput,nIn,mainIn), outs=layouts(kOutput,nOut,mainOut);
                auto ok=proc->setBusArrangements(ins.data(),nIn,outs.data(),nOut);
                // A processor may accept the main buses but negotiate a different
                // inactive sidechain. Re-propose its reported auxiliary layouts once.
                if (ok==kResultFalse && (nIn>1 || nOut>1) &&
                    c->getBusCount(kAudio,kInput)==nIn && c->getBusCount(kAudio,kOutput)==nOut) {
                    ins=layouts(kInput,nIn,mainIn);
                    outs=layouts(kOutput,nOut,mainOut);
                    ok=proc->setBusArrangements(ins.data(),nIn,outs.data(),nOut);
                }
                const auto in=channels(kInput), out=channels(kOutput);
                SpeakerArrangement actualIn{},actualOut{};
                const bool exact=proc->getBusArrangement(kInput,0,actualIn)==kResultOk &&
                    proc->getBusArrangement(kOutput,0,actualOut)==kResultOk &&
                    actualIn==(mainIn==1?SpeakerArr::kMono:SpeakerArr::kStereo) &&
                    actualOut==(mainOut==1?SpeakerArr::kMono:SpeakerArr::kStereo);
                if(ok!=kResultTrue || !exact || in!=mainIn || out!=mainOut) {
                    throw std::runtime_error("VST3 bus layout requested "+std::to_string(mainIn)+"->"+
                        std::to_string(mainOut)+", reported "+std::to_string(in)+"->"+std::to_string(out)+
                        (ok==kResultTrue?"":" (rejected)"));
                }
            }
            check(proc->setupProcessing(setup)==kResultOk,"VST3 rejected offline processing");
        }
        for (auto dir:{kInput,kOutput}) {
            auto num=c->getBusCount(kAudio,dir);
            check(num>=0 && num<=256,"Unexpected bus count");
            for(int b=0;b<num;b++) c->activateBus(kAudio,dir,b,b==0);
        }
        if (isSynth) {
            check(c->getBusCount(kEvent,kInput)>0,"No VST3 note input");
            c->activateBus(kEvent,kInput,0,true);
        }
        renderStage("buffers");
        HostProcessData block;
        check(block.prepare(*c,size,kSample32),"Cannot allocate VST3 audio buffers");
        check(block.numOutputs>=1 && block.outputs[0].numChannels==mainOut &&
              (isSynth || (block.numInputs>0 && block.inputs[0].numChannels==mainIn)),
              "VST3 main bus changed after negotiation");
        block.processMode=mode;
        ProcessContext context{};
        context.sampleRate=rate;
        context.state=ProcessContext::kPlaying | ProcessContext::kTempoValid | ProcessContext::kProjectTimeMusicValid;
        context.tempo=tempo;
        block.processContext=&context;
        EventList events(4096),outEvents(1024);
        // Query this controller only, after loading its preset. The MIDI CC
        // number is not a VST3 ParamID. Never guess a mapping or skip a curve.
        std::map<uint32_t,ParamID> assignments;
        if(!controls.empty()) {
            renderStage("map MIDI CC");
            FUnknownPtr<IMidiMapping> mapping(ctrl.get());
            check(bool(mapping),"No VST3 IMidiMapping for MIDI CC. No CC preview produced.");
            for(auto& cc:controls) {
                const uint32_t key=cc.channel*128+cc.number;
                auto found=assignments.find(key);
                if(found==assignments.end()) {
                    ParamID pid=kNoParamId;
                    if(mapping->getMidiControllerAssignment(0,int16(cc.channel),CtrlNumber(cc.number),pid)!=kResultOk || pid==kNoParamId)
                        throw std::runtime_error("Unmapped CC"+std::to_string(cc.number)+" on channel "+std::to_string(cc.channel+1));
                    for(const auto& ch:changes)
                        check(ch.id!=pid,"A CC assignment overlaps a static preview edit");
                    for(const auto& prev:assignments)
                        check(prev.second!=pid,"Two MIDI CC lanes share a VST3 assignment");
                    found=assignments.emplace(key,pid).first;
                }
                cc.id=found->second;
            }
        }
        ParameterChanges parameters(int32(changes.size()+assignments.size()+1)),outParams(256);
        block.inputEvents=&events; block.outputEvents=&outEvents;
        block.inputParameterChanges=&parameters; block.outputParameterChanges=&outParams;
        renderStage("activate");
        check(c->setActive(true)==kResultOk,"VST3 activation failed");
        proc->setProcessing(true);
#ifdef QQD_DISPLAY
        qdd::Editor editor;
        editor.at=at;editor.settle=settle;
#endif
        uint32_t delay=0;
        std::exception_ptr failure;
        try {
#ifdef QQD_DISPLAY
            renderStage("display attach");
            editor.open(ctrl.get());
            editor.capture(0,0);
#endif
            for (auto& change:changes) {
                bool matched=false;
                for (int32 i=0;i<ctrl->getParameterCount();i++) {
                    ParameterInfo pi{};
                    if(ctrl->getParameterInfo(i,pi)!=kResultOk || pi.id!=change.id) continue;
                    check(!(pi.flags & (ParameterInfo::kIsReadOnly|ParameterInfo::kIsHidden)) &&
                          utf8(pi.title,128)==change.name,"Parameter label changed or read-only");
                    matched=true; break;
                }
#ifdef QQD_DISPLAY
                check(matched,"Unknown VST3 parameter");
                auto rc=ctrl->setParamNormalized(change.id,change.value);
                // A few controllers report false even after accepting the actual
                // value. Limit this compatibility check to the tested class and
                // require a matching independent readback before delivering.
                if(rc!=kResultOk){
                    std::fprintf(stderr,"controller rc=%d actual=%.9f expected=%.9f\n",
                                 int(rc),ctrl->getParamNormalized(change.id),change.value);
                    check(cid=="5653545A415A564F7A6F6E652050726F" && rc==kResultFalse,
                          "VST3 parameter rejected");
                }
#else
                check(matched && ctrl->setParamNormalized(change.id,change.value)==kResultOk,
                      "VST3 parameter not found or rejected");
#endif
                int32 index=0;
                auto queue=parameters.addParameterData(change.id,index);
                check(queue && queue->addPoint(0,change.value,index)==kResultOk,"Parameter queue failed");
            }
            renderStage("streaming");
            if(isSynth) {
                // Large samplers can read the bank asynchronously even after activation.
                // Do not mistake an early, silent attack for the requested patch.
                const auto& name=info.name();
                const bool streaming=name.rfind("Kontakt",0)==0 || stateBytes>=2u*1024u*1024u;
                pump(streaming ? 14000 : 4800);
            }
            renderStage("audio");
            delay=proc->getLatencySamples();
            check(delay<=rate*5,"VST3 latency exceeds five seconds");
            if(stream) {
                const uint32_t n=uint32_t(controls.size());
                check(std::fwrite("QDS2",1,4,pipe)==4 && std::fwrite(&delay,4,1,pipe)==1 &&
                      std::fwrite(&n,4,1,pipe)==1 && std::fflush(pipe)==0,"Output pipe unavailable");
            }
            // Keep the main thread available for sampler loading and controller messages.
#ifdef QQD_DISPLAY
            // This worker has no audio thread or device. Drive one offline batch per
            // UI tick, outside process(), so wall-clock meters can advance.
            {
#else
            auto processing=std::async(std::launch::async,[&] {
#endif
                auto origin=std::chrono::steady_clock::now();
                size_t next=0, nextControl=0;
                for(uint32_t pos=0;pos<frames+delay;pos+=size) {
                    int32 count=std::min<uint32_t>(size,frames+delay-pos);
                    block.numSamples=count;
                    context.projectTimeSamples=std::llround(start*rate)+pos;
                    context.projectTimeMusic=(start+double(pos)/rate)*tempo/60;
                    events.clear(); outEvents.clear(); outParams.clearQueue();
                    while(nextControl<controls.size() && controls[nextControl].at<pos+count) {
                        const auto& cc=controls[nextControl++];
                        int32 index=0;
                        auto queue=parameters.addParameterData(cc.id,index);
                        check(queue && queue->addPoint(int32(cc.at-pos),cc.value/127.0,index)==kResultOk,
                              "MIDI CC parameter queue failed");
                    }
                    while(next<notes.size() && notes[next].at<pos+count) {
                        const auto n=notes[next++];
                        Event e{}; e.busIndex=0; e.sampleOffset=int32(n.at-pos);
                        e.ppqPosition=(start+double(n.at)/rate)*tempo/60;
                        if(n.velocity) {
                            e.type=Event::kNoteOnEvent;
                            e.noteOn.channel=int16(n.channel); e.noteOn.pitch=int16(n.pitch);
                            e.noteOn.velocity=n.velocity/127.f; e.noteOn.noteId=int32(n.id);
                        } else {
                            e.type=Event::kNoteOffEvent;
                            e.noteOff.channel=int16(n.channel); e.noteOff.pitch=int16(n.pitch);
                            e.noteOff.noteId=int32(n.id);
                        }
                        check(events.addEvent(e)==kResultOk,"MIDI block is too dense");
                    }
                    for(int i=0;i<block.numInputs;i++){
                        auto& bus=block.inputs[i];bus.silenceFlags=0;
                        for(int ch=0;ch<bus.numChannels;ch++){
                            auto buf=bus.channelBuffers32[ch];
                            std::fill_n(buf,count,0.f);
                            if(!isSynth && i==0)
                                for(int j=0;j<count && pos+j<frames;j++) buf[j]=audio[2*(pos+j)+ch];
                        }
                    }
                    for(int i=0;i<block.numOutputs;i++) {
                        auto& bus=block.outputs[i];bus.silenceFlags=0;
                        for(int ch=0;ch<bus.numChannels;ch++) std::fill_n(bus.channelBuffers32[ch],count,0.f);
                    }
                    check(proc->process(block)==kResultOk,"Offline VST3 block failed");
#ifdef QQD_DISPLAY
                    for(int q=0;q<outParams.getParameterCount();++q){
                        auto queue=outParams.getParameterData(q);
                        int32 offset=0; ParamValue v=0;
                        if(queue && queue->getPointCount()>0 &&
                           queue->getPoint(queue->getPointCount()-1,offset,v)==kResultOk &&
                           std::isfinite(v)) ctrl->setParamNormalized(queue->getParameterId(),v);
                    }
                    const uint32_t done=pos+count;
                    if(done%(2*size)==0 || done>=frames+delay ||
                        (pos<editor.at && done>=editor.at)) {
                        auto until=origin+std::chrono::microseconds(1000000LL*done/rate);
                        do {pump(1);}while(std::chrono::steady_clock::now()<until);
                    }
                    if(pos<editor.at && done>=editor.at)editor.capture(1,done);
#else
                    if(isSynth) std::this_thread::sleep_until(origin+std::chrono::microseconds(1000000LL*(pos+count)/rate));
#endif
                    parameters.clearQueue();
                    const int validStart=pos>=delay?0:int(std::min<uint32_t>(count,delay-pos));
                    for(int j=validStart;j<count;j++) {
                        for(int ch=0;ch<mainOut;ch++) {
                            float v=block.outputs[0].channelBuffers32[ch][j];
                            check(std::isfinite(v),"Non-finite VST3 audio");
                            audio[2*(stream?uint32_t(j-validStart):(pos+j-delay))+ch]=v;
                        }
                    }
                    if(stream && count>validStart) {
                        const size_t items=2u*size_t(count-validStart);
                        check(std::fwrite(audio.data(),sizeof(float),items,pipe)==items,"Audio stream write failed");
                    }
                }
                check(nextControl==controls.size() && next==notes.size(),"Incomplete MIDI delivery");
#ifdef QQD_DISPLAY
            }
            editor.capture(2,frames+delay);
            if(cid=="5653545A415A564F7A6F6E652050726F") {
                for(const auto& edit:changes){
                    double got=ctrl->getParamNormalized(edit.id);
                    std::fprintf(stderr,"controller final=%.9f expected=%.9f\n",got,edit.value);
                    check(std::isfinite(got) && std::abs(got-edit.value)<1.e-5,"Parameter readback mismatch");
                }
            }
#else
            });
            while(processing.wait_for(std::chrono::milliseconds(3))!=std::future_status::ready) pump(4);
            processing.get();
#endif
            check(proc->getLatencySamples()==delay,"VST3 latency changed during render");
        } catch(...) {
            failure=std::current_exception();
        }
#ifdef QQD_DISPLAY
        proc->setProcessing(false);
        if(!failure){pump(editor.settle);editor.capture(3,frames+delay);}
        c->setActive(false);
#else
        proc->setProcessing(false); c->setActive(false);
#endif
        block.unprepare();
#ifdef _WIN32
        if (resetBank) {
            renderStage("release sampler bank");
            MemoryStream bank(initialBank.getData(),initialBank.getSize());
            auto uid=FUID::fromTUID(info.ID().data());
            check(PresetFile::loadPreset(&bank,uid,c,ctrl),"HALion Sonic state cleanup failed");
            pump(1000);
        }
#endif
        if (failure) std::rethrow_exception(failure);
        renderStage("output");
        if(stream) {
            check(std::fflush(pipe)==0,"Audio stream flush failed");
            renderStage("unload");
            return;
        }
        check(std::fwrite("QDR1",1,4,pipe)==4 && std::fwrite(&delay,4,1,pipe)==1 &&
              std::fwrite(audio.data(),sizeof(float),audio.size(),pipe)==audio.size() &&
              std::fflush(pipe)==0,"Output pipe unavailable");
#ifdef QQD_DISPLAY
        editor.send(pipe);
#endif
        renderStage("unload");
        return;
    }
    throw std::runtime_error("No matching VST3 class");
}
static int pipeRender(const fs::path& module,const std::string& cid) {
#ifdef _WIN32
    auto hr=CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED);
    _setmode(_fileno(stdin),_O_BINARY);
    int handle=_dup(_fileno(stdout));
    _dup2(_fileno(stderr),_fileno(stdout));
    auto pipe=_fdopen(handle,"wb");
    if(pipe) _setmode(_fileno(pipe),_O_BINARY);
#else
    auto handle=dup(STDOUT_FILENO);
    dup2(STDERR_FILENO,STDOUT_FILENO);
    auto pipe=fdopen(handle,"wb");
#endif
    int result=0;
    try {
        check(pipe!=nullptr,"Missing pipe");
        renderOffline(pipe,module,cid);
        renderStage("finished");
    } catch(const std::exception& e) {
        std::fprintf(stderr,"Render failed: %s\n",e.what());
        result=1;
    }
    if (pipe) std::fclose(pipe);
#ifdef _WIN32
    if (SUCCEEDED(hr)) CoUninitialize();
#endif
    return result;
}
}
