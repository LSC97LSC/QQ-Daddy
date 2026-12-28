#!/bin/bash
set -euo pipefail
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PIP_DISABLE_PIP_VERSION_CHECK=1
export PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=6
arch="$1"; work="$2"
export MACOSX_DEPLOYMENT_TARGET="$(cat "$(dirname "$0")/minimum-macos.txt")"
engine="$work/payload/Applications/QQ Daddy.app/Contents/Resources/Stem Engine"
cache="$HOME/Library/Caches/Qing Audio/QQ Daddy/runtime-$arch"
export PIP_CACHE_DIR="${QQ_DADDY_PIP_CACHE:-$cache/pip}"
mkdir -p "$engine" "$cache"
chmod 700 "$cache"
extra_wheels=()
case "$arch" in
  arm64) asset_id=238333928; digest=f8df308b918750a466bf585b14befd4349e69d5135b83090254e6f2ee65b1bf1; torch=2.5.1; torchaudio=2.5.1; ort=1.22.1 ;;
  x86_64) asset_id=238334023; digest=7b7b393c53c8371509087a60d858ee2567bc439bda13c81564647f79f3905224; torch=2.2.2; torchaudio=2.2.2; ort=1.19.2; extra_wheels=(numba==0.61.2 llvmlite==0.44.0) ;;
  *) exit 2 ;;
esac
url="https://api.github.com/repos/astral-sh/python-build-standalone/releases/assets/$asset_id?build=$GITHUB_RUN_ID"
archive="$cache/$digest.tgz"
if ! test -f "$archive" || ! echo "$digest  $archive" | shasum -a 256 -c -; then
    python3 "$(dirname "$0")/github_payload.py" "$url" "$work/python.tgz" "$digest"
    mv "$work/python.tgz" "$archive"
fi
tar -xzf "$archive" --strip-components 1 -C "$engine"
py="$engine/bin/python3"
"$py" -c 'import _tkinter, platform, sys; assert platform.machine()==sys.argv[1]; print("Tk",_tkinter.TK_VERSION,platform.machine())' "$arch"
# pip otherwise chooses a macOS 14 wheel on newer build machines even
# when the compiler target is lower. Pin the tested wheels by URL and digest.
"$py" "$(dirname "$0")/ventura_runtime.py" requirements "$arch" "${QQ_EDITION:-full}" > "$work/runtime-wheels.txt"
if [[ "${QQ_EDITION:-full}" == lite ]]; then
  "$py" -m pip install -r "$work/runtime-wheels.txt" "onnxruntime==$ort" 'cbor2==5.6.5' 'zstandard==0.25.0' 'python-rtmidi==1.5.8' 'soundfile==0.13.1' 'soxr==0.5.0.post1'
  "$py" -c 'import tkinter, tkinterdnd2, onnxruntime, soundfile, soxr, rtmidi, cbor2, zstandard'
  exit 0
fi
# Wheels must be built for the interpreter being shipped, including under Rosetta.
"$py" -m pip install -r "$work/runtime-wheels.txt" "torch==$torch" "torchaudio==$torchaudio" "onnxruntime==$ort" \
  'cbor2==5.6.5' 'zstandard==0.25.0' 'python-rtmidi==1.5.8' 'soundfile==0.13.1' 'soxr==0.5.0.post1' \
  'PyYAML==6.0.2' 'librosa==0.11.0' 'beartype==0.18.5' 'rotary-embedding-torch==0.6.5' \
  einops julius ml_collections resampy requests tqdm pydub six packaging ${extra_wheels[@]+"${extra_wheels[@]}"}
"$py" -m pip install 'setuptools<81' wheel 'Cython<4'
ARCHFLAGS="-arch $arch" "$py" -m pip install --no-build-isolation 'diffq==0.2.4'
"$py" -m pip install --no-deps 'audio-separator==0.48.0'
"$py" -c 'from audio_separator.separator.architectures.mdxc_separator import MDXCSeparator; from audio_separator.separator.architectures.demucs_separator import DemucsSeparator; import onnxruntime, soundfile, soxr, tkinterdnd2; print("Loaded separation and note backends")'
