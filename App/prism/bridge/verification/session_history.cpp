#include "Plugin.h"
#include "MonitorState.h"
#include "ScoreView.h"
#include "../../host/HostCallbacks.h"
#include <iostream>

using namespace juce;
using namespace ARA;
using namespace qqprism_bridge;
using namespace qqscore;

static void require(bool ok, const char* reason) {
    if (!ok) throw std::runtime_error(reason);
}

class MonitorNotifications final : public Host::ModelUpdateControllerInterface {
public:
    int signals = 0;
    void notifyAudioSourceAnalysisProgress(ARAAudioSourceHostRef, ARAAnalysisProgressState, float) noexcept override {}
    void notifyAudioSourceContentChanged(ARAAudioSourceHostRef,const ARAContentTimeRange*,ContentUpdateScopes) noexcept override {}
    void notifyAudioModificationContentChanged(ARAAudioModificationHostRef,const ARAContentTimeRange*,ContentUpdateScopes) noexcept override {}
    void notifyDocumentDataChanged() noexcept override {}
    void notifyPlaybackRegionContentChanged(ARAPlaybackRegionHostRef, const ARAContentTimeRange*, ContentUpdateScopes flags) noexcept override {
        if (flags.affectSamples()) ++signals;
    }
};

static void run(const ARAFactory& factory, const File& fixture) {
    AudioAccess access;
    ArchiveAccess archive;
    archive.id = factory.documentArchiveID;
    MonitorNotifications notifications;
    Host::DocumentControllerHostInstance host{&access,&archive,nullptr,&notifications,nullptr};
    const SizedStruct<ARA_STRUCT_MEMBER(ARADocumentProperties,name)> props{"History regression"};
    auto* instance = factory.createDocumentControllerWithDocument(&host,&props);
    Host::DocumentController dc(instance);
    auto* core = PlugIn::fromRef<PlugIn::DocumentController>(instance->documentControllerRef);
    auto& doc = *Document::getSpecialisedDocumentController<Document>(core);
    dc.beginEditing();
    Wave wave(48000,48000*8);
    const ARAColor colour{.2f,.3f,.4f};
    const SizedStruct<ARA_STRUCT_MEMBER(ARAMusicalContextProperties,color)> cp{"context",0,&colour};
    int handles[7]{};
    const auto context=dc.createMusicalContext(reinterpret_cast<ARAMusicalContextHostRef>(&handles[0]),&cp);
    const SizedStruct<ARA_STRUCT_MEMBER(ARARegionSequenceProperties,color)> sp{"track",0,context,&colour};
    const auto seq=dc.createRegionSequence(reinterpret_cast<ARARegionSequenceHostRef>(&handles[1]),&sp);
    const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioSourceProperties,channelArrangement)> ap{"source","S",wave.frames,48000.,1,kARAFalse,kARAChannelArrangementUndefined,nullptr};
    const auto source=dc.createAudioSource(reinterpret_cast<ARAAudioSourceHostRef>(&wave),&ap);
    auto sheet=qqscore::read(fixture);
    require(valid(sheet),"invalid fixture");
    auto notes=var(Array<var>{note(.2,1.5,60,.8)});
    sheet.getDynamicObject()->setProperty("notes",notes);
    sheet.getDynamicObject()->setProperty("original",notes);
    sheet.getDynamicObject()->removeProperty("file");
    var rows{Array<var>()};
    ARAAudioModificationRef mods[2]{};
    ARAPlaybackRegionRef regions[2]{};
    for(int i=0;i<2;++i) {
        auto id=i?"Second":"First";
        const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioModificationProperties,persistentID)> mp{id,id};
        mods[i]=dc.createAudioModification(source,reinterpret_cast<ARAAudioModificationHostRef>(&handles[2+i]),&mp);
        const SizedStruct<ARA_STRUCT_MEMBER(ARAPlaybackRegionProperties,color)> rp{kARAPlaybackTransformationNoChanges,0.,8.,0.,8.,context,seq,id,&colour};
        regions[i]=dc.createPlaybackRegion(mods[i],reinterpret_cast<ARAPlaybackRegionHostRef>(&handles[4+i]),&rp);
        var row(new DynamicObject); row.getDynamicObject()->setProperty("modification",id);
        row.getDynamicObject()->setProperty("score",sheet); rows.getArray()->add(row);
    }
    var payload(new DynamicObject);
    payload.getDynamicObject()->setProperty("format","qq-project-scores-1");
    payload.getDynamicObject()->setProperty("regions",rows);
    const auto json=JSON::toString(payload,true);
    const auto hash=SHA256(json.toRawUTF8(),json.getNumBytesAsUTF8()).getRawData();
    const auto prefix=*encodeSessionState(Uuid().toDashedString().toStdString());
    MemoryOutputStream bytes;
    bytes.write(prefix.data(),prefix.size());bytes.write("QQSCORE1",8);bytes.write(hash.getData(),32);
    bytes.write(json.toRawUTF8(),json.getNumBytesAsUTF8());
    auto firstByte=static_cast<const ARAByte*>(bytes.getData());
    ArchiveAccess::Bytes state(firstByte,firstByte+bytes.getDataSize());
    require(dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&state),nullptr),"restore");
    dc.endEditing();
    auto all=doc.getDocument()->getRegionSequences().front()->getPlaybackRegions();
    ARAPlaybackRegion* selected=all.front();
    ScoreTheme skin;
    std::unique_ptr<ScoreView> view;
    int auditioned=-1;
    auto bind=[&](int which){
        selected=all.at(which);
        view->showDocumentScore(doc.scoreForView(*selected),doc.monitorKey(*selected),doc.historyFor(*selected));
    };
    auto open=[&] {
        view=std::make_unique<ScoreView>(skin);
        view->setSize(1000,560);
        view->onDocumentNoteEdit=[&](const var& s,const String& previous,NoteEdit action){
            return doc.editScore(*selected,s,previous,nullptr,action);
        };
        view->onPreviewNote=[&](int pitch,float,float){auditioned=pitch;};
        bind(0);
    };
    auto key=[&](int code,int modifiers){view->keyPressed(KeyPress(code,modifiers,0));};
    auto transpose=[&] {
        key('A',ModifierKeys::commandModifier);
        key(KeyPress::upKey,0);
    };
    auto checkSound=[&](int pitch) {
        require(int(doc.scoreFor(*selected)["notes"][0]["pitch_midi"])==pitch,"stored MIDI pitch");
        require(int(view->auditionScore()["notes"][0]["pitch_midi"])==pitch,"displayed MIDI pitch");
        const auto listeners=std::atomic_load(&doc.renderModel->audition);
        const auto m=listeners->at(selected);
        AudioBuffer<float> actual(1,4096),expected(1,4096);actual.clear();expected.clear();
        m->notes->add(*m->piano,actual,0,4096,48000.,.2,m->guide);
        GuidePiano piano;
        piano.addNote(expected,0,4096,48000.,.2,.2,1.5,pitch,float(.8),1.);
        require(expected.getMagnitude(0,0,4096)>.01,"silent comparison");
        actual.addFrom(0,0,expected,0,0,4096,-1.f);
        require(actual.getMagnitude(0,0,4096)<1.e-6f,"guide audio differs from displayed pitch");
        dc.notifyModelUpdates();
    };
    open();
    // Drive the same ScoreView handlers that a host editor uses. The ARA
    // document stays alive while the entire editor instance is destroyed.
    auto bars=[&] {
        std::pair<ScrollBar*,ScrollBar*> result{};
        for(auto* child:view->getChildren())
            if(auto* bar=dynamic_cast<ScrollBar*>(child))
                (bar->isVertical()?result.second:result.first)=bar;
        require(result.first && result.second,"piano-roll scroll bars");
        return result;
    };
    auto mouse=[&](Point<float> at,int flags,Point<float> origin,bool dragged=false){
        auto now=Time::getCurrentTime();
        return MouseEvent(Desktop::getInstance().getMainMouseSource(),at,ModifierKeys(flags),
                          0,0,0,0,0,view.get(),view.get(),now,origin,now,1,dragged);
    };
    auto laneHeight=[&]{auto [h,v]=bars();return h->getY()-v->getBottom()-6;};
    auto velocityOfNote=[&] {
        const auto stored=doc.scoreFor(*selected)["notes"][0];
        require(double(stored["start_s"])==.2 && double(stored["end_s"])==1.5
                && int(stored["pitch_midi"])==60,"velocity edit changed timing or pitch");
        auto value=roundToInt(double(stored["volume"])*127);
        require(roundToInt(double(view->auditionScore()["notes"][0]["volume"])*127)==value,
                "audition and document velocities differ");
        return value;
    };
    const int left=ModifierKeys::leftButtonModifier;
    const int chord=ModifierKeys::ctrlModifier|ModifierKeys::shiftModifier;
    const int undoMods=ModifierKeys::commandModifier;
    const int redoMods=undoMods|ModifierKeys::shiftModifier;
    const auto [h,v]=bars();
    const int initialHeight=laneHeight();
    require(initialHeight>=20,"velocity lane not visible");
    auto* toggle=dynamic_cast<Button*>(view->findChildWithID("velocity-lane"));
    require(toggle && toggle->getToggleState(),"missing lane toggle");
    toggle->setToggleState(false,sendNotificationSync);
    require(h->getY()==v->getBottom(),"hidden velocity lane still consumes space");
    toggle->setToggleState(true,sendNotificationSync);
    require(laneHeight()==initialHeight,"reopening the lane lost height");
    const Point<float> divider(float(h->getX()+20),float(v->getBottom()+2));
    auto raised=divider.translated(0,-18);
    view->mouseDown(mouse(divider,left,divider));
    view->mouseDrag(mouse(raised,left,divider,true));
    view->mouseUp(mouse(raised,0,divider,true));
    const int resizedHeight=laneHeight();
    require(resizedHeight==initialHeight+18,"velocity divider failed to resize");
    auto xAt=[&](double seconds){return float(h->getX()+(seconds-h->getCurrentRangeStart())
                                                        *h->getWidth()/h->getCurrentRangeSize());};
    const Point<float> bar(xAt(.2)+1,float(h->getY()-1-resizedHeight/3));
    const int clicked=1+roundToInt((h->getY()-1-bar.y)*126./(resizedHeight-1));
    const int originalVelocity=velocityOfNote();
    view->mouseDown(mouse(bar,left,bar));
    require(velocityOfNote()==clicked,"velocity not set on initial mouse press");
    auto elsewhere=bar.translated(0,-15);
    view->mouseDrag(mouse(elsewhere,left,bar,true));
    view->mouseUp(mouse(elsewhere,0,bar,true));
    require(velocityOfNote()==clicked,"lane click changed again while dragging");
    const Point<float> noteBody(xAt(.85),float(v->getY()+(127-v->getCurrentRangeStart()-60+.5)
                                                *v->getHeight()/v->getCurrentRangeSize()));
    view->mouseMove(mouse(noteBody,0,noteBody));
    require(view->getMouseCursor()==MouseCursor::NormalCursor,"note body hover cursor");
    view->modifierKeysChanged(ModifierKeys(chord));
    auto speaker=view->getMouseCursor();
    require(speaker!=MouseCursor::NormalCursor && speaker!=MouseCursor::LeftRightResizeCursor,
            "stationary note hover did not change to velocity cursor");
    view->modifierKeysChanged(ModifierKeys());
    require(view->getMouseCursor()==MouseCursor::NormalCursor,"speaker cursor stuck after release");
    view->mouseMove(mouse(noteBody,chord,noteBody));
    require(view->getMouseCursor()==speaker,"holding modifiers before hovering");
    auto louder=noteBody.translated(0,-16);
    view->mouseDown(mouse(noteBody,left|chord,noteBody));
    view->mouseDrag(mouse(louder,left|chord,noteBody,true));
    view->mouseUp(mouse(louder,chord,noteBody,true));
    require(velocityOfNote()==clicked+12,"Ctrl+Shift drag velocity");
    view.reset();open();
    require(laneHeight()==resizedHeight,"lane height lost after closing editor");
    key('Z',undoMods);require(velocityOfNote()==clicked,"undo drag after reopening editor");
    key('Z',undoMods);require(velocityOfNote()==originalVelocity,"undo click after reopening editor");
    view.reset();open();
    key('Z',redoMods);require(velocityOfNote()==clicked,"redo lane click after closing editor");
    key('Z',redoMods);require(velocityOfNote()==clicked+12,"redo velocity drag after closing editor");
    bind(1);require(velocityOfNote()==originalVelocity && !doc.historyFor(*selected)->canApply(NoteEdit::undo),
                    "velocity leaked across ARA modifications");
    bind(0);key('Z',undoMods);key('Z',undoMods);
    std::cout<<"Velocity: "<<originalVelocity<<" -> "<<clicked<<" -> "<<clicked+12
             <<"; cursor, click, drag, lane resizing, undo/redo after editor recreation and track isolation passed.\n";
    require(doc.setMonitor(&doc,selected,0,1,false).wasOk(),"enable guide");
    checkSound(60);
    int previousNotifications=notifications.signals;
    transpose();checkSound(61);require(auditioned==61,"first key preview");
    require(notifications.signals>previousNotifications,"missing render invalidation");
    transpose();checkSound(62);require(auditioned==62,"second key preview");
    key('Z',ModifierKeys::commandModifier);checkSound(61);
    ArchiveAccess::Bytes saved;
    require(dc.storeObjectsToArchive(reinterpret_cast<ARAArchiveWriterHostRef>(&saved),nullptr),"project save");
    view.reset();open();
    key('Z',ModifierKeys::commandModifier|ModifierKeys::shiftModifier);checkSound(62);
    bind(1);require(!doc.historyFor(*selected)->canApply(NoteEdit::undo),"history leaked to another modification");
    key('Z',ModifierKeys::commandModifier);bind(0);
    key('Z',ModifierKeys::commandModifier);checkSound(61);
    key('Z',ModifierKeys::commandModifier);checkSound(60);
    transpose();checkSound(61);
    require(!doc.historyFor(*selected)->canApply(NoteEdit::redo),"redo survived divergent edit");
    view.reset();doc.clearMonitor(&doc);
    dc.beginEditing();
    for(int i=0;i<2;++i){dc.destroyPlaybackRegion(regions[i]);dc.destroyAudioModification(mods[i]);}
    dc.destroyAudioSource(source);dc.destroyRegionSequence(seq);dc.destroyMusicalContext(context);dc.endEditing();
    dc.destroyDocumentController();
}

int main(int argc,char** argv) {
    try {
        require(argc==2,"pass a QQ score fixture");
        ScopedJuceInitialiser_GUI gui;
        auto factory=createARAFactory();
        const SizedStruct<ARA_STRUCT_MEMBER(ARAInterfaceConfiguration,assertFunctionAddress)> config{kARAAPIGeneration_2_0_Final,nullptr};
        factory->initializeARAWithConfiguration(&config);
        run(*factory,File(String::fromUTF8(argv[1])));
        factory->uninitializeARA();
        std::cout<<"Passed: 60,61,62,61,62,61,60,61; ARA save, close/reopen, undo/redo, track isolation, render notifications and PCM match.\n";
        return 0;
    } catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
