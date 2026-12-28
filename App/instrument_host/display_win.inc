// Windows only. Opt-in offline observation worker, not linked to the normal audio worker.
#include "pluginterfaces/gui/iplugview.h"
#include <atomic>
#include <array>

#include "pluginterfaces/vst/ivstmessage.h"

namespace qdd {
struct DisplayProvider final : PlugProvider {
    using PlugProvider::PlugProvider;
    bool direct=false;
    void usePeerLink() {
        FUnknownPtr<IConnectionPoint> a(component.get()), b(controller.get());
        if(!a || !b || !disconnectComponents())return;
        check(a->connect(b)==kResultTrue,"Cannot connect DSP to editor");
        if(b->connect(a)!=kResultTrue){
            a->disconnect(b);throw std::runtime_error("Cannot connect editor to DSP");
        }
        direct=true;
    }
    ~DisplayProvider(){
        if(!direct)return;
        FUnknownPtr<IConnectionPoint> a(component.get()), b(controller.get());
        if(a && b){a->disconnect(b);b->disconnect(a);}
    }
};
static bool privateDesktop(const wchar_t* name) {
    wchar_t actual[128]{}; DWORD used=0;
    return !wcsncmp(name,L"QQDaddyDisplay-",15) &&
           GetUserObjectInformationW(GetThreadDesktop(GetCurrentThreadId()),UOI_NAME,actual,sizeof actual,&used)
           && !wcscmp(actual,name);
}

// The supervisor never loads a plug-in. The child and all its UI threads start on
// a temporary desktop that is never switched to. No interactive desktop fallback.
static int launch(const wchar_t* module, const wchar_t* cid) {
    GUID id{}; wchar_t guid[48]{}, path[32768]{};
    if (FAILED(CoCreateGuid(&id)) || !StringFromGUID2(id,guid,48) ||
        !GetModuleFileNameW(nullptr,path,32768) || wcschr(module,L'"') || wcschr(cid,L'"')) return 20;
    std::wstring name=std::wstring(L"QQDaddyDisplay-")+guid;
    HDESK desk=CreateDesktopW(name.c_str(),nullptr,nullptr,0,
        DESKTOP_CREATEWINDOW|DESKTOP_CREATEMENU|DESKTOP_READOBJECTS|DESKTOP_WRITEOBJECTS|DESKTOP_ENUMERATE,nullptr);
    if (!desk) return 21;
    HANDLE job=CreateJobObjectW(nullptr,nullptr);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION ji{};
    ji.BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!job || !SetInformationJobObject(job,JobObjectExtendedLimitInformation,&ji,sizeof ji)) return 22;
    STARTUPINFOW si{}; si.cb=sizeof si; si.lpDesktop=name.data();
    si.dwFlags=STARTF_USESTDHANDLES|STARTF_USESHOWWINDOW;si.wShowWindow=SW_SHOWNOACTIVATE;
    si.hStdInput=GetStdHandle(STD_INPUT_HANDLE);
    si.hStdOutput=GetStdHandle(STD_OUTPUT_HANDLE); si.hStdError=GetStdHandle(STD_ERROR_HANDLE);
    std::wstring cmd=std::wstring(L"\"")+path+L"\" --private \""+module+L"\" \""+cid+L"\" "+name;
    PROCESS_INFORMATION pi{};
    if(!CreateProcessW(path,cmd.data(),nullptr,nullptr,TRUE,CREATE_SUSPENDED|CREATE_NO_WINDOW,
                       nullptr,nullptr,&si,&pi)) return 23;
    DWORD result=24;
    if (AssignProcessToJobObject(job,pi.hProcess) && ResumeThread(pi.hThread)!=DWORD(-1)) {
        if (WaitForSingleObject(pi.hProcess,22000)==WAIT_OBJECT_0) GetExitCodeProcess(pi.hProcess,&result);
        else result=25;
    } else TerminateProcess(pi.hProcess,24);
    CloseHandle(job); CloseHandle(pi.hThread); CloseHandle(pi.hProcess); CloseDesktop(desk);
    return int(result);
}

struct Picture {
    uint32_t width=0,height=0,pos=0;
    std::vector<unsigned char> bgra;
};

