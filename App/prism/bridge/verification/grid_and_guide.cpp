#include "ProjectGrid.h"
#include "PrismPiano.h"
#include "EditNoteVoice.h"
#include "ScoreView.h"
#include "SelectionHarmony.h"
#include "ScoreTransportLink.h"
#include "MonitorNotes.h"
#include "MidiListen.h"
#include <sstream>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include "HostEditorWindow.h"

using namespace juce;
using namespace qqscore;
static void check(bool ok,const char* what){if(!ok)throw std::runtime_error(what);}
static bool closeEnough(double expected,double measured){return std::abs(expected-measured)<1.e-8;}
static Array<double> viewport(const ScoreView& view){
    Array<double> result;
    for(auto* child:view.getChildren())if(auto* bar=dynamic_cast<ScrollBar*>(child)){
        result.add(bar->getCurrentRangeStart());result.add(bar->getCurrentRangeSize());
    }
    return result;
}
static String selectionText(const ScoreView& view){
    if(auto* status=dynamic_cast<Label*>(view.findChildWithID("selection-info")))return status->getText();
    return {};
}
static void checkSelectionHarmony(var score,const File& previewFile){
    auto chord=[](std::initializer_list<int> notes){
        BigInteger pitches;
        for(auto p:notes)pitches.setBit(p);
        return selectionHarmony(pitches,true).symbol;
    };
    check(chord({}).isEmpty() && chord({54})=="F#3","empty selection and single-note octave");
    check(chord({60,64,67,72})=="C" && chord({52,55,60})=="C/E","triad, doubled octave and inversion");
    check(chord({54,57,61})=="F#m" && chord({55,60,64,70})=="C7/G","minor and dominant inversions");
    check(chord({60,64,67,69})=="C6" && chord({57,60,64,67})=="Am7","ambiguous chords prefer a root-position reading");
    check(chord({60,64,67,71,74})=="Cmaj9" && chord({60,61,62})=="Unidentified","extended and unmatched chords");
    check(chord({48,60})=="C" && chord({60,67})==String::fromUTF8("C · G"),"octave doubles and dyads");
    BigInteger screenshot;
    for(int n:{44,66,68,71,83})screenshot.setBit(n);
    const auto actual=selectionHarmony(screenshot,false);
    check(actual.symbol=="G#m7" && actual.omissionLabel(false)==String::fromUTF8("省五音 D#"),
          "screenshot shell with a doubled root and third");
    check(selectionVoices(screenshot)=="G#2  F#4  G#4  B4  B5","inspector shows actual sounding voices only");
    screenshot.setBit(63); // Add the missing D#4.
    check(selectionHarmony(screenshot,true).symbol=="G#m7" && selectionHarmony(screenshot,true).omittedFifth.isEmpty(),
          "adding the fifth keeps the chord and clears the omission label");
    for(int root=48;root<60;++root){
        auto name=[](int pitch){return MidiMessage::getMidiNoteName(pitch,true,false,4);};
        for(const auto& shell:std::array<std::tuple<int,int,const char*>,3>{{{3,10,"m7"},{4,10,"7"},{4,11,"maj7"}}}){
            const auto [third,seventh,suffix]=shell;
            check(chord({root,root+third,root+seventh})==name(root)+suffix,"rooted seventh shell in all keys");
            check(chord({root+third,root+seventh,root+12})==name(root)+suffix+"/"+name(root+third),
                  "inverted seventh shell uses the sounding bass");
        }
    }
    check(chord({48,52,58,62})=="C9" && chord({48,52,59,66})=="Cmaj7#11","extensions keep their colour without the fifth");
    check(chord({48,51,54,58})=="Cm7b5" && chord({48,51,54,57})=="Cdim7","altered fifths remain defining tones");
    check(chord({52,55,60})=="C/E" && chord({48,52,53,58})=="Unidentified","complete inversions and non-chord tones");
    Array<var> voices;
    for(int p:{44,66,68,71,83})voices.add(note(1.,3.,p,.7));
    score.getDynamicObject()->setProperty("notes",voices);
    score.getDynamicObject()->setProperty("original",voices);
    ScoreTheme skin;
    ScoreView view(skin);
    view.setLookAndFeel(&skin);
    view.setBounds(0,0,1200,800);
    view.show(score);
    view.setEnglish(false);
    check(view.keyPressed(KeyPress('A',ModifierKeys::commandModifier,0)),"select screenshot notes in piano roll");
    const auto* mixer=view.findChildWithID("monitor-mix-panel");
    check(mixer!=nullptr,"monitor bounds for chord readout");
    for(auto* child:view.getChildren()){
        auto* button=dynamic_cast<TextButton*>(child);
        if(!button || button->getButtonText()!=String::fromUTF8("恢复原稿"))continue;
        auto gap=mixer->getBounds().withTop(button->getBottom()).withBottom(mixer->getY());
        const auto frame=gap.withSizeKeepingCentre(gap.getWidth(),jmin(76,gap.getHeight()));
        auto output=previewFile.createOutputStream();
        check(output && PNGImageFormat().writeImageToStream(view.createComponentSnapshot(frame,true,2.f),*output),
              "render shell chord readout at the requested position");
        return;
    }
    check(false,"missing chord readout toolbar");
}
static void checkNoteGestures(var score,bool prism=false) {
    auto obj=score.getDynamicObject();
    obj->setProperty("id",Uuid().toDashedString());
    const var notes{Array<var>{note(4.,6.,60,.5)}};
    obj->setProperty("notes",notes);obj->setProperty("original",notes);
    ScoreTheme skin;ScoreView view(skin);view.setBounds(0,0,1000,560);
    auto loadScore=[&](var fixture,const String& track={}){
        fixture=copyForNoteEdit(fixture);
        if(prism){
            const auto hash=String::repeatedString("ac",32);
            var capture(new DynamicObject());auto* ref=capture.getDynamicObject();
            ref->setProperty("format","qq-prism-reference-1");ref->setProperty("engine","Prism");
            ref->setProperty("audio_sha256",hash);ref->setProperty("archive_sha256",hash);
            ref->setProperty("notes",fixture["notes"]);
            for(auto field:{"pitch_native","pitch_preview","pitch_map"})
                if(fixture.hasProperty(field))ref->setProperty(field,fixture[field]);
            fixture.getDynamicObject()->setProperty("audio_sha256",hash);
            fixture.getDynamicObject()->setProperty("prism_reference",capture);
            fixture.getDynamicObject()->removeProperty("prism_note_edits");
        }
        view.show(fixture,track);
        if(prism && !view.usingReference()){
            auto* ab=dynamic_cast<TextButton*>(view.findChildWithID("prism-ab"));
            check(ab&&ab->isEnabled(),"Prism A gesture fixture available");
            ab->onClick();
        }
    };
    loadScore(score);
    view.keyPressed(KeyPress('F'));
    auto& audio=view.auditionScore();
    int commits=0;Array<int> previews;
    view.onPreviewNote=[&](int p,float v,float g){check(v>0&&g>0,"audition dynamics");previews.add(p);};
    view.onCommit=[&](const var&,const String&){++commits;return Result::ok();};
    const auto limits=viewport(view);
    juce::Rectangle<int> h,v;
    for(auto* child:view.getChildren()) if(auto* sb=dynamic_cast<ScrollBar*>(child)){
        if(sb->isVertical())v=sb->getBounds();else h=sb->getBounds();
    }
    auto point=[&](double seconds,int pitch){
        const int top=127-roundToInt(limits[2]);
        return Point<float>(h.getX()+float((seconds-limits[0])*h.getWidth()/limits[1]),
                            v.getY()+float((top-pitch+.5)*v.getHeight()/limits[3]));
    };
    auto event=[&](Point<float> now,Point<float> down,int mods=0,bool drag=false){
        return MouseEvent(Desktop::getInstance().getMainMouseSource(),now,ModifierKeys(mods|ModifierKeys::leftButtonModifier),
                          0,0,0,0,0,&view,&view,Time::getCurrentTime(),down,Time::getCurrentTime(),1,drag);
    };
    int seeks=0;
    view.onSeek=[&](double){++seeks;};
    auto n=point(5.,60);
    const auto blank=point(8.,64);
    view.mouseDown(event(blank,blank));view.mouseUp(event(blank,blank));
    check(seeks==1,"blank roll click seeks once");
    view.mouseDown(event(n,n));view.mouseUp(event(n,n));
    check(previews==Array<int>{60} && commits==0 && seeks==1,"note click auditions without writing or seeking");
    MouseWheelDetails wheel{}; wheel.deltaY=.3f;
    view.mouseWheelMove(event(n,n,ModifierKeys::ctrlModifier),wheel);
    const auto zoomed=viewport(view);
    auto popupClick=[&](Point<float> pos){
        auto right=MouseEvent(Desktop::getInstance().getMainMouseSource(),pos,ModifierKeys::rightButtonModifier,
                              0,0,0,0,0,&view,&view,Time::getCurrentTime(),pos,Time::getCurrentTime(),1,false);
        view.mouseDown(right);view.mouseUp(right);
    };
    popupClick(blank);
    check(viewport(view)==zoomed && !Component::getCurrentlyModalComponent(),"blank right-click leaves zoom alone");
    auto* overview=dynamic_cast<TextButton*>(view.findChildWithID("zoom-overview"));
    check(overview!=nullptr,"overview control");
    overview->onClick();
    check(viewport(view)==limits && overview->getButtonText()==String::fromUTF8("恢复"),"overview button fits view");
    overview->onClick();
    check(zoomed!=limits && viewport(view)==zoomed && seeks==1,"restore button restores time and pitch without seeking");
    view.keyPressed(KeyPress('F'));
    auto* panel=view.findChildWithID("monitor-mix-panel");
    check(panel && panel->isVisible() && !Component::getCurrentlyModalComponent(),"mixer is inline and nonmodal");
    { ScoreTips tips(view,view);view.transportPlaying=true;
      auto* level=panel->findChildWithID("guide-db");check(level,"inline dB control");
      check(tips.getTipFor(*level).contains("dB"),"playing track level tooltip");
      for(auto size:{Point<int>(1908,930),Point<int>(1000,560),Point<int>(620,430),
                     Point<int>(620,429),Point<int>(480,240),Point<int>(448,120)}){
          view.setSize(size.x,size.y);
          check(panel->getX()<10 && view.getLocalBounds().contains(panel->getBounds()),"monitor mix inside left rail");
          for(auto* child:view.getChildren())
              if(child!=panel && child->isVisible())
                  check(!panel->getBounds().intersects(child->getBounds()),"monitor rail clears editor controls");
          for(auto id:{"original-db","guide-db"}){
              auto* knob=dynamic_cast<Slider*>(panel->findChildWithID(id));
              check(knob && knob->isRotary() && knob->getTextBoxPosition()!=Slider::NoTextBox,"visible rotary dB readout");
              const auto layout=knob->getLookAndFeel().getSliderLayout(*knob);
              check(layout.sliderBounds.getWidth()>=20 && layout.sliderBounds.getHeight()>=20 &&
                    layout.textBoxBounds.getWidth()>=50 && layout.textBoxBounds.getHeight()>=16,"knob and readout fit smallest editor");
          }
      }
      view.setSize(1000,560);
      check(!tips.getTipFor(view).isEmpty(),"hover help on piano roll during playback");view.transportPlaying=false;
    }
    for(double edge:{4.0,6.0}){
        auto p=point(edge,60);view.mouseMove(event(p,p));
        check(view.getMouseCursor()==MouseCursor::LeftRightResizeCursor,"resize cursor on both note edges");
    }
    view.mouseMove(event(n,n));
    check(view.getMouseCursor()==MouseCursor::NormalCursor,"body remains a move target");
    check(!view.keyPressed(KeyPress('C')),"C reaches host key map");
    check(view.keyPressed(KeyPress('C',ModifierKeys::commandModifier,0)),"roll selection owns copy");
    check(!view.keyPressed(KeyPress('S',ModifierKeys::commandModifier,0)),"project save passes through");
    check(!view.editorShortcut(KeyPress('V',ModifierKeys::commandModifier,0)),"host paste when roll lacks keyboard focus");

    const int keys=ModifierKeys::ctrlModifier|ModifierKeys::shiftModifier;
    const auto above=n.translated(25,-24);
    view.mouseDown(event(n,n,keys));view.mouseDrag(event(above,n,keys,true));view.mouseUp(event(above,n,keys,true));
    auto changed=audio["notes"][0];
    check(commits==1 && roundToInt(double(changed["volume"])*127)==82 && double(changed["start_s"])==4. &&
          double(changed["end_s"])==6. && int(changed["pitch_midi"])==60,"velocity drag edits velocity only");
    view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));
    check(double(audio["notes"][0]["volume"])==.5,"one-step undo of velocity gesture");
    check(view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier|ModifierKeys::shiftModifier,0))
          && double(audio["notes"][0]["volume"])!=.5,"redo stays in the score while the mixer is visible");
    view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));
    check(panel->isVisible(),"monitor levels remain visible while editing");
    const auto originalTrack=Uuid().toString(), secondTrack=Uuid().toString();
    auto current=view.auditionScore();
    loadScore(current,originalTrack);
    auto controls=[&](){return view.findChildWithID("monitor-mix-panel");};
    auto gain=[&](const char* id){return dynamic_cast<Slider*>(controls()->findChildWithID(id));};
    gain("original-db")->setValue(-12.,sendNotificationSync);
    auto* knob=gain("original-db");
    knob->mouseDoubleClick(event({12,12},{12,12}).getEventRelativeTo(knob));
    check(closeEnough(knob->getValue(),0.) && closeEnough(view.monitorLevels().first,1.),"reset monitor knob to unity");
    gain("original-db")->setValue(-12.,sendNotificationSync);
    gain("guide-db")->setValue(-23.,sendNotificationSync);
    auto* guideButton=dynamic_cast<TextButton*>(controls()->findChildWithID("guide-on"));
    guideButton->setToggleState(true,dontSendNotification);guideButton->onClick();
    auto savedLevels=view.monitorLevels();
    loadScore(current,secondTrack);
    check(gain("original-db")->getValue()!=-12. && gain("guide-db")->getValue()!=-23.,"independent levels on second track");
    gain("original-db")->setValue(-4.,sendNotificationSync);
    loadScore(current,originalTrack);
    check(view.monitorLevels()==savedLevels && gain("original-db")->getValue()==-12. && gain("guide-db")->getValue()==-23.,
          "return restores both levels and switches for this track");

    previews.clear();
    auto higher=point(5.2,62);view.mouseDown(event(n,n));view.mouseDrag(event(higher,n,0,true));
    view.mouseDrag(event(higher.translated(8,0),n,0,true));view.mouseUp(event(higher,n,0,true));
    check(previews==Array<int>{60,62}&&int(audio["notes"][0]["pitch_midi"])==62,"pitch change auditions once per pitch");
    const auto empty=point(8.,64);previews.clear();
    view.mouseDown(event(empty,empty,ModifierKeys::altModifier));view.mouseUp(event(empty,empty,ModifierKeys::altModifier));
    check(previews==Array<int>{64} && audio["notes"].size()==2,"draw auditions inserted note");
    auto* grid=view.findChildWithID("grid-division");check(dynamic_cast<ComboBox*>(grid)!=nullptr,"grid remains dropdown");
    auto* selector=dynamic_cast<ComboBox*>(grid);
    selector->setSelectedId(11,dontSendNotification);
    view.keyPressed(KeyPress('Q'));view.keyPressed(KeyPress('W'));
    auto written=audio["notes"][1];
    const double begin=written["start_s"],end=written["end_s"];
    const double span=secondsToBeat(audio,end)-secondsToBeat(audio,begin);
    check(closeEnough(span,1./3.),"W fills one triplet on the tempo map");
    const auto grab=point(end,64).translated(-1.f,0.f);
    const auto to=grab.translated(38.f,0.f);
    view.mouseDown(event(grab,grab));view.mouseDrag(event(to,grab,0,true));view.mouseUp(event(to,grab,0,true));
    const double snapped=audio["notes"][1]["end_s"];
    const double beat=secondsToBeat(audio,snapped)+double(audio["project_grid"]["quarter_at_source_zero"]);
    check(closeEnough(beat*3,std::round(beat*3)),"dragging edge snaps to triplet");
    for(int modifier:{int(ModifierKeys::shiftModifier),int(ModifierKeys::ctrlModifier)}){
        const double prior=audio["notes"][1]["end_s"];
        const auto edge=point(prior,64).translated(-1.f,0.f);
        const auto free=edge.translated(6.f,0.f);
        view.mouseDown(event(edge,edge,modifier));view.mouseDrag(event(free,edge,modifier,true));view.mouseUp(event(free,edge,modifier,true));
        const double after=audio["notes"][1]["end_s"];
        check(after>prior && closeEnough(after-prior,6.*limits[1]/h.getWidth()),"modifier bypasses snap without moving pitch or start");
    }
    const double phase=audio["project_grid"]["quarter_at_source_zero"];
    auto fromQuarter=[&](double beat){return beatToSeconds(audio,beat-phase);};
    for (int gridId : {5,11,17}){
        selector->setSelectedId(gridId,dontSendNotification);
        const double cell=gridQuarters(gridId), beat=16.;
        auto pos=point(fromQuarter(beat+cell*.3),64);
        view.mouseDown(event(pos,pos,ModifierKeys::altModifier));view.mouseUp(event(pos,pos,ModifierKeys::altModifier));
        const auto newNote=audio["notes"].getArray()->getLast();
        check(closeEnough(newNote["start_s"],fromQuarter(beat)) && closeEnough(newNote["end_s"],fromQuarter(beat+cell)),
              "written note spans one selected cell on the tempo map");
        view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));
    }
    for (int gridId : {5,11,17}){
        selector->setSelectedId(gridId,dontSendNotification);
        const double cell=gridQuarters(gridId);
        const double origin=16.0;
        const std::array<double,8> starts{.49,.50,.51,.80,.49,.50,.51,.50};
        const std::array<double,8> ends{1.49,1.50,1.51,1.10,2.50,2.51,2.49,.70};
        const std::array<int,8> heads{0,0,1,1,0,0,1,0};
        const std::array<int,8> tails{1,1,2,2,2,3,2,1};
        for(char command : {'Q','W'}){
            Array<var> rows;
            for(size_t i=0;i<starts.size();++i)
                rows.add(note(fromQuarter(origin+starts[i]*cell),fromQuarter(origin+ends[i]*cell),60+int(i),.75));
            auto fresh=copyForNoteEdit(audio);
            fresh.getDynamicObject()->setProperty("revision",Uuid().toDashedString());
            fresh.getDynamicObject()->setProperty("notes",var(rows));
            loadScore(fresh);
            view.keyPressed(KeyPress('A',ModifierKeys::commandModifier,0));
            view.keyPressed(KeyPress(command));
            for(size_t i=0;i<starts.size();++i){
                const auto row=audio["notes"][int(i)];
                const double begin=fromQuarter(origin+heads[i]*cell);
                const double duration=double(rows[int(i)]["end_s"])-double(rows[int(i)]["start_s"]);
                const double end=command=='W'?fromQuarter(origin+tails[i]*cell):begin+duration;
                check(closeEnough(row["start_s"],begin),"Q/W nearest onset on selected grid, half to earlier");
                check(closeEnough(row["end_s"],end),"W half to earlier and at least one cell; Q preserves duration");
            }
        }
    }
    // Start in the empty row above a sustained note, drag across its body, and release.
    const var crossing(Array<var>{note(1.,8.,60,.7),note(4.4,5.1,62,.6),note(9.,10.,60,.5)});
    auto boxScore=copyForNoteEdit(audio);
    boxScore.getDynamicObject()->setProperty("revision",Uuid().toDashedString());
    boxScore.getDynamicObject()->setProperty("notes",crossing);loadScore(boxScore);
    auto picture=[&]{return view.createComponentSnapshot(view.getLocalBounds());};
    auto bg=point(5.,63).roundToInt();auto longBody=point(3.,60).roundToInt();
    auto from=point(4.,64),until=point(6.,59);
    auto keyPixel=[&](const Image& image,int pitch){
        return image.getPixelAt(h.getX()-8,roundToInt(point(0.,pitch).y));
    };
    for(int theme=0;theme<2;++theme){
        const auto idle=picture();
        auto* mixer=view.findChildWithID("monitor-mix-panel");
        auto* restoreButton=static_cast<TextButton*>(nullptr);
        for(auto* child:view.getChildren())
            if(auto* button=dynamic_cast<TextButton*>(child);button && button->getButtonText()==String::fromUTF8("恢复原稿"))restoreButton=button;
        check(mixer && restoreButton,"chord sits between restore and monitor controls");
        const auto chordArea=mixer->getBounds().withTop(restoreButton->getBottom()+1).withBottom(mixer->getY());
        auto chordPixelsChanged=[&](const Image& image){
            for(int y=chordArea.getY();y<chordArea.getBottom();++y)
                for(int x=chordArea.getX();x<chordArea.getRight();++x)
                    if(image.getPixelAt(x,y)!=idle.getPixelAt(x,y))return true;
            return false;
        };
        auto checkKeys=[&](const Image& image,const Array<int>& pitches){
            for(int k=59;k<=65;++k)
                check((keyPixel(image,k)!=keyPixel(idle,k))==pitches.contains(k),"keyboard mirrors selected and previewed pitches");
        };
        const auto c=point(3.,60),d=point(4.75,62),higher=point(3.,61);
        const auto cTail=point(8.,60).translated(-2.f,0.f);
        const auto dHead=point(4.4,62).translated(2.f,0.f);
        auto click=[&](Point<float> at,int mods){
            view.mouseDown(event(at,at,mods));view.mouseUp(event(at,at,mods));
        };
        const int priorCommits=commits,priorSeeks=seeks;
        for(int mods:{int(ModifierKeys::ctrlModifier),int(ModifierKeys::shiftModifier)}){
            click(c,mods);checkKeys(picture(),{60});check(chordPixelsChanged(picture()),"selection appears in side chord readout");
            click(dHead,mods);checkKeys(picture(),{60,62});
            click(cTail,mods);checkKeys(picture(),{62});
            click(d,mods);checkKeys(picture(),{});

            const auto outside=point(9.5,60),emptyCorner=point(4.2,63);
            click(outside,mods);
            click(d,mods);
            view.mouseDown(event(from,from,mods));
            view.mouseDrag(event(until,from,mods,true));checkKeys(picture(),{60});
            view.mouseDrag(event(emptyCorner,from,mods,true));checkKeys(picture(),{60,62});
            view.mouseDrag(event(until,from,mods,true));checkKeys(picture(),{60});
            view.mouseUp(event(until,from,0,true));checkKeys(picture(),{60});
            // Both Cs remain selected even though just one intersected the marquee.
            click(c,mods);checkKeys(picture(),{60});
            click(outside,mods);checkKeys(picture(),{});
            // Passing through the same notes twice restores the original empty selection.
            for(int pass=0;pass<2;++pass){
                view.mouseDown(event(from,from,mods));
                view.mouseDrag(event(until,from,mods,true));
                check(chordPixelsChanged(picture())==(pass==0),"side readout tracks the live marquee before release");
                view.mouseUp(event(until,from,mods,true));
                checkKeys(picture(),pass==0?Array<int>{60,62}:Array<int>{});
            }
        }
        check(commits==priorCommits && seeks==priorSeeks,"toggling notes must not write MIDI or move host transport");
        click(c,0);click(d,ModifierKeys::ctrlModifier);checkKeys(picture(),{60,62});
        click(d,ModifierKeys::shiftModifier);checkKeys(picture(),{60});
        click(d,ModifierKeys::shiftModifier);checkKeys(picture(),{60,62});
        const int dragMods=theme==0?ModifierKeys::ctrlModifier:ModifierKeys::shiftModifier;
        view.mouseDown(event(c,c,dragMods));view.mouseDrag(event(higher,c,dragMods,true));checkKeys(picture(),{61,63});
        view.mouseUp(event(higher,c,dragMods,true));checkKeys(picture(),{61,63});
        view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));checkKeys(picture(),{});
        view.mouseDown(event(from,from));view.mouseDrag(event(until,from,0,true));checkKeys(picture(),{60,62});
        view.mouseUp(event(until,from,0,true));checkKeys(picture(),{60,62});
        view.mouseDown(event(blank,blank));view.mouseUp(event(blank,blank));checkKeys(picture(),{});
        skin.toggle();view.refreshSkin();
    }
    auto before=picture();view.mouseDown(event(from,from));view.mouseDrag(event(until,from,0,true));
    auto during=picture();view.mouseUp(event(until,from,0,true));auto after=picture();
    check(before.getPixelAt(bg.x,bg.y)!=during.getPixelAt(bg.x,bg.y) &&
          before.getPixelAt(bg.x,bg.y)==after.getPixelAt(bg.x,bg.y),"marquee disappears on release");
    check(before.getPixelAt(longBody.x,longBody.y)!=after.getPixelAt(longBody.x,longBody.y),"sustained note stays highlighted");
    view.keyPressed(KeyPress(KeyPress::deleteKey));check(audio["notes"].size()==1 && double(audio["notes"][0]["start_s"])==9.,"marquee selects both intersecting notes");
    // Exercise the same commands and menu items the user operates in the roll.
    auto testScore=copyForNoteEdit(audio);
    testScore.getDynamicObject()->setProperty("revision",Uuid().toDashedString());
    testScore.getDynamicObject()->setProperty("notes",Array<var>{note(2.,3.,60,.4),note(3.4,4.,60,.8),note(2.5,3.3,62,.6)});
    loadScore(testScore);
    const auto& dragNote=audio["notes"][0];
    const double starting=dragNote["start_s"];
    selector->setSelectedId(5,dontSendNotification);
    for(int mod:{0,int(ModifierKeys::ctrlModifier),int(ModifierKeys::shiftModifier)}){
        auto grab=point(2.42,60),drop=grab.translated(19,0);
        view.mouseDown(event(grab,grab,mod));view.mouseDrag(event(drop,grab,mod,true));view.mouseUp(event(drop,grab,mod,true));
        const auto moved=audio["notes"][0];
        if(mod==0){
            const double beat=secondsToBeat(audio,moved["start_s"])+phase;
            check(closeEnough(beat*4,std::round(beat*4)),"dragging the note body snaps the head");
        }else check(closeEnough(double(moved["start_s"])-starting,19.*limits[1]/h.getWidth()),"Ctrl or Shift during note drag bypasses snap");
        check(closeEnough(double(moved["end_s"])-double(moved["start_s"]),1.),"dragging keeps length");
        view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));
    }
    auto originalNotes=audio["notes"].clone();
    const auto priorView=viewport(view);
    check(!view.keyPressed(KeyPress(KeyPress::upKey)) && viewport(view)==priorView,"empty selection arrows do not zoom");
    auto menuAction=[&](int action,Point<float> pos){
        auto menu=view.createNoteMenu(pos);
        PopupMenu::MenuItemIterator items(menu);
        Array<int> order;
        String shortcuts;
        std::function<void()> apply;
        while(items.next()){
            const auto& entry=items.getItem();
            if(entry.isSeparator)continue;
            order.add(entry.itemID);shortcuts+=entry.shortcutKeyDescription;
            if(entry.itemID==action && entry.isEnabled)apply=entry.action;
        }
        check(order==Array<int>{1,2,6,3,4,5} && shortcuts=="QWE","menu order and shortcut labels");
        check(bool(apply),"requested menu action enabled");apply();
    };
    auto undoEdit=[&]{view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));};
    menuAction(6,point(2.371,60));
    check(audio["locked_notes"].size()==1 && audio["notes"][0].hasProperty("qq_lock"),"right-click lock");
    auto frozen=audio["notes"][0].clone();
    const auto body=point(2.371,60);
    const auto movedTo=point(7.371,63);
    view.mouseDown(event(body,body,ModifierKeys::ctrlModifier));
    view.mouseDrag(event(movedTo,body,ModifierKeys::ctrlModifier,true));view.mouseUp(event(movedTo,body,ModifierKeys::ctrlModifier,true));
    check(audio["notes"][0]["qq_lock"]==frozen["qq_lock"] && int(audio["notes"][0]["pitch_midi"])==63 &&
          double(audio["notes"][0]["start_s"])>6.9 && audio["notes"].size()==originalNotes.size() && JSON::toString(audio["notes"][1])==JSON::toString(originalNotes[1]),"move frozen note to another bar without changing its identity or reviving old detections");
    undoEdit();
    const auto frozenEdge=point(3.,60).translated(-1.f,0.f);
    const auto trimmed=frozenEdge.translated(-10.f,0.f);
    view.mouseDown(event(frozenEdge,frozenEdge,ModifierKeys::ctrlModifier));
    view.mouseDrag(event(trimmed,frozenEdge,ModifierKeys::ctrlModifier,true));view.mouseUp(event(trimmed,frozenEdge,ModifierKeys::ctrlModifier,true));
    check(audio["notes"][0]["qq_lock"]==frozen["qq_lock"] && double(audio["notes"][0]["end_s"])<2.99,"free trim on a frozen note");
    undoEdit();
    view.mouseDown(event(body,body));view.mouseUp(event(body,body));
    view.keyPressed(KeyPress('X',ModifierKeys::commandModifier,0));
    check(audio["notes"].size()==originalNotes.size()-1 && !audio.hasProperty("locked_notes"),"cut affects only the frozen note");
    view.setPlayhead(2.1);view.keyPressed(KeyPress('V',ModifierKeys::commandModifier,0));
    check(audio["notes"].size()==originalNotes.size() && !audio["notes"].getArray()->getLast().hasProperty("qq_lock") &&
          closeEnough(audio["notes"].getArray()->getLast()["start_s"],2.1),"pasting into same bar adds an ordinary note");
    undoEdit();undoEdit();
    menuAction(1,point(2.371,60));
    check(audio["locked_notes"].size()==2 && audio["notes"][0]["qq_lock"]!=audio["notes"][1]["qq_lock"],"split frozen note into two editable protected pieces");
    view.keyPressed(KeyPress(KeyPress::upKey));
    check(int(audio["notes"][0]["pitch_midi"])==61 && int(audio["notes"][1]["pitch_midi"])==61,"edit both frozen pieces");
    menuAction(2,point(2.4,61));
    check(audio["locked_notes"].size()==1 && int(audio["notes"][0]["pitch_midi"])==61,"merge frozen pieces");
    undoEdit();undoEdit();undoEdit();
    const auto at=point(2.371,60);
    view.mouseDown(event(at,at));view.mouseUp(event(at,at));
    const auto louder=at.translated(0,-24);
    view.mouseDown(event(at,at,keys));view.mouseDrag(event(louder,at,keys,true));view.mouseUp(event(louder,at,keys,true));
    check(double(audio["notes"][0]["volume"])>double(frozen["volume"]),"adjust frozen velocity");
    undoEdit();view.mouseDown(event(at,at));view.mouseUp(event(at,at));
    view.keyPressed(KeyPress(KeyPress::deleteKey));
    check(audio["notes"].size()==originalNotes.size()-1 && !audio.hasProperty("locked_notes"),"deletion has no bar-wide effect");
    const auto addAt=point(2.371,65);
    view.mouseDown(event(addAt,addAt,ModifierKeys::altModifier));view.mouseUp(event(addAt,addAt,ModifierKeys::altModifier));
    check(int(audio["notes"].getArray()->getLast()["pitch_midi"])==65 && !audio["notes"].getArray()->getLast().hasProperty("qq_lock"),"draw ordinary note in same bar");
    view.keyPressed(KeyPress(KeyPress::upKey));
    check(int(audio["notes"].getArray()->getLast()["pitch_midi"])==66,"drawn note is selected");
    undoEdit();undoEdit();undoEdit();
    menuAction(6,point(2.371,60));
    check(!audio["notes"][0].hasProperty("qq_lock") && audio["notes"][0]["start_s"]==frozen["start_s"],"unfreeze keeps edited note");
    undoEdit();check(audio["locked_notes"].size()==1 && audio["notes"][0]["qq_lock"]==frozen["qq_lock"],"undo unfreeze");
    undoEdit();check(JSON::toString(audio["notes"])==JSON::toString(originalNotes),"undo freeze");
    menuAction(1,point(2.371,60));
    check(audio["notes"].size()==4 && std::abs(double(audio["notes"][0]["end_s"])-2.371)<.00001 &&
          closeEnough(audio["notes"][0]["end_s"],audio["notes"][1]["start_s"]) && closeEnough(audio["notes"][1]["volume"],.4),"split at pointer keeps velocity");
    undoEdit();
    auto selectAll=[&]{view.keyPressed(KeyPress('A',ModifierKeys::commandModifier,0));};
    selectAll();menuAction(2,point(2.4,60));
    check(audio["notes"].size()==2 && closeEnough(audio["notes"][0]["end_s"],4.) && closeEnough(audio["notes"][0]["volume"],.4)
          && int(audio["notes"][1]["pitch_midi"])==62,"merge retains earliest velocity and other pitches");
    undoEdit();selectAll();
    view.keyPressed(KeyPress(KeyPress::upKey));
    view.keyPressed(KeyPress(KeyPress::downKey,ModifierKeys::shiftModifier,0));
    check(int(audio["notes"][0]["pitch_midi"])==49 && int(audio["notes"][2]["pitch_midi"])==51 && viewport(view)==priorView,"transpose semitone and octave preserves view");
    undoEdit();undoEdit();selectAll();
    view.keyPressed(KeyPress('D',ModifierKeys::commandModifier,0));
    check(audio["notes"].size()==6 && closeEnough(audio["notes"][3]["start_s"],4.),"duplicate begins at end of group");
    for(int i=0;i<3;++i){
        const auto n=audio["notes"][i],copy=audio["notes"][3+i];
        check(copy["volume"]==n["volume"] && copy["pitch_midi"]==n["pitch_midi"] &&
              closeEnough(secondsToBeat(audio,copy["end_s"])-secondsToBeat(audio,copy["start_s"]),
                          secondsToBeat(audio,n["end_s"])-secondsToBeat(audio,n["start_s"])),"copy keeps pitch, velocity and beat duration");
    }
    view.keyPressed(KeyPress(KeyPress::upKey,ModifierKeys::shiftModifier,0));
    check(int(audio["notes"][0]["pitch_midi"])==60 && int(audio["notes"][3]["pitch_midi"])==72,"only new group stays selected");
    undoEdit();undoEdit();
    check(JSON::toString(audio["notes"])==JSON::toString(originalNotes),"undo restores all originals");
    const var overlaps(Array<var>{note(2.,7.,60,.7),note(1.,8.,60,.35),note(2.,5.,60,.8),note(3.,6.,67,.9),note(4.,4.5,60,.4)});
    auto layered=copyForNoteEdit(audio);
    layered.getDynamicObject()->setProperty("revision",Uuid().toDashedString());layered.getDynamicObject()->setProperty("notes",overlaps);
    loadScore(layered);view.keyPressed(KeyPress('A',ModifierKeys::commandModifier,0));
    const int beforeE=commits;view.keyPressed(KeyPress('E'));
    const auto result=audio["notes"];check(result.size()==5&&commits==beforeE+1,"E is a single edit and keeps every note");
    const double tails[]={4.,2.,4.,6.,4.5};
    for(int i=0;i<5;++i)check(closeEnough(result[i]["end_s"],tails[i])&&result[i]["start_s"]==overlaps[i]["start_s"]&&
        result[i]["volume"]==overlaps[i]["volume"],"E trims only earlier overlapping same-pitch tails");
    view.keyPressed(KeyPress('E'));check(commits==beforeE+1,"E is idempotent");
    view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));check(JSON::toString(audio["notes"])==JSON::toString(overlaps),"E undo");
    const double secondStart=3.017; // deliberate off-grid onset; storage order is B, then A
    const var drift(Array<var>{note(secondStart,4.129,60,.8),note(2.013,3.205,60,.4),
                               note(2.811,3.271,60,.55),note(2.107,3.513,65,.72)});
    auto expectedDrift=drift.clone();
    expectedDrift[1].getDynamicObject()->setProperty("end_s",secondStart);
    for(int gridId:{1,5,11,17}){
        selector->setSelectedId(gridId,dontSendNotification);
        for(bool fromMenu:{false,true}){
            auto fresh=copyForNoteEdit(audio);
            fresh.getDynamicObject()->setProperty("revision",Uuid().toString());
            fresh.getDynamicObject()->setProperty("notes",drift);loadScore(fresh);
            const auto a=point(2.4,60),b=point(3.7,60);
            view.mouseDown(event(a,a));view.mouseUp(event(a,a));
            view.mouseDown(event(b,b,ModifierKeys::shiftModifier));view.mouseUp(event(b,b,ModifierKeys::shiftModifier));
            const int count=commits;
            if(fromMenu)menuAction(5,b);else view.keyPressed(KeyPress('E'));
            check(commits==count+1 && double(audio["notes"][1]["end_s"])==secondStart &&
                  JSON::toString(audio["notes"])==JSON::toString(expectedDrift),"only A end moves to B's off-grid onset");
            auto menu=view.createNoteMenu(b);
            PopupMenu::MenuItemIterator items(menu);
            while(items.next())if(items.getItem().itemID==5)check(!items.getItem().isEnabled,"disabled after removing the overlap");
            view.keyPressed(KeyPress('E'));check(commits==count+1,"no edit for already touching notes");
            undoEdit();check(JSON::toString(audio["notes"])==JSON::toString(drift),"undo keeps entire drifted performance");
        }
    }
    auto exported=copyForNoteEdit(audio);
    exported.getDynamicObject()->removeProperty("project_grid");
    exported.getDynamicObject()->setProperty("notes",Array<var>{expectedDrift[0],expectedDrift[1]});
    const auto file=File::getCurrentWorkingDirectory().getChildFile("trim-touching-"+Uuid().toString()+".mid");
    TemporaryFile testMidi(file);
    check(writeMidi(testMidi.getFile(),exported).wasOk(),"off-grid MIDI export");
    MemoryBlock bytes;
    check(testMidi.getFile().loadFileAsData(bytes),"read exported MIDI bytes");
    const uint8 edgePair[]={0x80,60,0,0,0x90,60,102};
    const auto* first=static_cast<const uint8*>(bytes.getData());
    check(std::search(first,first+bytes.getSize(),std::begin(edgePair),std::end(edgePair))!=first+bytes.getSize(),
          "export releases A then starts B with zero delta ticks");
    auto pitchScore=copyForNoteEdit(audio);
    pitchScore.getDynamicObject()->setProperty("pitch_preview",Array<var>{var(Array<var>{64,35})});
    pitchScore.getDynamicObject()->setProperty("revision",Uuid().toString());
    loadScore(pitchScore);
    auto* brightness=dynamic_cast<Slider*>(view.findChildWithID("pitch-brightness"));
    check(brightness && brightness->isRotary(),"PITCH brightness knob");
    for(auto* child:view.getChildren())
        if(auto* button=dynamic_cast<TextButton*>(child); button && button->getButtonText()=="PITCH"){
            button->setToggleState(true,dontSendNotification);button->onClick();
        }
    const auto probe=point(2.83,64).roundToInt();
    auto colour=[&](int level){brightness->setValue(level,sendNotificationSync);return picture().getPixelAt(probe.x,probe.y);};
    auto hidden=colour(0),standard=colour(100),bright=colour(250);
    check(hidden!=standard && standard!=bright,"brightness changes the painted pitch trace");
    brightness->mouseDown(event({12,12},{12,12},ModifierKeys::altModifier).getEventRelativeTo(brightness));
    check(closeEnough(brightness->getValue(),100.) && picture().getPixelAt(probe.x,probe.y)==standard,"Alt click restores original pitch appearance");
    CycleChoice cycle;cycle.addItem("one",1);cycle.addItem("two",2);cycle.step(false);cycle.step(true);
    check(cycle.getSelectedId()==2,"reverse and wrap a choice");
    EditNoteVoice voice;
    AudioBuffer<float> sound(2,24000),expected(2,24000);sound.clear();expected.clear();GuidePiano guide;
    voice.trigger(62,.72f,.45f);
    for(int i=0;i<24000;i+=400)voice.render(sound,i,400,48000.);
    guide.addNote(expected,0,24000,48000.,0.,0.,.24,62,.72f,.45f);
    for(int i=0;i<24000;++i)check(std::abs(expected.getSample(0,i)-sound.getSample(0,i))<1.e-6,"gesture uses the guide piano PCM");
    auto token=voice.trigger(70,.8f,1.f);
    check(voice.withdraw(token),"suspended device hands preview to local output");
}
static void checkEditor(var score,const File& output,bool expectInstalled,const File& realScore){
    check(installedPrism()==expectInstalled,"native installed Prism probe");
    const auto folder=output.getParentDirectory().getChildFile("score-view-"+Uuid().toDashedString());
    check(folder.createDirectory().wasOk(),"score test folder");
    const auto audio=folder.getChildFile("Source.wav"),file=folder.getChildFile("Review.qqscore");
    check(audio.replaceWithText("relative audio probe"),"relative audio fixture");
    if(realScore.existsAsFile()){
        score=read(realScore);check(valid(score),"read packaged A/B example"); 
        check(audioForScore(score,realScore).existsAsFile(),"locate packaged WAV relative to opened score");
    }else{
        const auto hash=String::repeatedString("ba",32);
        score.getDynamicObject()->setProperty("audio_sha256",hash);
        var reference(new DynamicObject());
        auto* a=reference.getDynamicObject();
        a->setProperty("format","qq-prism-reference-1");a->setProperty("engine","Prism");
        a->setProperty("audio_sha256",hash);a->setProperty("archive_sha256",String::repeatedString("bb",32));
        a->setProperty("notes",Array<var>{note(7.01,7.4,71,.9)});
        score.getDynamicObject()->setProperty("prism_reference",reference);
        score.getDynamicObject()->setProperty("pitch_map","unique B-only data");
        check(!prismReferenceScore(score).hasProperty("pitch_map"),"A must not use the B pitch map");
    }
    const auto expectedReference=JSON::toString(score["prism_reference"]["notes"],true);
    auto edited=copyForNoteEdit(score);
    const auto start=jmin(1.039,(double)score["duration"]*.2);
    edited["notes"].getArray()->add(note(start,start+.01,81,.4));
    edited.getDynamicObject()->setProperty("audio_relative","Source.wav");
    edited.getDynamicObject()->setProperty("audio","Source.wav");
    edited.getDynamicObject()->setProperty("file",file.getFullPathName());
    check(audioForScore(edited,file)==audio,"custom folder audio");
    check(saveRevision(file,edited,{}).wasOk(),"save moved score");
    const auto disk=read(file);
    check(disk["file"].toString()=="Review.qqscore"&&disk["audio"].toString()=="Source.wav","portable score after edit");
    ScoreTheme theme;ScoreView view(theme);view.setLookAndFeel(&theme);view.setBounds(0,0,1130,610);view.setEnglish(true);
    int commits=0,changes=0;
    var canonical;
    view.onCommit=[&](const var& next,const String& previous){
        auto result=saveRevision(file,next,previous);
        if(result.wasOk()){canonical=next;++commits;}
        return result;
    };
    view.onAuditionChanged=[&]{++changes;};
    view.show(edited);
    auto* ab=dynamic_cast<TextButton*>(view.findChildWithID("prism-ab"));
    check(ab&&ab->isVisible()&&ab->isEnabled()==expectInstalled&&!view.usingReference(),"A/B initial B and availability");
    for(auto size:{Point<int>(456,219),Point<int>(1130,610)}){
        view.setSize(size.x,size.y);
        check(!ab->getBounds().isEmpty()&&view.getLocalBounds().contains(ab->getBounds()),"compact/full A/B action layout");
    }
    check((expectInstalled?ab->getButtonText().startsWith("B"):ab->getButtonText()=="Prism reference")
          &&view.auditionScore()["notes"].size()==edited["notes"].size(),"B guide source / unavailable A label");
    const auto invalid=copyForNoteEdit(edited);
    invalid.getDynamicObject()->setProperty("audio_sha256",String::repeatedString("f",64));
    invalid.getDynamicObject()->setProperty("revision","unmatched");
    view.show(invalid);check(!ab->isEnabled()&&ab->getButtonText()=="Prism reference","unmatched A must stay disabled");
    view.setEnglish(false);check(ab->getButtonText()==String::fromUTF8("Prism 原版参照"),"Chinese disabled-reference label");view.setEnglish(true);
    view.show(edited);
    if(!expectInstalled){
        check(!ab->isEnabled()&&ab->getTooltip().containsIgnoreCase("not installed"),"supplied A with no Prism");
        ab->onClick();check(!view.usingReference(),"disabled compare must not switch");
        return;
    }
    view.keyPressed(KeyPress('A',ModifierKeys::commandModifier,0));
    view.keyPressed(KeyPress('Q'));
    check(commits==1,"B quantization write before audition");
    const auto savedB=JSON::toString(view.auditionScore()["notes"],true);
    view.setPlayhead(1.2);
    auto* grid = dynamic_cast<ComboBox*>(view.findChildWithID("grid-division"));
    auto* follow = dynamic_cast<TextButton*>(view.findChildWithID("follow-playhead"));
    check(grid && follow && grid->getNumItems()==20, "grid options and follow switch");
    check(closeEnough(gridQuarters(5),.25) && closeEnough(gridQuarters(11),1./3.) && closeEnough(gridQuarters(17),.75),"straight/triplet/dotted grid units");
    check(closeEnough(nearestGridBeat(7.65,4.,4.,1.5),8.) && closeEnough(nearestGridBeat(5.30,4.,3.,1./3.),5.+1./3.),"meter-relative grid");
    auto wheel=[&](int mods,float y){
        auto pos=Point<float>(550.f,300.f);
        MouseEvent m(Desktop::getInstance().getMainMouseSource(),pos,ModifierKeys(mods),
                     0,0,0,0,0,&view,&view,Time::getCurrentTime(),pos,Time::getCurrentTime(),1,false);
        MouseWheelDetails d{};d.deltaY=y;view.mouseWheelMove(m,d);
    };
    const auto earlier=viewport(view);
    wheel(ModifierKeys::ctrlModifier,.55f);
    const auto zoomed=viewport(view);
    check(zoomed[1]<earlier[1] && closeEnough(earlier[3],zoomed[3]),"Ctrl wheel zooms time");
    wheel(0,-.15f);
    const auto scrolled=viewport(view);
    check(scrolled[0]>zoomed[0] && closeEnough(scrolled[1],zoomed[1]),"wheel pans time");
    wheel(ModifierKeys::shiftModifier,.6f);
    const auto pitched=viewport(view);
    check(!closeEnough(scrolled[2],pitched[2]) && closeEnough(scrolled[0],pitched[0]),"Shift wheel scrolls pitch");
    follow->setToggleState(false,dontSendNotification);
    view.setPlayhead(0.);
    check(closeEnough(viewport(view)[0],pitched[0]),"unlit follow holds view");
    follow->setToggleState(true,dontSendNotification);follow->onClick();
    check(closeEnough(viewport(view)[0],0.),"lit follow brings cursor into view");
    const auto sameViewport=viewport(view);
    auto e=[&](Point<float> now,Point<float> down,bool dragged){
        return MouseEvent(Desktop::getInstance().getMainMouseSource(),now,ModifierKeys::leftButtonModifier,
                          0,0,0,0,0,&view,&view,Time::getCurrentTime(),down,Time::getCurrentTime(),1,dragged);
    };
    const Point<float> corner(335,225),finish(535,410);
    view.mouseDown(e(corner,corner,false));view.mouseDrag(e(finish,corner,true));view.mouseUp(e(finish,corner,true));
    const auto region=selectionText(view);
    check(region.contains("Selected range"),"marquee time/pitch range");
    int auditions=changes;
    ab->onClick();
    check(view.usingReference()&&ab->getButtonText().startsWith("A")&&changes==auditions+1,"switch native monitor to original");
    check(JSON::toString(view.auditionScore()["notes"],true)==expectedReference,"A guide consumes actual reference notes");
    check(viewport(view)==sameViewport&&selectionText(view)==region,"compare keeps zoom, pan and marquee");
    view.keyPressed(KeyPress('A',ModifierKeys::commandModifier,0));
    view.keyPressed(KeyPress(KeyPress::downKey));
    const auto editedA=JSON::toString(view.auditionScore()["notes"],true);
    check(commits==2 && editedA!=expectedReference,"A transpose commits to its draft");
    check(JSON::toString(canonical["prism_reference"]["notes"],true)==expectedReference
          &&JSON::toString(canonical["notes"],true)==savedB,"A edit preserves original A and working B");
    check(JSON::toString(prismReferenceScore(read(file))["notes"],true)==editedA,"edited A survives file reopen");
    view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));
    check(JSON::toString(view.auditionScore()["notes"],true)==expectedReference,"A undo");
    view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier|ModifierKeys::shiftModifier,0));
    check(JSON::toString(view.auditionScore()["notes"],true)==editedA,"A redo");
    ab->onClick();
    check(!view.usingReference()&&JSON::toString(view.auditionScore()["notes"],true)==savedB,"restore edited B and guide");
    check(viewport(view)==sameViewport&&selectionText(view)==region,"B retains viewport and selection");
    view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));check(commits==5,"B undo survives A editing");
    ab->onClick();
    check(JSON::toString(view.auditionScore()["notes"],true)==editedA,"B undo leaves A edits intact");
}
// Compare the actual VST3 renderer with independent renders of each archived score.
static String expectedGuide(const var& sheet,double rate){
    GuidePiano piano;
    MonitorNotes notes(sheet);
    const int64 first=std::llround(12.*rate),end=first+std::llround(2.*rate);
    uint64 hash=14695981039346656037ULL;
    for(int64 pos=first-137;pos<end+293;pos+=479){
        int count=(int)std::min<int64>(479,end+293-pos);
        AudioBuffer<float> buffer(2,count);buffer.clear();
        const auto start=std::max(pos,first),stop=std::min(end,pos+count);
        if(stop>start)notes.add(piano,buffer,(int)(start-pos),(int)(stop-start),rate,6.5+(start/rate-12.),1,1);
        for(int i=0;i<count;++i)for(int c=0;c<2;++c){
            const float sample=buffer.getSample(c,i);uint32 bits=0;
            std::memcpy(&bits,&sample,sizeof(bits));hash=(hash^bits)*1099511628211ULL;
        }
    }
    std::ostringstream out;out<<std::hex<<hash;return out.str();
}
static void linkedAudition(const File& file,const File& directory,const double rate){
    auto sheet=read(file);check(valid(sheet),"real paired score for live ARA");
    auto a=prismReferenceScore(sheet);check(a.isObject(),"missing genuine A");
    const auto expectedA=expectedGuide(a,rate),expectedB=expectedGuide(sheet,rate);
    check(expectedA!=expectedB,"use a fixture where A and B guide waveforms differ");
    ScoreTransportClient peer;peer.setScore(sheet["id"].toString(),file);
    auto until=Time::getMillisecondCounterHiRes()+10000;
    while(peer.read().state!=LinkState::connected&&Time::getMillisecondCounterHiRes()<until)Thread::sleep(20);
    check(peer.read().state==LinkState::connected,"link to selected ARA instance");
    check(peer.seek(7.25)==LinkState::connected,"native project seek");
    for(auto label:{"listen-B","listen-A","return-B"}){
        bool original=String(label)=="listen-A";
        check(peer.setMonitor(0.f,1.f,original)==LinkState::connected,"send ARA guide choice");
        Thread::sleep(260);
        check(directory.getChildFile(label).create().wasOk(),"request test render");
        auto report=directory.getChildFile(String(label)+".json");
        until=Time::getMillisecondCounterHiRes()+10000;
        while(!report.existsAsFile()&&Time::getMillisecondCounterHiRes()<until){Thread::sleep(20);peer.read();}
        auto data=JSON::parse(report.loadFileAsString());
        check(closeEnough(data["host_seek_s"],12.75),"project transport received source seek");
        std::cout<<label<<" ARA="<<data["output_hash"].toString()<<" expected="<<(original?expectedA:expectedB)<<"\n";
        check(data["output_hash"].toString()==(original?expectedA:expectedB),"real ARA guide does not match the active score");
        check((bool)data["state_byte_identical"],"audition accidentally modified archived B");
    }
    peer.releaseMonitor();
}
static void checkLockedProfiles(const File& fixture) {
    auto score=read(fixture);
    check(valid(score) && score["recognition_banks"]["B"]["profiles"].isObject(),"B profile fixture");
    score.getDynamicObject()->setProperty("file",fixture.getFullPathName());
    ScoreTheme skin;ScoreView view(skin);view.setSize(1280,680);
    var committed;
    view.onCommit=[&](const var& v,const String&){committed=v;return Result::ok();};
    view.show(score);
    auto stripFreeze=[](var notes){
        notes=notes.clone();
        for(auto& n:*notes.getArray())n.getDynamicObject()->removeProperty("qq_lock");
        return notes;
    };
    auto same=[](const var& a,const var& b){return JSON::toString(a,true)==JSON::toString(b,true);};
    {
        auto chord=copyForNoteEdit(score);
        auto unison=note(.2,.65,60,.55);
        const var voices(Array<var>{unison,unison.clone(),note(.2,.65,64,.7),note(.31,.59,60,.38),note(1.,1.3,67,.9)});
        chord.getDynamicObject()->setProperty("notes",voices);
        chord=toggleNoteProtection(chord,voices,{1},false);
        auto shown=scoreWithLocks(chord)["notes"];
        check(same(stripFreeze(shown),voices) && shown[1].hasProperty("qq_lock") && !shown[0].hasProperty("qq_lock"),"freeze only selected duplicate; chord and overlapping pitches intact");
        auto edited=shown.clone();
        edited[1].getDynamicObject()->setProperty("pitch_midi",72);
        edited[1].getDynamicObject()->setProperty("volume",.45);
        edited.getArray()->add(note(.28,.37,69,.8));
        chord=applyVisibleNoteEdit(chord,edited,false);
        check(same(scoreWithLocks(chord)["notes"],edited) && chord["locked_notes"].size()==1,"manual edit and insertion preserve all neighbours and lock only selected voice");
        auto second=copyForNoteEdit(chord);
        second.getDynamicObject()->setProperty("notes",voices);
        auto switched=scoreWithLocks(second)["notes"];
        check(same(switched.getArray()->getLast(),edited[1]) && switched.size()<voices.size()+1,"foreign detections within the frozen bar are hidden");
        auto thawed=toggleNoteProtection(second,switched,{switched.size()-1},false);
        check(same(scoreWithLocks(thawed)["notes"],stripFreeze(switched)) && !thawed.hasProperty("locked_notes"),"thaw in a different take preserves complete sounding chord");
        auto old=copyForNoteEdit(score);
        old.getDynamicObject()->setProperty("notes",voices);
        auto legacy=unison.clone();legacy.getDynamicObject()->setProperty("qq_lock","legacy");
        legacy.getDynamicObject()->setProperty("bar_from",0.);legacy.getDynamicObject()->setProperty("bar_to",2.);
        auto rest=legacy.clone();rest.getDynamicObject()->removeProperty("qq_lock");rest.getDynamicObject()->setProperty("qq_silence",true);
        old.getDynamicObject()->setProperty("locked_notes",Array<var>{legacy,rest});
        auto legacyShown=scoreWithLocks(old)["notes"];
        check(std::count_if(legacyShown.getArray()->begin(),legacyShown.getArray()->end(),[](const var& n){return n.hasProperty("qq_lock");})==1,"legacy locked voice survives; silence record does not become a note");
    }
    auto cycle=[&](int i) {
        auto* b=dynamic_cast<Button*>(view.findChildWithID("recognition-profile-"+String(i)));
        check(b && b->isEnabled(),"profile enabled");b->onClick();view.finishProfileSwitch();
        check(b->getToggleState(),"profile switched");
    };
    std::array<var,4> before;
    for(int i:{1,2,3,0}){cycle(i);before[i]=view.auditionScore()["notes"].clone();}
    view.keyPressed(KeyPress('F'));
    auto toggle=[&](var n) {
        ScrollBar *h=nullptr,*v=nullptr;
        for(auto* child:view.getChildren())if(auto* bar=dynamic_cast<ScrollBar*>(child)){
            if(bar->isVertical())v=bar;else h=bar;
        }
        check(h&&v,"roll bounds");
        const float t=(float)((double(n["start_s"])+double(n["end_s"]))/2.);
        Point<float> at(float(h->getX()+(t-h->getCurrentRangeStart())*h->getWidth()/h->getCurrentRangeSize()),
                        float(v->getY()+(127-v->getCurrentRangeStart()-int(n["pitch_midi"])+.5)*v->getHeight()/v->getCurrentRangeSize()));
        auto menu=view.createNoteMenu(at);
        PopupMenu::MenuItemIterator items(menu);
        while(items.next())if(items.getItem().itemID==6 && items.getItem().isEnabled){items.getItem().action();return;}
        throw std::runtime_error("lock action unavailable");
    };
    toggle(view.auditionScore()["notes"][0]);
    check(committed["locked_notes"].size()==1,"one locked note");
    const auto frozen=committed["locked_notes"][0].clone();
    auto lockIndex=[](const var& notes){
        for(int j=0;j<notes.size();++j)if(notes[j].hasProperty("qq_lock"))return j;
        throw std::runtime_error("frozen note missing");
    };
    for(int i:{3,2,1,0}){
        cycle(i);
        auto shown=view.auditionScore()["notes"];
        check(shown[lockIndex(shown)]["qq_lock"]==frozen["qq_lock"],"frozen note survives actual profile switch");
        if(i==0)check(same(stripFreeze(shown),before[i]),"return to the originating take preserves every neighbour");
        else for(const auto& n:*shown.getArray())if(!n.hasProperty("qq_lock"))
            check(double(n["end_s"])<=double(frozen["start_s"])+1.e-8 || double(n["start_s"])>=double(frozen["end_s"])-1.e-8,
                  "foreign mode cannot overlay its detections on the frozen passage");
    }
    auto persisted=JSON::parse(JSON::toString(committed,true));
    view.show({});view.show(persisted);view.keyPressed(KeyPress('F'));
    check(view.auditionScore()["notes"][0]["qq_lock"]==frozen["qq_lock"],"lock survived reload");
    cycle(2);
    // Select through the roll's real context menu without executing a command.
    const int bassIndex=lockIndex(view.auditionScore()["notes"]);
    auto displayed=view.auditionScore()["notes"][bassIndex];
    toggle(displayed);
    view.keyPressed(KeyPress(KeyPress::upKey));
    const auto transposed=view.auditionScore()["notes"][bassIndex].clone();
    check(int(transposed["pitch_midi"])==int(frozen["pitch_midi"])+1,"released note selected and editable");
    toggle(transposed);
    view.keyPressed(KeyPress(KeyPress::upKey));
    auto changed=view.auditionScore()["notes"][bassIndex].clone();
    check(int(changed["pitch_midi"])==int(frozen["pitch_midi"])+2 && changed.hasProperty("qq_lock"),"transpose while frozen");
    cycle(3);
    check(view.auditionScore()["notes"][lockIndex(view.auditionScore()["notes"])]["pitch_midi"]==changed["pitch_midi"],"edited note survives switch to Piano");
    auto expected=stripFreeze(view.auditionScore()["notes"]);
    toggle(changed);
    check(JSON::toString(view.auditionScore()["notes"],true)==JSON::toString(expected,true),"thaw in Piano keeps exactly the current audible take");
    cycle(1);cycle(3);
    check(JSON::toString(view.auditionScore()["notes"],true)==JSON::toString(expected,true),"thawed Piano edit retained on return");
    std::cout<<"Frozen bars, source neighbours, legacy locks, four recognition modes, reopen and thaw passed.\n";
}

