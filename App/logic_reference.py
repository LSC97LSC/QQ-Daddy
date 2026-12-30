"""Explicit local REFERENCE-ONLY projection. The normal transfer predicates stay strict.

The saved placement order and raw ProjectData are never changed. This is a new
view of supported material, not permission to waive an unresolved source object.
"""
import json, math
from pathlib import Path
from collections import Counter
import logic_project as lp
import logic_reader as lr
from logic_reader import u,u16
from logic_project import need

POSSIBLE=({'region_mutes'}, {'fe'}, {'prefix'}, {'initial_tempo','prefix'}, {'initial_tempo'})

class ReferenceStop(ValueError):
    """The public code is fixed in the engine. Details stay on the source computer."""
    def __init__(self,code,message):
        super().__init__(message)
        self.code=code


def keep_pairs(tracks,st,issues,unplaced):
    """The two records form one opaque link. They never enter the event writer."""
    if not unplaced and not st.get('unplaced_midi_hints'):return 'none'
    if (issues!={'initial_tempo','prefix'} or st.get('projectdata_revision')!='d009'
            or st.get('pending_prefix_types',{}).keys()!={'0x32'}):
        raise ReferenceStop('link_scope','当前编排不支持把未放置的 MIDI 线索单独保存。')
    if (not 0<len(unplaced)<=2048 or sum(len(b)+len(q) for _,_,b,q in unplaced)>16*1024**2):
        raise ReferenceStop('link_limit','未放置的 MIDI 关联记录超出核对副本的保存范围。')
    for row,key,header,seq in unplaced:
        tracks[row-1].setdefault('_unplaced_pairs',[]).append((key,header,seq))
    st['unplaced_descriptor']=st['unplaced_sequence']=len(unplaced)
    validate_pairs(tracks,st)
    return 'pair_verified'


def validate_pairs(tracks,st):
    seen=set()
    rows=[]
    for t in tracks:
        pairs=t.get('_unplaced_pairs',())
        if not pairs:continue
        rows.append(t['id'])
        for key,b,q in pairs:
            d=(u16(b,52)+1)//2*2-6 if len(b)>=54 else 0
            if (key in seen or t['parts'] or t['audio'] or t['id']<=1 or
                    len(b)!=339+d or len(q)<68 or len(q)%16!=4 or
                    b[:4]!=b'qeSM' or q[:4]!=b'qSvE' or b[6]!=23 or q[6]!=23 or
                    u(b,8)!=key or u(q,8)!=key or u16(b,272+d)!=65536-t['id'] or
                    not u(b,120+d) or q[43]>=128 or q[36]&240 not in (144,176,192,224)
                    or not q.endswith(lp.PD.NOTE_QSVE_TAIL)):
                raise ReferenceStop('link_pair','原始 MIDI 记录不成对、重复或与编排重叠。')
            seen.add(key)
    if (rows!=st.get('unplaced_midi_rows',[]) or
            any(len(seen)!=st.get(k,0) for k in ('unplaced_midi_hints','unplaced_descriptor','unplaced_sequence'))):
        raise ReferenceStop('link_count','未放置 MIDI 的记录数或行号与源编排不一致。')


def require(condition,code,message):
    if not condition:raise ReferenceStop(code,message)


