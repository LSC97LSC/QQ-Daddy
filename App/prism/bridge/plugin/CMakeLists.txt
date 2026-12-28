cmake_minimum_required(VERSION 3.22)
option(QQ_DADDY_LITE "Build native components for QQ Daddy Lite" OFF)
set(qq_plugin_version 1.4.63)
set(qq_editor_version 1.4.63)
project(QQAIDaddy VERSION ${qq_plugin_version} LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(JUCE_PATH "" CACHE PATH "JUCE 8 checkout")
set(ARA_SDK_PATH "" CACHE PATH "Celemony ARA SDK umbrella directory")
add_subdirectory("${JUCE_PATH}" "${CMAKE_BINARY_DIR}/JUCE" EXCLUDE_FROM_ALL)
juce_set_ara_sdk_path("${ARA_SDK_PATH}")

juce_add_binary_data(QQKnobMaterial NAMESPACE QQSCWarmKnobData HEADER_NAME QQSCWarmKnobData.h
    SOURCES CompressionKnob/approved-lit.png CompressionKnob/unlit-base.png)

set(qq_daddy_formats VST3)
if(APPLE)
    list(APPEND qq_daddy_formats AU)
endif()

juce_add_plugin(QQAIDaddy
    PRODUCT_NAME "QQ Daddy"
    COMPANY_NAME "Qing Audio"
    BUNDLE_ID "com.qingaudio.qqaidaddy"
    PLUGIN_MANUFACTURER_CODE Qnga
    PLUGIN_CODE Qdad
    ARA_FACTORY_ID "\"com.qingaudio.qqaidaddy.ara.factory.1\""
    ARA_DOCUMENT_ARCHIVE_ID "\"com.qingaudio.qqaidaddy.ara.document.1\""
    FORMATS ${qq_daddy_formats}
    VST3_CATEGORIES Fx Tools
    NEEDS_MIDI_OUTPUT TRUE
    IS_ARA_EFFECT TRUE
    COPY_PLUGIN_AFTER_BUILD FALSE)
target_sources(QQAIDaddy PRIVATE Processor.cpp LiveAudioTap.cpp MidiListen.cpp Playback.cpp Panel.cpp Notes.cpp CoordinatorPort.cpp ScoreModel.cpp ScoreLocks.cpp ProjectGrid.cpp ScoreView.cpp ScoreVelocity.cpp RecognitionControls.cpp ScoreNativeKeys.cpp ScoreGestures.cpp ScoreDocument.cpp ScoreTransportLink.cpp DocumentTransport.cpp PrismPiano.cpp)
if(APPLE)
    enable_language(OBJCXX)
    target_sources(QQAIDaddy PRIVATE HostEditorWindow_mac.mm)
elseif(WIN32)
    target_link_libraries(QQAIDaddy PRIVATE dwmapi shell32)
endif()
target_compile_definitions(QQAIDaddy PUBLIC JUCE_WEB_BROWSER=0 JUCE_USE_CURL=0
    JUCE_VST3_CAN_REPLACE_VST2=0 JUCE_USE_FLAC=0 JUCE_USE_OGGVORBIS=0)
if(MSVC)
    target_compile_options(QQAIDaddy PRIVATE /utf-8 /bigobj)
endif()
target_link_libraries(QQAIDaddy PRIVATE QQKnobMaterial juce::juce_dsp juce::juce_audio_processors juce::juce_audio_formats juce::juce_audio_devices
    juce::juce_cryptography PUBLIC juce::juce_recommended_config_flags)

juce_add_gui_app(QQScoreEditor VERSION ${qq_editor_version} ICON_BIG "${CMAKE_CURRENT_SOURCE_DIR}/../../../assets/qq-ai-daddy.png" PRODUCT_NAME "QQ Score Editor" COMPANY_NAME "Qing Audio"
    BUNDLE_ID "com.qingaudio.qqscore")
target_sources(QQScoreEditor PRIVATE ScoreApp.cpp ScoreView.cpp ScoreVelocity.cpp RecognitionControls.cpp ScoreNativeKeys.cpp ScoreGestures.cpp ScoreModel.cpp ScoreLocks.cpp ScoreTransportLink.cpp PrismPiano.cpp)
target_compile_definitions(QQScoreEditor PRIVATE JUCE_WEB_BROWSER=0 JUCE_USE_CURL=0 JUCE_USE_MP3AUDIOFORMAT=1)
target_compile_definitions(QQScoreEditor PRIVATE QQ_EDITOR_VERSION="${qq_editor_version}")
target_link_libraries(QQScoreEditor PRIVATE QQKnobMaterial juce::juce_dsp juce::juce_audio_utils juce::juce_cryptography)
if(MSVC)
    target_compile_options(QQScoreEditor PRIVATE /utf-8 /bigobj)
endif()

# JUCE's Windows resource rule also consumes Info.txt when only the version changes.
if(WIN32)
    foreach(product QQAIDaddy QQScoreEditor)
        get_target_property(code_dir ${product} JUCE_GENERATED_SOURCES_DIRECTORY)
        add_custom_command(OUTPUT "${code_dir}/${product}_resources.rc" APPEND
                           DEPENDS "${code_dir}/Info.txt")
    endforeach()
endif()

# Optional verification uses the very same native model, MIDI exporter and guide as the ARA editor.
add_executable(QQGridCheck EXCLUDE_FROM_ALL ../verification/grid_and_guide.cpp)
if(MSVC)
    target_compile_options(QQGridCheck PRIVATE /utf-8)
endif()
target_include_directories(QQGridCheck PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}" "${JUCE_PATH}/modules")
target_compile_definitions(QQGridCheck PRIVATE JUCE_GLOBAL_MODULE_SETTINGS_INCLUDED=1 JUCE_USE_CURL=0)
target_link_libraries(QQGridCheck PRIVATE QQAIDaddy juce::juce_recommended_config_flags)

add_executable(QQHistoryCheck EXCLUDE_FROM_ALL ../verification/session_history.cpp
    "${JUCE_PATH}/modules/juce_audio_plugin_client/juce_audio_plugin_client_ARA.cpp"
    "${ARA_SDK_PATH}/ARA_Library/Dispatch/ARAHostDispatch.cpp")
target_include_directories(QQHistoryCheck PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}" "${JUCE_PATH}/modules" "${ARA_SDK_PATH}")
target_compile_definitions(QQHistoryCheck PRIVATE JucePlugin_Build_VST3=1 JUCE_GLOBAL_MODULE_SETTINGS_INCLUDED=1 JUCE_USE_CURL=0)
target_link_libraries(QQHistoryCheck PRIVATE QQAIDaddy juce::juce_recommended_config_flags)
if(MSVC)
    target_compile_options(QQHistoryCheck PRIVATE /utf-8)
endif()
