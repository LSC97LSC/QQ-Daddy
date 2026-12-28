#include "ScoreTransportLink.h"
#include <juce_cryptography/juce_cryptography.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>

#if JUCE_WINDOWS
 #ifndef NOMINMAX
  #define NOMINMAX
 #endif
 #include <windows.h>
#else
 #include <cerrno>
 #include <csignal>
 #include <fcntl.h>
 #include <sys/file.h>
 #include <sys/mman.h>
 #include <sys/stat.h>
 #include <time.h>
 #include <unistd.h>
#endif

namespace qqscore {
using namespace juce;

bool ClipTimes::valid() const noexcept {
    return std::isfinite(sourceStart) && std::isfinite(sourceDuration) && sourceDuration>0
        && std::isfinite(projectStart) && std::isfinite(projectDuration) && projectDuration>0;
}
std::optional<double> ClipTimes::projectForSeek(double source) const noexcept {
    if (!valid() || !std::isfinite(source)) return {};
    const auto fraction=std::clamp((source-sourceStart)/sourceDuration,0.,1.);
    return projectStart+fraction*projectDuration;
}
std::optional<double> ClipTimes::sourceAt(double project) const noexcept {
    if (!valid() || !std::isfinite(project)) return {};
    if (project < projectStart-1e-8 || project > projectStart+projectDuration+1e-8) return -1.;
    return sourceStart+std::clamp((project-projectStart)/projectDuration,0.,1.)*sourceDuration;
}

namespace {
using Tag=std::array<uint8,32>;
using Owner=std::array<uint8,16>;
constexpr uint64 lease=2400, commandLife=900;
constexpr uint32 seekFlag=1, playFlag=2;

uint64 nowMs() {
#if JUCE_WINDOWS
    return static_cast<uint64>(GetTickCount64());
#else
    timespec ts{};clock_gettime(CLOCK_MONOTONIC,&ts);
    return static_cast<uint64>(ts.tv_sec)*1000+static_cast<uint64>(ts.tv_nsec/1000000);
#endif
}
uint32 processId() {
#if JUCE_WINDOWS
    return static_cast<uint32>(GetCurrentProcessId());
#else
    return static_cast<uint32>(getpid());
#endif
}
bool processAlive(uint32 pid) {
#if JUCE_WINDOWS
    HANDLE p=OpenProcess(SYNCHRONIZE,FALSE,static_cast<DWORD>(pid));
    if (!p) return GetLastError()==ERROR_ACCESS_DENIED;
    const bool alive=WaitForSingleObject(p,0)==WAIT_TIMEOUT;
    CloseHandle(p);
    return alive;
#else
    return kill(static_cast<pid_t>(pid),0)==0 || errno==EPERM;
#endif
}
bool recent(uint64 then, uint64 now, uint64 limit) {
    return now>=then && now-then<=limit;
}
Tag fileTag(const File& file) {
    Tag result{};
    if (file==File()) return result;
    auto path=file.getFullPathName();
   #if JUCE_WINDOWS
    path=path.toLowerCase();
   #endif
    const auto bytes=SHA256(path.toRawUTF8(),path.getNumBytesAsUTF8()).getRawData();
    std::memcpy(result.data(),bytes.getData(),result.size());
    return result;
}
Owner makeOwner() {
    Owner out{};
    Uuid id;
    std::memcpy(out.data(),id.getRawData(),out.size());
    return out;
}

// Each publisher owns exactly one row per live document/score. Only UI/model
// threads touch the page; no IPC, allocation or waits occur on the audio thread.
struct Row {
    Owner owner;
    Tag path;
    uint64 heartbeat,binding,lastCommand,commandBinding;
    uint32 pid,playing,hasPosition,commands,requestedPlay,reference;
    double sourceSeconds,seek,sourceStart,sourceEnd;
    Owner monitorOwner;
    uint64 monitorHeartbeat,monitorBinding,monitorRevision;
    float originalGain,pianoGain;
    char monitorError[256];
};
struct Page {
    uint64 capacityExceeded;
    Row rows[32];
};
static_assert(std::is_trivially_copyable_v<Page>);

class Channel {
public:
    explicit Channel(const String& id) {
        if(id.isEmpty())return;
        const auto identity=id.toLowerCase();
        const auto key=SHA256(identity.toRawUTF8(),identity.getNumBytesAsUTF8()).toHexString();
       #if JUCE_WINDOWS
        const auto name=String("Local\\QingAudio.ScoreTransport.v3.")+key;
        mutex=CreateMutexW(nullptr,FALSE,(name+".mutex").toWideCharPointer());
        mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Page),name.toWideCharPointer());
        if(mutex&&mapping)page=static_cast<Page*>(MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Page)));
       #else
        auto dir=File::getSpecialLocation(File::tempDirectory).getChildFile("QingAudio-ScoreTransport");
        if(dir.createDirectory().failed())return;
        auto file=dir.getChildFile("v3-"+key);
        fd=::open(file.getFullPathName().toRawUTF8(),O_RDWR|O_CREAT|O_CLOEXEC|O_NOFOLLOW,0600);
        if(fd<0||flock(fd,LOCK_EX)!=0)return;
        struct stat st{};
        if(fstat(fd,&st)==0 && (st.st_size==(off_t)sizeof(Page) || (st.st_size==0&&ftruncate(fd,sizeof(Page))==0))){
            auto* mapped=mmap(nullptr,sizeof(Page),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
            if(mapped!=MAP_FAILED)page=static_cast<Page*>(mapped);
        }
        flock(fd,LOCK_UN);
       #endif
    }
    ~Channel() {
       #if JUCE_WINDOWS
        if(page)UnmapViewOfFile(page);
        if(mapping)CloseHandle(mapping);
        if(mutex)CloseHandle(mutex);
       #else
        if(page)munmap(page,sizeof(Page));
        if(fd>=0)::close(fd);
       #endif
    }
    template<class Fn> bool access(Fn fn,bool waitForRelease=false) {
        if (!page) return false;
       #if JUCE_WINDOWS
        auto result=WaitForSingleObject(mutex,waitForRelease?INFINITE:5);
        if(result!=WAIT_OBJECT_0 && result!=WAIT_ABANDONED)return false;
        fn(*page); ReleaseMutex(mutex);
       #else
        if(flock(fd,waitForRelease?LOCK_EX:(LOCK_EX|LOCK_NB))!=0)return false;
        fn(*page);flock(fd,LOCK_UN);
       #endif
        return true;
    }
    bool available() const noexcept { return page!=nullptr; }
