#pragma once
#include "ArchiveNotes.h"
#include "SessionFiles.h"
#include "PitchCapture.h"
#include <map>
#include <optional>
#ifdef PRISM_WORKER_RENDER_PROBE
#include "../../live_probe/OffscreenView.h"
#endif

struct LiveDocument {
    Host::DocumentController& dc;
    ARAAudioSourceRef source;
    ARAAudioModificationRef modification;
    ARAPlaybackRegionRef region;
    Host::EditorView& editor;
    const ARAViewSelection& selection;
    V::IAudioProcessor& processor;
    unsigned rate;
    int64& playhead;
    const fs::path& initialOutput;
    ModelUpdates& updates;
    const ARADocumentControllerInstance* instance;
    V::IComponent* component;
    V::IEditController* controller;
    IPlugView* view;
    HWND window;
    const Wave& audio;
    Clock::time_point nextBlock=Clock::now();
    fs::path transportFile;
    std::optional<fs::file_time_type> lastTransportWrite;
    Clock::time_point nextTransportRead{}, lastTransport{};
    bool transportReceived{},playing{};
    double projectSeconds{},tempoBpm{};
    int numerator{},denominator{};

    void pollTransport() {
        const auto now=Clock::now();
        if(playing && now-lastTransport>std::chrono::milliseconds(1000)) playing=false;
        if(now<nextTransportRead || transportFile.empty()) return;
        nextTransportRead=now+std::chrono::milliseconds(35);
        std::error_code ec;
        const auto stamp=fs::last_write_time(transportFile,ec);
        if(ec || (lastTransportWrite && *lastTransportWrite==stamp)) return;
        try {
            std::istringstream row(bridge::textFile(transportFile,256));
            double seconds{},bpm{};int active{},num{},den{};std::string extra;
            if(!(row>>seconds>>active>>bpm>>num>>den) || (row>>extra) || !std::isfinite(seconds) || !std::isfinite(bpm)
                    || std::abs(seconds)>=double(INT64_MAX)/rate || (active!=0 && active!=1)) return;
            lastTransportWrite=stamp; lastTransport=now; transportReceived=true;
            projectSeconds=seconds; playing=active==1; tempoBpm=bpm>0?bpm:0;
            numerator=num>0 && den>0?num:0; denominator=num>0 && den>0?den:0;
        } catch (const std::exception&) {} // Producer publishes independently; use the last complete observation.
    }
    std::string transportJSON() const {
        std::ostringstream s;s<<std::boolalpha<<std::setprecision(17)<<"{\"received\":"<<transportReceived
            <<",\"project_seconds\":"<<projectSeconds<<",\"playing\":"<<playing<<",\"tempo_bpm\":";
        if(tempoBpm>0) s<<tempoBpm; else s<<"null";
        s<<",\"numerator\":"<<numerator<<",\"denominator\":"<<denominator<<",\"sample_rate_hz\":"<<rate
         <<",\"project_samples\":"<<std::llround(projectSeconds*rate)<<",\"ara_context_bpm\":120,\"ara_context_meter\":[4,4]}";
        return s.str();
    }

