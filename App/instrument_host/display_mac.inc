// Optional isolated VST3 editor. Never attach to the user's DAW.
#include "display_common.inc"
namespace qdd {
int runEditor(int(*body)(const char*,const char*), const char*,const char*);
void* createHost();
void disposeHost(void*);
bool resizeHost(void*,int,int);
bool drawHost(void*,int,int,unsigned char*);

struct Editor final : Frame {
    void* host=nullptr;
    int width=0, height=0;
    tresult PLUGIN_API resizeView(IPlugView* v,ViewRect* r) override {
        if (!r || !host || v!=view.get() || !v || !fits(r->getWidth(),r->getHeight()))
            return kInvalidArgument;
        if (resizing) return kResultOk;
        resizing=true;
        width=r->getWidth();height=r->getHeight();
        const auto rc=resizeHost(host,width,height)?v->onSize(r):kResultFalse;
        resizing=false;
        return rc;
    }
    void open(IEditController* controller) {
        ctrl=controller;
        ctrl->setComponentHandler(this);
        view=owned(controller->createView(ViewType::kEditor));
        check(view && view->isPlatformTypeSupported(kPlatformTypeNSView)==kResultOk,
              "Plug-in has no native NSView editor");
        host=createHost();
        check(host!=nullptr,"Cannot create an offscreen parent");
        view->setFrame(this);
        ViewRect rect{};
        if(view->getSize(&rect)==kResultOk && fits(rect.getWidth(),rect.getHeight()))
            resizeHost(host,rect.getWidth(),rect.getHeight());
        attached=view->attached(host,kPlatformTypeNSView)==kResultOk;
        check(attached,"Editor attach failed");
        check(view->getSize(&rect)==kResultOk && fits(rect.getWidth(),rect.getHeight()),
              "Invalid editor size");
        resizeView(view,&rect);
        pump(900);
    }
    ~Editor() {
        if(view){if(attached)view->removed();view->setFrame(nullptr);view=nullptr;}
        if(ctrl)ctrl->setComponentHandler(nullptr);
        if(host)disposeHost(host);
    }
    void capture(unsigned index,uint32_t pos) {
        auto& p=shots.at(index);
        const auto limit=std::chrono::steady_clock::now()+std::chrono::milliseconds(4200);
        for(int attempt=0;attempt<(index?1:22);++attempt){
            if(attempt)pump(180);
            check(fits(width,height),"Invalid view size");
            const int w=width,h=height;
            p.width=w;p.height=h;p.pos=pos;
            p.bgra.assign(size_t(w)*h*4,0);
            const bool ok=drawHost(host,w,h,p.bgra.data());
            check(ok && width==w && height==h,"Offscreen NSView cannot be captured");
            if(index || std::chrono::steady_clock::now()>=limit) break;
            unsigned lo=765,hi=0,edges=0,count=0;
            for(int y=h/10;y<9*h/10;y+=5){
                int last=-1;
                for(int x=w/10;x<9*w/10;x+=5){
                    const auto* rgb=p.bgra.data()+4*(y*w+x);
                    unsigned b=rgb[0]+rgb[1]+rgb[2];
                    lo=std::min(lo,b);hi=std::max(hi,b);
                    if(last>=0 && std::abs(last-int(b))>20)++edges;
                    last=int(b);++count;
                }
            }
            if (hi>lo+40 && edges>count/200)break;
        }
    }
};
} // namespace qdd
