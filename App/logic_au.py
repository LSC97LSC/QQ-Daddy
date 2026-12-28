"""Read-only UCuA inventory. No Audio Unit code runs and no plugin state is returned."""
from collections import Counter
import hashlib
import plistlib
import struct
from logicx.projectdata import ProjectData, _u32 as u32
from logic_project import digest, need, integer

KEYS=('Processor State','Controller State','jucePluginState','PluginState','vstdata','data')
MAX_PLIST=8*1024*1024

def code(v):
    if type(v)!=int or not -(1<<31)<=v<1<<32:return None
    data=(v & 0xffffffff).to_bytes(4,'big')
    return data.decode('ascii') if all(32<=x<127 for x in data) else '0x'+data.hex()

def read_plist(blob):
    if len(blob)>MAX_PLIST:return 'oversize',None
    binary=blob.startswith(b'bplist00')
    if not binary:
        blob=blob.rstrip(b'\x00')
        if not blob.startswith((b'<?xml',b'<plist')) or b'<!ENTITY' in blob or b'\x00' in blob:
            return 'unrecognized',None
    elif len(blob)<40 or int.from_bytes(blob[-24:-16],'big')>65536:
        return 'unrecognized',None
    try:data=plistlib.loads(blob)
    except Exception:  # plistlib's parser errors vary with format and Python version.
        return 'invalid_plist',None
    if not isinstance(data,dict):return 'not_unit',None
    ids={k:code(data.get(k)) for k in ('type','subtype','manufacturer')}
    if not all(ids.values()):return 'not_unit',None
    fields=[]
    hashes={}
    for k in KEYS:
        v=data.get(k)
        if not isinstance(v,bytes) or not v:continue
        wrapper=next((s for s in ('Size','VstW','VST3','CcnK') if v.startswith(s.encode('ascii'))),None)
        hashes[k]=hashlib.sha256(v).digest()
        fields.append(dict(field=k,bytes=len(v),prefix=wrapper,
                           role={'Processor State':'processor','Controller State':'controller'}.get(k,'candidate')))
    return 'identified',dict(**ids,plist='binary' if binary else 'xml',fields=fields,_comparison=hashes,
         state_candidates=sum(f['role']!='controller' for f in fields),
         controller_field=any(f['role']=='controller' for f in fields))

def inspect_record(raw):
    # These offsets describe records, not confirmed track or insert assignments.
    result=dict(status='unrecognized',variants=[],incomplete=False,auto_map=False)
    if len(raw)<56:return result
    result.update(container_hint=u32(raw,12)>>16,slot_hint=struct.unpack_from('<H',raw,42)[0])
    start=56 if raw[56:64]==b'bplist00' else 208
    if len(raw)<start or not raw.startswith((b'bplist00',b'<?xml',b'<plist'),start):return result
    size=u32(raw,52 if start==56 else 188)
    seen=set()
    for index in range(2):
        end=start+size
        if not size or end>len(raw):
            result['incomplete']=True
            break
        blob=raw[start:end]
        sig=hashlib.sha256(blob).digest()
        if sig not in seen:
            seen.add(sig)
            status,meta=read_plist(blob)
            if meta:
                result['variants'].append(dict(block=index,**meta))
            elif status!='not_unit':
                result['incomplete']=True
            if index==0:result['status']=status
        if start==56 or end==len(raw):break
        if end+20>len(raw) or index:
            result['incomplete']=True
            break
        start=end+20
        size=u32(raw,end+16)
        if not size and start==len(raw):break
    vs=result['variants']
    if vs:
        fields=[v.pop('_comparison') for v in vs]
        result['state_fields_differ']=len(fields)>1 and fields[0]!=fields[1]
        result['status']='identified'
        result['review_required']=True
        result['multiple_blocks']=len(vs)>1
        result['multiple_fields']=any(v['state_candidates']>1 for v in vs)
    return result

def query(raw,q,version,alternatives):
    limit=integer(q.get('limit',50),1,100)
    offset=integer(q.get('offset',0),0,10**9)
    need('track' not in q,'AU track binding is unverified. Query by record ID.')
    pd=ProjectData.parse(raw)
    need(pd.serialize()==raw,'Unrecognized Logic container')
    counts=Counter()
    rows=[]
    for i,record in enumerate(pd.records):
        if record.tag!=b'UCuA':continue
        need(counts['records']<16384,'Too many Logic AU records')
        meta=inspect_record(record.raw)
        counts['records']+=1
        counts[meta['status']]+=1
        for flag in ('incomplete','multiple_blocks','multiple_fields','state_fields_differ'):
            if meta.get(flag):counts[flag]+=1
        key=f'au/{i}'
        if ('id' in q and key!=q['id']) or ('parameter' in q and q['parameter'] not in meta):continue
        rows.append(dict(id=key,kind='au',track='',values=meta,writable=[]))
    warnings=['UCuA records include auxiliary data. IDs are scoped to this exact ProjectData. '
              'Channel, slot, VST3 identity, parameter transfer and sound are not verified.']
    if len(alternatives)>1:warnings.append('Only alternative 000 inspected.')
    return dict(version=version,source_sha256=digest(raw),hash_scope='Alternatives/000/ProjectData',
                alternative='000',format='Logic Pro',experimental=True,logic_open_verified=False,
                read_only=True,automatic_mapping=False,inventory=dict(counts),total=len(rows),
                items=rows[offset:offset+limit],next_offset=offset+limit if offset+limit<len(rows) else None,
                warnings=warnings)