static void checkFrozenBars(const File& fixture){
    auto raw=read(fixture);
    check(valid(raw),"saved score for frozen bars");
    raw.getDynamicObject()->setProperty("file",fixture.getFullPathName());
    auto make=[](double s,double e,int pitch){return note(s,e,pitch,.75);};
    auto score=copyForNoteEdit(raw);
    auto* obj=score.getDynamicObject();
    obj->removeProperty("locked_notes");
    obj->setProperty("duration",12.);
    score=scoreOnGrid(score,makeProjectGrid({0.,12.,1.,12.},12.,{{0.,0.},{20.,20.}},{{0.,4,4},{8.,3,4}},"fixture"));
    // Source barlines are at 3, 7 and 10 s. The 7 s bar begins in 3/4.
    const var source(Array<var>{make(3.1,3.6,63),make(4.,4.2,72),make(6.5,7.,64),make(10.,10.5,67)});
    score.getDynamicObject()->setProperty("notes",source);
    auto frozen=toggleNoteProtection(score,source,{0,2},false);
    auto original=scoreWithLocks(frozen)["notes"];
    check(original.size()==4 && int(original[1]["pitch_midi"])==72,"freeze preserves the current chord");
    auto foreign=copyForNoteEdit(frozen);
    foreign.getDynamicObject()->setProperty("notes",Array<var>{make(1.,9.,50),make(4.4,5.1,81),make(7.,7.5,78)});
    auto shown=scoreWithLocks(foreign)["notes"];
    check(shown.size()==5 && double(shown[0]["end_s"])==3. && double(shown[1]["start_s"])==7.
          && int(shown[2]["pitch_midi"])==78 && shown[3].hasProperty("qq_lock") && shown[4].hasProperty("qq_lock"),
          "foreign long note clipped on both boundaries; rests stay silent and 3/4 downbeat remains");
    auto edit=shown.clone();
    edit[3].getDynamicObject()->setProperty("pitch_midi",60);
    edit.getArray()->add(make(5.,5.7,74));
    foreign=applyVisibleNoteEdit(foreign,edit,false);
    auto fromDisk=JSON::parse(JSON::toString(foreign,true));
    check(JSON::toString(scoreWithLocks(fromDisk)["notes"],true)==JSON::toString(edit,true),"manual edits and new notes survive saved projection");
    auto thaw=toggleNoteProtection(fromDisk,edit,{3,4},false);
    check(scoreWithLocks(thaw)["notes"].size()==edit.size() && !thaw.hasProperty("locked_notes"),"unfreeze keeps audible edits in current mode");
    auto refreeze=toggleNoteProtection(thaw,scoreWithLocks(thaw)["notes"],{3},false);
    auto stale=copyForNoteEdit(frozen);stale.getDynamicObject()->setProperty("locked_notes",refreeze["locked_notes"]);
    auto other=scoreWithLocks(stale)["notes"];
    for(auto& n:*other.getArray())check(int(n["pitch_midi"])!=72,"old take-local exceptions cannot leak through a new freeze");

    // Check all displayed presets using independently enumerated bars from this saved project's ruler.
    const auto locks=raw["locked_notes"];
    check(locks.isArray() && locks.size()>0,"existing frozen notes");
    const auto& grid=raw["project_grid"];
    const double phase=grid["quarter_at_source_zero"],duration=raw["duration"];
    const auto signatures=grid["signatures"];
    std::vector<Range<double>> protectedBars;
    for(int i=0;i<signatures.size();++i){
        const auto row=signatures[i];
        const double width=4.*int(row["numerator"])/int(row["denominator"]);
        const double end=i+1<signatures.size()?double(signatures[i+1]["beat"]):secondsToBeat(raw,duration)+phase;
        for(double q=row["beat"];q<end-1.e-7;q+=width){
            const auto a=jmax(0.,beatToSeconds(raw,q-phase)),b=jmin(duration,beatToSeconds(raw,jmin(q+width,end)-phase));
            if(b-a<=1.e-6)continue;
            for(const auto& n:*locks.getArray())if(double(n["start_s"])<b-1.e-6 && double(n["end_s"])>a+1.e-6){
                protectedBars.emplace_back(a,b);break;
            }
        }
    }
    check(!protectedBars.empty(),"actual bar grid");
    ScoreTheme skin;ScoreView view(skin);view.setSize(1280,680);
    view.onCommit=[](const var&,const String&){return Result::ok();};
    view.show(raw);
    std::map<String,String> expected;
    for(const auto& n:*locks.getArray())if(n.hasProperty("qq_lock"))expected.emplace(n["qq_lock"].toString(),JSON::toString(n,true));
    auto verify=[&](String label){
        const auto rows=view.auditionScore()["notes"];
        std::map<String,String> actual;int outside=0;
        for(const auto& n:*rows.getArray()){
            if(n.hasProperty("qq_lock")){
                check(actual.emplace(n["qq_lock"].toString(),JSON::toString(n,true)).second,"frozen identity duplicated");
            }else{
                for(auto bar:protectedBars)
                    check(double(n["end_s"])<=bar.getStart()+1.e-6 || double(n["start_s"])>=bar.getEnd()-1.e-6,"new preset note inside a frozen bar");
                ++outside;
            }
        }
        check(actual==expected,"every frozen pitch, velocity and duration preserved");
        std::cout<<label<<": "<<actual.size()<<" frozen; "<<outside<<" outside; "<<protectedBars.size()<<" protected bars\n";
    };
    auto cycle=[&](int i){
        auto* button=dynamic_cast<Button*>(view.findChildWithID("recognition-profile-"+String(i)));
        check(button && button->isEnabled(),"preset enabled");button->onClick();view.finishProfileSwitch();
        check(button->getToggleState(),"preset actually switched");
    };
    verify("Saved B");
    for(int i:{1,2,3,0}){cycle(i);verify("B "+String(i));}
    auto* ab=dynamic_cast<Button*>(view.findChildWithID("prism-ab"));
    check(ab && ab->isEnabled(),"A/B selector enabled");ab->onClick();
    check(view.usingReference(),"actual Prism A page");
    for(int i:{0,1,2}){cycle(i);verify("Prism "+String(i));}
    ab->onClick();verify("Back to B");
}

