"""Body-only build. Prepare only the pinned SDK separately. Use a verified baseline, never a user's installation."""
import hashlib, json, runpy, os, platform, shutil, subprocess as sp, sys, tempfile, plistlib, zipfile
from pathlib import Path
from universal_cache import cache,checkdir,here,sha,inputs,path
from runner_mode import check,compatibility_cmd,hardware
from universal_zip import MODELS,CPUS,PAYLOADS,filenames,roles,validate_inputs,verify,payload_keys
from check_minimum import TARGET
from split_components import RES, PREFIX
ROOT=here.parents[1]
LOCK=json.loads((here/'body-lock.json').read_bytes())
BASE=json.loads((here/'universal-test.json').read_bytes()) if (here/'universal-test.json').is_file() else {}
VER='1.5.54'
APP=Path('Applications/QQ Daddy.app')
def validate_sources(root,lock):
    found=set(lock)
    for d in ('App/qq_bandit','App/Models/MSST','App/instrument_host'):
        found.update(p.relative_to(root).as_posix() for p in (root/d).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.name!='.DS_Store')
    changed=sorted(k for k in found if not (root/k).is_file() or (root/k).is_symlink() or sha(root/k)!=lock.get(k))
    if changed:
        raise ValueError('Locked worker, model, SDK or runtime changed. Review resource build: '+repr(changed))
def require(p,r):
    if p.is_symlink() or not p.is_file() or p.stat().st_size!=r['bytes'] or sha(p)!=r['sha256']:
        raise ValueError('Baseline unavailable or changed. No automatic download: '+str(p))
# Independent cache for the signed instrument tools. The stem runtime remains frozen.
SDK_SHA='6cdb58554680735a388ac3b5c1e29f2dc368e21b0d1fb9277312ff03c7b23ca2'
SDK_META=dict(bytes=14212742,sha256=SDK_SHA)
HELPERS=('QQDaddyInstrument','QQDaddyDisplay','QQDaddyCubaseAX')

def sdk_path():
    checkdir()
    folder=cache/'parity-tests'
    folder.mkdir(exist_ok=True,mode=0o700)
    if folder.is_symlink() or folder.stat().st_uid!=os.getuid() or folder.stat().st_mode&0o022:
        raise ValueError('Unsafe SDK cache')
    return folder/(SDK_SHA+'.zip')

def prepare_sdk():
    """CI dependency step. Do not pass a repository token to the compiler."""
    lib_path=here/'return-package.py'
    dst=sdk_path()
    if not dst.exists():
        lib=runpy.run_path(str(lib_path))
        lib['select_transfer_draft']()
        item=lib['known_assets']()['Steinberg-vst3sdk-3cdf9ca5d1f5b1b21e0a86832aa4abe55607bd96.zip']
        lib['verified'](item,SDK_SHA,SDK_META['bytes'])
        data=lib['api'].download_asset(item['url'],item['size'],os.environ['GITHUB_TOKEN'])
        with tempfile.TemporaryDirectory(dir=dst.parent) as d:
            part=Path(d)/'sdk.zip'
            part.write_bytes(data)
            require(part,SDK_META)
            try:os.link(part,dst)
            except FileExistsError:pass
    require(dst,SDK_META)
    print('Pinned VST3 SDK ready. Stem bytes 0.',flush=True)

def helper_key(arch):
    src={k:v for k,v in LOCK.items() if k.startswith('App/instrument_host/') or k.endswith('build-instrument-host.sh')}
    src.update(sdk=SDK_SHA,arch=arch)
    return hashlib.sha256(json.dumps(src,sort_keys=True).encode()).hexdigest()

def check_stream(binary):
    """Prove QDS2 parsing without loading a plug-in."""
    import struct
    data=struct.pack('<4s6I2d5I',b'QDS2',48000,4800,1,0,0,0,120.,0.,1,100,11,80,0)
    with tempfile.TemporaryDirectory() as scratch:
        result=sp.run([str(binary),'--render',str(Path(scratch)/'missing.vst3'),'0'*32],input=data,
                      env=dict(os.environ,QQ_DADDY_RENDER_TRACE='1'),capture_output=True,timeout=20)
    if result.returncode!=1 or b'QD render: module' not in result.stderr or b'Unknown render protocol' in result.stderr:
        raise ValueError('Missing QDS2 streaming support in instrument worker')

def verify_helpers(folder,arch):
    if folder.is_symlink() or not folder.is_dir() or folder.stat().st_uid!=os.getuid() or folder.stat().st_mode&0o022:
        raise ValueError('Unsafe native helper cache')
    receipt=folder/'files.json'
    if receipt.is_symlink():raise ValueError('Unsafe helper receipt')
    info=json.loads(receipt.read_bytes())
    if info['key']!=helper_key(arch):raise ValueError('Native source mismatch')
    for name in HELPERS:
        exe=folder/name
        require(exe,info['files'][name])
        if sp.check_output(['lipo','-archs',exe],text=True).strip()!=arch:raise ValueError(name)
        run('/usr/bin/codesign','--verify','--strict',exe)
    check_stream(folder/'QQDaddyInstrument')

