"""Split a tested, signed macOS payload. Never change the runtime's install paths.
Install required component PKGs first and the application last. The body reuses matching
files from a legacy bundle by content. Xcode / Installer tests run on the Mac builder.
"""
from pathlib import Path
from collections import defaultdict
import hashlib, json, os, plistlib, subprocess, sys

RES=Path('Applications/QQ Daddy.app/Contents/Resources')
RESOURCE_VERSION='1.0.0'
PREFIX='com.qingaudio.qqdaddy.split'
# Python, Tk, numpy and ONNX are used by transcription and the GUI as well.
# Keep shared dependencies with the launcher. Separate the stem-only wheels.
WHEELS={'torch','torchaudio','audio_separator','llvmlite','numba','scipy','sklearn','scikit_learn',
        'librosa','diffq','einops','ml_collections','julius','rotary_embedding_torch',
        'beartype','resampy','sympy','networkx','audioread','pooch','joblib','soxr.libs',
        'functorch','torchgen','mpmath','lazy_loader','threadpoolctl','pydub'}
def key(rel):
    s=rel.as_posix()
    p=rel.parts
    if rel.name.startswith('._'):return None
    if len(p)<2:return None
    if p[0]=='Models':
        if p[1] in ('DrumSep5','DrumSep6'):return p[1].lower()
        if p[1]=='Song':
            if rel.name.startswith(('5c90dfd2-','htdemucs_6s.')):return 'htdemucs'
            if rel.name.startswith('BS-Rofo-SW-'):return 'sw6'
            if rel.name.startswith('mel_band_roformer_karaoke_'):return 'karaoke'
            raise ValueError('Unclassified model '+s)
        if p[1]=='MSST':return 'worker'
    if p[0]!='Stem Engine':return None
    if p[1]=='qq_bandit' or (len(p)==2 and rel.stem in ('qq_stem_worker','worker_main','stem_catalog','stem_output','msst_assets','msst_inference')):return 'worker'
    if 'site-packages' not in p or '__pycache__' in p:return None
    i=p.index('site-packages')+1
    if i<len(p) and p[i].split('-')[0].split('.')[0] in WHEELS and not p[i].endswith('.dist-info'):
        return 'runtime'
    return None

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(2**20),b''):h.update(block)
    return h.hexdigest()

def collect(res):
    groups=defaultdict(list)
    for f in sorted(res.rglob('*')):
        if f.is_symlink() or not f.is_file():continue
        rel=f.relative_to(res)
        part=key(rel)
        if part:
            if '\n' in str(rel) or '\\' in str(rel):raise ValueError(str(rel))
            groups[part].append((rel.as_posix(),f.stat().st_size,digest(f)))
    return groups

def run(*args):
    subprocess.run([str(a) for a in args],check=True)

def script(p,t):
    p.write_text('#!/bin/bash\nset -eu\nexport PATH=/usr/bin:/bin:/usr/sbin:/sbin\n'+t,encoding='utf8')
    p.chmod(0o755)

def write_checks(scripts,parts):
    scripts.mkdir(exist_ok=True)
    for part in parts:
        (scripts/(part['id']+'.sha256')).write_text(''.join(h+'  '+path+'\n' for path,n,h in part['files']),encoding='utf8')
    script(scripts/'preinstall','''base="$(cd "$(dirname "$0")" && pwd)"
res="${3%/}/Applications/QQ Daddy.app/Contents/Resources"
failed=0
for list in "$base"/*.sha256; do
  if ! (cd "$res" && /usr/bin/shasum -a 256 -c "$list" >/dev/null 2>&1); then
    echo "请先安装匹配的分轨组件 / Install the matching stem component: $(basename "$list" .sha256)" >&2
    failed=1
  fi
done
exit "$failed"
''')
    script(scripts/'postinstall','''/usr/bin/codesign --verify --deep --strict "${3%/}/Applications/QQ Daddy.app"
''')

