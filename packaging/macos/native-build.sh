#!/bin/bash
set -euo pipefail
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:?Expected a fresh staging folder}"
deps="${2:?Expected a directory containing JUCE and ARA_SDK}"
mkdir -p "$out"
[ "$(uname -s)" = Darwin ]
[ -z "$(ls -A "$out")" ] || { echo "Use a fresh staging folder" >&2; exit 1; }
for entry in "JUCE/.git" "ARA_SDK/ARA_API/ARAInterface.h"; do test -e "$deps/$entry"; done
src="$root/App/prism/bridge/plugin"
build="$out/build"
cmake -S "$src" -B "$build" -DCMAKE_BUILD_TYPE=Release \
  "-DCMAKE_OSX_ARCHITECTURES=arm64;x86_64" -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 \
  "-DJUCE_PATH=$deps/JUCE" "-DARA_SDK_PATH=$deps/ARA_SDK"
cmake --build "$build" --config Release --parallel 4 --target QQAIDaddy_VST3 QQAIDaddy_AU QQScoreEditor
bundle_dir="$build/QQAIDaddy_artefacts/Release"
editor_dir="$build/QQScoreEditor_artefacts/Release"
for bundle in "$bundle_dir/VST3/QQ Daddy.vst3" "$bundle_dir/AU/QQ Daddy.component" "$editor_dir/QQ Score Editor.app"; do
  info="$bundle/Contents/Info.plist"
  /usr/bin/plutil -lint "$info"
  executable="$(/usr/libexec/PlistBuddy -c 'Print CFBundleExecutable' "$info")"
  architectures="$(/usr/bin/lipo -archs "$bundle/Contents/MacOS/$executable")"
  echo "$bundle: $architectures"
  case "$architectures" in
    'x86_64 arm64'|'arm64 x86_64') ;;
    *) echo "Expected both Mac architectures" >&2; exit 1 ;;
  esac
  if [[ "$bundle" == *Editor.app ]]; then expected=1.4.58; else expected=1.4.56; fi
  test "$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$info")" = "$expected"
done
for arch in arm64 x86_64; do
  dir="$out/products/$arch"
  mkdir -p "$dir"
  ditto "$bundle_dir/VST3/QQ Daddy.vst3" "$dir/QQ Daddy.vst3"
  bin="$dir/QQ Daddy.vst3/Contents/MacOS/QQ Daddy"
  /usr/bin/lipo "$bin" -thin "$arch" -output "$dir/plugin-image"
  mv "$dir/plugin-image" "$bin"
  codesign --force --sign - "$dir/QQ Daddy.vst3"
  codesign --verify --strict "$dir/QQ Daddy.vst3"
  test "$(lipo -archs "$bin")" = "$arch"
done
mkdir -p "$out/products/universal"
for bundle in "$bundle_dir/AU/QQ Daddy.component" "$editor_dir/QQ Score Editor.app"; do
  target="$out/products/universal/$(basename "$bundle")"
  ditto "$bundle" "$target"
  codesign --force --sign - "$target"
  codesign --verify --strict "$target"
done