def first_tempo(pd,stats,decision):
    if decision is not None:
        return decision,'confirmed'
    # Do not extrapolate the first event or assume the default tempo. Even
    # internally corroborated pre-roll is restricted to a marked reference.
    def reject(code):
        raise ReferenceStop(code,'工程头与首个时间锚点不足以核实起始速度。需要同一工程已核实的 initial_bpm。')
    rate=stats.get('anchor_units_per_second')
    if rate not in (2000,2400):reject('tempo_clock')
    g=pd.records[0].raw
    if len(g)<max(pd.GNOS_TEMPO_RELOFFS)+4:reject('tempo_header')
    slots=[u(g,i) for i in pd.GNOS_TEMPO_RELOFFS]
    if slots.count(slots[-1])<2 or not 200000<=slots[-1]<=3600000:reject('tempo_header')
    bpm=slots[-1]/10000
    seq,=[r.raw[36:] for r in pd.records if r.tag==b'qSvE' and len(r.raw)>36 and r.raw[6]==3 and r.raw[36]==96]
    events=pd.get_tempo_map()
    if len(events)<3 or events[0][0]<=0:reject('tempo_points')
    prior=0
    speed=bpm
    elapsed=0.
    for index,(tick,next_speed) in enumerate(events):
        elapsed+=(tick-prior)*60/(speed*960)
        if abs((u(seq,32*index+24)-rate*3600)-elapsed*rate)>.500001:reject('tempo_anchor')
        speed=next_speed
        prior=tick
    return bpm,'header_and_clock'

def seconds_at(tick,tempo):
    pos=0
    bpm=tempo[0][1]
    total=0.
    for at,next_bpm in tempo[1:]:
        if at>tick:break
        total+=(at-pos)*60/(480*bpm)
        pos=at
        bpm=next_bpm
    return total+(tick-pos)*60/(480*bpm)

