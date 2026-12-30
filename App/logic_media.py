"""Local Logic media verification. Never resolve a file from a plist or search outside the package."""
import hashlib
import math
from pathlib import Path
import plistlib
import re
import struct
import unicodedata

import logic_project as lp


def normalized(name):
    return unicodedata.normalize('NFC',name)


def packaged_source(project,name,cache,stats):
    # Only the flat Media/Audio Files directory. Never follow aliases or guess a spelling.
    base=project/'Media'/'Audio Files'
    direct=base/name
    try:
        if 'safe' not in cache:
            cache['safe']=all(p.is_dir() and not lp.link(p) for p in (base.parent,base))
        if not cache['safe']:return None
        if direct.exists():
            return direct if direct.is_file() and not lp.link(direct) else None
        if 'names' not in cache:
            names={}
            for n,f in enumerate(base.iterdir(),1):
                if n>50000:
                    names={}
                    break
                k=normalized(f.name)
                names[k]=None if k in names else f
            cache['names']=names
        hit=cache['names'].get(normalized(name))
        if hit is not None and hit.is_file() and not lp.link(hit):
            stats['unicode_media_resolved']+=1
            return hit
    except (ValueError,OSError):pass
    return None


def metadata(project,count,names):
    """Optional independently stored counters. No trusted path information here."""
    if project is None:return dict(status='absent')
    p=(project/lp.DATA).with_name('MetaData.plist')
    try:
        if not p.exists():return dict(status='absent')
        if lp.link(p) or not p.is_file() or p.stat().st_size>2**20:return dict(status='unavailable')
        with p.open('rb') as f:raw=f.read(2**20+1)
        if len(raw)>2**20:return dict(status='unavailable')
        doc=plistlib.loads(raw)
        if type(doc) is not dict:return dict(status='unavailable')
        result={}
        rows=doc.get('NumberOfTracks')
        if type(rows) is int and 0<=rows<=100000:
            result.update(declared_rows=rows,rows_match=rows==count)
        media=doc.get('AudioFiles')
        if type(media) is list and len(media)<=50000 and all(type(v) is str and v for v in media):
            # Compare names only. Do not open paths supplied by metadata.
            keys=[normalized(v.split('/')[-1]) for v in media]
            if len(set(keys))==len(keys) and len(set(names))==len(names):
                result.update(declared_audio=len(keys),active_media_names_match=sorted(keys)==sorted(names))
        status='conflict' if any(v is False for v in result.values()) else ('checked' if result else 'unavailable')
        return dict(status=status,**result)
    except Exception:
        # A damaged or incompatible optional plist is not a reason to reject ProjectData.
        return dict(status='unavailable')


def target_copy(target,v):
    """Only QQ Daddy's own generated, flat Audio/Audio-NNNN.wav beside this CPR or NPR."""
    name=v.get('file','')
    directory=target.parent/'Audio'
    if not isinstance(name,str) or not re.fullmatch(r'Audio-[0-9]{4,8}\.wav',name):
        return None
    p=directory/name
    resolved=v.get('mixed_rate',{}).get('media_path',v.get('source_path'))
    if not isinstance(resolved,str) or Path(resolved)!=p:return None
    if not isinstance(v.get('folder'),str) or Path(v['folder']) not in (directory,Path('Audio')):return None
    # Check lexical identity before asking the OS to touch the target.
    if lp.link(directory) or not directory.is_dir() or lp.link(p) or not p.is_file():return None
    return p


def stamp(p):
    st=p.stat()
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns


