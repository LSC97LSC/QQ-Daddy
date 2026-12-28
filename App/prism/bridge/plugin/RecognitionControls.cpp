#include "ScoreView.h"
#include "CompressionKnob/RefinedDarkKnob.h"
#include "CompressionKnob/WarmKnobAsset.h"

namespace qqscore {
using namespace juce;
namespace {
constexpr const char* bKeys[]={"auto","polyphonic","bass","piano"};
constexpr const char* aKeys[]={"general","guitar dist","ac piano"};
const char* profileKey(bool prism,int index){return prism?aKeys[index]:bKeys[index];}
}
ScoreTheme::ScoreTheme(){setLight(settings("ScoreAppearance")->getBoolValue("light",false));}
ScoreTheme::~ScoreTheme()=default;

void ScoreTheme::drawRotarySlider(Graphics& g,int x,int y,int w,int h,float position,float,float,Slider& slider){
    const Rectangle<float> bounds(float(x),float(y),static_cast<float>(w),static_cast<float>(h));
    if(isLight()){
        if(!warmKnob)warmKnob=std::make_unique<qqsc::warm_asset::Renderer>();
        warmKnob->draw(g,bounds,position,slider);
    }else{
        if(!darkKnob)darkKnob=std::make_unique<qqsc::dark_refined::Renderer>();
        darkKnob->draw(g,bounds,position,slider);
    }
}
String ScoreView::currentAlgorithm() const {
    return showingReference?model["prism_defaults"].getProperty("profile","general").toString()
                           :model["analysis"].getProperty("algorithm","auto").toString();
}
void ScoreView::SensitivityDial::mouseDown(const MouseEvent& e){
    if(!isEnabled() || !e.mods.isLeftButtonDown())return;
    if(e.mods.isAltDown()){
        ScopedDragNotification reset(*this);setValue(60.,sendNotificationSync);return;
    }
    last=e.position;continuous=getValue();
    drag=std::make_unique<ScopedDragNotification>(*this);
}
void ScoreView::SensitivityDial::mouseDrag(const MouseEvent& e){
    if(!drag)return;
    const auto movement=e.position-last;last=e.position;
    const double step=e.mods.isShiftDown()?.1:1.;
    continuous=jlimit(0.,100.,continuous+(movement.x-movement.y)*step/1.8);
    setValue(std::round(continuous/step)*step,sendNotificationSync);
}
void ScoreView::SensitivityDial::mouseUp(const MouseEvent&){drag.reset();}
bool ScoreView::SensitivityDial::keyPressed(const KeyPress& k){
    const auto code=k.getKeyCode();
    if(code!=KeyPress::leftKey && code!=KeyPress::rightKey && code!=KeyPress::upKey && code!=KeyPress::downKey)
        return Slider::keyPressed(k);
    const double step=k.getModifiers().isShiftDown()?.1:1.;
    setValue(getValue()+((code==KeyPress::leftKey||code==KeyPress::downKey)?-step:step),sendNotificationSync);
    return true;
}
static String percentLabel(double v){
    return String(v,std::abs(v-std::round(v))<1.e-6?0:1)+"%";
}
void ScoreView::initialiseRecognition(){
    for(int i=0;i<4;++i){
        auto& b=profiles[(size_t)i];addAndMakeVisible(b);b.setComponentID("recognition-profile-"+String(i));
        b.setMouseClickGrabsKeyboardFocus(false);
        b.onClick=[this,i]{chooseRecognition(profileKey(showingReference,i),sensitivity.getValue()/100.);};
    }
    addAndMakeVisible(sensitivityName);addAndMakeVisible(sensitivityValue);addAndMakeVisible(sensitivity);
    sensitivityName.setJustificationType(Justification::centredRight);
    sensitivityValue.setJustificationType(Justification::centredLeft);
    sensitivity.setComponentID("recognition-sensitivity");sensitivity.setName("Sensitivity");
    sensitivity.setSliderStyle(Slider::RotaryHorizontalVerticalDrag);sensitivity.setTextBoxStyle(Slider::NoTextBox,false,0,0);
    sensitivity.setRange(0.,100.,.1);sensitivity.setValue(60,dontSendNotification);
    sensitivity.setDoubleClickReturnValue(true,60.);sensitivity.setMouseDragSensitivity(180);
    sensitivity.onValueChange=[this]{
        wanted.reset();
        pendingSensitivity=true;
        sensitivityValue.setText(percentLabel(sensitivity.getValue()),dontSendNotification);
        if(!sensitivity.isMouseButtonDown())startTimer(280);
    };
    sensitivity.onDragEnd=[this]{if(pendingSensitivity)startTimer(180);};
}
void ScoreView::refreshRecognition(){
    static const char* namesB[][2]={{"Auto","自动"},{"Polyphonic","通用复音"},{"Bass","贝斯"},{"Piano","钢琴"}};
    static const char* namesA[][2]={{"General","通用"},{"Dist. guitar","失真吉他"},{"Ac. piano","原声钢琴"}};
    const bool enabled=model.isObject() && editable["analysis"]["source"].toString()=="qq_independent"
                       && (!showingReference||hasPrism) && !profileBusy();
    const auto current=wanted && wanted->reference==showingReference && wanted->previous==editable["revision"].toString() ? wanted->key : currentAlgorithm();
    const auto count=showingReference?3:4;
    for(int i=0;i<4;++i){
        auto& b=profiles[(size_t)i];b.setVisible(i<count);
        if(i>=count)continue;
        auto names=showingReference?namesA[i]:namesB[i];
        b.setButtonText(tr(english,names[0],names[1]));b.setEnabled(enabled);
        b.setToggleState(current==profileKey(showingReference,i),dontSendNotification);
        b.setTooltip(tr(english,"Show this recognition result","显示这个模式的识别结果"));
    }
    sensitivity.setEnabled(enabled);
    sensitivity.setTooltip(tr(english,"Drag to change sensitivity. Shift for fine adjustment. Alt-click resets to 60%. Release to analyse all profiles.",
                               "拖动调节灵敏度，Shift 微调，Alt + 单击恢复 60%。松手后按新数值识别本页所有模式。"));
    sensitivityName.setText(tr(english,"Sensitivity","灵敏度"),dontSendNotification);
    if(!profileBusy() && !pendingSensitivity && !sensitivity.isMouseButtonDown()){
        const auto info=model[showingReference?"prism_defaults":"analysis"];
        sensitivity.setValue(100.*double(info.getProperty(showingReference?"note_start":"sensitivity",.6)),dontSendNotification);
        sensitivityValue.setText(percentLabel(sensitivity.getValue()),dontSendNotification);
    }
}
void ScoreView::layoutRecognition(Rectangle<int> row){
    row.reduce(3,0);
    const bool narrow=row.getWidth()<630;
    for(auto& b:profiles)b.setBounds(row.removeFromLeft(narrow?65:92).reduced(1,2).withSizeKeepingCentre(narrow?62:88,jmin(32,row.getHeight()-3)));
    sensitivityName.setBounds(row.removeFromLeft(narrow?73:92));
    sensitivity.setBounds(row.removeFromLeft(row.getHeight()+6));
    sensitivityValue.setBounds(row.removeFromLeft(jmin(66,row.getWidth())));
}
void ScoreView::cancelRecognition() {
    auto it = profileWorkers.find(editable["file"].toString());
    if (it == profileWorkers.end()) return;
    pendingSensitivity = false;
    it->second.process->kill();
    profileWorkers.erase(it);
    refreshRecognition();
    if (onStatus) onStatus(tr(english,"Analysis cancelled","分析已取消"));
}
void ScoreView::prepareProfiles(){
    if(model.isObject() && !profileBusy() && !editable["recognition_banks"][showingReference?"A":"B"]["profiles"].isObject())
        chooseRecognition(currentAlgorithm(),sensitivity.getValue()/100.);
}
bool ScoreView::selectCachedProfile(const String& key,double level){
    const auto bank=editable["recognition_banks"][showingReference?"A":"B"];
    if(!bank.isObject() || bank["audio_sha256"]!=editable["audio_sha256"] || std::abs(double(bank["sensitivity"])-level)>1.e-6)return false;
    const String name=bank["profiles"][Identifier(key)].toString();
    const String hash=name.substring(8,72);
    if(name!="Profile-"+hash+".qqtake" || hash.length()!=64 || !hash.containsOnly("0123456789abcdef"))return false;
    const auto location=editable["file"].toString();if(!File::isAbsolutePath(location))return false;
    auto f=File(location).getSiblingFile(name);
    const auto originalFolder=bank["directory"].toString();
    if(!f.existsAsFile() && File::isAbsolutePath(originalFolder))f=File(originalFolder).getChildFile(name);
    if(!f.existsAsFile())return false;
    if(key==currentAlgorithm()){wanted.reset();refreshRecognition();return true;}
    MemoryBlock data;
    if(f.getSize()<=0 || f.getSize()>256LL*1024*1024 || !f.loadFileAsData(data) || SHA256(data).toHexString()!=hash)return false;
    auto entry=JSON::parse(String::fromUTF8(static_cast<const char*>(data.getData()),int(data.getSize())));
    if(!entry.isObject())return false;
    var next=copyForNoteEdit(editable);
    auto* obj=next.getDynamicObject();
    if(showingReference){
        obj->setProperty("prism_reference",entry);
        if(!prismReferenceScore(next).isObject())return false;
    }else{
        auto drafts=editable["profile_notes"].isObject()?editable["profile_notes"].clone():var(new DynamicObject());
        if(JSON::toString(editable["notes"],true)!=JSON::toString(editable["original"],true))drafts.getDynamicObject()->setProperty(Identifier(currentAlgorithm()),editable["notes"]);
        else drafts.getDynamicObject()->removeProperty(Identifier(currentAlgorithm()));
        for(auto field:{"pitch_native","pitch_map","pitch_preview","analysis","original"}){
            if(entry.hasProperty(field))obj->setProperty(field,entry[field]);else obj->removeProperty(field);
        }
        if(!next["analysis"].isObject())return false;
        next["analysis"].getDynamicObject()->setProperty("algorithm",key);
        obj->setProperty("profile_notes",drafts);
        obj->setProperty("notes",drafts.getProperty(Identifier(key),entry["original"]));
        if(!valid(next))return false;
    }
    if(!onCommit)return false;
    const auto revision=editable["revision"].toString();obj->setProperty("revision",Uuid().toDashedString());
    if (onProfileCommit && File(location).existsAsFile()) {
        wanted=std::make_shared<SwitchRequest>(SwitchRequest{next,revision,key,showingReference});
        refreshRecognition();
        pollProfileSwitch(false);
        return true;
    }
    auto result=onCommit(next,revision);
    if(result.wasOk()){scope.reset();show(next);}
    else if(onStatus)onStatus(result.getErrorMessage());
    return true;
}
void ScoreView::pollProfileSwitch(bool wait) {
    if (preparing) {
        if (!readyFile && !wait && preparedFile.wait_for(std::chrono::seconds(0))!=std::future_status::ready) return;
        auto request=preparing;
        try {
            if (!readyFile) readyFile.emplace(preparedFile.get());
            if (request==wanted &&
                request->previous==editable["revision"].toString() && request->reference==showingReference &&
                request->score["id"]==editable["id"] && request->score["file"]==editable["file"]) {
                auto& ready=*readyFile;
                auto result=ready.status;
                if (result.wasOk()) result=onProfileCommit(request->score,request->previous,&ready);
                if(result.failed() && ready.retry && ++ready.attempts<8 && !wait) {
                    switchTimer.startTimer(55);
                    return;
                }
                if (result.wasOk()) { scope.reset(); show(request->score); }
                else if (onStatus) onStatus(result.getErrorMessage());
            }
        } catch (const std::exception& e) {
            if (request==wanted && onStatus) onStatus(String::fromUTF8(e.what()));
        }
        if(request==wanted)wanted.reset();
        preparing.reset();
        readyFile.reset();
        refreshRecognition();
    }
    if (!wanted) { switchTimer.stopTimer(); return; }
    preparing=wanted;
    // Own the immutable snapshot. No host object or view is accessed by the writer.
    const auto file=File(preparing->score["file"].toString());
    try {
        preparedFile=std::async(std::launch::async,[file, snapshot=preparing->score.clone(), previous=preparing->previous] {
            return prepareProfileWrite(file,snapshot,previous);
        });
        switchTimer.startTimer(12);
    } catch (const std::exception& e) {
        wanted.reset(); preparing.reset(); switchTimer.stopTimer(); refreshRecognition();
        if (onStatus) onStatus(String::fromUTF8(e.what()));
    }
}
void ScoreView::finishProfileSwitch() {
    while (preparing || wanted) pollProfileSwitch(true);
}
void ScoreView::chooseRecognition(const String& key,double level){
    pendingSensitivity=false;
    if(!model.isObject()||profileBusy() || !sensitivity.isEnabled())return;
    if(selectCachedProfile(key,level))return;
    wanted.reset();
    const auto path=editable["file"].toString();
    if(!analyzerExecutable.existsAsFile()||!File::isAbsolutePath(path)||!File(path).existsAsFile()){
        if(onStatus)onStatus(tr(english,"Locate the saved score and the analysis tool.","请先定位已保存的谱面和分析工具。"));
        refreshRecognition();return;
    }
    auto progressFile=File(path).getSiblingFile(".qq-progress-"+Uuid().toString()+".txt");
    auto child=std::make_unique<ChildProcess>();
    const StringArray args{analyzerExecutable.getFullPathName(),"--recognition-settings",path,editable["revision"].toString(),
                           showingReference?"A":"B",key,String(level,3),progressFile.getFullPathName()};
    if(!child->start(args,ChildProcess::wantStdErr)){
        if(onStatus)onStatus(tr(english,"Unable to start recognition.","无法启动识别。"));
        refreshRecognition();return;
    }
    profileWorkers.emplace(path,ProfileWorker{std::move(child),progressFile,showingReference});
    refreshRecognition();startTimer(180);
}
void ScoreView::timerCallback(){
    const auto path=editable["file"].toString();
    for(auto it=profileWorkers.begin();it!=profileWorkers.end();){
        const bool visible=it->first==path;
        auto& job=it->second;
        if(job.process->isRunning()){
            if(visible)sensitivityValue.setText(job.prism?String::fromUTF8("A …"):"B "+String(jlimit(0,99,job.progress.loadFileAsString().getIntValue()))+"%",dontSendNotification);
            ++it;continue;
        }
        const auto code=job.process->getExitCode();
        const auto error=job.process->readAllProcessOutput().trim().substring(0,600);
        it=profileWorkers.erase(it);
        if(visible){
            refreshRecognition();
            if(code!=0 && onStatus)onStatus(error.isNotEmpty()?error:tr(english,"Recognition failed.","识别未完成。"));
        }
    }
    if(pendingSensitivity && !sensitivity.isMouseButtonDown())chooseRecognition(currentAlgorithm(),sensitivity.getValue()/100.);
    if(profileWorkers.empty() && !pendingSensitivity)stopTimer();
}
}