def body_helpers(arch,install,env):
    target=cache/('instrument-'+helper_key(arch))
    if not target.exists():
        archive=sdk_path()
        require(archive,SDK_META)
        deps=install.parent/'native-transfer'
        deps.mkdir()
        shutil.copyfile(archive,deps/'instrument-sdk.zip')
        with tempfile.TemporaryDirectory(dir=cache,prefix='host-build-') as d:
            stage=Path(d)/'signed'
            stage.mkdir(mode=0o700)
            shutil.copyfile(ROOT/'App/instrument_host/Steinberg-MIT.txt',stage/'Steinberg-MIT.txt')
            run('/bin/bash',here/'build-instrument-host.sh',arch,install,stage,
                env=dict(env,QQ_DADDY_PIP_CACHE=str(cache/('cmake-'+arch))))
            files={n:dict(bytes=(stage/n).stat().st_size,sha256=sha(stage/n)) for n in HELPERS}
            (stage/'files.json').write_text(json.dumps(dict(key=helper_key(arch),files=files)))
            verify_helpers(stage,arch)
            try:stage.rename(target)
            except OSError:
                if not target.exists():raise
    verify_helpers(target,arch)
    print('BODY_HELPERS QDS2 ready',arch,helper_key(arch),flush=True)
    return target

def preflight():
    checkdir()
    validate_sources(ROOT,LOCK)
    for k,v in inputs.items():require(path(k),v)
    require(cache/BASE['skeleton']['filename'],BASE['skeleton'])
    if shutil.disk_usage(cache).free < 28*(1<<30): raise ValueError('Not enough space for isolated QA')
    print('BODY_ONLY verified baseline, both architectures. Network stem bytes 0.',flush=True)
def run(*args,**kw):return sp.run([str(s) for s in args],check=True,**kw)
def stage(prev,install,tag,cpu=None):
    # Extract only an old signed program package. No model or worker file is staged.
    prefix=install/'payload'/RES
    source=install/'baseline'
    run('/usr/sbin/pkgutil','--expand-full',prev,source)
    old=source/'Payload'/RES
    run('/usr/bin/codesign','--verify','--strict','--deep',old.parent.parent)
    if (old/'edition-lite').exists()!=(tag=='lite'):raise ValueError('Wrong edition')
    prefix.mkdir(parents=True,exist_ok=True)
    run('ditto',old/('Runtime' if tag=='lite' else 'Stem Engine'),prefix/'Stem Engine')
    run('ditto',old/'Examples',install/'inputs/Examples')
    for name in ['QQDaddyInstrument','QQDaddyDisplay','QQDaddyCubaseAX']:
        host=old/'product/instrument_host'/name
        run('codesign','--verify','--strict',host)
        if sp.check_output(['lipo','-archs',host],text=True).strip()!=(cpu or platform.machine()):raise ValueError(name)
    if tag=='full':
        files=source/'Scripts'
        marker=old/'external-stems.list'
        groups={p.name for p in files.glob('*.sha256')}
        if groups!={k+'.sha256' for k in (*MODELS,'worker','runtime')}:raise ValueError('Unexpected resource indexes')
        rows=[row for p in files.glob('*.sha256') for row in p.read_text().splitlines()]
        if not rows or sorted(rows)!=sorted(marker.read_text().splitlines()):raise ValueError('Stale resource list')
        for row in rows:
            rel=row[66:]
            if not rel.startswith(('Models/','Stem Engine/')) or '..' in Path(rel).parts:raise ValueError('Invalid path in inventory')
            if not rel.startswith('Models/MSST/') and (prefix/rel).exists():raise ValueError('External resource in body: '+rel)
        shutil.copyfile(marker,prefix/marker.name)
