"""Read and cross-check Logic arrangements. Never edit a d109 file in place."""
import struct
from bisect import bisect_right
from types import SimpleNamespace
from collections import Counter
import logic_project as lp
import logic_media
need=lp.need
from logicx.projectdata import ProjectData, _u32 as u, KART_CHAN, KART_MASTER_CHAN

def u16(b,off):
    return struct.unpack_from('<H',b,off)[0]

def pcm_header(path):
    """Bounded metadata-only fallback. Do not read sample data or depend on aifc."""
    import os
    with path.open('rb') as f:
        header=f.read(12)
        if len(header)!=12:return None
        big=header[:4]==b'FORM'
        if not ((big and header[8:] in (b'AIFF',b'AIFC')) or
                (header[:4]==b'RIFF' and header[8:]==b'WAVE')):return None
        order='big' if big else 'little'
        end=8+int.from_bytes(header[4:8],order)
        if end<12 or end>os.fstat(f.fileno()).st_size:return None
        fmt=None
        payload=None
        expected=None
        for _ in range(4096):
            if f.tell()==end:break
            if f.tell()+8>end:return None
            h=f.read(8)
            if len(h)!=8:return None
            name=h[:4]
            n=int.from_bytes(h[4:],order)
            start=f.tell()
            if start+n>end:return None
            if name==(b'COMM' if big else b'fmt '):
                if fmt is not None:return None
                b=f.read(min(n,40))
                if big:
                    if len(b)<18:return None
                    ch,expected,bits,expo,sig=struct.unpack_from('>HIHHQ',b)
                    # Positive 80-bit extended integer sample rate.
                    shift=16383+63-expo
                    if not 0<=shift<64 or sig<(1<<63) or sig&((1<<shift)-1):return None
                    rate=sig>>shift
                    tag=b'NONE' if header[8:]==b'AIFF' else b[18:22]
                    if tag not in (b'NONE',b'twos',b'sowt',b'fl32',b'FL32'):return None
                    floating=tag in (b'fl32',b'FL32')
                    fmt='AIFF'
                else:
                    if len(b)<16:return None
                    code,ch,rate,byps,align,bits=struct.unpack_from('<HHIIHH',b)
                    fmt='WAV'
                    if code==65534:
                        if len(b)<40 or not 22<=u16(b,16)<=n-18 or u16(b,18) not in (0,bits):return None
                        if b[28:40]!=bytes.fromhex('00001000800000aa00389b71'):return None
                        code=u(b,24)
                        fmt='WAVEX'
                    if code not in (1,3) or ch*bits!=align*8 or byps!=rate*align:return None
                    floating=code==3
                if ch not in (1,2) or bits not in (16,24,32) or (floating and bits!=32):return None
            if name==(b'SSND' if big else b'data'):
                if payload is not None:return None
                if big:
                    if n<8:return None
                    offset,block=struct.unpack('>II',f.read(8))
                    if offset>n-8 or block:return None
                    payload=n-8-offset
                    audio_at=start+8+offset
                else:
                    payload=n
                    audio_at=start
            f.seek(start+n+(n%2 if start+n<end else 0))
        else:return None
        if not fmt or not payload or payload%(ch*(bits//8)):return None
        frames=payload//(ch*(bits//8))
        if expected is not None and frames!=expected:return None
        return SimpleNamespace(format=fmt,subtype='FLOAT' if floating else f'PCM_{bits}',
                               samplerate=rate,channels=ch,frames=frames,data_offset=audio_at,
                               sample_bytes=bits//8,big_endian=big and tag!=b'sowt')

def extended(raw,pd):
    if raw[4:6]!=b'\xd1\x09':
        return False
    sizes=Counter(len(r.raw) for r in pd.records if r.tag==b'karT' and len(r.raw)>36 and u(r.raw,8)==0x40000)
    return bool(sizes)

def probe(pr,expected=None):
    raw=lp.main_data(pr)
    if raw[4:6]!=b'\xd1\x09':return None
    pd=ProjectData.parse(raw)
    if not extended(raw,pd):return None
    if expected is not None:need(lp.digest(raw)==expected,'Logic source changed during analysis')
    return decode(pr,raw,pd)

def _shape(b):
    return (len(b)==80 and b[1]==0 and b[23]==0x89 and b[39] in (0x88,0xbc)
            and b[55]==0x8a and b[71] in (0x88,0x89))

def _scan(buf,channels,stats):
    """Use complete records only. A position is a 1-based little-endian row, not a channel."""
    end=len(buf)-16
    need(end>=0 and end%16==0 and buf[end:]==ProjectData.NOTE_QSVE_TAIL,
         'Logic 编排序列尾部或记录长度异常，无法确定区域边界。')
    events=[]
    p=0
    ordinal=0
    def bound(b):
        row=u16(b,20)
        return 1<=row<=len(channels) and u(b,16)<<16==channels[row-1]
    def edge(i):
        if i==end:return True
        b=buf[i:i+80]
        return i+80<=end and _shape(b) and b[0] in (32,36) and bound(b)
    while p<end:
        ordinal+=1
        need(ordinal<=100000,'Logic 编排记录过多。')
        b=buf[p:min(p+80,end)]
        # Only skip a framed opaque record when the following boundary also checks out.
        # Never search forward for a byte which happens to look like an event.
        size=96 if p+96<=end and buf[p+87]==0xbe else 80
        if b[0]==255:
            width=None
            if _shape(b) and edge(p+size):
                width=size
            elif not _shape(b) and p+16<end and edge(p+16):
                width=16
            if width is not None:
                stats['skipped_ff']+=1
                if stats['skipped_ff']<=32:stats.setdefault('ff_positions',[]).append(ordinal)
                p+=width
                continue
        if b[0] not in (32,36) or not _shape(b):
            reason='unknown_placement'
        elif not bound(b):
            reason='track_channel_mismatch'
        else:
            row=u16(b,20)
            if row>255:stats['high_track_placements']+=1
            if u16(b,2):stats['subtick_fields']+=1
            stats['placement_'+str(size)]+=1
            events.append((ordinal,buf[p:p+size],row))
            p+=size
            continue
        stats['blocked']=dict(reason=reason,ordinal=ordinal,offset=p,type_hex=f'0x{b[0]:02x}',
                              unscanned_bytes=end-p)
        break
    stats['placements_read']=len(events)
    return events

def guard(stats):
    if stats.get('multiple_alternatives'):raise ValueError('Logic 存在多个备选工程。请另存单一备选工程再转出。')
    if stats.get('blocked'):
        x=stats['blocked']
        raise ValueError(f"Logic 编排第 {x['ordinal']} 条（{x['type_hex']}）无法安全关联，"
                         f"仅识别此前 {stats['placements_read']} 个区域。{x['reason']}，未写入。")

def require_output(stats):
    guard(stats)
    need(not stats.get('mixed_tracks'),'Logic 同轨有 MIDI 和音频，请先在源工程副本中拆分轨道。')
    need(not stats.get('unresolved_audio') and not stats.get('unchecked_audio'),
         f"Logic 有 {stats.get('unresolved_audio',0)+stats.get('unchecked_audio',0)} 个音频区域无法核实。请检查工程包 Media/Audio Files 与片段起止范围。")
    need(stats.get('placements_read'),'没有已核实的 Logic 编排区域。')

def cautions(stats):
    out=[]
    if stats.get('unicode_media_resolved'):
        out.append(f"按 Unicode 等价的唯一文件名定位了 {stats['unicode_media_resolved']} 份包内媒体。")
    if stats.get('metadata',{}).get('status')=='conflict':
        out.append('Logic 元数据与当前编排的轨数或媒体清单不符。请确认保存版本、区域和媒体。')
    if stats.get('blocked'):
        b=stats['blocked']
        out.append(f"第 {b['ordinal']} 条位置记录 {b['type_hex']} 无法安全确认，仅显示已核实的前段。禁止转出。")
    if stats.get('skipped_ff'):out.append(f"跳过 {stats['skipped_ff']} 个有明确边界的 0xFF 非媒体候选块，内容未还原。")
    if stats.get('subtick_fields'):out.append('已分开读取区域类型与非零子拍字段。位置按 960 PPQ 整刻度处理，子拍精度待宿主核对。')
    if stats.get('cut_notes') or any(stats.get('outside_'+k) for k in ('note','cc','program','pitch_bend')):
        out.append('已按区域边界裁切，区域外的事件未转出。')
    if stats.get('zero_velocity'):out.append('零力度音符保留在静音片段中，目标力度占位为 1。')
    if stats.get('other_0x51'):out.append(f"未识别的 0x51 记录共 {stats['other_0x51']} 条，未解释为音符。")
    if stats.get('initial_tempo_extended'):out.append('首个速度点晚于工程起点。按已核实的工程固定速度补齐起始段，保留原点位置，不平移媒体。')
    if stats.get('multiple_alternatives'):out.append('只检查了备选工程 000。请在 Logic 中另存单一备选工程再转出。')
    if stats.get('mixed_tracks'):out.append('同一轨同时含音频和 MIDI，请先在 Logic 中分轨。')
    if stats.get('unresolved_audio'):out.append('存在未定位的音频文件或片段。仍可查询编排，请收集媒体后再迁徙。')
    return out

def decode(pr,raw,pd):
    try:
        arr=_decode(pr,raw,pd)
        if pr is not None and any(x.name.isdecimal() and x.name!='000' for x in (pr/'Alternatives').iterdir()):
            arr[3]['multiple_alternatives']=1
        return arr
    except (struct.error,IndexError,KeyError,OverflowError,ZeroDivisionError,TypeError) as exc:
        raise ValueError('Logic 区域关联、速度或媒体表不完整，不能安全转换。') from exc

def _decode(pr,raw,pd):
    rr=pd.records
    def getrecs(tag):
        return [(i,x.raw) for i,x in enumerate(rr) if x.tag==tag]
    def labs(b,o=52):
        try:return str(lp.label(b,o)).replace(chr(0),' ').strip()[:200] or 'Track'
        except (ValueError, IndexError, struct.error):return '?'
    def lookup(tag):
        return {u(b,8):b for i,b in getrecs(tag)}
    iv=lookup(b'ivnE')
    qs=getrecs(b'qSvE')
    ms=getrecs(b'qeSM')
    qe=lookup(b'qeSM')
    qv=lookup(b'qSvE')
    ka=[b for _,b in getrecs(b'karT') if len(b)>36 and u(b,8)==0x40000]
    need(raw[4:6]==b'\xd1\x09' and pd.serialize()==raw,'Logic ProjectData 结构未通过校验。')
    need(2<=len(ka)<=4097,'无法确认 Logic 轨道表或超过 4096 轨。')
    schema={(len(k),k[4:8]) for k in ka}
    need(len(schema)==1 and next(iter(schema)) in {(94,b'\x06\x00\x17\x00'),(94,b'\x05\x00\x17\x00'),
         (93,b'\x05\x00\x17\x00')},'未知或混合的 Logic 轨道行布局，不能安全匹配。')
    chans=[u(b,KART_CHAN) for b in ka]
    need(chans[-1]==KART_MASTER_CHAN and ka[-1][36]==3 and KART_MASTER_CHAN not in chans[:-1],
         'Logic 主输出行不唯一，无法确定编排顺序。')
    base=u(ka[0],16)>>16
    need(base in (0,1) and all(x[36]==1 and u(x,16)>>16==i+base for i,x in enumerate(ka[:-1])),
         'Logic 编排轨道顺序不连续，停止匹配。')
    ivcounts=Counter(u(b,8) for _,b in getrecs(b'ivnE'))
    need(all(ivcounts[c]==1 and u(iv[c],52)==c>>16 for c in chans),'Logic 编排通道映射缺失或不唯一。')
    tracks={i:dict(id=i,name=labs(iv[c],194),channel=c,parts=[],audio=[],
                   stack_header=bool(ka[i-1][76]&64)) for i,c in enumerate(chans[:-1],1)}
    ai=pd._arrange_audio_evsq(rr)
    need(ai is not None,'未定位 Logic 编排容器。')
    stats=Counter(track_rows=len(ka)-1,track_record_bytes=len(ka[0]))
    evs=_scan(rr[ai].raw[36:],chans[:-1],stats)
    stats['high_tracks']=len({row for _,_,row in evs if row>255})
    tempi=pd.get_tempo_map()
    meters=pd.get_meter_map()
    need(0<len(tempi)<=4096 and 0<len(meters)<=4096 and all(x%2==0 for x,_,_ in meters),
         'Logic 速度或拍号记录不完整。')
    need(tempi[0][0]>=0 and meters[0][0]==0 and all(20<=b<=360 for t,b in tempi)
         and all(a[0]<b[0] for a,b in zip(tempi,tempi[1:])),'无法确认 Logic 速度与拍号原点。')
    timeline=tempi
    stats['tempo_origin_tick']=tempi[0][0]
    if tempi[0][0]>0:
        need(len(tempi)==1 and all(u(rr[0].raw,x)==round(tempi[0][1]*10000) for x in pd.GNOS_TEMPO_RELOFFS),
             'Logic 首个速度点晚于起点且缺少一致的固定速度，不能擅自平移时间线。')
        timeline=[(0,tempi[0][1])]+tempi
        stats['initial_tempo_extended']=1
    ticks=[t for t,_ in timeline]
    origins=[0.0]
    for (a,bpm),(b,_) in zip(timeline,timeline[1:]):
        origins.append(origins[-1]+(b-a)*60/(960*bpm))
    def sec(x):
        index=bisect_right(ticks,x)-1
        return origins[index]+(x-ticks[index])*60/(960*timeline[index][1])
    rt,=[b[36:] for i,b in qs if len(b)>36 and b[6]==3 and b[36]==96]
    anchor_err=[]
    for ix,(tick,bpm) in enumerate(tempi):
        need(u(rt,32*ix+4)==38400+tick and u(rt,32*ix+16)==round(bpm*1e4),'Logic 速度图不一致。')
        ts=(u(rt,32*ix+24)-u(rt,24))/2000
        anchor_err.append(abs(sec(tick)-sec(tempi[0][0])-ts))
    need(max(anchor_err)<0.0006,'Logic 速度图与时间锚点不一致。')
    regions=[]
    for ordinal,e,track in evs:
        if e[0]!=32:continue
        need(len(regions)<20000,'Logic MIDI 区域超过安全上限。')
        cid=u(e,32)<<16
        need(cid in qe and cid in qv,f'Logic 编排第 {ordinal} 条缺少可关联的 MIDI 区域或事件序列。')
        rb=qe[cid]; block=qv[cid][36:]
        shift=(u16(rb,52)+1)//2*2-6
        regstart=u(e,4)-34560;span=u(rb,120+shift)
        regions.append((ordinal-1,e,track,cid,rb,block,shift,regstart,span))
    need(len(regions)==len(set(r[3] for r in regions)),'Logic 多个片段引用相同 MIDI 区域，需要先在宿主中转为独立片段。')
    mcount=Counter(u(b,8) for _,b in ms)
    qcount=Counter(u(b,8) for _,b in qs)
    total=0
    for j,e,tr,cid,rb,block,d,st,ln in regions:
        need(len(block)<=16*1000001,'Logic MIDI 区域块过大。')
        lines=[block[n:n+16] for n in range(0,len(block),16)]
        need(mcount[cid]==qcount[cid]==1,f'Logic 第 {j+1} 个位置，MIDI 区域或事件序列不唯一，已停止。')
        # Legacy 05 rows can carry the unassigned 0xffff field on every region.
        # Require the one-based legacy row order and the independent track/channel match too.
        backlink=u16(rb,272+d)
        legacy=base==1 and ka[tr-1][4:8]==b'\x05\x00\x17\x00' and rb[4:8]==b'\x05\x00\x17\x00'
        need(len(rb)-d==339 and u(rb,284+d)==st and (backlink==65536-tr or legacy and backlink==0xffff),
             f'Logic 第 {j+1} 个位置的片段与轨道或时间不匹配，已停止。')
        need(lines[-1]==pd.NOTE_QSVE_TAIL and len(block)%16==0 and st>=0 and ln>0,f'Logic 第 {j+1} 个位置，区域边界、长度或尾部未知，已停止。')
        trim=struct.unpack_from('<i',rb,64+d)[0]
        need(trim>=0,f'Logic 第 {j+1} 个位置，剪切偏移为负值，已停止。')
        if trim:stats['trimmed_regions']+=1
        muted=bool(e[12]&1)
        need(muted==bool(rb[138+d]&1),f'Logic 第 {j+1} 个位置，位置与区域的静音状态不一致，已停止。')
        data=[]
        part=dict(name=labs(rb),idx=j,subtick_raw=u16(e,2),start=st/2,span=ln/2,trim=trim,muted=muted,events=data)
        track=tracks[tr]
        track['parts'].append(part)
        counts=track.setdefault('_event_counts',Counter())
        numbers=track.setdefault('_cc_numbers',Counter())
        for i,m in enumerate(lines[:-1]):
            if m[7]>=128:
                need(m[7] in (0x89,0xa7,0xbb,0x85),f'Logic 第 {j+1} 个位置第 {i+1} 个数据块，遇到未知扩展块 0x{m[7]:02x}，已停止。')
                if m[7]==0x89:
                    need(i>0 and lines[i-1][0]&240==144,f'Logic 第 {j+1} 个位置第 {i+1} 个数据块，音符扩展块没有对应音符，已停止。')
                continue
            status=m[0];tag=status&240;channel=status&15
            tick=u(m,4)-38400-trim
            if tag==144:
                ext=lines[i+1]
                need(ext[7]==0x89,f'Logic 第 {j+1} 个位置第 {i+1} 个数据块，找不到配对的音符时长块，已停止。')
                dur=u(ext,12)
                need(dur>0 and m[11]<=127 and m[12]<128,f'Logic 第 {j+1} 个位置第 {i+1} 个数据块，音高、力度或时长无效，已停止。')
                if tick<0<tick+dur:
                    dur+=tick;tick=0;stats["cut_notes"]+=1
                k='note'; a,b=m[12],m[11]
            elif tag==176:k='cc';a,b=m[12],m[11];dur=0
            elif tag==224:
                k='pitch_bend';a,b=m[12],m[11];dur=0
                need(a==((u(m,8)>>17)&127),f'Logic 第 {j+1} 个位置第 {i+1} 个数据块，弯音数据不一致，已停止。')
            elif tag==192:k='program';a,b=m[11],0;dur=0
            elif status==0x51:
                stats['other_0x51']+=1
                continue
            else:raise ValueError(f'Logic 区域 {j+1} 的第 {i+1} 个 MIDI 块类型 0x{status:02x} 未知。')
            stats['raw_'+k]+=1
            need(len(data)<250000,f'Logic 第 {j+1} 个位置第 {i+1} 个数据块，单个区域事件过多，已停止。')
            if not 0<=tick<ln:
                stats['outside_'+k]+=1
                if k=='cc':track['_outside_cc']=track.get('_outside_cc',0)+1
                continue
            if dur and tick+dur>ln:
                dur=ln-tick;stats['cut_notes']+=1
            need(0<=a<=127 and 0<=b<=127 and 0<=channel<16,f'Logic 第 {j+1} 个位置第 {i+1} 个数据块，MIDI 通道或数值超出范围，已停止。')
            if k=='note' and b==0:stats['zero_velocity']+=1
            if tick%2:stats['half_tick_'+k]+=1
            total+=1
            need(total<=250000,'Logic 可见 MIDI 事件超过 250000 个。')
            counts[k]+=1
            if k=='cc':
                numbers[a]+=1
                if muted:track['_muted_cc']=track.get('_muted_cc',0)+1
            data.append((tick/2,k,channel,a,b,dur/2))
            stats['visible_'+k]+=1; stats[('muted_' if muted or k=='note' and b==0 else 'on_')+k]+=1
        data.sort(key=lambda x:x[0])
        stats['part_muted' if muted else 'part_on']+=1
        if data and all(x[1]=='cc' for x in data):stats['pure_cc_regions']+=1
        if any(x[1]=='cc' for x in data) and any(x[1]=='note' for x in data):stats['notes_with_cc_regions']+=1
        if not data:stats['empty_after_crop']+=1
    media={}
    media_cache={}
    name_keys=[]
    used={u(e,44) for _,e,_ in evs if e[0]==36}
    for _,b in getrecs(b'lFuA'):
        idx=u(b,8)>>16
        if idx not in used:continue
        n=u16(b,44)
        need(n and 46+n*2<=len(b) and idx not in media,'Invalid local media reference')
        fn=b[46:46+n*2].decode('utf-16le')
        need(not any(x in fn for x in '/\\:\0') and fn not in ('.','..'),'Invalid local media reference')
        info=None
        src=None
        name_keys.append(logic_media.normalized(fn))
        if pr is not None:
            src=logic_media.packaged_source(pr,fn,media_cache,stats)
            if src is not None and src.resolve().is_relative_to(pr.resolve()):
                try:
                    import soundfile as sf
                except (ImportError,OSError):
                    try:info=pcm_header(src)
                    except (OSError,EOFError,struct.error,ValueError):pass
                else:
                    try:info=sf.info(str(src))
                    except (OSError,RuntimeError):pass
                if info and not (info.channels in (1,2) and info.samplerate in (44100,48000,88200,96000,192000)
                   and info.format in ('AIFF','WAV','WAVEX') and info.subtype in ('PCM_16','PCM_24','FLOAT','PCM_32')):info=None
        media[idx]=dict(path=src,info=info,regions=[])
    for _,b in getrecs(b'gRuA'):
        idx=u(b,8)>>16
        if idx in media:
            media[idx]['regions'].append((labs(b,110),struct.unpack_from('<Q',b,42)[0],struct.unpack_from('<Q',b,58)[0],b[36]))
    for ordinal,e,row in evs:
        if e[0]!=36:continue
        track=tracks[row]
        key=u(e,44)
        src=media.get(key)
        index=u(e,40)
        start=u(e,4)-34560
        need(start>=0 and e[12] in (0,1),'Unsupported Logic audio start or mute flags')
        event=dict(key=key,name='Audio',idx=ordinal-1,start_tick=start,subtick_raw=u16(e,2),
                   start=sec(start),enabled=not e[12],region_index=index,media_status='unverified')
        track['audio'].append(event)
        if track['parts']:stats['mixed_tracks']=1
        if src and index<len(src['regions']):
            name,offset,count,marker=src['regions'][index]
            event.update(name=name,source_frame=offset,frames=count)
            info=src['info']
            if info and count and marker==1 and offset+count<=info.frames:
                rate=info.samplerate
                event.update(offset=offset/rate,duration=count/rate,media_status='verified',sample_rate=rate)
                continue
        if pr is None:stats['unchecked_audio']+=1
        if pr is not None:
            event['media_status']='unresolved'
            stats['unresolved_audio']+=1
    stats.update(audio_sources=len(used),midi_parts=len(regions),audio_events=sum(len(t['audio']) for t in tracks.values()),
                 tempo_points=len(tempi),meter_points=len(meters),anchor_max_ms=max(anchor_err)*1000)
    need(sum(stats['visible_'+k] for k in ('cc','note','program','pitch_bend'))<=250000,'Oversized Logic arrangement')
    # A region backlink is not a placement. Report possible unplaced MIDI on
    # otherwise unresolved rows without inventing playback, CC or hierarchy.
    placed={r[3] for r in regions}
    if not stats.get('blocked'):
        hints=Counter()
        for cid,b in qe.items():
            block=qv.get(cid)
            if (cid in placed or mcount[cid]!=1 or qcount[cid]!=1 or not block or
                    len(b)<300 or len(block)<68 or b[6]!=23 or block[6]!=23 or
                    len(block)%16!=4 or not block.endswith(pd.NOTE_QSVE_TAIL)):
                continue
            d=(u16(b,52)+1)//2*2-6
            if len(b)!=339+d or not u(b,120+d):continue
            backlink=u16(b,272+d)
            row=65536-backlink
            # 0xffff can also mean unassigned. Do not infer row 1 from it.
            if backlink==0xffff or row not in tracks or tracks[row]['parts'] or tracks[row]['audio']:continue
            if block[43]<128 and block[36]&240 in (144,176,192,224):
                hints[row]+=1
        if hints:
            stats['unplaced_midi_hints']=sum(hints.values())
            stats['unplaced_midi_rows']=sorted(hints)
    stats['metadata']=logic_media.metadata(pr,len(tracks),name_keys)
    from logic_audit import classify
    classify(tracks.values(),stats)
    return list(tracks.values()),[(t/2,b) for t,b in timeline],[(x//2,n,d) for x,n,d in meters],dict(stats),media

def gaps(stats):
    return sum(int(bool(stats.get(k))) if k=='blocked' else stats.get(k,0) for k in
               ('blocked','unresolved_audio','other_0x51','skipped_ff','unchecked_audio','multiple_alternatives'))

def readiness(stats):
    return (not any(stats.get(k) for k in ('blocked','unresolved_audio','mixed_tracks','unchecked_audio','multiple_alternatives'))
            and bool(stats.get('placements_read')))

def populate(session,arr):
    tracks,tempo,meters,stats,_=arr
    session.arrangement=arr
    session.warnings.extend(cautions(stats))
    for i,(t,n,d) in enumerate(meters):
        session.add(f'meter/{i}','meter','',dict(start_tick=int(t*2),numerator=n,denominator=d),[])
    for tr in tracks:
        row=tr['id'];tid=f"track/{row}/{tr['channel']:x}";name=tr['name']
        session.add(tid,'track',name,dict(name=name,arrange_row=row,stack_header=tr['stack_header'],**tr['coverage']),[],track_id=tid)
        for part in tr['parts']:
            rid=f"region/{part['idx']}"
            start=int(part['start']*2)
            session.add(rid,'region',name,dict(name=part['name'],start_tick=start,duration_ticks=int(part['span']*2),
                source_offset_tick=part['trim'],muted=part['muted'],subtick_raw=part['subtick_raw']),[],
                track_id=tid,editable_notes=False)
            for n,(tick,k,ch,a,b,dur) in enumerate(part['events']):
                values=dict(start_tick=start+int(tick*2),channel=ch+1,muted=part['muted'])
                if k=='note':
                    values.update(pitch=a,velocity=b,duration_ticks=int(dur*2))
                    if not b:values['muted']=True
                elif k=='cc':values.update(controller=a,value=b)
                elif k=='program':values.update(program=a)
                else:values.update(bend=a+(b<<7)-8192)
                session.add(f'{rid}/{k}/{n}',k,name,values,[],track_id=tid,region_id=rid)
        for ev in tr['audio']:
            values={k:v for k,v in ev.items() if k in ('name','start_tick','frames','sample_rate','media_status',
                                                    'source_frame','region_index','subtick_raw')}
            values.update(muted=not ev['enabled'],start_seconds=ev['start'])
            session.add(f"audio/{ev['idx']}",'audio_region',name,values,[],track_id=tid)