def prepare(root,raw,digest,decisions=None,*,checks=None):
    need(lp.digest(raw)==digest,'Source changed before reference')
    pd=lp.PD.parse(raw)
    need(pd.records and pd.records[0].tag==b'gnoS' and pd.serialize()==raw and lr.extended(raw,pd),
         'Unknown arrangement in reference request')
    unplaced=[]
    arr=lr.decode(root,raw,pd,unplaced=unplaced)
    tracks,tempo,meters,st,media=arr
    issues=set(lr.output_issues(st,preserve_extras=True))
    if issues not in POSSIBLE:
        raise ReferenceStop('unsupported_scope','另有未识别的编排或媒体，不能制作核对副本。')
    try:
        empty,bpm,extras=lr.checked_review(decisions,raw)
    except ValueError as exc:
        raise ReferenceStop('facts',str(exc)) from exc
    if empty or extras or (decisions is not None and ('initial_tempo' not in issues or bpm is None)):
        raise ReferenceStop('facts','核对副本只接受与源指纹匹配的起始速度。')
    local=dict(source_sha256=digest,issues=sorted(issues),positions=[],record_count=0)
    # Inspect the clock even if an independent arrangement guard has fired.
    # Send only fixed reason codes and counts to the optional feedback report.
    checks={} if checks is None else checks
    stops=[]
    checks['placement']='complete'
    if st.get('skipped_ff'):
        checks['placement']='skipped_ff'
        stops.append(ReferenceStop('skipped_ff','另有未识别的 0xff 位置记录，不能制作核对副本。'))
    try:
        checks['unplaced']=keep_pairs(tracks,st,issues,unplaced)
    except ReferenceStop as err:
        checks['unplaced']=err.code
        stops.append(err)
    checks['initial_tempo']='not_required'
    if 'initial_tempo' in issues:
        try:
            speed,method=first_tempo(pd,st,bpm)
            checks['initial_tempo']=method
        except ReferenceStop as err:
            checks['initial_tempo']=err.code
            stops.append(err)
    if stops:raise stops[0]
    if 'initial_tempo' in issues:
        local['initial_tempo']=dict(bpm=speed,basis=method,until_tick_960=st['tempo_origin_tick'])
        tempo.insert(0,(0,speed))
        for t in tracks:
            for a in t['audio']:
                need(a['start'] is None,'Unexpected known audio position')
                a['start']=seconds_at(a['start_tick']/2,tempo)
                need(math.isfinite(a['start']) and a['start']>=0,'Invalid audio start')
    if 'region_mutes' in issues:
        pending={m['position']:m for m in st['pending_region_mutes']}
        for tr in tracks:
            for part in tr['parts']:
                if part['muted'] is not None:continue
                pos=part['idx']+1
                flags=pending.pop(pos,None)
                need(flags and flags['row']==tr['id'] and flags['placement_muted'] is True and
                     flags['region_muted'] is False,'不能确定这个静音冲突的方向。')
                # Keep every note. This is only the muted listening alternative.
                part['muted']=True
                local['positions'].append(dict(**flags,reference_muted=True,
                    active_notes=sum(e[1]=='note' and e[4]>0 for e in part['events'])))
        need(not pending and len(local['positions'])==st['mute_conflicts'],'Unmatched mute positions')
    if issues & {'prefix','fe'}:
        rr=pd.records
        body=rr[pd._arrange_audio_evsq(rr)].raw[36:]
        proof=Counter()
        entries=lr._scan(body,[tr['channel'] for tr in tracks],proof)
        indexed={i:(e,row) for i,e,row in entries}
        need(len(indexed)==st['placements_read'] and not proof.get('blocked'),'Incomplete arrangement')
    if 'fe' in issues:
        need(st.get('unresolved_fe')==st['pending_fe']==st.get('fe_positions') and
             len(st['pending_fe'])==st['framed_fe']==1,'Only one bounded continuation can be preserved')
        (i,offset),=proof['fe_frames']
        data=body[offset:offset+80]
        need(i==st['pending_fe'][0] and i-1 in indexed and i+1 in indexed and len(data)==80
             and data[0]==0xfe and data[1]!=0 and u16(data,20)==0
             and data[7::16]==bytes.fromhex('aa88888888') and all(u(data,k)==0 for k in (16,32,44)),
             '不支持这种 0xfe 结构，未生成核对副本。')
        # Zero is a valid key. Do not classify this as an empty or non-media row.
        tracks[0]['_unplaced_frames']=[(i,data)]
        local['positions'].append(dict(position=i,kind='0xfe/0xaa',previous=i-1,following=i+1,
            known_object_overlap=i in st.get('fe_reference_conflicts',[])))
        local['record_count']+=1
    if 'prefix' in issues:
        seq={u(r.raw,8):r.raw[36:] for r in rr if r.tag==b'qSvE' and len(r.raw)>=36}
        for tr in tracks:
            for part in tr['parts']:
                kind=part.get('unresolved_prefix_type')
                if not kind:continue
                i=part['idx']+1
                e,row=indexed[i]
                block=seq[u(e,32)<<16]
                head=block[:32]
                require(kind=='0x32' and row==tr['id'] and e[0]==32 and len(head)==32 and
                     head[0]==0x32 and head[7]<128 and head[23]==0x88 and not any(head[24:]) and
                     lr.unresolved_prefix([block[j:j+16] for j in range(0,len(block),16)]),
                     'prefix_shape','区域开头不是已验证边界的 0x32 + 0x88，不能制作核对副本。')
                part.setdefault('_logic_extra',[]).append(('prefix_32',1,head))
                local['positions'].append(dict(position=i,row=row,kind='0x32/0x88',
                    recognized_notes=sum(e[1]=='note' for e in part['events'])))
                local['record_count']+=1
        need(local['record_count']==st['pending_prefix_count'],'Unmatched region prefixes')
        st['prefix_32']=local['record_count']
    if unplaced:
        local['unplaced_rows']=st['unplaced_midi_rows']
        local['unplaced_pairs']=len(unplaced)
        local['record_count']+=2*len(unplaced)
    st['reference_only']=1
    st['reference_info']=local
    validate(arr,digest)
    return arr

def validate(arr,digest):
    tracks,tempos,meters,st,media=arr
    info=st.get('reference_info',{})
    issues=set(lr.output_issues(st,preserve_extras=True))
    need(st.get('reference_only')==1 and info.get('source_sha256')==digest and
         issues in POSSIBLE and sorted(issues)==info['issues'] and tempos[0][0]==0,'Bad reference scope')
    require(all(type(p['muted']) is bool for t in tracks for p in t['parts']) and
         all(a['media_status']=='verified' and a['start'] is not None for t in tracks for a in t['audio']),
         'reference_media','未完成核对副本所需的区域或媒体检查。')
    validate_pairs(tracks,st)
    need(not st.get('skipped_ff') and info.get('unplaced_rows',[])==st.get('unplaced_midi_rows',[])
         and info.get('unplaced_pairs',0)==st.get('unplaced_midi_hints',0)
         and info['record_count']==st.get('prefix_32',0)+st.get('framed_fe',0)+2*info.get('unplaced_pairs',0),
         'Missing raw record')

