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
    const auto digest=String::repeatedString("ab",32);
    var capture(new DynamicObject());
    auto* ref=capture.getDynamicObject();
    ref->setProperty("format","qq-prism-reference-1");ref->setProperty("engine","Prism");
    ref->setProperty("audio_sha256",digest);ref->setProperty("archive_sha256",digest);
    ref->setProperty("notes",Array<var>{note(.2,1.5,67,.8)});
    sheet.getDynamicObject()->setProperty("audio_sha256",digest);
    sheet.getDynamicObject()->setProperty("prism_reference",capture);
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
    const auto prefix=*encodeSessionState(Uuid().toDashedString().toStdString());
    const auto archiveFor=[&](const var& content) {
        const auto json=JSON::toString(content,true);
        const auto hash=SHA256(json.toRawUTF8(),json.getNumBytesAsUTF8()).getRawData();
        MemoryOutputStream bytes;
        bytes.write(prefix.data(),prefix.size());bytes.write("QQSCORE1",8);bytes.write(hash.getData(),32);
        bytes.write(json.toRawUTF8(),json.getNumBytesAsUTF8());
        auto firstByte=static_cast<const ARAByte*>(bytes.getData());
        return ArchiveAccess::Bytes(firstByte,firstByte+bytes.getDataSize());
    };
    dc.endEditing();
    dc.enableAudioSourceSamplesAccess(source,true);
    const auto& beforeRestore=doc.getDocument()->getRegionSequences().front()->getPlaybackRegions();
    auto& first=*beforeRestore.at(0);
    auto& second=*beforeRestore.at(1);
    doc.open(first);doc.open(second);
    require(doc.busy(&first) && doc.busy(&second),"running and queued analysis are both visible");
    doc.cancelAnalysis(second);
    require(doc.busy(&first) && !doc.busy(&second),"cancelled queued event interrupted another event");
    doc.cancelAnalysis(first);
    require(!doc.busy(&first),"active analysis did not cancel");
    doc.open(second);require(doc.busy(&second),"cancelled analysis cannot restart");
    doc.cancelAnalysis(second);
    dc.enableAudioSourceSamplesAccess(source,false);
    dc.beginEditing();
    auto incorrect=payload.clone();
    auto badRow=incorrect["regions"][0].clone();
    badRow.getDynamicObject()->setProperty("modification","S");
    incorrect.getDynamicObject()->setProperty("regions",Array<var>{badRow});
    auto broken=archiveFor(incorrect);
    require(dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&broken),nullptr),"restore mismatched test archive");
    dc.endEditing();
    const auto mismatch=doc.binding(first);
    require(mismatch.analysisState=="binding_mismatch" && mismatch.analysisError.contains("modification_id=First") &&
            mismatch.analysisError.contains("archived=S"),"missing wrong-source binding diagnostic");
    std::cout<<"Cancellation: queued and active events, isolated tracks, retry, and wrong archive key diagnostics passed.\n";
    dc.beginEditing();
    auto state=archiveFor(payload);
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
        view->onDocumentNoteEdit=[&](const var& s,const String& previous,NoteEdit action,bool reference){
            return doc.editScore(*selected,s,previous,nullptr,action,reference);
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
        auto canonical=doc.scoreFor(*selected);
        auto activeNotes=view->usingReference()?prismNotes(canonical):canonical["notes"];
        require(int(activeNotes[0]["pitch_midi"])==pitch,"stored MIDI pitch");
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
    if(installedPrism()){
        auto pickA=[&]{
            auto* button=dynamic_cast<TextButton*>(view->findChildWithID("prism-ab"));
            require(button && button->isEnabled(),"Prism reference available");
            if (!view->usingReference()) button->onClick();
            require(view->usingReference(),"A take selected");
            require(doc.setMonitor(&doc,selected,0,1,true).wasOk(),"enable A guide");
        };
        pickA();checkSound(67);transpose();checkSound(68);
        bind(1);require(!view->usingReference(),"Prism view leaked to another event");
        bind(0);require(view->usingReference(),"Prism view not restored when returning to event");
        view.reset();open();require(view->usingReference(),"Prism view not restored on window reopen");
        pickA();key('Z',undoMods);checkSound(67);
        view.reset();open();pickA();key('Z',redoMods);checkSound(68);
        auto preserved=doc.scoreFor(*selected);
        require(int(preserved["notes"][0]["pitch_midi"])==61 &&
                int(preserved["prism_reference"]["notes"][0]["pitch_midi"])==67,"A edit overwrote B or the raw capture");
        ArchiveAccess::Bytes withDraft;
        require(dc.storeObjectsToArchive(reinterpret_cast<ARAArchiveWriterHostRef>(&withDraft),nullptr),"save A draft to project");
        key('Z',undoMods);checkSound(67);
        view.reset();doc.clearMonitor(&doc);
        dc.beginEditing();
        require(dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&withDraft),nullptr),"restore project with A draft");
        dc.endEditing();open();pickA();checkSound(68);
        std::cout<<"Prism A: guide PCM, independent editing, undo/redo after window close and ARA save/restore passed.\n";
    }
    view.reset();doc.clearMonitor(&doc);open();bind(1);
    const auto initial=doc.scoreFor(*selected)["notes"].clone();
    key('A',undoMods);key('C',undoMods);
    view->setPlayhead(2.25);key('V',undoMods);
    auto group=doc.scoreFor(*selected)["notes"];
    require(group.size()==2 && std::abs(double(group[1]["start_s"])-2.25)<1.e-8 &&
            group[1]["pitch_midi"]==initial[0]["pitch_midi"] && group[1]["volume"]==initial[0]["volume"],"paste at playhead");
    key('A',undoMods);key('X',undoMods);
    require(doc.scoreFor(*selected)["notes"].size()==0,"cut all selected notes");
    view.reset();open();bind(1);key('Z',undoMods);
    require(JSON::toString(doc.scoreFor(*selected)["notes"])==JSON::toString(group),"undo cut after editor reopen");
    key('Z',redoMods);require(doc.scoreFor(*selected)["notes"].size()==0,"redo cut");
    bind(0);
    if(view->usingReference()) {
        auto* mode=dynamic_cast<TextButton*>(view->findChildWithID("prism-ab"));
        require(mode != nullptr,"mode button missing");
        mode->onClick();
    }
    require(!view->usingReference(),"clipboard fixture requires B");
    const int previous=doc.scoreFor(*selected)["notes"].size();
    view->setPlayhead(4.);key('V',undoMods);
    auto result=doc.scoreFor(*selected);
    require(result["notes"].size()==previous+2,"paste group into another track");
    for(int i=0;i<2;++i) {
        auto n=result["notes"][i+previous];
        require(n["pitch_midi"]==group[i]["pitch_midi"] && n["volume"]==group[i]["volume"],"group pitch and velocity");
        for(auto field:{"start_s","end_s"})require(std::abs(secondsToBeat(result,n[field])-secondsToBeat(result,4.)
               -secondsToBeat(result,group[i][field])+secondsToBeat(result,group[0]["start_s"]))<1.e-7,"group groove or duration");
    }
    view->setPlayhead(double(result["duration"])-.05);key('V',undoMods);
    require(doc.scoreFor(*selected)["revision"]==result["revision"],"paste past end must not truncate");
    key('Z',undoMods);
    require(doc.scoreFor(*selected)["notes"].size()==previous,"paste is one undo step");
    std::cout<<"Clipboard: cut, copy, group timing, velocity, cross-track paste, reopen undo/redo and clip boundary passed.\n";
    auto toggleFirst=[&] {
        key('F',0);auto [time,pitches]=bars();
        auto n=view->auditionScore()["notes"][0];
        const double mid=(double(n["start_s"])+double(n["end_s"]))/2;
        Point<float> at(float(time->getX()+(mid-time->getCurrentRangeStart())*time->getWidth()/time->getCurrentRangeSize()),
                        float(pitches->getY()+(127-pitches->getCurrentRangeStart()-int(n["pitch_midi"])+.5)*pitches->getHeight()/pitches->getCurrentRangeSize()));
        auto menu=view->createNoteMenu(at);
        PopupMenu::MenuItemIterator items(menu);
        while(items.next())if(items.getItem().itemID==6 && items.getItem().isEnabled){items.getItem().action();return;}
        throw std::runtime_error("missing lock action in ARA");
    };
    toggleFirst();
    auto locked=view->auditionScore()["notes"][0];
    require(locked.hasProperty("qq_lock") && doc.scoreFor(*all.at(1))["locked_notes"].isVoid(),"ARA track isolation");
    key(KeyPress::upKey,0);
    require(int(view->auditionScore()["notes"][0]["pitch_midi"])==int(locked["pitch_midi"])+1,"manual edit of frozen ARA note");
    view.reset();open();key('Z',undoMods);
    require(view->auditionScore()["notes"][0]["pitch_midi"]==locked["pitch_midi"],"undo frozen edit after closing ARA view");
    key('Z',redoMods);
    auto edited=view->auditionScore()["notes"][0];
    require(int(edited["pitch_midi"])==int(locked["pitch_midi"])+1 && edited["qq_lock"]==locked["qq_lock"],"redo preserves shared frozen identity");
    ArchiveAccess::Bytes archivedLocks;
    require(dc.storeObjectsToArchive(reinterpret_cast<ARAArchiveWriterHostRef>(&archivedLocks),nullptr),"archive locked notes");
    toggleFirst();require(!view->auditionScore()["notes"][0].hasProperty("qq_lock"),"unlock ARA notes");
    view.reset();open();key('Z',undoMods);
    require(view->auditionScore()["notes"][0]["qq_lock"]==locked["qq_lock"],"undo unlock after closing window");
    key('Z',redoMods);require(!view->auditionScore()["notes"][0].hasProperty("qq_lock"),"redo unlock");
    view.reset();dc.beginEditing();
    require(dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&archivedLocks),nullptr),"restore locked notes");
    dc.endEditing();open();
    require(view->auditionScore()["notes"][0]["qq_lock"]==locked["qq_lock"] && view->auditionScore()["notes"][0]["pitch_midi"]==edited["pitch_midi"],"ARA archive lost frozen edit");
    std::cout<<"Lock: ARA archive, isolated track, and undo/redo after closing editor passed.\n";
    view.reset();doc.clearMonitor(&doc);
    dc.beginEditing();
    for(int i=0;i<2;++i){dc.destroyPlaybackRegion(regions[i]);dc.destroyAudioModification(mods[i]);}
    dc.destroyAudioSource(source);dc.destroyRegionSequence(seq);dc.destroyMusicalContext(context);dc.endEditing();
    dc.destroyDocumentController();
}