struct Editor final : IPlugFrame, IComponentHandler {
    HWND win{};
    IPtr<IPlugView> view;
    IEditController* ctrl=nullptr;
    tresult PLUGIN_API beginEdit(ParamID) override {return kResultFalse;}
    tresult PLUGIN_API performEdit(ParamID,ParamValue) override {return kResultFalse;}
    tresult PLUGIN_API endEdit(ParamID) override {return kResultFalse;}
    tresult PLUGIN_API restartComponent(int32) override {return kNotImplemented;}
    std::atomic<uint32> refs{1};
    std::array<Picture,4> shots;
    bool attached=false, resizing=false;
    uint32_t at=0, settle=0;
    tresult PLUGIN_API queryInterface(const TUID id, void** out) override {
        if(!out)return kInvalidArgument;
        *out=nullptr;
        if(FUnknownPrivate::iidEqual(id,IComponentHandler::iid)){
            *out=static_cast<IComponentHandler*>(this);addRef();return kResultOk;
        }
        if(!FUnknownPrivate::iidEqual(id,IPlugFrame::iid) && !FUnknownPrivate::iidEqual(id,FUnknown::iid))
            return kNoInterface;
        *out=static_cast<IPlugFrame*>(this); addRef(); return kResultOk;
    }
    uint32 PLUGIN_API addRef() override { return ++refs; }
    uint32 PLUGIN_API release() override { return --refs; }
    static bool fits(int w,int h){return w>=48 && h>=32 && w<=3840 && h<=2160 && w*h<=3600000;}
    tresult PLUGIN_API resizeView(IPlugView* v,ViewRect* size) override {
        if(!size || !win || !v || v!=view.get() || !fits(size->getWidth(),size->getHeight()))return kInvalidArgument;
        if(resizing)return kResultOk;
        resizing=true;
        SetWindowPos(win,nullptr,0,0,size->getWidth(),size->getHeight(),SWP_NOACTIVATE|SWP_NOZORDER);
        auto rc=v->onSize(size);
        resizing=false;return rc;
    }
    void open(IEditController* controller) {
        ctrl=controller;
        ctrl->setComponentHandler(this);
        view=owned(controller->createView(ViewType::kEditor));
        check(view && view->isPlatformTypeSupported(kPlatformTypeHWND)==kResultOk, "No Windows editor");
        win=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,L"STATIC",L"QQ Daddy offline preview",
            WS_POPUP|WS_CLIPCHILDREN,0,0,800,600,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
        check(win!=nullptr,"Private editor parent unavailable");
        view->setFrame(this);
        ViewRect rect{};
        if(view->getSize(&rect)==kResultOk && fits(rect.getWidth(),rect.getHeight()))
            SetWindowPos(win,nullptr,0,0,rect.getWidth(),rect.getHeight(),SWP_NOZORDER|SWP_NOACTIVATE);
        attached=view->attached(win,kPlatformTypeHWND)==kResultOk;
        check(attached,"Editor attach failed");
        check(view->getSize(&rect)==kResultOk && fits(rect.getWidth(),rect.getHeight()),"Invalid editor dimensions");
        resizeView(view,&rect);
        ShowWindow(win,SW_SHOWNOACTIVATE);
        UpdateWindow(win);
        pump(900);
    }
    ~Editor(){
        if(view) { if(attached)view->removed();view->setFrame(nullptr);view=nullptr; }
        if(ctrl)ctrl->setComponentHandler(nullptr);
        if(win)DestroyWindow(win);
    }
    void capture(unsigned index,uint32_t pos) {
        RECT rect{};
        check(GetClientRect(win,&rect) && fits(rect.right,rect.bottom),"Editor resized outside bounds");
        int w=rect.right,h=rect.bottom;
        auto& pic=shots.at(index);
        pic.width=w;pic.height=h;pic.pos=pos;
        pic.bgra.resize(size_t(w)*h*4);
        BITMAPINFO bmi{}; auto& b=bmi.bmiHeader;
        b.biSize=sizeof b;b.biWidth=w;b.biHeight=-h;b.biPlanes=1;b.biBitCount=32;b.biCompression=BI_RGB;
        void* pixels=nullptr;
        HDC dc=CreateCompatibleDC(nullptr);
        HBITMAP bitmap=CreateDIBSection(dc,&bmi,DIB_RGB_COLORS,&pixels,nullptr,0);
        check(dc && bitmap && pixels,"Cannot allocate editor bitmap");
        auto previous=SelectObject(dc,bitmap);
        memset(pixels,0,pic.bgra.size());
        RedrawWindow(win,nullptr,nullptr,RDW_INVALIDATE|RDW_UPDATENOW|RDW_ALLCHILDREN);
        BOOL ok=FALSE;
        // Wait for the initial controls, not just a coloured border on a
        // blank panel. No retries once we start advancing the audio clock.
        const auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(4200);
        for(int i=0;i<(index?1:22);++i){
            if(i){
                pump(180);
                memset(pixels,0,pic.bgra.size());
                RedrawWindow(win,nullptr,nullptr,RDW_INVALIDATE|RDW_UPDATENOW|RDW_ALLCHILDREN);
            }
            ok=PrintWindow(win,dc,PW_CLIENTONLY|2);
            GdiFlush();
            if(index || std::chrono::steady_clock::now()>=deadline)break;
            if(!ok)continue;
            auto* pix=static_cast<const uint32_t*>(pixels);
            unsigned lo=765,hi=0,edges=0,count=0;
            for(int y=h/10;y<9*h/10;y+=5){
                unsigned last=0;
                for(int x=w/10;x<9*w/10;x+=5){
                    uint32_t v=pix[y*w+x];
                    unsigned l=(v&255)+((v>>8)&255)+((v>>16)&255);
                    if(l<lo)lo=l;
                    if(l>hi)hi=l;
                    if(x!=w/10 && (last>l+20 || l>last+20))++edges;
                    last=l;++count;
                }
            }
            if(hi>lo+40 && edges>count/200)break;
        }
        if(ok)std::memcpy(pic.bgra.data(),pixels,pic.bgra.size());
        SelectObject(dc,previous); DeleteObject(bitmap); DeleteDC(dc);
        check(ok,"Native editor did not paint");
    }
    void send(FILE* output){
        check(std::fwrite("QDV1",1,4,output)==4,"Display output unavailable");
        for(auto& pic:shots){
            uint32_t head[]={pic.width,pic.height,pic.pos};
            check(!pic.bgra.empty() && std::fwrite(head,sizeof head,1,output)==1 &&
                  std::fwrite(pic.bgra.data(),1,pic.bgra.size(),output)==pic.bgra.size(),"Missing editor image");
        }
        std::fflush(output);
    }
};
} // namespace qdd
