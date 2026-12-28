"""Verified, copy-only edits of native Studio One / Fender Studio Pro music performances."""
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from copy import copy
import hashlib
import math
import os
import stat
import struct
import tempfile
import zipfile

from parameter_model import number
from studio_performance import decode, NUMERIC

FIELDS = {'pitch':'pitch','content_start':'start','length':'length','velocity':'velocity'}
SIMPLE = {'start','length','pitch','velocity','noteId'}
LIMIT = 100000
EPS = 1e-8


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def valid_note(e, span):
    require(isinstance(e,dict), 'Expected a musicx note')
    require(type(e.get('pitch'))==int, 'Expected integer note pitch')
    number(e.get('pitch'),0,127,True)
    vel = number(e.get('velocity'),0,1)
    length = number(e.get('length'),0,1e8)
    start = number(e.get('start',0),0,1e8)
    require(vel>0 and length>0 and start+length<=span+EPS,
            'Note is silent or outside MusicPart bounds')


def check_events(notes, span):
    prev = -1
    ids = set()
    for e in notes:
        valid_note(e,span)
        start = e.get('start',0)
        require(start>=prev, 'Notes must remain in chronological order. Use song.replace_notes for reordering.')
        prev = start
        if 'noteId' in e:
            num=number(e['noteId'],0,2**63-1,True)
            require(num not in ids,'Duplicate noteId')
            ids.add(num)


def eligible(doc):
    """Keep the inspection API readable even if this clip cannot be edited safely."""
    try:
        require(doc.get('timeFormat')==2,'Unsupported performance time base')
        events=doc.get('events')
        require(isinstance(events,list) and 0<len(events)<=LIMIT,'Need 1..100000 ordinary notes')
        require(not doc.get('envelopes'),'Performance contains envelopes')
        check_events(events,1e8)
        simple=(set(doc)<= {'timeFormat','events','envelopes'} and
                all(set(n)<=SIMPLE for n in events) and
                len({'noteId' in n for n in events})==1)
        return None, simple, max(n.get('start',0)+n['length'] for n in events)
    except (ValueError, TypeError, OverflowError) as exc:
        return str(exc),False,0


def bind(idx, performances, references, pool, info):
    idx.song_parts={}
    idx.song_blocked={}
    uses=Counter(m.casefold() for m in performances.values())
    for clip in list(idx.rows.values()):
        a=clip.values
        if clip.kind!='clip' or a.get('native_type')!='MusicPart':
            continue
        key=a.get('clipID')
        member=performances.get(key)
        try:
            require(member in info,'Missing or unsupported linked musicx')
            require(references[key]==1 and uses[member.casefold()]==1 and pool[key]==[1],
                    'Shared or ambiguous MusicPart. Make an independent copy in the DAW.')
            require(a.get('timeFormat')=='2','Unsupported part time base')
            for k in ('offset','transpose','velocity','loop','looped','mute','muted','stretch','reverse','disabled'):
                require(float(a.get(k,0))==0,'Unsupported MusicPart modifier: '+k)
            start=float(a.get('start',0))
            length=float(a.get('length',0))
            require(0<=start<1e8 and 0<length<=1e8,'Invalid part bounds')
            error,simple,end=info[member]
            require(not error,error)
            require(end<=length+EPS,'Hidden or clipped notes')
            idx.song_parts[clip.id]=(member,simple)
        except (ValueError,TypeError,OverflowError) as exc:
            idx.song_blocked[clip.id]=str(exc)
    for row in idx.rows.values():
        if row.kind=='note' and row.id.rpartition('/note')[0] in idx.song_parts:
            row.setters=dict.fromkeys(FIELDS)


def key(k):
    return b'i'+bytes([len(k)])+k.encode('ascii')


