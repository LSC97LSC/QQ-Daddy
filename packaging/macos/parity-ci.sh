#!/bin/bash
set -euo pipefail
umask 077
work="$QD_WORK"
arch="$(uname -m)"
echo "ARCH $arch macOS $(sw_vers -productVersion)"
export QQ_DADDY_PIP_CACHE="$HOME/Library/Caches/Qing Audio/QQ Daddy/runtime-$arch/pip"
mkdir -p "$work/home" "$work/build/payload/Applications/QQ Daddy.app/Contents/Resources"
export HOME="$work/home" CFFIXED_USER_HOME="$work/home" TMPDIR="$work" PYTHONDONTWRITEBYTECODE=1
export DB5035_AGENT_DIR="$HOME/db-test" QQ_DADDY_SETTINGS_DIR="$HOME/qa-settings"
ditto -x -k "$work/native-transfer/plugins.zip" "$work/fixtures"
mkdir -p "$HOME/Library/Audio/Plug-Ins"
ln -s "$work/fixtures/Library/Audio/Plug-Ins/VST3" "$HOME/Library/Audio/Plug-Ins/VST3"
for edition in lite full; do
  if test -f "$work/$edition.path"; then
    pkgutil --expand-full "$(cat "$work/$edition.path")" "$work/$edition"
    py="$(find "$work/$edition" -name python3 -path '*/bin/python3' | head -1)"
    if test -x "$py"; then
      "$py" -B -c 'import sys,platform;print("Python",platform.machine(),sys.version)'
      echo "$py" >"$work/$edition.py"
      dest="$work/build/payload/Applications/QQ Daddy.app/Contents/Resources/Stem Engine"
      if ! test -e "$dest"; then ln -s "$(dirname "$(dirname "$py")")" "$dest"; fi
    fi
  fi
done
bash packaging/macos/build-instrument-host.sh "$arch" "$work/build" "$PWD/App/instrument_host"
App/instrument_host/QQDaddyCubaseAX --self-test
echo "PASS macOS native architecture, signature and AX identity filter"
# Compile an isolated QA fixture for DB-5035's realtime-only input.
# The fresh copy is never installed or included in any binary return.
python3 -B - "$work" <<'PY'
from pathlib import Path
import sys,shutil
w=Path(sys.argv[1])
fixture=w/'fixture-src'
shutil.copytree('App/instrument_host',fixture,ignore=shutil.ignore_patterns('QQDaddy*'))
p=fixture/'offline_render.inc'
s=p.read_text()
assert s.count('const auto mode=isSynth?kRealtime:kOffline;')==1
p.write_text(s.replace('const auto mode=isSynth?kRealtime:kOffline;','const auto mode=kRealtime;'))
PY
cm="$(command -v cmake || echo "$work/build/instrument-build-tools/cmake/data/bin/cmake")"
"$cm" -S "$work/fixture-src" -B "$work/fixture-build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_ARCHITECTURES="$arch" -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 -DVST3_SDK_DIR="$work/build/instrument-sdk"
"$cm" --build "$work/fixture-build" --target QQDaddyDisplay --parallel 4
codesign --force --sign - "$work/fixture-build/QQDaddyDisplay"
failed=0
for edition in lite full; do
  if ! test -f "$work/$edition.py"; then echo "Missing cached runtime $edition"; failed=1; continue; fi
  py="$(cat "$work/$edition.py")"
  echo "TESTING $edition on $arch"
  export QD_EDITION="$edition"
  "$py" -B packaging/macos/check_parity.py || failed=1
done
exit "$failed"

