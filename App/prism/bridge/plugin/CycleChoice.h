#pragma once
#include <juce_gui_basics/juce_gui_basics.h>

namespace qqscore {
class CycleChoice final : public juce::TextButton {
public:
    std::function<void()> onChange;
    int getSelectedItemIndex() const { return index; }
    int getSelectedId() const { return index>=0 ? ids[index] : 0; }
    int getNumItems() const { return names.size(); }
    void clear() { names.clear();ids.clear();index=-1;setButtonText(placeholder); }
    void setTextWhenNothingSelected(const juce::String& s) { placeholder=s;if(index<0)setButtonText(s); }
    void addItem(const juce::String& s,int id) { names.add(s);ids.add(id); }
    void addItemList(const juce::StringArray& items,int id) { for(const auto& s:items)addItem(s,id++); }
    void setSelectedItemIndex(int i,juce::NotificationType notify=juce::sendNotificationSync) {
        if(i < -1 || i>=names.size() || i==index)return;
        index=i;setButtonText(i<0?placeholder:names[i]);
        if(notify!=juce::dontSendNotification && onChange)onChange();
    }
    void setSelectedId(int id,juce::NotificationType notify) {setSelectedItemIndex(ids.indexOf(id),notify);}
    void step(bool backwards) {
        if(names.isEmpty() || !isEnabled())return;
        const int i=index<0 ? (backwards?names.size()-1:0)
                            : (index+(backwards?-1:1)+names.size())%names.size();
        setSelectedItemIndex(i);
    }
    bool keyPressed(const juce::KeyPress& k) override {
        if(k.getKeyCode()==juce::KeyPress::leftKey){step(true);return true;}
        if(k.getKeyCode()==juce::KeyPress::rightKey){step(false);return true;}
        return TextButton::keyPressed(k);
    }
private:
    void clicked(const juce::ModifierKeys& mods) override {step(mods.isShiftDown());}
    juce::StringArray names;
    juce::Array<int> ids;
    juce::String placeholder;
    int index=-1;
};
}