def build(work,pkg,arch):
    if arch not in ('arm64','x86_64'):raise ValueError(arch)
    work=work.resolve()
    if work.name!='install' or work.parent.parent!=Path(os.environ['RUNNER_TEMP']).resolve():
        raise ValueError('Use the isolated Mac build directory')
    staging=work/'payload'
    res=staging/RES
    info=plistlib.loads((res.parent/'Info.plist').read_bytes())
    version=info['CFBundleShortVersionString']
    if not pkg.name.startswith('QQ-Daddy-'+version+'-macOS-'+arch+'-'):raise ValueError(pkg)
    groups=collect(res)
    if set(groups)!={'runtime','worker','drumsep5','drumsep6','karaoke','sw6','htdemucs'}:
        raise ValueError('Unexpected components '+str(list(groups)))
    # Native pkgbuild reads the resources from a temporary tree. The app is restored
    # afterwards and checked again. No user installation is touched by this builder.
    parts=[]
    chunks=work/'split-trees'
    chunks.mkdir()
    moved=[]
    try:
        for part,records in sorted(groups.items()):
            tree=chunks/part
            revision=hashlib.sha256(json.dumps(records,separators=(',',':')).encode()).hexdigest()
            name='QQ-Daddy-Stems-'+RESOURCE_VERSION+'-'+arch+'-'+part+'-'+revision[:16]+'.pkg'
            out=pkg.with_name(name)
            for rel,n,h in records:
                dst=tree/rel
                dst.parent.mkdir(exist_ok=True,parents=True)
                (res/rel).rename(dst)
                moved.append((dst,res/rel))
            run('/usr/bin/pkgbuild','--root',tree,'--install-location','/'+RES.as_posix(),'--identifier',
                PREFIX+'.'+arch+'.'+part,'--version',RESOURCE_VERSION,'--ownership','recommended',out)
            receipt=subprocess.check_output(['/usr/sbin/pkgutil','--payload-files',out],text=True)
            entries={p.removeprefix('./') for p in receipt.splitlines()}
            if not all(r[0] in entries for r in records):raise ValueError('Missing files in '+name)
            parts.append(dict(id=part,revision=revision,file=name,bytes=out.stat().st_size,sha256=digest(out),files=records))
        scripts=work/'split-scripts'
        write_checks(scripts,parts)
        spec=work/'split-bundles.plist'
        run('/usr/bin/pkgbuild','--analyze','--root',staging,spec)
        settings=plistlib.loads(spec.read_bytes())
        def configure(items):
            for item in items:
                item['BundleIsRelocatable']=False
                item['BundleOverwriteAction']='update'
                configure(item.get('ChildBundles',[]))
        configure(settings)
        spec.write_bytes(plistlib.dumps(settings))
        run('/usr/bin/pkgbuild','--root',staging,'--component-plist',spec,'--scripts',scripts,
            '--install-location','/','--identifier',PREFIX+'.app','--version',version,'--ownership','recommended',pkg)
        receipt=subprocess.check_output(['/usr/sbin/pkgutil','--payload-files',pkg],text=True)
        if not all(name in receipt for name in ['QQ Daddy CLI','QQ Daddy.vst3','QQ Daddy.component','concert-notes.onnx','用户使用说明书.html']):
            raise ValueError('Incomplete app payload')
        paths={p.removeprefix('./') for p in receipt.splitlines()}
        if any((RES/r[0]).as_posix() in paths for records in groups.values() for r in records):raise ValueError('Stem in app')
        index=dict(schema=1,platform='macos-'+arch,edition='full',appVersion=version,resourceVersion=RESOURCE_VERSION,
                   body=dict(file=pkg.name,sha256=digest(pkg),bytes=pkg.stat().st_size),components=parts)
        pkg.with_suffix('.stems.json').write_text(json.dumps(index,ensure_ascii=False),encoding='utf8')
    finally:
        for source,target in moved:source.rename(target)
    run('/usr/bin/codesign','--verify','--deep','--strict',res.parent.parent)
    run('/bin/bash',work/'split-scripts/preinstall',pkg,'/',staging)
    print('App and seven independently reusable stem components verified',arch,version)

if __name__=='__main__':build(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
