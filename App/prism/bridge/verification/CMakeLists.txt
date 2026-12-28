cmake_minimum_required(VERSION 3.20)
project(BridgeOuterTest LANGUAGES CXX)
set(ARA_SDK_DIR "" CACHE PATH "Celemony ARA SDK root")
set(VST3_SDK_DIR "" CACHE PATH "Steinberg VST3 3.7 SDK root")
set(SDK_RELEASE_LIBS "" CACHE PATH "Matching MSVC x64 SDK Release libraries")
add_executable(bridge-outer-test outer_host.cpp
    "${VST3_SDK_DIR}/public.sdk/source/common/memorystream.cpp"
    "${VST3_SDK_DIR}/public.sdk/source/vst/hosting/module_win32.cpp")
target_compile_features(bridge-outer-test PRIVATE cxx_std_17)
target_compile_definitions(bridge-outer-test PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX UNICODE _UNICODE
    RELEASE ARA_VALIDATE_API_CALLS=1 ARA_ENABLE_INTERNAL_ASSERTS=1 ARA_ENABLE_DEBUG_OUTPUT=1)
target_compile_options(bridge-outer-test PRIVATE /utf-8 /EHsc)
target_include_directories(bridge-outer-test PRIVATE "${ARA_SDK_DIR}" "${VST3_SDK_DIR}" ../../host ../plugin)
foreach(lib IN ITEMS ARA_Host_Library sdk_hosting sdk_common base pluginterfaces)
    target_link_libraries(bridge-outer-test PRIVATE "${SDK_RELEASE_LIBS}/${lib}.lib")
endforeach()
target_link_libraries(bridge-outer-test PRIVATE shell32 user32 ole32 uuid shlwapi)
