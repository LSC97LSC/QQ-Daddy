#include "LiveAudioTap.h"
#include <map>
#include <mutex>
#include <cmath>
#if JUCE_WINDOWS
 #include <windows.h>
 #include <bcrypt.h>
 #pragma comment(lib, "bcrypt.lib")
#else
 #include <sys/stat.h>
 #include <cstdlib>
#endif

namespace qqprism_bridge {
using namespace juce;
namespace {
constexpr int maximumMs = 4000;
struct Window {
    Window(int frames, int channels, double rate)
        : samples((size_t)frames * (size_t)channels), frames(frames), channels(channels), rate(rate) {}
    std::vector<float> samples;
    const int frames, channels;
    const double rate;
    int written = 0;
    std::atomic<bool> complete{false}, invalid{false};
};
String token() {
    uint8 bytes[32];
   #if JUCE_WINDOWS
    if(BCryptGenRandom(nullptr,bytes,sizeof bytes,BCRYPT_USE_SYSTEM_PREFERRED_RNG)!=0)return {};
   #else
    arc4random_buf(bytes,sizeof bytes);
   #endif
    return String::toHexString(bytes,sizeof bytes,0);
}
File discoveryDirectory() {
   #if JUCE_WINDOWS
    auto base=SystemStats::getEnvironmentVariable("LOCALAPPDATA",{});
    return File::isAbsolutePath(base)?File(base).getChildFile("QQ Daddy/Listening"):File();
   #else
    return File::getSpecialLocation(File::userHomeDirectory).getChildFile("Library/Application Support/QQ Daddy/Listening");
   #endif
}
bool sendBytes(StreamingSocket& peer,const void* source,int count) {
    const char* data=static_cast<const char*>(source);
    while(count>0) {
        if(peer.waitUntilReady(false,300)!=1)return false;
        const int n=peer.write(data,jmin(count,8192));
        if(n<=0)return false;
        count-=n;data+=n;
    }
    return true;
}
bool sendLine(StreamingSocket& peer,const String& text) {
    const auto line=text+"\n";
    return sendBytes(peer,line.toRawUTF8(),(int)line.getNumBytesAsUTF8());
}
}
struct TapState {
    String id=Uuid().toString(), name;
    std::atomic<double> rate{0};
    std::atomic<int> channels{0};
    std::atomic<bool> wanted{false},registered{false};
    SpinLock gate;
    Window* window=nullptr;
};

class TapService final : private Thread {
public:
    TapService():Thread("QQ Daddy audio requests"),secret(token()), greeting(token()) {
        auto dir=discoveryDirectory();
        if(dir==File()||secret.isEmpty()||greeting.isEmpty()||dir.createDirectory().failed())return;
       #if !JUCE_WINDOWS
        if(::chmod(dir.getFullPathName().toRawUTF8(),0700)!=0)return;
       #endif
        if(!listener.createListener(0,"127.0.0.1"))return;
        auto record=std::make_unique<DynamicObject>();
        record->setProperty("port",listener.getBoundPort());
        record->setProperty("token",secret);record->setProperty("greeting",greeting);
        record->setProperty("host",File::getSpecialLocation(File::hostApplicationPath).getFileNameWithoutExtension());
        file=dir.getChildFile(Uuid().toString()+".json");
        if(!file.replaceWithText(JSON::toString(var(record.release()),true)))return;
        startThread(Priority::low);
    }
    ~TapService() override {
        signalThreadShouldExit();
        listener.close();
        waitForThreadToExit(-1);
        if(file!=File())file.deleteFile();
    }
    void add(const std::shared_ptr<TapState>& s,const String& name) {
        std::lock_guard<std::mutex> guard(lock);
        s->name=name;s->registered.store(true);taps[s->id]=s;
    }
    void remove(const std::shared_ptr<TapState>& s){
        std::lock_guard<std::mutex> guard(lock);
        s->registered.store(false);taps.erase(s->id);
    }
    static std::shared_ptr<TapService> acquire(){
        static std::mutex mutex;
        static std::weak_ptr<TapService> weak;
        std::lock_guard<std::mutex> guard(mutex);
        auto existing=weak.lock();
        if(!existing){existing=std::make_shared<TapService>();weak=existing;}
        return existing;
    }
private:
    String list() {
        Array<var> rows;
        std::lock_guard<std::mutex> guard(lock);
        for(auto& pair:taps){
            const auto& s=*pair.second;
            auto o=std::make_unique<DynamicObject>();
            o->setProperty("id",s.id);o->setProperty("name",s.name);o->setProperty("rate",s.rate.load());
            o->setProperty("channels",s.channels.load());rows.add(var(o.release()));
        }
        return JSON::toString(var(rows),true);
    }
    void capture(StreamingSocket& peer,const String& id,int ms) {
        std::shared_ptr<TapState> s;
        { std::lock_guard<std::mutex> guard(lock);auto it=taps.find(id);if(it!=taps.end())s=it->second; }
        if(!s || ms<50 || ms>maximumMs){sendLine(peer,"ERR unknown tap or invalid duration");return;}
        const double rate=s->rate.load();const int channels=s->channels.load();
        if(!(rate>=8000 && rate<=384000) || channels<1 || channels>2){sendLine(peer,"ERR inactive format");return;}
        Window buf(roundToInt(rate*ms*.001),channels,rate);
        {
            SpinLock::ScopedLockType guard(s->gate);
            s->window=&buf;s->wanted.store(true,std::memory_order_release);
        }
        const auto end=Time::getMillisecondCounterHiRes()+ms+2000;
        while(!buf.complete.load(std::memory_order_acquire) && !buf.invalid.load() && s->registered.load()
              && !threadShouldExit() && Time::getMillisecondCounterHiRes()<end)Thread::sleep(4);
        {
            SpinLock::ScopedLockType guard(s->gate);
            s->wanted.store(false,std::memory_order_release);s->window=nullptr;
        }
        if(!buf.complete.load() || buf.invalid.load() || !s->registered.load() || threadShouldExit()){
            sendLine(peer,"ERR no continuous audio; check playback, bypass and channel activation");return;
        }
        if(sendLine(peer,"PCM "+String(rate,3)+" "+String(channels)+" "+String(buf.frames)))
            sendBytes(peer,buf.samples.data(),(int)(sizeof(float)*buf.samples.size()));
    }
    void serve(StreamingSocket& peer) {
        if(!sendLine(peer,greeting))return;
        MemoryOutputStream request;
        auto deadline=Time::getMillisecondCounterHiRes()+600;
        while(request.getDataSize()<512 && !threadShouldExit() && Time::getMillisecondCounterHiRes()<deadline){
            if(peer.waitUntilReady(true,30)!=1)continue;
            char ch=0;
            if(peer.read(&ch,1,false)!=1)return;
            if(ch=='\n'){
                auto fields=StringArray::fromTokens(request.toUTF8()," ",{});
                if(fields[0]!=secret)return;
                if(fields.size()==2 && fields[1]=="LIST")sendLine(peer,list());
                else if(fields.size()==4 && fields[1]=="LISTEN")capture(peer,fields[2],fields[3].getIntValue());
                return;
            }
            request.writeByte(ch);
        }
    }
    void run() override {
        while(!threadShouldExit()){
            if(listener.waitUntilReady(true,150)!=1)continue;
            std::unique_ptr<StreamingSocket> peer(listener.waitForNextConnection());
            if(peer && !threadShouldExit())serve(*peer);
        }
    }
    StreamingSocket listener;
    String secret, greeting;
    File file;
    std::mutex lock;
    std::map<String,std::shared_ptr<TapState>> taps;
};

LiveAudioTap::LiveAudioTap():state(std::make_shared<TapState>()){}
LiveAudioTap::~LiveAudioTap(){disable();}
bool LiveAudioTap::listening() const noexcept {return state->wanted.load(std::memory_order_relaxed);}
String LiveAudioTap::instanceId() const {return state->id;}
void LiveAudioTap::enable(const String& name){
    if(!service)service=TapService::acquire();
    service->add(state,name);
}
void LiveAudioTap::rename(const String& name){if(service)service->add(state,name);}
void LiveAudioTap::disable(){
    if(service){service->remove(state);service.reset();}
}
void LiveAudioTap::prepare(double rate,int channels){
    state->rate.store(rate);state->channels.store(channels);
    SpinLock::ScopedLockType guard(state->gate);
    if(state->window)state->window->invalid.store(true);
}
void LiveAudioTap::push(const AudioBuffer<float>& in,double rate) noexcept {
    if(!state->wanted.load(std::memory_order_acquire))return;
    SpinLock::ScopedTryLockType guard(state->gate);
    if(!guard.isLocked() || !state->window)return;
    auto& w=*state->window;
    if(w.complete.load(std::memory_order_relaxed))return;
    if(rate!=w.rate || in.getNumChannels()!=w.channels){w.invalid.store(true);return;}
    const int n=jmin(in.getNumSamples(),w.frames-w.written);
    auto* dst=w.samples.data()+(size_t)w.written*w.channels;
    const float* left=in.getReadPointer(0);
    if(w.channels==1)std::copy_n(left,n,dst);
    else {
        const float* right=in.getReadPointer(1);
        for(int i=0;i<n;++i){*dst++=left[i];*dst++=right[i];}
    }
    w.written+=n;
    if(w.written==w.frames)w.complete.store(true,std::memory_order_release);
}
}

