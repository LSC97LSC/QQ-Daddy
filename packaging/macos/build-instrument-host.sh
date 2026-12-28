#!/bin/bash
set -euo pipefail
arch="$1"; work="$2"; product="$3"
root="$(cd "$(dirname "$0")/../.." && pwd)"
sdk="$work/instrument-sdk"
commit=3cdf9ca5d1f5b1b21e0a86832aa4abe55607bd96
archive="$work/../native-transfer/instrument-sdk.zip"
if test -f "$archive"; then
  test "$(shasum -a 256 "$archive" | cut -d' ' -f1)" = 6cdb58554680735a388ac3b5c1e29f2dc368e21b0d1fb9277312ff03c7b23ca2
  python3 -m zipfile -e "$archive" "$sdk"
else
git init -q "$sdk"
git -C "$sdk" remote add origin https://github.com/steinbergmedia/vst3sdk.git
git -C "$sdk" fetch -q --depth 1 origin "$commit"
git -C "$sdk" checkout -q --detach FETCH_HEAD
git -C "$sdk" submodule update --init --depth 1 base cmake pluginterfaces public.sdk
fi
python3 - "$sdk/LICENSE.txt" "$product/Steinberg-MIT.txt" <<'PY'
from pathlib import Path
import sys
if Path(sys.argv[1]).read_text(encoding="utf8") != Path(sys.argv[2]).read_text(encoding="utf8"):
    raise ValueError("VST3 SDK license mismatch")
PY
cmake_bin="$(command -v cmake || true)"
if [[ -z "$cmake_bin" ]]; then
    py="$work/payload/Applications/QQ Daddy.app/Contents/Resources/Stem Engine/bin/python3"
    # HOME is isolated for each run. Cache only the pinned, verified tool
    # across runs. Retry a truncated wheel without skipping digest checks.
    cache="${QQ_DADDY_PIP_CACHE:-$work}/qq-cmake"
    mkdir -p "$cache"
    wheel=cmake-3.31.6-py3-none-macosx_10_10_universal2.whl
    url="https://files.pythonhosted.org/packages/7f/09/516b0d709672bc430eb13278f0316acd34869269447744f5d136daeef689/$wheel"
    expected=da9d4fd9abd571fd016ddb27da0428b10277010b23bb21e3678f8b9e96e1686e
    valid_tool() { test -f "$1" && echo "$expected  $1" | shasum -a 256 -c - >/dev/null; }
    if ! valid_tool "$cache/$wheel"; then
        part="$work/$wheel.partial"
        for attempt in 1 2 3 4; do
            curl -fsSL --connect-timeout 20 --max-time 420 -C - "$url" -o "$part" || true
            if valid_tool "$part"; then
                mv "$part" "$cache/$wheel"
                break
            fi
        done
    fi
    valid_tool "$cache/$wheel" || { echo "CMake wheel failed verification" >&2; exit 1; }
    "$py" -m pip install --no-index --no-deps --target "$work/instrument-build-tools" "$cache/$wheel"
    cmake_bin="$work/instrument-build-tools/cmake/data/bin/cmake"
fi
"$cmake_bin" -S "$root/App/instrument_host" -B "$work/instrument-build" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_OSX_ARCHITECTURES="$arch" -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 -DVST3_SDK_DIR="$sdk"
"$cmake_bin" --build "$work/instrument-build" --config Release --target QQDaddyInstrument QQDaddyDisplay QQDaddyCubaseAX --parallel 4
for target in QQDaddyDisplay QQDaddyCubaseAX QQDaddyInstrument; do
binary="$(find "$work/instrument-build" -type f -name $target -print | head -1)"
install -m755 "$binary" "$product/$target"
codesign --force --sign - "$product/$target"
test "$(lipo -archs "$product/$target")" = "$arch"
codesign --verify --strict "$product/$target"
done
set +e
"$product/QQDaddyInstrument"
status=$?
set -e
test "$status" = 2