    void poll() {
        MSG msg{};
        while (PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) { TranslateMessage(&msg); DispatchMessageW(&msg); }
        dc.notifyModelUpdates();
        pollTransport();
        if(Clock::now()>=nextBlock) {
            playhead=static_cast<int64>(std::llround(projectSeconds*rate));
            processBlock(processor,double(rate),playhead,playing,tempoBpm,numerator,denominator,false);
            nextBlock=Clock::now()+std::chrono::microseconds(512000000ull/rate);
        }
    }
    bridge::Bytes capture() {
        dc.notifyModelUpdates();
        return captureArchive(dc);
    }
    void output(const fs::path& dir,const bridge::Bytes& bytes) {
        modelResults(dc,source,modification,region,dir);
        writeFile(dir/"document.ara",bytes.data(),bytes.size());
        fs::copy_file(initialOutput/"host.json",dir/"host.json");
        MemoryStream state;
        if(component->getState(&state)==kResultOk) writeFile(dir/"component.state",state.getData(),state.getSize());
#ifdef PRISM_WORKER_RENDER_PROBE
        observeOwnView(window,dir);
#endif
    }
    void restore(bridge::Bytes& candidate) {
        require(dc.supportsPartialPersistency(),"Missing ARA 2 document restore interface.");
        dc.beginEditing();
        const bool accepted=dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&candidate),nullptr);
        dc.endEditing();
        require(accepted,"Prism declined the ARA restore.");
        dc.notifyModelUpdates();
    }
    bool officialMatches(const bridge::Notes& expected) {
        if(!dc.isPlaybackRegionContentAvailable(region,kARAContentTypeNotes)) return false;
        const auto reader=dc.createPlaybackRegionContentReader(region,kARAContentTypeNotes,nullptr);
        if(!reader) return false;
        const auto cleanup=onExit([&]{dc.destroyContentReader(reader);});
        std::vector<bridge::Event> wanted;
        for(const auto& e:expected.current)
            if(e.end>expected.sourceStart && e.start<expected.sourceEnd) wanted.push_back(e);
        const auto count=dc.getContentReaderEventCount(reader);
        if(count<0 || size_t(count)!=wanted.size()) return false;
        std::vector<bridge::Event> observed;
        for(int i=0;i<count;++i) {
            const auto* v=static_cast<const ARAContentNote*>(dc.getContentReaderDataForEvent(reader,i));
            if(!v) return false;
            observed.push_back({float(v->startPosition),float(v->startPosition+v->noteDuration),
                                unsigned(v->pitchNumber),v->volume,0});
        }
        const auto earlier=[](const bridge::Event& a,const bridge::Event& b){
            return std::make_tuple(a.start,a.pitch,a.end,std::isnan(a.volume)?-1.f:a.volume)
                 < std::make_tuple(b.start,b.pitch,b.end,std::isnan(b.volume)?-1.f:b.volume);
        };
        std::sort(wanted.begin(),wanted.end(),earlier); std::sort(observed.begin(),observed.end(),earlier);
        for(size_t i=0;i<wanted.size();++i) {
            const auto& w=wanted[i]; const auto& obs=observed[i];
            const double tol=std::max(0.00005,double(std::abs(w.end))*2*std::numeric_limits<float>::epsilon());
            if(obs.pitch!=w.pitch || std::abs(obs.start-w.start)>tol || std::abs(obs.end-w.end)>tol ||
               std::isnan(obs.volume)!=std::isnan(w.volume) || std::abs(obs.volume-w.volume)>0.00002) return false;
        }
        return true;
    }
    std::string currentNotesTSV() {
        require(dc.isPlaybackRegionContentAvailable(region,kARAContentTypeNotes),"Official note reader unavailable.");
        const auto r=dc.createPlaybackRegionContentReader(region,kARAContentTypeNotes,nullptr);
        require(r,"Official note reader creation failed.");
        const auto cleanup=onExit([&]{dc.destroyContentReader(r);});
        std::ostringstream t;
        t<<"scope\tfrequency_hz\tpitch_number\tvolume\tstart_s\tattack_duration_s\tnote_duration_s\tsignal_duration_s\n"<<std::setprecision(15);
        const int n=dc.getContentReaderEventCount(r); require(n>=0,"Invalid official note count.");
        for(int i=0;i<n;++i) {
            const auto* e=static_cast<const ARAContentNote*>(dc.getContentReaderDataForEvent(r,i));
            require(e,"Missing public ARA note.");
            if(std::isnan(e->volume))continue; // The exact 17-byte unplayable record is retained in the QQ result.
            t<<"playback_region\t"<<e->frequency<<'\t'<<e->pitchNumber<<'\t'<<e->volume<<'\t'<<e->startPosition<<'\t'
             <<e->attackDuration<<'\t'<<e->noteDuration<<'\t'<<e->signalDuration<<'\n';
        }
        return t.str();
    }
    std::string identity() const {
        std::ostringstream s;
        s<<"{\"process_id\":"<<GetCurrentProcessId()<<",\"document\":"<<jsonString(address(instance))
         <<",\"document_controller\":"<<jsonString(address(dc.getRef()))<<",\"playback_region\":"<<jsonString(address(region))
         <<",\"vst_component\":"<<jsonString(address(component))<<",\"edit_controller\":"<<jsonString(address(controller))
         <<",\"plug_view\":"<<jsonString(address(view))<<"}"; return s.str();
    }
private:
    static std::string address(const void* p){std::ostringstream s;s<<p;return s.str();}
};

