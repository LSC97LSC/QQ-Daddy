"""PTX project adapter. All audio is local, and only selected clips enter a conversion."""
from contextlib import ExitStack
from collections import Counter
from pathlib import Path
import shutil
import unicodedata
import numpy as np
import soundfile as sf
from migration_in import label, need
from ptx_timeline import parse

LIMITS='PTX 试读 · ACE 输出支持淡化、片段增益、推子、部分声像、音量变化和标记。其他音频目标把可识别的淡化及电平写进新音频。'
ACE_LIMITS='检查重点 · ACE 淡化使用默认曲线，交叉处把相邻素材延伸至重叠范围并写入独立淡入淡出。音量变化按分贝线性插值写进新音频，不能直接编辑自动化线。'



def _norm(name):
    return unicodedata.normalize('NFC',name).casefold()


def _index(folder):
    """Only sibling media directories. Never dereference links or session-supplied paths."""
    seen={}
    for base in (folder/'Audio Files',folder/'Rendered Files',folder):
        if base.is_symlink() or not base.is_dir() or base.resolve()!=base:continue
        for i,path in enumerate(base.iterdir()):
            need(i<100000,'目录文件过多。')
            if path.suffix.lower() not in ('.wav','.wave','.aiff','.aif'):continue
            if path.is_symlink() or not path.is_file() or path.resolve().parent!=base:continue
            seen.setdefault(_norm(path.name),[]).append(path)
    return seen


def _resolve(name,files):
    if any(c in name for c in ('/', '\\', ':','\0')) or not name:return None
    choices=files.get(_norm(name),())
    if len(choices)==1:return choices[0]
    # PT sessions conventionally own their Audio Files. Do not pick a stray copy from root.
    own=[x for x in choices if x.parent.name=='Audio Files']
    return own[0] if len(own)==1 else None


def _locations(names,timeline,info,root):
    table=_index(root)
    paths=[_resolve(n,table) for n in names]
    info.update(unmatched_names=[label(n) for p,n in zip(paths,names) if not p],
                ambiguous_names=[label(n) for n in names if len(table.get(_norm(n),()))>1],
                skipped=[],tracks=[],channels_paired=0,clips=0,readable=0)
    work_points=0
    cache={}
    used={}
    plan=[]
    for track_no,(title,channels) in enumerate(timeline):
        name=label(title)
        n=len(channels)
        aligned= n==1 or (n==2 and [(x[0],x[1]) for x in channels[0]]==[(x[0],x[1]) for x in channels[1]])
        info['tracks'].append(dict(track=track_no,name=name,channels=n,clips=len(channels[0]) if aligned else sum(map(len,channels))))
        rows=zip(*channels) if aligned else ((c,) for side in channels for c in side)
        for parts in rows:
            at,duration,off,idx,title0,region,_=parts[0]
            entry=dict(track=track_no,clip=label(title0),start_sample=at,length=duration,
                       offsets=[x[2] for x in parts],region_ids=[x[5] for x in parts],
                       files=[label(names[x[3]]) for x in parts])
            info['clips']+=1
            sources=[]
            problem='' if aligned else '不同步或多声道布局'
            props=[p[-1] for p in parts]
            work_points+=sum(len(z['gain'] or []) for z in props)
            need(work_points<=4000000,'PTX 剪辑增益点数量过多。')
            entry.update(fades={key:props[0][key] for key in ('in','out') if key in props[0]},
                         clip_gain_db=[float(np.interp(part[2],*zip(*v['gain']))) if v['gain'] else 0. for part,v in zip(parts,props)],
                         clip_gain_points=[len(v['gain'] or []) for v in props],clip_flag=[v['flag'] for v in props])
            for _,_,offset,fid,part_name,_,meta in parts:
                if problem:break
                path=paths[fid]
                if not path:
                    problem='缺少同名本地 WAV / AIFF 或无法唯一定位'
                    break
                if path not in cache:
                    try:cache[path]=sf.info(str(path))
                    except (OSError,RuntimeError):cache[path]=None
                fmt=cache[path]
                if not fmt or fmt.format not in ('WAV','WAVEX','AIFF') or fmt.channels not in (1,2):
                    problem='不支持的音频编码或通道数'
                    break
                if fmt.samplerate!=info['sample_rate'] or offset+duration>fmt.frames:
                    problem=('采样率不符' if fmt.samplerate!=info['sample_rate'] else '片段超出素材长度')
                    entry.update(source_file=path.name,source_frames=fmt.frames,source_rate=fmt.samplerate,required_end=offset+duration)
                    break
                side=None
                if fmt.channels==2:
                    if part_name.lower().endswith(('.l','.r')):side=int(part_name.lower().endswith('.r'))
                    elif n==2 and parts[0][3]==parts[1][3]:side=len(sources)
                    else:
                        problem='无法确认源立体声的左右声道'
                        break
                sources.append((path,offset,side or 0))
            if problem:
                entry['reason']=problem
                info['skipped'].append(entry)
            else:
                info['readable']+=1
                if n==2:info['channels_paired']+=1
                for path,_,_ in sources:
                    if path not in used:used[path]=_stamp(path)
            plan.append((entry,sources,props))
    info['pcm_bytes']=sum(e['length']*len(legs)*3 for e,legs,_ in plan if not e.get('reason'))
    return plan,used