def payload(path,cache):
    """Canonical interleaved PCM. Match a lossless copy, including channel order and unused tails."""
    from logic_reader import pcm_header
    if path in cache:return cache[path][1]
    before=stamp(path)
    info=pcm_header(path)
    if info is None:raise ValueError('unreadable PCM layout')
    width=info.sample_bytes
    remaining=info.frames*info.channels*width
    digest=hashlib.sha256()
    with path.open('rb') as f:
        f.seek(info.data_offset)
        while remaining:
            block=f.read(min(remaining,width*131072))
            if not block or len(block)%width:raise ValueError('short PCM data')
            if info.big_endian:
                swap=bytearray(len(block))
                for j in range(width):swap[j::width]=block[width-1-j::width]
                block=swap
            if info.subtype=='FLOAT' and not all(math.isfinite(x) for x, in struct.iter_unpack('<f',block)):
                raise ValueError('invalid PCM sample')
            digest.update(block)
            remaining-=len(block)
    if stamp(path)!=before:raise ValueError('media changed')
    value=(info.samplerate,info.channels,info.frames,info.subtype,digest.digest())
    cache[path]=(before,value)
    return value


def copy_pcm(src,dest):
    """Standard-library path for verified local WAV/AIFF, preserving every sample."""
    from logic_reader import pcm_header
    before=stamp(src)
    info=pcm_header(src)
    lp.need(info and info.samplerate in (44100,48000,88200,96000,192000),'Unsupported audio format')
    width=info.sample_bytes
    align=info.channels*width
    length=align*info.frames
    size=36+length+(length&1)
    lp.need(0<length and size<=0xffffffff,'Audio too large for a RIFF/WAVE file')
    fmt=3 if info.subtype=='FLOAT' else 1
    header=struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',size,b'WAVE',b'fmt ',16,fmt,
                       info.channels,info.samplerate,info.samplerate*align,align,width*8,b'data',length)
    expected=hashlib.sha256()
    with src.open('rb') as source,dest.open('xb') as out:
        source.seek(info.data_offset)
        out.write(header)
        left=length
        while left:
            data=source.read(min(left,align*65536))
            lp.need(data and len(data)%align==0,'Truncated PCM')
            if info.big_endian:
                swapped=bytearray(len(data))
                for i in range(width):swapped[i::width]=data[width-1-i::width]
                data=swapped
            if fmt==3:lp.need(all(math.isfinite(v) for v, in struct.iter_unpack('<f',data)),'Invalid PCM sample')
            expected.update(data)
            out.write(data)
            left-=len(data)
        if length&1:out.write(bytes(1))
    lp.need(stamp(src)==before and payload(dest,{})==(info.samplerate,info.channels,info.frames,info.subtype,expected.digest()),
            'PCM verification failed')


def compare_pcm(target,media,placements,actual,detail,project_rate=None):
    cache={}
    rendered={}
    summary=dict(placements=0,matched=0,identical=0,resampled=0,different=0,unavailable=0,unchecked_rows=[])
    for n,events in placements.items():
        for j,ev in enumerate(events):
            summary['placements']+=1
            try:
                a=media[ev['key']]['path']
                b=target_copy(target,actual[n][j])
                if not a or not b:raise ValueError('unbound media')
                left=payload(a,cache)
                right=payload(b,cache)
                converted=left[0]!=right[0] and right[0]==project_rate
                if converted:
                    from logic_rate import render
                    if a not in rendered:rendered[a]=render(a,project_rate)[0]
                    left=rendered[a]
                fields=[label for label,x,y in zip(('rate','channels','frames','format','samples'),left,right) if x!=y]
            except (KeyError,IndexError,OSError,ValueError,struct.error,EOFError,RuntimeError,ImportError):
                summary['unavailable']+=1
                if not summary['unchecked_rows'] or summary['unchecked_rows'][-1]!=n:summary['unchecked_rows'].append(n)
                continue
            if fields:
                summary['different']+=1
                info=detail(n).setdefault('pcm',dict(count=0,different_fields=[]))
                info['different_fields']=sorted(set(info['different_fields'])|set(fields))
                info['count']+=1
            else:
                summary['matched']+=1
                summary['resampled' if converted else 'identical']+=1
    for p,(before,_) in cache.items():
        if stamp(p)!=before:raise ValueError('Audio media changed during comparison')
    return summary
