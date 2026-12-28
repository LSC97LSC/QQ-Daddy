#pragma once
#include "ScoreModel.h"
#include "ScoreHistory.h"
#include <future>
#include <tuple>
#include <map>
#include "ScoreSettings.h"
#include "ScoreTheme.h"
#include "ScoreGrid.h"
#include "CycleChoice.h"
#include "NativePitchLayer.h"
#include <juce_gui_basics/juce_gui_basics.h>
namespace qqscore {
class ScoreView final : public juce::Component, public juce::TooltipClient, private juce::ScrollBar::Listener, private juce::Timer {
public:
    explicit ScoreView(ScoreTheme&);
    void refreshSkin();
    void parentHierarchyChanged() override;
    void prepareProfiles();
    bool isRecognising() const { return profileBusy(); }
    void cancelRecognition();
    void setFollow(bool enabled);
    std::function<void(bool)> onFollow;
    std::function<void(int,float,float)> onPreviewNote;
    std::pair<float,float> monitorLevels() const;
    void failPianoMonitor();
    ~ScoreView() override;
    void mouseMagnify(const juce::MouseEvent&,float factor) override;
    void showDocumentScore(juce::var, const juce::String&, std::shared_ptr<ScoreHistory>);
    std::function<juce::Result(const juce::var&,const juce::String&,NoteEdit,bool)> onDocumentNoteEdit;
    void show(juce::var score, const juce::String& trackKey = {});
    void setPlayhead(double s);
    bool usingReference() const noexcept {return showingReference;}
    const juce::var& auditionScore() const noexcept {return model;}
    std::function<void()> onAuditionChanged, onCreateReference;
    void setEnglish(bool en);
    void useHoverHelp(std::function<void()> dismissTip);
    bool hoverHelpEnabled() const { return !help.getClickingTogglesState() || help.getToggleState(); }
    juce::File analyzerExecutable;
    bool transportPlaying = false;
    juce::String getTooltip() override;
    juce::PopupMenu createNoteMenu(juce::Point<float>);
    std::function<juce::Result(const juce::var&,const juce::String&)> onCommit;
    std::function<juce::Result(const juce::var&,const juce::String&,PreparedScore*)> onProfileCommit;
    void finishProfileSwitch();
    std::function<void(double)> onSeek;
    std::function<juce::Result(float,float)> onMonitor;
    std::function<void()> onPlay;
    std::function<void(juce::String)> onStatus;
    void paint(juce::Graphics&) override;
    void resized() override;
    void mouseDown(const juce::MouseEvent&) override;
    void mouseDrag(const juce::MouseEvent&) override;
    void mouseUp(const juce::MouseEvent&) override;
    void modifierKeysChanged(const juce::ModifierKeys&) override;
    void mouseEnter(const juce::MouseEvent&) override;
    void mouseExit(const juce::MouseEvent&) override;
    void mouseMove(const juce::MouseEvent&) override;
    void mouseDoubleClick(const juce::MouseEvent&) override;
    void mouseWheelMove(const juce::MouseEvent&,const juce::MouseWheelDetails&) override;
    bool keyPressed(const juce::KeyPress&) override;
    bool hasEditableSelection() const {return model.isObject() && midiLayer.getToggleState() && !selection.isEmpty();}
    bool editorShortcut(const juce::KeyPress& key) {
        const int code = key.getKeyCode();
        if (code == 'C' || code == 'X' || code == 'V')
            return hasKeyboardFocus(false) && keyPressed(key);
        const auto mods = key.getModifiers().getRawFlags() & ~juce::ModifierKeys::shiftModifier;
        return mods == juce::ModifierKeys::commandModifier && (code == 'Z' || code == 'D') && keyPressed(key);
    }
    bool english=false;
private:
    ScoreTheme& skin;
    juce::TextButton velocityLaneButton;
    juce::Rectangle<int> velocityLane, velocityDivider;
    std::optional<juce::Point<float>> hoverPoint;
    int laneHeight=92, maxLaneHeight=0, initialLaneHeight=0;
    void paintVelocityLane(juce::Graphics&,const juce::BigInteger& selectedBits) const;
    int laneNoteAt(juce::Point<float>) const;
    void setLaneVelocity(juce::Point<float>);
    void updateNoteCursor(juce::Point<float>,juce::ModifierKeys);
    static bool velocityChord(juce::ModifierKeys);
    juce::MouseCursor velocityCursor;