def _stamp(path):
    st=path.stat()
    return st.st_size,st.st_mtime_ns


def _render(dest,sources,n,sr,controls=None,printing=None):
    from ptx_ace import envelope,print_mix
    channels=2 if printing and printing[0] else len(sources)
    need(n*channels*(4 if controls else 3)<2**32-64,'单片段超出 WAV 容量。')
    with ExitStack() as stack:
        opened={}
        legs=[]
        for p,off,side in sources:
            key=(p,off)
            if key not in opened:
                a=stack.enter_context(sf.SoundFile(str(p)))
                a.seek(off)
                opened[key]=a
            legs.append((key,side))
        writer=stack.enter_context(sf.SoundFile(str(dest),'x',sr,channels,subtype='FLOAT' if controls else 'PCM_24'))
        peak=0.
        for pos in range(0,n,131072):
            frames=min(n-pos,131072)
            audio={k:h.read(frames,always_2d=True,dtype='float64') for k,h in opened.items()}
            out=np.column_stack([audio[k][:,ch] for k,ch in legs])
            need(len(out)==frames and np.isfinite(out).all() and np.max(np.abs(out))<=1.,
                 'PTX 音频数据异常或超出 24 位范围，请先在宿主导出 WAV。')
            audio=print_mix(envelope(out,pos,controls),pos,printing)
            peak=max(peak,float(np.max(np.abs(audio))))
            writer.write(audio)
        return peak


def pcm_mix(session,rate,peak):
    # All printed clips must use the same trim or relative mix levels change.
    scale=min(1.,(1.-2**-22)/max(peak,1e-12))
    trim=20*np.log10(scale)
    session.ptx['printed_edits']['headroom_db']=float(trim)
    if scale<1:
        session.warn(f'避免削波 · 整体降低 {-trim:.2f} dB，保留轨道之间的相对音量。')
    for row in session.rows.values():
        for ev in row['events']:
            src=Path(ev['path'])
            dst=src.with_name(src.stem+'-mix.wav')
            with sf.SoundFile(str(src)) as f, sf.SoundFile(str(dst),'x',rate,f.channels,subtype='PCM_24') as d:
                for chunk in f.blocks(blocksize=131072,dtype='float64'):
                    d.write(chunk*scale)
            ev['path']=str(dst)


