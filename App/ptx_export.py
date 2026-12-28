"""Experimental audio-only PTX output. No running DAW, AAF or private donor session."""
import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import struct
import uuid

import numpy as np
import soundfile as sf

from convert_project import VERSION, sha
from migration_in import need
import pt_aaf as pcm
from ptxformatwriter import body_synth as bs, writer as W
import ptx_timeline as reader

RATE = pcm.RATE
MAX_TRACKS = 64
MAX_EVENTS = 1500
REFERENCE = 'https://github.com/jonkubis/PTXFormatWriter/tree/8f0fca9171213ae968a0c7580af3910f28fcb792'


def _chunk(key, body):
    return key + struct.pack('<I',len(body)) + body + bytes(len(body)%2)


def _header(frames, at, identity):
    # Broadcast Wave v1 + Pro Tools material ID. All metadata is generated here.
    umid=bytes.fromhex('060a2b340101010501010f2013000000')+identity
    material=b'\x2a'+identity[:4]+b'\xef'+identity[5:6]+b'\x80'
    bext=bytearray(602)
    bext[256:264]=b'QQ Daddy'
    bext[288:320]=identity.hex().encode('ascii')
    bext[320:338]=datetime.datetime.now().strftime('%Y-%m-%d%H:%M:%S').encode('ascii')
    struct.pack_into('<QH',bext,338,at,1)
    bext[348:380]=umid
    tag=bytearray(24)
    tag[4]=42
    tag[7:15]=material
    tag[15:17]=identity[8:10]
    fmt=struct.pack('<HHIIHH',1,2,RATE,RATE*6,6,24)
    body=b'WAVE'+_chunk(b'fmt ',fmt)+_chunk(b'bext',bext)+_chunk(b'umid',tag)
    size=frames*6
    need(0<size<2**32-len(body)-8,'单个片段超过 WAV 容量，请先分段。')
    return b'RIFF'+struct.pack('<I',len(body)+8+size)+body+b'data'+struct.pack('<I',size)


def _blocks(e, pan, db):
    # Keep overlaps on separate lanes. Render the same trim, pan and fades as Project.aaf.
    channels=np.array(pcm.stereo_factors(e['channels'],pan))*pcm.scalar(db)
    pos=0
    for data in pcm.samples(e):
        if e['channels']==1:
            data=np.repeat(data,2,axis=1)
        signal=data*channels
        if e['fi'] or e['fo']:
            signal*=pcm.fade_curve(e,pos,len(signal))[:,None]
        need(np.isfinite(signal).all(),'PTX 音频含无效采样。')
        yield signal
        pos+=len(signal)
    need(pos==e['n'],'PTX 音频长度不一致。')


def _write_wave(path,e,t,master,fader):
    # Store the actual rounded fader in PT, including headroom needed by printed clip gains.
    level=t['db']+master+e['clip_db']-fader
    with path.open('xb') as f:
        f.write(_header(e['n'],e['at'],uuid.uuid4().bytes))
        for signal in _blocks(e,t['pan'],level):
            need(np.max(np.abs(signal))<=1.0000000001,'PTX 增益超出 PCM24 余量。')
            f.write(pcm.encode(signal))
    info=sf.info(path)
    need(info.frames==e['n'] and info.channels==2 and info.subtype=='PCM_24' and info.samplerate==RATE,
         'PTX WAV 回读校验失败。')


def _fader(t,master):
    # Preserve the source fader if samples fit. Raise it in 0.1 dB steps only when necessary.
    value=round(t['db']*10)/10
    required=value
    for e in t['events']:
        level=master+t['db']+e['clip_db']
        peak=max(float(np.max(np.abs(x))) for x in _blocks(e,t['pan'],level))
        if peak>0:
            required=max(required,math.ceil(200*math.log10(peak)-1e-10)/10)
    need(-144.<required<=12.,'轨道 '+t['name']+' 需要超过 PTX 推子范围的补偿，请先降低片段增益。')
    return required


