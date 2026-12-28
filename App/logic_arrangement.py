"""Read previously unsupported 94-byte Logic track layouts. No inferred device state."""
import json, struct, tempfile, hashlib
from collections import Counter
from pathlib import Path
from native_events import need
import logic_project as lp
from logicx.projectdata import ProjectData, _u32 as u, KART_CHAN, KART_MASTER_CHAN

def probe(pr):
    raw=lp.main_data(pr)
    if raw[4:6]!=b'\xd1\x09':return None
    pd=ProjectData.parse(raw)
    if not any(x.tag==b'karT' and len(x.raw)==94 and u(x.raw,8)==0x40000 for x in pd.records):return None
    try:return decode(pr,raw,pd)
    except (struct.error,IndexError,KeyError,OverflowError,ZeroDivisionError) as exc:
        raise ValueError('Logic 区域关联、速度或媒体表不完整，不能安全转换。') from exc

def decode(pr,raw,pd):
    rr=pd.records
    def getrecs(tag):
        return [(i,x.raw) for i,x in enumerate(rr) if x.tag==tag]
    def labs(b,o=52):
        try:return str(lp.label(b,o)).replace(chr(0),' ').strip()[:200] or 'Track'
        except (ValueError, IndexError, struct.error):return '?'
    def lookup(tag):
        return {u(b,8):b for i,b in getrecs(tag)}
    ks=getrecs(b'karT')
    iv=lookup(b'ivnE')
    qs=getrecs(b'qSvE')
    ms=getrecs(b'qeSM')
    qe=lookup(b'qeSM')
    qv=lookup(b'qSvE')
    ka=[b for i,b in ks if len(b)>36 and u(b,8)==0x40000]
    chans=[u(b,KART_CHAN) for b in ka]
    names=[labs(iv.get(c,b''),194) for c in chans]
    arr=rr[pd._arrange_audio_evsq(rr)].raw[36:]
    
    need(raw[4:6]==b'\xd1\x09' and pd.serialize()==raw,'未识别的 Logic 编排字段（20），已停止写入。')
    need(all(len(k)==94 and k[4:8]==b'\x06\x00\x17\x00' for k in ka),'未识别的 Logic 编排字段（21），已停止写入。')
    need(chans[-1]==KART_MASTER_CHAN and ka[-1][36]==3,'未识别的 Logic 编排字段（22），已停止写入。')
    need(all(x[36]==1 and (u(x,16)>>16)==i for i,x in enumerate(ka[:-1])),'未识别的 Logic 编排字段（23），已停止写入。')
    need(all(c in iv and u(iv[c],52)==c>>16 for c in chans),'未识别的 Logic 编排字段（24），已停止写入。')
    tracks={i:dict(id=i,name=s,parts=[],audio=[],stack_header=bool(ka[i-1][76]&64)) for i,s in enumerate(names[:-1],1)}
    need(2<=len(chans)<=256 and len(set(chans))==len(chans),'未识别的 Logic 编排字段（26），已停止写入。')
    tempi=pd.get_tempo_map()
    meters=pd.get_meter_map()
    need(0<len(tempi)<=4096 and 0<len(meters)<=4096 and all(x%2==0 for x,_,_ in meters),'未识别的 Logic 编排字段（29），已停止写入。')
    need(tempi[0][0]==meters[0][0]==0 and all(20<=b<=360 for t,b in tempi),'未识别的 Logic 编排字段（30），已停止写入。')
    def sec(x):
        return sum((min(x,end)-t)*60/(960*bpm) for (t,bpm),(end,_) in zip(tempi,tempi[1:]+[(1e10,0)]) if t<=x)
    rt,=[b[36:] for i,b in qs if b[6]==3 and b[36]==96]
    anchor_err=[]
    for ix,(tick,bpm) in enumerate(tempi):
        need(u(rt,32*ix+4)==38400+tick and u(rt,32*ix+16)==round(bpm*1e4),'未识别的 Logic 编排字段（36），已停止写入。')
        ts=(u(rt,32*ix+24)-u(rt,24))/2000
        anchor_err.append(abs(sec(tick)-ts))
    need(max(anchor_err)<0.0006,'未识别的 Logic 编排字段（39），已停止写入。')
    evs=[]
    p=0
    while p<len(arr)-16:
        b=arr[p:p+80]
        if len(b)!=80 or b[0] not in (32,36) or b[23]!=0x89 or b[39] not in (0x88,0xbc) or b[55]!=0x8a or b[71] not in (0x88,0x89):raise ValueError(('invalid placement',p))
        size=96 if p+96<=len(arr) and arr[p+87]==0xbe else 80
        evs.append(arr[p:p+size]);p+=size
    
    need(arr[p:]==pd.NOTE_QSVE_TAIL,'未识别的 Logic 编排字段（48），已停止写入。')
    need(all(e[20] in tracks and u(e,16)<<16==chans[e[20]-1] for e in evs),'未识别的 Logic 编排字段（49），已停止写入。')
    regions=[]
    for j,e in enumerate(evs):
        if e[0]!=32: continue
        need(len(regions)<20000,'未识别的 Logic 编排字段（53），已停止写入。')
        cid=u(e,32)<<16
        rb=qe[cid]; block=qv[cid][36:]
        shift=(int.from_bytes(rb[52:54],'little')+1)//2*2-6
        regstart=u(e,4)-34560;span=u(rb,120+shift)
        track=e[20]
        records=[block[n:n+16] for n in range(0,len(block),16)]
        regions.append((j,e,track,cid,rb,block,shift,regstart,span,records))
    
    need(len(regions)==len(set(r[3] for r in regions)),'未识别的 Logic 编排字段（62），已停止写入。')
    stats=Counter()
    mcount=Counter(u(b,8) for _,b in ms)
    qcount=Counter(u(b,8) for _,b in qs)
    for j,e,tr,cid,rb,block,d,st,ln,lines in regions:
        need(mcount[cid]==qcount[cid]==1,'未识别的 Logic 编排字段（67），已停止写入。')
        need(len(rb)-d==339 and u(rb,284+d)==st and u(rb,272+d)&65535==65536-tr,'未识别的 Logic 编排字段（68），已停止写入。')
        need(lines[-1]==pd.NOTE_QSVE_TAIL and len(block)%16==0 and st>=0 and ln>0,'未识别的 Logic 编排字段（69），已停止写入。')
        trim=struct.unpack_from('<i',rb,64+d)[0]
        need(trim>=0,'未识别的 Logic 编排字段（71），已停止写入。')
        muted=bool(e[12]&1)
        need(muted==bool(rb[138+d]&1),'未识别的 Logic 编排字段（73），已停止写入。')
        data=[]
        part=dict(name=labs(rb),idx=j,start=st/2,span=ln/2,trim=trim,muted=muted,events=data)
        tracks[tr]['parts'].append(part)
        for i,m in enumerate(lines[:-1]):
            if m[7]>=128:
                need(m[7] in (0x89,0xa7,0xbb,0x85),'未识别的 Logic 编排字段（79），已停止写入。')
                if m[7]==0x89:
                    need(i>0 and lines[i-1][0]&240==144,'未识别的 Logic 编排字段（81），已停止写入。')
                continue
            status=m[0];tag=status&240;channel=status&15
            tick=u(m,4)-38400-trim
            if tag==144:
                ext=lines[i+1]
                need(ext[7]==0x89,'未识别的 Logic 编排字段（87），已停止写入。')
                dur=u(ext,12)
                need(dur>0 and 0<m[11]<=127 and m[12]<128,'未识别的 Logic 编排字段（89），已停止写入。')
                if tick<0<tick+dur:
                    dur+=tick;tick=0;stats["cut_notes"]+=1
                k='note'; a,b=m[12],m[11]
            elif tag==176:k='cc';a,b=m[12],m[11];dur=0
            elif tag==224:
                k='pitch_bend';a,b=m[12],m[11];dur=0
                need(a==((u(m,8)>>17)&127),'未识别的 Logic 编排字段（96），已停止写入。')
            elif tag==192:k='program';a,b=m[11],0;dur=0
            elif status==0x51:
                stats['other_0x51']+=1
                continue
            else:raise ValueError((j,i,status))
            stats['raw_'+k]+=1
            need(len(data)<250000,'未识别的 Logic 编排字段（103），已停止写入。')
            if not 0<=tick<ln:
                stats['outside_'+k]+=1
                continue
            if dur and tick+dur>ln:
                dur=ln-tick;stats['cut_notes']+=1
            need(0<=a<=127 and 0<=b<=127 and 0<=channel<16,'未识别的 Logic 编排字段（109），已停止写入。')
            data.append((tick/2,k,channel,a,b,dur/2))
            stats['visible_'+k]+=1; stats[('muted_' if muted else 'on_')+k]+=1
        data.sort(key=lambda x:x[0])
        stats['part_muted' if muted else 'part_on']+=1
        if not data:stats['empty_after_crop']+=1
    import soundfile as sf
    media={}
    used={u(e,44) for e in evs if e[0]==36}
    for _,b in getrecs(b'lFuA'):
        idx=u(b,8)>>16
        if idx not in used:continue
        n=int.from_bytes(b[44:46],'little')
        fn=b[46:46+n*2].decode('utf-16le')
        need(idx not in media and n and not any(x in fn for x in '/\\:\0') and fn not in ('.','..'),'Invalid local media reference')
        src=pr/'Media'/'Audio Files'/fn
        need(not any(lp.link(x) for x in [src,src.parent,src.parent.parent]) and src.resolve().is_relative_to(pr.resolve())
             and src.is_file(),'请在 Logic 中将音频收集到工程包 Media/Audio Files 后重试。')
        info=sf.info(str(src))
        need(info.channels in (1,2) and info.samplerate in (44100,48000,88200,96000,192000)
             and info.format in ('AIFF','WAV','WAVEX') and info.subtype in ('PCM_16','PCM_24','FLOAT','PCM_32'),'Unsupported media format')
        media[idx]=dict(path=src,info=info,regions=[])
    for _,b in getrecs(b'gRuA'):
        idx=u(b,8)>>16
        if idx in media:
            media[idx]['regions'].append((labs(b,110),struct.unpack_from('<Q',b,42)[0],struct.unpack_from('<Q',b,58)[0],b[36]))
    for e in evs:
        if e[0]!=36:continue
        track=tracks[e[20]]
        key=u(e,44)
        src=media[key]
        name,offset,count,marker=src['regions'][u(e,40)]
        rate=src['info'].samplerate
        start=u(e,4)-34560
        need(not track['parts'] and count and offset+count<=src['info'].frames and marker==1 and start>=0
             and e[12] in (0,1),'Unsupported audio region, offset or alternate take')
        track['audio'].append(dict(key=key,name=name,offset=offset/rate,duration=count/rate,start=sec(start),enabled=not e[12]))
    stats.update(midi_parts=len(regions),audio_events=sum(len(t['audio']) for t in tracks.values()),
                 tempo_points=len(tempi),meter_points=len(meters),anchor_max_ms=max(anchor_err)*1000)
    need(evs and sum(stats['visible_'+k] for k in ('cc','note','program','pitch_bend'))<=250000,'Empty or oversized Logic arrangement')
    return list(tracks.values()),[(t/2,b) for t,b in tempi],[(x//2,n,d) for x,n,d in meters],dict(stats),media

def summary(p,arr):
    from migration import digest,outputs
    tracks,tempo,meter,stats,_=arr
    audio=sum(bool(t['audio']) for t in tracks)
    notes=sum(bool(t['parts']) for t in tracks)
    return dict(source_sha256=digest(p),bpm=tempo[0][1],midi_tracks=notes,audio_tracks=audio,empty_tracks=len(tracks)-audio-notes,
                midi_notes=stats.get('visible_note',0),midi_cc=stats.get('visible_cc',0),
                midi_bends=stats.get('visible_pitch_bend',0),audio_events=stats['audio_events'],
                logic_arrangement=stats,tracks=[t['name'] for t in tracks],outputs=outputs('.logicx'),
                warnings=['复杂 Logic 编排的原始速度图、变拍和区域仅对 CPR / NPR 有效。其他格式走基础转换。'])

def copy_audio(src,new):
    import soundfile as sf
    import numpy as np
    start=src.stat()
    def blocks(f):
        while f.tell()<f.frames:
            x=f.read(min(65536,f.frames-f.tell()),dtype='float32' if f.subtype=='FLOAT' else 'int32',always_2d=True)
            need(len(x) and np.isfinite(x).all(),'Invalid source audio')
            yield x
    with sf.SoundFile(str(src)) as f:
        with sf.SoundFile(str(new),'x',f.samplerate,f.channels,subtype=f.subtype) as dest:
            for block in blocks(f):dest.write(block)
        f.seek(0)
        with sf.SoundFile(str(new)) as test:
            need(f.frames==test.frames and f.samplerate==test.samplerate and f.channels==test.channels and
                 all(np.array_equal(x,y) for x,y in zip(blocks(f),blocks(test))),'PCM verification failed')
    end=src.stat()
    need(start.st_size==end.st_size and start.st_mtime_ns==end.st_mtime_ns,'Source media changed')

def convert(p,parent,target,log,original,arr):
    from migration import VERSION,digest
    import rich_native
    tracks,tempos,meters,stats,media=arr
    source=summary(p,arr)
    need(source['source_sha256']==original,'Source has changed')
    parent.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='QQ Daddy - '+target.upper()+' - ',dir=parent))
    converted={}
    if media:(folder/'Audio').mkdir()
    for i,(k,f) in enumerate(media.items(),1):
        new=folder/'Audio'/('Audio-%04d.wav'%i)
        copy_audio(f['path'],new)
        converted[k]=str(new)
    for t in tracks:
        t['type']='midi' if not t['audio'] else 'audio'
        for ev in t['audio']:ev['path']=converted[ev['key']]
        if t['audio']:t['events']=t['audio']
    log('正在写入速度图、拍号和分片，并回读逐条核对…')
    warnings=['已保留区域静音、音符、CC、弯音、程序切换及可识别的音频。请在宿主中核对轨道静音和独奏、乐器及外部路由。',
              '未还原轨道堆栈、设备、混音及私有事件，空轨按 MIDI 轨创建。']
    if stats.get('other_0x51'):warnings.append('未识别的 0x51 记录已跳过，共 '+str(stats['other_0x51'])+' 条。')
    dest=folder/('Project.'+target)
    verified=rich_native.write(dest,tracks,tempos[0][1],warnings.append,tempos,meters)
    need(digest(p)==original,'Logic project changed')
    count={k:v for k,v in source.items() if k in ('audio_events','midi_notes','midi_cc','midi_bends','midi_tracks','audio_tracks','empty_tracks')}
    result=dict(**count,**verified,version=VERSION,source=str(p),source_sha256=original,format=target,status='partial',partial=True,
                experimental=True,readback_verified=True,host_open_verified=False,source_counts=count,
                output_directory=str(folder),project=str(dest),output_sha256=digest(dest),bpm=tempos[0][1],warnings=warnings,
                logic_arrangement=stats,pcm_verified=len(converted))
    (folder/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    (folder/'迁徙说明.txt').write_text(f"QQ Daddy {VERSION} · {target.upper()} · 核对完成\n"+'\n'.join(warnings),encoding='utf8')
    log('已回读 · '+str(dest))
    return result

def read_audio(session,source,seconds):
    """Resolve only unambiguous 80-byte placements and local PCM for the earlier writer."""
    if not source.known:return
    records=source.pd.records
    index=source.pd._arrange_audio_evsq(records)
    if index is None:return
    seq=records[index].raw[36:]
    media={}
    regions={}
    for rec in records:
        if rec.tag not in (b'lFuA',b'gRuA'):continue
        b=rec.raw
        key=u(b,8)>>16
        if rec.tag==b'lFuA':
            need(key not in media and len(b)>=46,'Ambiguous audio source')
            length=int.from_bytes(b[44:46],'little')
            media[key]=b[46:46+length*2].decode('utf-16le')
        else:regions.setdefault(key,[]).append(b)
    for row in source.rows.values():
        if row['kind']!='audio_region':continue
        try:
            off=int(row['id'].split('/')[1])*80
            e=seq[off:off+80]
            need(u(e,0)==36 and e[12]==0 and row.get('track_id'),'Muted or unknown audio region')
            key=u(e,44)
            b=regions[key][u(e,40)]
            need(len(b)>66 and b[36]==1,'Unknown audio take')
            file=media[key]
            need(file and not any(x in file for x in '/\\:\0') and file.lower().endswith(('.wav','.wave')),'External or non-WAV audio')
            path=session.path/'Media'/'Audio Files'/file
            need(not any(lp.link(p) for p in [path,path.parent,path.parent.parent]) and path.resolve().is_relative_to(session.path),
                 'External media')
            import soundfile as sf
            info=sf.info(str(path))
            a=struct.unpack_from('<Q',b,42)[0]
            n=struct.unpack_from('<Q',b,58)[0]
            need(n>0 and a+n<=info.frames,'Invalid region')
            session.audio(row['track_id'],row['track'],path,seconds(row['values']['start_tick']),a/info.samplerate,n/info.samplerate)
        except (ValueError,KeyError,IndexError,RuntimeError,OSError,struct.error):
            session.warn('Logic 有未识别的音频区或缺少工程内的 WAV，已跳过该片段。')

def transport(project,native):
    """Convert seconds from a native stepped clock back to quarter positions once."""
    from dataclasses import replace
    from daw2logic import ir
    c,meters=native
    scale=project.transport.tempo/60
    beat=lambda v:c.tick(v/scale)/480
    tracks=[]
    for t in project.tracks:
        midi=[]
        for clip in t.midi_clips:
            need(clip.start==clip.play_start==0,'Unexpected internal MIDI placement')
            notes=tuple(replace(n,time=beat(n.time),duration=beat(n.time+n.duration)-beat(n.time)) for n in clip.notes)
            midi.append(replace(clip,notes=notes,duration=beat(clip.duration)))
        audio=[]
        for clip in t.audio_clips:
            dur=beat(clip.start+clip.duration)-beat(clip.start)
            need(len(clip.warps)==2,'Unexpected internal audio map')
            audio.append(replace(clip,start=beat(clip.start),duration=dur,
                                 warps=(clip.warps[0],replace(clip.warps[-1],time=dur))))
        tracks.append(replace(t,midi_clips=tuple(midi),audio_clips=tuple(audio)))
    project.tracks=tracks
    project.transport=ir.Transport(round(60/c.rows[0][0],4),meters[0][1],meters[0][2],
        tuple(ir.TempoPoint(t/480,round(60/p,4)) for p,_,t,_ in c.rows),
        tuple(ir.MeterPoint(t/480,n,d) for t,n,d in meters))