// Simulate the three ARA duplication paths using a score from a saved project.
// Only the supplied scratch directory receives editable scores.
static void checkCopies(const ARAFactory& factory, const File& input, const File& scratch) {
    auto sheet = read(input);
    require(valid(sheet) && sheet["notes"].size() > 0, "copy fixture");
    const auto sourceFile = scratch.getChildFile("Review.qqscore");
    sheet.getDynamicObject()->setProperty("file", sourceFile.getFullPathName());
    require(saveRevision(sourceFile,sheet,{}).wasOk(), "isolate donor score");
    const auto initialHash = SHA256(sourceFile).toHexString();
    const auto family = Uuid().toDashedString().toUpperCase();
    auto modId = [&](int n) { return family + "." + String(n+1); };
    var row(new DynamicObject), root(new DynamicObject);
    row.getDynamicObject()->setProperty("modification",modId(0));
    row.getDynamicObject()->setProperty("score",sheet);
    root.getDynamicObject()->setProperty("format","qq-project-scores-1");
    root.getDynamicObject()->setProperty("regions",Array<var>{row});
    const auto json=JSON::toString(root,true);
    const auto digest=SHA256(json.toRawUTF8(),json.getNumBytesAsUTF8()).getRawData();
    const auto prefix=*encodeSessionState(Uuid().toDashedString().toStdString());
    MemoryOutputStream body;
    body.write(prefix.data(),prefix.size());body.write("QQSCORE1",8);body.write(digest.getData(),32);
    body.write(json.toRawUTF8(),json.getNumBytesAsUTF8());
    const auto* start=static_cast<const ARAByte*>(body.getData());
    ArchiveAccess::Bytes archiveBytes(start,start+body.getDataSize());
    String editedId,editedRevision;
    const int pitch=int(sheet["notes"][0]["pitch_midi"]);
    const int replacement=pitch==127?126:pitch+1;
    for(int pass=0;pass!=2;++pass) {
        AudioAccess access;
        ArchiveAccess archive;
        archive.id=factory.documentArchiveID;
        MonitorNotifications updates;
        Host::DocumentControllerHostInstance host{&access,&archive,nullptr,&updates,nullptr};
        const SizedStruct<ARA_STRUCT_MEMBER(ARADocumentProperties,name)> dp{"Duplicate track"};
        auto* instance=factory.createDocumentControllerWithDocument(&host,&dp);
        Host::DocumentController dc(instance);
        auto* core=PlugIn::fromRef<PlugIn::DocumentController>(instance->documentControllerRef);
        auto& doc=*Document::getSpecialisedDocumentController<Document>(core);
        dc.beginEditing();
        int handles[18]{};
        Wave wave(48000,64);
        const ARAColor colour{.1f,.4f,.8f};
        const SizedStruct<ARA_STRUCT_MEMBER(ARAMusicalContextProperties,color)> cp{"context",0,&colour};
        const auto context=dc.createMusicalContext(reinterpret_cast<ARAMusicalContextHostRef>(handles),&cp);
        const double duration=sheet["duration"];
        const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioSourceProperties,channelArrangement)> src{
            "audio",family.toRawUTF8(),static_cast<ARASampleCount>(duration*48000),48000.,1,kARAFalse,kARAChannelArrangementUndefined,nullptr};
        auto source=dc.createAudioSource(reinterpret_cast<ARAAudioSourceHostRef>(&wave),&src);
        ARARegionSequenceRef seqs[5]{};
        ARAAudioModificationRef mods[5]{};
        ARAPlaybackRegionRef regions[5]{};
        auto add=[&](int i,const char* track,bool cloned) {
            const SizedStruct<ARA_STRUCT_MEMBER(ARARegionSequenceProperties,color)> sp{track,i,context,&colour};
            seqs[i]=dc.createRegionSequence(reinterpret_cast<ARARegionSequenceHostRef>(handles+1+i),&sp);
            auto id=modId(i);
            const SizedStruct<ARA_STRUCT_MEMBER(ARAAudioModificationProperties,persistentID)> mp{"audio",id.toRawUTF8()};
            auto hostRef=reinterpret_cast<ARAAudioModificationHostRef>(handles+6+i);
            mods[i]=cloned?dc.cloneAudioModification(mods[0],hostRef,&mp):dc.createAudioModification(source,hostRef,&mp);
            const SizedStruct<ARA_STRUCT_MEMBER(ARAPlaybackRegionProperties,color)> rp{
                kARAPlaybackTransformationNoChanges,0.,duration,2.678,duration,context,seqs[i],"audio",&colour};
            regions[i]=dc.createPlaybackRegion(mods[i],reinterpret_cast<ARAPlaybackRegionHostRef>(handles+11+i),&rp);
        };
        auto region=[&](int i)->ARAPlaybackRegion& {
            return *static_cast<ARAPlaybackRegion*>(PlugIn::fromRef<PlugIn::PlaybackRegion>(regions[i]));
        };
        add(0,"Strings",false);add(1,"Strings (D)",false);add(2,"Another track",false);
        if(pass) {add(3,"Renamed copy",false);add(4,"Pasted copy",false);}
        require(dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&archiveBytes),nullptr),"reopen project");
        dc.endEditing();
        if(!pass) {
            dc.beginEditing();
            add(3,"Renamed copy",true);
            add(4,"Pasted copy",false);
            const auto old=modId(0),newId=modId(4);
            const ARAPersistentID from[]{old.toRawUTF8()},to[]{newId.toRawUTF8()};
            const SizedStruct<ARA_STRUCT_MEMBER(ARARestoreObjectsFilter,audioModificationCurrentIDs)> filter{
                kARAFalse,ARASize{0},nullptr,nullptr,ARASize{1},from,to};
            require(dc.restoreObjectsFromArchive(reinterpret_cast<ARAArchiveReaderHostRef>(&archiveBytes),&filter),"paste mapping");
            dc.endEditing();
        }
        require(!doc.scoreFor(region(2)).isObject(),"unrelated track inherited a score");
        StringArray identities,files;
        for(int i : {0,1,3,4}) {
            const auto s=doc.scoreFor(region(i));
            require(valid(s) && s["notes"].size()==sheet["notes"].size(),"failed to inherit notes");
            for(auto field:{"original","waveform","pitch_native","pitch_map","recognition_banks","prism_reference","profile_notes","audio"})
                require(JSON::toString(s[field],true)==JSON::toString(sheet[field],true),"analysis or draft lost");
            require(!identities.contains(s["id"].toString()) && !files.contains(s["file"].toString()),"aliased score");
            identities.add(s["id"].toString());files.add(s["file"].toString());
            require(File(s["file"].toString()).existsAsFile(),"external score missing");
            if(!pass || i!=1) require(JSON::toString(s["notes"],true)==JSON::toString(sheet["notes"],true),"initial MIDI differs");
        }
        auto copy=doc.scoreFor(region(1));
        if(!pass) {
            auto edited=copy.clone();
            editedId=copy["id"].toString();editedRevision=Uuid().toDashedString();
            edited.getDynamicObject()->setProperty("revision",editedRevision);
            edited["notes"][0].getDynamicObject()->setProperty("pitch_midi",replacement);
            require(doc.editScore(region(1),edited,copy["revision"].toString()).wasOk(),"edit on copy failed");
            require(int(doc.scoreFor(region(0))["notes"][0]["pitch_midi"])==pitch && SHA256(sourceFile).toHexString()==initialHash,"copy modified donor");
            archiveBytes.clear();
            require(dc.storeObjectsToArchive(reinterpret_cast<ARAArchiveWriterHostRef>(&archiveBytes),nullptr),"save duplicated tracks");
        } else {
            require(copy["id"].toString()==editedId && copy["revision"].toString()==editedRevision &&
                    int(copy["notes"][0]["pitch_midi"])==replacement,"copy edit lost on reopen");
            require(SHA256(sourceFile).toHexString()==initialHash,"original score changed on reopen");
        }
        dc.beginEditing();
        for(int i=4;i>=0;--i){dc.destroyPlaybackRegion(regions[i]);dc.destroyAudioModification(mods[i]);dc.destroyRegionSequence(seqs[i]);}
        dc.destroyAudioSource(source);dc.destroyMusicalContext(context);dc.endEditing();dc.destroyDocumentController();
    }
    std::cout<<"Passed: legacy Cubase track copy, ARA clone, archive ID remapping, independent MIDI edit, unrelated track, fresh document reopen. Notes: "<<sheet["notes"].size()<<"\n";
}

