// Exercise the shipping VST3, including the regular insert and out-of-process audio API.
#include <psapi.h>
#pragma comment(lib,"psapi.lib")
static size_t privateBytes() {
    PROCESS_MEMORY_COUNTERS_EX m{};
    check(GetProcessMemoryInfo(GetCurrentProcess(),reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&m),sizeof m),"Process metrics unavailable");
    return m.PrivateUsage;
}
static int testInserts(const fs::path& bundle,int count,int seconds){
    check(count>0&&count<=256&&seconds>=4&&seconds<=120,"Invalid test size");
    check(SUCCEEDED(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED)),"COM init");
    auto com=finally([]{CoUninitialize();});
    std::string error;auto module=VST3::Hosting::Module::create(bundle.u8string(),error);
    check((bool)module,"Cannot load VST3");
    auto& factory=module->getFactory();auto host=owned(new V::HostApplication());
    factory.setHostContext(host);auto releaseHost=finally([&]{factory.setHostContext(nullptr);});
    struct Instance {IPtr<V::IComponent> component;IPtr<V::IAudioProcessor> audio;};
    std::vector<Instance> tracks;
    auto clean=finally([&]{for(auto& t:tracks){t.audio->setProcessing(false);t.component->setActive(false);t.component->terminate();}tracks.clear();});
    constexpr int frames=256;constexpr double rate=48000;
    size_t first=0;
    for(auto& type:factory.classInfos())if(type.category()==kVstAudioEffectClass&&type.name()==product){
        for(int i=0;i<count;++i){
            auto c=factory.createInstance<V::IComponent>(type.ID());
            check(c && c->initialize(host)==kResultOk,"init effect");
            FUnknownPtr<V::IAudioProcessor> p(c);check(p!=nullptr,"processor");
            V::SpeakerArrangement stereo=V::SpeakerArr::kStereo;check(p->setBusArrangements(&stereo,1,&stereo,1)==kResultOk,"layout");
            V::ProcessSetup setup{V::kRealtime,V::kSample32,frames,rate};
            check(p->setupProcessing(setup)==kResultOk,"prepare");
            c->activateBus(V::kAudio,V::kInput,0,true);c->activateBus(V::kAudio,V::kOutput,0,true);
            check(c->setActive(true)==kResultOk,"activate");p->setProcessing(true);tracks.push_back({c,p});
            pump();if(i==0){std::this_thread::sleep_for(std::chrono::milliseconds(70));pump();first=privateBytes();}
        }
    }
    check((int)tracks.size()==count,"instance count");
    auto ready=privateBytes();
    std::cout<<"{\"instances\":"<<count<<",\"private_after_first\":"<<first<<",\"private_after_all\":"<<ready<<"}"<<std::endl;
    float left[frames],right[frames],outLeft[frames],outRight[frames];float* inputs[]={left,right};float* outputs[]={outLeft,outRight};
    V::AudioBusBuffers in{},out{};in.numChannels=out.numChannels=2;in.channelBuffers32=inputs;out.channelBuffers32=outputs;
    V::ProcessContext ctx{};ctx.state=V::ProcessContext::kPlaying;ctx.sampleRate=rate;
    V::ProcessData d{};d.processMode=V::kRealtime;d.symbolicSampleSize=V::kSample32;d.numInputs=d.numOutputs=1;
    d.inputs=&in;d.outputs=&out;d.numSamples=frames;d.processContext=&ctx;
    auto start=Clock::now();int tick=0,n=0;double us=0;
    for(;tick<seconds*rate/frames;++tick){
        ctx.projectTimeSamples=(int64)tick*frames;
        for(int i=0;i<frames;++i){
            left[i]=(float)(.2*std::sin((ctx.projectTimeSamples+i)*440.*6.283185307179586/rate));
            right[i]=-.5f*left[i];
        }
        auto before=Clock::now();
        for(auto& t:tracks){out.silenceFlags=0;check(t.audio->process(d)==kResultOk,"process failed");}
        us+=std::chrono::duration<double,std::micro>(Clock::now()-before).count();++n;
        check(std::equal(left,left+frames,outLeft)&&std::equal(right,right+frames,outRight),"Insert altered the samples");
        pump();
        if((tick+1)%188==0){std::cout<<"{\"second\":"<<(tick+1)/188<<",\"us_per_block\":"<<us/n<<",\"private\":"<<privateBytes()<<"}"<<std::endl;us=0;n=0;}
        std::this_thread::sleep_until(start+std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>((tick+1)*frames/rate)));
    }
    return 0;
}

