"""Build the sealed Universal 2 installer shells on macOS and test in an isolated home.
Windows rehydrates the ZIPs using identical data, never touching a signed file."""
from pathlib import Path
from universal_cache import cache,inputs,path,here,checkdir,sha,transfer
import hashlib,json,os,platform,plistlib,shutil,stat,subprocess,sys,tempfile,zipfile

def run(*args,**kwargs):
    return subprocess.run([str(arg) for arg in args],check=True,**kwargs)
cpus=('arm64','x86_64')
roles={'full':'Install QQ Daddy','resources':'Install QQ Daddy Resources','complete':'Install QQ Daddy Complete','lite':'Install QQ Daddy Lite','external':'Install QQ Daddy Resources'}
output=Path(os.environ['RUNNER_TEMP'])/('mac-universal-'+os.environ['GITHUB_RUN_ID']+'.zip')
names=['drumsep5','drumsep6','htdemucs','karaoke','sw6']
def package(work):
    source=here/'UniversalInstaller.swift'
    native=platform.machine()
    assert native in cpus
    print('Compiling Universal 2 on',native,flush=True)
    for cpu in cpus:
        run('xcrun','swiftc','-swift-version','5','-target',cpu+'-apple-macosx14.0','-O',source,'-o',work/cpu)
    main=work/'Setup'
    run('lipo','-create',*[work/a for a in cpus],'-output',main)
    assert set(subprocess.check_output(['lipo','-archs',main],text=True).split())==set(cpus)
    run('xcrun','swiftc','-swift-version','5','-D','INSTALL_TEST',source,'-o',work/'test')
    for cpu in cpus:
        tree=work/('source-'+cpu)
        run('/usr/sbin/pkgutil','--expand',path('full-'+cpu),tree)
        scripts=tree/'Scripts'
        rows=[]
        for key in names+['runtime','worker']:
            lines=(scripts/(key+'.sha256')).read_text().splitlines()
            assert lines and all(x[64:66]=='  ' and '..' not in Path(x[66:]).parts and not x[66:].startswith('/') for x in lines)
            rows.extend(lines)
        (work/(cpu+'.list')).write_text('\n'.join(rows)+'\n')
    icons=work/'QQDaddy.iconset'
    icons.mkdir()
    for n in [16,32,128,256,512]:
        for mult,suffix in [(1,''),(2,'@2x')]:
            run('sips','-z',n*mult,n*mult,here.parents[1]/'App/assets/qq-ai-daddy.png','--out',icons/f'icon_{n}x{n}{suffix}.png',stdout=subprocess.DEVNULL)
    run('iconutil','-c','icns',icons,'-o',work/'Setup.icns')
    shells={}
    records={}
    for mode,title in roles.items():
        role='resources' if mode=='external' else mode
        folder=work/mode/(title+'.app')
        shells[mode]=folder
        res=folder/'Contents/Resources'
        mac=folder/'Contents/MacOS'
        mac.mkdir(parents=True)
        res.mkdir()
        shutil.copyfile(work/'Setup.icns',res/'Setup.icns')
        app=mac/'Setup'
        shutil.copyfile(main,app)
        app.chmod(0o755)
        ver='1.0.0' if role=='resources' else '1.4.64'
        info=dict(CFBundleIdentifier='com.qingaudio.qqdaddy.setup.'+mode,CFBundleName=title,
            CFBundleDisplayName=title,CFBundleExecutable='Setup',CFBundleIconFile='Setup',
            CFBundlePackageType='APPL',CFBundleShortVersionString=ver,CFBundleVersion=ver,QQInstallerRole=role,
            LSMinimumSystemVersion='14.0',NSHighResolutionCapable=True,CFBundleDevelopmentRegion='en',CFBundleLocalizations=['zh_CN','en'])
        (folder/'Contents/Info.plist').write_bytes(plistlib.dumps(info))
        keys=[k for k in inputs if k.startswith('lite-')==(role=='lite')]
        (res/'payload.json').write_text(json.dumps({k:{a:inputs[k][a] for a in ('bytes','sha256')} for k in keys},sort_keys=True))
        if role!='lite':
            for cpu in cpus:shutil.copyfile(work/(cpu+'.list'),res/(cpu+'.list'))
        if mode in ('full','complete'):
            for cpu in cpus:
                # Preserve 1.4.63 models when a native diffq rebuild changes a sealed byte.
                expanded=work/('runtime-payload-'+cpu)
                if not expanded.exists():
                    run('/usr/sbin/pkgutil','--expand-full',path('runtime-'+cpu),expanded)
                for line in (work/(cpu+'.list')).read_text().splitlines():
                    rel=line[66:]
                    if '/diffq/bitpack.' not in rel or not rel.endswith('-darwin.so'):
                        continue
                    patch=expanded/'Payload'/rel
                    assert not patch.is_symlink() and patch.stat().st_size<8*1024**2 and sha(patch)==line[:64]
                    dest=res/'RuntimeUpdate'/cpu/(line[:64]+'.bin')
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(patch,dest)
                    print('Sealed native runtime update',cpu,rel,patch.stat().st_size,flush=True)
        embed=[k for k in keys if mode in ('complete','lite') or (mode=='full' and k.startswith('full-')) or (mode=='resources' and not k.startswith('full-'))]
        records[mode]={'app':folder.name,'data':embed}
        for k in embed:
            (res/'Data').mkdir(exist_ok=True)
            os.link(path(k),res/'Data'/(k+'.qqdata'))
        run('/usr/bin/codesign','-f','-s','-',folder)
        run('/usr/bin/codesign','--verify','--strict','--deep',folder)
        run('lipo','-archs',app)
    with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('shells.json',json.dumps(records))
        for mode,folder in shells.items():
            for f in folder.rglob('*'):
                if f.is_file() and f.suffix!='.qqdata':
                    z.write(f,mode+'/'+f.relative_to(folder.parent).as_posix())
    print('Sealed wrappers verified',output.stat().st_size,flush=True)
    return shells