def check_sidecar(arr,project,digest,*,host=None):
    """Reconstruct the complete ordered companion from independently read source records."""
    tracks,_,_,st,_=arr
    expected=[]
    for t in tracks:
        for index,data in t.get('_signature_keys',()):
            expected.append(dict(row=None,placement=None,block=index,kind='signature_key',raw_hex=data.hex()))
        for key,desc,events in t.get('_unplaced_pairs',()):
            expected.extend([dict(row=t['id'],placement=None,block=None,kind=kind,source_key=key,raw_hex=data.hex())
                             for kind,data in [('unplaced_descriptor',desc),('unplaced_sequence',events)]])
        for n,data in t.get('_unplaced_frames',()):
            expected.append(dict(row=None,placement=n,block=None,kind='framed_fe',raw_hex=data.hex()))
        for p in t['parts']:
            for typ,n,data in p.get('_logic_extra',()):
                expected.append(dict(row=t['id'],placement=p['idx']+1,block=n,kind=typ,raw_hex=data.hex()))
    # Normal conversion always checks the full sequence. Only a separately
    # bound review of an older result can account for keys it never captured.
    origin=host['original'] if host else Path(project)
    version=host['version'] if host else None
    old=version in ('1.5.49','1.5.50')
    omitted=st.get('signature_key',0) if old else 0
    need(not omitted or [x['kind'] for x in expected[:omitted]]==['signature_key']*omitted,
         'Unexpected signature record order')
    records=expected[omitted:]
    f=origin.with_name('Logic附加记录.json')
    if not records and not host:return 0
    meta=host['meta'] if host else None
    if host:
        host['companion']=dict(verified=len(records),new_signature_keys=omitted,
                               status='legacy_keys_not_collected' if omitted else 'matched')
        need((not records and meta is None) or (records and type(meta) is dict),
             '原始附加记录与转换清单不一致。')
    if records:
        need(f.is_file() and not lp.link(f) and f.stat().st_size<=128*1024**2,'Missing supplement')
        payload=f.read_bytes()
        if host:
            need(meta.get('file')==f.name and type(meta.get('records')) is int and meta['records']==len(records)
                 and meta.get('applied_to_target') is False and lp.digest(payload)==meta.get('sha256'),
                 '附加记录指纹或计数与原转换清单不一致。')
            host['hashes'][f]=meta['sha256']
        actual=json.loads(payload,object_pairs_hook=unique_object)
        need(type(actual) is dict and type(actual.get('schema')) is int,'Unknown supplement schema')
        base=dict(scope='unmapped_logic_records',source_sha256=digest,applied_to_target=False,records=records)
        if actual['schema']==2:
            from product_edition import current
            need(not host or version in ('1.5.52','1.5.54'),'Unexpected supplement generator')
            base.update(schema=2,generator_version=version or current.version,
                        record_kinds=dict(Counter(x['kind'] for x in records)))
        else:
            need(actual['schema']==1 and (not host or version in ('1.5.49','1.5.50','1.5.51')),
                 'Unknown supplement schema')
            base['schema']=1
        # JSON True/1 and numbers equal in Python can be distinct source records.
        need(actual==base and all(type(item[field]) is type(val)
              for item,want in zip(actual['records'],records) for field,val in want.items())
             and actual['applied_to_target'] is False
             and all(type(v) is int for v in actual.get('record_kinds',{}).values()),
             '核对副本的原始附加记录与源文件不一致。')
    if host:
        other=Path(project).with_name(f.name)
        if other!=f and (other.exists() or other.is_symlink()):
            from logic_target import file_sha
            need(records and other.is_file() and not lp.link(other) and other.stat().st_size<=128*1024**2
                 and file_sha(other)==meta['sha256'],'另存件目录的附加记录与原始副本不一致。')
            host['hashes'][other]=meta['sha256']
        need(records or not (f.exists() or f.is_symlink()),'意外的附加记录。')
    return len(records)


