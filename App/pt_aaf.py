"""Offline interchange for Pro Tools 12.5. PCM and event boundaries are self contained.
Never write a .ptx extension. A successful readback is not a Pro Tools acceptance test.
"""
from pathlib import Path
from collections import defaultdict
from fractions import Fraction
import hashlib
import json
import math
import os
import shutil
import struct
import tempfile
import numpy as np
import soundfile as sf
import aaf2
from aaf2.auid import AUID
from convert_project import VERSION, sha
from migration_in import Session, label, need, num

RATE = 48000
BLOCK = 131072
MAX_CLIP = (2**32-64)//3
OPS = {
    'Gain': ('9d2ea894-0968-11d3-8a38-0050040ef7d2', 'Amplitude', 'e4962321-2267-11d3-8a4c-0050040ef7d2'),
    'Pan': ('9d2ea893-0968-11d3-8a38-0050040ef7d2', 'Pan', 'e4962322-2267-11d3-8a4c-0050040ef7d2'),
    'Dissolve': ('0c3bea41-fc05-11d2-8a29-0050040ef7d2', 'Level', 'e4962320-2267-11d3-8a4c-0050040ef7d2'),
}

def media(path, base):
    p=Path(path)
    need(not p.as_posix().startswith('//') and not p.is_symlink(),'不读取网络或链接媒体。')
    if not p.is_absolute():
        p=base/p
    need(not p.is_symlink() and p.is_file() and p.suffix.lower() in ('.wav','.wave','.aif','.aiff','.mp3','.flac'),
         '音频缺失或类型不支持，未交付残缺工程 · '+p.name)
    p=p.resolve(strict=True)
    need(not p.as_posix().startswith('//'),'需要本地音频。')
    return p

def scalar(db):
    db=num(db)
    need(-180<=db<=72,'音量超出可用范围')
    return 10**(db/20)

def ace_audio(s):
    """ACE durations and fade lengths are in seconds, pan is -10..10, gain in dB."""
    from ace_file import load_project
    doc,_=load_project(s.path)
    if doc.get('tempos'):s.bpm=num(doc['tempos'][0]['bpm'])
    s.frames_per_second=num(doc.get('canvas',{}).get('frameRate') or 25)
    s.master=num(doc.get('master',{}).get('gain',0))
    solo=any(t.get('solo') for t in doc['tracks'] if t.get('patterns'))
    for i,t in enumerate(doc['tracks']):
        name=label(t.get('name') or f'Track {i+1}')
        clips=t.get('patterns') or []
        if not clips:continue
        if t.get('type')!='audio':
            s.warn(name+' · 仅迁徙音频轨。歌声、乐器和 MIDI 请先渲染为音频。')
            continue
        if t.get('mute') or (solo and not t.get('solo')):
            s.warn(f'{name} · 跳过未发声轨道（静音或其他轨独奏），共 {len(clips)} 个片段。')
            continue
        for c in clips:
            if not c.get('enabled',True):
                s.warn(name+' · 跳过禁用片段。')
                continue
            need(c.get('timeUnit')=='sec',name+' · 非秒制音频，请先渲染。')
            start=num(c['pos'])+num(c.get('clipPos',0))
            off=num(c.get('clipPos',0))
            dur=num(c.get('clipDur',c['dur']))
            if start<0:
                s.warn(name+' · 工程零点前的部分已裁掉。')
                dur+=start
                off-=start
                start=0.
            if dur<=0:continue
            p=media(c['path'],s.path.parent)
            row=s.track(i,name,'audio')
            row.update(db=num(t.get('gain',0)),pan=num(t.get('pan',0))/10)
            need(abs(row['pan'])<=1,'不支持的声像值 · '+name)
            ev=dict(name=label(c.get('name') or p.stem),path=str(p),start=start,offset=off,duration=dur,
                    clip_db=num(c.get('gain',0)))
            for side in ('fadeIn','fadeOut'):
                fade=c.get(side) or {}
                ev[side]=max(0,min(dur,num(fade.get('length',0))))
                shape=fade.get('shape',{})
                if ev[side] and (shape.get('offsetX') or shape.get('offsetY') or fade.get('crossfade')):
                    s.warn(name+' · 自定义曲线或联动交叉淡化按独立 S 曲线近似。')
            if any(('automat' in k.lower() or 'envelope' in k.lower() or 'curve' in k.lower()) and v
                   for rec in (t,c,t.get('extraInfo') or {},c.get('extraInfo') or {}) for k,v in rec.items()):
                s.warn(name+' · 检测到附加自动化或包络，请先在 ACE 打印复杂曲线。')
            row['events'].append(ev)
    need(s.rows,'没有启用的音频片段。请先在 ACE 将乐器或歌声渲染成音频。')
    return s

