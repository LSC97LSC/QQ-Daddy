#!/bin/bash
set -euo pipefail
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
private_cache="$HOME/Library/Caches/Qing Audio/QQ Daddy"
root="$(cd "$(dirname "$0")/../.." && pwd)"
arch="${1:?architecture}"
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
bash "$root/packaging/macos/build-instrument-host.sh" "$arch" "$work" "$res/product/instrument_host"
rm "$res/product/instrument_host/main.cpp" "$res/product/instrument_host/CMakeLists.txt"
ditto "$root/Manuals" "$res/Manuals"
# Both directories live in the same private workflow staging volume.
mv "$inputs/Models" "$res/Models"
ditto "$root/App/Models/Pitch" "$res/Models/Pitch"
ditto "$root/App/Models/MSST" "$res/Models/MSST"
mv "$inputs/Examples" "$res/Examples"
ditto "$native/universal/QQ Score Editor.app" "$editor"
for n in Models Examples 'Stem Engine'; do ln -s "../Resources/$n" "$mac/$n"; done
ln -s ../Models "$engine/Models"
# The worker has a stable, interpreter-invoked entry filename in existing sessions.
cp "$root/App/qq_stem_worker.py" "$engine/worker_main.py"
for n in stem_catalog stem_output msst_assets msst_inference; do cp "$root/App/$n.py" "$engine/$n.py"; done
ditto "$root/App/qq_bandit" "$engine/qq_bandit"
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
engine=res/'Stem Engine'
files=[*product.rglob('*.py'),res/'personal-entry.py',*engine.glob('*.py'),*(engine/'qq_bandit').rglob('*.py')]
for f in files:
    py_compile.compile(str(f),cfile=str(f)+'c',dfile='QQ Daddy/'+f.relative_to(res).as_posix(),doraise=True)
    f.unlink()
(engine/'qq_stem_worker.py').write_text('import runpy\nrunpy.run_module("worker_main", run_name="__main__")\n')
PY
clang -arch "$arch" "$root/packaging/macos/personal-launch.c" -o "$mac/QQ Daddy"
cp "$mac/QQ Daddy" "$mac/QQ Daddy CLI"
python3 - "$app" <<'PY'
import plistlib,sys
from pathlib import Path
p=Path(sys.argv[1])/'Contents/Info.plist'
p.write_bytes(plistlib.dumps(dict(CFBundleIdentifier='com.qingaudio.qqdaddy',CFBundleName='QQ Daddy',CFBundleDisplayName='QQ Daddy',CFBundleExecutable='QQ Daddy',CFBundlePackageType='APPL',CFBundleIconFile='QQDaddy',CFBundleShortVersionString='1.4.43',CFBundleVersion='1.4.43',CFBundleDevelopmentRegion='zh_CN',CFBundleLocalizations=['zh_CN','en'],NSHighResolutionCapable=True)))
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
"$mac/QQ Daddy CLI" --check-runtime --result-file "$work/runtime.json"
echo '{"op":"instrument.help"}' | "$mac/QQ Daddy CLI" --project-api - | grep -q instrument.parameters
echo '{"op":"instrument.live.ports"}' | "$mac/QQ Daddy CLI" --project-api - | grep -q inputs
"$py" -B "$root/packaging/macos/check-portable-edit.py" "$mac/QQ Daddy CLI" "$work"
"$py" -B "$root/packaging/macos/functional-check.py" "$mac/QQ Daddy CLI" "$work"
"$py" -B "$root/packaging/check_ui_text.py" --window
for scale in 1.5 2.0; do "$py" -B "$root/packaging/check_ui_text.py" --window --tk-scaling "$scale"; done
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
codesign --verify --strict "$vst"; codesign --verify --strict "$au"
pkg="$work/out/QQ-Daddy-1.4.43-macOS-$arch-personal.pkg"
echo "Available space and size of this build before pkgbuild:"
df -h "$work"
du -sh "$work/payload" "$work/test-home" "$work/temporary"
python3 "$root/packaging/macos/personal-components.py" "$work" "$pkg" "$private_cache"
shasum -a 256 "$pkg"
