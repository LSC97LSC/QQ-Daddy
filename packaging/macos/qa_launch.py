"""Build the actual launchers and exercise compatibility without installing on a runner."""
import sys,os,subprocess as sp,platform,json,py_compile,plistlib
from pathlib import Path
from runner_mode import check,hardware,compatibility_cmd
from check_minimum import TARGET
here=Path(__file__).resolve().parent
work=Path(sys.argv[1]).resolve()
src=here.parents[1]
arch=platform.machine()
check()
env=dict(os.environ,HOME=str(work/'home'),TMPDIR=str(work),QQ_DADDY_SETTINGS_DIR=str(work/'settings'))
def run(*argv,**kw):
    sp.run(list(map(str,argv)),env=env,check=True,timeout=240,**kw)
def out(args):
    return sp.check_output(args,env=env,timeout=45,text=True).strip()
def compile_shells():
    swift=here/'UniversalInstaller.swift'
    shell=work/'Test Installer.app'
    mac=shell/'Contents/MacOS'
    res=shell/'Contents/Resources'
    for d in (mac,res):d.mkdir(parents=True)
    setup=mac/'Setup'
    flags=['xcrun','swiftc','-swift-version','5','-target',arch+'-apple-macosx'+TARGET]
    run(*flags,'-O',swift,'-o',setup)
    assert out(['lipo','-archs',setup])==arch
    ver='1.5.37'
    for role in ('full','lite','resources'):
        data=dict(CFBundleExecutable='Setup',CFBundlePackageType='APPL',CFBundleIdentifier='com.qingaudio.macqatest',CFBundleShortVersionString=ver,CFBundleVersion=ver,QQInstallerRole=role,LSMinimumSystemVersion=TARGET)
        (mac.parent/'Info.plist').write_bytes(plistlib.dumps(data))
        key=('lite' if role=='lite' else 'full')+'-'+hardware()
        (res/'payload.json').write_text(json.dumps({key:dict(bytes=1,sha256='0'*64)}))
        run('/usr/bin/codesign','--force','-s','-',shell)
        run('/usr/bin/codesign','--verify','--strict',shell)
        s=out(compatibility_cmd(setup))
        assert s==f'QQ Daddy {ver} {role} {hardware()} {TARGET}',s
        print('SHELL',arch,role,'detected='+hardware(),'PASS',flush=True)
    run(*flags,'-D','INSTALL_TEST',swift,'-o',work/'tester')
    assert out([work/'tester','--check-test-target'])==arch
    print('SHELL test target',arch,'PASS',flush=True)
def prepare_launchers():
    for tag in ('full','lite'):
        app=work/(tag+'.app')/'Contents'
        res=app/'Resources'
        mac=app/'MacOS'
        for d in (mac,res):d.mkdir(parents=True)
        (res/'product').symlink_to(src/'App')
        py_compile.compile(str(here/'personal-entry.py'),cfile=str(res/'personal-entry.pyc'),doraise=True)
        (res/('Runtime' if tag=='lite' else 'Stem Engine')).symlink_to(work/'runtime')
        (res/('edition-lite' if tag=='lite' else 'external-stems.list')).touch()
        opts=['-DQQ_RUNTIME="Runtime"'] if tag=='lite' else []
        cli=mac/'QQ Daddy CLI'
        run('xcrun','clang','-arch',arch,'-mmacosx-version-min='+TARGET,*opts,here/'personal-launch.c','-o',cli)
        assert out(['lipo','-archs',cli])==arch
        resp=sp.check_output([cli,'--project-api','-'],input=b'{"op":"instrument.help"}',timeout=45,env=env)
        assert b'instrument.parameters' in resp
        print('LAUNCH',tag,arch,'instrument.help PASS',flush=True)
if __name__=='__main__':
    compile_shells()
    prepare_launchers()