def test(work,shells):
    home=work/'home'
    home.mkdir()
    system=work/'system'
    system.mkdir()
    env=dict(os.environ,HOME=str(home),TMPDIR=str(work),NUMBA_CACHE_DIR=str(home/'numba'),PYTHONDONTWRITEBYTECODE='1')
    env.pop('GITHUB_TOKEN',None)
    def install(mode,target,expected=None):
        print('TEST',mode,target,flush=True)
        job=subprocess.run([work/'test',work,shells[mode],target],env=env,stdout=subprocess.PIPE,text=True)
        print(job.stdout,flush=True)
        job.check_returncode()
        if expected:assert expected in job.stdout
    def audit(target,lite=False):
        dest=work/target/'QQ Daddy.app'
        assert (dest/'Contents/Resources/edition-lite').exists()==lite
        for bundle in [dest,home/'Library/Audio/Plug-Ins/VST3/QQ Daddy.vst3',home/'Library/Audio/Plug-Ins/Components/QQ Daddy.component']:
            run('codesign','--verify','--strict','--deep',bundle)
        result=work/(target+'.json')
        run(dest/'Contents/MacOS/QQ Daddy CLI','--check-runtime','--result-file',result,env=env,timeout=200)
        assert result.stat().st_size and ('QQ Daddy Lite' in result.read_text())==lite
        print('Runtime verified',target,flush=True)
    install('lite','精简 Lite')
    audit('精简 Lite',True)
    install('resources','音乐制作 测试')
    install('full','previous')
    audit('音乐制作 测试')
    # Exercise an older native extension with an otherwise intact resource set.
    # Alter only a disposable application in the isolated fixture. Reuse must restore
    # the expected extension and retain every other signed file without a data ZIP.
    cpu=platform.machine()
    replacements=[]
    for line in (work/(cpu+'.list')).read_text().splitlines():
        rel=line[66:]
        if '/diffq/bitpack.' in rel and rel.endswith('-darwin.so'):
            old=work/'音乐制作 测试/QQ Daddy.app/Contents/Resources'/rel
            assert sha(old)==line[:64] and not old.is_symlink()
            old.write_bytes(b'simulated previous extension')
            replacements.append((rel,line[:64]))
    install('full','改选目录')
    audit('改选目录')
    for rel,digest in replacements:
        assert sha(work/'改选目录/QQ Daddy.app/Contents/Resources'/rel)==digest
    print('Body-only runtime replacements verified',cpu,len(replacements),flush=True)
    state=home/'Library/Application Support/Qing Audio/QQ Daddy/full-install.json'
    state.rename(state.with_suffix('.first'))
    install('full','先装本体')
    assert json.loads(state.read_text())['pending']
    install('resources','previous')
    audit('先装本体')
    install('complete','一键安装')
    audit('一键安装')
    # Simulate a damaged external input in an isolated installer copy.
    external=shells['external'].parent/'StemResources'
    external.mkdir()
    for k in names+['runtime-'+platform.machine(),'worker-'+platform.machine()]:
        target=external/(k+'.qqdata')
        if k=='drumsep5':target.write_bytes(b'corrupted')
        else:os.link(path(k),target)
    before=state.read_bytes()
    bad=subprocess.run([work/'test',work,shells['external'],'bad-input'],env=env)
    assert bad.returncode==1 and state.read_bytes()==before and not (work/'bad-input/QQ Daddy.app').exists()
    assert not list((work/'bad-input').glob('.QQ-Daddy-*'))
    print('Rejected damaged resource package',flush=True)
    print('Verified application, plug-ins, resource reuse, path persistence, universal full and Lite',flush=True)

def main():
    if sys.argv[1:]==['transfer']:
        lib,assets=transfer()
        data=output.read_bytes()
        assert len(data)<16*1024*1024
        lib['upload'](output.name,data,hashlib.sha256(data).hexdigest(),assets)
        print(output.name,hashlib.sha256(data).hexdigest())
        return
    checkdir()
    assert shutil.disk_usage(cache).free > (10<<30)
    with tempfile.TemporaryDirectory(prefix='qq-install-test-',dir=cache) as tmp:
        work=Path(tmp)
        shells=package(work)
        test(work,shells)
if __name__=='__main__':main()