def source_session(path,work):
    s=Session(path,work)
    if path.suffix.lower()=='.acep':return ace_audio(s)
    s.read()
    if any(t['type']!='audio' for t in s.rows.values()):s.warn('已跳过 MIDI 和未渲染乐器。')
    s.rows={k:t for k,t in s.rows.items() if t['type']=='audio'}
    need(s.rows,'AAF 需要音频片段，请先将 MIDI、歌声或乐器导出为 WAV。')
    if path.suffix.lower()!='.wav':s.warn('非 ACE 来源仅导出通用迁徙读取的片段、位置和声音素材，未读取原混音。')
    return s

def arrange(s):
    """Split intersecting clips into new lanes. Never shorten a previous event to fit."""
    result=[]
    stats={}
    for t in s.rows.values():
        lanes=[]
        for event in sorted(t['events'],key=lambda x:x['start']):
            p=Path(event['path'])
            if p not in stats:
                info=sf.info(str(p))
                need(info.channels in (1,2) and 8000<=info.samplerate<=384000,'仅支持单声道或双声道音频 · '+p.name)
                stats[p]=(info,p.stat().st_size,p.stat().st_mtime_ns)
            info=stats[p][0]
            at=round(num(event['start'])*RATE)
            dur=round((event['start']+num(event['duration']))*RATE)-at
            off=round(num(event['offset'])*info.samplerate)
            need(0<=at<=86400*RATE and 0<dur<=MAX_CLIP and 0<=off<info.frames,'音频片段时间无效 · '+p.name)
            available=round((info.frames-off)*RATE/info.samplerate)
            need(dur-available<=max(2,round(RATE/info.samplerate)),'片段超出源文件范围 · '+p.name)
            dur=min(dur,available)
            need(dur>0,'音频片段为空。')
            fade1,fade2=(round(event.get(key,0)*RATE) for key in ('fadeIn','fadeOut'))
            if fade1+fade2>dur:
                s.warn('同一片段的淡入淡出重叠，编辑版使用已打印的曲线。')
            lane=next((r for r in lanes if r['end']<=at),None)
            if lane is None:
                lane=dict(name=t['name']+(f' [{len(lanes)+1}]' if lanes else ''),events=[],end=0,
                          db=t.get('db',0.),pan=t.get('pan',0.))
                if lanes:s.warn(t['name']+' · 重叠片段已分轨，保留叠放时间。')
                lanes.append(lane)
                result.append(lane)
            lane['events'].append(dict(event,at=at,n=dur,skip=off,rate=info.samplerate,channels=info.channels,
                                       fi=fade1,fo=fade2,clip_db=event.get('clip_db',0.)))
            lane['end']=at+dur
    need(0<len(result)<=256,'需要 1 到 256 条有效双声道轨道。')
    return result,stats

def wave_header(n):
    size=3*n
    return struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',36+size+(size%2),b'WAVE',b'fmt ',16,1,1,RATE,RATE*3,3,24,b'data',size)