def scalar(x, tag=None):
    if tag is None:
        tag=b'i' if x<128 else b'I' if x<32768 else b'l'
    require(tag in NUMERIC, 'Unsupported numeric encoding')
    if tag not in (b'd',b'D'):
        if int(x)!=x:
            tag=b'D'
        else:
            x=int(x)
    try:
        return tag+struct.pack(NUMERIC[tag],x)
    except (struct.error,OverflowError):
        raise ValueError('Value outside musicx numeric range') from None


def fresh(notes, ids):
    chunks=[b'[']
    for i,n in enumerate(notes,1):
        chunks.append(b'{')
        if n.get('start',0)!=0:
            chunks.append(key('start')+scalar(n['start'],b'D'))
        chunks.append(key('pitch')+scalar(n['pitch']))
        if ids:
            chunks.append(key('noteId')+scalar(i))
        chunks.extend((key('length')+scalar(n['length'],b'D'),
                       key('velocity')+scalar(n['velocity'],b'D'),b'}'))
    chunks.append(b']')
    return b''.join(chunks)


def rewrite(raw, changes, replacement, span):
    """Only patch the selected values. Preserve unknown bytes and existing IDs on same-size edits."""
    offsets={}
    doc=decode(raw,offsets)
    err,simple,_=eligible(doc)
    require(not err,err)
    old=doc['events']
    if replacement is not None:
        require(simple,'Replacement needs simple notes without extra event data')
        require(len(replacement)<=LIMIT,'Too many notes in one performance')
        check_events(replacement,span)
    edits=[]
    if replacement is not None and len(old)!=len(replacement):
        a,b=offsets['events',]
        ids='noteId' in old[0]
        edits.append((a,b,fresh(replacement,ids)))
        expected=[dict(n,noteId=i+1) if ids else dict(n) for i,n in enumerate(replacement)]
    else:
        expected=[dict(n) for n in old]
        if replacement is not None:
            changes={i:{k:n.get(k,0) for k in FIELDS.values()} for i,n in enumerate(replacement)}
        for i,fields in changes.items():
            for field,x in fields.items():
                if x==old[i].get(field,0):
                    continue
                if field not in old[i]:
                    require(field=='start','Missing performance field')
                    a=offsets['events',i][0]+1
                    edits.append((a,a,key('start')+scalar(x,b'D')))
                else:
                    a,b=offsets['events',i,field]
                    edits.append((a,b,scalar(x,raw[a:a+1])))
                expected[i][field]=x
        check_events(expected,span)
    out=bytearray()
    pos=0
    for a,b,data in sorted(edits):
        require(pos<=a<=b<=len(raw),'Invalid overlapping musicx edits')
        out.extend(raw[pos:a])
        out.extend(data)
        pos=b
    out.extend(raw[pos:])
    require(len(out)<=16*1024**2,'Modified performance exceeds 16 MiB')
    new=decode(out)
    check_events(new['events'],span)
    require(len(new['events'])==len(expected),'Note count verification failed')
    for n,want in zip(new['events'],expected):
        for k in FIELDS.values():
            x,y=n.get(k,0),want.get(k,0)
            require(math.isclose(x,y,abs_tol=1e-7,rel_tol=1e-10),'Musicx field mismatch: '+k)
        require({k:v for k,v in n.items() if k not in FIELDS.values()}==
                {k:v for k,v in want.items() if k not in FIELDS.values()},'Additional event data changed')
    return bytes(out),expected


def digest(path):
    from portable_projects import digest as sha
    with path.open('rb') as stream:
        return sha(stream)


def archive_checks(archive):
    entries=archive.infolist()
    require(min(e.header_offset for e in entries)==0, 'Song archive has an unsupported preamble')
    require(len({e.filename.casefold() for e in entries})==len(entries),'Ambiguous song member names')
    require(sum(e.file_size for e in entries)<=2*1024**3,'Song archive is too large to rewrite')
    for e in entries:
        p=PurePosixPath(e.filename)
        require(not (e.flag_bits&1) and e.compress_type in (0,8) and not p.is_absolute()
                and '..' not in p.parts and '\\' not in e.filename and ':' not in e.filename
                and not stat.S_ISLNK(e.external_attr>>16),'Unsupported song archive member')


