#!/bin/bash
set -euo pipefail
arch="$1"; work="$2"; product="$3"
root="$(cd "$(dirname "$0")/../.." && pwd)"
sdk="$work/instrument-sdk"
commit=3cdf9ca5d1f5b1b21e0a86832aa4abe55607bd96
git init -q "$sdk"
git -C "$sdk" fetch -q --depth 1 https://github.com/steinbergmedia/vst3sdk.git "$commit"
git -C "$sdk" checkout -q --detach FETCH_HEAD
git -C "$sdk" submodule update --init --depth 1 base cmake pluginterfaces public.sdk
cmp "$sdk/LICENSE.txt" "$product/Steinberg-MIT.txt"
cmake -S "$root/App/instrument_host" -B "$work/instrument-build" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_OSX_ARCHITECTURES="$arch" -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 -DVST3_SDK_DIR="$sdk"
cmake --build "$work/instrument-build" --config Release --target QQDaddyInstrument --parallel 4
binary="$(find "$work/instrument-build" -type f -name QQDaddyInstrument -print | head -1)"
install -m755 "$binary" "$product/QQDaddyInstrument"
codesign --force --sign - "$product/QQDaddyInstrument"
test "$(lipo -archs "$product/QQDaddyInstrument")" = "$arch"
set +e
"$product/QQDaddyInstrument"
status=$?
set -e
test "$status" = 2

