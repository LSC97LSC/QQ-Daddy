#include <juce_audio_processors_headless/juce_audio_processors_headless.h>
#include <cmath>
#include <iostream>

int main (int argc, char** argv)
{
    if (argc != 2) return 2;
    juce::ScopedJuceInitialiser_GUI init;
    juce::VST3PluginFormatHeadless format;
    juce::OwnedArray<juce::PluginDescription> types;
    format.findAllTypesForFile (types, juce::String::fromUTF8 (argv[1]));
    if (types.size() != 1) return 3;
    juce::MemoryBlock state;
    for (int pass = 0; pass < 2; ++pass)
    {
        juce::String error;
        auto plugin = format.createInstanceFromDescription (*types[0], 48000.0, 512, error);
        if (!plugin) { std::cerr << error << std::endl; return 4; }
        plugin->setPlayConfigDetails (2, 2, 48000, 512);
        plugin->prepareToPlay (48000, 512);
        if (pass) plugin->setStateInformation (state.getData(), (int) state.getSize());
        juce::AudioBuffer<float> samples (2, 512);
        juce::MidiBuffer midi;
        float peak = 0;
        for (int b = 0; b < 8; ++b)
        {
            samples.clear();
            for (int ch = 0; ch < 2; ++ch) samples.setSample (ch, 32, 0.125f);
            plugin->processBlock (samples, midi);
            for (int i = 0; i < 512; ++i)
                for (int ch = 0; ch < 2; ++ch)
                {
                    auto v = samples.getSample (ch, i);
                    if (!std::isfinite (v)) return 5;
                    peak = std::max (peak, std::abs (v));
                }
        }
        if (peak <= 0.0f) return 6;
        if (!pass) plugin->getStateInformation (state);
        plugin->releaseResources();
        std::cout << "VST3 audio pass " << pass << ", peak " << peak << std::endl;
    }
}