static void checkProfiles(const File& source,const File& out){
    auto score=read(source);check(valid(score),"profile test score");
    score.getDynamicObject()->setProperty("file",source.getFullPathName());
    ScoreTheme skin;ScoreView view(skin);view.setLookAndFeel(&skin);view.setBounds(0,0,1280,620);
    view.onCommit=[](const var&,const String&){return Result::ok();};
    view.show(score);
    auto* dial=dynamic_cast<Slider*>(view.findChildWithID("recognition-sensitivity"));
    check(dial && dial->isRotary(),"inline sensitivity rotary");
    auto button=[&](int i){return dynamic_cast<TextButton*>(view.findChildWithID("recognition-profile-"+String(i)));};
    auto cycle=[&](int i,const String& key){
        auto* b=button(i);check(b&&b->isShowing()==view.isShowing()&&b->isEnabled(),"inline algorithm available");
        b->onClick();
        const auto active=view.usingReference()?view.auditionScore()["prism_defaults"]["profile"]:view.auditionScore()["analysis"]["algorithm"];
        check(active.toString()==key && b->getToggleState(),"native cached profile switch");
    };
    check(out.createDirectory().wasOk(),"UI preview output");
    const auto saved=JSON::toString(score["notes"],true);
    for(auto [i,key]: {std::pair<int,const char*>{3,"piano"},{2,"bass"},{1,"polyphonic"},{0,"auto"}})cycle(i,key);
    check(saved==JSON::toString(view.auditionScore()["notes"],true),"return to manual edits");
    auto* ab=dynamic_cast<TextButton*>(view.findChildWithID("prism-ab"));
    check(ab&&ab->isEnabled(),"A available");
    ab->onClick();cycle(2,"ac piano");cycle(1,"guitar dist");cycle(0,"general");ab->onClick();
    auto capture=[&](String name){
        auto file=out.getChildFile(name+".png");auto stream=file.createOutputStream();
        check(stream!=nullptr,"snapshot file");
        auto image=view.createComponentSnapshot(view.getLocalBounds());check(PNGImageFormat().writeImageToStream(image,*stream),"write snapshot");
    };
    for(int theme=0;theme<2;++theme){
        for(auto size:{Point<int>(1280,620),Point<int>(480,240)}){
            view.setSize(size.x,size.y);
            check(view.getLocalBounds().contains(dial->getBounds()) && dial->getHeight()>26,"rotary inside resized panel");
            check(!dial->getBounds().intersects(button(3)->getBounds()),"knob clears algorithms");
            auto* mixer=view.findChildWithID("monitor-mix-panel");
            for(auto id:{"original-db","guide-db"}){
                auto* gain=mixer->findChildWithID(id);
                auto children=gain->getChildren();
                auto label=std::find_if(children.begin(),children.end(),[](Component* child){return dynamic_cast<Label*>(child)!=nullptr;});
                check(label!=children.end() && (*label)->findColour(Label::textColourId)==skin.p.text,"dB readout follows active theme");
            }
            capture((skin.isLight()?"Light-":"Dark-")+String(size.x));
        }
        skin.toggle();view.refreshSkin();view.sendLookAndFeelChange();
    }
    auto gesture=[&](Point<float> p,Point<float> anchor,int mods,bool dragging){
        return MouseEvent(Desktop::getInstance().getMainMouseSource(),p,ModifierKeys(mods|ModifierKeys::leftButtonModifier),
                          0,0,0,0,0,dial,dial,Time::getCurrentTime(),anchor,Time::getCurrentTime(),1,dragging);
    };
    Point<float> a(12,25),b(12,7);
    dial->mouseDown(gesture(a,a,ModifierKeys::altModifier,false));dial->mouseUp(gesture(a,a,ModifierKeys::altModifier,false));
    check(closeEnough(dial->getValue(),60.),"Alt resets sensitivity to 60 percent");
    dial->mouseDown(gesture(a,a,0,false));dial->mouseDrag(gesture(b,a,0,true));
    check(closeEnough(dial->getValue(),70.),"normal rotary drag");
    dial->mouseDrag(gesture(b.translated(0,-2),a,ModifierKeys::shiftModifier,true));
    check(closeEnough(dial->getValue(),70.1),"Shift fine adjustment mid-drag without jumping");
    dial->mouseUp(gesture(b,a,0,true));
    view.setLookAndFeel(nullptr);
}
// Exercise the saved 1.4.45 capture and its freshly decoded original archive.
static void checkPrismPitch(const File& file,const File& captures){
    auto score=read(file);check(valid(score),"reference pitch score");
    score.getDynamicObject()->setProperty("file",file.getFullPathName());
    ScoreTheme skin;ScoreView view(skin);view.setLookAndFeel(&skin);view.setBounds(0,0,1280,620);
    view.onCommit=[](const var&,const String&){return Result::ok();};
    view.show(score);
    auto* ab=dynamic_cast<TextButton*>(view.findChildWithID("prism-ab"));
    check(ab && ab->isEnabled(),"Prism reference available");ab->onClick();
    for(auto [index,profile]:{std::pair<int,const char*>{1,"guitar dist"},{2,"ac piano"},{0,"general"}}){
        auto* selector=dynamic_cast<TextButton*>(view.findChildWithID("recognition-profile-"+String(index)));
        check(selector!=nullptr,"profile button");selector->onClick();
        const auto active=view.auditionScore();
        check(active["prism_defaults"]["profile"].toString()==profile,"active pitch profile");
        TextButton* pitch=nullptr;
        for(auto* child:view.getChildren())
            if(auto* b=dynamic_cast<TextButton*>(child); b && b->getButtonText()=="PITCH")pitch=b;
        check(pitch && pitch->isEnabled() && pitch->getToggleState(),"pitch layer active after profile switch");
        const auto fresh=JSON::parse(captures.getChildFile(String(profile)+".qqtake"));
        check(fresh["pitch_native"]["sha256"]==active["pitch_native"]["sha256"],"same original matrix");
        NativePitchLayer oldLayer,newLayer;oldLayer.configure(active);newLayer.configure(fresh);
        check(oldLayer.available() && newLayer.available(),"both captures available");
        for(auto [start,span]:{std::pair<double,double>{0.,double(score["duration"])},{23.,4.}}){
            auto paint=[&](NativePitchLayer& layer){
                Image image(Image::ARGB,1024,264,true);Graphics g(image);
                check(layer.draw(g,Colours::white,start,span,0,1024,0,3,false),"pitch draw failed");return image;
            };
            auto a=paint(oldLayer),b=paint(newLayer);int visible=0;
            for(int y=0;y<a.getHeight();++y)for(int x=0;x<a.getWidth();++x){
                auto pixel=a.getPixelAt(x,y);
                check(pixel==b.getPixelAt(x,y),"saved pitch differs from the new capture");
                if(pixel.getAlpha())++visible;
            }
            check(visible>0,"empty pitch image");
            std::cout<<profile<<" at "<<start<<" s / "<<span<<" s: "<<visible<<" matching visible pixels\n";
        }
    }
    view.setLookAndFeel(nullptr);
}
static void checkMidiMonitoring(){
    using namespace qqprism_bridge;
    var sheet(new DynamicObject());
    Array<var> notes{ note(0,1.5,60,.5),note(1.25,1.8,64,1.),note(1.5,2.5,60,.75),note(6,7,81,.1) };
    sheet.getDynamicObject()->setProperty("notes",notes);
    auto source=std::make_shared<MidiSource>();
    auto build=[&]{return std::make_unique<MidiSchedule>(sheet,1.,1.,5.,2.);};
    source->publish(nullptr,build());
    MidiSender sender;
    using Events=std::vector<std::array<int,3>>;
    auto run=[&](int frame,int count,bool play,const Events& expected){
        MidiBuffer midi;
        AudioPlayHead::PositionInfo pos;pos.setTimeInSamples(frame);pos.setIsPlaying(play);
        sender.render(midi,source.get(),pos,100.,count);
        Events actual;
        for(const auto meta:midi){
            auto m=meta.getMessage();actual.push_back({meta.samplePosition,m.getNoteNumber(),(int)m.getVelocity()});
        }
        check(actual==expected,"MIDI offset/pitch/velocity mismatch");
    };
    run(490,60,true,{{10,60,64}});run(550,50,true,{{0,64,127}});
    run(600,25,true,{{0,60,0},{0,60,95}});run(625,20,false,{{0,60,0},{0,64,0}});
    run(625,20,false,{});run(625,25,true,{{0,60,95},{0,64,127}});
    run(550,40,true,{{0,60,0},{0,64,0},{0,60,64},{0,64,127}});
    run(680,21,true,{{0,60,0},{0,64,0},{0,60,95},{20,60,0}});
    run(701,10,true,{});run(500,10,true,{{0,60,64}});
    source->publish(nullptr,{});run(510,10,true,{{0,60,0}});
    source->publish(nullptr,build());run(520,10,true,{{0,60,64}});
    source->publish(nullptr,build());run(530,10,true,{{0,60,0},{0,60,64}});
    run(540,10,false,{{0,60,0}});
    source->preview(72,.5f);run(540,5,false,{{0,72,64}});
    source->preview(74,.8f);run(540,5,false,{{0,72,0},{0,74,102}});
    run(540,5,true,{{0,74,0},{0,60,64}});
    announceMidiSource("test-A",source);
    check(findMidiSource("test-A").second==source && !findMidiSource("test-B").second,"Pairing isolation");
    source->publish(nullptr,{});check(!findMidiSource("test-A").second,"Disabled source");
}
static void checkWriteLatency(const File& fixture,const File& directory){
    check(directory.createDirectory().wasOk(),"latency scratch directory");
    auto score=read(fixture);
    check(valid(score),"latency source score");
    const auto file=directory.getNonexistentChildFile("write-test",".qqscore");
    score.getDynamicObject()->setProperty("file",file.getFullPathName());
    check(saveRevision(file,score,{}).wasOk(),"save isolated fixture");
    ScoreTheme skin;ScoreView view(skin);view.setSize(1280,800);
    double saveMs=0,guideMs=0;
    NoteFileCache noteCache;
    var lastSaved;
    view.onCommit=[&](const var& next,const String& previous){
        auto since=Time::getMillisecondCounterHiRes();
        auto result=saveRevision(file,next,previous,nullptr,&noteCache);
        saveMs=Time::getMillisecondCounterHiRes()-since;
        if(result.wasOk())lastSaved=next;
        return result;
    };
    view.onAuditionChanged=[&]{
        auto since=Time::getMillisecondCounterHiRes();
        MonitorNotes guide(view.auditionScore());
        guideMs=Time::getMillisecondCounterHiRes()-since;
    };
    view.show(score);
    ScrollBar *h=nullptr,*v=nullptr;
    for(auto* child:view.getChildren())if(auto* bar=dynamic_cast<ScrollBar*>(child))
        (bar->isVertical()?v:h)=bar;
    check(h && v,"latency roll bounds");
    // Find an empty visible cell for repeated double-clicks without changing the source arrangement.
    const auto shown=view.auditionScore()["notes"];
    Point<float> point;
    for(int row=0;row<roundToInt(v->getCurrentRangeSize()) && point.isOrigin();++row)
        for(int col=1;col<20 && point.isOrigin();++col){
            const int pitch=127-roundToInt(v->getCurrentRangeStart())-row;
            const double t=h->getCurrentRangeStart()+col*h->getCurrentRangeSize()/21.;
            bool busy=false;
            for(auto& n:*shown.getArray())if(int(n["pitch_midi"])==pitch && double(n["start_s"])<=t+.03 && double(n["end_s"])>=t-.03){busy=true;break;}
            if(!busy)point={h->getX()+float(col*h->getWidth()/21.),v->getY()+float((row+.5)*v->getHeight()/v->getCurrentRangeSize())};
        }
    check(!point.isOrigin(),"empty note cell");
    auto event=[&](Point<float> at,int mods,int clicks,bool dragged){
        return MouseEvent(Desktop::getInstance().getMainMouseSource(),at,ModifierKeys(ModifierKeys::leftButtonModifier|mods),
                          0,0,0,0,0,&view,&view,Time::getCurrentTime(),point,Time::getCurrentTime(),clicks,dragged);
    };
    const int count=shown.size();
    std::cout<<"source note count "<<count<<", file bytes "<<file.getSize()<<"\n";
    for(int i=0;i<32;++i){
        auto t0=Time::getMillisecondCounterHiRes();
        if(i%2==0)view.mouseDoubleClick(event(point,0,2,false));
        else{
            const auto end=point.translated(32.f,0.f);
            view.mouseDown(event(point,ModifierKeys::altModifier,1,false));
            view.mouseDrag(event(end,ModifierKeys::altModifier,1,true));
            view.mouseUp(event(end,ModifierKeys::altModifier,1,true));
        }
        const auto total=Time::getMillisecondCounterHiRes()-t0;
        check(view.auditionScore()["notes"].size()==count+1,"gesture actually added a note");
        std::cout<<(i%2==0?"double":"drag")<<","<<total<<","<<saveMs<<","<<guideMs<<"\n";
        view.keyPressed(KeyPress('Z',ModifierKeys::commandModifier,0));
        check(view.auditionScore()["notes"].size()==count,"undo restores the fixture");
    }
    const auto control=directory.getNonexistentChildFile("full-write","").getChildFile(file.getFileName());
    check(control.getParentDirectory().createDirectory().wasOk(),"create comparison directory");
    check(saveRevision(control,lastSaved,{}).wasOk() && control.hasIdenticalContentTo(file),
          "cache preserves complete score byte for byte including both takes and frozen notes");
    const auto originalRevision=lastSaved["revision"].toString();
    auto changed=copyForNoteEdit(lastSaved);
    auto changedOriginal=changed["original"].clone();
    auto& firstOriginal=changedOriginal.getArray()->getReference(0);
    firstOriginal.getDynamicObject()->setProperty("volume",.321);
    changed.getDynamicObject()->setProperty("original",changedOriginal);
    changed.getDynamicObject()->setProperty("revision",Uuid().toString());
    check(saveRevision(file,changed,originalRevision,nullptr,&noteCache).wasOk()
          && saveRevision(control,changed,originalRevision).wasOk() && control.hasIdenticalContentTo(file),
          "a replaced source array encodes fresh content");
    const auto revision=changed["revision"].toString();
    auto external=file.loadFileAsString().replace(revision,String::repeatedString("x",revision.length()));
    check(file.replaceWithText(external,false,false,nullptr),"external same-length revision");
    check(saveRevision(file,changed,revision,nullptr,&noteCache).failed() && file.loadFileAsString()==external,
          "cached edit preserves a competing writer's revision");
}
int main(int argc,char** argv){
    try{
        if(argc==4 && String(argv[1])=="--render-manual"){
            ScopedJuceInitialiser_GUI gui;
            const File source(String::fromUTF8(argv[2])), destination(String::fromUTF8(argv[3]));
            auto score=read(source);
            check(valid(score) && !destination.exists(),"supply a score and a new PNG path");
            score.getDynamicObject()->setProperty("file",source.getFullPathName());
            ScoreTheme theme;
            ScoreView view(theme);
            view.setLookAndFeel(&theme);
            view.setBounds(0,0,1280,680);
            view.setEnglish(false);
            view.show(score);
            auto stream=destination.createOutputStream();
            check(stream && PNGImageFormat().writeImageToStream(view.createComponentSnapshot(view.getLocalBounds()),*stream),
                  "render score editor for user manual");
            return 0;
        }
        if(argc==3 && String(argv[1])=="--frozen-bars"){
            ScopedJuceInitialiser_GUI gui;checkFrozenBars(File(String::fromUTF8(argv[2])));return 0;
        }
        if(argc==4 && String(argv[1])=="--write-latency"){
            ScopedJuceInitialiser_GUI gui;
            checkWriteLatency(File(String::fromUTF8(argv[2])),File(String::fromUTF8(argv[3])));
            return 0;
        }
        if(argc==2&&String(argv[1])=="--midi-output"){checkMidiMonitoring();std::cout<<"MIDI transport, trim/stretch, velocity, boundaries, stop, chase, loop and pairing passed.\\n";return 0;}
        if(argc==4&&String(argv[1])=="--prism-pitch"){
            ScopedJuceInitialiser_GUI init;
            checkPrismPitch(File(String::fromUTF8(argv[2])),File(String::fromUTF8(argv[3])));
            return 0;
        }
        if(argc==3&&String(argv[1])=="--locked-profiles"){
            ScopedJuceInitialiser_GUI gui;checkLockedProfiles(File(String::fromUTF8(argv[2])));return 0;
        }
        if(argc==4&&String(argv[1])=="--profiles"){
            ScopedJuceInitialiser_GUI init;
            checkProfiles(File(String::fromUTF8(argv[2])),File(String::fromUTF8(argv[3])));
            std::cout<<"Cached A/B switching, rotary gestures and responsive layouts passed.\n";return 0;
        }
        if(argc==5&&String(argv[1])=="--linked-ab"){
            linkedAudition(File(String::fromUTF8(argv[2])),File(String::fromUTF8(argv[3])),String(argv[4]).getDoubleValue());
            return 0;
        }
        check(argc==2||argc==3||argc==4,"pass output MIDI path, optional --installed or --missing and optional real example");
        const ClipTimes placement{6.5,2.,12.,2.};
        const auto grid=makeProjectGrid(placement,14.,{{0.,0.},{10.,20.},{12.75,24.125},{15.25,29.125}},
            {{0.,4,4},{20.,3,4},{26.,6,8}},"ara-musical-context");
        check(closeEnough(11.,grid["quarter_at_source_zero"]),"quarter phase");
        check((int)grid["signatures"][1]["bar"]==6 && (int)grid["signatures"][2]["bar"]==8,"meter-change bars");
        var score(new DynamicObject());auto* s=score.getDynamicObject();
        s->setProperty("format","qq-score-1");s->setProperty("id","one");s->setProperty("revision","one");s->setProperty("duration",14.);
        const var rows(Array<var>{note(1.,1.1,40,1.),note(6.25,6.75,60,.8),note(7.25,8.75,67,.9)});
        s->setProperty("notes",rows);s->setProperty("original",rows);
        score=scoreOnGrid(score,grid);check(valid(score),"project score validity");
        check(closeEnough(24.125,secondsToBeat(score,7.25)+11.),"tempo-change anchor");
        check(closeEnough(8.125,beatToSeconds(score,25.875-11.)),"inverse post-step tempo");
        check(closeEnough(12.75,*placement.projectForSeek(7.25)),"mouse to project transport");
        check(closeEnough(7.25,*placement.sourceAt(12.75)),"project playhead to view");
        auto out=File::getCurrentWorkingDirectory().getChildFile(String::fromUTF8(argv[1]));
        check(writeMidi(out,score).wasOk(),"MIDI writer");auto stream=out.createInputStream(); MidiFile midi;
        check(stream&&midi.readFrom(*stream,false)&&midi.getTimeFormat()==960,"MIDI readback");
        Array<double> timings;Array<int> pitches;
        for(const auto* event:*midi.getTrack(1)){
            if(event->message.isNoteOnOrOff()){timings.add(event->message.getTimeStamp());pitches.add(event->message.getNoteNumber());}
        }
        check(timings==Array<double>{22080,22440,23160,25560},"trim / project tick placement");
        check(pitches==Array<int>{60,60,67,67},"event intersection");
        Array<int> bpms;Array<double> meterTicks;
        for(const auto* event:*midi.getTrack(0)){
            const auto& msg=event->message;
            if(msg.isTempoMetaEvent())bpms.add(roundToInt(60./msg.getTempoSecondsPerQuarterNote()));
            if(msg.isTimeSignatureMetaEvent())meterTicks.add(msg.getTimeStamp());
        }
        check(bpms==Array<int>{120,90,120},"conductor tempos");
        check(meterTicks==Array<double>{0,19200,24960},"conductor meter ticks");
        const ClipTimes stretched{1.,2.,5.,4.};
        check(closeEnough(7.,*stretched.projectForSeek(2.))&&closeEnough(2.,*stretched.sourceAt(7.)),"stretched transport");
        GuidePiano piano;
        for(const double rate:{22050.,48000.,96000.}){
            AudioBuffer<float> full(2,4096),parts(2,4096);full.clear();parts.clear();
            piano.addNote(full,0,4096,rate,0,.003,.05,60,.75f,1.f);
            for(int pos=0;pos<4096;pos+=127)piano.addNote(parts,pos,std::min(127,4096-pos),rate,pos/rate,.003,.05,60,.75f,1.f);
            check(full.getMagnitude(0,4096)>.1f,"guide silence");
            for(int i=0;i<4096;++i)check(std::abs(full.getSample(0,i)-parts.getSample(1,i))<1.e-6,"guide continuity across seeks");
            AudioBuffer<float> quiet(2,128);quiet.clear();
            piano.addNote(quiet,0,128,rate,.2,0,.05,60,1.f,1.f);
            check(quiet.getMagnitude(0,128)==0,"guide release tail");
        }
        if(argc>=3){
            ScopedJuceInitialiser_GUI init;
           #if JUCE_WINDOWS
            const auto frame=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,L"STATIC",L"QQ Daddy",
                WS_OVERLAPPEDWINDOW,-24000,-24000,900,600,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
            check(frame!=nullptr,"create test frame");
            const auto child=CreateWindowExW(0,L"STATIC",L"",WS_CHILD|WS_VISIBLE,0,30,855,510,frame,nullptr,GetModuleHandleW(nullptr),nullptr);
            ShowWindow(frame,SW_SHOWNOACTIVATE);
            check(qqprism_bridge::floatingEditorWindow(child)==frame,"separate QQ Daddy frame eligible");
            qqprism_bridge::restoreFloatingEditor(child);
            RECT restored{};GetWindowRect(frame,&restored);
            MONITORINFO monitor{sizeof(MONITORINFO)};
            check(GetMonitorInfoW(MonitorFromWindow(frame,MONITOR_DEFAULTTONEAREST),&monitor),"floating window monitor");
            check(restored.top>=monitor.rcWork.top && restored.top<monitor.rcWork.bottom-24,"restored title bar is reachable");
            ShowWindow(frame,SW_MAXIMIZE);
            RECT client{};GetClientRect(frame,&client);
            SetWindowPos(child,nullptr,0,0,client.right,client.bottom,SWP_NOACTIVATE|SWP_NOZORDER);
            check(IsZoomed(frame)!=FALSE,"test frame starts maximized");
            qqprism_bridge::FloatingFrame sizing;
            check(sizing.maximize(child),"fit a real owned Win32 editor frame");
            RECT target=qqprism_bridge::fittedWorkArea(monitor,false);
            RECT visible{}; check(SUCCEEDED(DwmGetWindowAttribute(frame,DWMWA_EXTENDED_FRAME_BOUNDS,&visible,sizeof(visible))),"DWM bounds available");
            check(std::abs(visible.bottom-target.bottom)<=2 && std::abs(visible.top-target.top)<=2,"visible maximized frame fits this monitor");
            MONITORINFO second{sizeof(MONITORINFO),{-2560,-240,0,1200},{-2560,-240,0,1140},0};
            check(qqprism_bridge::fittedWorkArea(second,false).bottom==1140,"second monitor reserves its pinned taskbar");
            second.rcWork.bottom=1198;
            check(qqprism_bridge::fittedWorkArea(second,true).bottom==1200,"auto-hidden bottom bar uses full height");
            second.rcWork.left+=72;second.rcWork.bottom=1200;
            check(qqprism_bridge::fittedWorkArea(second,false).left==-2488,"left taskbar work area is retained");

            qqprism_bridge::restoreFloatingEditor(child);
            check(IsZoomed(frame)==FALSE,"disabling auto-maximize restores the floating window");
            SetWindowTextW(frame,L"Cubase Pro Project - QQ Daddy");
            check(qqprism_bridge::floatingEditorWindow(child)==nullptr,"docked project ineligible");
            check(!qqprism_bridge::closeFloatingEditor(child),"a docked view cannot close a project");
            SetWindowTextW(frame,L"QQ Daddy");
            check(qqprism_bridge::closeFloatingEditor(child),"close action targets the floating editor");
            MSG message{};
            check(PeekMessageW(&message,frame,WM_CLOSE,WM_CLOSE,PM_REMOVE)!=FALSE,"native editor received close");
            DispatchMessageW(&message);
            check(!IsWindow(frame),"floating editor closed");
           #endif
            checkSelectionHarmony(score.clone(),out.getSiblingFile("selection-chord-preview.png"));
            checkNoteGestures(score.clone());
            if(String(argv[2])=="--installed")checkNoteGestures(score.clone(),true);
            checkEditor(score,out,String(argv[2])=="--installed",argc==4?File::getCurrentWorkingDirectory().getChildFile(String::fromUTF8(argv[3])):File());
        }
        std::cout<<"Project grid, sixteenth phase, bars, absolute MIDI, event trim, seek and guide continuity passed.\n";
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
