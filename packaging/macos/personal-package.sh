#!/bin/bash
set -euo pipefail
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
private_cache="$HOME/Library/Caches/Qing Audio/QQ Daddy"
root="$(cd "$(dirname "$0")/../.." && pwd)"
arch="${1:?architecture}"
export MACOSX_DEPLOYMENT_TARGET="$(cat "$(dirname "$0")/minimum-macos.txt")"
work="${2:?dedicated staging directory}"
native="${3:?verified native products directory}"
inputs="${4:?verified private inputs directory}"
app="$work/payload/Applications/QQ Daddy.app"
mac="$app/Contents/MacOS"
res="$app/Contents/Resources"
editor="$app/Contents/Helpers/QQ Score Editor.app"
engine="$res/Stem Engine"
mkdir -p "$mac" "$engine" "$res/product" "$(dirname "$editor")" "$work/out"
py="$engine/bin/python3"
test -x "$py"
ditto "$root/App" "$res/product"
if [[ "${QQ_BODY_ONLY:-0}" == 1 ]]; then
  for helper in QQDaddyInstrument QQDaddyDisplay QQDaddyCubaseAX; do
    install -m755 "$work/baseline/Payload/Applications/QQ Daddy.app/Contents/Resources/product/instrument_host/$helper" "$res/product/instrument_host/$helper"
  done
else
  bash "$root/packaging/macos/build-instrument-host.sh" "$arch" "$work" "$res/product/instrument_host"
fi
# No native sources in the staged user app.
rm "$res/product/instrument_host/main.cpp" "$res/product/instrument_host/CMakeLists.txt" "$res/product/instrument_host/"*.mm "$res/product/instrument_host/"*.inc
ditto "$root/Manuals" "$res/Manuals"
ditto "$root/packaging/daw-controllers" "$res/宿主扩展"
# Both directories live in the same private workflow staging volume.
if [[ "${QQ_EDITION:-full}" == lite ]]; then
  mkdir -p "$res/Models"; touch "$res/edition-lite"
else
  if [[ "${QQ_BODY_ONLY:-0}" == 1 ]]; then mkdir -p "$res/Models"; else mv "$inputs/Models" "$res/Models"; fi
fi
ditto "$root/App/Models/Pitch" "$res/Models/Pitch"
if [[ "${QQ_EDITION:-full}" != lite ]]; then ditto "$root/App/Models/MSST" "$res/Models/MSST"; fi
mv "$inputs/Examples" "$res/Examples"
ditto "$native/universal/QQ Score Editor.app" "$editor"
for n in Models Examples 'Stem Engine'; do ln -s "../Resources/$n" "$mac/$n"; done
if [[ ! -L "$engine/Models" ]]; then ln -s ../Models "$engine/Models"; else test "$(readlink "$engine/Models")" = ../Models; fi
# The worker has a stable, interpreter-invoked entry filename in existing sessions.
if [[ "${QQ_EDITION:-full}" != lite && "${QQ_BODY_ONLY:-0}" != 1 ]]; then
cp "$root/App/qq_stem_worker.py" "$engine/worker_main.py"
for n in stem_catalog stem_output msst_assets msst_inference; do cp "$root/App/$n.py" "$engine/$n.py"; done
ditto "$root/App/qq_bandit" "$engine/qq_bandit"
fi
cp "$root/packaging/macos/personal-entry.py" "$res/personal-entry.py"
"$py" - "$res" "$root" <<'PY'
import os, pathlib, py_compile, shutil, sys
res,root=map(pathlib.Path,sys.argv[1:])
product=res/'product'
# Keep just runtime modules and data. Work on the staging copy only.
for p in (product/'prism').iterdir():
    if p.is_dir() and p.name in ('bridge','host','live_probe'): shutil.rmtree(p)
shutil.rmtree(product/'Models')
(product/'Models').symlink_to('../Models')
if (res/'edition-lite').exists():
    for path in ['qq_stem_worker.py','msst_inference.py','qq_bandit']:
        item=product/path
        if item.is_dir(): shutil.rmtree(item)
        elif item.exists(): item.unlink()
