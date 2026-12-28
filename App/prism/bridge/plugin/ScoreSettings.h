#pragma once
#include <juce_data_structures/juce_data_structures.h>
namespace qqscore {
inline std::unique_ptr<juce::PropertiesFile> settings(const juce::String& group) {
    juce::PropertiesFile::Options opts;
    opts.applicationName=group;
    opts.folderName="Qing Audio/QQ AI Daddy";
    opts.filenameSuffix=".settings";
    opts.osxLibrarySubFolder="Application Support";
    opts.millisecondsBeforeSaving=-1;
    const auto directory=juce::SystemStats::getEnvironmentVariable("QQ_DADDY_SETTINGS_DIR",{});
    if(juce::File::isAbsolutePath(directory))
        return std::make_unique<juce::PropertiesFile>(juce::File(directory).getChildFile(group+".settings"),opts);
    return std::make_unique<juce::PropertiesFile>(opts);
}
}
