#pragma once
#include "ScoreSettings.h"
#include <juce_gui_basics/juce_gui_basics.h>

namespace qqsc::dark_refined { class Renderer; }
namespace qqsc::warm_asset { class Renderer; }

namespace qqscore {
struct ScorePalette {
    juce::Colour canvas, panel, surface, display, text, muted, border, note, accent, pitch, grid;
};
class ScoreTheme final : public juce::LookAndFeel_V4 {
public:
    ScoreTheme();
    ~ScoreTheme() override;
    bool isLight() const { return light; }
    void toggle() {
        setLight(!light);
        auto prefs=settings("ScoreAppearance");
        prefs->setValue("light", light);prefs->saveIfNeeded();
    }
    ScorePalette p;
    void drawRotarySlider(juce::Graphics&,int,int,int,int,float,float,float,juce::Slider&) override;
    void drawCornerResizer(juce::Graphics& g, int width, int height, bool hover, bool down) override {
        g.setColour(hover || down ? p.note : p.muted);
        for (int offset : {4, 8, 12})
            g.drawLine((float) width - offset, (float) height - 2,
                       (float) width - 2, (float) height - offset, 1.5f);
    }
    juce::AlertWindow* createAlertWindow(const juce::String& title, const juce::String& message,
            const juce::String& first, const juce::String& second, const juce::String& third,
            juce::MessageBoxIconType icon, int buttons, juce::Component* owner) override {
        auto* dialog = LookAndFeel_V4::createAlertWindow(title, message, first, second, third,
                                                         icon, buttons, owner);
        dialog->setLookAndFeel(this);
        return dialog;
    }
    void drawButtonBackground(juce::Graphics& g, juce::Button& b, const juce::Colour& given, bool hover, bool down) override {
        auto r=b.getLocalBounds().toFloat().reduced(1.f);
        const auto c=b.getToggleState()?p.accent:given;
        const auto face=c.interpolatedWith(juce::Colours::white, hover?.10f:.02f);
        g.setColour(p.border.darker(.3f));g.fillRoundedRectangle(r,3.f);
        auto inner=r.reduced(1);
        juce::ColourGradient grad(face.brighter(down?.01f:.13f),inner.getX(),inner.getY(),face.darker(down?.23f:.10f),inner.getX(),inner.getBottom(),false);
        g.setGradientFill(grad);g.fillRoundedRectangle(inner,2.5f);
        g.setColour(juce::Colours::white.withAlpha(light?.36f:.14f));g.drawHorizontalLine((int)inner.getY(),inner.getX()+3,inner.getRight()-3);
    }
    juce::Font getTextButtonFont(juce::TextButton&, int height) override {
        return uiFont(juce::Font(juce::FontOptions(juce::jlimit(10.f,16.f,height*.67f),juce::Font::bold)));
    }
    juce::Font getLabelFont(juce::Label& label) override { return uiFont(LookAndFeel_V4::getLabelFont(label)); }
    juce::Font getComboBoxFont(juce::ComboBox& box) override { return uiFont(LookAndFeel_V4::getComboBoxFont(box)); }
    juce::Font getPopupMenuFont() override { return uiFont(LookAndFeel_V4::getPopupMenuFont()); }
private:
    static juce::Font uiFont(juce::Font font) {
       #if JUCE_MAC
        font.setPreferredFallbackFamilies({"PingFang SC", "Heiti SC"});
       #elif JUCE_WINDOWS
        font.setPreferredFallbackFamilies({"Microsoft YaHei UI", "Microsoft YaHei"});
       #endif
        return font;
    }
    std::unique_ptr<qqsc::dark_refined::Renderer> darkKnob;
    std::unique_ptr<qqsc::warm_asset::Renderer> warmKnob;
    bool light=false;
    void setLight(bool value) {
        using C=juce::Colour;
        light=value;
        // QQ Super Compression output, GR and panel colours.
        p=light?ScorePalette{C(0xffece8e2),C(0xfff2efea),C(0xffe6e1db),C(0xfff2eee7),C(0xff302e2b),C(0xff59544f),C(0xffc1b9ae),C(0xfff8762f),C(0xfff28949),C(0xff248296),C(0xffc6beb3)}
               :ScorePalette{C(0xff1b1c1e),C(0xff1d1e20),C(0xff17191b),C(0xff1c1d1f),C(0xffe0dfd9),C(0xffb8bbb7),C(0xff3a3c3e),C(0xffe19a4d),C(0xff79c1dc),C(0xff79c1dc),C(0xff393e41)};
        const auto selection = p.panel.interpolatedWith(p.note, light ? .20f : .26f);
        setColourScheme({p.canvas, p.panel, p.panel, p.border, p.text, p.note, p.text, selection, p.text});
        setColour(juce::AlertWindow::backgroundColourId, p.panel);
        setColour(juce::AlertWindow::textColourId, p.text);
        setColour(juce::AlertWindow::outlineColourId, p.border);
        setColour(juce::TooltipWindow::backgroundColourId, p.panel);
        setColour(juce::TooltipWindow::textColourId, p.text);
        setColour(juce::TooltipWindow::outlineColourId, p.border);
        setColour(juce::TextButton::buttonColourId,p.surface);setColour(juce::TextButton::buttonOnColourId,p.accent);
        setColour(juce::TextButton::textColourOffId,p.text);setColour(juce::TextButton::textColourOnId,C(0xff17191b));
        setColour(juce::Label::textColourId,p.text);setColour(juce::ComboBox::backgroundColourId,p.surface);
        setColour(juce::ComboBox::textColourId,p.text);setColour(juce::ComboBox::outlineColourId,p.border);setColour(juce::ComboBox::arrowColourId,p.accent);
        setColour(juce::Slider::thumbColourId,p.accent);setColour(juce::Slider::trackColourId,p.accent.darker());
        setColour(juce::Slider::textBoxTextColourId,p.text);setColour(juce::Slider::textBoxOutlineColourId,p.border);
        setColour(juce::ScrollBar::thumbColourId,p.accent.withAlpha(.70f));
        setColour(juce::PopupMenu::backgroundColourId,p.panel);setColour(juce::PopupMenu::textColourId,p.text);
        setColour(juce::PopupMenu::highlightedBackgroundColourId,selection);setColour(juce::PopupMenu::highlightedTextColourId,p.text);
    }
};
}
