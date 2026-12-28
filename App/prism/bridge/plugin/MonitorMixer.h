#pragma once
#include <juce_gui_basics/juce_gui_basics.h>
namespace qqscore {
class MonitorMixer final : public juce::Component {
public:
    std::function<void()> onFinish;
    MonitorMixer(bool english,bool hearAudio,bool hearPiano,double audioDb,double pianoDb,
                 std::function<bool(bool,bool,double,double)> change):apply(std::move(change)){
        setMouseClickGrabsKeyboardFocus(false);
        audio.setButtonText(english?"Audio":juce::String::fromUTF8("原音"));
        piano.setButtonText(english?"Guide piano":juce::String::fromUTF8("钢琴导听"));
        audio.setToggleState(hearAudio,juce::dontSendNotification);piano.setToggleState(hearPiano,juce::dontSendNotification);
        for(auto* b:{&audio,&piano}){addAndMakeVisible(b);b->setMouseClickGrabsKeyboardFocus(false);b->setClickingTogglesState(true);b->onClick=[this]{update();if(onFinish)onFinish();};}
        for(auto* s:{&audioLevel,&pianoLevel}){
            addAndMakeVisible(s);s->setMouseClickGrabsKeyboardFocus(false);s->setRange(-60,6,.1);s->setTextValueSuffix(" dB");s->setNumDecimalPlacesToDisplay(1);
            s->setSliderStyle(juce::Slider::RotaryHorizontalVerticalDrag);
            s->setMouseDragSensitivity(220);
            s->setVelocityModeParameters(0.16,1,0.,true,juce::ModifierKeys::shiftModifier);
            s->setDoubleClickReturnValue(true,0);
            s->onValueChange=[this,s]{update();if(!s->isMouseButtonDown()&&onFinish)onFinish();};
            s->onDragEnd=[this]{if(onFinish)onFinish();};
        }
        audio.setComponentID("original-on");piano.setComponentID("guide-on");audioLevel.setComponentID("original-db");pianoLevel.setComponentID("guide-db");
        auto tip=[english](const char* en,const char* zh){return juce::String::fromUTF8(english?en:zh);};
        audio.setTooltip(tip("Toggle the original audio on this track. Both buttons lit means a mix.",
                             "点亮后监听本轨原音。两路都点亮时，听到原音和钢琴的混合声。"));
        piano.setTooltip(tip("Toggle the piano guide for this track's MIDI notes.",
                             "点亮后用钢琴试听本轨的 MIDI 音符。熄灭原音可以单独听钢琴。"));
        const auto dialHelp=tip("Shift-drag for fine adjustment. Alt-click or double-click for 0 dB.",
                                "按住 Shift 拖动可微调。Alt 单击或双击回到 0 dB。");
        audioLevel.setTooltip(tip("Original audio level. ","本轨原音电平。")+dialHelp);
        pianoLevel.setTooltip(tip("Guide piano level. ","本轨钢琴导听电平。")+dialHelp);
        audioLevel.setValue(audioDb,juce::dontSendNotification);pianoLevel.setValue(pianoDb,juce::dontSendNotification);
    }
    void paint(juce::Graphics& g) override {
        auto area=getLocalBounds().toFloat().reduced(.75f);
        g.setColour(findColour(juce::PopupMenu::backgroundColourId));
        g.fillRoundedRectangle(area,6.f);
        g.setColour(findColour(juce::ComboBox::outlineColourId));
        g.drawRoundedRectangle(area,6.f,1.25f);
    }
    void resized()override{
        auto body=getLocalBounds().reduced(3,2);
        auto original=body.removeFromTop(body.getHeight()/2);
        auto place=[](juce::Rectangle<int> row,juce::TextButton& toggle,juce::Slider& dial){
            const bool stacked=row.getHeight()>=72;
            toggle.setBounds(row.removeFromTop(juce::jlimit(17,25,row.getHeight()/3)).reduced(1,0));
            const auto position=stacked?juce::Slider::TextBoxBelow:juce::Slider::TextBoxRight;
            if(dial.getTextBoxPosition()!=position || dial.getTextBoxWidth()!=58)
                dial.setTextBoxStyle(position,false,58,18);
            dial.setBounds(row.reduced(1,1));
        };
        place(original,audio,audioLevel);
        place(body,piano,pianoLevel);
    }
private:
    void update(){if(!apply(audio.getToggleState(),piano.getToggleState(),audioLevel.getValue(),pianoLevel.getValue()))piano.setToggleState(false,juce::dontSendNotification);}
    juce::TextButton audio,piano;juce::Slider audioLevel,pianoLevel;
    std::function<bool(bool,bool,double,double)> apply;
};
}