def _scaffold(n):
    data=bs.synthesize_stereo_inline(max(8,n))
    for k in range(8,n,-1):
        data=bs.remove_track(data,f'Audio {k}')
    # Patch only the measured, explicitly typed fields on our own fixed scaffold, before
    # any user strings or variable-length conductor records have been inserted.
    fields={0x1028:(11,'<I'),0x2718:(260,'<d'),0x2028:(94,'<d'),0x204b:(15,'<I'),0x2701:(17,'<I')}
    out=bytearray(data)
    for ref in W.top_level_refs(data):
        key=ref.block.content_type
        if key not in fields:continue
        offset,fmt=fields.pop(key)
        need(struct.unpack_from(fmt,ref.data,offset)[0]==44100,'PTX 模板的采样率记录发生变化。')
        struct.pack_into(fmt,out,ref.start+offset,RATE)
    need(not fields,'PTX 模板缺少采样率记录。')
    data=bytes(out).replace(b'jonkubis',b'QQ-Daddy')
    data=data.replace(b'lots of stereo tracks',b'QQ Daddy Audio Export')
    data=data.replace(b'7 stereo tracks.ptx',b'QQ-Audio-Source.ptx')
    return bs.set_session_name(data,'Project')


def _rate_descriptors(data,count):
    # The 0x1001 file description stores its own sample rate, even with a 48k session.
    out=bytearray(data)
    top=next(r for r in W.top_level_refs(data) if r.block.content_type==0x1004)
    desc=[b for b in top.block.child if b.content_type==0x1003]
    need(len(desc)==count,'PTX 音频描述与片段数不一致。')
    for b in desc:
        child=next(c for c in b.child if c.content_type==0x1001)
        at=child.offset+2
        need(struct.unpack_from('<IBB',data,at)==(44100,2,24),'未知 PTX 音频描述。')
        struct.pack_into('<I',out,at,RATE)
    return bytes(out)


def _titles(rows):
    names=[]
    for i,t in enumerate(rows,1):
        name=re.sub(r'[\x00-\x1f\\/:*?"<>|]',' ',t['name']).strip() or 'Audio'
        # Avoid clashes with each other and with the scaffold's as-yet unrenamed defaults.
        name=name.encode('utf8')[:88].decode('utf8','ignore')
        if name.casefold() in {x.casefold() for x in names} or re.fullmatch(r'Audio \d+',name,re.I):
            name=f'{i:02} {name}'
        while name.casefold() in {x.casefold() for x in names}: name+='_'
        names.append(name)
    return names


def _media_table(folder):
    # Only retain the leaf and the drive, never a local user profile or the vendor's path.
    def string(value):
        raw=value.encode('utf8')
        return struct.pack('<I',len(raw))+raw
    def block(kind,payload):
        return struct.pack('<BHIH',90,1,len(payload)+2,kind)+payload
    disk=folder.drive.lower()+'\\' if folder.drive else 'Macintosh HD'
    root=disk if folder.drive else '/'
    path=block(0x0f3d,struct.pack('<I',1)+block(0x0f3c,string(disk)+bytes(4)+string(root)))
    tail=b'\0\xff\xff\xff\xff'+string(disk)+bytes(4)+b'\1'+bytes(4)+string(folder.name)+bytes(4)
    return path,tail,1


def _assemble(rows,tracks,names,levels,bpm,markers):
    data=_scaffold(len(rows))
    data=bs.build_audio_clips(data,tracks,media_table=_media_table(Path(tracks[0][0][0]).parent.parent))
    data=_rate_descriptors(data,sum(map(len,tracks)))
    data=bs.set_track_names(data,names)
    data=bs.set_track_volumes(data,levels)
    if bpm!=120:
        data=bs.replace_tempo_map(data,[(bpm,0)])
    if markers:
        data=bs.set_markers(data,markers)
        if len(rows)>1:data=bs.sync_marker_playlist_rows(data,1,len(rows)-1)
    data=bs.set_waveform_view(data)
    return data


def _markers(s,bpm):
    if s.path.suffix.lower()!='.acep':
        return []
    from ace_file import load_project
    d,_=load_project(s.path)
    if len(d.get('tempos',[]))!=1:
        s.warn('多段速度仅保留初始拍速。已跳过不能准确换算的标记。')
        return []
    marks=[]
    for t in d.get('markerTracks',[]):
        for m in t.get('patterns',[]):
            if m.get('timeUnit')!='tick' or not m.get('enabled',True):continue
            tick=round((m['pos']+m.get('clipPos',0))*bs.TICKS_PER_QUARTER/480)
            if 0<=tick<=bs.TICKS_PER_QUARTER*1440*bpm:
                marks.append(((m.get('name') or 'Marker')[:60],tick))
    return sorted(marks,key=lambda x:x[1])