def operation_definitions(f):
    linear=f.create.InterpolationDef('5b6c85a4-0ede-11d3-80a9-006008143e6f','InterpolationDef_Linear','Linear')
    f.dictionary.register_def(linear)
    defs={}
    for kind,(oid,pname,pid) in OPS.items():
        p=f.create.ParameterDef(pid,'ParameterDef_'+pname,pname,'Rational')
        f.dictionary.register_def(p)
        op=f.create.OperationDef(oid,'OperationDef_MonoAudio'+kind,'Mono Audio '+kind)
        op.media_kind='sound'
        op.number_inputs=2 if kind=='Dissolve' else 1
        op['IsTimeWarp'].value=False
        op.parameters.append(p)
        f.dictionary.register_def(op)
        defs[kind]=(op,p,linear)
    return defs

def effect(f,defs,kind,length,segment=None,points=None,value=None):
    op,par,linear=defs[kind]
    group=f.create.OperationGroup(op,length,'sound')
    if segment is not None:group.segments.append(segment)
    if points is not None:
        param=f.create.VaryingValue(par,linear)
        for t,v in points:param.add_keyframe(Fraction(t),Fraction(v).limit_denominator(1000000))
    else:param=f.create.ConstantValue(par,Fraction(value).limit_denominator(1000000))
    group.parameters.append(param)
    return group

def transition(f,defs,length,incoming):
    tr=f.create.Transition('sound',length)
    tr.cutpoint=0 if incoming else length
    tr['OperationGroup'].value=effect(f,defs,'Dissolve',length,points=[(0,0),(1,1)])
    return tr

def media_pair(f,basename,event):
    n=event['n']
    for side in ('.L','.R'):
        name=basename+side
        master=f.create.MasterMob(name)
        src=f.create.SourceMob(name+'.wav')
        f.content.mobs.append(master)
        f.content.mobs.append(src)
        essence,slot=src.create_essence(RATE,'sound')
        slot['PhysicalTrackNumber'].value=1
        slot.segment.length=n
        desc=f.create.WAVEDescriptor()
        src.descriptor=desc
        desc['SampleRate'].value=RATE
        desc['Length'].value=n
        desc['ContainerFormat'].value=f.dictionary.lookup_containerdef('AAF')
        desc['Summary'].value=bytearray(wave_header(n))
        m=master.create_timeline_slot(RATE,1)
        m['PhysicalTrackNumber'].value=1
        m.segment=src.create_source_clip(1,length=n,media_kind='sound')
        stream=essence.open('w')
        stream.write(wave_header(n))
        yield master.create_source_clip(1,length=n,media_kind='sound'),stream

def samples(e):
    """Read the trimmed window in bounded chunks. Integer timeline positions always use 48 kHz."""
    resampler=None
    if e['rate']!=RATE:
        import soxr
        resampler=soxr.ResampleStream(e['rate'],RATE,e['channels'],dtype='float32',quality='HQ')
    remain=e['n']
    with sf.SoundFile(e['path']) as file:
        file.seek(e['skip'])
        count=min(file.frames-e['skip'],math.ceil(remain*e['rate']/RATE))
        while count>0 and remain:
            a=file.read(min(BLOCK,count),always_2d=True,dtype='float32')
            need(len(a)>0 and np.isfinite(a).all(),'读取音频失败或源音频有无效数据。')
            count-=len(a)
            if resampler is not None:a=resampler.resample_chunk(a,last=count==0)
            a=a[:remain]
            remain-=len(a)
            if len(a):yield a
    need(remain<=8,'重采样长度不正确。')
    if remain:yield np.zeros((remain,e['channels']),dtype=np.float32)

def stereo_factors(channels,pan):
    if channels==1:
        theta=(pan+1)*math.pi/4
        return math.cos(theta),math.sin(theta)
    return 1-max(0,pan),1+min(0,pan)

def fade_curve(e,i,count):
    x=np.arange(i,i+count,dtype=np.float64)
    gain=1.
    for length,position in ((e['fi'],x),(e['fo'],e['n']-1-x)):
        if length:
            v=np.clip(position/max(1,length-1),0.,1.)
            gain=gain*v*v*(3-2*v)
    return gain

def encode(data):
    return np.rint(np.clip(data,-1.,1.-2**-23)*(1<<23)).astype('<i4').view(np.uint8).reshape(-1,4)[:,:3].tobytes()


