"""Private CLI test kit. Reuse the installed Python runtime only, never modify the app."""
from pathlib import Path
import hashlib,os,platform,py_compile,shutil,sys,zipfile

LAUNCH=r'''#!/bin/bash
set -euo pipefail
here="$(cd -P -- "$(dirname -- "$0")" && pwd)"
app="${QQ_DADDY_QA_APP:-}"
if [[ -z "$app" ]]; then
  for d in "$HOME/Applications/QQ Daddy.app" "/Applications/QQ Daddy.app"; do
    if [[ -d "$d" ]]; then
      if [[ -n "$app" ]]; then echo "Set QQ_DADDY_QA_APP to the intended QQ Daddy.app." >&2; exit 2; fi
      app="$d"
    fi
  done
fi
if [[ "$app" != /* || "$app" != */QQ\ Daddy.app ]]; then echo "QQ Daddy 1.5.10 required. Set QQ_DADDY_QA_APP." >&2; exit 2; fi
info="$app/Contents/Info.plist"
res="$app/Contents/Resources"
id="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$info")"
v="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$info")"
[[ "$id" == 'com.qingaudio.qqdaddy' && "$v" == 1.5.10 ]] || { echo "Requires the matching QQ Daddy 1.5.10 runtime." >&2; exit 2; }
if [[ -f "$res/edition-lite" ]]; then edition=lite; py="$res/Runtime/bin/python3"; else edition=full; py="$res/Stem Engine/bin/python3"; fi
[[ "$edition" == "@ED@" && -x "$py" ]] || { echo "Missing or wrong edition of the QQ Daddy runtime." >&2; exit 2; }
case "${1:-}" in
  --daw-mcp|--cubase-mcp|--nuendo-mcp|--project-api) ;;
  *) echo "QQ Daddy 1.5.19 | @ED@ | macOS CLI test kit | use --daw-mcp or --project-api" >&2; exit 2 ;;
esac
exec "$py" -I -B -X utf8 "$here/personal-entry.pyc" "$here/QQ Daddy CLI" "$@"
'''

def make(w,app,edition):
    assert sys.platform=='darwin' and edition in ('full','lite') and sys.version_info[:2]==(3,11)
    arch=platform.machine()
    loc=w/('cli-'+edition)/arch
    loc.mkdir(parents=True)
    prod=loc/'product'
    def compile_one(src,dest):
        dest.parent.mkdir(exist_ok=True,parents=True)
        py_compile.compile(str(src),cfile=str(dest)+'c',dfile='QQ Daddy/'+dest.relative_to(loc).as_posix(),
            doraise=True,invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
    for src in app.rglob('*'):
        rel=src.relative_to(app)
        if not src.is_file() or src.is_symlink() or 'Models' in rel.parts or '__pycache__' in rel.parts:continue
        if rel.parts[0]=='prism' and rel.parts[1] in ('bridge','host','live_probe'):continue
        if edition=='lite' and rel.parts[0] in ('qq_stem_worker.py','msst_inference.py','qq_bandit'):continue
        if rel.parts[0]=='controllers' and src.name.startswith('test_'):continue
        if rel.parts[0]=='instrument_host' and src.name not in ('QQDaddyInstrument','QQDaddyDisplay','QQDaddyCubaseAX','QQ_Daddy_Remote.js','Steinberg-MIT.txt'):continue
        if src.suffix=='.py':compile_one(src,prod/rel)
        elif src.suffix not in ('.sh','.cmake','.cpp','.mm','.h','.inc','.ps1','.vbs','.pyc'):
            (prod/rel).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(src,prod/rel)
            if rel.parts[0]=='instrument_host' and not src.suffix:(prod/rel).chmod(0o755)
    compile_one(Path('packaging/macos/personal-entry.py'),loc/'personal-entry.py')
    (loc/('edition-lite' if edition=='lite' else 'external-stems.list')).touch()
    cli=loc/'QQ Daddy CLI'
    cli.write_text(LAUNCH.replace('@ED@',edition))
    cli.chmod(0o755)
    staged=w/('cli-'+edition+'.zip')
    with zipfile.ZipFile(staged,'x',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(loc.rglob('*')):
            if p.is_file():z.write(p,p.relative_to(loc.parent).as_posix())
    print('Built Mac QA CLI',arch,edition,staged.stat().st_size,hashlib.sha256(staged.read_bytes()).hexdigest(),flush=True)
    return cli

