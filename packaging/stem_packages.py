"""Build immutable, versioned Windows stem archives. The app installer only embeds the index.
'plan' also works on a legacy install with no version file. No user directory is scanned for export.
"""
import gzip, hashlib, json, re, shutil, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import defaultdict

ROOT=Path(__file__).resolve().parent
VERSION='1.0.0'
GPU=re.compile(r'^(cud|cuda|curand|cufft|cusparse|cusolver|cupti|cublas|c10_cuda|torch_cuda|nv|zlibwapi)', re.I)
DRUM={'DrumSep5':('c1644a6354b92f16f1b2163857ac2e2b5f713c663a2bf0100c70835183c16740','d2962f43d6682e8ea84e77fb50a2680e4641ba1749ee95f8ea6e96bba3278944'),
      'DrumSep6':('3338505621305f43546b01bb1ab6e5d8b94ade2b63a6cdb9d142a90ba9a8cad3','17d1649a227f841165bdb4c11a42082898192a1ea3ceab7e7e0b9293d6589dd6')}
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(2**20),b''):h.update(b)
    return h.hexdigest()

def sources(engine,drums,song):
    groups=defaultdict(list)
    for f in sorted(engine.rglob('*')):
        rel=f.relative_to(engine).as_posix()
        if (not f.is_file() or '__pycache__' in f.parts or f.suffix.lower() in ('.pyc','.pyo','.exp','.lib','.pdb','.obj','.a')
            or rel.startswith(('Lib/site-packages/torch/include/','Lib/site-packages/torch/share/cmake/','Lib/site-packages/triton/backends/'))):continue
        if f.is_symlink() or engine.resolve() not in f.resolve().parents:raise ValueError(rel)
        gpu=rel.startswith('Lib/site-packages/torch/lib/') and GPU.match(f.name)
        group='engine' if not gpu else ('cuda-dnn' if f.name.lower().startswith(('cudnn','cublas')) else 'cuda')
        groups[group].append((f,'Stem Engine/'+rel,None))
    for folder,hashes in DRUM.items():
        for name,h in zip(('drumsep.onnx','config.yaml'),hashes):
            groups[folder.lower()].append((drums/folder/name,'Models/'+folder+'/'+name,h))
    for rec in json.loads((ROOT/'song-models.json').read_text(encoding='utf-8-sig')):
        name=rec['file']
        group='sw6' if name.startswith('BS-') else 'karaoke' if name.startswith('mel_band') else 'htdemucs'
        groups[group].append((song/name,'Models/Song/'+name,rec['sha256']))
    if len(groups)!=8 or not all((engine/f).is_file() for f in ('python.exe','qq_stem_worker.py','stem_catalog.py')):
        raise ValueError('incomplete engine or model catalog')
    return groups

def write_group(item,out):
    key,files=item
    index=[]
    for f,rel,expected in files:
        h=digest(f)
        if expected and expected!=h:raise ValueError('Unexpected factory asset '+str(f))
        index.append([rel,f.stat().st_size,h])
    identity=hashlib.sha256(json.dumps(index,separators=(',',':')).encode()).hexdigest()
    archive=out/('qqd-'+key+'-'+identity[:20]+'.zip')
    if not archive.exists():
        tmp=archive.with_suffix('.zip.partial')
        with zipfile.ZipFile(tmp,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=2) as z:
            for f,rel,_ in files:
                info=zipfile.ZipInfo(rel,date_time=(2020,1,1,0,0,0))
                info.file_size=f.stat().st_size
                info.create_system=0
                info.external_attr=32
                info.compress_type=zipfile.ZIP_DEFLATED
                info._compresslevel=2
                with f.open('rb') as src,z.open(info,'w') as dest:shutil.copyfileobj(src,dest,1024*1024)
        tmp.rename(archive)
    with zipfile.ZipFile(archive) as z:
        if z.namelist()!=[r[0] for r in index]:raise ValueError(archive)
        for rel,size,h in index:
            v=hashlib.sha256()
            with z.open(rel) as r:
                for b in iter(lambda:r.read(2**20),b''):v.update(b)
            if v.hexdigest()!=h:raise ValueError(rel)
    print(key,len(index),archive.stat().st_size,flush=True)
    return dict(id=key,revision=identity,file=archive.name,bytes=archive.stat().st_size,sha256=digest(archive),installedBytes=sum(r[1] for r in index),files=index)

def build(engine,drums,song,out):
    groups=sources(engine,drums,song)
    out.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as ex:
        parts=list(ex.map(lambda item:write_group(item,out),sorted(groups.items())))
    meta=dict(schema=1,edition='full',platform='windows-x64',resourceVersion=VERSION,components=parts)
    target=out/'stems.json'
    text=json.dumps(meta,ensure_ascii=False,separators=(',',':'))+'\n'
    if target.exists() and target.read_text(encoding='utf8')!=text:
        raise ValueError('Resource changes require a new version and directory')
    target.write_text(text,encoding='utf8')
    print('Verified',len(parts),sum(c['bytes'] for c in parts),flush=True)

def plan(index,app):
    needed=[]
    for c in index['components']:
        for rel,n,h in c['files']:
            f=app/rel
            if not f.is_file() or f.stat().st_size!=n or digest(f)!=h:
                needed.append(c['file'])
                break
    return needed

if __name__=='__main__':
    import sys
    cmd,*args=sys.argv[1:]
    if cmd=='index':
        data=gzip.decompress((ROOT/('stems-windows-x64-'+VERSION+'.json.gz')).read_bytes())
        if hashlib.sha256(data).hexdigest()!='dc95e65df3f7d889e65b63a0ce2112a46aa6cc3abcde6728a47631c69a49cc85':
            raise ValueError('Unexpected resource index')
        Path(args[0]).write_bytes(data)
    elif cmd=='build':build(*map(Path,args))
    elif cmd=='plan':
        folder=Path(args[1])
        if sys.platform=='win32':
            sys.path.insert(0,str(ROOT.parent/'App'))
            from stem_location import windows_value
            if folder == windows_value('LastInstallDir'):
                folder=windows_value('StemResourcesDir') or folder
        print(json.dumps(plan(json.loads(Path(args[0]).read_text(encoding='utf8')),folder)))
    else:raise SystemExit('index <file> | build <fresh engine> <drum root> <song root> <out> | plan <stems.json> <app>')
