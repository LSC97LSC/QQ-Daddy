#include "ScoreView.h"
#include "GuideAudio.h"
#include "ScoreTransportLink.h"
#include <juce_audio_utils/juce_audio_utils.h>
namespace {
using namespace juce;
using qqscore::ScoreView;

File homeApplication(){
   #if JUCE_MAC
    const auto editor=File::getSpecialLocation(File::currentApplicationFile);
    const auto container=editor.getParentDirectory().getParentDirectory().getParentDirectory();
    if(container.hasFileExtension("app"))return container;
    const auto folder=editor.getParentDirectory();
    for(const auto* name:{"QQ Daddy Lite.app","QQ Daddy.app"}){
        auto app=folder.getChildFile(name);
        if(app.isDirectory())return app;
    }
   #else
    const auto folder=File::getSpecialLocation(File::currentExecutableFile).getParentDirectory();
    for(const auto* name:{"QQ Daddy Lite.exe","QQ Daddy.exe"}){
        auto app=folder.getChildFile(name);
        if(app.existsAsFile())return app;
    }
   #endif
    return {};
}

class Desktop final : public Component, public FileDragAndDropTarget, private Timer {
public:
    Desktop() {
        setLookAndFeel(&skin);formats.registerBasicFormats();setSize(1100,610);
        for(Component* c:std::array<Component*,9>{&home,&ui,&open,&lang,&title,&status,&view,&drop,&progress})addAndMakeVisible(c);
        home.onClick=[this]{
            if(SystemStats::getEnvironmentVariable("QQ_DADDY_HOME_WAITING",{})!="1"){
                const auto app=homeApplication();
                if(!app.exists() || !app.startAsProcess()){
                    status.setText(qqscore::tr(en,"Could not open the QQ Daddy home screen.","无法打开 QQ Daddy 主页，请检查主程序的位置。"),dontSendNotification);
                    return;
                }
            }
            if(auto* window=findParentComponentOfClass<DocumentWindow>())window->closeButtonPressed();
        };
        progress.setVisible(false);
        view.setVisible(false);
        drop.onClick=[this]{open.triggerClick();};
        open.onClick=[this]{
            auto fallback=File::getSpecialLocation(File::currentExecutableFile).getSiblingFile("Scores");
            auto folder=File::isAbsolutePath(paths->getValue("lastFolder"))?File(paths->getValue("lastFolder")):fallback;
            if(!folder.isDirectory())folder=fallback;
            chooser=std::make_unique<FileChooser>(qqscore::tr(en,"Open audio or score","打开音频或谱面"),folder,"*.wav;*.wave;*.aif;*.aiff;*.flac;*.mp3;*.qqscore");
            chooser->launchAsync(FileBrowserComponent::openMode|FileBrowserComponent::canSelectFiles,[this](const FileChooser& fc){auto f=fc.getResult();if(f.existsAsFile())openFile(f);});
        };
        ui.onClick=[this]{skin.toggle();view.refreshSkin();labels();sendLookAndFeelChange();repaint();};
        const auto language=SystemStats::getEnvironmentVariable("QQ_DADDY_EDITOR_LANGUAGE",{});
        en=language.isEmpty()?paths->getBoolValue("english",false):language=="en";
        const auto theme=SystemStats::getEnvironmentVariable("QQ_DADDY_EDITOR_THEME",{});
        if(theme.isNotEmpty() && (theme=="light")!=skin.isLight()) {skin.toggle();view.refreshSkin();}
        lang.onClick=[this]{en=!en;paths->setValue("english",en);paths->saveIfNeeded();labels();};labels();
        view.onProfileCommit=[this](const var& s,const String& old,qqscore::PreparedScore* prepared){auto r=qqscore::saveRevision(file,s,old,prepared);if(r.wasOk()){score=s;stamp=file.getLastModificationTime();status.setText(qqscore::tr(en,"Saved","已保存"),dontSendNotification);}return r;};
        view.onCommit=[this](const var& s,const String& old){return view.onProfileCommit(s,old,nullptr);};
        view.onStatus=[this](String s){status.setText(s,dontSendNotification);};
        view.onMonitor=[this](float audio,float piano){
            auto state=daw.setMonitor(audio,piano,view.usingReference());
            if(state==qqscore::LinkState::connected)return Result::ok();
            if(state==qqscore::LinkState::ambiguous)return Result::fail(qqscore::tr(en,"Choose the event in the DAW editor.","请在目标工程的 ARA 面板选择事件。"));
            return guide.setLevels(audio,piano);
        };
        view.onAuditionChanged=[this]{
            if(!view.auditionScore().isObject())return;
            guide.setNotes(view.auditionScore());
            const auto [dry,piano]=view.monitorLevels();
            if((dry!=1.f||piano>0.f)&&daw.read().state==qqscore::LinkState::connected)
                daw.setMonitor(dry,piano,view.usingReference());
        };
       #if JUCE_WINDOWS
        view.analyzerExecutable=File::getSpecialLocation(File::currentExecutableFile).getSiblingFile("QQ Daddy CLI.exe");
       #else
        view.analyzerExecutable=File::getSpecialLocation(File::currentExecutableFile).getSiblingFile("QQ Daddy CLI");
       #endif
        const auto backend=SystemStats::getEnvironmentVariable("QQ_DADDY_EDITOR_CLI",{});
        if(File::isAbsolutePath(backend) && File(backend).existsAsFile())view.analyzerExecutable=File(backend);
        view.onCreateReference=[this]{
            if(worker || !file.existsAsFile())return;
            beginJob({view.analyzerExecutable.getFullPathName(),"--prism-reference",
                      file.getFullPathName(),score["revision"].toString()},file,true);
        };
        view.onPreviewNote=[this](int pitch,float velocity,float gain){
            if(gain<=0)return;
            if(connectOutput())guide.edits.trigger(pitch,velocity,gain);
        };
        view.onPlay=[this]{
            auto position=daw.read();
            if(position.state==qqscore::LinkState::ambiguous){status.setText(qqscore::tr(en,"Select the event in the DAW editor.","请在目标工程的 ARA 面板选择事件。"),dontSendNotification);return;}
            if(position.state==qqscore::LinkState::connected){
                if(!position.playing){auto [dry,piano]=view.monitorLevels();if(dry!=1.f||piano!=0.f)daw.setMonitor(dry,piano,view.usingReference());}
                daw.setPlaying(!position.playing);return;
            }
            auto [dry,piano]=view.monitorLevels();auto monitor=guide.setLevels(dry,piano);
            if(monitor.failed()){view.failPianoMonitor();status.setText(monitor.getErrorMessage(),dontSendNotification);return;}
            if(!reader){status.setText(qqscore::tr(en,"The original WAV is offline.","原 WAV 路径离线，仍可查看和编辑音符。"),dontSendNotification);return;}
            if(!connectOutput())return;
            if(transport.isPlaying())transport.stop();else {if(transport.getCurrentPosition()>=transport.getLengthInSeconds()-.02)transport.setPosition(0);transport.start();}
        };
        view.onSeek=[this](double s){
            auto state=daw.seek(s);
            if(state==qqscore::LinkState::ambiguous){status.setText(qqscore::tr(en,"Select the event in the DAW editor.","请在目标工程的 ARA 面板定位。"),dontSendNotification);return;}
            if(state==qqscore::LinkState::disconnected)transport.setPosition(s);
            view.setPlayhead(s);
        };startTimerHz(30);
    }
    bool keyPressed(const KeyPress& key) override { return view.editorShortcut(key); }
    ~Desktop() override {stopTimer();if(worker)worker->kill();view.finishProfileSwitch();setLookAndFeel(nullptr);transport.stop();if(connected)devices.removeAudioCallback(&player);player.setSource(nullptr);transport.setSource(nullptr);}
    void load(File f,bool polling=false){
        auto s=qqscore::read(f);if(!s.isObject()){status.setText(qqscore::tr(en,"Invalid or unreadable QQ score","谱面无法读取或格式无效"),dontSendNotification);return;}
        if(polling&&score["revision"].toString()==s["revision"].toString()){stamp=f.getLastModificationTime();return;}
        s.getDynamicObject()->setProperty("file",f.getFullPathName());
        const bool different=file!=f||score["audio"].toString()!=s["audio"].toString();
        file=f;stamp=file.getLastModificationTime();score=s;daw.setScore(s["id"].toString(),f);view.show(s);title.setText(s["title"].toString(),dontSendNotification);
        drop.setVisible(false);view.setVisible(true);
        if(different){paths->setValue("lastFolder",f.getParentDirectory().getFullPathName());paths->saveIfNeeded();view.setPlayhead(0);transport.stop();transport.setSource(nullptr);reader.reset();
            const auto media=qqscore::audioForScore(s,f);
            if(media.existsAsFile()){
            if(auto* r=formats.createReaderFor(media)){reader=std::make_unique<AudioFormatReaderSource>(r,true);transport.setSource(reader.get(),0,nullptr,r->sampleRate);}}}
        status.setText(file.getFileName(),dontSendNotification);
    }
    bool isInterestedInFileDrag(const StringArray& names) override{
        return !worker && names.size()==1 && File::isAbsolutePath(names[0]) &&
               File(names[0]).hasFileExtension("wav;wave;aif;aiff;flac;mp3;qqscore");
    }
    void filesDropped(const StringArray& names,int,int) override{if(isInterestedInFileDrag(names))openFile(File(names[0]));}
    void openFile(const File& source){
        if(worker)return;
        if(source.hasFileExtension("qqscore")){load(source);return;}
        if(!source.existsAsFile() || !source.hasFileExtension("wav;wave;aif;aiff;flac;mp3")){
            status.setText(qqscore::tr(en,"Choose an audio file or a saved score.","请选择音频或已保存的谱面。"),dontSendNotification);return;
        }
        auto folder=File::getSpecialLocation(File::currentExecutableFile).getSiblingFile("Scores");
        const auto configured=paths->getValue("scoreFolder",SystemStats::getEnvironmentVariable("QQ_DADDY_EDITOR_SCORES",{}));
        if(File::isAbsolutePath(configured))folder=File(configured);
        auto runFolder=folder.getChildFile(File::createLegalFileName(source.getFileNameWithoutExtension())+"-"+Uuid().toString().substring(0,12));
        const auto created=runFolder.createDirectory();
        if(created.failed()){
            chooser=std::make_unique<FileChooser>(qqscore::tr(en,"Choose a writable score folder","选择可写的谱面文件夹"),folder);
            chooser->launchAsync(FileBrowserComponent::openMode|FileBrowserComponent::canSelectDirectories,[this,source](const FileChooser& fc){
                const auto selected=fc.getResult();if(selected.isDirectory()){
                    paths->setValue("scoreFolder",selected.getFullPathName());paths->saveIfNeeded();
                    startAudio(source,selected.getChildFile(Uuid().toString()));
                }
            });return;
        }
        startAudio(source,runFolder);
    }
    void resized() override {
        auto area=getLocalBounds().reduced(3);auto row=area.removeFromTop(32);
        const int toggleWidth=getWidth()<650?58:76;
        home.setBounds(row.removeFromLeft(96).reduced(2,2));
        ui.setBounds(row.removeFromRight(toggleWidth).reduced(2,2));lang.setBounds(row.removeFromRight(toggleWidth).reduced(2,2));
        open.setBounds(row.removeFromRight(83).reduced(1,2));
        title.setBounds(row.reduced(8,0));status.setBounds(area.removeFromBottom(24));view.setBounds(area);
        drop.setBounds(area.withSizeKeepingCentre(jmin(380,area.getWidth()-30),78));
        progress.setBounds(area.withSizeKeepingCentre(jmin(360,area.getWidth()-30),24));
    }
    void paint(Graphics& g)override{g.fillAll(skin.p.panel);g.setColour(skin.p.border);g.drawHorizontalLine(34,1.f,(float)getWidth()-1);}
private:
    void startAudio(const File& source,const File& folder){
        const auto result=folder.createDirectory();
        if(result.failed()){status.setText(result.getErrorMessage(),dontSendNotification);return;}
        const auto target=folder.getChildFile("Review.qqscore");
        title.setText(source.getFileName(),dontSendNotification);
        beginJob({view.analyzerExecutable.getFullPathName(),"--analyze-standalone",source.getFullPathName(),
                  target.getFullPathName(),"--progress"},target,false);
    }
    void beginJob(const StringArray& args,const File& target,bool reference){
        auto child=std::make_unique<ChildProcess>();
        if(!view.analyzerExecutable.existsAsFile() || !child->start(args,ChildProcess::wantStdErr)){
            status.setText(qqscore::tr(en,"Could not start the recognition engine.","无法启动识别引擎。"),dontSendNotification);return;
        }
        transport.stop();jobScore=target;worker=std::move(child);referenceJob=reference;
        progressValue=-1;progress.setVisible(true);view.setVisible(false);drop.setVisible(false);open.setEnabled(false);
        labels();
        status.setText(reference?qqscore::tr(en,"Generating Prism reference…","正在生成 Prism 参照…"):
                       qqscore::tr(en,"Recognizing notes…","正在识别音符…"),dontSendNotification);
    }
    void pollJob(){
        if(worker->isRunning()){
            if(!referenceJob){
                const auto percent=jobScore.getSiblingFile("analysis-progress.txt").loadFileAsString().getIntValue();
                if(percent>0)progressValue=jlimit(0,100,percent)/100.;
            }
            return;
        }
        const bool success=worker->getExitCode()==0 && jobScore.existsAsFile();
        const auto detail=worker->readAllProcessOutput().trim().getLastCharacters(400);
        worker.reset();progress.setVisible(false);open.setEnabled(true);labels();
        view.setVisible(score.isObject());drop.setVisible(!score.isObject());
        if(success)load(jobScore);
        else status.setText(qqscore::tr(en,"Analysis failed. ","识别失败。")+detail,dontSendNotification);
    }
    bool connectOutput(){
        if(connected)return true;
        auto error=devices.initialiseWithDefaultDevices(0,2);
        if(error.isNotEmpty()){status.setText(error,dontSendNotification);return false;}
        player.setSource(&guide);devices.addAudioCallback(&player);connected=true;return true;
    }
    void labels(){
        home.setButtonText(worker?qqscore::tr(en,"Stop & back","停止并返回"):qqscore::tr(en,"Back to home","返回主页"));
        home.setTooltip(worker?qqscore::tr(en,"Stop this analysis and return to the home screen","停止本次分析并返回主页")
                              :qqscore::tr(en,"Return to the QQ Daddy home screen","返回 QQ Daddy 功能选择页面"));
        open.setButtonText(qqscore::tr(en,"Open…","打开…"));
        open.setTooltip(qqscore::tr(en,"Open audio or a saved QQ score","打开音频或已保存的 QQ 谱面"));
        drop.setButtonText(qqscore::tr(en,"Drop audio here or click to choose…","拖入音频，或点击选择…"));
        lang.setButtonText(en?"EN":String::fromUTF8("中文"));lang.setTooltip(en?String::fromUTF8("切换到中文"):"Switch to English");
        ui.setButtonText(skin.isLight()?"UI  Light":"UI  Dark");
        view.setEnglish(en);if(!score.isObject() && !worker)title.setText(qqscore::tr(en,"Audio to MIDI","音频转 MIDI"),dontSendNotification);
    }
    void timerCallback()override{
        if(worker){if(++ticks%6==0)pollJob();return;}
        if(++ticks%8==0&&file.existsAsFile()&&(file.getLastModificationTime()!=stamp||ticks%96==0))load(file,true);
        const auto cursor=daw.read();
        view.transportPlaying=cursor.state==qqscore::LinkState::connected?cursor.playing:transport.isPlaying();
        if(cursor.monitorError.isNotEmpty()&&cursor.monitorError!=lastMonitorError){view.failPianoMonitor();status.setText(cursor.monitorError,dontSendNotification);}
        lastMonitorError=cursor.monitorError;
        if(cursor.state==qqscore::LinkState::connected){
            if(transport.isPlaying())transport.stop();
            if(cursor.sourceSeconds)view.setPlayhead(*cursor.sourceSeconds);
        }else if(transport.isPlaying()) view.setPlayhead(transport.getCurrentPosition());
    }
    qqscore::ScoreTransportClient daw;
    std::unique_ptr<ChildProcess> worker;
    TextButton home,drop;
    double progressValue=-1.;
    ProgressBar progress{progressValue};
    File jobScore;
    bool referenceJob=false;
    String lastMonitorError;
    qqscore::ScoreTheme skin;bool en=false,connected=false;TextButton open,lang,ui;Label title,status;ScoreView view{skin};qqscore::ScoreTips tips{*this,view};
    std::unique_ptr<PropertiesFile> paths=qqscore::settings("ScoreFiles");int ticks=0;File file;Time stamp;var score;std::unique_ptr<FileChooser> chooser;AudioFormatManager formats;AudioDeviceManager devices;AudioSourcePlayer player;
    std::unique_ptr<AudioFormatReaderSource> reader;AudioTransportSource transport;qqscore::GuideAudio guide{transport};
};
class Window final:public DocumentWindow,private Timer {
public:
    Window():DocumentWindow("QQ Daddy - MIDI",Colour(0xff172027),allButtons){
        setUsingNativeTitleBar(true);auto* body=new Desktop();setContentOwned(body,true);setResizable(true,false);
        auto area=juce::Desktop::getInstance().getDisplays().getPrimaryDisplay()->userBounds.getLargestIntegerWithin();
        setResizeLimits(jmin(460,area.getWidth()),jmin(290,area.getHeight()),16384,16384);
        centreWithSize(jmin(1100,area.getWidth()),jmin(610,area.getHeight()));
        auto state=prefs->getValue("bounds");
        if(state.isNotEmpty()&&restoreWindowStateFromString(state)&&!isFullScreen()){
            auto available=juce::Desktop::getInstance().getDisplays().getDisplayForRect(getBounds())->userBounds.getLargestIntegerWithin();
            setBoundsConstrained(getBounds().constrainedWithin(available));
        }
        setVisible(true);ready=true;
    }
    void resized() override {DocumentWindow::resized();if(ready)startTimer(180);}
    void moved() override {DocumentWindow::moved();if(ready)startTimer(180);}
    void timerCallback() override {stopTimer();saveBounds();}
    void saveBounds(){
        if(!ready||isMinimised()||!isShowing())return;
        auto state=isFullScreen()?getWindowStateAsString():getScreenBounds().toString();
        prefs->setValue("bounds",state);prefs->saveIfNeeded();
    }
    ~Window() override {stopTimer();}
    std::unique_ptr<PropertiesFile> prefs=qqscore::settings("ScoreWindow");
    void closeButtonPressed()override{saveBounds();ready=false;JUCEApplication::getInstance()->systemRequestedQuit();}
    bool ready=false;
};
class App final:public JUCEApplication {
public:
    const String getApplicationName()override{return "QQ Score Editor";} const String getApplicationVersion()override{return QQ_EDITOR_VERSION;}
    void initialise(const String& args)override{
        window=std::make_unique<Window>();auto p=args.trim().unquoted();
        if(File::isAbsolutePath(p))static_cast<Desktop*>(window->getContentComponent())->openFile(File(p));
    }
    void shutdown()override{window.reset();}
private:std::unique_ptr<Window> window;
};
}
START_JUCE_APPLICATION(App)
