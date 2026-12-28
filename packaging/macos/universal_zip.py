"""Rehydrate a ZIP on a drive with room for >1 GiB. Input must be the verified
private wrapper skeleton and original per-architecture PKGs for the same lockfile."""
from pathlib import Path
import argparse, hashlib, json, os, shutil, stat, struct, sys, zipfile, plistlib
from check_minimum import TARGET, verify_launcher
from universal_cache import inputs,sha
filenames={
    'full':'QQ-Daddy-1.5.10-macOS-Universal.zip',
    'lite':'QQ-Daddy-Lite-1.5.10-macOS-Universal.zip',
    'resources':'QQ-Daddy-Resources-1.0.0-Installer-1.5.10-macOS-Universal.zip',
}

roles={'full':'Install QQ Daddy', 'resources':'Install QQ Daddy Resources', 'lite':'Install QQ Daddy Lite'}


CPUS=('arm64','x86_64')
MODELS=('drumsep5','drumsep6','htdemucs','karaoke','sw6')
PAYLOADS={
    'full': tuple('full-'+arch for arch in CPUS),
    'lite': tuple('lite-'+arch for arch in CPUS),
    'resources': MODELS+tuple(part+'-'+arch for part in ('runtime','worker') for arch in CPUS),
}


def payload_keys(mode):
    if mode not in PAYLOADS:
        raise ValueError('Unknown macOS installer role: ' + mode)
    return list(PAYLOADS[mode])


def validate_inputs(records):
    keys=[k for group in PAYLOADS.values() for k in group]
    if len(keys)!=len(set(keys)) or set(records)!=set(keys):
        raise ValueError('Incomplete or unexpected Mac payload set. Check the application, runtime, worker and model locks.')
    for mode in ('full','lite'):
        if any('-1.5.10-macOS-' not in records[k]['name'] for k in PAYLOADS[mode]):
            raise ValueError('Refresh the 1.5.10 application lockfile before assembling installers')


def validate_split(shells):
    if any(set(x)!=set(PAYLOADS) for x in (shells,roles,filenames)):
        raise ValueError('Expected only the universal application, resources and Lite packages')
    for mode, info in shells.items():
        if info['app'] != roles[mode]+'.app' or sorted(info['data']) != sorted(payload_keys(mode)):
            raise ValueError('Missing or duplicate macOS installer payload in '+mode)


def verify(path,mode,meta):
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        app=meta['app']+'/Contents/'
        assert len(names)==len(set(names)) and all(n.startswith(app) and '..' not in n.split('/') for n in names)
        code=app+'MacOS/Setup'
        assert (z.getinfo(code).external_attr>>16)&0o111==0o111
        executable=z.read(code)
        assert executable[:4]==bytes.fromhex('cafebabe') and struct.unpack_from('>I',executable,4)[0]==2
        assert {struct.unpack_from('>I',executable,i)[0] for i in (8,28)}=={0x1000007,0x100000c}
        info=plistlib.loads(z.read(app+'Info.plist'))
        assert info['QQInstallerRole']==mode
        verify_launcher(executable)
        if info.get('LSMinimumSystemVersion')!=TARGET or info.get('CFBundleShortVersionString')!='1.5.10':
            raise ValueError('Installer target or version mismatch')
        seal=plistlib.loads(z.read(app+'_CodeSignature/CodeResources'))['files2']
        data=[app+'Resources/Data/'+k+'.qqdata' for k in meta['data']]
        assert sorted(n for n in names if n.endswith('.qqdata'))==sorted(data)
        assert set(seal)=={n[len(app):] for n in names if n.startswith(app+'Resources/')}
        for rel,entry in seal.items():
            h=hashlib.sha256()
            with z.open(app+rel) as stream:
                for block in iter(lambda:stream.read(1<<20),b''):h.update(block)
            assert h.digest()==entry['hash2'],rel
            if rel.endswith('.qqdata'):
                assert h.hexdigest()==inputs[Path(rel).stem]['sha256']
        assert z.read(app+'Info.plist')
        print('Validated',mode,len(data),path.stat().st_size,flush=True)
def build(skeleton,root,dest):
    validate_inputs(inputs)
    if any(p.name not in filenames.values() for p in dest.glob('QQ-Daddy-*-macOS-Universal*.zip')):
        raise ValueError('Choose a new Mac delivery folder. Older packages must stay separate.')
    dest.mkdir(exist_ok=True,parents=True)
    sources={}
    for k,item in inputs.items():
        src,=root.rglob(item['name'])
        assert src.stat().st_size==item['bytes'] and sha(src)==item['sha256']
        sources[k]=src
    with zipfile.ZipFile(skeleton) as z:
        assert z.testzip() is None
        shells=json.loads(z.read('shells.json'))
        validate_split(shells)
        for mode,meta in shells.items():
            out=dest/filenames[mode]
            if not out.exists():
                tmp=out.with_suffix('.partial')
                with zipfile.ZipFile(tmp,'w') as target:
                    for item in z.infolist():
                        if item.filename.startswith(mode+'/'):
                            raw=z.read(item)
                            info=zipfile.ZipInfo(item.filename.split('/',1)[1],(2026,12,13,0,0,0))
                            info.create_system=3
                            info.external_attr=item.external_attr
                            target.writestr(info,raw,compress_type=zipfile.ZIP_DEFLATED)
                    for k in sorted(meta['data']):
                        info=zipfile.ZipInfo(meta['app']+'/Contents/Resources/Data/'+k+'.qqdata',(2026,12,13,0,0,0))
                        info.create_system=3
                        info.external_attr=(stat.S_IFREG|0o644)<<16
                        with sources[k].open('rb') as src,target.open(info,'w') as sink:shutil.copyfileobj(src,sink,1024*1024)
                verify(tmp,mode,meta)
                tmp.rename(out)
            else:verify(out,mode,meta)

if __name__=='__main__':
    if not __debug__:raise RuntimeError('Verification requires assertions')
    args=argparse.ArgumentParser()
    for name in ('skeleton','source','dest'):args.add_argument(name,type=Path)
    a=args.parse_args()
    build(a.skeleton,a.source,a.dest)