class WorkerSession {
    fs::path dir,resumeFrom;
    bool hidden{},closeRequested{};
    bridge::Handle lock,parent,sourceLock;
    HWND window{};
    std::string sourceSHA,lastCheckpoint,resumeStatus="not_requested",resumeDetail;
    std::map<std::string,std::string> snapshots;
    std::set<std::string> handled;
    bool protectInputCheckpoint=false;
    bool rollbackUnverified=false;
public:
    WorkerSession(fs::path session,fs::path resume,bool hide,DWORD parentPid,const Options& o)
    :dir(bridge::extendedPath(fs::canonical(session))),resumeFrom(bridge::extendedPath(resume)),hidden(hide) {
        require(fs::is_directory(dir),"Bridge session directory does not exist.");
        std::wstring canonical=dir.wstring();
        CharLowerBuffW(canonical.data(),static_cast<DWORD>(canonical.size()));
        const auto key=bridge::sha(canonical.data(),canonical.size()*sizeof(wchar_t));
        const auto mutexName=L"Local\\PrismBridgeWorker_v1_"+std::wstring(key.begin(),key.end());
        lock.h=CreateMutexW(nullptr,FALSE,mutexName.c_str());
        require(bool(lock) && GetLastError()!=ERROR_ALREADY_EXISTS,"A worker already owns this session.");
        require(!fs::exists(dir/"ready.json"),"Use a fresh worker session directory.");
        fs::create_directories(dir/"inbox"); fs::create_directories(dir/"out");
        if(parentPid) {
            parent.h=OpenProcess(SYNCHRONIZE,FALSE,parentPid);
            require(bool(parent),"Unable to monitor the parent process.");
        }
        sourceLock.h=CreateFileW(o.wave.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_FLAG_SEQUENTIAL_SCAN,nullptr);
        require(bool(sourceLock),"Unable to stabilize the WAV for analysis.");
        sourceSHA=bridge::fileDigest(sourceLock.h);
    }
    bool alive() const {
        return !closeRequested && (!parent || WaitForSingleObject(parent.h,0)==WAIT_TIMEOUT);
    }
    HWND createParent() {
        WNDCLASSW wc{}; wc.lpfnWndProc=&windowProc; wc.hInstance=GetModuleHandleW(nullptr);
        wc.lpszClassName=L"PrismBridgeOriginalEditor1"; wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
        require(RegisterClassW(&wc) || GetLastError()==ERROR_CLASS_ALREADY_EXISTS,"Could not register the worker window.");
        const DWORD style=(hidden?WS_POPUP:(WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX))|WS_CLIPCHILDREN;
        window=CreateWindowExW(hidden?WS_EX_NOACTIVATE:0,wc.lpszClassName,L"Prism \x2014 Prism Bridge 1.0.1",
                               style,CW_USEDEFAULT,CW_USEDEFAULT,1024,720,nullptr,nullptr,wc.hInstance,this);
        return window;
    }
    void viewAttached() {if(!hidden){ShowWindow(window,SW_SHOWNORMAL);UpdateWindow(window);}}
    void failed(const std::string& reason) {
        if(!fs::exists(dir/"ready.json")) bridge::atomicText(dir/"ready.json",
            "{\"ok\":false,\"status\":\"failed\",\"version\":\"1.0.1\",\"pid\":"+std::to_string(GetCurrentProcessId())+
            ",\"error\":"+jsonString(reason)+"}\n");
        bridge::atomicText(dir/"closed.json","{\"ok\":false,\"status\":\"failed\",\"error\":"+jsonString(reason)+"}\n");
    }
    void serve(LiveDocument& doc,const Options& o) {
        sourceLock.reset();
        doc.transportFile=dir/"transport.txt"; doc.projectSeconds=o.playbackStart; doc.poll();
        auto state=doc.capture();
        const bridge::Notes fresh(state);
        require(doc.officialMatches(fresh),"Fresh archive does not match official playback-region notes.");
        const auto package = dir/"project-review.packet";
        if (fs::is_regular_file(package)) {
            auto blob=bridge::readFile(package,120u*1024u*1024u+76u);
            require(blob.size()>=76 && !std::memcmp(blob.data(),"QQRVA001",8),"Invalid embedded review.");
            const auto hex=[](const uint8_t* pos){
                std::ostringstream out; out<<std::hex<<std::setfill('0');
                for (int i=0;i<32;++i) out<<std::setw(2)<<static_cast<unsigned>(pos[i]);
                return out.str();
            };
            uint32_t size=0; std::memcpy(&size,blob.data()+72,sizeof size);
            require(size==blob.size()-76 && bridge::sha(blob.data()+76,size)==hex(blob.data()+40),"Embedded state checksum mismatch.");
            require(bridge::sha(doc.audio.samples.data(),doc.audio.samples.size()*sizeof(float))==hex(blob.data()+8),
                    "The decoded source audio does not match this embedded review.");
            bridge::Bytes stored(blob.begin()+76,blob.end());
            const bridge::Notes previous(stored);
            auto rebuilt=bridge::portableEdit(state,fresh,stored,previous);
            state=installAndVerify(doc,rebuilt,state);
            const bridge::Notes confirmed(state);
            require(std::equal(state.begin()+confirmed.matrix,state.begin()+confirmed.start,
                               stored.begin()+previous.matrix,stored.begin()+previous.start),
                    "Prism did not preserve the embedded PITCH matrix.");
            resumeStatus="embedded_verified";
        } else if(!resumeFrom.empty()) {
            try {
                const auto old=bridge::readFile(resumeFrom);
                const auto oldSHA=bridge::digest(old);
                auto proof=resumeFrom; proof.replace_extension(".json");
                const auto expected=checkpointMeta(oldSHA,fresh,o);
                const auto journal=resumeFrom.parent_path()/"checkpoints"/(oldSHA+".json");
                const auto matches=[&](const fs::path& f){return fs::is_regular_file(f) && bridge::textFile(f)==expected;};
                require(matches(proof)||matches(journal),"Checkpoint SHA or source/region binding mismatch.");
                const bridge::Notes previous(old);
                auto rebuilt=bridge::copyNotes(state,fresh,old,previous);
                state=installAndVerify(doc,rebuilt,state); resumeStatus="verified";
            } catch(const std::exception& e) {
                if(rollbackUnverified) throw;
                resumeStatus="rejected"; resumeDetail=e.what();
                protectInputCheckpoint=fs::absolute(resumeFrom).lexically_normal()==(dir/"checkpoint.ara").lexically_normal();
                state=doc.capture();
                require(doc.officialMatches(bridge::Notes(state)),"Could not verify fresh state after declining resume.");
            }
        }
        checkpoint(doc,state,o);
        auto ready="{\"schema\":\"prism.bridge.worker.v1\",\"ok\":true,\"status\":\"ready\",\"version\":\"1.0.1\",\"plugin_version\":\"1.0.1\",\"pid\":"+
            std::to_string(GetCurrentProcessId())+",\"source_sha256\":"+jsonString(sourceSHA)+",\"source_start_s\":"+decimal(o.sourceStart)+
            ",\"playback_start_s\":"+decimal(o.playbackStart)+",\"region_duration_s\":"+decimal(o.duration)+
            ",\"initial_output\":"+jsonString(o.out.u8string())+",\"hidden\":"+(hidden?"true":"false")+",\"resume_status\":"+jsonString(resumeStatus)+
            ",\"resume_detail\":"+jsonString(resumeDetail)+",\"transport\":"+doc.transportJSON()+",\"identity\":"+doc.identity()+"}\n";
        bridge::atomicText(dir/"ready.json",ready);
        int savedEvents=doc.updates.contentEvents;
        auto nextScan=Clock::now(),nextSave=Clock::now()+std::chrono::seconds(1);
        while(alive()) {
            doc.poll();
            const auto now=Clock::now();
            if(now>=nextScan) { serviceRequests(doc,o); nextScan=now+std::chrono::milliseconds(70); }
            if(now>=nextSave && doc.updates.contentEvents!=savedEvents) {
                try {
                    const auto nowState=doc.capture();
                    if(doc.officialMatches(bridge::Notes(nowState))) {
                        checkpoint(doc,nowState,o); savedEvents=doc.updates.contentEvents;
                    }
                } catch(const std::exception& err) {std::cerr<<"checkpoint deferred: "<<err.what()<<'\n';}
                nextSave=now+std::chrono::seconds(1);
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
        require(!rollbackUnverified,"Unverified rollback. The last confirmed checkpoint has been retained.");
        auto current=doc.capture();
        require(doc.officialMatches(bridge::Notes(current)),"Last active state could not be verified for checkpoint.");
        checkpoint(doc,current,o);
        bridge::atomicText(dir/"closed.json","{\"ok\":true,\"status\":\"closed\",\"checkpoint_sha256\":"+jsonString(lastCheckpoint)+"}\n");
    }
private:
    static std::string decimal(double v){std::ostringstream s;s<<std::setprecision(17)<<v;return s.str();}
    static LRESULT CALLBACK windowProc(HWND h,UINT msg,WPARAM w,LPARAM l) {
        auto* self=reinterpret_cast<WorkerSession*>(GetWindowLongPtrW(h,GWLP_USERDATA));
        if(msg==WM_NCCREATE) {
            self=static_cast<WorkerSession*>(reinterpret_cast<CREATESTRUCTW*>(l)->lpCreateParams);
            SetWindowLongPtrW(h,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(self));
        }
        if(msg==WM_CLOSE && self) {self->closeRequested=true;return 0;}
        return DefWindowProcW(h,msg,w,l);
    }
    std::string checkpointMeta(const std::string& hash,const bridge::Notes& data,const Options& o) const {
        return "{\"schema\":\"prism.bridge.checkpoint.v1\",\"archive_sha256\":"+jsonString(hash)+
            ",\"source_sha256\":"+jsonString(sourceSHA)+",\"source_start_s\":"+decimal(o.sourceStart)+
            ",\"playback_start_s\":"+decimal(o.playbackStart)+",\"region_duration_s\":"+decimal(o.duration)+
            ",\"source_id\":"+jsonString(data.source)+",\"modification_id\":"+jsonString(data.mod)+
            ",\"region_key\":"+jsonString(data.region)+",\"sequence_name\":"+jsonString(data.sequence)+"}\n";
    }
    std::string lastPitchSignature;
    void checkpoint(LiveDocument& doc,const bridge::Bytes& data,const Options& o) {
        const auto hash=bridge::digest(data);
        if(hash==lastCheckpoint) return;
        const bridge::Notes model(data); const auto text=checkpointMeta(hash,model,o);
        require(doc.officialMatches(model),"Checkpoint did not match the current official note reader.");
        const auto officialTSV=doc.currentNotesTSV();
        const auto stem=protectInputCheckpoint?"fresh-checkpoint":"checkpoint";
        fs::create_directories(dir/"checkpoints");
        bridge::atomicText(dir/"checkpoints"/(hash+".json"),text);
        bridge::atomicFile(dir/(std::string(stem)+".ara"),data.data(),data.size());
        bridge::atomicText(dir/(std::string(stem)+".json"),text);
        lastPitchSignature=bridge::writePitchResult(dir,data,model,lastPitchSignature);
        bridge::atomicText(dir/"current-notes.tsv",officialTSV);
        lastCheckpoint=hash;
    }
    bridge::Bytes verifyRestored(LiveDocument& doc,const bridge::Bytes& expected,const bridge::Notes& want) {
        const auto start=Clock::now();
        bool reselected=false;
        do {
            doc.poll();
            if(doc.officialMatches(want)) {
                auto saved=doc.capture();
                const bridge::Notes actual(saved);
                if(bridge::sameNotes(expected,want,saved,actual)) return saved;
            }
            if(!reselected && Clock::now()-start>std::chrono::milliseconds(150)) {
                doc.editor.notifySelection(&doc.selection); reselected=true;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(14));
        } while(alive() && Clock::now()-start<std::chrono::seconds(2));
        throw std::runtime_error("Official region reader and resaved archive did not confirm the restored notes.");
    }
    bridge::Bytes installAndVerify(LiveDocument& doc,bridge::Bytes& candidate,bridge::Bytes baseline) {
        const bridge::Notes wanted(candidate);
        if(candidate==baseline && doc.officialMatches(wanted)) return baseline;
        try { doc.restore(candidate); return verifyRestored(doc,candidate,wanted); }
        catch(const std::exception& failure) {
            const std::string why=failure.what();
            try { doc.restore(baseline); (void)verifyRestored(doc,baseline,bridge::Notes(baseline)); }
            catch(...) {rollbackUnverified=true;closeRequested=true;throw std::runtime_error(why+" Original live state could not be verified after rollback.");}
            throw std::runtime_error(why+" Original live state verified after rollback.");
        }
    }
    void serviceRequests(LiveDocument& doc,const Options& o) {
        std::vector<fs::path> paths;
        for(const auto& f:fs::directory_iterator(dir/"inbox"))
            if(f.is_regular_file() && f.path().extension()==".req") paths.push_back(f.path());
        std::sort(paths.begin(),paths.end());
        for(const auto& path:paths) {
            const std::string id=path.stem().u8string();
            if(!bridge::validId(id) || !handled.insert(id).second) continue;
            const auto out=dir/"out"/id;
            if(!fs::create_directory(out)) continue;
            try {
                std::istringstream fields(bridge::textFile(path,256)); std::string op,base,extra;
                fields>>op>>base>>extra;
                require(extra.empty(),"Additional request fields are unsupported.");
                if(op=="CLOSE") {
                    require(base.empty(),"CLOSE takes no arguments.");
                    auto now=doc.capture(); require(doc.officialMatches(bridge::Notes(now)),"Could not verify close checkpoint.");
                    checkpoint(doc,now,o); closeRequested=true;
                    bridge::atomicText(out/"result.json","{\"ok\":true,\"status\":\"closing\",\"checkpoint_sha256\":"+jsonString(lastCheckpoint)+"}\n");
                    break;
                }
                auto now=doc.capture(); const auto hash=bridge::digest(now);
                if(op=="SNAPSHOT") {
                    require(base.empty(),"SNAPSHOT takes no arguments.");
                } else if(op=="APPLY") {
                    require(bridge::validId(base),"APPLY requires an issued snapshot ID.");
                    auto it=snapshots.find(base);
                    require(it!=snapshots.end(),"Unknown live snapshot.");
                    require(it->second==hash,"Stale snapshot: current live document changed.");
                    auto edited=bridge::readFile(dir/"inbox"/(id+".ara"),now.size()+17*500000);
                    const bridge::Notes fresh(now),target(edited);
                    require(bridge::copyNotes(now,fresh,edited,target)==edited,"Candidate contains changes outside current notes and NotesEdited.");
                    require(target.flagText=="1" || target.flagText=="1.0" || edited==now,"Edited candidate must carry NotesEdited=1.");
                    now=installAndVerify(doc,edited,now);
                } else throw std::runtime_error("Unknown worker command.");
                const bridge::Notes actual(now);
                require(doc.officialMatches(actual),"Public note reader does not match the resaved archive.");
                const auto actualHash=bridge::digest(now);
                doc.output(out,now);
                checkpoint(doc,now,o);
                snapshots[id]=actualHash;
                bridge::atomicText(out/"result.json","{\"ok\":true,\"status\":"+jsonString(op=="APPLY"?"applied":"snapshot")+
                    ",\"archive_sha256\":"+jsonString(actualHash)+",\"before_sha256\":"+jsonString(hash)+",\"current_notes\":"+
                    std::to_string(actual.current.size())+",\"stored_notes_edited\":"+jsonString(actual.flagText)+",\"official_reader_verified\":true,\"transport\":"+doc.transportJSON()+",\"identity\":"+doc.identity()+"}\n");
            } catch(const std::exception& e) {
                bridge::atomicText(out/"result.json","{\"ok\":false,\"status\":\"rejected\",\"error\":"+jsonString(e.what())+"}\n");
            }
        }
    }
};

template<class RunFn> int workerMain(int argc,wchar_t** argv,RunFn runFn) {
    std::unique_ptr<WorkerSession> session;
    try {
        if(argc==2 && std::wstring(argv[1])==L"--version"){std::cout<<"Prism Bridge Worker 1.0.1\n";return 0;}
        std::vector<wchar_t*> normal;
        fs::path dir,resume; bool hide=false; DWORD parentPid=0;
        for(int i=0;i<argc;++i) {
            std::wstring a=argv[i];
            if(a==L"--hidden") {hide=true;continue;}
            if(a==L"--bridge-session" || a==L"--resume-notes" || a==L"--parent-pid") {
                require(i+1<argc,"Worker option requires a value.");
                const wchar_t* value=argv[++i];
                if(a==L"--bridge-session") dir=fs::absolute(value);
                else if(a==L"--resume-notes") resume=fs::absolute(value);
                else {const double p=number(value);require(p>=1 && p<=MAXDWORD && std::floor(p)==p,"Invalid parent PID.");parentPid=DWORD(p);}
            } else normal.push_back(argv[i]);
        }
        require(!dir.empty(),"Expected --bridge-session with an existing private session directory.");
        auto o=options(static_cast<int>(normal.size()),normal.data());
        require(o.view,"Bridge worker requires a VST3 editor. Use --hidden for command-driven tests.");
        session=std::make_unique<WorkerSession>(dir,resume,hide,parentPid,o);
        const int result=runFn(o,*session);
        if(result) session->failed("Initial analysis did not complete or the parent closed.");
        return result;
    } catch(const std::exception& e) {
        std::cerr<<"PrismBridgeWorker: "<<e.what()<<'\n';
        if(session) {try{session->failed(e.what());}catch(...){}}
        return 1;
    }
}