def copy_archive(source, temp, data):
    hashes={}
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(temp,'w') as new:
        archive_checks(old)
        new.comment=old.comment
        for info in old.infolist():
            h=hashlib.sha256()
            name=info.filename
            with new.open(copy(info),'w') as dst:
                if name in data:
                    h.update(data[name])
                    dst.write(data[name])
                else:
                    with old.open(info) as src:
                        while block:=src.read(1024**2):
                            h.update(block)
                            dst.write(block)
            hashes[name]=h.digest()
    with zipfile.ZipFile(temp) as verify:
        require(verify.namelist()==list(hashes),'Song member inventory changed')
        for name,want in hashes.items():
            h=hashlib.sha256()
            with verify.open(name) as f:
                while block:=f.read(1024**2):
                    h.update(block)
            require(h.digest()==want,'Unverified song member: '+name)
    return len(hashes)-len(data)


def publish(template, idx, original, dest, patches, replacements, *, metadata=None, lengths=None, source=None, bpm=None, audio=None):
    from native_session_read import inspect
    require(dest.parent.resolve()!=template.resolve() and dest.suffix.lower()=='.song' and not os.path.lexists(dest),
            'Destination must be a NEW .song file')
    members={}
    expected={}
    lengths=lengths or {}
    metadata=metadata or {}
    require(0<len(patches.keys()|replacements.keys()|metadata.keys())+len(audio or [])<=4096,'Expected 1..4096 target objects')
    with zipfile.ZipFile(template) as z:
        archive_checks(z)
        for cid in patches.keys()|replacements.keys():
            require(cid in idx.song_parts,idx.song_blocked.get(cid,'Unknown MusicPart: '+cid))
            member,_=idx.song_parts[cid]
            require(z.getinfo(member).file_size<=16*1024**2,'Oversized performance')
            length=lengths.get(cid,float(idx.rows[cid].values['length']))
            members[member],expected[cid]=rewrite(z.read(member),patches.get(cid,{}),replacements.get(cid),length)
        changes,checks=idx.song_layout.prepare(z,idx,metadata,lengths,bpm,replacing=bool(audio))
        members.update(changes)
        if audio:
            import studio_audio_import
            studio_audio_import.apply(z,members,idx.song_layout,audio,bpm)
    require(sum(map(len,members.values()))<=112*1024**2,'Modified song exceeds the editing budget')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent,prefix='.qq-song-',delete=False) as f:
        temp=Path(f.name)
    try:
        unchanged=copy_archive(template,temp,members)
        back,output_hash=inspect(temp,'.song')
        from studio_xml import verify
        if audio:
            studio_audio_import.verify(back,audio,dest.parent)
            checks=[x for x in checks if x[0]!=idx.song_layout.replace_clock]
            require(back.song_layout.replace_clock,'Tempo fields inconsistent after audio replacement')
        verify(back,checks)
        if bpm is not None:
            clocks=[r.values.get('bpm') for r in back.rows.values() if r.kind=='tempo']
            require(len(clocks)==1 and abs(clocks[0]-bpm)<=1e-6,'Tempo mismatch')
            for cid in expected:
                require(float(back.rows[cid].values.get('start',0))==float(idx.rows[cid].values.get('start',0)),
                        'MusicPart start mismatch')
        by_clip=defaultdict(list)
        for row in back.rows.values():
            if row.kind=='note':
                by_clip[row.id.rpartition('/note')[0]].append(row.values)
        for cid,notes in expected.items():
            require(cid in back.rows and len(by_clip[cid])==len(notes),'Song note count mismatch: '+cid)
            if cid in lengths:
                require(float(back.rows[cid].values['length'])==lengths[cid],'Part length mismatch')
            for values,note in zip(by_clip[cid],notes):
                require(values['timeFormat']==2 and all(math.isclose(values[k],note.get(v,0),abs_tol=1e-7,rel_tol=1e-10)
                        for k,v in FIELDS.items()),'Saved note differs from requested edit: '+cid)
        require(not any('member' in g and g['member'] in members for g in back.gaps),'Performance read-back failed')
        if source:
            require(digest(source[0])==source[1],'Source changed during conversion')
        require(digest(template)==original,'Original song changed during write')
        if os.name=='nt':
            os.rename(temp,dest)  # on Windows fails if target exists, including on exFAT
        else:
            os.link(temp,dest)    # atomic, never replace a concurrently created file
    finally:
        temp.unlink(missing_ok=True)
    return dict(destination=str(dest),output_sha256=output_hash,readback_verified=True,
                host_open_verified=False,verified_metadata_fields=len(checks),edited_parts=len(expected),verified_notes=sum(map(len,expected.values())),
                unchanged_members=unchanged,relative_media_base_changed=dest.parent.resolve()!=template.parent.resolve())