def write_aaf(dest,rows,s,editable,log,trim=0.):
    """Each stereo track becomes two mono tracks, always in odd left / even right order."""
    frames=max(t['end'] for t in rows)
    fps=getattr(s,'frames_per_second',25.)
    if fps not in (24,25,30):
        s.warn('时间码标尺使用 25 fps，音频按绝对秒定位，请复核帧率。')
        fps=25
    need(dest.suffix=='.partial' and not dest.exists(),'输出文件已存在。')
    report=[]
    peak=0.
    with aaf2.open(str(dest),'w',extensions=False) as f:
        f.cfb.difat_sector_start=0xfffffffe
        # Legacy readers cannot load the optional GenericCharacter type.
        # This audio-only profile never uses MCA spoken-language labels.
        meta=f.metadict
        meta.lookup_classdef('MCALabelSubDescriptor')['Properties'].pop(AUID('03010102-0315-0000-060e-2b340101010d'))
        for code in ('01100400','01100300'):
            meta['TypeDefinitions'].pop(AUID(code+'-0000-0000-060e-2b3401040101'))
        identity=f.header['IdentificationList'][0]
        identity['ProductName'].value='QQ Daddy'
        for key,ver in [('ProductVersion',VERSION),('ToolkitVersion','1.7.1')]:
            a,b,c=map(int,ver.split('.'))
            identity[key].value=dict(major=a,minor=b,tertiary=c,patchLevel=0,type='VersionReleased')
        identity['CompanyName'].value='Qing Audio'
        identity['ProductVersionString'].value=VERSION
        identity['ProductID'].value=AUID('27c41546-861b-4ce9-9ca3-bf7bb7498fdf')
        f.header['EssenceContainers'].value=[AUID('4313b571-d8ba-11d2-809b-006008143e6f')]
        defs=operation_definitions(f) if editable else None
        top=f.create.CompositionMob('QQ Daddy Edit' if editable else 'QQ Daddy Print')
        top.usage='Usage_TopLevel'
        f.content.mobs.append(top)
        for nt,t in enumerate(rows,1):
            log(('Edit' if editable else 'Print')+f" {nt}/{len(rows)} · "+t['name'])
            pair=[]
            for ch in (0,1):
                slot=top.create_sound_slot(RATE)
                slot.name=f'{nt:02d} '+t['name'][:44]+('.R' if ch else '.L')
                slot['PhysicalTrackNumber'].value=slot.slot_id
                pair.append(slot)
            cursor=tail=0
            master_db=getattr(s,'master',0.)
            fader_db=t['db']+master_db
            for ne,e in enumerate(t['events'],1):
                # Keep filenames short and fully portable even with legacy PT media storage.
                eid=f'QD{nt:03d}_{ne:04d}'
                n=e['n']
                clips,streams=zip(*media_pair(f,eid,e))
                factors=stereo_factors(e['channels'],t['pan'])
                lev=scalar(fader_db+e['clip_db']+trim)
                fi,fo=(e['fi'],e['fo']) if editable and e['fi']+e['fo']<=n else (0,0)
                write_fades=not (fi or fo)
                offset=0
                hashes=[hashlib.sha256(),hashlib.sha256()]
                for audio in samples(e):
                    gain=fade_curve(e,offset,len(audio)) if write_fades and (e['fi'] or e['fo']) else 1.
                    for ch in (0,1):
                        v=audio[:,min(ch,e['channels']-1)].astype(np.float64)*gain
                        if not editable:v*=lev*factors[ch]
                        peak=max(peak,float(np.max(np.abs(v))))
                        data=encode(v)
                        hashes[ch].update(data)
                        streams[ch].write(data)
                    offset+=len(audio)
                need(offset==n,'片段重采样长度错误。')
                for ch,slot in enumerate(pair):
                    if n%2:streams[ch].write(b'\x00')
                    seq=slot.segment.components
                    gap=e['at']-cursor+tail+fi
                    if gap:seq.append(f.create.Filler('sound',gap))
                    if fi:seq.append(transition(f,defs,fi,True))
                    clip=clips[ch]
                    if editable:
                        amp=scalar(e['clip_db'])
                        # A mono source is duplicated, so apply its pan law only once.
                        if e['channels']==1:amp*=factors[ch]
                        if abs(amp-1)>1e-9:clip=effect(f,defs,'Gain',n,clip,value=amp)
                    seq.append(clip)
                    if fo:seq.append(transition(f,defs,fo,False))
                cursor=e['at']+n
                tail=fo
                report.append(dict(id=eid,track=t['name'],name=e['name'],start_sample=e['at'],samples=n,
                                source_offset=e['offset'],clip_db=e['clip_db'],fader_db=t['db'],master_db=master_db,
                                pan=t['pan'],fade_in=e['fi']/RATE,fade_out=e['fo']/RATE,
                                pcm_sha256=[h.hexdigest() for h in hashes]))
            for ch,slot in enumerate(pair):
                seq=slot.segment
                if frames-cursor+tail:seq.components.append(f.create.Filler('sound',frames-cursor+tail))
                seq.length=frames
                need(slot.length==frames,'轨道长度不一致。')
                if editable:
                    slot.segment=f.create.Filler('sound',frames)
                    amp=scalar(fader_db)
                    v=effect(f,defs,'Gain',frames,seq,points=[(0,amp),(1,amp)])
                    # Dual-panner approximation of the stereo balance. Mono uses the printed leg gains.
                    pan=float(ch)
                    if all(e['channels']==2 for e in t['events']):
                        pan=(max(0.,t['pan']) if not ch else min(1.,1+t['pan']))
                    slot.segment=effect(f,defs,'Pan',frames,v,points=[(0,pan),(1,pan)])
        tc=top.create_timeline_slot(int(fps))
        tc.name='TC1'
        tc.segment=f.create.Timecode(int(fps),drop=False,length=math.ceil(frames*fps/RATE))
        tc.segment.start=0
        if f.cfb.difat_sector_count:f.cfb.difat[-1][-1]=0xfffffffe
    return report,peak,int(fps)

