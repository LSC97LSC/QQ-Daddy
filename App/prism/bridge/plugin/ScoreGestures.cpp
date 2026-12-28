#include "ScoreView.h"
#include "SelectionHarmony.h"
#include <cmath>
#include <set>
namespace qqscore {
using namespace juce;
ScoreView::~ScoreView(){
   #if JUCE_WINDOWS
    attachHistoryPeer(nullptr);
   #endif

    stopTimer();saveViewport();horizontal.removeListener(this);vertical.removeListener(this);}
void ScoreView::refreshOverviewButton(){
    const bool restoreView=returnView && fittedView==visibleRange();
    overviewButton.setButtonText(restoreView?tr(english,"Restore","恢复"):tr(english,"Overview","全览"));
    overviewButton.setTooltip(restoreView?tr(english,"Restore the previous time and pitch range.","恢复之前的时间和音高范围。")
                                         :tr(english,"Show the entire score.","显示整份谱面。"));
    overviewButton.setEnabled(model.isObject());
}
void ScoreView::changedView(){
    refreshOverviewButton();
    if(model.isObject()){
        horizontal.setRangeLimits(0.,(double)model["duration"],dontSendNotification);
        horizontal.setCurrentRange(start,length,dontSendNotification);
        vertical.setRangeLimits(0,128,dontSendNotification);
        vertical.setCurrentRange(127-high,high-low+1,dontSendNotification);
    }
    repaint();
}
void ScoreView::scrollBarMoved(ScrollBar* bar,double position){
    if(!model.isObject())return;
    if(bar==&horizontal)start=position;
    else {const int rows=high-low;high=jlimit(rows,127,127-roundToInt(position));low=high-rows;}
    changedView();
}
void ScoreView::saveViewport(){
    if(!model.isObject()||!viewSettings)return;
    viewSettings->setValue("showVelocityLane",velocityLaneButton.getToggleState());
    viewSettings->setValue("velocityLaneHeight",laneHeight);
    viewSettings->setValue("waveHeight",waveHeight);viewSettings->setValue("start",start);viewSettings->setValue("span",length);
    viewSettings->setValue("low",low);viewSettings->setValue("high",high);
    viewSettings->setValue("pitchBrightness",pitchBrightness.getValue());
    viewSettings->setValue("pitch",showingReference?previousPitch:pitchLayer.getToggleState());
    viewSettings->setValue("midi",showingReference?previousMidi:midiLayer.getToggleState());viewSettings->setValue("compare",original.getToggleState());
    const bool canReturn = returnView && fittedView == visibleRange();
    viewSettings->setValue("overviewReturn",canReturn);
    if (canReturn) {
        auto [time,span,bottom,top]=*returnView;
        viewSettings->setValue("returnStart",time); viewSettings->setValue("returnSpan",span);
        viewSettings->setValue("returnLow",bottom); viewSettings->setValue("returnHigh",top);
    }
    viewSettings->saveIfNeeded();
}
void ScoreView::restoreViewport(){
    viewSettings=settings("ScoreViews/"+SHA256(model["id"].toString().toStdString().data(),model["id"].toString().getNumBytesAsUTF8()).toHexString());
    velocityLaneButton.setToggleState(viewSettings->getBoolValue("showVelocityLane",true),dontSendNotification);
    laneHeight=jmax(20,viewSettings->getIntValue("velocityLaneHeight",92));
    waveHeight=jlimit(24,320,viewSettings->getIntValue("waveHeight",62));resized();
    const double d=model["duration"];length=jlimit(jmin(.08,d),d,viewSettings->getDoubleValue("span",length));
    start=jlimit(0.,jmax(0.,d-length),viewSettings->getDoubleValue("start",start));
    low=jlimit(0,124,viewSettings->getIntValue("low",low));high=jlimit(low+3,127,viewSettings->getIntValue("high",high));
    returnView.reset();
    if (viewSettings->getBoolValue("overviewReturn",false)) {
        const auto span=jlimit(jmin(.08,d),d,viewSettings->getDoubleValue("returnSpan",length));
        const auto time=jlimit(0.,d-span,viewSettings->getDoubleValue("returnStart",start));
        const int bottom=jlimit(0,124,viewSettings->getIntValue("returnLow",low));
        const int top=jlimit(bottom+3,127,viewSettings->getIntValue("returnHigh",high));
        returnView=VisibleRange{time,span,bottom,top}; fittedView=visibleRange();
    }
    pitchBrightness.setValue(viewSettings->getDoubleValue("pitchBrightness",100.),dontSendNotification);
    refreshPitchBrightnessTip();
    pitchLayer.setToggleState(viewSettings->getBoolValue("pitch",(bool)model["prism_defaults"].getProperty("pitch",false)),dontSendNotification);
    midiLayer.setToggleState(viewSettings->getBoolValue("midi",(bool)model["prism_defaults"].getProperty("midi",true)),dontSendNotification);
    original.setToggleState(viewSettings->getBoolValue("compare",false),dontSendNotification);
}
void ScoreView::fit(){
    if(!model.isObject())return;start=0;length=(double)model["duration"];int lo=127,hi=0;
    for(auto k:{"notes","original"})for(auto& n:*model[k].getArray()){int p=n["pitch_midi"];lo=jmin(lo,p);hi=jmax(hi,p);}
    if(lo>hi){lo=48;hi=72;}low=jlimit(0,110,lo-3);high=jlimit(low+17,127,hi+3);changedView();
}
void ScoreView::toggleOverview(){
    if (returnView && visibleRange()==fittedView) {
        std::tie(start,length,low,high)=*returnView;
        returnView.reset();
        changedView();
        return;
    }
    const auto previous=visibleRange();
    fit();
    fittedView=visibleRange();
    returnView=previous;
    refreshOverviewButton();
}
void ScoreView::zoom(double factor,double centre,double anchor){
    if(!model.isObject())return;double d=model["duration"];
    length=jlimit(jmin(.08,d),d,length*factor);
    start=jlimit(0.,jmax(0.,d-length),centre-length*jlimit(0.,1.,anchor));changedView();
}
void ScoreView::verticalZoom(double factor,float y){
    double a=jlimit(0.,1.,(double)(y-roll.getY())/jmax(1,roll.getHeight()));
    int rows=high-low+1,newRows=jlimit(4,128,roundToInt(rows*factor));
    high=jlimit(newRows-1,127,roundToInt(high+.5-a*rows+a*newRows-.5));low=high-newRows+1;changedView();
}
void ScoreView::pan(double delta){start=jlimit(0.,jmax(0.,(double)model["duration"]-length),start+delta);changedView();}
NoteRange ScoreView::marqueeRange() const {
    const auto bottom=std::nextafter(marquee.getBottom(),marquee.getY());
    return {timeAt(marquee.getX()),timeAt(marquee.getRight()),pitchAt(bottom),pitchAt(marquee.getY())};
}
BigInteger ScoreView::visibleSelection() const {
    const auto& notes=*model["notes"].getArray();
    BigInteger bits;
    for(int i:selection)if(isPositiveAndBelow(i,notes.size()))bits.setBit(i);
    if(gesture==Gesture::select && !marquee.isEmpty()){
        const auto range=marqueeRange();
        // selection is the mouse-down baseline. A plain drag starts with it cleared.
        for(int i=0;i<notes.size();++i)
            if(range.contains(notes.getReference(i)))bits.setBit(i,!bits[i]);
    }
    return bits;
}
void ScoreView::select(int index){selection.clearQuick();selected=index;if(index>=0)selection.add(index);}
BigInteger ScoreView::pitchesInSelection(const BigInteger& indices) const {
    BigInteger pitches;
    if(const auto* notes=model["notes"].getArray())
        for(int i=indices.findNextSetBit(0);i>=0;i=indices.findNextSetBit(i+1))
            pitches.setBit(selectedPitch(notes->getReference(i)));
    return pitches;
}
Rectangle<float> ScoreView::overviewRange()const{
    double d=model["duration"];auto r=overviewStrip.toFloat();if(d<=0)return r;
    const float width = jlimit(jmin(20.f,r.getWidth()), r.getWidth(), (float)(length/d)*r.getWidth());
    const float centre = r.getX() + (float)((start + length*.5)/d)*r.getWidth();
    return {jlimit(r.getX(), r.getRight()-width, centre-width*.5f), r.getY(), width, r.getHeight()};
}
ScoreView::Overview ScoreView::overviewHit(Point<float> p)const{
    if(velocityDivider.contains(p.toInt()))return Overview::velocityHeight;
    if(divider.contains(p.toInt()))return Overview::height;
    if(!overviewStrip.contains(p.toInt()))return Overview::none;
    auto r=overviewRange();auto edge=jmin(7.f,r.getWidth()*.34f);
    if(std::abs(p.x-r.getX())<=edge)return Overview::left;
    if(std::abs(p.x-r.getRight())<=edge)return Overview::right;
    return Overview::move;
}
String ScoreView::getTooltip() {
    if (!hoverHelpEnabled() || gesture!=Gesture::none || overview!=Overview::none) return {};
    const auto pos=getMouseXYRelative();
    if(chordBounds.contains(pos)){
        if(model.isObject() && midiLayer.getToggleState()){
            const auto pitches=pitchesInSelection(visibleSelection());
            if(!pitches.isZero()){
                const auto chord=selectionHarmony(pitches,english);
                auto text=chord.symbol;
                if(chord.omittedFifth.isNotEmpty())text+="  ("+chord.omissionLabel(english)+")";
                return text+"\n"+tr(english,"Selected voices, low to high: ","实际声部（从低到高）：")+selectionVoices(pitches);
            }
        }
        return tr(english,"Select notes to see the chord and its actual voices.",
                         "选中音符可查看和弦名称和实际声部。");
    }
    if (velocityDivider.contains(pos)) return tr(english,"Drag to resize the velocity lane.","上下拖动这条分界线调整力度栏高度。");
    if (velocityLane.contains(pos)) {
        return tr(english,"Click a note column to set velocity (1–127). For a chord, select its note in the roll first.",
                  "在音符柱所在列单击，点击高度就是新力度（1–127）。和弦可先在卷帘里点选要改的音符。");
    }
    if (overviewStrip.contains(pos)) return tr(english,"Overview: drag the highlighted range to pan. Drag either edge to zoom.","整曲全览：拖动亮框左右浏览，拖动两端调整显示范围。");
    if (divider.contains(pos)) return tr(english,"Drag vertically to resize the waveform.","上下拖动分界线调整波形高度。");
    if (wave.contains(pos)||ruler.contains(pos)) return tr(english,"Click to move the project cursor.","单击将工程指针定位到这里。");
    if (keys.contains(pos)) return tr(english,"Keys light up for all selected pitches and follow them while dragging. Shift + wheel scrolls pitches.","选中音符时，对应琴键亮起；拖动时跟随音高。Shift + 滚轮上下浏览音区。");
    if (roll.contains(pos) && model.isObject() && midiLayer.getToggleState()) {
        const int index=noteAt(pos.toFloat());
        if(index>=0){
            if(model["notes"][index].hasProperty("qq_lock"))return tr(english,
                "Editable in every mode. Move, trim or change velocity as usual. Unlock to keep the edited notes in the current mode.",
                "此音符切换模式时保留。可照常移动、改时值或力度；右键解冻会把手改结果保留在当前模式。");
            if(velocityChord(ModifierKeys::getCurrentModifiersRealtime()))
                return tr(english,"Drag up for higher velocity or down for lower velocity.","上下拖动调整力度：往上增大，往下减小。");
            const auto edit=noteGesture(index,float(pos.x));
            if(edit==Gesture::leftEdge || edit==Gesture::rightEdge)
                return (edit==Gesture::leftEdge?tr(english,"Drag to change the start. ","拖动此端调整音头。"):tr(english,"Drag to change the end. ","拖动此端调整音尾。"))
                    +tr(english,"Edges snap to the grid. Hold Shift or Ctrl to trim freely.","默认吸附当前网格，按住 Shift 或 Ctrl 可自由微调。");
            return tr(english,"Click to select and audition. Ctrl-click or Shift-click a note to add or remove it from the selection. Drag to move on the grid. Hold Shift or Ctrl to move freely. Ctrl+Shift-drag vertically for velocity.\nCtrl+C / X: copy / cut. Ctrl+V: paste at the playhead (Mac: Cmd). Right-click to lock notes across modes.\nUp/Down: one semitone. Shift+Up/Down: one octave. Ctrl+D (Mac: Cmd+D): duplicate after the selection.\nRight-click: split at the pointer, merge matching pitches, Q snaps starts, W fills cells, E trims an overlapping tail to the actual start of the next selected note of the same pitch.",
                       "单击选中并试听。Ctrl 或 Shift 加单击可逐个加选，再点已选音符可取消选中。拖动默认对齐网格，按住 Ctrl 或 Shift 可自由移动。Ctrl+Shift 上下拖动改力度。\nCtrl+C / X 复制或剪切，Ctrl+V 粘贴到播放指针（Mac 用 Cmd）。右键可跨模式锁定音符。\n↑／↓ 移半音，Shift+↑／↓ 移八度。Ctrl+D（Mac 用 Cmd+D）在选区末尾复制整组。\n右击可在指针处剪开、合并同音高音符，Q 对齐音头，W 填满网格，E 将前音尾截到后音的实际起点，保留节奏偏移。");
        }
    }
    return tr(english,"Click empty space to seek. Click Overview to fit, then Restore to return.\nWheel pans time. Ctrl + wheel zooms time. Shift + wheel scrolls pitches.\nDrag to select. Ctrl-drag or Shift-drag from empty space to toggle the notes inside the box. Alt-click or double-click empty space: write one cell on the current grid. Q snaps starts. W fills cells. E trims an overlapping tail to the actual start of the next selected note of the same pitch.",
        "点空白处定位，点「全览」查看整份谱面，点「恢复」返回。\n滚轮左右浏览，Ctrl + 滚轮水平缩放，Shift + 滚轮上下浏览。\n从空白处拖动框选。按住 Ctrl 或 Shift 框选，框内音符逐个反选，框外维持原状。Alt 单击或双击空白处写入当前网格的一格，拖动可延长。Q 对齐起点，W 填格，E 剪去同音高重叠的音尾。")
        + (help.getClickingTogglesState()
            ? tr(english, "\nCtrl+Shift+wheel zooms pitch. Ctrl+Shift-drag pans. Ctrl+Alt-drag zooms a box. Esc clears the range.",
                          "\nCtrl+Shift+滚轮缩放音高，Ctrl+Shift+拖动平移，Ctrl+Alt+拖动放大框选区域。Esc 清除选区。")
            : tr(english, " ? shows all shortcuts.", "「?」查看全部快捷键。"));
}
int ScoreView::noteAt(Point<float> pos) const {
    if(!model.isObject() || !midiLayer.getToggleState() || !roll.contains(pos.toInt()))return -1;
    const auto& notes=*model["notes"].getArray();
    int nearby=-1;
    for(int i=notes.size();--i>=0;){
        auto bounds=rect(notes.getReference(i));
        if(bounds.contains(pos))return i;
        if(nearby<0 && bounds.expanded(1.f).contains(pos))nearby=i;
    }
    return nearby;
}
ScoreView::Gesture ScoreView::noteGesture(int index,float x) const {
    if(index<0)return Gesture::none;
    const auto bounds=rect(model["notes"][index]);
    const float edge=jmin(7.f,bounds.getWidth()*.23f);
    if(x<=bounds.getX()+edge)return Gesture::leftEdge;
    if(x>=bounds.getRight()-edge)return Gesture::rightEdge;
    return Gesture::move;
}
void ScoreView::mouseEnter(const MouseEvent& e){mouseMove(e);}
void ScoreView::mouseMove(const MouseEvent& e){
    hoverPoint=e.position;
    updateNoteCursor(e.position,e.mods);
}
void ScoreView::mouseExit(const MouseEvent&){
    hoverPoint.reset();
    if(gesture!=Gesture::velocityEdit)setMouseCursor(MouseCursor::NormalCursor);
}
void ScoreView::modifierKeysChanged(const ModifierKeys& mods){
    if(hoverPoint)updateNoteCursor(*hoverPoint,mods);
    Component::modifierKeysChanged(mods);
}
var ScoreView::drawnNote(double anchor,double cursor,int pitch) const {
    const double duration=model["duration"];
    const double rawStart=jlimit(0.,duration,jmin(anchor,cursor));
    double start=gridSeconds(rawStart);
    if(start<0.)start=gridSeconds(0.,GridPoint::next);
    double oneCell=gridSeconds(start,GridPoint::next);
    if(oneCell>duration+1.e-9){
        const double lastLine=gridSeconds(duration,GridPoint::floor);
        const double previous=gridSeconds(lastLine,GridPoint::previous);
        if(previous>=-1.e-9){start=previous;oneCell=lastLine;}
        else {start=0.;oneCell=duration;}
    }
    start=jmax(0.,start);
    const double end=anchor==cursor?jmin(duration,oneCell)
        :jmin(duration,jmax(oneCell,gridSeconds(jlimit(0.,duration,jmax(anchor,cursor)))));
    return note(start,end,pitch,.75);
}
void ScoreView::requestSeek(float x){
    if(onSeek)onSeek(jlimit(0.,(double)model["duration"],timeAt(x)));
}
void ScoreView::previewNote(int pitch, float velocityValue){
    if(pitch == lastPreviewPitch)return;
    lastPreviewPitch = pitch;
    if(onPreviewNote)onPreviewNote(pitch, velocityValue, Decibels::decibelsToGain((float)pianoDb,-60.f));
}
void ScoreView::mouseDown(const MouseEvent& e){
    lastPreviewPitch = -1;
    clickToSeek=false;dragged=false;freeTrim=false;deselectOnClick=false;
    if(!model.isObject())return;grabKeyboardFocus();down=e.position;preview=var();marquee={};gesture=Gesture::none;
    timeDelta=0;pitchDelta=velocityDelta=0;dragRevision=model["revision"].toString();overview=overviewHit(e.position);
    if(overview!=Overview::none){
        initialStart=start;initialSpan=length;oldWaveHeight=wave.getHeight();initialLaneHeight=velocityLane.getHeight();return;
    }
    if(velocityLane.contains(e.getPosition())){
        if(e.mods.isLeftButtonDown() && midiLayer.getToggleState())
            setLaneVelocity(e.position);
        return;
    }
    if(ruler.contains(e.getPosition())||wave.contains(e.getPosition())){if(e.mods.isLeftButtonDown())requestSeek(down.x);return;}
    if(!roll.contains(e.getPosition()))return;
    const int hit=noteAt(down);
    const bool extendSelection=e.mods.isLeftButtonDown() && !e.mods.isRightButtonDown() && !e.mods.isAltDown()
                               && (e.mods.isCtrlDown() || e.mods.isShiftDown() || e.mods.isCommandDown());
    // macOS also treats Control + left-click as a context click.
    if(e.mods.isPopupMenu() && !extendSelection){
        auto menu=createNoteMenu(down);
        if(menu.getNumItems()>0)menu.showMenuAsync(PopupMenu::Options().withTargetComponent(this)
            .withTargetScreenArea(Rectangle<int>(1,1).withPosition(localPointToGlobal(e.getPosition()))).withDeletionCheck(*this));
        return;
    }
    if(e.mods.isCommandDown()&&e.mods.isAltDown()){gesture=Gesture::region;return;}
    const auto& notes=*model["notes"].getArray();
    if(velocityChord(e.mods)&&e.mods.isLeftButtonDown()&&hit>=0){
        if(!selection.contains(hit))select(hit);
        selected=hit;gesture=Gesture::velocityEdit;updateNoteCursor(e.position,e.mods);feedback();
        previewNote(notes[hit]["pitch_midi"],notes[hit]["volume"]);repaint();return;
    }
    if(((e.mods.isCtrlDown()||e.mods.isCommandDown())&&e.mods.isShiftDown())||e.mods.isMiddleButtonDown()){
        initialStart=start;initialHigh=high;initialLow=low;gesture=Gesture::pan;return;
    }
    const bool plainClick=e.mods.isLeftButtonDown()&&!e.mods.isAnyModifierKeyDown()&&e.getNumberOfClicks()==1;
    clickToSeek=plainClick && hit<0;
    if(plainClick)scope.reset();
    if(!midiLayer.getToggleState()&&!original.getToggleState()){feedback();repaint();return;}
    if(e.mods.isAltDown()&&midiLayer.getToggleState()){gesture=Gesture::draw;
        preview=drawnNote(timeAt(down.x),timeAt(down.x),pitchAt(down.y));previewNote(pitchAt(down.y),.75f);repaint(roll);return;}
    if(hit>=0 && e.mods.isLeftButtonDown())previewNote(notes[hit]["pitch_midi"],notes[hit]["volume"]);
    const auto edit=noteGesture(hit,down.x);
    if(hit<0){if(!extendSelection)select(-1);gesture=Gesture::select;}
    else{
        if(extendSelection){
            deselectOnClick=selection.contains(hit);
            selection.addIfNotAlreadyThere(hit);
        }else if(!selection.contains(hit))select(hit);
        selected=hit;
        gesture=edit;
        if(gesture==Gesture::move){
            minMove=-double(model["duration"]);maxMove=double(model["duration"]);
            for(int i:selection){
                minMove=jmax(minMove,-double(notes[i]["start_s"]));
                maxMove=jmin(maxMove,double(model["duration"])-double(notes[i]["end_s"]));
            }
        }
    }
    feedback();repaint();
}
int ScoreView::selectedPitch(const var& n) const {
    const int pitch=n["pitch_midi"];
    return gesture==Gesture::move?jlimit(0,127,pitch+pitchDelta):pitch;
}
var ScoreView::editedNote(int i)const{
    const auto n=model["notes"][i];double t=n["start_s"],e=n["end_s"],d=model["duration"];
    if(gesture==Gesture::velocityEdit){
        if(velocityDelta==0)return n;
        auto adjusted=n.clone();
        adjusted.getDynamicObject()->setProperty("volume",jlimit(1,127,roundToInt(double(n["volume"])*127)+velocityDelta)/127.);
        return adjusted;
    }
    if(gesture==Gesture::move){
        const double delta=jlimit(-t,jmax(0.,d-e),timeDelta);
        auto moved=n.clone();
        moved.getDynamicObject()->setProperty("start_s",t+delta);
        moved.getDynamicObject()->setProperty("end_s",e+delta);
        moved.getDynamicObject()->setProperty("pitch_midi",selectedPitch(n));
        return moved;
    }
    if((gesture==Gesture::leftEdge||gesture==Gesture::rightEdge) && dragged){
        const bool left=gesture==Gesture::leftEdge;
        double target=jlimit(0.,d,(left?t:e)+timeDelta);
        if(!freeTrim){
            target=gridSeconds(target);
            if(left && target>=e)target=gridSeconds(e,GridPoint::previous);
            if(!left && target<=t)target=gridSeconds(t,GridPoint::next);
        }
        auto adjusted=n.clone();
        if(left)adjusted.getDynamicObject()->setProperty("start_s",jlimit(0.,jmax(0.,e-.001),target));
        else adjusted.getDynamicObject()->setProperty("end_s",jlimit(jmin(t+.001,d),d,target));
        return adjusted;
    }
    return n;
}
void ScoreView::mouseDrag(const MouseEvent& e){
    if(!model.isObject()||dragRevision!=model["revision"].toString())return;
    freeTrim=e.mods.isShiftDown()||e.mods.isCtrlDown()||e.mods.isCommandDown();
    if(e.getDistanceFromDragStart()>=3)dragged=true;
    double d=model["duration"];
    if(overview==Overview::velocityHeight){
        laneHeight=jlimit(20,jmax(20,maxLaneHeight),initialLaneHeight+roundToInt(down.y-e.position.y));
        resized();return;
    }
    if(overview!=Overview::none){
        double dt=(e.position.x-down.x)*d/jmax(1,overviewStrip.getWidth());double end=initialStart+initialSpan;
        if(overview==Overview::height){waveHeight=jlimit(24,320,oldWaveHeight+roundToInt(e.position.y-down.y));resized();}
        else if(overview==Overview::left){start=jlimit(0.,jmax(0.,end-jmin(.08,d)),initialStart+dt);length=end-start;}
        else if(overview==Overview::right){start=initialStart;length=jlimit(jmin(.08,d-start),d-start,initialSpan+dt);}
        else start=jlimit(0.,jmax(0.,d-length),initialStart+dt);
        changedView();return;
    }
    if(e.getDistanceFromDragStart()<3)return;
    timeDelta=(e.position.x-down.x)*length/jmax(1,roll.getWidth());
    pitchDelta=pitchAt(e.position.y)-pitchAt(down.y);
    if(gesture==Gesture::velocityEdit && selected>=0){
        velocityDelta=roundToInt((down.y-e.position.y)*.75f);
        const int value=roundToInt(double(editedNote(selected)["volume"])*127);
        velocity.setValue(value,dontSendNotification);
        info.setText(tr(english,"Velocity ","力度 ")+String(value),dontSendNotification);
        repaint(roll.getUnion(velocityLane));return;
    }
    if(gesture==Gesture::move && selected>=0){
        if(!freeTrim && std::abs(timeDelta)>1.e-10){
            const double anchor=model["notes"][selected]["start_s"];
            const double desired=anchor+timeDelta;
            double snapped=gridSeconds(desired);
            if(snapped>anchor+maxMove+1.e-9)snapped=gridSeconds(anchor+maxMove,GridPoint::floor);
            if(snapped<anchor+minMove-1.e-9)snapped=gridSeconds(anchor+minMove,GridPoint::next);
            timeDelta=snapped-anchor;
        }
        timeDelta=jlimit(minMove,jmax(minMove,maxMove),timeDelta);
        const auto n=editedNote(selected);
        previewNote(n["pitch_midi"],n["volume"]);
    }
    if(gesture==Gesture::pan){
        start=jlimit(0.,jmax(0.,d-length),initialStart-timeDelta);
        int delta=jlimit(-initialLow,127-initialHigh,roundToInt((e.position.y-down.y)*(initialHigh-initialLow+1)/jmax(1,roll.getHeight())));
        low=initialLow+delta;high=initialHigh+delta;changedView();return;
    }
    if(gesture==Gesture::region||gesture==Gesture::select)marquee=Rectangle<float>(down,e.position).getIntersection(roll.toFloat());
    if(gesture==Gesture::draw){
        preview=drawnNote(timeAt(down.x),timeAt(e.position.x),pitchAt(down.y));
        previewNote(preview["pitch_midi"],preview["volume"]);
    }
    if(gesture==Gesture::move || gesture==Gesture::select){repaint(keys);repaint(chordBounds);}
    if(gesture!=Gesture::none)repaint(roll.getUnion(velocityLane));
}
void ScoreView::mouseUp(const MouseEvent& e){
    if(overview!=Overview::none){
        if(overview==Overview::move&&!dragged&&model.isObject()){
            double t=jlimit(0.,(double)model["duration"],(e.x-overviewStrip.getX())*(double)model["duration"]/jmax(1,overviewStrip.getWidth()));
            if(onSeek)onSeek(t);
            if(t<start||t>start+length)zoom(1,t);
        }
        if(overview==Overview::velocityHeight)saveViewport();
        overview=Overview::none;updateNoteCursor(e.position,e.mods);return;
    }
    if(!model.isObject()||dragRevision!=model["revision"].toString()){gesture=Gesture::none;marquee={};repaint();return;}
    if((gesture==Gesture::region||gesture==Gesture::select) && (dragged||e.getDistanceFromDragStart()>=3)){
        dragged=true;marquee=Rectangle<float>(down,e.position).getIntersection(roll.toFloat());
    }
    if(deselectOnClick && !dragged && e.getDistanceFromDragStart()<3 && selected>=0){selection.removeFirstMatchingValue(selected);selected=selection.isEmpty()?-1:selection.getLast();}
    deselectOnClick=false;
    if(clickToSeek&&!dragged&&roll.contains(e.getPosition()))requestSeek(down.x);
    clickToSeek=false;
    if(gesture==Gesture::region&&marquee.getWidth()>4&&marquee.getHeight()>4){
        double t=timeAt(marquee.getX()),span=timeAt(marquee.getRight())-t;int lo=pitchAt(marquee.getBottom()),hi=pitchAt(marquee.getY());
        low=jlimit(0,124,lo);high=jlimit(low+3,127,hi);zoom(span/length,t,0);
    }else if(gesture==Gesture::select&&dragged&& !marquee.isEmpty()){
        scope=marqueeRange();
        const auto finalSelection=visibleSelection();
        selection.clearQuick();
        for(int i=finalSelection.findNextSetBit(0);i>=0;i=finalSelection.findNextSetBit(i+1))selection.add(i);
        selected=selection.isEmpty()?-1:selection.getLast();
    }else if(gesture==Gesture::draw&&preview.isObject()){
        auto c=copyForNoteEdit(model);c["notes"].getArray()->add(preview);const Array<int> drawn{c["notes"].size()-1};commit(c,NoteEdit::edit,&drawn);
    }else if(((gesture==Gesture::velocityEdit&&velocityDelta!=0)||gesture==Gesture::move||gesture==Gesture::leftEdge||gesture==Gesture::rightEdge)&&e.getDistanceFromDragStart()>=3){
        auto c=copyForNoteEdit(model);for(auto i:selection)c["notes"].getArray()->set(i,editedNote(i));commit(c);
    }
    gesture=Gesture::none;preview=var();marquee={};updateNoteCursor(e.position,e.mods);feedback();repaint();
}
void ScoreView::mouseDoubleClick(const MouseEvent& e){
    if(!e.mods.isLeftButtonDown()||e.mods.isPopupMenu()||!model.isObject()||!roll.contains(e.getPosition())||selected>=0||!midiLayer.getToggleState()||e.mods.isAnyModifierKeyDown()||noteAt(e.position)>=0)return;
    const double time=timeAt(e.position.x);auto c=copyForNoteEdit(model);
    previewNote(pitchAt(e.position.y),.75f);
    c["notes"].getArray()->add(drawnNote(time,time,pitchAt(e.position.y)));
    const Array<int> drawn{c["notes"].size()-1};
    commit(c,NoteEdit::edit,&drawn);
}
namespace {
enum NoteMenuCommand { splitNote=1, mergeNotes, snapStart, fillCells, trimOverlap, toggleLock };
struct OverlappingPair { int earlier, later; };
std::vector<OverlappingPair> selectedOverlaps(const Array<var>& notes,const Array<int>& selected){
    std::array<std::vector<int>,128> byPitch;
    for(int i:selected)
        if(isPositiveAndBelow(i,notes.size()))
            byPitch[int(notes.getReference(i)["pitch_midi"])].push_back(i);
    std::vector<OverlappingPair> overlaps;
    auto onset=[&](int i){return double(notes.getReference(i)["start_s"]);};
    for(auto& group:byPitch){
        std::sort(group.begin(),group.end(),[&](int a,int b){return onset(a)<onset(b);});
        for(size_t begin=0;begin<group.size();){
            size_t next=begin+1;
            while(next<group.size() && onset(group[next])==onset(group[begin]))++next;
            if(next==group.size())break;
            const int later=group[next];
            for(size_t j=begin;j<next;++j)
                if(double(notes.getReference(group[j])["end_s"])>onset(later))
                    overlaps.push_back({group[j],later});
            begin=next;
        }
    }
    return overlaps;
}
}
PopupMenu ScoreView::createNoteMenu(Point<float> pos){
    PopupMenu menu;
    const int hit=noteAt(pos);
    if(hit<0)return menu;
    if(!selection.contains(hit))select(hit);
    selected=hit;
    feedback();
    repaint(roll.getUnion(keys));
    const auto& notes=*model["notes"].getArray();
    const double cut=timeAt(pos.x);
    const auto& clicked=notes.getReference(hit);
    const bool canSplit=selection.size()==1 && cut>double(clicked["start_s"]) && cut<double(clicked["end_s"]);
    std::array<bool,128> pitches{};
    bool repeated=false, allLocked=true;
    for(int index:selection){
        const bool locked=notes.getReference(index).hasProperty("qq_lock");
        allLocked&=locked;
        const int pitch=notes.getReference(index)["pitch_midi"];
        if(pitches[pitch])repeated=true;
        pitches[pitch]=true;
    }
    menu.setLookAndFeel(&skin);
    Component::SafePointer<ScoreView> view(this);
    const auto indices=std::make_shared<const Array<int>>(selection);
    auto dispatch=[view,cut,indices,fromReference=showingReference,revision=model["revision"].toString(),id=model["id"].toString(),track=monitorContext](int command){
        if(view && view->showingReference==fromReference && view->midiLayer.getToggleState() && view->model["id"].toString()==id
           && view->model["revision"].toString()==revision && view->monitorContext==track && view->selection==*indices)
            view->editFromNoteMenu(command,cut);
    };
    auto add=[&](int command,const char* en,const char* zh,bool enabled,const String& key={}){
        PopupMenu::Item item(tr(english,en,zh));
        item.itemID=command;item.isEnabled=enabled;item.shortcutKeyDescription=key;
        item.action=[dispatch,command]{dispatch(command);};
        menu.addItem(std::move(item));
    };
    add(splitNote,"Split at pointer","在鼠标位置剪开",canSplit);
    add(mergeNotes,"Merge notes of the same pitch","合并同音高音符",repeated);
    menu.addSeparator();
    add(toggleLock,allLocked?"Unfreeze and keep in this mode":"Freeze across modes",
        allLocked?"解冻并保留在当前模式":"跨模式冻结选中音符",true);
    menu.addSeparator();
    add(snapStart,"Snap starts to grid","音头对齐网格",true,"Q");
    add(fillCells,"Fill grid cells","填满网格",true,"W");
    add(trimOverlap,"Trim overlap to next note start","剪重叠至后音起点",repeated && !selectedOverlaps(notes,selection).empty(),"E");
    return menu;
}
void ScoreView::editFromNoteMenu(int command,double cut){
    if(command==toggleLock){toggleSelectedLocks();return;}
    if(command==trimOverlap){trimSelectedOverlaps();return;}
    if(command==snapStart || command==fillCells){
        keyPressed(KeyPress(command==snapStart?'Q':'W'));
        return;
    }
    auto next=copyForNoteEdit(model);
    auto& notes=*next["notes"].getArray();
    Array<int> resultSelection;
    if(command==splitNote && selection.size()==1){
        const int index=selection[0];
        auto& left=notes.getReference(index);
        if(cut<=double(left["start_s"]) || cut>=double(left["end_s"]))return;
        auto right=left.clone();
        left.getDynamicObject()->setProperty("end_s",cut);
        right.getDynamicObject()->setProperty("start_s",cut);
        notes.insert(index+1,right);
        resultSelection.add(index);resultSelection.add(index+1);
    }else if(command==mergeNotes){
        // Keep the first onset's velocity and the latest end for each selected pitch.
        std::array<int,128> first;first.fill(-1);
        std::array<double,128> ends{};
        std::vector<bool> picked(size_t(notes.size()),false);
        for(int index:selection){
            const auto& n=notes.getReference(index);
            const int p=n["pitch_midi"];
            if(first[p]<0 || double(n["start_s"])<double(notes.getReference(first[p])["start_s"])
                || (double(n["start_s"])==double(notes.getReference(first[p])["start_s"]) && index<first[p]))
                first[p]=index;
            ends[p]=jmax(ends[p],double(n["end_s"]));
            picked[size_t(index)]=true;
        }
        Array<var> kept;
        for(int i=0;i<notes.size();++i){
            auto n=notes.getReference(i);
            if(picked[size_t(i)]){
                const int p=n["pitch_midi"];
                if(i!=first[p])continue;
                n.getDynamicObject()->setProperty("end_s",ends[p]);
                resultSelection.add(kept.size());
            }
            kept.add(n);
        }
        if(kept.size()==notes.size())return;
        notes.swapWith(kept);
    }else return;
    if(commit(next,NoteEdit::edit,&resultSelection))scope.reset();
}
void ScoreView::toggleSelectedLocks() {
    if (!hasEditableSelection()) return;
    const auto next=toggleNoteProtection(editable,model["notes"],selection,showingReference);
    if(commitRaw(next,NoteEdit::edit)){
        scope.reset();previousIndices.clearQuick();previousSelection=-1;
        feedback();repaint();
    }
}
void ScoreView::transposeSelected(int semitones){
    for(int i:selection){
        const int pitch=model["notes"][i]["pitch_midi"];
        if(!isPositiveAndBelow(pitch+semitones,128))return;
    }
    auto next=copyForNoteEdit(model);
    for(int i:selection){
        auto& n=next["notes"].getArray()->getReference(i);
        n.getDynamicObject()->setProperty("pitch_midi",int(n["pitch_midi"])+semitones);
    }
    if(commit(next) && isPositiveAndBelow(selected,model["notes"].size())){
        const auto& sounded = model["notes"][selected];
        lastPreviewPitch = -1;
        previewNote(sounded["pitch_midi"],sounded["volume"]);
    }
}
namespace {
// All score windows in this host share one note clipboard. The DAW keeps its own clipboard.
struct CopiedNote { var data; double startBeat, endBeat; };
std::vector<CopiedNote> noteClipboard;
}
bool ScoreView::copySelectedNotes(bool cut) {
    if (!hasEditableSelection()) return false;
    double first = std::numeric_limits<double>::max();
    for (int i : selection) first = jmin(first, double(model["notes"][i]["start_s"]));
    const double origin = secondsToBeat(model, first);
    std::vector<CopiedNote> copied;
    copied.reserve(size_t(selection.size()));
    for (int i : selection) {
        auto n = model["notes"][i].clone();
        for (auto field : {"qq_lock","bar_from","bar_to","qq_local"}) n.getDynamicObject()->removeProperty(field);
        copied.push_back({n, secondsToBeat(model,n["start_s"])-origin, secondsToBeat(model,n["end_s"])-origin});
    }
    if (!cut || erase()) noteClipboard.swap(copied);
    return true;
}
bool ScoreView::pasteNotes() {
    if (!model.isObject() || !midiLayer.getToggleState() || noteClipboard.empty()) return false;
    const double duration = model["duration"];
    const double origin = secondsToBeat(model, playhead < 0 ? 0. : playhead);
    auto next = copyForNoteEdit(model);
    auto& notes = *next["notes"].getArray();
    Array<int> pasted;
    for (const auto& item : noteClipboard) {
        const double begin = beatToSeconds(model, origin + item.startBeat);
        const double end = beatToSeconds(model, origin + item.endBeat);
        if (begin < -1.e-8 || end > duration+1.e-8 || notes.size() >= 120000) {
            if (onStatus) onStatus(tr(english,"The complete selection must fit in this event.","片段内空间不足，无法粘贴整组选中的音符。"));
            return true;
        }
        auto n = item.data.clone();
        n.getDynamicObject()->setProperty("start_s",jmax(0.,begin));
        n.getDynamicObject()->setProperty("end_s",jmin(duration,end));
        pasted.add(notes.size()); notes.add(n);
    }
    if(commit(next,NoteEdit::edit,&pasted))scope.reset();
    return true;
}
void ScoreView::duplicateSelected(){
    double first=model["duration"],last=0.;
    for(int i:selection){
        const auto n=model["notes"][i];
        first=jmin(first,double(n["start_s"]));last=jmax(last,double(n["end_s"]));
    }
    const double offset=secondsToBeat(model,last)-secondsToBeat(model,first);
    const double duration=model["duration"];
    if(beatToSeconds(model,secondsToBeat(model,last)+offset)>duration+1.e-8){
        if(onStatus)onStatus(tr(english,"Not enough space before the end of this event.","片段末尾没有足够空间容纳整组选中音符。"));
        return;
    }
    auto next=copyForNoteEdit(model);
    auto& notes=*next["notes"].getArray();
    Array<int> copies;
    for(int i:selection){
        auto n=notes.getReference(i).clone();
        n.getDynamicObject()->removeProperty("qq_lock");
        for(auto key:{"start_s","end_s"})
            n.getDynamicObject()->setProperty(key,jmin(duration,beatToSeconds(model,secondsToBeat(model,double(n[key]))+offset)));
        copies.add(notes.size());notes.add(n);
    }
    if(commit(next,NoteEdit::edit,&copies))scope.reset();
}
void ScoreView::trimSelectedOverlaps(){
    if(!model.isObject() || selection.size()<2 || !midiLayer.getToggleState())return;
    const auto& notes=*model["notes"].getArray();
    const auto overlaps=selectedOverlaps(notes,selection);
    if(overlaps.empty())return;
    auto next=copyForNoteEdit(model);
    for(const auto& pair:overlaps){
        const auto& actualStart=notes.getReference(pair.later)["start_s"];
        next["notes"].getArray()->getReference(pair.earlier).getDynamicObject()->setProperty("end_s",actualStart);
    }
    commit(next);
}
bool ScoreView::erase(){
    if(!model.isObject()||selection.isEmpty()||!midiLayer.getToggleState())return false;
    auto c=copyForNoteEdit(model);auto indices=selection;indices.sort();for(int i=indices.size();--i>=0;)c["notes"].getArray()->remove(indices[i]);
    if(!commit(c))return false;
    select(-1);scope.reset();feedback();repaint();return true;
}
bool ScoreView::commit(var data, NoteEdit action,const Array<int>* desiredSelection){
    const auto requested=desiredSelection?*desiredSelection:selection;
    const int primary=desiredSelection?requested.getLast():selected;
    const auto raw=applyVisibleNoteEdit(editable,data["notes"],showingReference);
    if(!commitRaw(raw,action))return false;
    selection=requested;
    selection.removeIf([&](int i){return !isPositiveAndBelow(i,model["notes"].size());});
    selected=selection.contains(primary)?primary:(selection.isEmpty()?-1:selection.getLast());
    if(editable["locked_notes"].isArray()){previousIndices.clearQuick();previousSelection=-1;}
    feedback();repaint();
    return true;
}
bool ScoreView::commitRaw(var data, NoteEdit action) {
    if((!onDocumentNoteEdit && !onCommit) || !activeStack().canApply(action)) return false;
    const auto before = editable;
    const auto key=showingReference?prismEditKey(before):String{};
    const auto previous = before["revision"].toString();
    data.getDynamicObject()->setProperty("revision",Uuid().toDashedString());
    auto result = onDocumentNoteEdit ? onDocumentNoteEdit(data, previous, action,showingReference) : onCommit(data, previous);
    if(result.failed()){if(onStatus)onStatus(result.getErrorMessage());feedback();repaint();return false;}
    if(!onDocumentNoteEdit) localHistory.advance(action,before,data,key,showingReference?prismNotes(before):var{});
    ScopedValueSetter<bool> local(localCommit,true);show(std::move(data));return true;
}
void ScoreView::history(bool redo){
    const auto action = redo ? NoteEdit::redo : NoteEdit::undo;
    if(!model.isObject() || !activeStack().canApply(action)) return;
    const auto state=redo?activeStack().redo.back():activeStack().undo.back();
    const auto notes=state.getDynamicObject()?state["notes"]:state;
    auto next=showingReference?withPrismNotes(editable,notes):copyForNoteEdit(editable);
    if(!showingReference)next.getDynamicObject()->setProperty("notes",notes);
    if(state.getDynamicObject()) {
        if(state["locks"].isArray())next.getDynamicObject()->setProperty("locked_notes",state["locks"]);
        else next.getDynamicObject()->removeProperty("locked_notes");
    }
    if(commitRaw(next,action)){
        select(-1);
        if(state.getDynamicObject()){previousIndices.clear();previousSelection=-1;scope.reset();}
        feedback();repaint();
    }
}
void ScoreView::mouseWheelMove(const MouseEvent& e,const MouseWheelDetails& w){
    if(!model.isObject()||roll.isEmpty())return;
    double delta=std::abs(w.deltaX)>std::abs(w.deltaY)?w.deltaX:w.deltaY;if(delta==0)return;
    double factor=std::exp(-1.8*jlimit(-1.,1.,delta));
    const bool control=e.mods.isCtrlDown() || e.mods.isCommandDown();
    if(control&&e.mods.isShiftDown())verticalZoom(factor,e.position.y);
    else if(e.mods.isShiftDown()){
        pitchScrollRemainder+=delta*jmax(6.,(high-low+1)*.55);
        const int steps=static_cast<int>(pitchScrollRemainder);
        pitchScrollRemainder-=steps;
        const int move=jlimit(-low,127-high,steps);low+=move;high+=move;changedView();
    }else if(!control)pan(-delta*.65*length);
    else {
        const float x=jlimit((float)roll.getX(),(float)roll.getRight(),e.position.x);
        zoom(factor,timeAt(x),(x-roll.getX())/roll.getWidth());
    }
}
void ScoreView::mouseMagnify(const MouseEvent& e,float factor){
    if(model.isObject()&&factor>0&&!roll.isEmpty())zoom(1./factor,timeAt(e.position.x),(e.position.x-roll.getX())/roll.getWidth());
}
bool ScoreView::keyPressed(const KeyPress& k){
    const int key=k.getKeyCode(); auto mods=k.getModifiers();
    if (key=='?' || key==KeyPress::F1Key) {
        if (help.getClickingTogglesState()) {
            help.setToggleState(!help.getToggleState(), sendNotificationSync);
            return true;
        }
        if (model.isObject()) { shortcuts(); return true; }
    }
    if(!model.isObject())return false;
    // Native VST3 peers pass unhandled keys to the host and its active key map.
    if (mods.getRawFlags() == ModifierKeys::commandModifier) {
        if (key == 'C' || key == 'X') return copySelectedNotes(key == 'X');
        if (key == 'V') return pasteNotes();
    }
    if(key==KeyPress::deleteKey||key==KeyPress::backspaceKey){erase();return true;}
    if(key==KeyPress::spaceKey&&onPlay){onPlay();return true;}
    const bool editableSelection=hasEditableSelection();
    if((key==KeyPress::upKey || key==KeyPress::downKey) && (mods.getRawFlags() & ~ModifierKeys::shiftModifier)==0){
        if(!editableSelection)return false;
        transposeSelected((key==KeyPress::upKey?1:-1)*(mods.isShiftDown()?12:1));
        return true;
    }
    if(key=='D' && mods.getRawFlags()==ModifierKeys::commandModifier && editableSelection){
        duplicateSelected();return true;
    }
    if(mods.isCommandDown()){
        if(key=='Z'||key=='Y'){history(key=='Y'||mods.isShiftDown());return true;}
        if(key=='A'&&midiLayer.getToggleState()){selection.clearQuick();for(int i=0;i<model["notes"].size();++i)selection.add(i);selected=selection.isEmpty()?-1:0;feedback();repaint();return true;}
        return false;
    }
    if(key==KeyPress::escapeKey){scope.reset();select(-1);preview=var();gesture=Gesture::none;clickToSeek=false;marquee={};feedback();repaint();return true;}
    if(key=='E'&&!mods.isAnyModifierKeyDown()){trimSelectedOverlaps();return true;}
    if((key=='Q'||key=='W')&&!mods.isAnyModifierKeyDown()&&!selection.isEmpty()&&midiLayer.getToggleState()){
        const double duration=model["duration"];
        auto next=copyForNoteEdit(model);
        bool changed=false;
        for(int index:selection){
            auto& n=next["notes"].getArray()->getReference(index);
            const double start=n["start_s"],end=n["end_s"];
            if(key=='W'){
                const double phase=model["project_grid"].getProperty("quarter_at_source_zero",0.);
                const double beginBeat=phase+secondsToBeat(model,start);
                const double endBeat=phase+secondsToBeat(model,end);
                double first=snappedBeat(beginBeat);
                double minEnd=snappedBeat(first,GridPoint::next);
                const double clipEndBeat=phase+secondsToBeat(model,duration);
                if(minEnd>clipEndBeat+1.e-9){
                    const double previous=snappedBeat(first,GridPoint::previous);
                    if(previous>=phase-1.e-9){minEnd=first;first=previous;}
                }
                const double targetBeat=jmax(minEnd,snappedBeat(endBeat));
                const double leftTime=jlimit(0.,duration,beatToSeconds(model,first-phase));
                const double rightTime=jlimit(0.,duration,beatToSeconds(model,targetBeat-phase));
                if(rightTime>leftTime && (std::abs(start-leftTime)>1e-8||std::abs(end-rightTime)>1e-8)){
                    n.getDynamicObject()->setProperty("start_s",leftTime);
                    n.getDynamicObject()->setProperty("end_s",rightTime);changed=true;
                }
            }else{
                const double latest=jmax(0.,duration-(end-start));
                double target=gridSeconds(start);
                if(target>latest+1.e-9)target=gridSeconds(latest,GridPoint::floor);
                if(target<0.)target=gridSeconds(0.,GridPoint::next);
                target=jlimit(0.,latest,target);
                if(std::abs(target-start)>1e-8){
                    n.getDynamicObject()->setProperty("start_s",target);
                    n.getDynamicObject()->setProperty("end_s",jmin(duration,target+(end-start)));changed=true;
                }
            }
        }
        if(changed)commit(next);
        return true;
    }
    if(key=='F'){fit();return true;}
    if(key==KeyPress::leftKey||key==KeyPress::rightKey){pan((key==KeyPress::leftKey?-.12:.12)*length);return true;}
    return false;
}
double ScoreView::gridSeconds(double time,GridPoint where) const {
    const double phase=model["project_grid"].getProperty("quarter_at_source_zero",0.);
    return beatToSeconds(model,snappedBeat(phase+secondsToBeat(model,time),where)-phase);
}
double ScoreView::snappedBeat(double beat,GridPoint where) const {
    if(where==GridPoint::previous)beat-=1.e-8;
    double limit=std::numeric_limits<double>::infinity();
    double origin=0.;
    int n=model["meter"][0], d=model["meter"][1];
    if(const auto* list=model["project_grid"]["signatures"].getArray()) {
        for(const auto& row:*list) {
            if(double(row["beat"])>beat+1.e-10){limit=double(row["beat"]);break;}
            origin=row["beat"]; n=row["numerator"]; d=row["denominator"];
        }
    }
    const auto bar=4.*n/d, step=gridQuarters(gridChoice.getSelectedId());
    const auto barStart=origin+std::floor((beat-origin+1.e-10)/bar)*bar;
    const auto cell=barStart+std::floor((beat-barStart+1.e-10)/step)*step;
    const auto right=jmin(limit,barStart+bar,cell+step);
    if(where==GridPoint::next)return right;
    if(where==GridPoint::previous||where==GridPoint::floor)return cell;
    // A midpoint belongs to the earlier line, including under tempo-map round trips.
    return beat-cell <= right-beat+1.e-10 ? cell:right;
}
void ScoreView::shortcuts(){
    auto msg=tr(english,
        "Ctrl+C / X: copy / cut selected notes. Ctrl+V: paste at the playhead (Mac: Cmd). Frozen notes stay editable. Other presets leave their bars clear of extra notes. Unfreezing keeps the edits in the current mode.\nClick empty space to seek. Click Overview to fit, then Restore to return.\nWheel: pan time\nCtrl + wheel: zoom time at the pointer    Shift + wheel: scroll pitches\nCtrl + Shift + wheel: zoom pitch\nCtrl + Shift + drag a note vertically: velocity; drag empty space: pan   Ctrl + Alt + drag: zoom a rectangle\nCtrl or Shift: click a note or drag a box from empty space to toggle the notes you touch. Drag empty space without a modifier to start a new selection.\nCompare / Restore use notes intersecting the range. Esc clears it.\nAlt + click: draw one grid cell. Drag to draw a longer note. Right-click notes for editing.\nUp/Down: semitone. Shift+Up/Down: octave. Ctrl+D (Mac: Cmd+D): duplicate from the end of the selection.\nQ: snap starts. W: snap both ends and fill at least one cell. A 50% tie goes to the earlier grid line.\nMoving a note or dragging an edge snaps to the grid. Hold Shift or Ctrl to adjust freely.\nE: trim overlapping same-pitch tails at the next selected onset. Starts stay in place, even off grid.\nSpace: play / stop    Ctrl + Z / Ctrl + Shift + Z: undo / redo",
        "Ctrl+C 复制、Ctrl+X 剪切选中音符；Ctrl+V 在播放指针处粘贴（Mac 用 Cmd）。右键冻结选中音符。切换预设时，冻结音符所在小节保留空拍，其他小节显示新预设。冻结音符仍可手动编辑，解冻会把当前听到的音符保留在该模式。\n点空白处定位，点「全览」查看整份谱面，点「恢复」返回。滚轮左右平移。\nCtrl + 滚轮围绕鼠标水平缩放，Shift + 滚轮上下移动音高视图。\nCtrl + Shift + 滚轮缩放音高。\nCtrl + Shift 上下拖音符改力度，拖空白区域平移，Ctrl + Alt + 框选放大。\n按住 Ctrl 或 Shift，单击或从空白处框选都可反选；框内已选的取消、未选的加入，框外维持原状。直接拖框会重新选择。对照和恢复处理与选区相交的音符，Esc 清除范围。\nAlt + 单击写入一格，拖动可延长。拖音符边缘改时值，右击音符打开编辑菜单。\n↑／↓ 移半音，Shift+↑／↓ 移八度，Ctrl+D（Mac 用 Cmd+D）从选区末尾复制整组。\nQ 吸附音头，W 吸附音头和音尾，至少一格。正好 50% 吸到前一条格线。移动音符或拖动边缘默认吸附，按 Shift 或 Ctrl 自由微调。\nE 仅将所选同音高前音的重叠音尾截到后音实际起点。音头保持原位，不吸附网格。\n空格播放或停止，Ctrl + Z 撤销，Ctrl + Shift + Z 重做。");
    auto options = MessageBoxOptions().withIconType(MessageBoxIconType::NoIcon)
        .withTitle(tr(english,"Score shortcuts","卷帘快捷键")).withMessage(msg)
        .withButton(tr(english,"OK","确定")).withAssociatedComponent(this);
    shortcutDialog = AlertWindow::showScopedAsync(options, nullptr);
}
}
