#!/bin/bash
set -euo pipefail
arch="$QQ_TARGET_ARCH"
test "$(uname -m)" = "$arch"
sw_vers -productVersion
work=$(mktemp -d "$RUNNER_TEMP/qqd-cpr-XXXXXX")
cache="$HOME/Library/Caches/Qing Audio/QQ Daddy/runtime-$arch"
if [[ "$arch" == arm64 ]]; then
  digest=f8df308b918750a466bf585b14befd4349e69d5135b83090254e6f2ee65b1bf1
else
  digest=7b7b393c53c8371509087a60d858ee2567bc439bda13c81564647f79f3905224
fi
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
archive="$cache/$digest.tgz"
if ! test -f "$archive" || ! echo "$digest  $archive" | shasum -a 256 -c -; then
  if [[ "$arch" == arm64 ]]; then asset_id=238333928; else asset_id=238334023; fi
  archive="$work/python.tgz"
  url="https://api.github.com/repos/astral-sh/python-build-standalone/releases/assets/$asset_id?build=$GITHUB_RUN_ID"
  python3 packaging/macos/github_payload.py "$url" "$archive" "$digest"
fi
echo "$digest  $archive" | shasum -a 256 -c -
mkdir -p "$work/runtime"
tar -xzf "$archive" --strip-components 1 -C "$work/runtime"
py="$work/runtime/bin/python3"
export TMPDIR="$work" PIP_CACHE_DIR="$work/pip" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
"$py" -c 'import platform,sys; print(platform.machine()); assert platform.machine()==sys.argv[1]' "$arch"
/usr/bin/osascript -l JavaScript -e 'function run(a){return JSON.stringify({op:a[0],source:a[1]})}' summary '/tmp/测试 01.cpr' | "$py" -c 'import sys,json;assert json.load(sys.stdin)==dict(op="summary",source="/tmp/测试 01.cpr");print("JXA JSON PASS")'
for attempt in 1 2 3; do
  if "$py" -m pip --disable-pip-version-check install --only-binary=:all: --retries 4 --timeout 90 --no-cache-dir cbor2==5.6.5 zstandard==0.25.0 numpy==2.2.6 soundfile==0.13.1; then break; fi
  if [[ "$attempt" == 3 ]]; then exit 1; fi
  sleep 4
done
mkdir -p "$work/home"
export HOME="$work/home" QQ_DADDY_SETTINGS_DIR="$work/settings"
"$py" -B packaging/macos/qa_launch.py "$work"
"$py" -B packaging/check_instrument_and_stems.py --output "$work"
"$py" -B packaging/check_cpr_edits.py --output "$work"
"$py" -B packaging/check_cpr_edits.py --output "$work" --lite
"$py" -B packaging/check_clip_history.py --output "$work"
"$py" -B packaging/check_clip_history.py --output "$work" --lite
"$py" -B packaging/check_track_registry.py --output "$work"
"$py" -B packaging/check_track_registry.py --output "$work" --lite
"$py" -B packaging/check_midi_parts.py --output "$work"
"$py" -B packaging/check_midi_parts.py --output "$work" --lite
"$py" -B packaging/check_cc_rescue.py --output "$work"
"$py" -B packaging/check_cc_rescue.py --output "$work" --lite
"$py" -B packaging/check_cc_merge.py --output "$work"
"$py" -B packaging/check_cc_merge.py --output "$work" --lite
"$py" -B packaging/check_studio_song.py --output "$work"
"$py" -B packaging/check_studio_song.py --output "$work" --lite
"$py" -B packaging/check_arranger_markers.py --output "$work"
"$py" -B packaging/check_arranger_markers.py --output "$work" --lite
"$py" -B packaging/check_reaper_patterns.py --output "$work"
"$py" -B packaging/check_reaper_patterns.py --output "$work" --lite
"$py" -B packaging/check_reaper_edit.py --output "$work"
"$py" -B packaging/check_reaper_edit.py --output "$work" --lite
"$py" -B packaging/check_cross_daw.py --output "$work"
"$py" -B packaging/check_cross_daw.py --output "$work" --lite
"$py" -B packaging/qa_mac_rescue.py "$work"
"$py" -B packaging/check_logic_d109.py --output "$work"
"$py" -B packaging/check_logic_d109.py --output "$work" --lite
"$py" -B packaging/check_logic_controls.py --output "$work"
"$py" -B packaging/check_logic_controls.py --output "$work" --lite
"$py" -B packaging/check_logic_audit.py --output "$work"
"$py" -B packaging/check_logic_audit.py --output "$work" --lite
for edition in full lite; do
  "$py" -B packaging/check_reaper_bridge.py --output "$work" --cli "$work/$edition.app/Contents/MacOS/QQ Daddy CLI"
  "$py" -B packaging/check_reaper_extensions.py --output "$work" --cli "$work/$edition.app/Contents/MacOS/QQ Daddy CLI"
  "$py" -B packaging/live_arrangement_check.py --cli "$work/$edition.app/Contents/MacOS/QQ Daddy CLI" --out "$work"
done
echo "SMOKE $QQ_MAC_MODE $arch PASS"