def edit(path,q,version):
    from native_session_read import inspect
    is_apply=q['op']=='apply'
    field='changes' if is_apply else 'parts'
    require(set(q)=={'op','source','source_sha256','destination',field},'Need source, source_sha256, destination and '+field)
    require(isinstance(q[field],list) and 0<len(q[field])<=LIMIT,'Expected a nonempty list: '+field)
    idx,original=inspect(path)
    require(q['source_sha256']==original,'Stale source_sha256. Repeat summary and query.')
    patches={}
    replacements={}
    metadata={}
    from studio_xml import add_change
    count=0
    for change in q[field]:
        if is_apply:
            require(type(change)==dict and set(change)=={'id','parameter','expect','value'},'Invalid song change')
            rid,k=change['id'],change['parameter']
            require(type(rid)==str and type(k)==str,'Expected string id and parameter')
            r=idx.rows.get(rid)
            if r and r.kind!='note':
                add_change(r,k,change,metadata)
                continue
            require(r and r.kind=='note' and k in r.setters,'Not an editable musicx note field. Query the clip and writable fields.')
            require(type(change['expect']) in (float,int) and r.values[k]==change['expect'],'Stale note value')
            cid,_,pos=rid.rpartition('/note')
            fields=patches.setdefault(cid,{}).setdefault(int(pos)-1,{})
            require(FIELDS[k] not in fields,'Repeated edit of the same note field')
            fields[FIELDS[k]]=number(change['value'],0,127 if k=='pitch' else 1 if k=='velocity' else 1e8,k=='pitch')
            require(fields[FIELDS[k]]!=r.values[k], 'Requested value equals current value')
        else:
            require(type(change)==dict and set(change)=={'clip_id','expect_count','notes'},'Invalid MusicPart replacement')
            cid=change['clip_id']
            require(cid not in replacements and idx.song_parts.get(cid,(None,False))[1],'Not a unique replaceable MusicPart')
            n=number(change['expect_count'],1,LIMIT,True)
            require(f'{cid}/note{n}' in idx.rows and f'{cid}/note{n+1}' not in idx.rows,'Stale note count')
            require(type(change['notes'])==list and change['notes'],'Provide at least one note per part')
            count+=len(change['notes'])
            require(count<=LIMIT,'Too many replacement notes')
            result=[]
            for note in change['notes']:
                require(type(note)==dict and note.keys()==FIELDS.keys(),'Expected content_start, length, pitch and velocity')
                result.append({v:note[k] for k,v in FIELDS.items()})
            replacements[cid]=result
    result=publish(path,idx,original,Path(q['destination']).absolute(),patches,replacements,metadata=metadata)
    result['verified_changes']=len(q[field])
    return dict(version=version,format='Studio One song',source_sha256=original,access='copy_only',result=result)
