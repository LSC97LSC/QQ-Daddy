#include "ScoreView.h"
#include "MonitorMixer.h"
#include "SelectionHarmony.h"
#include <cmath>

namespace qqscore {
using namespace juce;
namespace {
const Colour ink{0xff141617};

}
ScoreView::ScoreView(ScoreTheme& theme) : skin(theme), drag(*this) {
    setWantsKeyboardFocus(true);
    initialiseRecognition();
    addAndMakeVisible(pitchBrightness);
    pitchBrightness.setComponentID("pitch-brightness");
    pitchBrightness.setMouseClickGrabsKeyboardFocus(false);
    pitchBrightness.setSliderStyle(Slider::RotaryHorizontalVerticalDrag);
    pitchBrightness.setTextBoxStyle(Slider::NoTextBox,false,0,0);
    pitchBrightness.setRange(0.,300.,1.);
    pitchBrightness.setValue(100.,dontSendNotification);
    pitchBrightness.setDoubleClickReturnValue(true,100.,ModifierKeys::altModifier);
    pitchBrightness.setMouseDragSensitivity(220);
    pitchBrightness.setVelocityModeParameters(.16,1,0.,true,ModifierKeys::shiftModifier);
    pitchBrightness.setPopupDisplayEnabled(true,false,this);
    pitchBrightness.setTextValueSuffix("%");
    pitchBrightness.onValueChange=[this]{refreshPitchBrightnessTip();repaint(roll);};
    addAndMakeVisible(velocityLaneButton);
    velocityLaneButton.setComponentID("velocity-lane");
    velocityLaneButton.setClickingTogglesState(true);
    velocityLaneButton.setMouseClickGrabsKeyboardFocus(false);
    velocityLaneButton.setToggleState(true,dontSendNotification);
    velocityLaneButton.onClick=[this]{resized();saveViewport();};
    addAndMakeVisible(overviewButton);
    overviewButton.setComponentID("zoom-overview");
    overviewButton.setMouseClickGrabsKeyboardFocus(false);
    overviewButton.onClick=[this]{toggleOverview();};
    addAndMakeVisible(follow);
    follow.setComponentID("follow-playhead");
    follow.setMouseClickGrabsKeyboardFocus(false);
    follow.setClickingTogglesState(true);
    follow.setToggleState(false,dontSendNotification);
    follow.onClick=[this]{
        if(onFollow)onFollow(follow.getToggleState());
        else if(viewSettings){viewSettings->setValue("followCursor",follow.getToggleState());viewSettings->saveIfNeeded();}
        followPlayhead();
    };
    addAndMakeVisible(gridChoice);
    gridChoice.setComponentID("grid-division");
    gridChoice.onChange=[this]{
        navigation->setValue("gridDivision",gridChoice.getSelectedId());
        navigation->saveIfNeeded();
        repaint();
    };
    for (auto* b : std::initializer_list<TextButton*>{&drag,&saveMidi,&original,&restore,&pitchLayer,&midiLayer,&help,&play,&undo,&redo,&remove}) {
        addAndMakeVisible(b);
        b->setMouseClickGrabsKeyboardFocus(false);
    }
    for (auto* b : {&original,&pitchLayer,&midiLayer}) {
        b->setClickingTogglesState(true);
        b->setToggleState(b==&midiLayer, dontSendNotification);
        b->onClick=[this]{ feedback(); repaint(); };
    }
    hasPrism=installedPrism();addAndMakeVisible(compareEngine);compareEngine.setComponentID("prism-ab");
    compareEngine.setMouseClickGrabsKeyboardFocus(false);
    compareEngine.onClick=[this]{
        if (reference.isObject()) switchEngine();
        else if (onCreateReference && hasPrism && editable.isObject()) onCreateReference();
    };
    pitchLayer.setButtonText("PITCH"); midiLayer.setButtonText("MIDI");
    help.setButtonText("?"); help.onClick=[this]{shortcuts();};
    play.onClick=[this]{if(onPlay)onPlay();};
    remove.onClick=[this]{erase();}; undo.onClick=[this]{history(false);}; redo.onClick=[this]{history(true);};
    restore.onClick=[this]{restoreOriginal();}; saveMidi.onClick=[this]{saveMidiAs();};
    addAndMakeVisible(velocity); addAndMakeVisible(info); info.setComponentID("selection-info");addAndMakeVisible(velocityLabel);
    velocityLabel.setJustificationType(Justification::centredRight);
    velocityLabel.setBorderSize(BorderSize<int>(0,1,0,3));
    velocityLabel.setInterceptsMouseClicks(false,false);
    velocity.setRange(1,127,1);velocity.setSliderStyle(Slider::LinearHorizontal);velocity.setTextBoxStyle(Slider::TextBoxRight,false,33,17);

    auto updateVelocity=[this]{
        if(selected<0||!model.isObject())return;
        auto n=model["notes"][selected];
        if(roundToInt((double)n["volume"]*127)==roundToInt(velocity.getValue()))return;
        auto c=copyForNoteEdit(model); (*c["notes"].getArray())[selected].getDynamicObject()->setProperty("volume",velocity.getValue()/127.);commit(c);
    };
    velocity.onDragEnd=updateVelocity;
    velocity.onValueChange=[this,updateVelocity]{if(!velocity.isMouseButtonDown())updateVelocity();};
    info.setInterceptsMouseClicks(false,false);
    for(auto* bar:{&horizontal,&vertical}){
        addAndMakeVisible(bar);bar->setAutoHide(false);bar->addListener(this);
    }

    refreshSkin();setEnglish(false);
}
void ScoreView::setFollow(bool enabled) {
    if (follow.getToggleState()==enabled)return;
    follow.setToggleState(enabled,dontSendNotification);
    followPlayhead();
}
void ScoreView::refreshSkin() {
    drag.setColour(TextButton::buttonColourId,skin.p.note);
    drag.setColour(TextButton::textColourOffId,ink);
    gridChoice.setColour(ComboBox::textColourId,skin.p.text);
    repaint();
}
void ScoreView::refreshPitchBrightnessTip(){
    pitchBrightness.setTooltip(tr(english,"PITCH brightness: ","PITCH 音高层亮度：")+String(roundToInt(pitchBrightness.getValue()))+"%"
        +tr(english,". Drag to adjust, Shift-drag for fine adjustment, Alt-click for 100%.","。拖动调整，Shift 拖动微调，Alt 单击恢复 100%。"));
}
void ScoreView::useHoverHelp(std::function<void()> dismissTip) {
    help.setClickingTogglesState(true);
    help.onClick = [this, dismissTip = std::move(dismissTip)] {
        if (!help.getToggleState()) dismissTip();
    };
    updateHelpLabel();
}

void ScoreView::updateHelpLabel() {
    if (help.getClickingTogglesState()) {
        help.setTitle(tr(english, "Hover help", "悬停说明"));
        help.setTooltip(tr(english, "Hover over a control or the score for help. Click ? again to hide tips.",
                                  "将鼠标移到控件或谱面上查看说明。再点一次「？」即可关闭提示。"));
    } else {
        help.setTooltip(tr(english, "Gestures and shortcuts", "手势与快捷键"));
    }
}

void ScoreView::setEnglish(bool en) {
    english=en;auto t=[en](auto a,auto b){return tr(en,a,b);};
    refreshPitchBrightnessTip();
    refreshOverviewButton();
    follow.setButtonText(t("Follow","跟随"));
    follow.setTooltip(t("Follow the project cursor","画面跟随工程指针"));
    gridChoice.clear(dontSendNotification);
    for (int group=0; group<3; ++group) {
        if(group)gridChoice.addSeparator();
        const int count=group==0 ? 8 : 6;
        for(int i=0;i<count;++i) {
            const int denominator=1 << (i+(group==0?0:1));
            const auto suffix=group==0 ? String() : group==1 ? t(" triplet"," 三连音") : t(" dotted"," 附点");
            gridChoice.addItem("1/"+String(denominator)+suffix,(group==0?1:group==1?9:15)+i);
        }
    }
    gridChoice.setSelectedId(jlimit(1,20,navigation->getIntValue("gridDivision",5)),dontSendNotification);
    gridChoice.setTooltip(t("Choose the grid for display, Q, W and edge snapping.","选择显示网格，也用于 Q、W 和音符边缘吸附"));
    drag.setButtonText(t("Drag MIDI","拖出 MIDI"));saveMidi.setButtonText(t("Save MIDI","保存 MIDI"));
    updateMixer();
    original.setButtonText(t("Compare","对照原稿"));restore.setButtonText(t("Restore","恢复原稿"));

    play.setButtonText(t("Play / stop","播放 / 停止"));undo.setButtonText(t("Undo","撤销"));
    redo.setButtonText(t("Redo","重做")); remove.setButtonText(t("Delete","删除"));
    updateHelpLabel();
    saveMidi.setTooltip(t("Save the displayed notes as a MIDI file.","把当前显示的音符保存为 MIDI 文件。"));
    play.setTooltip(t("Start or stop playback. Space does the same.","开始或停止播放，也可以按空格。"));
    pitchLayer.setTooltip(t("Show or hide detected pitch in the roll.","显示或隐藏卷帘中的音高识别结果。"));
    midiLayer.setTooltip(t("Show or hide MIDI notes.","显示或隐藏 MIDI 音符。"));
    undo.setTooltip(t("Undo the last score edit.","撤销上一次谱面编辑。"));
    redo.setTooltip(t("Redo a score edit.","重做上一次撤销的谱面编辑。"));
    remove.setTooltip(t("Delete selected MIDI notes.","删除选中的 MIDI 音符。"));
    velocityLabel.setText(t("Velocity","力度"),dontSendNotification);
    velocityLaneButton.setButtonText(t("Vel.","力度"));
    velocityLaneButton.setTooltip(t("Show or hide the velocity lane. Drag its top edge to resize it.",
                                    "展开或收起力度栏。上下拖动栏的上边缘调整高度。"));
    velocity.setTooltip(t("Note velocity","音符力度"));feedback();repaint();
}
void ScoreView::showDocumentScore(var s, const String& trackKey, std::shared_ptr<ScoreHistory> history) {
    const bool changed = documentHistory != history;
    documentHistory = std::move(history);
    show(std::move(s), trackKey);
    if (documentHistory && reference.isObject() && hasPrism && showingReference != documentHistory->preferPrism) switchEngine();
    if (changed) feedback();
}
void ScoreView::show(var s, const String& trackKey) {
    if(!s.isObject()){
        pendingSensitivity=false;wanted.reset(); if(mixPanel)mixPanel->setEnabled(false);
        if(model.isObject()){saveViewport();editable=var();reference=var();showingReference=false;model=var();scope.reset();select(-1);localHistory={};playhead=-1;changedView();feedback();}
        return;
    }
    // Internal note edits and A/B switches retain the active ARA track context.
    String context=trackKey;
    if(context.isEmpty()) context=editable["id"]==s["id"] && monitorContext.isNotEmpty()?monitorContext:s["id"].toString();
    const bool changedContext=context!=monitorContext;
    if(model.isObject()&&model["id"].toString()==s["id"].toString()&&model["revision"].toString()==s["revision"].toString()){
        if(changedContext){loadMonitorSettings(context);if(onAuditionChanged)onAuditionChanged();}
        if(model["project_grid"].getDynamicObject()!=s["project_grid"].getDynamicObject()){
            editable=std::move(s); reference=prismReferenceScore(editable);model=showingReference&&reference.isObject()?reference:scoreWithLocks(editable);repaint();
        }
        return;
    }
    if(!valid(s))return;
    wanted.reset();
    pendingSensitivity=false;
    bool fresh=model["id"].toString()!=s["id"].toString();
    if(fresh)saveViewport();
    if(!localCommit && !documentHistory) localHistory={};
    gesture=Gesture::none;marquee={};clickToSeek=false;
    editable=std::move(s);reference=prismReferenceScore(editable);
    if(fresh||!reference.isObject()){showingReference=false;previousIndices.clear();previousSelection=-1;}
    model=showingReference?reference:scoreWithLocks(editable);preview=var();dragRevision.clear();

    if(fresh){
        playhead=-1;
        scope.reset();select(-1);loadPitch();fit();
        const auto bar=(int)model["meter"][0]*4.0/(int)model["meter"][1];
        length=jlimit(jmin(.08,length),length,beatToSeconds(model,6*bar)-beatToSeconds(model,0));
        restoreViewport();if(!onFollow)setFollow(viewSettings->getBoolValue("followCursor",false));changedView();

    }else if(!localCommit){select(-1);previousIndices.clearQuick();previousSelection=-1;loadPitch();}
    if(fresh || changedContext) loadMonitorSettings(context);
    feedback();repaint();
    if(onAuditionChanged)onAuditionChanged();
}
void ScoreView::switchEngine(){
    wanted.reset();
    if(!hasPrism||!reference.isObject())return;
    gesture=Gesture::none;preview=var();dragRevision.clear();clickToSeek=false;marquee={};
    pendingSensitivity=false;
    showingReference=!showingReference;
    if(documentHistory) documentHistory->preferPrism=showingReference;
    if(showingReference){
        previousIndices=selection;previousSelection=selected;selection.clearQuick();selected=-1;model=reference;
        previousPitch=pitchLayer.getToggleState();previousMidi=midiLayer.getToggleState();
    }else{
        selection=previousIndices;selected=previousSelection;model=scoreWithLocks(editable);
    }
    if(scope){selection.clearQuick();for(int i=0;i<model["notes"].size();++i)if(scope->contains(model["notes"][i]))selection.add(i);
              selected=selection.isEmpty()?-1:selection.getLast();}
    loadPitch();
    pitchLayer.setToggleState(showingReference?(nativePitch.available()||!pitchImage.isNull()||model["pitch_preview"].size()>0):previousPitch,dontSendNotification);
    midiLayer.setToggleState(showingReference||previousMidi,dontSendNotification);
    feedback();repaint();
    if(onAuditionChanged)onAuditionChanged();
}
void ScoreView::loadPitch(){
    nativePitch.configure(model);
    pitchImage={};
    auto m=model["pitch_map"];int cols=m["columns"];auto b64=m["png"].toString();
    if(cols<=0||cols>16384||b64.length()>4*1024*1024||(double)m["frame_seconds"]<=0.)return;
    for (const auto& cached : recentOverviews) {
        if (cached.image.getWidth() == cols && cached.png == b64) {
            pitchImage = cached.image;
            return;
        }
    }
    MemoryOutputStream bytes;if(!Base64::convertFromBase64(bytes,b64)||bytes.getDataSize()<24)return;
    auto* raw=static_cast<const char*>(bytes.getData());
    if(memcmp(raw,"\x89PNG\r\n\x1a\n",8)!=0||ByteOrder::bigEndianInt(raw+16)!=(uint32)cols||ByteOrder::bigEndianInt(raw+20)!=88)return;
    pitchImage=ImageFileFormat::loadFrom(bytes.getData(),bytes.getDataSize());
    if (pitchImage.isValid() && cols <= 4096) {
        if (recentOverviews.size() == 4) recentOverviews.erase(recentOverviews.begin());
        recentOverviews.push_back({b64, pitchImage});
    }
}
void ScoreView::setPlayhead(double s) {
    if(!std::isfinite(s)||s==playhead)return;
    playhead=s;followPlayhead();repaint();
}
void ScoreView::followPlayhead() {
    if(!follow.getToggleState() || !model.isObject() || length<=0 || playhead<0) return;
    const double duration=model["duration"];
    if(playhead>duration || (playhead>=start && playhead<start+length)) return;
    const double next=jlimit(0.,jmax(0.,duration-length),playhead-.10*length);
    if (next!=start) {start=next;changedView();}
}
void ScoreView::feedback() {
    const bool loaded=model.isObject(), has=loaded&&isPositiveAndBelow(selected,model["notes"].size());
    refreshRecognition();
    refreshOverviewButton();
    play.setEnabled(loaded);original.setEnabled(loaded);restore.setEnabled(loaded);
    const bool canCompare=hasPrism&&reference.isObject();
    const bool canCreate = !canCompare && loaded && hasPrism && bool(onCreateReference)
                        && editable["analysis"]["source"].toString() == "qq_independent";
    compareEngine.setButtonText(canCreate ? tr(english,"Generate Prism A","生成 Prism 参照")
        : !canCompare ? tr(english,"Prism reference","Prism 原版参照")
        : showingReference ? tr(english,"A · Prism","A · Prism"):String::fromUTF8("B · QQ Daddy"));
    compareEngine.setEnabled(canCompare || canCreate);
    if(!hasPrism)compareEngine.setTooltip(tr(english,"Original Prism is not installed.","未检测到 Prism 原版插件。"));
    else if(canCreate)compareEngine.setTooltip(tr(english,"Generate A with original Prism for this recording.","用本机原版 Prism 为这段录音生成 A 参照。"));
    else if(!reference.isObject())compareEngine.setTooltip(tr(english,"This score has no matched Prism reference.","本谱面未提供匹配的 Prism 原版参照。"));
    else compareEngine.setTooltip(showingReference?tr(english,"Switch to the editable QQ result","切回可编辑的 QQ 结果"):tr(english,"Edit the Prism take with the same tools and shortcuts","切到 Prism 参照，用相同的工具和快捷键编辑音符"));
    drag.setTooltip(model["project_grid"].isObject()?tr(english,"Drop at project time zero to keep event placement and the tempo map.","从工程起点拖入可保留事件位置与变速图。"):
                                                         tr(english,"Drag the score MIDI to a track or folder.","将谱面 MIDI 拖到轨道或文件夹。"));
    drag.setEnabled(loaded&&model["notes"].size()>0);saveMidi.setEnabled(loaded);
    undo.setEnabled(loaded&&!activeStack().undo.empty());redo.setEnabled(loaded&&!activeStack().redo.empty());remove.setEnabled(has);velocity.setVisible(has && selection.size()==1);
    velocityLabel.setVisible(velocity.isVisible());
    velocity.setEnabled(velocity.isVisible());
    pitchLayer.setEnabled(loaded&&(nativePitch.available()||!pitchImage.isNull()||model["pitch_preview"].size()>0));midiLayer.setEnabled(loaded);
    pitchBrightness.setEnabled(pitchLayer.isEnabled() && pitchLayer.getToggleState());
    auto scopeText=scope?tr(english,"Selected range","框选范围"):tr(english,"Whole score","整份谱面");
    original.setTooltip(tr(english,"Show original notes","显示原始音符")+String::fromUTF8(" · ")+scopeText);
    restore.setTooltip(tr(english,"Restore original notes","恢复原始音符")+String::fromUTF8(" · ")+scopeText);
    String text;
    if(scope)text=scopeText+"  "+String(scope->start,2)+" – "+String(scope->end,2)+" s  "+
        MidiMessage::getMidiNoteName(scope->lowest,true,true,4)+" – "+MidiMessage::getMidiNoteName(scope->highest,true,true,4);
    else if(has){const auto n=model["notes"][selected];text=MidiMessage::getMidiNoteName((int)n["pitch_midi"],true,true,4)+"   "+String((double)n["start_s"],3)+" – "+String((double)n["end_s"],3)+" s";}
    else if(loaded)text=String(model["notes"].size())+tr(english," notes"," 个音符");
    if(has)velocity.setValue(roundToInt((double)model["notes"][selected]["volume"]*127.),dontSendNotification);
    info.setText(text,dontSendNotification);
}
void ScoreView::restoreOriginal() {
    if(!model.isObject())return;
    auto next=copyForNoteEdit(model);
    next.getDynamicObject()->setProperty("notes",restoredNotes(model,scope));
    if(commit(next)){select(-1);feedback();repaint();}
}
std::pair<float,float> ScoreView::monitorLevels() const{
    return {listenAudio?Decibels::decibelsToGain((float)audioDb,-60.f):0.f,
            listenPiano?Decibels::decibelsToGain((float)pianoDb,-60.f):0.f};
}
void ScoreView::loadMonitorSettings(const String& key) {
    if(monitorPrefs) monitorPrefs->saveIfNeeded();
    monitorContext=key;
    monitorPrefs=settings("TrackMonitoring/"+SHA256(key.toRawUTF8(),key.getNumBytesAsUTF8()).toHexString());
    auto defaults=model["prism_defaults"];
    listenAudio=monitorPrefs->getBoolValue("listenAudio",bool(defaults.getProperty("listen_audio",true)));
    listenPiano=monitorPrefs->getBoolValue("listenPiano",bool(defaults.getProperty("listen_midi",false)));
    auto db=[&](const char* field,const char* original){
        return jlimit(-60.,6.,monitorPrefs->getDoubleValue(field,Decibels::gainToDecibels(double(defaults.getProperty(original,1.)),-60.)));
    };
    audioDb=db("audioDb","audio_gain");pianoDb=db("pianoDb","midi_gain");
    updateMixer();
}
void ScoreView::failPianoMonitor(){listenPiano=false;updateMixer();}
void ScoreView::updateMixer(){
    Component::SafePointer<ScoreView> self(this);
    auto panel=std::make_unique<MonitorMixer>(english,listenAudio,listenPiano,audioDb,pianoDb,
        [self](bool audio,bool piano,double a,double p){
            if(self==nullptr)return false;
            const auto gain=[](bool on,double db){return on?Decibels::decibelsToGain((float)db,-60.f):0.f;};
            auto result=self->onMonitor?self->onMonitor(gain(audio,a),gain(piano,p)):Result::ok();
            self->listenAudio=audio;self->listenPiano=piano&&result.wasOk();self->audioDb=a;self->pianoDb=p;
            auto* prefs=self->monitorPrefs.get();if(!prefs)return false;prefs->setValue("listenAudio",self->listenAudio);prefs->setValue("listenPiano",self->listenPiano);
            prefs->setValue("audioDb",a);prefs->setValue("pianoDb",p);
            if(result.failed()){
                if(self->onMonitor)self->onMonitor(gain(audio,a),0.f);
                if(self->onStatus)self->onStatus(result.getErrorMessage());
            }
            return result.wasOk();
        });
    panel->onFinish=[self]{if(self && self->monitorPrefs)self->monitorPrefs->saveIfNeeded();};
    mixPanel=std::move(panel);
    mixPanel->setComponentID("monitor-mix-panel");
    addAndMakeVisible(*mixPanel);
    mixPanel->setBounds(mixerBounds);
    mixPanel->setEnabled(model.isObject());
}
void ScoreView::saveMidiAs() {
    if(!model.isObject())return;
    auto s=model;
    auto folder=File::isAbsolutePath(s["file"].toString())?File(s["file"].toString()).getParentDirectory():File::getSpecialLocation(File::userDocumentsDirectory);
    midiChooser=std::make_unique<FileChooser>(tr(english,"Save MIDI","保存 MIDI"),folder.getChildFile(File::createLegalFileName(s["title"])+".mid"),"*.mid");
    Component::SafePointer<ScoreView> self(this);
    midiChooser->launchAsync(FileBrowserComponent::saveMode|FileBrowserComponent::canSelectFiles|FileBrowserComponent::warnAboutOverwriting,
        [self,s](const FileChooser& fc){auto f=fc.getResult();if(self==nullptr||f==File())return;auto result=writeMidi(f.withFileExtension(".mid"),s);if(result.failed()&&self->onStatus)self->onStatus(result.getErrorMessage());});
}
void ScoreView::resized() {
    auto area=getLocalBounds().reduced(1);
    const bool compact=getHeight()<305;
    const bool shortToolbar=getHeight()<430;
    layoutRecognition(area.removeFromBottom(compact?32:49));
    const int toolWidth=getWidth()<630?102:116, keyWidth=getWidth()<630?44:52;
    rail=area.removeFromLeft(toolWidth);
    auto tools=rail.reduced(3,1);
    if(shortToolbar){
        auto row=area.removeFromTop(23);
        auto place=[&](Component& control,int width){control.setBounds(row.removeFromLeft(width).reduced(1));};
        const float firstScale=jmin(1.f,row.getWidth()/401.f);
        place(pitchLayer,int(45*firstScale));place(pitchBrightness,int(26*firstScale));place(midiLayer,int(43*firstScale));place(drag,int(67*firstScale));
        place(saveMidi,int(67*firstScale));place(play,int(70*firstScale));place(overviewButton,int(60*firstScale));place(help,int(23*firstScale));
        row=area.removeFromTop(22);
        const float scale=jmin(1.f,row.getWidth()/(compareEngine.isVisible()?409.f:293.f));
        place(original,int(74*scale));place(restore,int(74*scale));
        if(compareEngine.isVisible())place(compareEngine,int(116*scale));
        place(gridChoice,int(93*scale));place(follow,int(52*scale));
    }
    auto keyboard=area.removeFromLeft(keyWidth);
    auto right=area.removeFromRight(10);
    ruler=area.removeFromTop(compact?17:24);
    const int heightLimit=compact?jmax(18,area.getHeight()/5):jmax(18,area.getHeight()/2);
    overviewStrip = area.removeFromTop(compact ? 24 : jlimit(32, 60, getHeight()/12));
    wave = area.removeFromTop(jlimit(18, heightLimit, waveHeight));
    divider = area.removeFromTop(5);
    auto footer=area.removeFromBottom(compact?20:27);
    horizontal.setBounds(area.removeFromBottom(9));
    velocityLaneButton.setBounds(keyboard.getX(),footer.getY()+1,keyboard.getWidth(),jmax(0,footer.getHeight()-2));
    maxLaneHeight=jmax(0,area.getHeight()-42);
    if(velocityLaneButton.getToggleState() && maxLaneHeight>=20){
        velocityLane=area.removeFromBottom(jmin(laneHeight,maxLaneHeight));
        velocityDivider=area.removeFromBottom(6);
    }else{
        velocityLane={};velocityDivider={};
    }
    roll=area;keys={keyboard.getX(),roll.getY(),keyWidth,roll.getHeight()};
    vertical.setBounds(right.withY(roll.getY()).withHeight(roll.getHeight()));
    if(!shortToolbar){
        auto gridRow=tools.removeFromTop(32).withRight(ruler.getX()-2);
        help.setBounds(gridRow.removeFromRight(30));gridChoice.setBounds(gridRow.reduced(1));
        auto layers=tools.removeFromTop(32).withRight(ruler.getX()-3);
        pitchLayer.setBounds(layers.removeFromLeft((layers.getWidth()-32)/2).reduced(1,0));
        pitchBrightness.setBounds(layers.removeFromLeft(32));midiLayer.setBounds(layers.reduced(1,0));
        play.setBounds(tools.removeFromTop(32).reduced(0,1));
        auto navigationRow=tools.removeFromTop(32);
        follow.setBounds(navigationRow.removeFromLeft(navigationRow.getWidth()/2).reduced(0,1));
        overviewButton.setBounds(navigationRow.reduced(1));
        // A tall waveform must leave room for the four actions and both monitor levels.
        tools.removeFromTop(jlimit(0,jmax(0,tools.getHeight()-4*32-128),roll.getY()-tools.getY()));
        for(auto* b:{static_cast<TextButton*>(&drag),&saveMidi,&original,&restore})b->setBounds(tools.removeFromTop(32).reduced(0,1));
        tools.removeFromTop(5);
    }
    // Use the space above the monitor knobs. Only shift them when the window is short.
    const auto belowActions=tools;
    constexpr int chordHeight=46, monitorHeight=212;
    const bool chordInFooter=tools.getHeight()<118;
    if(!chordInFooter && (tools.getHeight()-monitorHeight)/2<chordHeight)
        tools.removeFromTop(jmin(chordHeight,tools.getHeight()-98));
    mixerBounds=tools.withSizeKeepingCentre(tools.getWidth(),jmin(monitorHeight,tools.getHeight()));
    const auto gap=belowActions.withBottom(mixerBounds.getY());
    chordBounds=gap.withSizeKeepingCentre(gap.getWidth(),jmin(60,gap.getHeight())).reduced(1,0);
    if(mixPanel)mixPanel->setBounds(mixerBounds);
    if(!shortToolbar&&compareEngine.isVisible())compareEngine.setBounds(footer.removeFromLeft(jmin(115,footer.getWidth()/3)).reduced(1));
    auto velocityArea=footer.removeFromRight(jmin(171,footer.getWidth()/3));
    velocityLabel.setBounds(velocityArea.removeFromLeft(english?51:38));velocity.setBounds(velocityArea.reduced(1));
    remove.setBounds(footer.removeFromRight(42));redo.setBounds(footer.removeFromRight(42));undo.setBounds(footer.removeFromRight(42));
    if(chordInFooter)chordBounds=footer.removeFromLeft(jmin(82,footer.getWidth()));
    info.setBounds(footer);
    changedView();
}
double ScoreView::timeAt(float x)const{return start+(x-roll.getX())*length/jmax(1,roll.getWidth());}
int ScoreView::pitchAt(float y)const{return jlimit(0,127,high-(int)std::floor((y-roll.getY())*(high-low+1)/jmax(1,roll.getHeight())));}
Rectangle<float> ScoreView::rect(const var& n)const {
    const auto scale=roll.getWidth()/jmax(.000001,length);
    const float h=static_cast<float>(roll.getHeight())/(high-low+1);
    return {(float)(roll.getX()+((double)n["start_s"]-start)*scale),roll.getY()+(high-(int)n["pitch_midi"])*h,
            (float)jmax(2.,((double)n["end_s"]-(double)n["start_s"])*scale),jmax(2.f,h)};
}
void ScoreView::paint(Graphics& g) {
    const auto& p=skin.p;
    const bool light=skin.isLight();
    g.fillAll(p.canvas);g.setColour(p.panel);g.fillRect(rail);
    if(!model.isObject()||roll.isEmpty())return;
    const double duration=model["duration"];
    const auto xAt=[this](double s){return (float)(roll.getX()+(s-start)*roll.getWidth()/length);};
    const float h=(float)roll.getHeight()/(high-low+1);
    const auto rowY=[&](int key){return roll.getY()+(high-key)*h;};
    g.setColour(p.surface);g.fillRect(ruler);
    g.setColour(p.text);g.setFont(11.f);
    if(getHeight()<262) g.drawText(model["project_grid"].isObject()?tr(english,"Project bars","工程小节"):tr(english,"Bars","小节"),keys.getX(),ruler.getY(),keys.getWidth(),ruler.getHeight(),Justification::centredLeft);
    g.setColour(p.note.interpolatedWith(light?Colours::white:p.display,light?.72f:.64f));g.fillRect(wave);
    if(auto* a=model["waveform"].getArray();a&&!a->isEmpty()){
        g.setColour(light?Colour(0xff9e552e):p.note.brighter(.26f));const auto area=wave.toFloat();
        for(int x=0;x<wave.getWidth();++x){
            const double t=start+x*length/wave.getWidth();
            int from=jlimit(0,a->size()-1,(int)(t*a->size()/duration));
            int to=jlimit(from,a->size()-1,(int)((t+length/wave.getWidth())*a->size()/duration));
            int peak=(int)a->getReference(from);for(int i=from+1;i<=to;++i)peak=jmax(peak,(int)a->getReference(i));
            const float amp=jmax(.65f,peak/127.f*(area.getHeight()*.46f));g.drawVerticalLine(wave.getX()+x,area.getCentreY()-amp,area.getCentreY()+amp);
        }
    }
    g.setColour(p.border);g.drawHorizontalLine(wave.getBottom()-1,(float)wave.getX(),(float)wave.getRight());
    auto range=overviewRange();g.setColour(p.surface);g.fillRect(overviewStrip);
    if(auto* peaks=model["waveform"].getArray();peaks&&!peaks->isEmpty()){
        g.setColour(p.text.withAlpha(.85f));
        for(int x=0;x<overviewStrip.getWidth();++x){
            const int i=(int)((int64)x*peaks->size()/overviewStrip.getWidth());
            const int next = jmin(peaks->size(), 1 + int(int64(x+1)*peaks->size()/overviewStrip.getWidth()));
            int peak=0;
            for (int j=i; j<next; ++j) peak=jmax(peak, int(peaks->getReference(j)));
            const float a=jmax(.6f, peak * overviewStrip.getHeight()/254.f);
            g.drawVerticalLine(overviewStrip.getX()+x,overviewStrip.getCentreY()-a,overviewStrip.getCentreY()+a);
        }
    }
    g.setColour(p.accent.withAlpha(.28f)); g.fillRect(range);
    g.setColour(p.accent); g.drawRect(range, 2.f);
    for (float x : {range.getX(), range.getRight()-4.f})
        g.fillRoundedRectangle(x, range.getCentreY()-6, 4.f, 12.f, 1.5f);
    // Labels share the waveform backgrounds and do not intercept input.
    g.setFont(14.f);
    for (bool global : {true, false}) {
        const auto band = global ? overviewStrip : wave;
        auto label = band.withSizeKeepingCentre(76, 19).withPosition(band.getX()+7, band.getY()+2);
        g.setColour(p.panel.withAlpha(.86f)); g.fillRoundedRectangle(label.toFloat(), 3.f);
        g.setColour(p.text);
        g.drawText(global ? tr(english,"Overview","整曲全览") : tr(english,"Range","当前范围"),
                   label, Justification::centred);
    }
    const auto& ns=*model["notes"].getArray();
    const auto selectedBits=midiLayer.getToggleState()?visibleSelection():BigInteger{};
    const auto litKeys=pitchesInSelection(selectedBits);
    if(!litKeys.isZero() && g.clipRegionIntersects(chordBounds)){
        auto box=chordBounds;
        const auto chord=selectionHarmony(litKeys,english);
        if(chord.omittedFifth.isNotEmpty() && box.getHeight()>=34){
            g.setColour(p.muted);g.setFont(12.f);
            g.drawFittedText(chord.omissionLabel(english),box.removeFromBottom(15),Justification::centred,1,.8f);
        }
        if(box.getHeight()>=34){
            g.setColour(p.muted);g.setFont(12.f);
            g.drawText(tr(english,"Selection chord","选区和弦"),box.removeFromTop(16),Justification::centred);
        }
        g.setColour(p.text);g.setFont(Font(20.f,Font::bold));
        g.drawFittedText(chord.symbol,box,Justification::centred,1,.68f);
    }
    const Colour selectedFace=light?Colour(0xff58ced5):p.accent.brighter(.26f);
    for(int k=low;k<=high;++k){
        const int y=roundToInt(rowY(k)), height=jmax(1,roundToInt(rowY(k-1))-y);
        bool accidental=MidiMessage::isMidiNoteBlack(k);
        const auto lane=accidental?p.display:p.display.interpolatedWith(light?Colour(0xff888077):Colours::white,light?.075f:.035f);
        g.setColour(lane);g.fillRect(roll.getX(),y,roll.getWidth(),height);
        // The key face, bevel and label share the same pitch row as the notes.
        auto key=Rectangle<float>((float)keys.getX(),(float)y,(float)keys.getWidth(),(float)height);
        const bool lit=litKeys[k];
        const Colour top=lit?selectedFace.brighter(.14f):accidental?Colour(0xff4a4a49):(light?Colour(0xfffffcf5):Colour(0xffe9e6df));
        const Colour bottom=lit?selectedFace.darker(accidental?.22f:.12f):accidental?Colour(0xff191b1d):(light?Colour(0xffd7cab9):Colour(0xffb6b1a8));
        g.setGradientFill(ColourGradient(top,key.getX(),key.getY(),bottom,key.getRight(),key.getBottom(),false));g.fillRect(key);
        g.setColour(accidental?Colours::black:Colour(0xff8a847b));g.drawHorizontalLine(key.getBottom()-1,key.getX(),key.getRight());
        if(height>=7){g.setColour(Colours::white.withAlpha(accidental?.20f:.70f));g.drawHorizontalLine(y,key.getX()+2,key.getRight()-2);}
        if(k%12==0){g.setColour(p.note);g.fillRect(key.removeFromRight(3.f));}
        if(h>=9||k%12==0){
            g.setColour(lit?ink:accidental?Colour(0xfffaf7ef):Colour(0xff242526));g.setFont(jlimit(9.f,17.f,h*.98f));
            g.drawText(MidiMessage::getMidiNoteName(k,true,true,4),keys.getX()+1,y,keys.getWidth()-3,height,Justification::centred);
        }
    }
    const auto grid=model["project_grid"];
    const double phase=grid.getProperty("quarter_at_source_zero",0.);
    const double lowBeat=secondsToBeat(model,start)+phase,highBeat=secondsToBeat(model,start+length)+phase;
    const double pixelsPerBeat=roll.getWidth()/jmax(.000001,highBeat-lowBeat);
    int lastLabel=-100;
    auto drawMeter=[&](double from,double to,double origin,int64 firstBar,int numerator,int denominator){
        if(!(to>from)||denominator<1||numerator<1)return;
        const double unit=4./denominator,quartersPerBar=unit*numerator;
        double stride=1.;
        while(quartersPerBar*stride*pixelsPerBeat < 7.) stride*=2.;
        double step=gridQuarters(gridChoice.getSelectedId());
        while(step*pixelsPerBeat < 5.) step*=2.;
        auto line=[&](double beat,bool downbeat,int64 barNumber) {
            if(beat < from-1.e-8 || beat >= to-1.e-8) return;
            const int x=roundToInt(xAt(beatToSeconds(model,beat-phase)));
            if (!isPositiveAndBelow(x-roll.getX(), roll.getWidth())) return;
            g.setColour(downbeat?p.muted.withAlpha(.7f):p.grid.withAlpha(.7f));
            g.drawVerticalLine(x,(float)roll.getY(),(float)roll.getBottom());
            g.setColour(p.text.withAlpha(downbeat?.88f:.5f));
            g.drawVerticalLine(x,(float)(downbeat?ruler.getY()+8:ruler.getBottom()-4),(float)ruler.getBottom());
            if(downbeat && x-lastLabel>=36){
                g.setFont(12.f);g.drawText(String(barNumber),x+3,ruler.getY()+2,46,ruler.getHeight()-2,Justification::centredLeft);
                lastLabel=x;
            }
        };
        const double width=quartersPerBar*stride;
        const auto first=(int64)std::floor((from-origin)/width);
        const auto end=(int64)std::ceil((to-origin)/width);
        for(auto i=first;i<end;++i) {
            const double barStart=origin+i*width;
            line(barStart,true,firstBar+i*(int64)stride);
            if(stride!=1.)continue;
            const auto firstSub=jmax((int64)1,(int64)std::ceil((from-barStart)/step-1.e-8));
            for(auto sub=firstSub;sub*step<quartersPerBar-1.e-8 && barStart+sub*step<to;++sub)
                line(barStart+sub*step,false,0);
        }
    };
    if(const auto* signatures=grid["signatures"].getArray();signatures&&!signatures->isEmpty()){
        auto it=std::upper_bound(signatures->begin(),signatures->end(),lowBeat,
             [](double beat,const var& row){return beat<(double)row["beat"];});
        if(it!=signatures->begin())--it;
        for(;it!=signatures->end();++it){
            const auto next=std::next(it);
            const double from=it==signatures->begin()?lowBeat:jmax(lowBeat,(double)(*it)["beat"]);
            const double to=next==signatures->end()?highBeat:jmin(highBeat,(double)(*next)["beat"]);
            drawMeter(from,to,(*it)["beat"],(*it)["bar"],(*it)["numerator"],(*it)["denominator"]);
            if(to>=highBeat)break;
        }
    }else drawMeter(lowBeat,highBeat,0.,1,model["meter"][0],model["meter"][1]);
    {
        Graphics::ScopedSaveState clip(g);g.reduceClipRegion(roll);
        const float brightness=float(pitchBrightness.getValue()*.01);
        for(float gain=pitchLayer.getToggleState()?brightness:0.f;gain>0.0001f;gain-=1.f){
            // Composite a fractional last pass so weak pitch traces brighten continuously.
            const auto tint=p.pitch.withMultipliedAlpha(jmin(gain,1.f));
            const bool painted=nativePitch.draw(g,tint,start,length,(float)roll.getX(),(float)roll.getWidth(),rowY(108),h,!pitchImage.isNull());
            if(!painted&&!pitchImage.isNull()){
                const double frame=model["pitch_map"]["frame_seconds"], first=model["pitch_map"]["first_seconds"];
                g.setColour(nativePitch.available()?tint:tint.withMultipliedAlpha(light?.64f:.74f));g.setImageResamplingQuality(Graphics::lowResamplingQuality);
                g.drawImageTransformed(pitchImage,AffineTransform::scale((float)(frame*roll.getWidth()/length),h).translated(xAt(first),rowY(108)),true);
            }else if(auto* cols=model["pitch_preview"].getArray();!painted&&cols&&!cols->isEmpty()){
                const double frame=duration/cols->size();
                const int from=jlimit(0,cols->size()-1,(int)(start/frame)),to=jlimit(from,cols->size()-1,(int)((start+length)/frame));
                for(int c=from;c<=to;++c)if(auto* entries=cols->getReference(c).getArray())for(int j=0;j+1<entries->size();j+=2){
                    int k=(int)entries->getReference(j);if(k<low||k>high)continue;
                    g.setColour(tint.withMultipliedAlpha(jlimit(0,127,(int)entries->getReference(j+1))/127.f));
                    g.fillRect(xAt(c*frame),rowY(k),jmax(1.f,(float)(frame*roll.getWidth()/length)),h);
                }
            }
        }
        if(midiLayer.getToggleState()){
            const auto paintNote=[&](int i,bool chosen){
                auto n=chosen&&gesture!=Gesture::none?editedNote(i):ns.getReference(i);
                auto r=rect(n).reduced(0,.5f);if(!r.intersects(roll.toFloat()))return;
                auto face=n.hasProperty("qq_lock") ? (light?Colour(0xffac87cc):Colour(0xffbc9ae1))
                     : chosen?selectedFace:p.note;
                auto top=face.interpolatedWith(Colours::white,chosen?.48f:.33f);
                auto bottom=face.darker(.12f+.13f*(1.f-(float)n["volume"]));
                g.setColour(Colours::black.withAlpha(light?.23f:.60f));g.fillRoundedRectangle(r.translated(0,1),1.6f);
                g.setGradientFill(ColourGradient(top,r.getX(),r.getY(),bottom,r.getX(),r.getBottom(),false));g.fillRoundedRectangle(r,1.6f);
                g.setColour(chosen?(light?Colour(0xff753400):Colours::white):p.note.darker(.55f));g.drawRoundedRectangle(r,1.6f,chosen?1.7f:1.f);
                if(r.getHeight()>5&&r.getWidth()>5){g.setColour(Colours::white.withAlpha(chosen?.8f:.62f));g.drawHorizontalLine(roundToInt(r.getY()+1),r.getX()+2,r.getRight()-2);}
                g.setColour(ink);
                if(r.getWidth()>22&&h>=9){g.setFont(jlimit(8.f,13.f,h*.78f));g.drawText(MidiMessage::getMidiNoteName((int)n["pitch_midi"],true,true,4),r.toNearestInt(),Justification::centred,false);}
            };
            for(int i=0;i<ns.size();++i)if(!selectedBits[i])paintNote(i,false);
            for(int i=selectedBits.findNextSetBit(0);i>=0;i=selectedBits.findNextSetBit(i+1))paintNote(i,true);
        }
        if(original.getToggleState()){
            g.setColour(light?Colour(0xff165d78):Colour(0xffaee9ff));
            for(const auto& n:*model["original"].getArray()) if(!scope||scope->contains(n)){
                auto r=rect(n).reduced(.5f,1.f);if(r.intersects(roll.toFloat()))g.drawRect(r,1.5f);
            }
        }
        if(preview.isObject()&&gesture==Gesture::draw){g.setColour(p.accent);g.drawRect(rect(preview),2.f);}
        const auto box=marquee;
        if(!box.isEmpty()){g.setColour(p.accent.withAlpha(.13f));g.fillRect(box);g.setColour(p.accent);g.drawRect(box,1.f);}
    }
    paintVelocityLane(g,selectedBits);
    if(playhead>=start&&playhead<=start+length){
        const float x=jlimit((float)roll.getX(),(float)roll.getRight()-1,xAt(playhead));
        g.setColour(Colours::black.withAlpha(.75f));g.drawLine(x+1,(float)wave.getY(),x+1,(float)roll.getBottom(),2);
        g.setColour(light?Colour(0xff713009):Colour(0xffffe2aa));g.drawLine(x,ruler.getY(),x,(float)ruler.getBottom(),1.5f);
        g.drawLine(x,(float)wave.getY(),x,(float)(velocityLane.isEmpty()?roll.getBottom():velocityLane.getBottom()),1.5f);
        Path head;head.addTriangle(x-4,ruler.getY(),x+4,ruler.getY(),x,ruler.getY()+6.f);g.fillPath(head);
    }
    if(playhead>=0&&playhead<=duration){g.setColour(p.text);int x=overviewStrip.getX()+roundToInt(playhead/duration*(overviewStrip.getWidth()-1));g.drawVerticalLine(x,(float)overviewStrip.getY(),(float)overviewStrip.getBottom());}
}
void ScoreView::MidiDrag::mouseDrag(const MouseEvent& e){
    if(started||e.getDistanceFromDragStart()<5||!owner.model.isObject())return;started=true;
    const auto path=owner.model["file"].toString();auto docFile=File::isAbsolutePath(path)?File(path):File();auto folder=docFile.existsAsFile()?docFile.getParentDirectory():File::getSpecialLocation(File::userDocumentsDirectory);
    auto out=folder.getChildFile("MIDI Exports");auto r=out.createDirectory();
    if(r.wasOk()){const auto dest=out.getChildFile((owner.showingReference?String("A Prism MIDI "):String("QQ MIDI "))+File::createLegalFileName(owner.model["revision"].toString())+".mid");
        r=writeMidi(dest,owner.model);if(r.wasOk()&&!DragAndDropContainer::performExternalDragDropOfFiles({dest.getFullPathName()},false,this))r=Result::fail("The system could not start the MIDI drag.");}
    if(r.failed()&&owner.onStatus)owner.onStatus(r.getErrorMessage());
}
}
