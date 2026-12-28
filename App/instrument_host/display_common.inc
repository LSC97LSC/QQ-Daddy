#include "pluginterfaces/gui/iplugview.h"
#include <atomic>
#include <array>
#include <cstdio>
#include <cstdint>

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
struct Picture {
    uint32_t width=0,height=0,pos=0;
    std::vector<unsigned char> bgra;
};

struct Frame : IPlugFrame, IComponentHandler {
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
