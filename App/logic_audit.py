"""Counts for the recognized arrangement only. Never infer missing track roles from names."""
from collections import Counter

KINDS = ('note', 'cc', 'pitch_bend', 'program')


def describe(tracks, stats):
    """No labels, paths, event data, or file identifiers in this report."""
    pending = bool(stats.get('blocked'))
    opaque = sum(stats.get(k, 0) for k in ('skipped_ff', 'other_0x51'))
    roles = Counter(t['coverage']['content'] for t in tracks)
    no_regions = [t for t in tracks if not (t['parts'] or t['audio'])]
    by_number = Counter()
    for t in tracks:
        by_number.update(t.get('_cc_numbers', {}))
    cc = dict(raw=stats.get('raw_cc', 0), in_regions=stats.get('visible_cc', 0),
              outside=stats.get('outside_cc', 0), muted=stats.get('muted_cc', 0),
              active=stats.get('on_cc', 0), tracks=sum(t['coverage']['cc']>0 for t in tracks),
              by_controller={str(k):by_number[k] for k in sorted(by_number)})
    if (cc['raw'] != cc['in_regions']+cc['outside'] or cc['in_regions'] != cc['muted']+cc['active']
            or cc['in_regions'] != sum(by_number.values())):
        raise ValueError('Logic CC 解析统计不一致，已停止。')
    cc['finding'] = ('partial_scan' if pending else
                     'identified' if cc['in_regions'] else 'outside_only' if cc['raw'] else
                     'unresolved' if opaque else 'none_detected')
    return dict(scope='recognized_arrangement_events',scan_complete=not pending,
                opaque_records=opaque,rows=len(tracks),content_counts=dict(roles),
                stack_header_hints=sum(bool(t['stack_header']) for t in tracks),
                shared_channel_rows=sum(t['coverage']['shared_channel'] for t in tracks),
                no_region_count=None if pending else len(no_regions),
                unscanned_or_no_region_rows=len(no_regions) if pending else 0,
                no_region_rows=[] if pending else [t['id'] for t in no_regions],
                no_region_stack_rows=[] if pending else [t['id'] for t in no_regions if t['stack_header']],
                no_region_shared_rows=[] if pending else [t['id'] for t in no_regions if t['coverage']['shared_channel']],
                subtick_rows=[t['id'] for t in tracks if any(p.get('subtick_raw') for p in t['parts']+t['audio'])],
                no_region_stack_hints=None if pending else sum(bool(t['stack_header']) for t in no_regions),
                no_region_shared_hints=None if pending else sum(t['coverage']['shared_channel'] for t in no_regions),
                cc=cc)


def classify(tracks, stats):
    frequencies=Counter(t['channel'] for t in tracks)
    for t in tracks:
        parts=t['parts']
        audio=t['audio']
        counts=t.pop('_event_counts', {})
        if audio and parts: kind='mixed'
        elif audio: kind='audio'
        elif parts:
            kind=('notes' if counts.get('note') else 'controls_only' if counts.get('cc') or counts.get('pitch_bend')
                  else 'program_only' if counts.get('program') else 'no_visible_events')
        elif stats.get('blocked'): kind='unscanned_or_no_region'
        else: kind='no_region'
        t['coverage']=dict(content=kind,midi_regions=len(parts),audio_regions=len(audio),
                           shared_channel=frequencies[t['channel']]>1,
                           cc_outside=t.pop('_outside_cc',0),cc_muted=t.pop('_muted_cc',0),
                           **{k:counts.get(k,0) for k in KINDS})


def reading_notes(d):
    c=d['cc']
    if c['finding']=='partial_scan':
        msg='CC 仅统计成功读取的前段。未扫描的轨道不能判空。'
    elif c['finding']=='unresolved':
        msg='已识别的区域未检出 CC。另有内容未解码，不能推断原工程没有 CC。'
    elif c['finding']=='outside_only':
        msg=f"发现 {c['outside']} 个 CC 均在区域边界外，未纳入迁徙。"
    elif c['finding']=='none_detected':
        msg='已识别的 MIDI 区域未检出 CC。轨道自动化不在这项统计内。'
    else:
        msg=f"区域内有 {c['in_regions']} 个 CC，分布在 {c['tracks']} 轨，含静音区域中的 {c['muted']} 个。"
    if c['finding']=='identified' and c['outside']:
        msg+=f"另有 {c['outside']} 个 CC 在区域边界外，未纳入迁徙。"
    notes=[msg]
    n=d['no_region_count']
    if n:
        notes.append(f"{n} 轨未识别到区域，不能据此认定原轨为空。其中 {d['no_region_stack_hints']} 轨有堆栈标记，"
                     f"{d['no_region_shared_hints']} 轨共用通道，两类可能重叠。")
    for key,label in [('no_region_stack_rows','无已识别区域且带堆栈标记'),('no_region_shared_rows','无已识别区域且共用通道'),
                      ('subtick_rows','区域位置带有未还原的子拍字段')]:
        ids=d.get(key,[])
        if ids:notes.append(label+'的源编排行号为 '+'、'.join(map(str,ids[:32]))+('…' if len(ids)>32 else '')+'。')
    return notes


