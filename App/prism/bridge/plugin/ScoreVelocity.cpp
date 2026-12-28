#include "ScoreView.h"
#include <tuple>

namespace qqscore {
using namespace juce;

namespace {
MouseCursor makeSpeakerCursor(){
    Image image(Image::ARGB,48,48,true);
    Graphics g(image);
    g.addTransform(AffineTransform::scale(2.f));
    Path body;
    body.startNewSubPath(2,9); body.lineTo(6,9); body.lineTo(12,4);
    body.lineTo(12,20); body.lineTo(6,15); body.lineTo(2,15); body.closeSubPath();
    Path sound;
    sound.startNewSubPath(15,8); sound.quadraticTo(19,12,15,16);
    sound.startNewSubPath(18,5); sound.quadraticTo(25,12,18,19);
    g.setColour(Colours::black);
    g.strokePath(body,PathStrokeType(2.4f));
    g.strokePath(sound,PathStrokeType(3.7f,PathStrokeType::curved,PathStrokeType::rounded));
    g.setColour(Colours::white); g.fillPath(body);
    g.strokePath(sound,PathStrokeType(1.7f,PathStrokeType::curved,PathStrokeType::rounded));
    return MouseCursor(image,3,12,2.f);
}
int midiVelocity(const var& n){return jlimit(1,127,roundToInt(double(n["volume"])*127.));}
int topOfBar(Rectangle<int> lane,int value){
    return lane.getBottom()-1-roundToInt((value-1)*(lane.getHeight()-1)/126.);
}
}

bool ScoreView::velocityChord(ModifierKeys mods){
    return mods.isShiftDown() && (mods.isCtrlDown() || mods.isCommandDown()) && !mods.isAltDown();
}

void ScoreView::updateNoteCursor(Point<float> pos,ModifierKeys mods){
    const auto over=overviewHit(pos);
    if(overview==Overview::velocityHeight || over==Overview::velocityHeight || over==Overview::height){
        if(gesture!=Gesture::velocityEdit){setMouseCursor(MouseCursor::UpDownResizeCursor);return;}
    }
    const auto edit=noteGesture(noteAt(pos),pos.x);
    if(gesture==Gesture::velocityEdit || (gesture==Gesture::none && velocityChord(mods) && edit!=Gesture::none)){
        if(velocityCursor==MouseCursor::NormalCursor)velocityCursor=makeSpeakerCursor();
        setMouseCursor(velocityCursor);return;
    }
    const bool edge=edit==Gesture::leftEdge || edit==Gesture::rightEdge;
    setMouseCursor(over==Overview::left || over==Overview::right || (edge && !mods.isAltDown())
                       ? MouseCursor::LeftRightResizeCursor : MouseCursor::NormalCursor);
}

void ScoreView::paintVelocityLane(Graphics& g,const BigInteger& selectedBits) const{
    if(velocityLane.isEmpty())return;
    const auto& p=skin.p;
    g.setColour(p.display); g.fillRect(velocityLane);
    g.setColour(p.panel); g.fillRect(velocityDivider);
    g.setColour(p.border); g.drawHorizontalLine(velocityDivider.getCentreY(),float(velocityLane.getX()),float(velocityLane.getRight()));
    g.setColour(p.muted);
    g.fillRoundedRectangle(float(velocityDivider.getCentreX()-12),float(velocityDivider.getCentreY()-1),24,2,1);
    g.setFont(10.f);
    for(int v:{127,64,1}){
        const int y=topOfBar(velocityLane,v);
        g.setColour(p.grid);g.drawHorizontalLine(y,float(velocityLane.getX()),float(velocityLane.getRight()));
        if(v!=64 || velocityLane.getHeight()>=42){
            g.setColour(p.muted);g.drawText(String(v),keys.getX(),jlimit(velocityLane.getY(),velocityLane.getBottom()-12,y-6),
                                         keys.getWidth()-3,12,Justification::centredRight);
        }
    }
    if(!midiLayer.getToggleState())return;
    Graphics::ScopedSaveState guard(g);
    g.reduceClipRegion(velocityLane);
    const auto& notes=*model["notes"].getArray();
    auto draw=[&](int i,bool chosen){
        const auto n=chosen && gesture!=Gesture::none ? editedNote(i) : notes.getReference(i);
        if(double(n["start_s"])<start || double(n["start_s"])>=start+length)return;
        const int x=roundToInt(rect(n).getX()), y=topOfBar(velocityLane,midiVelocity(n));
        g.setColour(n.hasProperty("qq_lock")?Colour(0xffad89ca):(chosen?p.accent:p.note.withAlpha(.85f)));
        g.fillRect(x,y,4,velocityLane.getBottom()-y);
        g.setColour(chosen?p.text:p.note);g.fillRect(x,y,4,1);
    };
    for(int i=0;i<notes.size();++i)if(!selectedBits[i])draw(i,false);
    for(int i=selectedBits.findNextSetBit(0);i>=0;i=selectedBits.findNextSetBit(i+1))draw(i,true);
}

int ScoreView::laneNoteAt(Point<float> pos) const{
    // At the same onset, the last selected note takes priority. Otherwise
    // use the closest velocity tip so different chord voices can be identified.
    auto best=std::make_tuple(6.f,2,100000.f);
    int note=-1;
    const auto& notes=*model["notes"].getArray();
    for(int i=0;i<notes.size();++i){
        const auto& n=notes.getReference(i);
        if(double(n["start_s"])<start || double(n["start_s"])>=start+length)continue;
        const float centre=roundToInt(rect(n).getX())+1.5f;
        const float dx=std::abs(pos.x-centre);
        if(dx>5.f)continue;
        auto rank=std::make_tuple(dx,i==selected?0:1,std::abs(pos.y-topOfBar(velocityLane,midiVelocity(n))));
        if(rank<best){best=rank;note=i;}
    }
    return note;
}

void ScoreView::setLaneVelocity(Point<float> pos){
    const int i=laneNoteAt(pos);
    if(i<0)return;
    const int v=jlimit(1,127,1+roundToInt((velocityLane.getBottom()-1-pos.y)*126./(velocityLane.getHeight()-1)));
    select(i);
    if(midiVelocity(model["notes"][i])!=v){
        auto next=copyForNoteEdit(model);
        next["notes"].getArray()->getReference(i).getDynamicObject()->setProperty("volume",v/127.);
        if(!commit(next))return;
    }
    previewNote(model["notes"][i]["pitch_midi"],float(v)/127.f);
    feedback();repaint();
}
}