def seal(install,pkg,arch):
    staging=install/'payload'
    marker=staging/RES/'external-stems.list'
    if not marker.is_file() or not marker.stat().st_size:raise ValueError('No external resources index')
    if (staging/RES/'Models/Song').exists():raise ValueError('Stem model included')
    scripts=install/'baseline/Scripts'
    spec=install/'split-bundles.plist'
    run('/usr/bin/pkgbuild','--analyze','--root',staging,spec)
    settings=plistlib.loads(spec.read_bytes())
    def configure(items):
        for item in items:
            item['BundleIsRelocatable']=False
            item['BundleOverwriteAction']='update'
            configure(item.get('ChildBundles',[]))
    configure(settings)
    spec.write_bytes(plistlib.dumps(settings))
    run('/usr/bin/pkgbuild','--root',staging,'--component-plist',spec,'--scripts',scripts,'--install-location','/','--identifier',PREFIX+'.app','--version',VER,'--ownership','recommended',pkg)
    receipt=sp.check_output(['/usr/sbin/pkgutil','--payload-files',pkg],text=True)
    if not all(n in receipt for n in ('QQ Daddy CLI','QQ Daddy.vst3','QQ Daddy.component','concert-notes.onnx','用户使用说明书.html','external-stems.list')):
        raise ValueError('Incomplete application')
    # pkgutil lists directories and the base runtime retains empty wheel directories.
    # Check actual leaves against every locked external member and against the classifier.
    from split_components import key as classify
    paths={n.removeprefix('./') for n in receipt.splitlines()}
    external={line[66:] for line in marker.read_text().splitlines() if not line[66:].startswith('Models/MSST/')}
    overlap={r for r in external if (RES/r).as_posix() in paths}
    if overlap:raise ValueError('External resources were embedded: '+repr(sorted(overlap)[:3]))
    for f in (staging/RES).rglob('*'):
        rel=f.relative_to(staging/RES)
        if f.is_symlink() or not f.is_file() or rel.as_posix().startswith('Models/MSST/'):continue
        if classify(rel) or rel.as_posix().startswith(('Models/Song/','Models/DrumSep')):
            raise ValueError('Unexpected bundled stem file: '+rel.as_posix())
    print('BODY_ONLY package inventory excludes',len(external),'external files',flush=True)
def build_one(native,dest,edition):
    check()
    checkdir()
    validate_sources(ROOT,LOCK)
    arch=platform.machine()
    key=edition+'-'+arch
    require(path(key),inputs[key])
    pkg=dest/(key+'.pkg')
    receipt=dest/(key+'.json')
    if receipt.is_file():
        require(pkg,json.loads(receipt.read_bytes()))
        print('BODY_ONLY verified and reused',key,flush=True)
        return
    with tempfile.TemporaryDirectory(prefix='body-',dir=dest) as d:
        tmp=Path(d)
        install=tmp/'install'
        install.mkdir()
        stage(path(key),install,edition)
        home=tmp/'home'
        home.mkdir()
        env=dict(os.environ,QQ_BODY_ONLY='1',QQ_EDITION=edition,HOME=str(home),TMPDIR=str(tmp),RUNNER_TEMP=str(dest))
        env.pop('GITHUB_TOKEN',None)
        env['QQ_BODY_HELPERS']=str(body_helpers(arch,install,env))
        run('/bin/bash',here/'personal-package.sh',arch,install,native,install/'inputs',env=env)
        part,=(install/'out').glob('*.pkg')
        meta=dict(name=part.name,bytes=part.stat().st_size,sha256=sha(part))
        part.rename(pkg)
        receipt.write_text(json.dumps(meta))
        print('BODY_ONLY built',key,meta,flush=True)
def old_shell(dest):
    # Restore the already-signed Resources wrapper locally for regression only.
    archive=cache/BASE['skeleton']['filename']
    require(archive,BASE['skeleton'])
    name=roles['resources']+'.app'
    dest.mkdir()
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            if not item.filename.startswith('resources/'+name+'/'):continue
            rel=Path(item.filename).relative_to('resources')
            if '..' in rel.parts or item.filename.endswith('.qqdata'):raise ValueError(item.filename)
            f=dest/rel
            f.parent.mkdir(exist_ok=True,parents=True)
            f.write_bytes(z.read(item))
            f.chmod((item.external_attr>>16)&0o777)
    bundle=dest/name
    data=bundle/'Contents/Resources/Data'
    data.mkdir(exist_ok=True)
    for key in PAYLOADS['resources']:
        require(path(key),inputs[key])
        os.link(path(key),data/(key+'.qqdata'))
    run('codesign','--verify','--strict','--deep','--all-architectures',bundle)
    return bundle
def mount(dest):
    # Process-local override for just the four new program components.
    for key in PAYLOADS['full']+PAYLOADS['lite']:
        record=json.loads((dest/(key+'.json')).read_bytes())
        pkg=dest/(key+'.pkg')
        require(pkg,record)
        inputs[key]=record
        if not path(key).exists():os.link(pkg,path(key))
        require(path(key),record)
    validate_inputs(inputs)
