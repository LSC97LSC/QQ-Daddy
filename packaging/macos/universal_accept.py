"""Check the delivery wrapper from the private handoff, without installing into the runner."""
from universal_cache import here,cache,path,inputs,transfer,sha,checkdir
from universal_zip import build,filenames,validate_inputs
from check_minimum import TARGET
from runner_mode import compatibility_cmd,hardware
import platform
from pathlib import Path
import os,shutil,json,zipfile,tempfile,subprocess,sys,hashlib
spec=json.loads((here/'universal-test.json').read_bytes())
shell=spec['skeleton']
template=cache/shell['filename']
def verify_template():
    if not template.is_file() or 'sha256:'+sha(template)!=shell['digest']:raise ValueError('Invalid private template')
def fetch():
    checkdir()
    if not template.is_file():
        lib,assets=transfer()
        if 'parts' in shell:
            from universal_cache import assemble
            if shell['digest'] != 'sha256:'+shell['sha256']:
                raise ValueError('Package and skeleton digests differ')
            assemble('Universal', assets, os.environ['GITHUB_TOKEN'], record=shell, final=template)
        else:
            record=assets[shell['filename']]
            assert record['digest']==shell['digest']
            data=lib['api'].download_asset(record['url'],record['size'],os.environ['GITHUB_TOKEN'])
            assert 'sha256:'+hashlib.sha256(data).hexdigest()==shell['digest']
            with template.open('xb') as f:f.write(data)
    verify_template()
def accept():
    validate_inputs(inputs)
    if set(spec['archives'])!=set(filenames.values()):
        raise ValueError('Refresh the archive receipt for the three split installers')
    verify_template()
    print('Installer acceptance on macOS', platform.mac_ver()[0], platform.machine(), flush=True)
    assert shutil.disk_usage(cache).free>(17<<30)
    with tempfile.TemporaryDirectory(prefix='qq-install-test-',dir=cache) as tmp:
        work=Path(tmp)
        parts=work/'parts'
        out=work/'zip'
        parts.mkdir()
        for key,obj in inputs.items():os.link(path(key),parts/obj['name'])
        build(template,parts,out)
        for mode,name in filenames.items():
            f=out/name
            record=spec['archives'][name]
            with zipfile.ZipFile(f) as z:
                assert {i.filename:[i.file_size,i.CRC,i.external_attr>>16] for i in z.infolist()}==record['members']
            print('Archive',mode,'exact ZIP' if sha(f)==record['sha256'] else 'all payload bytes and permissions match (different ZIP encoder)',flush=True)
            dest=work/mode
            dest.mkdir()
            subprocess.run(['ditto','-x','-k',f,dest],check=True)
            bundle,=dest.glob('*.app')
            subprocess.run(['codesign','--verify','--strict','--deep','--all-architectures',bundle],check=True)
            role=mode
            cmd=compatibility_cmd(bundle/'Contents/MacOS/Setup')
            report=subprocess.check_output(cmd,text=True,timeout=45).strip()
            if report!=f'QQ Daddy 1.5.19 {role} {hardware()} {TARGET}':
                raise RuntimeError('Wrong installer startup report: '+report)
            print('Started',report,flush=True)
        # Exercise the two actual downloads in isolation and remember separate drives.
        test=work/'runner'
        subprocess.run(['xcrun','swiftc','-swift-version','5','-target',platform.machine()+'-apple-macosx'+TARGET,'-D','INSTALL_TEST',here/'UniversalInstaller.swift','-o',test],check=True)
        (work/'home').mkdir()
        (work/'system').mkdir()
        env=dict(os.environ,HOME=str(work/'home'),TMPDIR=str(work),NUMBA_CACHE_DIR=str(work/'jit'),PYTHONDONTWRITEBYTECODE='1')
        env.pop('GITHUB_TOKEN',None)
        body,=(work/'full').glob('*.app')
        resources,=(work/'resources').glob('*.app')
        dest=work/'空白目录 Test'
        assert not dest.exists() and not list((work/'home').iterdir())
        subprocess.run([test,work,body,dest.name,'独立资源盘 Test'],env=env,check=True)
        subprocess.run([test,work,resources,'previous','独立资源盘 Test'],env=env,check=True)
        app=dest/'QQ Daddy.app'
        for part in [app,work/'home/Library/Audio/Plug-Ins/VST3/QQ Daddy.vst3',work/'home/Library/Audio/Plug-Ins/Components/QQ Daddy.component']:
            subprocess.run(['codesign','--verify','--deep','--strict',part],check=True)
        result=work/'clean.json'
        subprocess.run([app/'Contents/MacOS/QQ Daddy CLI','--check-runtime','--result-file',result],env=env,timeout=180,check=True)
        assert result.stat().st_size and 'QQ Daddy Lite' not in result.read_text()
        settings=json.loads((work/'home/Library/Application Support/Qing Audio/QQ Daddy/full-install.json').read_bytes())
        assert settings['folder']==str(dest) and settings['resourceFolder']==str(work/'独立资源盘 Test')
        assert (work/'独立资源盘 Test/QQ Daddy Resources/Models/Song/5c90dfd2-34c22ccb.th').is_file()
        assert not (app/'Contents/Resources/Models/Song/5c90dfd2-34c22ccb.th').exists()
        subprocess.run([sys.executable,here/'functional-check.py',app/'Contents/MacOS/QQ Daddy CLI',work],check=True,env=env,timeout=1200)
        print('Clean installation and CLI passed using separate Universal app and resource installers',flush=True)
if __name__=='__main__':
    if sys.argv[1:]==['fetch']:fetch()
    else:accept()