engine=res/'Stem Engine'
files=[*product.rglob('*.py'),res/'personal-entry.py',*engine.glob('*.py'),*(engine/'qq_bandit').rglob('*.py')]
for f in files:
    py_compile.compile(str(f),cfile=str(f)+'c',dfile='QQ Daddy/'+f.relative_to(res).as_posix(),doraise=True,invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
    f.unlink()
if not (res/'edition-lite').exists() and os.getenv('QQ_BODY_ONLY')!='1': (engine/'qq_stem_worker.py').write_text('import runpy\nrunpy.run_module("worker_main", run_name="__main__")\n')
PY
if [[ "${QQ_EDITION:-full}" == lite ]]; then
  mv "$engine" "$res/Runtime"
  unlink "$mac/Stem Engine"
  py="$res/Runtime/bin/python3"
  clang -arch "$arch" '-DQQ_RUNTIME="Runtime"' "$root/packaging/macos/personal-launch.c" -o "$mac/QQ Daddy"
else
  clang -arch "$arch" "$root/packaging/macos/personal-launch.c" -o "$mac/QQ Daddy"
fi
cp "$mac/QQ Daddy" "$mac/QQ Daddy CLI"
python3 - "$app" "$MACOSX_DEPLOYMENT_TARGET" <<'PY'
import plistlib,sys
from pathlib import Path
p=Path(sys.argv[1])/'Contents/Info.plist'
name='QQ Daddy Lite' if (p.parent/'Resources/edition-lite').exists() else 'QQ Daddy'
p.write_bytes(plistlib.dumps(dict(CFBundleIdentifier='com.qingaudio.qqdaddy',CFBundleName='QQ Daddy',CFBundleDisplayName=name,CFBundleExecutable='QQ Daddy',CFBundlePackageType='APPL',CFBundleIconFile='QQDaddy',CFBundleShortVersionString='1.5.32',CFBundleVersion='1.5.32',LSMinimumSystemVersion=sys.argv[2],CFBundleDevelopmentRegion='zh_CN',CFBundleLocalizations=['zh_CN','en'],NSHighResolutionCapable=True)))
PY
icons="$work/QQDaddy.iconset"; mkdir "$icons"
for z in 16 32 128 256 512; do
  sips -z "$z" "$z" "$root/App/assets/qq-ai-daddy.png" --out "$icons/icon_${z}x${z}.png" >/dev/null
  double=$((2*z)); sips -z "$double" "$double" "$root/App/assets/qq-ai-daddy.png" --out "$icons/icon_${z}x${z}@2x.png" >/dev/null
done
iconutil -c icns "$icons" -o "$res/QQDaddy.icns"
vst="$work/payload/Library/Audio/Plug-Ins/VST3/QQ Daddy.vst3"
au="$work/payload/Library/Audio/Plug-Ins/Components/QQ Daddy.component"
mkdir -p "$(dirname "$vst")" "$(dirname "$au")"
ditto "$native/$arch/QQ Daddy.vst3" "$vst"; ditto "$native/universal/QQ Daddy.component" "$au"
# Isolate all user state for the tests. The installed application writes in the user's own Library.
mkdir -p "$work/test-home" "$work/temporary"
export HOME="$work/test-home" TMPDIR="$work/temporary" NUMBA_CACHE_DIR="$work/jit"
if [[ "${QQ_BODY_ONLY:-0}" != 1 || "$QQ_EDITION" == lite ]]; then
"$py" -B "$root/packaging/macos/ventura_runtime.py" smoke "$arch" "${QQ_EDITION:-full}"
"$mac/QQ Daddy CLI" --check-runtime --result-file "$work/runtime.json"
else
  echo "Bundled playback and split tests follow with the verified external resources"
fi
echo '{"op":"instrument.help"}' | "$mac/QQ Daddy CLI" --project-api - | grep -q instrument.parameters
echo '{"op":"instrument.live.ports"}' | "$mac/QQ Daddy CLI" --project-api - | grep -q inputs
"$py" -B "$root/packaging/macos/check-portable-edit.py" "$mac/QQ Daddy CLI" "$work"
if [[ "${QQ_EDITION:-full}" == lite ]]; then
  test ! -e "$res/Models/Song"
  "$py" -c 'import json,sys; from pathlib import Path; assert "QQ Daddy Lite" in Path(sys.argv[1]).read_text()' "$work/runtime.json"
fi
if [[ "${QQ_BODY_ONLY:-0}" != 1 || "$QQ_EDITION" == lite ]]; then
  "$py" -B "$root/packaging/macos/functional-check.py" "$mac/QQ Daddy CLI" "$work"
fi
"$py" -B "$root/packaging/edition_docs.py" "${QQ_EDITION:-full}" 1.5.32 installer "$res/Manuals"
cp "$root/packaging/agent-kits/${QQ_EDITION:-full}/请把这个喂给agent.zip" "$res/Manuals/"
# Exercise the exact user kit with the bundled CLI, outside the application.
sample="$work/agent-first-run"
"$py" -m zipfile -e "$res/Manuals/请把这个喂给agent.zip" "$sample"
for ext in cpr npr logicx; do
  "$py" "$sample/create_and_verify.py" "$sample/score.json" "$sample/新建.$ext" --cli "$mac/QQ Daddy CLI"
done
"$py" "$sample/create_and_verify.py" "$sample/score.json" "$sample/Portable.logicx"
"$py" -B "$root/packaging/check_ui_text.py" --window
for scale in 1.5 2.0; do "$py" -B "$root/packaging/check_ui_text.py" --window --tk-scaling "$scale"; done
python3 "$root/packaging/macos/check_minimum.py" "$work/payload" "$arch" "$MACOSX_DEPLOYMENT_TARGET"
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
codesign --verify --strict "$vst"; codesign --verify --strict "$au"
pkg="$work/out/QQ-Daddy-1.5.32-macOS-$arch-personal.pkg"
echo "Available space and size of this build before pkgbuild:"
df -h "$work"
du -sh "$work/payload" "$work/test-home" "$work/temporary"
if [[ "${QQ_EDITION:-full}" == lite ]]; then
  pkg="$work/out/QQ-Daddy-Lite-1.5.32-macOS-$arch.pkg"
  python3 "$root/packaging/macos/lite-component.py" "$work/payload" "$pkg"
elif [[ "${QQ_BODY_ONLY:-0}" == 1 ]]; then
  python3 -B "$root/packaging/macos/body_update.py" seal "$work" "$pkg" "$arch"
else
  python3 "$root/packaging/macos/split_components.py" "$work" "$pkg" "$arch"
fi
shasum -a 256 "$pkg"