def _verify(path,data,names,levels,tracks,rows,bpm,marks):
    # Unwrap the bytes actually written. Check fixed-width IDs and the two physical
    # lanes with QQ Daddy's reader, independently of PTXFormatWriter's clip list.
    need(reader.unpack(path)==data,'PTX 写入回读不一致。')
    need(not bs.validate(data) and not bs.validate_pt_invariants(data),'PTX 内部索引或轨道结构未通过检查。')
    files,actual,meta=reader.parse(path)
    need(meta.get('qq_daddy_export') and meta['sample_rate']==RATE and
         bs.session_bit_depth(data)==24 and meta['fixed_bpm']==bpm,'PTX 工程设置回读失败。')
    need([t[0] for t in actual]==names and [r['volume_db'][0][1] for r in meta['mix']]==levels,
         'PTX 轨道名称或推子回读失败。')
    need([(m['name'],m['tick']) for m in bs.markers(data)]==marks,'PTX 标记回读不一致。')
    desc=next(r.block for r in W.top_level_refs(data) if r.block.content_type==0x1004)
    header=[next(c for c in b.child if c.content_type==0x1001) for b in desc.child if b.content_type==0x1003]
    need(len(files)==len(header)==sum(map(len,tracks)),'PTX 文件数不一致。')
    fid=0
    for (_,channels),items,t in zip(actual,tracks,rows):
        need(len(channels)==2 and all(len(c)==len(items) for c in channels),'PTX 左右声道数量不一致。')
        for j,((source,at,clip),event) in enumerate(zip(items,t['events'])):
            p=Path(source)
            frames,uid,_=bs.wav_clip_identity(p)
            b=header[fid]
            need(files[fid]==p.name and p.parent==path.parent/'Audio Files' and frames==event['n'] and
                 struct.unpack_from('<IBBI',data,b.offset+2)==(RATE,2,24,frames) and
                 data[b.offset+24:b.offset+32]==uid,'PTX 素材身份校验失败。')
            for k,lane in enumerate(channels):
                need(lane[j][:6]==(at,frames,0,fid,clip+('.L','.R')[k],2*fid+k),
                     'PTX 左右声道、长度或采样位置回读失败。')
            fid+=1