def verify_aaf(path,rows,items,editable):
    """Reopen from disk, traverse the composition, and verify each embedded channel byte for byte."""
    import aaf2.components as ac
    records={r['id']:r for r in items}
    with aaf2.open(str(path),'r') as f:
        top,=f.content.toplevel()
        slots=[s for s in top.slots if s.media_kind=='Sound']
        need(len(slots)==2*len(rows),'AAF 声道数量不一致。')
        for i,slot in enumerate(slots):
            seq=slot.segment
            if editable:
                for typ in ('Pan','Gain'):
                    need(str(seq.operation.auid)==OPS[typ][0],'AAF 推子或声像数据缺失。')
                    seq=seq.segments[0]
            events=rows[i//2]['events']
            index=0
            for _,pos,c in seq.positions():
                if isinstance(c,(ac.Filler,ac.Transition)):continue
                if isinstance(c,ac.OperationGroup):c=c.segments[0]
                need(isinstance(c,ac.SourceClip) and index<len(events),'AAF 片段结构有误。')
                e=events[index]
                index+=1
                name=f'QD{i//2+1:03d}_{index:04d}'
                need(pos==e['at'] and c.length==e['n'] and c.start==0 and c.mob.name==name+('.R' if i%2 else '.L'),
                     'AAF 位置、声道或片段长度不一致。')
                src=c.slot.segment.mob
                stream=f.content.essencedata.get(src.mob_id).open('r')
                need(stream.read(44)==wave_header(c.length),'AAF WAV 文件头不一致。')
                h=hashlib.sha256()
                count=c.length*3
                while count:
                    block=stream.read(min(count,1<<20))
                    need(block,'AAF 波形数据不完整。')
                    h.update(block)
                    count-=len(block)
                need(h.hexdigest()==records[name]['pcm_sha256'][i%2],'AAF 音频校验失败。')
            need(index==len(events),'AAF 片段遗漏。')

def export(s,parent,log,original):
    from migration import counts
    rows,stats=arrange(s)
    parent.mkdir(parents=True,exist_ok=True)
    total=sum(e['n'] for t in rows for e in t['events'])
    need(shutil.disk_usage(parent).free>total*12+(32<<20),'空间不足，请选择容量更大的输出盘。')
    folder=Path(tempfile.mkdtemp(prefix='QQ Daddy - AAF - ',dir=parent))
    s.warn('Pro Tools 12.5 试用 · 打开 Project.aaf，导入时设置奇数轨左、偶数轨右。音频已内嵌，不需要原工程。')
    s.warn('两份文件任选其一。听感版已打印静态音量、声像及淡化。编辑版请导入片段增益和音量自动化，并核对声像、淡化与推子。')
    s.warn('仅音频，按秒从零对齐。未转换插件、路由、速度图和未识别的自动化。编辑版淡化、声像法则及大增益可能与源不同，需在 Pro Tools 核验。')
    packages={}
    for editable,name in [(False,'Project.aaf'),(True,'Editable.aaf')]:
        dest=folder/name
        tmp=folder/(name+'.partial')
        trim=0.
        events,peak,fps=write_aaf(tmp,rows,s,editable,log)
        if not editable and peak>1.0000001:
            trim=-math.ceil(20*math.log10(peak)*10+1)/10
            s.warn(f'为避免削波，听感版所有片段统一调整 {trim:g} dB。')
            tmp.unlink()  # only our own unverified scratch file in a newly allocated folder
            events,peak,fps=write_aaf(tmp,rows,s,editable,log,trim)
            need(peak<=1.0000001,'峰值超限，取消输出。')
        if editable and peak>1.0000001:s.warn('浮点输入峰值超过 0 dBFS，编辑版 24 位波形可能削波。请使用听感版。')
        verify_aaf(tmp,rows,events,editable)
        packages[name]=dict(sha256=sha(tmp),peak=peak,trim_db=trim,events=events)
    for file,(_,size,mtime) in stats.items():
        st=file.stat()
        need(st.st_size==size and st.st_mtime_ns==mtime,'转换期间音频已变化。请重新转换。')
    need(sha(s.path)==original,'转换期间源工程已变化，请重试。')
    for name in packages:(folder/(name+'.partial')).rename(folder/name)
    result=dict(version=VERSION,source=str(s.path),source_sha256=original,format='aaf',status='complete',
                experimental=True,readback_verified=True,host_open_verified=False,project=str(folder/'Project.aaf'),
                output_directory=str(folder),output_sha256=packages['Project.aaf']['sha256'],aaf_files=packages,
                sample_rate=RATE,bits=24,fps=fps,mono_tracks=2*len(rows),bpm=s.bpm,
                **counts(s.rows.values()),warnings=s.warnings)
    (folder/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    (folder/'迁徙说明.txt').write_text('QQ Daddy '+VERSION+' · Pro Tools 12.5 AAF\n\n'
        'Project.aaf  推荐给接收方。48 kHz / 24 bit，立体声拆成相邻的 .L / .R。打开 AAF 后另存 .ptx。\n'
        '请勾选 Pan Odd Tracks Left/Even Tracks Right。若未自动分边，手动将 .L 全左、.R 全右。不要再叠加原推子。\n'
        'Editable.aaf  实验版。请在另一个空白会话打开，启用 Import Clip Gain 和 Import Volume Automation。\n'
        '请先降低监听电平，确认增益和推子都已还原。若只导入片段增益，可能过响。切勿同时播放两份。\n\n'
        'Open Project.aaf as a new session. Pan odd tracks left and even tracks right. Save as PTX.\n'
        'Editable.aaf is an alternative. Import clip gain and volume automation. Check levels before playback.\n\n'
        +'\n'.join(s.warnings),encoding='utf-8-sig')
    for msg in s.warnings:log(msg)
    log('已回读 · '+result['project'])
    return result

