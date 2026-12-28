#include "Plugin.h"
#include "ScoreView.h"
#include "MonitorState.h"
#include <algorithm>
#include "HostEditorWindow.h"
#include "LocalEditPreview.h"

namespace qqprism_bridge
{
using namespace juce;

class Panel final : public AudioProcessorEditor, private AudioProcessorEditorARAExtension, private Timer
{
public:
    explicit Panel(Processor& proc) : AudioProcessorEditor(&proc), AudioProcessorEditorARAExtension(&proc)
    {
        setLookAndFeel(&skin);
        for (Component* c : std::array<Component*, 7>{&title, &choices, &open, &message, &score, &language, &ui}) addAndMakeVisible(c);
        addAndMakeVisible(midiOut);
        score.useHoverHelp([this] { tips.hideTip(); });
        midiOut.setClickingTogglesState(true);
        midiOut.setMouseClickGrabsKeyboardFocus(false);
        midiOut.onClick=[this]{
            if(auto* doc=document();doc&&!doc->isEditing && chosen)
                doc->setMidiRegion(midiOut.getToggleState()?chosen:nullptr,score.usingReference());
            refresh();
        };
        title.setText(String("QQ Daddy ") + JucePlugin_VersionString, dontSendNotification);
        title.setFont(FontOptions(21.0f));
        choices.setTextWhenNothingSelected(CharPointer_UTF8("选择音频事件"));
        open.setButtonText(CharPointer_UTF8("分析音频"));
        message.setJustificationType(Justification::centredLeft);
        choices.onChange = [this]
        {
            const int index = choices.getSelectedItemIndex();
            chosen = isPositiveAndBelow(index, (int)regions.size()) ? regions[(size_t)index] : nullptr;
            refresh();
        };
        open.onClick = [this] { openIndex(choices.getSelectedItemIndex(), true); };
        en=prefs->getBoolValue("english",false);
        language.onClick=[this]{en=!en;prefs->setValue("english",en);prefs->saveIfNeeded();labels();};
        ui.onClick=[this]{skin.toggle();score.refreshSkin();labels();sendLookAndFeelChange();repaint();};labels();
        score.analyzerExecutable=scoreAnalyzerExecutable();
        score.onFollow=[this](bool value){if(auto* d=document())d->setViewOptions(value,d->autoMaximizes);};
        score.onPreviewNote=[this](int pitch,float velocity,float gain){
            const auto serial=++previewSerial;
            auto* doc=document();
            if(!doc||doc->isEditing||!chosen)return;
            if(doc->midiRegion==chosen)doc->midiSource->preview(pitch,velocity);
            if(gain<=0)return;
            unsigned ticket=0;
            auto pending=doc->previewNote(*chosen,pitch,velocity,gain,ticket);
            if(pending.expired()){playLocally(pitch,velocity,gain);return;}
            Component::SafePointer<Panel> self(this);
            Timer::callAfterDelay(100,[self,serial,pending,ticket,pitch,velocity,gain]{
                auto voice=pending.lock();
                if(!voice || voice->withdraw(ticket))
                    if(self && self->previewSerial==serial)self->playLocally(pitch,velocity,gain);
            });
        };
        score.onProfileCommit=[this](const var& next,const String& previous,qqscore::PreparedScore* prepared){
            if(auto* d=document();d&&chosen&&!d->isEditing)return d->editScore(*chosen,next,previous,prepared);
            return Result::fail("No editable audio event selected");
        };
        score.onCommit=[this](const var& next,const String& previous){return score.onProfileCommit(next,previous,nullptr);};
        score.onDocumentNoteEdit=[this](const var& next,const String& previous,qqscore::NoteEdit action,bool reference){
            if(auto* d=document(); d && chosen && !d->isEditing)
                return d->editScore(*chosen,next,previous,nullptr,action,reference);
            return Result::fail("No editable audio event selected");
        };
        score.onCreateReference=[this]{
            if (auto* doc=document(); doc && chosen) doc->createReference(*chosen);
        };
        score.onStatus=[this](String text){ message.setText(text,dontSendNotification); };
        score.onMonitor=[this](float original,float guide){
            auto* doc=document();
            if(!doc||doc->isEditing||!chosen)return Result::fail(qqscore::tr(en,"Select an audio event.","请先选择音频事件。"));
            auto result=doc->setMonitor(this,chosen,original,guide,score.usingReference());
            if(result.wasOk()) if(auto* sequence=chosen->getRegionSequence()){
                for(auto* item:sequence->getPlaybackRegions()){
                    auto* other=static_cast<ARAPlaybackRegion*>(item);
                    if(other!=chosen && doc->scoreFor(*other).isObject())
                        doc->setMonitor(this,other,original,guide,score.usingReference());
                }
            }
            monitorError=result.getErrorMessage();return result;
        };
        score.onAuditionChanged=[this]{
            if(!chosen)return;
            if(auto* doc=document();doc && doc->midiRegion==chosen && doc->midiReference!=score.usingReference())
                doc->setMidiRegion(chosen,score.usingReference());
            const auto [dry,guide]=score.monitorLevels();
            score.onMonitor(dry,guide);
        };
        score.onPlay=[this]{if(auto* d=document())if(auto* host=d->getDocument()->getDocumentController()->getHostPlaybackController()){
            if(d->transport->playing.load())host->requestStopPlayback();else host->requestStartPlayback();}};
        score.onSeek=[this](double seconds){
            if(auto* doc=document();doc&&chosen&&!doc->isEditing)
                if(auto actual=doc->seekScore(chosen,seconds))score.setPlayhead(*actual);
        };
        setResizeLimits(460, 220, 8192, 8192);
        setResizable(true, false);
        addChildComponent(progress);
       #if JUCE_WINDOWS || JUCE_MAC
        const PluginHostType host;
        if (host.isCubase() || host.isNuendo()) {
            addAndMakeVisible(autoMaximize);
            autoMaximize.setComponentID("auto-maximize");
            autoMaximize.setClickingTogglesState(true);
            autoMaximize.setMouseClickGrabsKeyboardFocus(false);
            autoMaximize.onClick = [this] {
                const bool enabled=autoMaximize.getToggleState();
                if(auto* d=document())d->setViewOptions(d->followsCursor,enabled);
                applyFrameOption(enabled);
            };
        }
       #endif
        setSize(jlimit(460, 8192, prefs->getIntValue("width", 900)),
                jlimit(220, 8192, prefs->getIntValue("height", 420)));
        if (getARAEditorView() != nullptr)
        {
            port = registerPanel();
            refresh();
            startTimerHz(30);
        }
        else
        {
            open.setEnabled(false);
            message.setText(CharPointer_UTF8("请在音频事件的扩展中启用 QQ Daddy。"), dontSendNotification);
        }
    }
    ~Panel() override { score.finishProfileSwitch(); if(auto* doc=document()){doc->clearMonitor(this);doc->setTransportSelection(this,nullptr);}setLookAndFeel(nullptr);if(!lastSizeMaximized&&getWidth()>=460&&getHeight()>=220){prefs->setValue("width",getWidth());prefs->setValue("height",getHeight());prefs->saveIfNeeded();} stopTimer(); if (port.id.isNotEmpty()) closePanel(port); }
    AudioProcessorEditorARAExtension* getARAClientExtensions() override { return this; }
    bool keyPressed(const KeyPress& key) override { return score.editorShortcut(key); }
    void paint(Graphics& g) override { g.fillAll(skin.p.panel); }
    void resized() override
    {
        auto area=getLocalBounds().reduced(6);
        auto bar=area.removeFromTop(32);
        const bool twoRows=area.getWidth()<660;
       #if JUCE_WINDOWS || JUCE_MAC
        if(autoMaximize.isVisible())autoMaximize.setBounds(bar.removeFromRight(116));
       #endif
        ui.setBounds(bar.removeFromRight(78));language.setBounds(bar.removeFromRight(54));
        title.setBounds(bar.removeFromLeft(jmin(156,bar.getWidth())));
        if(twoRows)bar=area.removeFromTop(30);
        const bool busy = progress.isVisible();
        const bool alongside = busy && bar.getWidth() >= 430;
        auto action = bar.removeFromRight(108);
        open.setBounds(action);
        open.setVisible(true);
        if (busy) progress.setBounds(alongside ? bar.removeFromRight(116).reduced(2, 3) : juce::Rectangle<int>());
        choices.setBounds(bar);
        auto footer = area.removeFromBottom(26);
        midiOut.setBounds(footer.removeFromRight(118).reduced(1));
        message.setBounds(footer);
        score.setBounds(area);
    }
private:
    std::unique_ptr<PropertiesFile> prefs=qqscore::settings("ARAWindow");
    bool lastSizeMaximized = false;
    double progressValue = 0.0;
    ProgressBar progress{progressValue};
   #if JUCE_WINDOWS || JUCE_MAC
    TextButton autoMaximize;
    FloatingFrame frame;
    void applyFrameOption(bool enabled) {
        if (enabled) { maximizeOnOpen(); return; }
        if (auto* peer=getPeer()) frame.restore(peer->getNativeHandle());
        lastSizeMaximized = false;
    }
    void maximizeOnOpen() {
        if (!autoMaximize.isVisible() || !autoMaximize.getToggleState() || !isShowing()) return;
        if (auto* peer=getPeer()) lastSizeMaximized=frame.maximize(peer->getNativeHandle());
    }
   #endif
    unsigned previewSerial=0;
    std::unique_ptr<qqscore::LocalEditPreview> localPreview;
    void playLocally(int pitch,float velocity,float gain) {
        if(!localPreview)localPreview=std::make_unique<qqscore::LocalEditPreview>();
        const auto err=localPreview->play(pitch,velocity,gain);
        if(err.isNotEmpty())message.setText(err,dontSendNotification);
    }
    qqscore::ScoreTheme skin;
    qqscore::ScoreView score{skin};
    qqscore::ScoreTips tips{*this,score};
    TextButton language,ui,midiOut;
    bool en=false;
    void labels(){
        midiOut.setButtonText(qqscore::tr(en,"MIDI Out","MIDI 输出"));
        midiOut.setTooltip(qqscore::tr(en,"Send this score to another track. If the extension output is hidden, pair a QQ Daddy channel insert and select its MIDI output on the receiving track.","向其他轨道发送当前谱面。宿主隐藏扩展输出时，在通道插入 QQ Daddy 并连接当前谱面，在接收轨选择该插槽的 MIDI 输出。"));
        score.setEnglish(en);language.setButtonText(en?"EN":String::fromUTF8("中文"));language.setTooltip(en?String::fromUTF8("切换到中文"):"Switch to English");
        ui.setButtonText(skin.isLight()?"UI  Light":"UI  Dark");
        choices.setTooltip(qqscore::tr(en,"Select a track and audio event.","选择轨道及音频事件。"));
        open.setButtonText(qqscore::tr(en,"Analyse audio","分析音频"));
        open.setTooltip(qqscore::tr(en,"Analyse this event. You can switch tracks while it runs.","分析当前音频事件。分析期间可以切换轨道并继续编辑。"));
        ui.setTooltip(qqscore::tr(en,"Switch between the dark and light themes.","切换深色或浅色界面。"));
        choices.setTextWhenNothingSelected(qqscore::tr(en,"Select an audio event","选择音频事件"));
       #if JUCE_WINDOWS || JUCE_MAC
        autoMaximize.setButtonText(qqscore::tr(en,"Auto-maximize","自动最大化"));
        autoMaximize.setTooltip(qqscore::tr(en,"Fit the floating editor to this screen. Click again to restore the window.","让浮动窗口占满当前屏幕的可用区域。再次点击可以恢复窗口。"));
       #endif
        progress.setColour(ProgressBar::backgroundColourId, skin.p.surface);
        progress.setColour(ProgressBar::foregroundColourId, skin.p.note);
    }
    Document* document() const
    {
        auto* view = getARAEditorView();
        return view ? Document::getSpecialisedDocumentController<Document>(view->getDocumentController()) : nullptr;
    }
    void updateButton()
    {
        auto* doc = document();
        const bool cancelling = chosen && doc && (doc->busy(chosen) || score.isRecognising());
        open.setEnabled(doc && chosen && !doc->isEditing);
        open.setButtonText(cancelling ? qqscore::tr(en,"Cancel","取消分析") : qqscore::tr(en,"Analyse audio","分析音频"));
        open.setTooltip(cancelling ? qqscore::tr(en,"Cancel recognition for this event.","取消当前事件的分析，保留已有谱面。")
                                  : qqscore::tr(en,"Analyse this event.","分析当前音频事件。"));
    }
    void refresh()
    {
        auto* doc = document();
        if (!doc || doc->isEditing) return;
        score.transportPlaying=doc->transport->playing.load();
        score.setFollow(doc->followsCursor);
       #if JUCE_WINDOWS || JUCE_MAC
        if(autoMaximize.getToggleState()!=doc->autoMaximizes){
            autoMaximize.setToggleState(doc->autoMaximizes,dontSendNotification);
            if(autoMaximize.isVisible())applyFrameOption(doc->autoMaximizes);
        }
       #endif
        const auto& selection = getARAEditorView()->getViewSelection();
        auto list = selection.getEffectivePlaybackRegions<ARAPlaybackRegion>();
        const bool hostSelected = !list.empty();
        if (!hostSelected)
            for (auto* seq : doc->getDocument()->getRegionSequences())
                for (auto* r : seq->getPlaybackRegions()) list.push_back(r);
        std::vector<RegionBinding> descriptions;
        StringArray names;
        for (auto* region : list)
        {
            auto b = doc->binding(*region);
            names.add(b.sequenceName + " / " + b.regionName + "   " + String(b.playbackStartS, 3)
                      + " s   (" + String(b.durationS, 3) + " s)");
            descriptions.push_back(std::move(b));
        }
        if (regions != list || displayNames != names)
        {
            regions = list;
            displayNames = names;
            choices.clear(dontSendNotification);
            choices.addItemList(names, 1);
        }
        if (list.size() == 1) chosen = list.front();
        auto it = std::find(list.begin(), list.end(), chosen);
        const int index = it == list.end() ? -1 : (int)(it - list.begin());
        if (index < 0) chosen = nullptr;
        choices.setSelectedItemIndex(index, dontSendNotification);
        updateButton();
        midiOut.setEnabled(chosen && doc->scoreFor(*chosen).isObject());
        midiOut.setToggleState(chosen && doc->midiRegion==chosen,dontSendNotification);
        doc->setTransportSelection(this,chosen);
        if(chosen){doc->refreshScoreFile(*chosen);auto sheet=doc->scoreForView(*chosen);score.showDocumentScore(sheet,doc->monitorKey(*chosen),doc->historyFor(*chosen));
            auto& description=descriptions[(size_t)index];description.projectGrid=sheet["project_grid"];
            description.scoreRevision=sheet["revision"].toString();
            if(auto cursor=doc->scorePosition(chosen))score.setPlayhead(*cursor);
        }else score.showDocumentScore({}, {}, {});
        advertisePanel(port,descriptions,index);
        const int percent = doc->analysisPercent(chosen);
        if (progress.isVisible() != (percent != -1)) {
            progress.setVisible(percent != -1);
            resized();
        }
        auto text = monitorError.isEmpty() ? doc->currentStatus(chosen) : monitorError;
        if (index>=0 && descriptions[(size_t)index].analysisState=="binding_mismatch")
            text=descriptions[(size_t)index].analysisError;
        if (percent == -3) {
            progressValue=-1.;
            text=qqscore::tr(en,"Queued for analysis","等待分析");
            progress.setTextToDisplay(text);
        } else if (percent == -2) {
            progressValue = -1.0;
            progress.setTextToDisplay("Prism");
        } else if (percent >= 0) {
            progressValue = percent / 100.0;
            progress.setTextToDisplay(String(percent) + "%");
            text = percent < 10 ? qqscore::tr(en, "Reading audio", "读取音频")
                 : percent < 95 ? qqscore::tr(en, "Recognising notes", "识别音符")
                                : qqscore::tr(en, "Writing score", "写入谱面");
        }

        message.setText(text,dontSendNotification);
    }
    void openIndex(int index, bool allowCancel = false)
    {
        // Rebuild the current candidate set before dereferencing any UI-cached region pointer.
        auto* prior = isPositiveAndBelow(index, (int)regions.size()) ? regions[(size_t)index] : nullptr;
        refresh();
        if (!prior || !isPositiveAndBelow(index, (int)regions.size()) || regions[(size_t)index] != prior) return;
        if (auto* doc = document(); doc && !doc->isEditing)
        {
            chosen = prior;
            choices.setSelectedItemIndex(index, dontSendNotification);
            if (doc->busy(chosen) || score.isRecognising()) {
                if (allowCancel) {
                    if (doc->busy(chosen)) doc->cancelAnalysis(*chosen);
                    score.cancelRecognition();
                    refresh();
                }
                return;
            }
            doc->open(*chosen);
            refresh();
            if(doc->scoreFor(*chosen).isObject())score.prepareProfiles();
        }
    }
    void timerCallback() override
    {
       #if JUCE_WINDOWS || JUCE_MAC
        if (refreshTicks % 5 == 0) maximizeOnOpen();
       #endif
        if(++refreshTicks%5==0)refresh();
        else if(auto* doc=document();doc&&!doc->isEditing)if(auto t=doc->scorePosition(chosen))score.setPlayhead(*t);
        int index = -1;
        if (consumeOpenRequest(port, index)) openIndex(index);
    }
    String monitorError;
    unsigned refreshTicks=0;
    PanelPort port;
    Label title, message;
    ComboBox choices;
    TextButton open;
    StringArray displayNames;
    std::vector<ARAPlaybackRegion*> regions;
    ARAPlaybackRegion* chosen = nullptr;
};

class MidiRelayPanel final : public AudioProcessorEditor, private Timer {
public:
    explicit MidiRelayPanel(Processor& p):AudioProcessorEditor(&p),processor(p) {
        setLookAndFeel(&skin);
        const auto en=qqscore::settings("ARAWindow")->getBoolValue("english",false);
        title.setText(qqscore::tr(en,"QQ Daddy · Channel Listen","QQ Daddy · 通道监听"),dontSendNotification);
        title.setFont(FontOptions(23.f,Font::bold));
        placement.setText(qqscore::tr(en,"Post-fader  /  Last insert","推子后   /   最后一个插槽"),dontSendNotification);
        placement.setFont(FontOptions(18.f,Font::bold));placement.setColour(Label::textColourId,skin.p.note);
        routing.setText(qqscore::tr(en,"Place this after the fader and all effects. In QQ Host, put Bridge there and this plug-in last inside the rack. To hear the channel pan, listen on its downstream stereo group or output.","放在需要监听的通道上，位于推子后、所有效果器之后。使用 QQ Host 时把 Bridge 放在此处，QQ Daddy 放在机架末尾。要听通道的最终声像，请在下游立体声编组或输出总线上监听。"),dontSendNotification);
        source.setEditable(false,true,false);
        source.setText(processor.listenName().isNotEmpty()?processor.listenName():qqscore::tr(en,"Name this source","为此监听点命名"),dontSendNotification);
        source.setTooltip(qqscore::tr(en,"Double-click to name this source for the agent","双击编辑 Agent 看到的监听点名称"));
        source.onTextChange=[this]{processor.setListenName(source.getText());};
        tag.setText(processor.audioTap.instanceId().substring(0,8),dontSendNotification);
        tag.setJustificationType(Justification::centredRight);tag.setColour(Label::textColourId,skin.p.muted);
        english=en;startTimerHz(5);
        detail.setText(qqscore::tr(en,"Audio is shared from memory only while an agent listens.","Agent 选中这一路时才从内存取音。"),dontSendNotification);
        midiTitle.setText(qqscore::tr(en,"Score MIDI","谱面 MIDI"),dontSendNotification);
        midiTitle.setFont(FontOptions(16.f,Font::bold));
        hint.setText(qqscore::tr(en,"Enable MIDI Out on the score, then connect here. On the instrument track, choose this insert as MIDI input and enable Monitor.","在谱面点亮「MIDI 输出」，然后在这里连接。在乐器轨的 MIDI 输入选择此插槽，再点亮监听。"),dontSendNotification);
        connect.setButtonText(qqscore::tr(en,"Connect current score","连接当前谱面"));
        clear.setButtonText(qqscore::tr(en,"Disconnect","断开连接"));
        auto refresh=[this,en]{
            const bool paired=processor.midiRelayId().isNotEmpty();
            connect.setToggleState(paired,dontSendNotification);
            clear.setEnabled(paired);
            state.setText(paired?qqscore::tr(en,"Project paired","已配对工程"):qqscore::tr(en,"Waiting for score","等待连接谱面"),dontSendNotification);
        };
        connect.onClick=[this,en,refresh]{
            if(processor.connectMidiRelay())refresh();
            else state.setText(qqscore::tr(en,"Enable MIDI Out in the ARA editor first.","请先在 ARA 谱面点亮「MIDI 输出」。"),dontSendNotification);
        };
        clear.onClick=[this,refresh]{processor.disconnectMidiRelay();refresh();};
        for(auto* c:std::array<Component*,11>{&title,&hint,&state,&connect,&clear,&placement,&routing,&detail,&source,&midiTitle,&tag})addAndMakeVisible(c);
        refresh();setSize(510,344);
    }
    ~MidiRelayPanel() override {stopTimer();setLookAndFeel(nullptr);}
    void timerCallback() override {
        const bool now=processor.audioTap.listening();
        if(active!=now){active=now;detail.setText(qqscore::tr(english,active?"Agent listening":"Agent ready · audio on request",active?"Agent 正在监听":"Agent 就绪 · 按需取音"),dontSendNotification);repaint();}
    }
    void paint(Graphics& g) override {
        g.fillAll(skin.p.canvas);g.setColour(skin.p.panel);g.fillRoundedRectangle(12.f,52.f,(float)getWidth()-24.f,164.f,8.f);
        g.setColour(skin.p.note);g.fillRoundedRectangle(12.f,65.f,3.f,40.f,1.5f);
        g.setColour(active?skin.p.accent:skin.p.border);g.fillEllipse((float)getWidth()-38.f,26.f,9.f,9.f);
    }
    void resized() override {
        auto r=getLocalBounds().reduced(22,8);
        title.setBounds(r.removeFromTop(44));placement.setBounds(r.removeFromTop(35));
        routing.setBounds(r.removeFromTop(62));auto sourceRow=r.removeFromTop(30);tag.setBounds(sourceRow.removeFromRight(85));source.setBounds(sourceRow);detail.setBounds(r.removeFromTop(28));
        r.removeFromTop(14);midiTitle.setBounds(r.removeFromTop(24));hint.setBounds(r.removeFromTop(49));
        auto line=r.removeFromTop(35);connect.setBounds(line.removeFromLeft(162).reduced(1));clear.setBounds(line.removeFromLeft(98).reduced(1));state.setBounds(line);
    }
private:
    Processor& processor;
    qqscore::ScoreTheme skin;
    Label title,hint,state,placement,routing,detail,source,midiTitle,tag;
    bool active=false,english=false;
    TextButton connect,clear;
};
AudioProcessorEditor* Processor::createEditor() {
    if(!getEditorView() && !getPlaybackRenderer() && !getEditorRenderer())return new MidiRelayPanel(*this);
    return new Panel(*this);
}
}
