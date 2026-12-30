"""Counts for the recognized arrangement only. Never infer missing track roles from names."""
from collections import Counter

KINDS = ('note', 'cc', 'pitch_bend', 'program')


def confirmed_folders(tracks, stats, binding, source_sha):
    """ProjectData identifies a stack header, not the end of its member list."""
    if binding is None:
        return {}
    if (type(binding) is not dict or set(binding)!={'source_sha256','ranges'} or
            binding['source_sha256']!=source_sha):
        raise ValueError('请用本次 Logic summary 的源指纹和已确认的堆栈范围。')
    ranges=binding['ranges']
    if (type(ranges) is not list or not 1<=len(ranges)<=len(tracks) or
            stats.get('blocked') or stats.get('skipped_ff') or stats.get('multiple_alternatives') or
            stats.get('metadata',{}).get('rows_match') is False):
        raise ValueError('堆栈列表为空、行数有冲突或位置记录不完整，无法核对层级。')
    ends={}
    unresolved=set(stats.get('unplaced_midi_rows',()))
    for item in ranges:
        if type(item) is not dict or set(item)!={'header_row','last_row'}:
            raise ValueError('每组只填写 header_row 和 last_row。')
        start,end=item['header_row'],item['last_row']
        if (type(start) is not int or type(end) is not int or not 1<=start<end<=len(tracks)
                or start in ends):
            raise ValueError('堆栈范围重复或超界。按源编排从 1 开始，至少包含一个子轨。')
        tr=tracks[start-1]
        if (tr['id']!=start or not tr['stack_header'] or tr['parts'] or tr['audio'] or
                start in unresolved or tr['coverage']['shared_channel']):
            raise ValueError(f'第 {start} 行没有可靠的独立堆栈标记或可能包含区域，不能改作文件夹。')
        ends[start]=end
    active=[]
    for tr in tracks:
        i=tr['id']
        while active and i>active[-1]:
            active.pop()
        if i in ends:
            if len(active)>=32 or (active and ends[i]>active[-1]):
                raise ValueError('堆栈范围交叉或嵌套过深。')
            active.append(ends[i])
        elif active and tr['stack_header']:
            raise ValueError(f'第 {i} 行有未确认的嵌套堆栈，请先核对边界。')
    return dict(sorted(ends.items()))


def review_rows(tracks, folders):
    """Produce a compact, name-free checklist. MIDI channels here are event channels."""
    pending=[]
    midi=[]
    silent=[]
    audio=[]
    for tr in tracks:
        i=tr['id']
        if i in folders:
            continue
        if not tr['audio'] and not tr['parts']:
            pending.append(i)
        if tr['parts']:
            channels=sorted({ev[2]+1 for p in tr['parts'] for ev in p['events']})
            notes=sum(1 for p in tr['parts'] if not p['muted'] for ev in p['events']
                      if ev[1]=='note' and ev[4]>0)
            midi.append(dict(row=i,channels=channels,unmuted_notes=notes))
        if tr['audio']:
            audio.append(i)
            if all(not ev['enabled'] for ev in tr['audio']):
                silent.append(i)
    return dict(placeholder_rows=pending, midi_rows=midi, audio_rows=audio,
                all_audio_regions_muted_rows=silent, output_connections_verified=False,
                folder_ranges=[dict(header_row=i,last_row=end) for i,end in folders.items()])


def export_parts(parts):
    """Retain zero-velocity notes silently without changing surrounding events."""
    result=[]
    for part in parts:
        silent=[];normal=[]
        for tick,k,ch,a,b,d in part['events']:
            if k=='note' and b==0:
                silent.append((tick,k,ch,a,1,d))
            else:normal.append((tick,k,ch,a,b,d))
        if normal or not silent:result.append(dict(part,events=normal))
        if silent:result.append(dict(part,events=silent,muted=True))
    return result