def load(session):
    names,tracks,info=parse(session.path)
    plan,used=_locations(names,tracks,info,session.path.parent)
    session.ptx=info
    session.ptx_entries=[e for e,_,_ in plan]
    session.bpm=info['fixed_bpm'] or 120.
    target=getattr(session,'target',None)
    ace=target=='acep'
    if target:
        from ptx_ace import prepare
        prepare(plan,info,ace)
    if ace:
        stats=Counter(info['ace_edits'])
        session.warn(f"已写入 ACE · 可编辑淡入 {stats['fade_in']} 处、淡出 {stats['fade_out']} 处，含 {stats['crossfades']} 对交叉淡化。标记 {stats['markers']} 个。")
        session.warn(f"音量 · {stats['gain_references']} 个剪辑有增益记录，{stats['volume_envelopes']} 条轨有音量变化。轨道起始推子和片段基准增益可编辑，{stats['printed_clips']} 个片段的电平差异写入新 WAV。")
        session.warn(ACE_LIMITS)
        for key,title in [('unpaired_crossfades','缺邻接素材的交叉淡化'),('limited_crossfades','素材余量不足的交叉淡化'),
                          ('different_channel_fades','左右淡化不同，未套用'),('shortened_fades','淡化超出片段，已缩短'),
                          ('unread_clip_gains','未识别的剪辑增益'),('unmapped_mix_tracks','未匹配混音轨'),
                          ('unmapped_pan_tracks','未能映射的声像轨'),('unknown_mute_tracks','无法确认静音的轨道'),
                          ('clip_flags','待核对的片段状态，保留发声')]:
            if stats[key]:session.warn(f'{title} · {stats[key]}')
        session.warn('未迁徙 AAX 插件、总线和发送、变速、MIDI、动态声像及未确认的片段静音。请降低监听音量后核对。')
    elif target:
        stats=Counter(info['printed_edits'])
        session.warn(f"PTX · 写入新音频的淡入 {stats['fade_in']} 处，淡出 {stats['fade_out']} 处，含 {stats['crossfades']} 对交叉淡化。曲线按线性或等功率近似。")
        session.warn('可识别的推子、增益、音量包络、静态声像及轨道静音一并写入 WAV。请在宿主核对重叠播放。要保留可调参数请选择 ACE。')
        session.warn('未迁徙 AAX、总线、发送、变速、MIDI、动态声像及未确认的片段静音。请降低监听音量。')
    else:session.warn(LIMITS)
    if target:
        flagged=[e for e,_,_ in plan if not e.get('reason') and any(e['clip_flag'])]
        if flagged:
            session.warn('以下剪辑状态未确认，未自动静音。请对照源工程试听。')
            for e in flagged[:20]:
                sec=e['start_sample']/info['sample_rate']
                session.warn(f"{int(sec//60):02d}:{sec%60:06.3f} · {info['tracks'][e['track']]['name']} · {e['clip']}")
    if info['fade_records_unmatched']:session.warn(f"未匹配的淡化声道记录 · {info['fade_records_unmatched']}")
    if not info['fixed_bpm']:session.warn('未确认固定速度，以 120 BPM 定位音频。')

    if info['excluded_playlists']:session.warn(f"跳过 {len(info['excluded_playlists'])} 条未在混音轨列表中确认的播放列表。")
    if not info['mixer_checked']:session.warn('未能核对混音轨目录，可能含备用播放列表。')
    if info['ambiguous_names']:session.warn('存在同名素材，优先使用 Audio Files 下的唯一匹配。')
    if info['skipped']:
        session.warn(f"未迁徙 {len(info['skipped'])} 个片段。以下列出相关媒体，请在原宿主核对。")
        for e in info['skipped'][:12]:
            sec=e['start_sample']/info['sample_rate']
            session.warn(f"{int(sec//60):02d}:{sec%60:06.3f} · {e['reason']} · "+', '.join(dict.fromkeys(e['files'])))
    rate=info['sample_rate']
    dry=getattr(session,'inspect_only',False)
    logic_bytes=info['pcm_bytes']*3//4 if target=='logicx' else info['pcm_bytes']
    if logic_bytes>256*1024**2 or info['readable']>512 or rate not in (44100,48000) or len(info['tracks'])>32:
        msg='超过 Logic 迁徙范围（32 轨、512 个片段、256 MiB 音频、44.1 或 48 kHz）。请选择其他格式。'
        if target=='logicx':raise ValueError(msg)
        info['logic_available']=False
    if not dry:
        need(info['readable']>0,'没有可用的 PTX 音频。请把 Audio Files 放回原工程旁，再检查媒体。')
        total=info['pcm_bytes']
        need(total<=128*1024**3 and shutil.disk_usage(session.work).free>total*(2 if ace else 3)+(16<<20),'输出盘空间不足或音频展开量超过限制。')
    peak=0.
    for i,(e,legs,props) in enumerate(plan):
        if e.get('reason'):continue
        k=e['track']
        name=info['tracks'][k]['name']
        at,n=e['start_sample'],e['length']
        if dry:
            session.track(k,name,'audio')['events'].append(dict(start=at/rate,duration=n/rate,offset=0))
        else:
            dst=session.work/f'PT-{i:05d}.wav'
            if target:
                at=e['ace_start']
                n=e['ace_end']-at
            peak=max(peak,_render(dst,legs,n,rate,e.pop('_envelope',None),e.pop('_print',None)))
            session.audio(k,name,dst,at/rate,0.,n/rate,e['clip'])
            if ace:
                row=session.track(k,name,'audio')
                track=info['tracks'][k]
                row.update(gain=track['ace_gain'],pan=track['ace_pan'],mute=track['ace_mute'])
                row['events'][-1].update(gain=e['ace_gain'],fade_in=e['in_frames']/rate,fade_out=e['out_frames']/rate)
    if not dry and target and not ace:pcm_mix(session,rate,peak)
    need(all(_stamp(p)==sig for p,sig in used.items()),'转换期间素材发生变化，请重试。')
    need(sum(len(t['events']) for t in session.rows.values())==info['readable'],'PTX 音频写入数量不符。')


def inspect_request(q):
    from convert_project import VERSION,sha
    from migration_in import Session,outputs
    need(not set(q)-{'op','source','offset','limit'},'未知 PTX 检查字段。')
    offset,limit=q.get('offset',0),q.get('limit',30)
    need(type(offset)==type(limit)==int and 0<=offset<=1000000 and 1<=limit<=500,'PTX offset / limit 范围错误。')
    p=Path(q['source'])
    need(p.is_absolute() and not p.as_posix().startswith('//') and p.suffix.lower()=='.ptx' and
         not p.is_symlink() and p.resolve().is_file() and not p.resolve().as_posix().startswith('//'),'请选择本地 PTX 工程。')
    p=p.resolve()
    need(p.stat().st_size<=64*1024**2,'最大 PTX 文件 64 MiB。')
    original=sha(p)
    s=Session(p,p.parent)
    s.inspect_only=True
    load(s)
    need(original==sha(p),'检查期间源工程有变动，请重试。')
    return dict(version=VERSION,source_sha256=original,ptx=s.ptx,warnings=s.warnings,
                clips=s.ptx_entries[offset:offset+limit],offset=offset,
                next_offset=offset+limit if offset+limit<len(s.ptx_entries) else None,outputs=outputs('.ptx'))
