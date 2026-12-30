"""Build the sealed Universal 2 installer shells on macOS and test in an isolated home.
Windows rehydrates the ZIPs using identical data, never touching a signed file."""
from pathlib import Path
from check_minimum import TARGET, verify_launcher
from universal_cache import cache,inputs,path,here,checkdir,sha,transfer
import hashlib,json,os,platform,plistlib,shutil,stat,subprocess,sys,tempfile,zipfile

def run(*args,**kwargs):
    return subprocess.run([str(arg) for arg in args],check=True,**kwargs)
cpus=('arm64','x86_64')
from universal_zip import roles, payload_keys, validate_inputs, validate_split, MODELS
output=Path(os.environ['RUNNER_TEMP'])/('mac-universal-'+os.environ['GITHUB_RUN_ID']+'.zip')
names=list(MODELS)
from runner_mode import hardware,compatibility_cmd
def package(work,reuse_resources=False):
    source=here/'UniversalInstaller.swift'
    native=platform.machine()
    assert native in cpus
    print('Compiling Universal 2 on',native,platform.mac_ver()[0],flush=True)
    for cpu in cpus:
        run('xcrun','swiftc','-swift-version','5','-target',cpu+'-apple-macosx'+TARGET,'-O',source,'-o',work/cpu)
    main=work/'Setup'
    run('lipo','-create',*[work/a for a in cpus],'-output',main)
    assert set(subprocess.check_output(['lipo','-archs',main],text=True).split())==set(cpus)
    verify_launcher(main.read_bytes())
    run('xcrun','swiftc','-swift-version','5','-target',native+'-apple-macosx'+TARGET,'-D','INSTALL_TEST',source,'-o',work/'test')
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
        if reuse_resources and mode=='resources':continue
        role=mode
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
        ver='1.5.54'
        info=dict(CFBundleIdentifier='com.qingaudio.qqdaddy.setup.'+mode,CFBundleName=title,
            CFBundleDisplayName=title,CFBundleExecutable='Setup',CFBundleIconFile='Setup',
            CFBundlePackageType='APPL',CFBundleShortVersionString=ver,CFBundleVersion=ver,QQInstallerRole=role,
            LSMinimumSystemVersion=TARGET,NSHighResolutionCapable=True,CFBundleDevelopmentRegion='en',CFBundleLocalizations=['zh_CN','en'])
        (folder/'Contents/Info.plist').write_bytes(plistlib.dumps(info))
        keys=[k for k in inputs if k.startswith('lite-')==(role=='lite')]
        (res/'payload.json').write_text(json.dumps({k:{a:inputs[k][a] for a in ('bytes','sha256')} for k in keys},sort_keys=True))
        if role!='lite':
            for cpu in cpus:shutil.copyfile(work/(cpu+'.list'),res/(cpu+'.list'))
            for cpu in cpus:
                # The body-only update also replaces the old macOS 14 SciPy
                # wheel without re-downloading the user's separation models.
                for part in ['runtime','worker']:
                    expanded=work/(part+'-payload-'+cpu)
                    if not expanded.exists():
                        run('/usr/sbin/pkgutil','--expand-full',path(part+'-'+cpu),expanded)
                    lines=(work/('source-'+cpu)/'Scripts'/(part+'.sha256')).read_text().splitlines()
                    for line in lines:
                        rel=line[66:]
                        if part=='runtime' and not (('/diffq/bitpack.' in rel and rel.endswith('-darwin.so'))
                            or (mode=='full' and any('/site-packages/'+name+'/' in rel
                                                    for name in ('scipy','scipy.libs')))):
                            continue
                        patch=expanded/'Payload'/rel
                        # Intel SciPy ships a 68,424,032-byte OpenBLAS dylib.
                        # The signed package digest and per-file inventory are authoritative.
                        if patch.is_symlink() or not patch.is_file() or sha(patch)!=line[:64]:
                            raise ValueError('Invalid runtime patch for '+cpu+': '+rel)
                        dest=res/'RuntimeUpdate'/cpu/(line[:64]+'.bin')
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        if not dest.exists():
                            shutil.copy2(patch,dest)
        embed=payload_keys(mode)
        records[mode]={'app':folder.name,'data':embed}
        for k in embed:
            (res/'Data').mkdir(exist_ok=True)
            os.link(path(k),res/'Data'/(k+'.qqdata'))
        run('/usr/bin/codesign','-f','-s','-',folder)
        run('/usr/bin/codesign','--verify','--strict','--deep',folder)
        run('lipo','-archs',app)
        report=subprocess.check_output(compatibility_cmd(app),text=True,timeout=45).strip()
        if report!=f'QQ Daddy {ver} {role} {hardware()} {TARGET}':
            raise RuntimeError('Wrong installer startup report: '+report)
        print('Started',report,flush=True)
    if reuse_resources:
        if set(records)!={'full','lite'}:raise RuntimeError('Expected two new body archives')
        return shells
    validate_split(records)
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
    def install(mode,target,expected=None,stem=None):
        print('TEST',mode,target,flush=True)
        job=subprocess.run([work/'test',work,shells[mode],target]+([stem] if stem else []),env=env,stdout=subprocess.PIPE,text=True)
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
    install('resources','音乐制作 测试',stem='分轨 资源')
    install('full','previous')
    audit('音乐制作 测试')
    ext=work/'分轨 资源/QQ Daddy Resources'
    assert (ext/'Models/DrumSep5/drumsep.onnx').exists()
    assert not (work/'音乐制作 测试/QQ Daddy.app/Contents/Resources/Models/DrumSep5/drumsep.onnx').exists()
    optional=ext/'Models/Song/user-check.txt'
    optional.write_text('keep')
    # Exercise an older native extension with an otherwise intact resource set.
    # Alter only a disposable application in the isolated fixture. Reuse must restore
    # the expected extension and retain every other signed file without a data ZIP.
    cpu=platform.machine()
    replacements=[]
    for line in (work/(cpu+'.list')).read_text().splitlines():
        rel=line[66:]
        if ('/diffq/bitpack.' in rel and rel.endswith('-darwin.so')) or (
                '/site-packages/scipy/' in rel and rel.endswith('.so') and not any('/scipy/' in a for a,_ in replacements)):
            old=ext/rel
            assert sha(old)==line[:64] and not old.is_symlink()
            old.write_bytes(b'simulated previous extension')
            replacements.append((rel,line[:64]))
    assert any('/scipy/' in a for a,_ in replacements)
    install('full','改选目录')
    audit('改选目录')
    for rel,digest in replacements:
        assert sha(ext/rel)==digest
    print('Body-only runtime replacements verified',cpu,len(replacements),flush=True)
    state=home/'Library/Application Support/Qing Audio/QQ Daddy/full-install.json'
    assert optional.read_text()=='keep'
    assert json.loads(state.read_text())['resourceFolder']==str(work/'分轨 资源')
    state.rename(state.with_suffix('.first'))
    install('full','先装本体')
    assert not (work/'先装本体/QQ Daddy.app/Contents/Resources/Models/DrumSep5/drumsep.onnx').exists()
    install('resources','previous',stem='第二资源目录')
    audit('先装本体')
    install('resources','previous',stem='第三资源目录')
    install('full','previous')
    audit('先装本体')
    assert json.loads(state.read_text())['resourceFolder']==str(work/'第三资源目录')
    if os.getenv("QQ_BODY_ONLY")=="1":
        import zipfile
        app=work/'先装本体/QQ Daddy.app/Contents'
        for tag,product in [('full',app),('lite',work/'精简 Lite/QQ Daddy.app/Contents')]:
            kit=product/'Resources/Manuals/请把这个喂给agent.zip'
            assert sha(kit)==sha(here.parent/'agent-kits'/tag/kit.name)
            demo=work/('bundle-'+tag)
            with zipfile.ZipFile(kit) as z:z.extractall(demo)
            cli=product/'MacOS/QQ Daddy CLI'
            from body_update import check_stream
            modules=product/'Resources/product'
            check_stream(modules/'instrument_host/QQDaddyInstrument')
            if tag=='full':
                run(product/'Resources/Stem Engine/bin/python3','-I','-B',
                    here.parent/'check_instrument_and_stems.py','--output',work,
                    env=dict(env,QQ_DADDY_QA_APP=str(modules)),timeout=180)
            print('QDS2_PROTOCOL_PASS',tag,platform.machine(),flush=True)
            result=json.loads(subprocess.check_output([sys.executable,'-B',demo/'cpr_restore_cc.py','--demo-merge',demo/'对照','--cli',cli],env=env,timeout=180))
            assert result['repeat_check']=='nothing_missing' and result['verified'] and result['total_cc']==5
            live=json.loads(subprocess.check_output([sys.executable,'-B',demo/'live_arrangement_check.py','--cli',cli,'--out',demo],env=env,timeout=420))
            assert live['version']=='1.5.54' and live['source_unchanged'] and live['warped_rpp'] and live['template_als']
            print('LIVE_ARRANGEMENT_PASS',tag,platform.machine(),flush=True)
            # The Xcode interpreter can be 3.9. Exercise the runtime installed for this edition.
            logic_py=product/'Resources'/('Stem Engine' if tag=='full' else 'Runtime')/'bin/python3'
            run(logic_py,'-I','-S','-B','-c',
                'import sys,platform; print("Logic QA",sys.version.split()[0],platform.machine()); '
                'assert sys.version_info >= (3,10) and platform.machine()==sys.argv[1]',
                platform.machine(),env=env,timeout=30)
            logic=json.loads(subprocess.check_output([logic_py,'-I','-S','-B',demo/'logic_recheck.py','--demo','--cli',cli],env=env,timeout=420))
            assert logic['version']==live['version'] and logic['source_unchanged'] and logic['cpr_file_check'] and logic['npr_file_check']
            assert logic['logic_diagnostics']['cc']['in_regions']==15622 and logic['logic_diagnostics']['cc']['muted']==252
            assert logic['logic_diagnostics']['no_region_count']==268
            assert logic['portable_logic_controls']['readback'] and logic['npr_cc11_roundtrip'] is True
            for ext in ('cpr','npr'):
                assert logic[ext+'_placement_check']==dict(pcm=100,parts=425,midi_part_mute=True)
            print('LOGIC_D109_PASS',tag,platform.machine(),flush=True)
            args=['--lite'] if tag=='lite' else []
            run(logic_py,'-E','-s','-B',here.parent/'check_logic_audit.py','--output',work,
                '--kit',demo/'QQ Daddy Logic.pyz','--cli',cli,*args,env=env,timeout=480)
            print('LOGIC_TARGET_PASS',tag,platform.machine(),flush=True)
            for check in ('check_reaper_bridge.py','check_reaper_extensions.py'):
                run(logic_py,'-E','-s','-B',here.parent/check,'--output',work,
                    '--cli',cli,env=env,timeout=480)
            print('REAPER_OFFLINE_PASS',tag,platform.machine(),flush=True)
            # Run both project formats through each installed CLI, not just the source parser.
            run(logic_py,'-E','-s','-B',here.parent/'check_clip_history.py','--output',work,
                '--cli',cli,*args,env=env,timeout=600)
            print('CLIP_HISTORY_PASS',tag,platform.machine(),flush=True)
            run(logic_py,'-E','-s','-B',here.parent/'check_track_registry.py','--output',work,
                '--cli',cli,*args,env=env,timeout=600)
            print('TRACK_REGISTRY_PASS',tag,platform.machine(),flush=True)
            print('SEALED_AGENT_PASS',tag,platform.machine(),flush=True)
    run(sys.executable,here/'functional-check.py',work/'先装本体/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI',work,env=env,timeout=1200)
    # Simulate a damaged external input in an isolated installer copy.
    damaged=work/'damaged'/shells['resources'].name
    shutil.copytree(shells['resources'],damaged,ignore=shutil.ignore_patterns('Data'))
    external=damaged.parent/'StemResources'
    external.mkdir()
    for k in names+['runtime-'+platform.machine(),'worker-'+platform.machine()]:
        target=external/(k+'.qqdata')
        if k=='drumsep5':target.write_bytes(b'corrupted')
        else:os.link(path(k),target)
    before=state.read_bytes()
    bad=subprocess.run([work/'test',work,damaged,'bad-input','bad-resources'],env=env)
    assert bad.returncode==1 and state.read_bytes()==before and not (work/'bad-input/QQ Daddy.app').exists()
    assert not list((work/'bad-input').glob('.QQ-Daddy-*'))
    print('Rejected damaged resource package',flush=True)
    print('Verified application, plug-ins, resource reuse, path persistence, universal full and Lite',flush=True)

def main():
    if sys.argv[1:]==['transfer']:
        # Body-only updates can include two sets of compiled SciPy libraries.
        # Use the same digest-verified transport as the packages for large shells.
        lib,assets=transfer()
        if output.stat().st_size >= (16 << 20):
            lib['main'](output)
        else:
            data=output.read_bytes()
            lib['upload'](output.name,data,hashlib.sha256(data).hexdigest(),assets)
        print(output.name,sha(output))
        return
    checkdir()
    validate_inputs(inputs)
    assert shutil.disk_usage(cache).free > (10<<30)
    with tempfile.TemporaryDirectory(prefix='qq-install-test-',dir=cache) as tmp:
        work=Path(tmp)
        shells=package(work)
        test(work,shells)
if __name__=='__main__':main()