def describe(tracks, stats):
    """No labels, paths, event data, or file identifiers in this report."""
    pending = bool(stats.get('blocked') or stats.get('pending_fe') or stats.get('pending_prefix_count'))
    opaque = sum(stats.get(k, 0) for k in ('skipped_ff', 'other_0x51', 'score_chord', 'note_attachment', 'framed_fe', 'pending_prefix_count', 'unplaced_descriptor', 'unplaced_sequence', 'signature_key'))
    roles = Counter(t['coverage']['content'] for t in tracks)
    no_regions = [t for t in tracks if not (t['parts'] or t['audio'])]
    by_number = Counter()
    for t in tracks:
        by_number.update(t.get('_cc_numbers', {}))
    cc = dict(raw=stats.get('raw_cc', 0), in_regions=stats.get('visible_cc', 0),
              outside=stats.get('outside_cc', 0), muted=stats.get('muted_cc', 0),
              active=stats.get('on_cc', 0), tracks=sum(t['coverage']['cc']>0 for t in tracks),
              by_controller={str(k):by_number[k] for k in sorted(by_number)})
    if stats.get('unknown_mute_cc'):cc['mute_unknown']=stats['unknown_mute_cc']
    if (cc['raw'] != cc['in_regions']+cc['outside'] or cc['in_regions'] != cc['muted']+cc['active']+cc.get('mute_unknown',0)
            or cc['in_regions'] != sum(by_number.values())):
        raise ValueError('Logic CC 解析统计不一致，已停止。')
    cc['finding'] = ('partial_scan' if pending else
                     'identified' if cc['in_regions'] else 'outside_only' if cc['raw'] else
                     'unresolved' if opaque else 'none_detected')
    return dict(scope='recognized_arrangement_events',scan_complete=not pending,
                metadata=stats.get('metadata',dict(status='absent')),
                unplaced_midi_rows=stats.get('unplaced_midi_rows',[]),
                subtick_audio_rows=[t['id'] for t in tracks if any(p.get('subtick_raw') for p in t['audio'])],
                subtick_midi_rows=[t['id'] for t in tracks if any(p.get('subtick_raw') for p in t['parts'])],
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
        elif stats.get('blocked') or stats.get('pending_fe') or stats.get('pending_prefix_count'): kind='unscanned_or_no_region'
        else: kind='no_region'
        t['coverage']=dict(content=kind,midi_regions=len(parts),audio_regions=len(audio),
                           shared_channel=frequencies[t['channel']]>1,
                           cc_outside=t.pop('_outside_cc',0),cc_muted=t.pop('_muted_cc',0),
                           **{k:counts.get(k,0) for k in KINDS})


def reading_notes(d):
    c=d['cc']
    if c['finding']=='partial_scan':
        msg='CC 仅统计已识别的区域。还有记录未确认，不能据此判空轨。'
    elif c['finding']=='unresolved':
        msg='已识别的区域未检出 CC。另有内容未解码，不能推断原工程没有 CC。'
    elif c['finding']=='outside_only':
        msg=f"发现 {c['outside']} 个 CC 均在区域边界外，未纳入迁徙。"
    elif c['finding']=='none_detected':
        msg='已识别的 MIDI 区域未检出 CC。轨道自动化不在这项统计内。'
    else:
        msg=f"区域内有 {c['in_regions']} 个 CC，分布在 {c['tracks']} 轨，含静音区域中的 {c['muted']} 个。"
    if c.get('mute_unknown'):msg+=f"另有 {c['mute_unknown']} 个 CC 的静音状态待确认。"
    if c['finding']=='identified' and c['outside']:
        msg+=f"另有 {c['outside']} 个 CC 在区域边界外，未纳入迁徙。"
    notes=[msg]
    meta=d.get('metadata',{})
    if 'rows_match' in meta:
        notes.append(f"Logic 元数据记录 {meta['declared_rows']} 行，编排读到 {d['rows']} 行。"
                     +('两者数量相符。' if meta['rows_match'] else '数量不符，请检查源版本和轨道范围。'))
    if 'active_media_names_match' in meta:
        notes.append('元数据中的使用中音频文件名与编排清单相符。' if meta['active_media_names_match'] else
                     '使用中音频文件名与元数据清单有差异，需核对有效媒体。')
    if meta.get('status')=='unavailable':notes.append('未能独立读取 Logic 元数据，轨数和媒体清单以编排记录为准。')
    if d.get('unplaced_midi_rows'):
        notes.append('发现可能关联未放置 MIDI 数据的行号 '+'、'.join(map(str,d['unplaced_midi_rows'][:32]))+'。未把这些记录当成有效编排或自动写入。')
    n=d['no_region_count']
    if n:
        notes.append(f"{n} 轨未识别到区域，不能据此认定原轨为空。其中 {d['no_region_stack_hints']} 轨有堆栈标记，"
                     f"{d['no_region_shared_hints']} 轨共用通道，两类可能重叠。")
    for key,label in [('no_region_stack_rows','无已识别区域且带堆栈标记'),('no_region_shared_rows','无已识别区域且共用通道'),
                      ('subtick_audio_rows','音频区域位置带有未还原的子拍字段'),('subtick_midi_rows','MIDI 区域位置带有未还原的子拍字段')]:
        ids=d.get(key,[])
        if ids:notes.append(label+'的源编排行号为 '+'、'.join(map(str,ids[:32]))+('…' if len(ids)>32 else '')+'。')
    return notes


# A result is complete only within the file-level arrangement scope. Unknown
# records, known substitutions and timing limits are explicit partial reasons.
REASONS = {
    'placeholder_rows':'未识别区域的行保留为 MIDI 占位，原通道用途待确认',
    'folder_substitution':'按已确认的行范围写入普通文件夹，未重建堆栈的混音和总线路由',
    'skipped_ff':'跳过未解码的位置记录',
    'other_0x51':'0x51 记录保存在 Logic附加记录.json，未解释为音符',
    'framed_fe':'0xfe 原始记录已单独保留，未映射到目标工程',
    'prefix_32':'0x32/0x88 区域头按原位置另存，含义待确认',
    'reference_only':'只供核对，仍有影响播放的未确认项，不可当作正式迁徙',
    'review_applied':'使用与源编排指纹绑定的核对项，需要在宿主中复核',
    'score_chord':'和弦标记保存在 Logic附加记录.json，未转成目标和弦轨',
    'signature_key':'拍号表内的额外调号记录单独保留，未映射到目标工程',
    'note_attachment':'音符附加数据保存在 Logic附加记录.json，未映射到目标音符',
    'subtick_fields':'非零子拍按整刻度写入',
    'metadata_conflict':'工程元数据与编排不一致',
    'unplaced_midi_hints':'无已识别区域的行存在未放置 MIDI 关联线索',
    'cut_notes':'音符按区域边界裁切',
    'outside_events':'区域外的事件未写入',
    'zero_velocity':'零力度音符转为静音片段',
    'stack_header_hints':'检测到堆栈标记，未重建层级',
    'shared_channel_rows':'共用通道的轨道分别写入，未重建共享关系'
}
LABELS = dict(note='音符',cc='CC',pitch_bend='弯音',program='程序切换',audio='音频区域')


def audit_transfer(source,verified,pcm,review):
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
    n['folder_substitution']=len(review['folder_ranges'])
    n['stack_header_hints']=d['stack_header_hints']-n['folder_substitution']
    n['placeholder_rows']=len(review['placeholder_rows'])
    if d.get('metadata',{}).get('status')=='conflict':n['metadata_conflict']=1
    n['outside_events']=sum(stats.get('outside_'+k,0) for k in KINDS)
    reasons={k:n[k] for k in REASONS if n.get(k)}
    return dict(scope='recognized_arrangement_events',counts=counts,partial_reasons=reasons,
                review_placeholder_rows=n['placeholder_rows'],host_review=review,pcm_sources_verified=pcm,
                unsupported=['track_stack_hierarchy','instruments','plugins','mixer','routing','track_automation'],
                host_open_verified=False)


def status_text(result,lang='zh'):
    if result.get('reference_only'):
        return 'Review only' if lang=='en' else '仅供核对，禁止交付或覆盖'
    if result.get('partial'):
        return 'Partial arrangement · check report' if lang=='en' else '部分迁徙 · 请查看具体差异'
    return 'Arrangement verified · check DAW' if lang=='en' else '编排回读通过 · 待宿主核对'


def receipt(result):
    a=result['logic_transfer']
    d=result['logic_diagnostics']
    lines=[f"QQ Daddy {result['version']} · {result['format'].upper()} · {status_text(result)}",
           '仅核对识别到的编排与文件内容。尚未在宿主中打开或试听。','',
           f"共 {result['tracks']} 轨，含 MIDI 区域 {result['midi_tracks']} 轨，含音频区域 {result['audio_tracks']} 轨。"]
    if result.get('reference_only'):
        from logic_reference import messages
        lines[1:1]=messages(result['logic_arrangement'])
    lines.extend(reading_notes(d))
    review=a['host_review']
    if review['placeholder_rows']:
        rows=review['placeholder_rows']
        ids='、'.join(map(str,rows[:32]))+('…' if len(rows)>32 else '')
        lines.append(f"这些轨道按 MIDI 占位保留。源编排行号为 {ids}。")
    lines+=['','宿主打开后按源编排行号核对（不计目标的系统输入输出行）']
    for group in review['folder_ranges']:
        lines.append(f"第 {group['header_row']} 行为普通文件夹，成员到第 {group['last_row']} 行。只保留组织层级。")
    if review['midi_rows']:
        lines.append('请给有音符的 MIDI 轨分配音源并确认输出。事件通道不代表已经接通乐器。')
        for tr in review['midi_rows']:
            ch='、'.join(map(str,tr['channels'])) or '未读到'
            lines.append(f"第 {tr['row']} 行 · MIDI 通道 {ch} · 未静音区域内有效音符 {tr['unmuted_notes']} 个")
    if review['audio_rows']:
        lines.append('检查音频轨到主输出及监听设备的连接。波形可见不保证可以听见。')
    if review['all_audio_regions_muted_rows']:
        lines.append('全部音频区域在源端已静音的行号为 '+'、'.join(map(str,review['all_audio_regions_muted_rows']))+'。请保留事件静音，勿根据轨道按钮判断。')
    lines.extend(['','项目    区域内识别    目标文件回读'])
    for k,row in a['counts'].items():
        lines.append(f"{LABELS[k]}    {row['in_regions']}    {row['readback']}")
    copies=a.get('audio_copy',{})
    lines.extend([f"同采样率 PCM 相符 {copies.get('unchanged_pcm_files',result['pcm_verified'])} 份，重采样副本回读相符 {copies.get('resampled_files',0)} 份。",
                  f"目标速度点 {result['tempo_points']} 个，拍号点 {result['meter_points']} 个。"])
    if a.get('midi_parts_verified'):
        lines.append(f"已核对 {a['midi_parts_verified']} 个写出 MIDI 片段的起点、长度、偏移、静音和片段内事件。")
    if a.get('unresolved_placement_fields'):
        lines.append('未解释的子拍原值仅保存在本机转换结果的 logic_transfer.unresolved_placement_fields 中，未推测或补写。')
    if a['partial_reasons']:
        lines.extend(['','部分迁徙的具体原因'])
        lines.extend(f"- {REASONS[k]}（{v}）" for k,v in a['partial_reasons'].items())
    lines.extend(['','范围与复核建议',*result['warnings']])
    return '\n'.join(lines)+'\n'