def build_shells(dest):
    import universal_build as ub
    mount(dest)
    check()
    with tempfile.TemporaryDirectory(prefix='qq-install-test-',dir=dest) as tmp:
        work=Path(tmp)
        ub.output=work/'mac-shell.zip'
        shells=ub.package(work,reuse_resources=True)
        shells['resources']=old_shell(work/'resources')
        for role in ('full','lite'):
            bundle=shells[role]
            f=work/filenames[role]
            with zipfile.ZipFile(f,'x') as z:
                for p in sorted(bundle.rglob('*')):
                    if not p.is_file():continue
                    name=p.relative_to(bundle.parent).as_posix()
                    z.write(p,name,zipfile.ZIP_STORED if p.suffix=='.qqdata' else zipfile.ZIP_DEFLATED)
            verify(f,role,dict(app=bundle.name,data=payload_keys(role)))
            f.replace(dest/f.name)
            print('BODY_ONLY sealed',role,f.name,flush=True)
def accept(dest):
    import universal_build as ub
    mount(dest)
    check()
    with tempfile.TemporaryDirectory(prefix='qq-install-test-',dir=dest) as d:
        work=Path(d)
        shells={'resources':old_shell(work/'resources')}
        for role in ('full','lite'):
            f=dest/filenames[role]
            verify(f,role,dict(app=roles[role]+'.app',data=payload_keys(role)))
            run('ditto','-x','-k',f,work/role)
            app=work/role/(roles[role]+'.app')
            run('codesign','--verify','--strict','--deep','--all-architectures',app)
            report=sp.check_output(compatibility_cmd(app/'Contents/MacOS/Setup'),text=True).strip()
            if report!=f'QQ Daddy {VER} {role} {hardware()} {TARGET}':raise ValueError(report)
            shells[role]=app
        for cpu in CPUS:
            body=shells['full']/'Contents/Resources'/(cpu+'.list')
            if sorted(body.read_text().splitlines())!=sorted((shells['resources']/'Contents/Resources'/(cpu+'.list')).read_text().splitlines()):
                raise ValueError('Resource contract changed: '+cpu)
            shutil.copyfile(body,work/body.name)
        run('xcrun','swiftc','-swift-version','5','-target',platform.machine()+'-apple-macosx'+TARGET,'-D','INSTALL_TEST',here/'UniversalInstaller.swift','-o',work/'test')
        if sp.check_output([work/'test','--check-test-target'],text=True).strip()!=platform.machine():raise ValueError('Test target mismatch')
        ub.test(work,shells)
        print('BODY_TEST_PASS',platform.machine(),hardware(),flush=True)
def workspace():
    # Native inputs and packaged applications have distinct cache keys.
    git=lambda name:sp.check_output(['git','rev-parse',os.environ['QQ_TREE']+':'+name],cwd=ROOT,text=True).strip()
    key=lambda names:hashlib.sha256(' '.join(git(n) for n in names).encode()).hexdigest()
    native=cache/('native-'+key(['App/prism/bridge','App/assets','packaging/macos/native-build.sh','packaging/macos/native-inputs.json','packaging/macos/fetch-native-inputs.py'])+'.zip')
    dest=cache/('body-'+key(['App','Manuals','packaging/agent-kits','packaging/daw-controllers','packaging/macos/personal-package.sh','packaging/macos/personal-entry.py','packaging/macos/personal-launch.c','packaging/macos/body-lock.json','packaging/macos/body_update.py','packaging/edition_docs.py']))
    if native.is_symlink() or dest.is_symlink():raise ValueError('Unsafe build cache')
    dest.mkdir(mode=0o700,exist_ok=True)
    if dest.stat().st_uid!=os.getuid() or dest.stat().st_mode&0o022:raise ValueError('Bad directory ownership')
    ready=native.exists() and Path(str(native)+'.sha256').is_file()
    with open(os.environ['GITHUB_ENV'],'a') as f:
        print('QQ_NATIVE_READY='+str(ready).lower(),file=f)
        print('QQ_BODIES='+str(dest),file=f)
        print('QQ_NATIVE_ZIP='+str(native),file=f)
    print('Native components already present:',ready,flush=True)
def transfer_bodies(dest):
    import runpy
    mount(dest)
    lib=runpy.run_path(str(here/'return-package.py'))
    for mode in ('full','lite'):
        body=dest/filenames[mode]
        verify(body,mode,dict(app=roles[mode]+'.app',data=payload_keys(mode)))
        print('BODY_TRANSFER',body.name,body.stat().st_size,sha(body),flush=True)
        lib['main'](body)
    print('BODY_TRANSFER_PASS resource_bytes=0',flush=True)
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Assertions required')
    op=sys.argv[1]
    if op=='preflight':preflight()
    elif op=='sdk':prepare_sdk()
    elif op=='workspace':workspace()
    elif op=='transfer':transfer_bodies(Path(sys.argv[2]))
    elif op=='seal':seal(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
    elif op=='part':build_one(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
    elif op=='assemble':build_shells(Path(sys.argv[2]))
    elif op=='accept':accept(Path(sys.argv[2]))
    else:raise ValueError(op)

