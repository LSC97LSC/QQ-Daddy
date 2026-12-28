"""Native FL Studio 20.8.4 song writer. No FL binary, account data or project template.
The FLhd/FLdt, 24-byte notes and Playlist layouts can also be inspected with
https://github.com/demberto/PyFLP . Newer formats are input-only here.
"""
import hashlib
import io
import math
import os
from pathlib import Path
import struct
import wave
from collections import defaultdict

from portable_flp import index_flp
from parameter_model import number

PPQ=960
BUILD='20.8.4.2576'
BASE=20480
LIMIT=0x3fff0000
NOTE=struct.Struct('<IHHIHH8B')
WARNING='FL Studio 20.8.4 兼容试写，尚未实机验收。请将 FLP 和同目录的 WAV 一起保留。MIDI 轨使用合成提示音，可在 FL 中更换音源。'


def check(ok,message):
    if not ok:raise ValueError(message)


def import_tracks(session,data):
    idx=index_flp(data)
    if idx.bpm is None:session.warn('FL 缺少拍速，按 120 BPM 换算。')
    session.bpm=idx.bpm or 120.
    check(1<=session.bpm<=1000,'Invalid FL tempo')
    sec=60/session.bpm/idx.ppq
    patterns=defaultdict(list)
    for row in idx.rows.values():
        if row.kind=='note':patterns[row.values['pattern']].append(row.values)
    if len(idx.arrangements)>1:session.warn('FL 有多个编排，仅迁徙选中的播放列表。')
    arr=idx.arrangements.get(idx.active) or next(iter(idx.arrangements.values()),{})
    clips=arr.get('clips',[])
    if not clips:
        session.warn('FL 播放列表为空，各 Pattern 分轨从零开始。')
        clips=[dict(pattern=p,position_ticks=0,offset=0,duration_ticks=2**33,lane=p) for p in patterns]
    def rack_name(rack):
        ch=idx.channels.get(rack,{})
        return ch.get('name') or ch.get('plugin') or f'Channel {rack+1}'
    budget=0
    for item in clips:
        if item.get('muted') or not item['duration_ticks']:continue
        lane=item['lane']
        name=arr.get('names',{}).get(lane)
        start,off,length=item['position_ticks'],item['offset'],item['duration_ticks']
        if 'pattern' in item:
            pat=item['pattern']
            notes=patterns.get(pat,[])
            if not notes:session.warn('已跳过无音符的 Pattern。')
            budget+=len(notes)
            check(budget<=5000000,'Too many FL pattern instances')
            for n in notes:
                rack=n['rack_channel']
                a=n['position_ticks']
                dur=n['duration_ticks']
                if not dur:
                    dur=max(1,idx.ppq//4)
                    session.warn('FL 步进音符未指定长度，按十六分音符迁徙。')
                lo,hi=max(a,off),min(a+dur,off+length)
                if hi<=lo:continue
                title=rack_name(rack)
                if name and name!=title:title=name+' / '+title
                session.note((lane,rack),title,(start+lo-off)*sec,(hi-lo)*sec,n['key'],n['velocity'])
        else:
            rack=item['rack_channel']
            ch=idx.channels.get(rack,{})
            path=ch.get('path','').replace('\\','/')
            if ch.get('type')!=4 or not path or '%' in path or path.startswith('//'):
                session.warn('已跳过自动化片段、未解析路径或无音频的通道。')
                continue
            if off and item['offset_unit']!='ticks':
                session.warn('FL 音频起始偏移单位无法确认，已跳过该片段。')
                continue
            session.audio(lane,name or rack_name(rack),path,start*sec,off*sec,length*sec)
    session.warn('FL 按固定拍速还原播放列表，未还原时间拉伸、包络、通道采样和自动化。')


def event(tag,data):
    head=bytearray([tag])
    if tag<192:return head+int(data).to_bytes(1<<(tag//64),'little')
    if isinstance(data,str):data=(data+'\0').encode('utf-16le')
    size=len(data)
    while size>127:
        head.append(128|(size&127))
        size>>=7
    head.append(size)
    return head+data


def playlist(lane,index,start,size):
    # FL 20, 32 bytes. Audio indices are zero-based, patterns one-based.
    offsets=b'\xff'*8 if index>BASE else struct.pack('<ff',-1.,-1.)
    return struct.pack('<IHHIHHHH4B',start,BASE,index,size,499-lane,0,120,64,64,100,128,128)+offsets


def song(title,bpm,names,channels,patterns,clips):
    chunks=[]
    def emit(*pairs):
        chunks.extend(event(k,v) for k,v in pairs)
    emit((199,BUILD.encode()+b'\0'),(159,2576),(156,round(bpm*1000)),(67,1),(9,1),(11,0),
         (80,0),(17,4),(18,4),(35,1),(23,0),(30,1),(10,0),(194,title),(206,''),
         (207,''),(202,''),(195,''),(231,'Unsorted'),(146,0xffffffff),(216,b''))
    for pat,(_,rack,notes) in enumerate(patterns,1):
        blob=b''.join(NOTE.pack(t,0x4008,rack,d,key,0,120,0,64,0,64,v,128,128) for t,d,key,v in notes)
        emit((65,pat),(224,blob))
    for i,(name,kind,path) in enumerate(channels):
        emit((64,i),(21,kind),(201,''),(212,struct.pack('<13I',0,0,0xffffffff,0,80,*([0]*8))),
             (203,name),(155,0),(128,0x6a655c),(0,1),(209,struct.pack('<5I',0,6400,0,4,144)),
             (138,8388736),(139,65536),(89,0),(97,128),(69,128),(86,256),(71,1024),
             (83,0),(74,0),(75,0),(76,0),(85,2048),(131,8388608),(70,0),(22,0),
             (219,struct.pack('<6I',6400,10000,0,256,0,0)),(229,struct.pack('<5I',0,12800,0,0,0)),
             (132,0),(144,0),(145,0),(32,0),(143,2 if kind==4 else 10),(20,0),(196,path))
    for pat,(name,_,_) in enumerate(patterns,1):
        emit((65,pat),(193,name),(150,0x565148),(157,0xffffffff),(158,0xffffffff),(164,0))
    emit((99,0),(241,'Arrangement'),(36,0),(233,b''.join(playlist(*c) for c in sorted(clips,key=lambda x:x[2]))))
    for i in range(500):
        record=bytearray(66)
        struct.pack_into('<IIIBfi',record,0,i+1,0x565148,0,1,1.,-16)
        record[30]=5
        record[38]=1
        record[53:61]=b'\xff'*8
        record[61]=1
        emit((238,record))
        if i<len(names):emit((239,names[i]))
    emit((100,0),(29,1),(39,1),(40,0),(31,0),(38,3))
    # Empty inserts routed to master. No user plugin or registration blocks.
    params=bytearray()
    for i in range(127):
        bus=i in (0,126)
        emit((236,struct.pack('<3I',0,12 if bus else 76,0)))
        for j in range(10):emit((98,j))
        emit((235,bytes([int(not bus)])+bytes(126)),(154,0xffffffff),(147,0 if i==0 else 0xffffffff))
        for pid,val in [(192,12800),(193,0),(194,0)]+([] if bus else [(64,12800)]):
            params.extend(struct.pack('<IHHI',0,0x1f00+pid,0x2000+64*i,val))
    emit((225,params),(133,0))
    body=b''.join(chunks)
    return struct.pack('<4sIHHH4sI',b'FLhd',6,0,len(channels),PPQ,b'FLdt',len(body))+body


def tone():
    data=io.BytesIO()
    with wave.open(data,'wb') as f:
        f.setparams((1,2,44100,0,'NONE',''))
        frames=(int(4300*math.sin(i*2*math.pi*261.625565/44100)*min(1,i/240)*math.exp(-i/8200)) for i in range(44100))
        f.writeframes(struct.pack('<44100h',*frames))
    return data.getvalue()


def clip_audio(src,target):
    import soundfile as sf
    with sf.SoundFile(src['path']) as f:
        frames=round(src['duration']*f.samplerate)
        first=round(src['offset']*f.samplerate)
        frames=min(frames,len(f)-first)
        check(first>=0 and frames>0 and f.channels<=2,'Invalid WAV slice')
        f.seek(first)
        with target.open('xb') as out,sf.SoundFile(out,'w',samplerate=f.samplerate,channels=f.channels,
                                                  format='WAV',subtype='PCM_24') as audio:
            for data in f.blocks(blocksize=65536,frames=frames,dtype='float32'):audio.write(data)
    check(sf.info(str(target)).frames==frames,'WAV readback failed')


def write(dest,tracks,bpm):
    check(1<=len(tracks)<=500,'FL supports up to 500 Playlist lanes')
    check(dest.parent.is_dir() and not os.path.lexists(dest),'Choose a new FLP path in an existing directory')
    bpm=round(number(bpm,20,360),3)
    factor=PPQ*bpm/60
    names,channels,patterns,clips,assets=[],[],[],[],{}
    total=0
    # Stable, ASCII sidecar names also work when the song title contains Unicode.
    prefix='QD-'+hashlib.sha256(dest.name.encode()).hexdigest()[:12]
    for lane,t in enumerate(tracks):
        name=t['name']
        check(isinstance(name,str) and 1<=len(name)<=100 and name.strip() and name.isprintable(),'Invalid FL track name')
        names.append(name)
        if t['type']=='midi':
            notes=[]
            total+=len(t['notes'])
            check(total<=250000,'Too many FL notes')
            for n in t['notes']:
                tick=round(n['start']*factor)
                duration=max(1,round(n['duration']*factor))
                check(0<=tick and tick+duration<=LIMIT,'FL note outside the supported time range')
                notes.append((tick,duration,number(n['pitch'],0,127,True),number(n['velocity'],1,127,True)))
            check(notes,'An FL instrument track needs notes')
            patterns.append((name,len(channels),sorted(notes)))
            filename=prefix+'-Tone.wav'
            assets[filename]=None
            channels.append((name,0,filename))
            bar=PPQ*4
            length=((max(t+d for t,d,_,_ in notes)+bar-1)//bar)*bar
            clips.append((lane,BASE+len(patterns),0,length))
        else:
            check(len(channels)+len(t['events'])<=4096,'Too many FL channels')
            for a in t['events']:
                filename=prefix+f'-{len(channels)+1:04d}.wav'
                assets[filename]=a
                clips.append((lane,len(channels),round(a['start']*factor),max(1,round(a['duration']*factor))))
                channels.append((name,4,filename))
        check(len(channels)<=4096,'Too many FL channels')
    check(all(0<=start<start+length<=0xffffffff for _,_,start,length in clips),'FL clip out of range')
    check(all(not os.path.lexists(dest.with_name(f)) for f in assets),'FL media already exists. Use a new project name.')
    data=song(dest.stem,bpm,names,channels,patterns,clips)
    idx=index_flp(data)
    actual=sorted((r.values['pattern'],r.values['rack_channel'],r.values['position_ticks'],r.values['duration_ticks'],
                   r.values['key'],r.values['velocity']) for r in idx.rows.values() if r.kind=='note')
    expected=sorted((i,rack,*note) for i,(_,rack,notes) in enumerate(patterns,1) for note in notes)
    check(idx.bpm==bpm and idx.ppq==PPQ and actual==expected,'FL note readback failed')
    arr=idx.arrangements[0]
    positions=[(c['lane']-1,BASE+c['pattern'] if 'pattern' in c else c['rack_channel'],
                c['position_ticks'],c['duration_ticks']) for c in arr['clips']]
    check(sorted(positions)==sorted(clips) and list(arr['names'].values())==names,'FL Playlist readback failed')
    check([(c['name'],c['type'],c['path']) for c in idx.channels.values()]==channels,'FL channel readback failed')
    for filename,src in assets.items():
        target=dest.with_name(filename)
        if src is None:
            with target.open('xb') as f:f.write(tone())
        else:
            clip_audio(src,target)
            src.update(path=str(target),offset=0.)
    with dest.open('xb') as f:f.write(data)
    check(dest.read_bytes()==data,'FL file verification failed')
    return dict(destination=str(dest),source_sha256=hashlib.sha256(data).hexdigest(),fl_version=BUILD,
                tracks=len(names),notes=total,bpm=bpm,ppq=PPQ,media=list(assets),experimental=True,
                readback_verified=True,host_open_verified=False,warnings=[WARNING])


def create(q,version):
    check(not q.keys()-{'op','destination','bpm','tracks'},'Unknown fl.create fields')
    from mcp_projects import local_path
    dest=local_path(q['destination'])
    check(dest.suffix.lower()=='.flp','Expected an absolute local .flp path')
    bpm=number(q.get('bpm',120),20,360)
    check(round(bpm,3)==bpm,'FL tempo must have at most three decimal places')
    check(type(q['tracks']) is list and 1<=len(q['tracks'])<=500,'Expected 1 to 500 FL tracks')
    tracks=[]
    scale=60/bpm/PPQ
    count=0
    for row in q['tracks']:
        check(type(row) is dict and set(row)=={'name','notes'} and type(row['notes']) is list,'Expected name and notes')
        notes=[]
        count+=len(row['notes'])
        check(count<=250000,'Too many FL notes')
        for n in row['notes']:
            check(type(n) is dict and set(n)=={'start_tick','duration_ticks','pitch','velocity'},'Invalid FL note fields')
            notes.append(dict(start=number(n['start_tick'],0,LIMIT,True)*scale,
                              duration=number(n['duration_ticks'],1,LIMIT,True)*scale,
                              pitch=n['pitch'],velocity=n['velocity']))
        tracks.append(dict(type='midi',name=row['name'],notes=notes))
    return dict(version=version,result=write(dest,tracks,bpm))

def create_seconds(q,version):
    """The seconds-based create_project entry shared with CPR/NPR clients."""
    import soundfile as sf
    from mcp_projects import local_path
    check(not q.keys()-{'op','destination','bpm','meter','tracks'} and q.get('meter',[4,4])==[4,4],
          'FL create_project accepts fixed 4/4 only')
    dest=local_path(q['destination'])
    check(dest.suffix.lower()=='.flp','Expected an absolute local .flp path')
    bpm=number(q.get('bpm',120),20,360)
    check(round(bpm,3)==bpm,'FL tempo must have at most three decimal places')
    check(type(q['tracks']) is list and 1<=len(q['tracks'])<=500,'Expected 1 to 500 FL tracks')
    tracks=[]
    for t in q['tracks']:
        check(type(t) is dict and t.get('type') in ('midi','audio'),'Use midi or audio tracks for FL')
        if t['type']=='midi':
            check(set(t)=={'name','type','notes'} and type(t['notes']) is list,'Expected midi track with notes')
            for n in t['notes']:
                check(type(n) is dict and set(n)=={'pitch','velocity','start','duration'},'Invalid FL MIDI note')
                number(n['start'],0,86400)
                number(n['duration'],.0001,86400)
            tracks.append(t)
        else:
            check(set(t)=={'name','type','events'} and type(t['events']) is list and 1<=len(t['events'])<=4096,
                  'Expected WAV events')
            events=[]
            for a in t['events']:
                check(type(a) is dict and {'path','start','duration'}<=a.keys() and
                      not a.keys()-{'path','start','duration','offset'},'Invalid FL WAV event')
                path=Path(a['path'])
                check(path.is_absolute() and not path.as_posix().startswith('//') and path.suffix.lower() in ('.wav','.wave')
                      and not path.is_symlink() and path.is_file(),'Expected a local WAV file')
                info=sf.info(str(path))
                offset=number(a.get('offset',0),0,86400)
                length=number(a['duration'],.0001,86400)
                check(info.channels in (1,2) and info.format in ('WAV','WAVEX') and
                      round((offset+length)*info.samplerate)<=info.frames,'Invalid WAV range or format')
                events.append(dict(path=str(path),start=number(a['start'],0,86400),duration=length,offset=offset))
            tracks.append(dict(name=t['name'],type='audio',events=events))
    result=write(dest,tracks,bpm)
    result['sha256']=result['source_sha256']
    return dict(version=version,result=result)