static void checkHoverHelp() {
    Component panel, valueLabel;
    TextButton header;
    ScoreTheme skin;
    ScoreView view(skin), standalone(skin);
    panel.addAndMakeVisible(view);
    panel.addAndMakeVisible(header);
    header.addAndMakeVisible(valueLabel);
    header.setTooltip("Header help");
    panel.setSize(1000,700);
    ScoreTips tips(panel,view);
    view.useHoverHelp([&tips] { tips.hideTip(); });
    Button* help = nullptr;
    for (auto* child : view.getChildren())
        if (auto* button = dynamic_cast<Button*>(child); button && button->getButtonText()=="?")
            help = button;
    require(help && help->getClickingTogglesState(), "ARA question mark must be a toggle");
    require(!help->getToggleState() && tips.getTipFor(view).isEmpty() &&
            tips.getTipFor(valueLabel).isEmpty(), "tips appeared before enabling help");
    require(standalone.hoverHelpEnabled(), "standalone hover help changed");

    require(view.keyPressed(KeyPress(KeyPress::F1Key)) && help->getToggleState(),
            "F1 must enable help on an empty editor");
    require(tips.getTipFor(valueLabel)=="Header help" && tips.getTipFor(view).isNotEmpty() &&
            tips.getTipFor(*help).contains(String::fromUTF8("关闭提示")), "context or Chinese help missing");
    view.setEnglish(true);
    require(help->getToggleState() && tips.getTipFor(*help).contains("hide tips"),
            "language switch lost help state or translation");
    tips.displayTip({100,100}, tips.getTipFor(valueLabel));
    require(tips.isVisible(), "tip did not appear");
    require(view.keyPressed(KeyPress('?')) && !help->getToggleState() && !tips.isVisible() &&
            tips.getTipFor(valueLabel).isEmpty() && tips.getTipFor(view).isEmpty(),
            "turning help off must immediately dismiss and suppress tips");

    help->triggerClick();
    auto* messages = MessageManager::getInstance();
    MessageManager::callAsync([messages] { messages->stopDispatchLoop(); });
    messages->runDispatchLoop();
    require(help->getToggleState() && tips.getTipFor(valueLabel)=="Header help" &&
            ModalComponentManager::getInstance()->getNumModalComponents()==0,
            "clicking the question mark must toggle help without opening a dialog");
    std::cout << "Passed: default off, contextual panel/control/score help, nested child, Chinese/English, "
                 "instant dismissal, F1 and question-mark toggle, no modal, independent standalone defaults.\n";
}

int main(int argc,char** argv) {
    try {
        require(argc==2 || argc==4,"pass a QQ score fixture or --copies <fixture> <scratch directory>");
        ScopedJuceInitialiser_GUI gui;
        if (argc==2 && String(argv[1])=="--hover-help") { checkHoverHelp(); return 0; }
        auto factory=createARAFactory();
        const SizedStruct<ARA_STRUCT_MEMBER(ARAInterfaceConfiguration,assertFunctionAddress)> config{kARAAPIGeneration_2_0_Final,nullptr};
        factory->initializeARAWithConfiguration(&config);
        if(argc==4) {
            require(String(argv[1])=="--copies","unknown test");
            checkCopies(*factory,File(String::fromUTF8(argv[2])),File(String::fromUTF8(argv[3])));
        } else run(*factory,File(String::fromUTF8(argv[1])));
        factory->uninitializeARA();
        if(argc==2) std::cout<<"Passed: 60,61,62,61,62,61,60,61; ARA save, close/reopen, undo/redo, track isolation, render notifications and PCM match.\n";
        return 0;
    } catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