private:
    Page* page=nullptr;
   #if JUCE_WINDOWS
    HANDLE mapping{},mutex{};
   #else
    int fd=-1;
   #endif
    JUCE_DECLARE_NON_COPYABLE(Channel)
};

bool occupied(Row& r, uint64 now) {
    if(!r.pid)return false;
    if(recent(r.heartbeat,now,lease)||processAlive(r.pid))return true;
    r={};
    return false;
}
struct Match { LinkState state; Row* row; };
Match match(Page& page, const Tag& file, uint64 now) {
    if(page.capacityExceeded&&recent(page.capacityExceeded,now,lease))return {LinkState::ambiguous,nullptr};
    Row* candidate=nullptr;
    unsigned count=0;
    Row* embedded=nullptr;
    unsigned embeddedCount=0,otherCount=0;
    for(auto& row:page.rows){
        if(!occupied(row,now))continue;
        if(file!=Tag{}&&file==row.path){candidate=&row;++count;}
        else if(row.path==Tag{}){embedded=&row;++embeddedCount;}
        else ++otherCount;
    }
    // An embedded-only score may have been moved, but never guess between two
    // live documents or override an explicitly different sidecar path.
    if(count&&embeddedCount)return {LinkState::ambiguous,nullptr};
    if(!count&&embeddedCount&&!otherCount){candidate=embedded;count=embeddedCount;}
    if(!count) return {(embeddedCount?LinkState::ambiguous:LinkState::disconnected),nullptr};
    if(count!=1||!candidate->binding||!recent(candidate->heartbeat,now,lease))return {LinkState::ambiguous,nullptr};
    return {LinkState::connected,candidate};
}
}