# A result is complete only within the file-level arrangement scope. Unknown
# records, known substitutions and timing limits are explicit partial reasons.
REASONS = {
    'skipped_ff':'跳过未解码的位置记录',
    'other_0x51':'未解码的 MIDI 记录',
    'subtick_fields':'非零子拍按整刻度写入',
    'cut_notes':'音符按区域边界裁切',
    'outside_events':'区域外的事件未写入',
    'zero_velocity':'零力度音符转为静音片段',
    'stack_header_hints':'检测到堆栈标记，未重建层级',
    'shared_channel_rows':'共用通道的轨道分别写入，未重建共享关系'
}
LABELS = dict(note='音符',cc='CC',pitch_bend='弯音',program='程序切换',audio='音频区域')


def audit_transfer(source,verified,pcm):
    stats=source['logic_arrangement']
    d=source['logic_diagnostics']
    counts={}
    for kind in LABELS:
        visible=stats.get('visible_'+kind,0) if kind!='audio' else source['audio_events']
        actual=verified['verified_counts'].get(kind,0)
        if actual != visible:
            raise ValueError(f'Logic {LABELS[kind]} 数量与原区域不符，不能标为回读通过。')
        counts[kind]=dict(in_regions=visible,readback=actual)
    if verified['tracks']!=d['rows'] or pcm!=stats.get('audio_sources',0):
        raise ValueError('Logic 轨道或音频源数量不一致。')
    n={**stats, **d}
    n['outside_events']=sum(stats.get('outside_'+k,0) for k in KINDS)
    reasons={k:n[k] for k in REASONS if n.get(k)}
    return dict(scope='recognized_arrangement_events',counts=counts,partial_reasons=reasons,
                review_placeholder_rows=d['no_region_count'],pcm_sources_verified=pcm,
                unsupported=['track_stack_hierarchy','instruments','plugins','mixer','routing','track_automation'],
                host_open_verified=False)


def status_text(result,lang='zh'):
    if result.get('partial'):
        return 'Partial arrangement · check report' if lang=='en' else '部分迁徙 · 请查看具体差异'
    return 'Arrangement verified · check DAW' if lang=='en' else '编排回读通过 · 待宿主核对'


def receipt(result):
    a=result['logic_transfer']
    d=result['logic_diagnostics']
    lines=[f"QQ Daddy {result['version']} · {result['format'].upper()} · {status_text(result)}",
           '仅核对识别到的编排与文件内容。尚未在宿主中打开或试听。','',
           f"共 {result['tracks']} 轨，含 MIDI 区域 {result['midi_tracks']} 轨，含音频区域 {result['audio_tracks']} 轨。"]
    lines.extend(reading_notes(d))
    if d['no_region_count']:
        rows=d['no_region_rows']
        ids='、'.join(map(str,rows[:32]))+('…' if len(rows)>32 else '')
        lines.append(f"这些轨道按 MIDI 占位保留。源编排行号为 {ids}。")
    lines.extend(['','项目    区域内识别    目标文件回读'])
    for k,row in a['counts'].items():
        lines.append(f"{LABELS[k]}    {row['in_regions']}    {row['readback']}")
    lines.extend([f"音频源 PCM 核对通过 {result['pcm_verified']} 份。",
                  f"目标速度点 {result['tempo_points']} 个，拍号点 {result['meter_points']} 个。"])
    if a['partial_reasons']:
        lines.extend(['','部分迁徙的具体原因'])
        lines.extend(f"- {REASONS[k]}（{v}）" for k,v in a['partial_reasons'].items())
    lines.extend(['','范围与复核建议',*result['warnings']])
    return '\n'.join(lines)+'\n'