def unique_object(pairs):
    result=dict(pairs)
    need(len(result)==len(pairs),'Duplicate JSON field')
    return result


def bind_resave(receipt,source_sha,target,target_sha,reference):
    '''Only for explicit read-only checks. Never follow paths embedded in a receipt.'''
    from logic_target import file_sha
    f=lp.location(str(receipt),'.json')
    need(f.name=='转换结果.json' and f.stat().st_size<=64*1024**2,'请指定原始转换结果.json。')
    raw=f.read_bytes()
    doc=json.loads(raw,object_pairs_hook=unique_object)
    fmt=target.suffix[1:].lower()
    need(type(doc) is dict and doc.get('version') in ('1.5.49','1.5.50','1.5.51','1.5.52','1.5.54')
         and doc.get('format')==fmt and doc.get('source_sha256')==source_sha
         and doc.get('readback_verified') is True and doc.get('reference_only',False) is reference
         and doc.get('status') in (('reference_only',) if reference else ('complete','partial')),
         '原转换版本、核对用途、格式或源指纹不符。')
    original=lp.location(str(f.with_name(('REVIEW-ONLY.' if reference else 'Project.')+fmt)),'.'+fmt)
    need(file_sha(original)==doc.get('output_sha256'),'原始输出指纹与本机转换清单不符。')
    need(not original.samefile(target) and file_sha(target)==target_sha,'请核实另存件和它的独立指纹。')
    info=doc['logic_transfer']
    if reference:
        need(info.get('scope')=='reference_only' and doc.get('transfer_complete') is False
             and info['reference_info']['source_sha256']==source_sha,'原始核对用途缺失。')
    first=info.get('reference_info',{}).get('initial_tempo') if reference else None
    return dict(version=doc['version'],original=original,meta=info.get('unmapped_records'),initial=first,
                hashes={f:lp.digest(raw),original:doc['output_sha256']})


def messages(st):
    out=['仅供核对。普通迁徙仍被拦截，禁止用这份副本覆盖源工程或当作已完成的迁徙。']
    info=st['reference_info']
    if st.get('signature_key'):
        out.append(f"拍号表中另有 {st['signature_key']} 处调号记录，已保留原始字节。调号没有写进目标工程，换拍另行核对。")
    if 'region_mutes' in info['issues']:
        out.append('位置标记静音，区域内部显示开启。副本暂按位置静音，全部音符保留。需要核对的位置为 '+
                   '、'.join(str(p['position']) for p in info['positions'])+'。')
    if 'fe' in info['issues']:
        out.append('位置 '+str(info['positions'][0]['position'])+' 的 0xfe/0xaa 原始块另存。它可能影响相邻区域，不能判断为空或声称已还原。')
    if 'prefix' in info['issues']:
        out.append(f"{st['prefix_32']} 处 0x32/0x88 区域开头仅保存原始字节。已写入其后能识别的事件，原有演奏效果待核对。")
    if info.get('unplaced_pairs'):
        rows='、'.join(map(str,info['unplaced_rows'][:32]))
        out.append(f"有 {info['unplaced_pairs']} 组 MIDI 仅有轨道关联，编排位置待确认。原始记录成对另存，未插入音符。请在源工程核对关联行（最多列 32 行） {rows}。")
    if 'initial_tempo' in info:
        first=info['initial_tempo']
        source='工程头和时间锚点吻合推算' if first['basis']=='header_and_clock' else '本机已核实的起始速度'
        out.append(f"起点至第 {first['until_tick_960']} tick（960 PPQ）采用 {first['bpm']} BPM，依据为{source}。须核实第一段实际速度。")
    return out