class ScoreTransportClient::Impl {
public:
    Impl(const String& id,const File& f):score(id),path(fileTag(f)),channel(id){}
    ~Impl(){release();}
    String score;
    Tag path;
    Channel channel;
    Owner owner=makeOwner();
    LinkedPosition previous{};
    void releaseOthers(Page& page,const Row* keep) {
        for(auto& r:page.rows)if(r.monitorOwner==owner&&(&r!=keep||r.monitorBinding!=r.binding)){
            r.monitorOwner={};r.monitorError[0]=0;
        }
    }
    void release() { channel.access([&](Page& page){releaseOthers(page,nullptr);},true); }
    LinkState send(uint32 action,double value) {
        if(!channel.available())return LinkState::disconnected;
        LinkState state=LinkState::ambiguous;
        channel.access([&](Page& page){
            const auto now=nowMs();
            auto target=match(page,path,now);state=target.state;
            if(auto* r=target.row){
                if(!recent(r->lastCommand,now,commandLife)||r->commandBinding!=r->binding)r->commands=0;
                if(action==seekFlag)r->seek=std::clamp(value,r->sourceStart,r->sourceEnd);
                else r->requestedPlay=value!=0.;
                r->commandBinding=r->binding;r->lastCommand=now;r->commands|=action;
            }
        });
        return state;
    }
};
ScoreTransportClient::ScoreTransportClient()=default;
ScoreTransportClient::~ScoreTransportClient()=default;
void ScoreTransportClient::setScore(const String& id,const File& file) {
    if(id.isEmpty()){impl.reset();return;}
    if(!impl || impl->score!=id || impl->path!=fileTag(file))impl=std::make_unique<Impl>(id,file);
}
LinkedPosition ScoreTransportClient::read() {
    if(!impl || !impl->channel.available())return {};
    impl->channel.access([&](Page& page){
        auto now=nowMs();auto target=match(page,impl->path,now);
        impl->releaseOthers(page,target.row);
        LinkedPosition position;position.state=target.state;
        if(auto* r=target.row){
            if(r->hasPosition)position.sourceSeconds=r->sourceSeconds;
            position.playing=r->playing!=0;
            if(r->monitorOwner==impl->owner&&r->monitorBinding==r->binding){
                r->monitorHeartbeat=now;
                position.monitorError=String::fromUTF8(r->monitorError);
            }
            if(r->commandBinding==r->binding&&recent(r->lastCommand,now,commandLife)){
                if(r->commands&seekFlag)position.sourceSeconds=r->seek;
                if(r->commands&playFlag)position.playing=r->requestedPlay!=0;
            }
        }
        impl->previous=position;
    });
    return impl->previous;
}
LinkState ScoreTransportClient::seek(double source) {
    return impl && std::isfinite(source)?impl->send(seekFlag,source):LinkState::disconnected;
}
LinkState ScoreTransportClient::setPlaying(bool play) {
    return impl?impl->send(playFlag,play?1.:0.):LinkState::disconnected;
}
LinkState ScoreTransportClient::setMonitor(float original,float piano,bool reference){
    if(!impl||!impl->channel.available())return LinkState::disconnected;
    if(!std::isfinite(original)||!std::isfinite(piano)||original<0||piano<0)return LinkState::ambiguous;
    LinkState state=LinkState::ambiguous;
    impl->channel.access([&](Page& page){
        const auto now=nowMs();auto target=match(page,impl->path,now);state=target.state;
        impl->releaseOthers(page,target.row);
        if(auto* r=target.row){
            if(r->monitorOwner!=Owner{}&&r->monitorOwner!=impl->owner&&r->monitorBinding==r->binding
                  && recent(r->monitorHeartbeat,now,lease)){state=LinkState::ambiguous;return;}
            if(r->monitorOwner!=impl->owner || r->monitorBinding!=r->binding || r->originalGain!=original || r->pianoGain!=piano || reference!=(r->reference!=0)){
                ++r->monitorRevision;
                r->monitorOwner=impl->owner;r->monitorBinding=r->binding;
                r->originalGain=original;r->pianoGain=piano;r->reference=reference?1u:0u;r->monitorError[0]=0;
            }
            r->monitorHeartbeat=now;
        }
    });
    return state;
}
void ScoreTransportClient::releaseMonitor(){if(impl)impl->release();}

class ScoreTransportHost::Impl {
public:
    Impl(const String& id,const File& file):channel(id),path(fileTag(file)),owner(makeOwner()){}
    Channel channel;
    Tag path;
    Owner owner;
    uint64 appliedRevision=0;
};
ScoreTransportHost::ScoreTransportHost(const String& id,const File& file):impl(std::make_unique<Impl>(id,file)){}
ScoreTransportHost::~ScoreTransportHost() {
    impl->channel.access([&](Page& page){for(auto& r:page.rows)if(r.owner==impl->owner){r={};break;}},true);
}
TransportRequest ScoreTransportHost::exchange(uint64 binding,const ClipTimes& clip,std::optional<double> source,bool playing){
    TransportRequest request;
    if(!clip.valid())binding=0;
    impl->channel.access([&](Page& page){
        const auto now=nowMs();
        Row* target=nullptr;
        for(auto& row:page.rows){
            if(row.owner==impl->owner){target=&row;break;}
            if(!target&&!occupied(row,now))target=&row;
        }
        if(!target){page.capacityExceeded=now;return;}
        auto& r=*target;
        if(r.owner!=impl->owner){r={};r.owner=impl->owner;r.path=impl->path;r.pid=processId();}
        if(binding&&r.binding==binding&&r.commandBinding==binding&&recent(r.lastCommand,now,commandLife)){
            if(r.commands&seekFlag)request.seek=r.seek;
            if(r.commands&playFlag)request.play=r.requestedPlay!=0;
        }
        r.heartbeat=now;r.binding=binding;r.commands=0;
        const bool monitorActive=binding&&r.monitorOwner!=Owner{}&&r.monitorBinding==binding&&recent(r.monitorHeartbeat,now,lease);
        if(!monitorActive){
            r.monitorOwner={};r.monitorError[0]=0;
            request.releaseMonitor=impl->appliedRevision!=0;impl->appliedRevision=0;
        }else if(impl->appliedRevision!=r.monitorRevision){
            request.monitor=TransportRequest::Monitor{r.originalGain,r.pianoGain,r.monitorRevision,r.reference!=0};
            impl->appliedRevision=r.monitorRevision;
        }
        r.sourceStart=clip.sourceStart;r.sourceEnd=clip.sourceStart+clip.sourceDuration;
        if(request.seek)source=request.seek;
        r.hasPosition=source.has_value();r.sourceSeconds=source.value_or(-1.);
        r.playing=request.play.value_or(playing);
    });
    return request;
}
void ScoreTransportHost::monitorResult(uint64 revision,const Result& result){
    impl->channel.access([&](Page& page){
        for(auto& r:page.rows)if(r.owner==impl->owner&&r.monitorRevision==revision&&r.monitorOwner!=Owner{}){
            result.getErrorMessage().copyToUTF8(r.monitorError,sizeof(r.monitorError));break;
        }
    });
}
}