   #if JUCE_WINDOWS
    friend struct ScorePeerKeyRouter;
    std::array<bool,26> consumedKeys{};
    void* historyPeer=nullptr;
    void attachHistoryPeer(void*);
   #endif
    class MidiDrag final : public juce::TextButton {
    public:
        explicit MidiDrag(ScoreView& v):owner(v){}
        void mouseDown(const juce::MouseEvent& e) override {started=false;TextButton::mouseDown(e);}
        void mouseDrag(const juce::MouseEvent& e) override;
        ScoreView& owner;bool started=false;
    } drag;
    juce::TextButton compareEngine, follow, overviewButton;
    juce::ComboBox gridChoice;
    std::unique_ptr<juce::PropertiesFile> navigation = settings("ScoreNavigation");
    void followPlayhead();
    enum class GridPoint { nearest, next, previous, floor };
    double snappedBeat(double beat,GridPoint where=GridPoint::nearest) const;
    double gridSeconds(double time,GridPoint where=GridPoint::nearest) const;
    bool freeTrim=false, deselectOnClick=false;
    double minMove=0., maxMove=0.;
    juce::var editable,reference;
    bool showingReference=false, previousPitch=false, previousMidi=true;
    bool hasPrism=false;
    int previousSelection=-1;
    juce::Array<int> previousIndices;
    void switchEngine();
    juce::TextButton original, restore, saveMidi, pitchLayer, midiLayer, help, play, undo, redo, remove;
    bool listenAudio=true, listenPiano=false;
    double audioDb=0, pianoDb=0;
    void updateMixer();
    void loadMonitorSettings(const juce::String& key);
    std::unique_ptr<juce::Component> mixPanel;
    std::unique_ptr<juce::PropertiesFile> monitorPrefs;
    juce::String monitorContext;
    juce::Rectangle<int> mixerBounds, chordBounds;
    void initialiseRecognition();
    void refreshRecognition();
    void layoutRecognition(juce::Rectangle<int>);
    void chooseRecognition(const juce::String&,double);
    bool selectCachedProfile(const juce::String&,double);
    struct SwitchRequest { juce::var score; juce::String previous, key; bool reference=false; };
    class SwitchTimer final : public juce::Timer {
    public:
        explicit SwitchTimer(ScoreView& v) : view(v) {}
        void timerCallback() override { view.pollProfileSwitch(false); }
    private:
        ScoreView& view;
    } switchTimer{*this};
    std::shared_ptr<SwitchRequest> wanted, preparing;
    std::future<PreparedScore> preparedFile;
    std::optional<PreparedScore> readyFile;
    void pollProfileSwitch(bool wait);
    juce::String currentAlgorithm() const;
    void timerCallback() override;
    std::array<juce::TextButton,4> profiles;
    class SensitivityDial final : public juce::Slider {
    public:
        void mouseDown(const juce::MouseEvent&) override;
        void mouseDrag(const juce::MouseEvent&) override;
        void mouseUp(const juce::MouseEvent&) override;
        bool keyPressed(const juce::KeyPress&) override;

