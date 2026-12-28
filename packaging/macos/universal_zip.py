"""Rehydrate a ZIP on a drive with room for >1 GiB. Input must be the verified
private wrapper skeleton and original per-architecture PKGs for the same lockfile."""
from pathlib import Path
import argparse, hashlib, json, os, shutil, stat, struct, sys, zipfile, plistlib
from universal_cache import inputs,sha
filenames={
    'full':'QQ-Daddy-1.4.66-macOS-Universal.zip',
    'complete':'QQ-Daddy-1.4.66-macOS-Universal-Complete.zip',
    'lite':'QQ-Daddy-Lite-1.4.66-macOS-Universal.zip',
    'resources':'QQ-Daddy-Resources-1.0.0-Installer-1.4.66-macOS-Universal.zip',
    'external':'QQ-Daddy-Resources-1.0.0-Installer-1.4.66-macOS-Universal-Setup.zip'}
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
        assert info['QQInstallerRole']==('resources' if mode=='external' else mode)
        assert info['LSMinimumSystemVersion']=='14.0'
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
    dest.mkdir(exist_ok=True,parents=True)
    sources={}
    for k,item in inputs.items():
        src,=root.rglob(item['name'])
        assert src.stat().st_size==item['bytes'] and sha(src)==item['sha256']
        sources[k]=src
    with zipfile.ZipFile(skeleton) as z:
        assert z.testzip() is None
        shells=json.loads(z.read('shells.json'))
        assert set(filenames)==set(shells)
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
            if mode=='resources':
                for k in meta['data']:
                    sidecar=dest/'StemResources'/(k+'.qqdata')
                    sidecar.parent.mkdir(exist_ok=True)
                    if not sidecar.exists():shutil.copyfile(sources[k],sidecar)
                    assert sha(sidecar)==inputs[k]['sha256'] and sidecar.stat().st_size<=1073741824
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Verification requires assertions')
    args=argparse.ArgumentParser()
    for name in ('skeleton','source','dest'):args.add_argument(name,type=Path)
    a=args.parse_args()
    build(a.skeleton,a.source,a.dest)
