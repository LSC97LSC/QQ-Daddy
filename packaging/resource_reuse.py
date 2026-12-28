"""Verify an unchanged distribution set and produce an explicit no-transfer handoff."""
from pathlib import Path
import hashlib,json,os
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(4<<20),b''):h.update(block)
    return h.hexdigest()
def checked(p,record):
    if p.is_symlink() or not p.is_file() or p.stat().st_size!=record['bytes'] or sha(p)!=record['sha256']:
        raise ValueError('Existing resource is missing or changed. No download started: '+str(p))
def manifest(base,version):
    base=Path(base).resolve(strict=True)
    def full(s):
        return json.loads((base/('QQ管理器-'+version+'-'+s+'.json')).read_bytes())['editions']['full']
    win=full('Windows')
    mac,=[v for v in full('macOS')['universal']['artifacts'] if v['component']=='resource']
    idx=win['resourceIndex']
    files=[win['resourceInstaller'],idx,mac]
    checked(base/idx['path'],idx)
    doc=json.loads((base/idx['path']).read_bytes())
    if doc['resourceVersion']!=win['resourceVersion'] or doc['resourceVersion']!='1.0.0':raise ValueError('Check resource series')
    for c in win['components']:
        entry,=[x for x in doc['components'] if x['id']==c['id']]
        if any(entry[k]!=c[k] for k in ('file','sha256','revision','bytes')) or Path(c['file']).name!=c['file']:raise ValueError(c['id'])
        files.append(dict(path=(Path(idx['path']).parent/c['file']).as_posix(),sha256=c['sha256'],bytes=c['bytes']))
    if len(files)!=11 or len(set(v['path'] for v in files))!=len(files):raise ValueError('Unexpected resource set')
    records=[]
    for r in files:
        p=base/r['path']
        if not p.resolve().is_relative_to(base) or p.resolve()!=p:raise ValueError('Unexpected path')
        checked(p,r)
        records.append({k:r[k] for k in ['path','bytes','sha256']})
    return dict(previous=version,resourceVersion=doc['resourceVersion'],reuse=records,totalBytes=sum(v['bytes'] for v in records),transfer=[],rebuild=[],transferBytes=0)
def stage_existing(source,target,plan):
    """Use only for a complete first-install folder. Release transport always references the baseline."""
    import shutil
    for rec in plan['reuse']:
        a=Path(source)/rec['path']
        b=Path(target)/rec['path']
        if not b.resolve().is_relative_to(Path(target).resolve()) or b.is_symlink():raise ValueError(b)
        if not b.exists():
            b.parent.mkdir(exist_ok=True,parents=True)
            checked(a,rec)
            with a.open('rb') as i,b.open('xb') as o:shutil.copyfileobj(i,o,4<<20)
        checked(b,rec)