def export(s,parent,log,original):
    from migration import digest
    rows,stats=pcm.arrange(s)
    count=sum(len(t['events']) for t in rows)
    need(len(rows)<=MAX_TRACKS and count<=MAX_EVENTS,'PTX 试用支持最多 64 条音轨和 1500 个片段。')
    need(all(e['n']*6<2**32-4096 for t in rows for e in t['events']),'单个 PTX 片段超过 WAV 容量。')
    parent.mkdir(parents=True,exist_ok=True)
    need(shutil.disk_usage(parent).free>sum(e['n']*6+4096 for t in rows for e in t['events'])+8*1024**2,
         '没有足够空间写入 PTX 工程和音频。')
    root=parent/('QQ Daddy - PTX - '+uuid.uuid4().hex[:8])
    root.mkdir()
    audio=root/'Audio Files'
    audio.mkdir()
    levels=[];tracks=[];details=[]
    names=_titles(rows)
    master=getattr(s,'master',0.)
    bpm=float(s.bpm)
    if not 20<=bpm<=360:
        s.warn('来源拍速超出范围，按绝对秒位置保留音频，工程使用 120 BPM。')
        bpm=120.
    marks=_markers(s,bpm)
    s.warn('实验性 PTX · 48 kHz / 24 bit。尚未由 Pro Tools 12.5 打开验证。请完整保留 Audio Files 文件夹。')
    s.warn('每个片段为独立双声道 WAV。已读取的片段增益、淡化、声像及主输出电平写入采样，可编辑轨道推子。未迁徙 AAX、乐器、MIDI、总线和复杂自动化。')
    if marks:s.warn('ACE 范围标记保留起点。')
    for i,t in enumerate(rows,1):
        log(f'PTX · {i}/{len(rows)} · {names[i-1]}')
        level=_fader(t,master)
        levels.append(level)
        if abs(level-t['db'])>.051:s.warn(f'{names[i-1]} · 为防止素材削波，推子由 {t["db"]:g} 调至 {level:g} dB，差值已补偿至音频。')
        lane=[]
        for j,e in enumerate(t['events'],1):
            clip=f'QD{i:03d}_{j:04d}'
            path=audio/(clip+'.wav')
            _write_wave(path,e,t,master,level)
            lane.append((str(path),e['at'],clip))
            details.append(dict(file=path.name,track=i,clip=e['name'],start_sample=e['at'],frames=e['n'],
                                fade_in=e['fi'],fade_out=e['fo'],source_offset=e['skip'],source_rate=e['rate'],
                                clip_db=e['clip_db'],track_db=t['db'],fader_db=level,pan=t['pan'],master_db=master))
        tracks.append(lane)
    for p,(_,size,modified) in stats.items():
        check=p.stat()
        need((size,modified)==(check.st_size,check.st_mtime_ns),'素材已改变，请重新转换。')
    data=_assemble(rows,tracks,names,levels,bpm,marks)
    pending=root/'Project.pending'
    with pending.open('xb') as f:f.write(W.encrypt_session_data(data))
    _verify(pending,data,names,levels,tracks,rows,bpm,marks)
    need(digest(s.path)==original,'源工程已改变，请重新转换。')
    dest=root/'Project.ptx'
    result=dict(version=VERSION,source=str(s.path),source_sha256=original,format='ptx',status='complete',
                experimental=True,readback_verified=True,host_open_verified=False,ptx_profile='2024.10.2',
                output_directory=str(root),project=str(dest),output_sha256=sha(pending),sample_rate=RATE,
                audio_tracks=len(rows),audio_events=count,midi_notes=0,midi_tracks=0,markers=len(marks),
                bpm=bpm,track_names=names,faders_db=levels,warnings=s.warnings,media_folder='Audio Files')
    (root/'转换结果.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
    (root/'片段清单.json').write_text(json.dumps(details,indent=2,ensure_ascii=False),encoding='utf8')
    (root/'迁徙说明.txt').write_text(f'QQ Daddy {VERSION} · Pro Tools PTX 试用\n\n请把 Project.ptx 和 Audio Files 一起交付。'
        '打开 Project.ptx。如需重新链接，请在随附的 Audio Files 中按文件名和长度查找。\n'
        '使用 Pro Tools Studio 2024.10.2 工程结构。已核对文件内部记录，未实机打开。如果目标为 12.5，建议同时备好 AAF。\n'
        f'{len(rows)} 条音轨，{count} 个片段，{len(marks)} 个标记。固定拍速 {bpm:g} BPM。\n\n'
        +'\n'.join(s.warnings)+f'\n\nPTXFormatWriter · Jon Kubis · MIT\n{REFERENCE}\n',encoding='utf8')
    pending.rename(dest)
    for warning in s.warnings:log(warning)
    log('PTX · '+str(dest))
    return result

def source_session(path,work):
    from migration_in import Session
    ext=path.suffix.lower()
    if ext not in ('.npr','.cpr','.xml'):
        try:
            return pcm.source_session(path,work)
        except ValueError as exc:
            if str(exc).startswith('AAF 需要'):raise ValueError('PTX 需要音频片段。请先将 MIDI、乐器或歌声渲染为 WAV。') from exc
            raise
    # When a Steinberg mixer is readable, use the saved mix without opening a live DAW.
    from native_input import NativeInput
    from archive_reader import Archive
    from native_events import materialize_native_media
    s=Session(path,work)
    try:
        doc=Archive(path,static_only=True,native_output=True) if ext=='.xml' else NativeInput(path,static_only=True)
        need(not doc.errors,'未可靠读取全部混音参数。')
    except (ValueError,OSError,RuntimeError):
        s=pcm.source_session(path,work)
        s.warn('未可靠读取混音参数，PTX 仅保留可定位的音频片段。')
        return s
    s.bpm=doc.bpm
    s.master=(getattr(doc,'master',None) or {}).get('gain',0.)
    for message in doc.warnings:s.warn(message)
    if any(e.get('_native_segments') for t in doc.tracks for e in t['events']):
        materialize_native_media(doc.tracks,work/'Edits')
    for i,t in enumerate(doc.tracks):
        if t['type']!='audio' or t.get('mute'):
            if t['events']:s.warn(t['name']+' · 跳过静音轨或非音频轨。')
            continue
        for e in t['events']:
            if not e['enabled']:continue
            row=s.track(i,t['name'],'audio')
            row.update(db=t.get('source_gain_db',t['gain']),pan=t.get('pan',0.)/10)
            need(abs(row['pan'])<=1,'无效的轨道声像。')
            row['events'].append(dict(name=e['name'],path=str(pcm.media(e['path'],path.parent)),
                    start=e['start'],duration=e['duration'],offset=e['offset'],clip_db=e['gain'],
                    fadeIn=e['fade_in']['length'],fadeOut=e['fade_out']['length']))
    need(s.rows,'没有启用的音频片段，请先将乐器或歌声渲染为 WAV。')
    s.warn('保留可读的静态音量和声像，淡化按默认 S 形近似。请在目标软件复核复杂混音。')
    return s