    private:
        juce::Point<float> last;
        double continuous=0.;
        std::unique_ptr<ScopedDragNotification> drag;
    } sensitivity;
    juce::Label sensitivityName, sensitivityValue;
    bool pendingSensitivity=false;
    struct ProfileWorker { std::unique_ptr<juce::ChildProcess> process; juce::File progress; bool prism; };
    std::map<juce::String,ProfileWorker> profileWorkers;
    bool profileBusy() const { return profileWorkers.count(editable["file"].toString())!=0; }
    juce::Label info, velocityLabel;
    int lastPreviewPitch = -1;
    void previewNote(int pitch, float velocityValue);
    juce::Slider velocity, pitchBrightness;
    void refreshPitchBrightnessTip();
    juce::var model,preview;
    struct OverviewImage { juce::String png; juce::Image image; };
    std::vector<OverviewImage> recentOverviews;
    juce::Image pitchImage;
    NativePitchLayer nativePitch;
    void loadPitch();
    std::unique_ptr<juce::PropertiesFile> viewSettings;
    ScoreHistory localHistory;
    std::shared_ptr<ScoreHistory> documentHistory;
    NoteHistoryStack& activeStack() { return noteHistory().stackFor(showingReference?prismEditKey(editable):juce::String{}); }
    ScoreHistory& noteHistory() { return documentHistory ? *documentHistory : localHistory; }
    juce::Array<int> selection;
    juce::Rectangle<float> marquee;
    bool localCommit=false;
    bool clickToSeek=false, dragged=false;
    double pitchScrollRemainder=0;
    std::optional<NoteRange> scope;
    juce::ScrollBar horizontal{false}, vertical{true};
    std::unique_ptr<juce::FileChooser> midiChooser;
    juce::ScopedMessageBox shortcutDialog;
    enum class Gesture { none, velocityEdit, pan, region, select, draw, move, leftEdge, rightEdge };
    Gesture gesture=Gesture::none;
    int initialLow=0,initialHigh=127;
    double initialStart=0, timeDelta=0;
    int pitchDelta=0, velocityDelta=0;
    void scrollBarMoved(juce::ScrollBar*, double) override;
    void restoreOriginal();
    void saveMidiAs();
    void requestSeek(float x);
    void saveViewport();
    void fit();
    void toggleOverview();
    void refreshOverviewButton();
    int noteAt(juce::Point<float>) const;
    Gesture noteGesture(int index,float x) const;
    juce::var drawnNote(double anchor,double cursor,int pitch) const;
    void transposeSelected(int semitones);
    void duplicateSelected();
    void editFromNoteMenu(int command,double cut);
    using VisibleRange = std::tuple<double,double,int,int>;
    VisibleRange visibleRange() const { return {start,length,low,high}; }
    std::optional<VisibleRange> returnView;
    VisibleRange fittedView{};
    void restoreViewport();
    void changedView();
    void history(bool redo);
    void shortcuts();
    void updateHelpLabel();
    void select(int index);
    NoteRange marqueeRange() const;
    juce::BigInteger visibleSelection() const;
    juce::BigInteger pitchesInSelection(const juce::BigInteger&) const;
    void verticalZoom(double factor,float y);
    void pan(double delta);
    int selectedPitch(const juce::var& note) const;
    juce::var editedNote(int i) const;
    
    juce::String dragRevision;
    juce::Rectangle<int> wave,ruler,roll,overviewStrip,keys,rail;
    int selected=-1,low=40,high=76;
    double length=10,start=0,playhead=-1;
    enum class Overview { none, move, left, right, height, velocityHeight };
    Overview overview=Overview::none;
    int waveHeight=62, oldWaveHeight=62;
    double initialSpan=0;
    juce::Rectangle<int> divider;
    juce::Rectangle<float> overviewRange() const;
    Overview overviewHit(juce::Point<float>) const;
    juce::Point<float> down;
    double timeAt(float)const;
    int pitchAt(float)const;
    juce::Rectangle<float> rect(const juce::var&)const;
    void zoom(double,double,double anchor=.5);
    void feedback();
    bool commit(juce::var, NoteEdit action=NoteEdit::edit, const juce::Array<int>* desiredSelection=nullptr);
    bool erase();
    bool copySelectedNotes(bool cut);
    bool pasteNotes();
    void toggleSelectedLocks();
    bool commitRaw(juce::var, NoteEdit);
    void trimSelectedOverlaps();
};

class ScoreTips final : public juce::TooltipWindow {
public:
    ScoreTips(juce::Component& owner,ScoreView& editor)
        : TooltipWindow(&owner,550), panel(owner), score(editor) {}

    juce::String getTipFor(juce::Component& c) override {
        if(!score.hoverHelpEnabled()) return {};
        if((&c!=&panel && !panel.isParentOf(&c)) || c.isCurrentlyBlockedByAnotherModalComponent()) return {};
        if(juce::ModifierKeys::getCurrentModifiersRealtime().isAnyMouseButtonDown()) return {};
        // Sliders, editable values and combo boxes contain child labels. Walk to
        // the owning control so hovering the displayed value gives the same help.
        for(auto* item=&c; item; item=item->getParentComponent()){
            if(auto* bar=dynamic_cast<juce::ScrollBar*>(item)) return bar->isVertical()
                ? tr(score.english,"Scroll the visible pitches.","上下移动当前显示的音高范围。")
                : tr(score.english,"Scroll the visible time range.","左右移动当前显示的时间范围。");
            if(auto* client=dynamic_cast<juce::TooltipClient*>(item)){
                const auto tip=client->getTooltip();
                if(tip.isNotEmpty())return tip;
            }
            if(item==&panel)break;
        }
        return score.getTooltip();
    }
private:
    juce::Component& panel;
    ScoreView& score;
};
}
