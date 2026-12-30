"""Offline Logic reader check. Return only aggregate counters. Does not launch any DAW."""
import argparse,json,platform,re,subprocess,sys,tempfile,zipfile,struct,wave,plistlib
from collections import Counter
from pathlib import Path

HERE=Path(__file__).resolve().parent
KIT=HERE/'QQ Daddy Logic.pyz'
# Set by the private kit builder. Keep the public kit's --demo independent.
ORIGINAL_ONLY=False
FIELDS='track_rows track_record_bytes unplaced_midi_hints unicode_media_resolved placements_read placement_80 placement_96 skipped_ff high_track_placements high_tracks subtick_fields tempo_origin_tick initial_tempo_extended midi_parts audio_events audio_sources trimmed_regions pure_cc_regions notes_with_cc_regions part_muted zero_velocity cut_notes empty_after_crop unresolved_audio mixed_tracks multiple_alternatives other_0x51'.split()
FIELDS+=[prefix+'_'+k for prefix in ('visible','half_tick','outside','muted','raw') for k in ('note','cc','program','pitch_bend')]
KINDS='track region note cc program pitch_bend audio_region tempo meter'.split()
def aggregate(obj,names):
    return {k:obj[k] for k in names if type(obj.get(k)) is int and 0<=obj[k]<2**31}

def diagnostic(exc):
    # Never copy free-form messages, file paths, labels, preset data or tracebacks to the return ZIP.
    s=str(exc)
    info={'reason':'unrecognized'}
    for word,category in (('CLI version mismatch','cli_version_mismatch'),('CC11','cc11'),('pitch bend','pitch_bend'),
                          ('demo mismatch','fixture_counts'),('轨道行','row_layout'),('编排轨道','track_order'),('通道映射','channel_reference'),
                          ('备选','alternatives'),('共享','shared_region'),('音频','media'),('media','media'),
                          ('速度','tempo'),('拍号','meter'),('区域','region'),('轨道','track'),
                          ('MIDI','midi'),('扩展块','extension'),('ProjectData','projectdata'),
                          ('permission','permission'),('Permission','permission'),('changed','source_changed')):
        if word in s:info['reason']=category;break
    for k,pattern in (('ordinal',r'第 (\d{1,7}) (?:个位置|条)'),('block',r'第 (\d{1,7}) 个数据块')):
        m=re.search(pattern,s)
        if m:info[k]=int(m.group(1))
    m=re.search(r'0x[0-9a-fA-F]{2}\b',s)
    if m:info['type_hex']=m.group(0)
    return info

def structure(raw):
    """Locate a safe boundary for diagnostics even when a later semantic check fails."""
    import logic_project as lp
    import logic_reader as reader
    pd=lp.PD.parse(raw)
    if not reader.extended(raw,pd):return {}
    rows=[r.raw for r in pd.records if r.tag==b'karT' and len(r.raw)>36 and u32(r.raw,8)==0x40000]
    widths=Counter(len(r) for r in rows)
    info=dict(candidate_rows=len(rows),rows_93=widths[93],rows_94=widths[94])
    if len(widths)!=1 or set(widths)-{93,94} or len(rows)>4097:return info
    slots=[u32(r,reader.KART_CHAN) for r in rows]
    if not slots or slots[-1]!=reader.KART_MASTER_CHAN:return info
    index=pd._arrange_audio_evsq(pd.records)
    if index is None:return info
    stats=Counter()
    try:
        placements=reader._scan(pd.records[index].raw[36:],slots[:-1],stats)
    except Exception:return info
    info.update(aggregate(stats,FIELDS))
    info.update(midi=sum(e[0]==32 for _,e,_ in placements),audio=sum(e[0]==36 for _,e,_ in placements))
    if stats.get('blocked'):
        info['stopped_at']=stats['blocked']['ordinal']
        info['type_hex']=stats['blocked']['type_hex']
    return info

def portable_controls(work):
    """Exercise the bundled reader AND writer. This does not invoke a Steinberg CLI."""
    import logic_project as lp, logic_controls as lc
    from logic_import import ir, normalize, convert
    tracks=[dict(name='Tone',type='midi',notes=[dict(start=.25,duration=.5,channel=3,pitch=72,velocity=91)]),
            dict(name='Expression',type='midi',notes=[],
                 cc=[dict(start=.125,channel=16,controller=11,value=83)]),
            dict(name='Wheel',type='midi',notes=[],
                 bends=[dict(start=4.125,channel=2,value=12345)])]
    rows=[ir.Track('track'+str(i),t['name'],'notes','regular') for i,t in enumerate(tracks)]
    project=ir.Project(ir.Transport(120,4,4),ir.Metadata(),rows,(),work,work)
    lanes=lc.prepare(project,tracks,None)
    normalize(project)
    dst=work/'Probe.logicx'
    convert(project,dst)
    wanted=lc.inject(dst,project,lanes)
    session=lp.Session(lp.main_data(dst))
    lc.verify(session,wanted)
    check_cc11(session.report()['ppq'], [r for r in session.rows.values() if r['kind']=='cc'])
    if [(r['track'],r['values']['bend'],r['values']['channel'],r['values']['start_tick'])
        for r in session.rows.values() if r['kind']=='pitch_bend']!=[('Wheel',4153,2,7920)]:
        raise ValueError('Logic pitch bend mismatch')
    return dict(readback=True,controls_only_tracks=2,cc11=1,pitch_bend=1,notes=1)


def check_cc11(ppq,items):
    if len(items)!=1:raise ValueError('Expected one independent CC11')
    r=items[0]
    v=r['values']
    if (r['track'],v['start_tick']/ppq,v['channel'],v['controller'],v['value'])!=('Expression',.25,16,11,83):
        raise ValueError('Wrong time, track, channel, controller or value')


def cli_roundtrip(work,native):
    """Use the installed CLI only by explicit request, on fresh synthetic files."""
    import hashlib
    def digest(p):
        return hashlib.sha256(((p/'Alternatives/000/ProjectData') if p.is_dir() else p).read_bytes()).digest()
    p=work/'Expression.rpp'
    p.write_text('''<REAPER_PROJECT 0.1 "7.0/x64" 0
  TEMPO 120 4 4
  SAMPLERATE 48000 0 0
  <TRACK
    NAME "Tone"
    <ITEM
      POSITION 0
      LENGTH 1
      LOOP 0
      NAME "Tone"
      <SOURCE MIDI
        HASDATA 1 960 QN
        E 480 92 48 5b
        E 960 82 48 00
        E 1 b0 7b 00
      >
    >
  >
  <TRACK
    NAME "Expression"
    <ITEM
      POSITION 0
      LENGTH 1
      LOOP 0
      NAME "Expression"
      <SOURCE MIDI
        HASDATA 1 960 QN
        E 240 bf 0b 53
        E 1680 b0 7b 00
      >
    >
  >
>
''',encoding='ascii')
    for i,fmt in enumerate(('npr','logicx','npr')):
        before=digest(p)
        data=native(dict(op='transfer',format=fmt,output_dir=str(work)),p)['result']
        if digest(p)!=before or not data['readback_verified'] or data['status']!='complete':
            raise RuntimeError('Unexpected source or partial result')
        for stats in (data['source_counts'],data):
            if (stats['midi_tracks'],stats['midi_notes'],stats['midi_cc'])!=(2,1,1):
                raise RuntimeError('Missing input or output events')
        if i and data['logic_midi']['controls_only_tracks']!=1:raise RuntimeError('Control-only track missing')
        p=Path(data['project']).resolve(strict=True)
        if work.resolve() not in p.parents:raise RuntimeError('Unexpected synthetic output')
        q=native(dict(op='query',kind='cc'),p)
        check_cc11(q['ppq'],q['items'])
    return True


# Only compare recognized source events from the same saved ProjectData. The previous
# JSON is untrusted data. Never follow paths or return labels, text, hashes or paths.
NAMES={'tracks':'轨道行','midi_tracks':'有 MIDI 区域的轨道','audio_tracks':'有音频区域的轨道',
       'empty_tracks':'未识别到区域的轨道','midi_notes':'音符','midi_cc':'CC','midi_bends':'弯音',
       'midi_programs':'程序切换','audio_events':'音频区域'}


def projectdata_match(source_digest):
    """Pair a private support kit without embedding the original report or digest."""
    import hashlib
    return hashlib.sha256(('QQDaddy logic reference v1/'+source_digest.lower()).encode('ascii')).hexdigest()


def read_prior(path):
    from logic_project import link
    if link(path) or not path.is_file() or path.stat().st_size>2*1024*1024:raise ValueError('invalid prior')
    with path.open('rb') as handle:raw=handle.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise ValueError('invalid prior')
    def unique(items):
        data=dict(items)
        if len(data)!=len(items):raise ValueError('duplicate field')
        return data
    return json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique)

def output_match(digest):
    """Private pairing key. Never put the key or the actual hash in feedback."""
    import hashlib
    return hashlib.sha256(('QQDaddy target reference v1/'+digest.lower()).encode('ascii')).hexdigest()


def compare_target(src,source_hash,path,cli,prior):
    """Use only explicit paths. The old conversion receipt supplies no executable or target paths."""
    import logic_target as lt
    import logic_project as lp
    import os,time
    old=read_prior(prior)
    if old.get('source_sha256',source_hash)!=source_hash or old.get('projectdata_match',projectdata_match(source_hash))!=projectdata_match(source_hash):
        return dict(status='different_source')
    if 'output_sha256' in old and 'output_match' in old:return dict(status='invalid_pair')
    expected=old.get('output_match',old.get('output_sha256'))
    if not isinstance(expected,str) or not re.fullmatch('[a-fA-F0-9]{64}',expected):
        return dict(status='missing_output_binding')
    path=lt.target_path(str(path))
    actual=lt.file_sha(path)
    token=output_match(actual) if 'output_match' in old else actual
    if token!=expected.lower() or path.suffix[1:].lower()!=old['format']:
        return dict(status='different_target')
    if (not cli.is_absolute() or not cli.is_file() or cli.name not in ('QQ Daddy CLI.exe','QQ Daddy CLI')
            or lp.link(cli) or not os.access(cli,os.X_OK)):
        return dict(status='cli_path_required')
    deadline=time.monotonic()+420
    def query(**req):
        remaining=deadline-time.monotonic()
        if remaining<=0:raise TimeoutError
        q=dict(req,source=str(path))
        proc=subprocess.run([str(cli),'--project-api','-'],input=json.dumps(q).encode(),
                            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=min(remaining,120),check=True)
        r=json.loads(proc.stdout)
        if r['source_sha256']!=actual or r['ppq']!=480:raise ValueError('Wrong target or clock')
        return r
    info=query(op='summary')
    version=info['version']
    if (not re.fullmatch(r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,4}',version) or
            tuple(map(int,version.split('.')))<(1,5,32)):
        return dict(status='unsupported_cli')
    def pages(kind):
        total=info['counts'].get(kind,0)
        if type(total) is not int or not 0<=total<=250000:raise ValueError('Bad total')
        offset=0
        while offset<total:
            r=query(op='query',kind=kind,offset=offset,limit=100)
            batch=r['items']
            if (r['version']!=version or r['gap_count']!=info['gap_count'] or
                    not 0<len(batch)<=min(total-offset,100)):raise ValueError('Invalid page')
            offset+=len(batch)
            if r['next_offset']!=(None if offset==total else offset):raise ValueError('Incomplete page')
            yield from batch
    def fetch_parts():
        try:r=query(op='midi_parts')
        except subprocess.CalledProcessError:return None
        if r['version']!=version:raise ValueError('CLI changed during comparison')
        return r
    review=old.get('logic_transfer',{}).get('host_review',{})
    ranges=review.get('folder_ranges',[])
    binding=dict(source_sha256=source_hash,ranges=ranges) if ranges else None
    if tuple(map(int,version.split('.')))>=(1,5,54):
        req=dict(op='logic.verify_transfer',source=str(src),target=str(path),
                 source_sha256=source_hash,target_sha256=actual)
        if binding:req['logic_stacks']=binding
        proc=subprocess.run([str(cli),'--project-api','-'],input=json.dumps(req).encode(),
                            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=300,check=True)
        answer=json.loads(proc.stdout)
        if answer['version']!=version:raise ValueError('CLI changed during comparison')
        data=answer['result']
    else:
        data=lt.compare(src,source_hash,path,info,pages,fetch_parts,binding)
    return dict(data,reader_cli_version=version,both_fingerprints_matched=True)


def target_notes(report):
    header=['','## 已有目标文件逐轨核对','']
    status=report['status']
    messages={'different_source':'源编排指纹不符，未核对目标。',
              'different_target':'目标文件与上次转出时的指纹或格式不同，可能已另存。未比较事件。',
              'missing_output_binding':'原转换记录缺少目标指纹，无法核实旧文件。',
              'cli_path_required':'请指定已安装的 QQ Daddy CLI 可执行文件。',
              'unsupported_cli':'读取目标需要 1.5.32 或更新的本机 CLI。',
              'invalid_pair':'源或目标的比对依据不完整，已跳过。',
              'read_error':'目标核对未完成。请检查源、目标及本机 CLI，保留原件。',
              'timeout':'目标核对超时。建议使用新版桌面 CLI 的 logic.verify_transfer。',
              'layout_mismatch':'轨道数、类型、顺序或文件夹层级不一致，已停止对位。请核对本次转换记录与堆栈范围。',
              'differences':'发现轨名、MIDI 片段或事件、音频、速度或拍号差异。',
              'events_match':'已核对的事件一致。',
              'limited_match':'已核对的事件一致，仍有精度、解析范围或轨道结构限制。'}
    lines=header+[messages[status]]
    if 'midi' not in report:return lines
    lines+=['','| MIDI | 源 | 目标 | 逐条相符 |','|---|---:|---:|---:|']
    for kind,title in [('note','音符'),('pitch_bend','弯音'),('cc','CC'),('program','程序切换')]:
        row=report['midi'][kind]
        lines.append(f"| {title} | {row['source']} | {row['target']} | {row['matched']} |")
    lines.append('')
    for name,key in [('逐行轨道名称','track_names_match'),('音频片段时间、源偏移、长度与静音','audio_geometry_match'),
                     ('速度图','tempo_match'),('拍号','meter_match')]:
        lines.append('- '+name+('未能完整核对' if report[key] is None else '一致' if report[key] else '有差异'))
    parts=report['midi_parts']
    if parts['status']=='unavailable':
        lines.append('- 未能完整读取目标 MIDI 片段，无法确认静音和边界。')
    elif parts['source'] or parts['target']:
        lines.append(f"- MIDI 片段的起点、长度、偏移、静音及事件数相符 {parts['matched']} 个，预期写出 {parts['source']} 个，实际读到 {parts['target']} 个。")
        lines.append('- 片段内事件及归属'+('已核对相符。' if report['midi_part_events_verified'] else '未全部通过，请查看差异。'))
    if parts.get('channel_selector_unchecked_rows'):
        lines.append('- MIDI 输出通道选择未核实的行号为 '+'、'.join(map(str,parts['channel_selector_unchecked_rows'][:40]))+'。')
    muted=report.get('host_review',{}).get('all_audio_regions_muted_rows',[])
    if muted:
        lines.append('- 源端音频区域全部静音的行号为 '+'、'.join(map(str,muted[:40]))+'。保留原静音。')
    lines.append('- 另查 MIDI 轨的乐器分配、输出总线和监听。文件读回不能确认设备已接通。')
    pcm=report['pcm']
    if pcm['placements']:
        lines.append(f"- 逐区域核对整份音频，相符 {pcm['matched']}，其中重采样副本 {pcm.get('resampled',0)}，内容或规格不同 {pcm['different']}，无法核对 {pcm['unavailable']}。")
        if pcm['unchecked_rows']:
            lines.append('- 无法核对的音频行号为 '+'、'.join(map(str,pcm['unchecked_rows'][:40]))+'。请核实原目录内的 Audio 文件夹和源工程包，勿移动或重新链接。')
    if report.get('no_region_rows'):
        if report.get('folder_layout_verified'):
            lines.append(f"- 已按转换记录核对 {len(report['host_review']['folder_ranges'])} 个普通文件夹的层级，未验证源端混音路由。")
        lines.append(f"- 源端有 {report['no_region_rows']} 行未识别到区域，目标中有 {report['placeholder_rows_without_events']} 条对应的 MIDI 占位轨未读到受检事件，{report['placeholder_names_matched']} 行名称相符。不能据此判定原轨用途。")
    if report['different_rows']:
        ids=[str(x['row']) for x in report['different_rows']]
        lines.append('- 差异所在源编排行号为 '+'、'.join(ids[:40])+('…' if len(ids)>40 else '')+'。具体类别见 different_rows。')
    lines+=['','按源轨顺序核对，位置换算为 960 PPQ。音频时间差须小于源采样率下的半个采样。零力度音符按目标静音片段、占位力度 1 核对。未核对子拍残差、音色、堆栈、自动化或宿主回放。']
    return lines


def compare_previous(path,source_digest,result):
    invalid=dict(status='invalid_report')
    try:
        old=read_prior(path)
        if not isinstance(old,dict) or old.get('format') not in ('cpr','npr'):return invalid
        version=old.get('version')
        prior=old.get('source_counts')
        if ('source_sha256' in old)==('projectdata_match' in old):return invalid
        digest=old.get('source_sha256',old.get('projectdata_match'))
        if (not isinstance(version,str) or not re.fullmatch(r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,4}',version)
                or not isinstance(prior,dict) or not isinstance(digest,str) or not re.fullmatch('[a-fA-F0-9]{64}',digest)):
            return invalid
        match=source_digest if 'source_sha256' in old else projectdata_match(source_digest)
        if digest.lower()!=match:return dict(status='different_source')
        # The hash covers the selected alternative's ProjectData, not external media.
        d=result.get('logic_diagnostics')
        if (not d or not d['scan_complete'] or d['content_counts'].get('mixed')
                or result.get('arrangement',{}).get('multiple_alternatives')):
            return dict(status='incomplete_or_other_layout')
        roles=d['content_counts']
        seen=result['counts']
        now=dict(tracks=d['rows'],midi_tracks=sum(roles.get(k,0) for k in
                 ('notes','controls_only','program_only','no_visible_events')),
                 audio_tracks=roles.get('audio',0),empty_tracks=d['no_region_count'],
                 midi_notes=seen.get('note',0),midi_cc=seen.get('cc',0),midi_bends=seen.get('pitch_bend',0),
                 midi_programs=seen.get('program',0),audio_events=seen.get('audio_region',0))
        counts={}
        for key in NAMES:
            if key=='midi_programs' and key not in prior:continue
            n=old.get(key) if key=='tracks' else prior.get(key)
            if type(n) is not int or not 0<=n<=250000:return invalid
            counts[key]=dict(previous=n,current=now[key],delta=now[key]-n)
        if sum(counts[k]['previous'] for k in ('midi_tracks','audio_tracks','empty_tracks'))!=old['tracks']:return invalid
        return dict(status='compared',scope='ProjectData_recognized_source_counts',previous_version=version,
                    counts=counts,changed=[k for k in counts if counts[k]['delta']])
    except (OSError,TypeError,ValueError,RecursionError,OverflowError):
        return invalid


def field_note(obj):
    lines=['# QQ Daddy '+obj['version']+' · Logic 只读复测','',
        '本次仅作文件读取。未新建 CPR 或 NPR，未启动宿主、试听或恢复插件。']
    if not obj.get('read_ok'):
        lines.append('未能完整读取源文件，请查看 report.json 的错误类别。')
    d=obj.get('logic_diagnostics')
    if d:
        from logic_audit import reading_notes
        c=d['cc']
        lines+=['',*reading_notes(d),
                f"已扫描的 MIDI CC 共 {c['raw']} 个，区域内 {c['in_regions']} 个，区域外 {c['outside']} 个。",
                '可进入受支持的转出流程。' if obj.get('transfer_ready') else '当前结构或媒体无法确认，已限制转出。']
        if d.get('no_region_rows'):
            ids=d['no_region_rows']
            lines.append('未识别到区域的源编排行号为 '+'、'.join(map(str,ids[:40]))+('…' if len(ids)>40 else '')+'。')
        if d.get('opaque_records'):
            lines.append(f"另有 {d['opaque_records']} 条记录内容未解码，不能据此推断其中没有事件。")
        if obj['arrangement'].get('unresolved_audio'):
            lines.append('有音频媒体未能定位，音频区域总数不能代表媒体齐全。')
    elif obj.get('read_ok'):
        lines.append('未使用 d109 编排解析，不能统计未识别到区域的轨道。')
    old=obj.get('comparison')
    if old:
        lines+=['','## 与上次源统计对照','']
        if old['status']=='compared':
            lines+=['两份记录的 ProjectData 指纹相同。只比较识别数量，没有核对外部媒体、轨道音色或事件内容是否相同。','',
                    f"| 项目 | {old['previous_version']} | {obj['version']} | 变化 |",'|---|---:|---:|---:|']
            for key,n in old['counts'].items():
                lines.append(f"| {NAMES[key]} | {n['previous']} | {n['current']} | {n['delta']:+d} |")
            if 'midi_programs' not in old['counts']:lines+=['','旧报告未单列程序切换，本次不作数值比较。']
        else:
            lines.append(dict(different_source='源 ProjectData 指纹不同，可能重新保存过或选了另一份工程。未计算差异。',
                invalid_report='旧报告不可读或字段不符合要求。未计算差异。',
                incomplete_or_other_layout='读取中断、布局不同、存在多个备选工程或同轨混合，未计算差异。')[old['status']])
    if 'existing_target' in obj:lines.extend(target_notes(obj['existing_target']))
    return '\n'.join(lines)+'\n'


def check(pkg,demo=False,cli=None,previous=None,target=None):
    import logic_project as lp
    with zipfile.ZipFile(KIT) as z:ver=json.loads(z.read('tools.json'))['version']
    result=dict(version=ver,synthetic=demo,os=platform.system(),arch=platform.machine(),
                python=list(sys.version_info[:2]),logic_open_verified=False,plugin_restore_verified=False)
    before=None
    try:
        src=lp.location(str(pkg))
        raw=lp.main_data(src)
        before=lp.digest(raw)
        result.update(revision=raw[4:6].hex())
        del raw
        def ask(op='summary',**kw):
            data=lp.execute(dict(op=op,source=str(src),**kw),ver)
            if data['source_sha256']!=before:raise ValueError('source changed')
            return data
        try:
            s=ask()
            a=s.get('logic_arrangement',{})
            result.update(read_ok=True,counts=aggregate(s['counts'],KINDS),arrangement=aggregate(a,FIELDS),
                          parse_status=s.get('parse_status','legacy'),transfer_ready=s.get('transfer_ready'))
            if 'logic_diagnostics' in s:
                result['logic_diagnostics']=s['logic_diagnostics']
            if 'blocked' in a:
                b=a['blocked']
                result['blocked']=dict(aggregate(b,('offset','ordinal','unscanned_bytes')),
                                       reason=b['reason'],type_hex=b['type_hex'])
            if 'ff_positions' in a:result['ff_positions']=a['ff_positions'][:32]
            if 'transfer_ready' in s:
                item=ask('query',kind='note',limit=1)
                result['note_total_matches']=item['total']==s['counts'].get('note',0)
            if demo:
                diag=s['logic_diagnostics']
                if not (diag['no_region_count']==268 and diag['cc']['in_regions']==15622
                  and diag['cc']['muted']==252 and diag['cc']['active']==15370 and diag['scan_complete']
                  and s.get('transfer_ready') and a['high_track_placements']==154 and a['subtick_fields']==61 and a['high_tracks']==34
                  and a['skipped_ff']==5 and a['tempo_origin_tick']==23040 and a['half_tick_note']==111
                  and a['zero_velocity']==58 and a['pure_cc_regions']==90 and result.get('note_total_matches')
                  and all(s['counts'].get(k)==v for k,v in dict(track=305,region=367,cc=15622,note=8006,
                    program=2,audio_region=100).items())):raise RuntimeError('demo mismatch')
        except Exception as e:
            if demo:raise
            result.update(read_ok=False,read_error=diagnostic(e))
            try:result['structure_only']=structure(lp.main_data(src))
            except Exception:pass
        try:
            au=ask('query',kind='au',limit=1)
            result['au']=aggregate(au['inventory'],('records','identified','not_unit','invalid_plist','oversize',
                                  'unrecognized','incomplete','multiple_blocks','state_fields_differ','multiple_fields'))
            if demo and not (result['au']['identified']>=2 and result['au']['state_fields_differ']>=1):
                raise RuntimeError('AU fixture mismatch')
        except Exception as e:
            if demo:raise
            result['au_error']=diagnostic(e)
        if demo:
            result['reader']='bundled_pyz'
            result['portable_logic_controls']=portable_controls(src.parent)
            result['npr_cc11_roundtrip']=None
        if cli and demo:
            def native(q,path=src):
                proc=subprocess.run([str(cli),'--project-api','-'],input=json.dumps(dict(q,source=str(path))).encode(),
                                stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=240,check=True)
                data=json.loads(proc.stdout)
                if data['version']!=ver:raise ValueError('CLI version mismatch')
                return data
            info=native(dict(op='summary'))
            result['cli_version']=info['version']
            result['npr_cc11_roundtrip']=cli_roundtrip(src.parent,native)
            if (info['counts']!=s['counts'] or info['logic_arrangement']!=a or
                    info['logic_diagnostics']!=s['logic_diagnostics']):raise RuntimeError('reader mismatch')
            if native(dict(op='query',kind='au',limit=1))['inventory']!=au['inventory']:raise RuntimeError('AU mismatch')
            for fmt in ('npr','cpr'):
                data=native(dict(op='transfer',format=fmt,output_dir=str(src.parent)))['result']
                if not (data['source_sha256']==before and data['readback_verified'] and data['pcm_verified']==23
                     and data['tracks']==305 and data['verified_counts']==dict(note=8006,cc=15622,program=2,audio=100)
                     and not data['host_open_verified'] and data['logic_diagnostics']==s['logic_diagnostics']
                     and data['partial'] and data['logic_transfer']['partial_reasons']==dict(
                         skipped_ff=5,subtick_fields=61,zero_velocity=58,placeholder_rows=268)):raise RuntimeError('transfer mismatch')
                pair=native(dict(op='logic.verify_transfer',target=data['project'],
                                 source_sha256=before,target_sha256=data['output_sha256']))['result']
                if not (pair['status']=='limited_match' and pair['pcm_verified'] and
                        pair['pcm']['matched']==100 and pair['midi_part_events_verified'] and
                        pair['midi_part_mute_verified'] and not pair['different_rows']):
                    raise RuntimeError('paired verification mismatch')
                result[fmt+'_file_check']=True
                result[fmt+'_placement_check']=dict(pcm=100,parts=pair['midi_parts']['matched'],midi_part_mute=True)
    except Exception as e:
        if demo:raise
        result.update(read_ok=False,read_error=diagnostic(e))
    if before:
        try:result['source_unchanged']=lp.digest(lp.main_data(src))==before
        except Exception:result['source_unchanged']=False
        if not result['source_unchanged']:
            if demo:raise RuntimeError('source changed')
            return dict(version=ver,read_ok=False,source_unchanged=False,read_error=dict(reason='source_changed'))
    if previous is not None and result.get('read_ok') and result.get('source_unchanged'):
        result['comparison']=(compare_previous(previous,before,result) if 'logic_diagnostics' in result
                              else dict(status='incomplete_or_other_layout'))
    if target is not None:
        status=result.get('comparison',{}).get('status')
        if status!='compared':
            matched=dict(status='different_source' if status=='different_source' else 'invalid_pair')
        else:
            try:matched=compare_target(src,before,target,cli,previous)
            except (TimeoutError,subprocess.TimeoutExpired):matched=dict(status='timeout')
            except Exception:matched=dict(status='read_error')
            try:result['source_unchanged']=lp.digest(lp.main_data(src))==before
            except Exception:result['source_unchanged']=False
            if not result['source_unchanged']:
                result['read_ok']=False
                result.pop('comparison',None)
                matched=dict(status='read_error')
        result['existing_target']=matched
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--target',type=Path,help='Existing saved CPR/NPR matched to the original receipt')
    parser.add_argument('--cli',type=Path,help='Absolute path of trusted local QQ Daddy CLI for --target or --demo')
    if ORIGINAL_ONLY:
        parser.add_argument('--logic',type=Path,required=True,help='上次转换使用的已保存 .logicx 工程包')
        if '--demo' in sys.argv[1:] or len(sys.argv)==1:
            parser.error('此包只复测原工程。请指定 --logic "/实际路径/原工程.logicx"。没有原件时请暂停。')
        opts=parser.parse_args()
        opts.previous=HERE/'上次计数.json'
        opts.demo=False
        if not opts.previous.is_file() or opts.previous.is_symlink():
            parser.error('缺少上次计数。请完整解压原工程对照包。')
        if (opts.logic.suffix.lower()!='.logicx' or not opts.logic.is_dir() or
                not (opts.logic/'Alternatives/000/ProjectData').is_file()):
            parser.error('找不到指定的 .logicx 及其主编排文件，请核对原工程路径。')
        if opts.out is None:
            if any(p.suffix.lower()=='.logicx' for p in (HERE,*HERE.parents)):
                parser.error('请将复测工具放到工程包以外的目录。')
            opts.out=Path(tempfile.mkdtemp(prefix='Logic-Compare-',dir=HERE))
    else:
        mode=parser.add_mutually_exclusive_group(required=True)
        mode.add_argument('--logic',type=Path)
        mode.add_argument('--demo',action='store_true')
        parser.add_argument('--previous',type=Path,help='Optional previous local Logic-to-CPR/NPR conversion JSON for the same saved source')
        opts=parser.parse_args()
    if ORIGINAL_ONLY and not opts.target and 'output_match' in read_prior(opts.previous):
        parser.error('本包需要原 Logic 工程、当时生成的 CPR 或 NPR 以及本机 QQ Daddy CLI。请同时指定 --logic、--target、--cli。')
    if opts.target and (opts.demo or not opts.previous or not opts.cli or not opts.target.is_absolute()):
        parser.error('--target requires an absolute CPR/NPR path, --logic, --cli and the prior conversion report')
    if opts.cli and not opts.demo and not opts.target:parser.error('--cli needs --target or --demo')
    if sys.version_info<(3,10):parser.error('Requires Python 3.10+')
    if not KIT.is_file():parser.error('Place this script beside QQ Daddy Logic.pyz')
    sys.path.insert(0,str(KIT))
    with zipfile.ZipFile(KIT) as z:version=json.loads(z.read('tools.json'))['version']
    if version!='1.5.54':parser.error('Use logic_recheck.py and QQ Daddy Logic.pyz from the same 1.5.54 ZIP')
    if opts.demo:
        if opts.previous:parser.error('--previous needs --logic')
        try:
            with tempfile.TemporaryDirectory(prefix='QQD-Logic-') as tmp:
                obj=check(fixture(Path(tmp)),True,opts.cli)
                obj['demo_passed']=True
        except Exception as exc:
            if not opts.out:raise
            obj=dict(version=version,synthetic=True,os=platform.system(),arch=platform.machine(),demo_passed=False,
                     cli_requested=bool(opts.cli),read_error=diagnostic(exc),logic_open_verified=False)
    else:
        if opts.out is None:parser.error('Use --out with a folder outside all projects')
        obj=check(opts.logic.absolute(),cli=opts.cli,previous=opts.previous,target=opts.target)
    if opts.out is not None:
        dest=opts.out.resolve()
        if any(p.suffix.lower()=='.logicx' for p in [dest,*dest.parents]):parser.error('Do not write inside a project')
        dest.mkdir(parents=True,exist_ok=True)
        label='合成自测-' if opts.demo else ''
        p=dest/('只回传这个-Logic-'+label+obj['version']+'.zip')
        note='' if opts.demo else field_note(obj)
        if opts.demo and not obj['demo_passed']:
            note='QQ Daddy · Logic 合成自测未通过。请查看 report.json 中的错误类别，不含原始路径和日志。\n'
        elif opts.demo:
            note='QQ Daddy · Logic '+obj['version']+' 合成数据自测\n已使用本包读写器复核大编排、独立 CC11 轨和弯音轨。\n'
            note+=('另经同版 CLI 通过 NPR 往返。' if obj.get('npr_cc11_roundtrip') else '未使用安装版 CLI，未测 NPR 往返。')
            note+='未启动 Logic Pro，未验证播放或插件。\n'
        with zipfile.ZipFile(p,'x',zipfile.ZIP_DEFLATED) as z:
            z.writestr('report.json',json.dumps(obj,indent=2,ensure_ascii=True))
            z.writestr('结果.md',note)
        if ORIGINAL_ONLY:
            if opts.target:
                print('目标核对 · '+obj.get('existing_target',{}).get('status','read_error'),file=sys.stderr)
            status=obj.get('comparison',{}).get('status','read_error')
            print(('同一份编排对照完成' if status=='compared' else '仅生成诊断，不能对比')+' · '+status+' · '+dest.name+'/'+p.name,file=sys.stderr)
    print(json.dumps(obj,ensure_ascii=True))
    if opts.demo and not obj['demo_passed']:raise SystemExit(1)


def u32(b,o):return struct.unpack_from('<I',b,o)[0]
def u16(b,o):return struct.unpack_from('<H',b,o)[0]
def set32(b,o,v):struct.pack_into('<I',b,o,v)
def set16(b,o,v):struct.pack_into('<H',b,o,v)

def fixture(parent,variant='field'):
    import logic_project as lp
    from logicx.projectdata import ProjectData as PD, Record, KART_CHAN
    dest=parent/(variant+'.logicx')
    lp.execute(dict(op='logic.create',destination=str(dest),bpm=116,tracks=[
        dict(name='Test'+str(i),notes=[dict(start_tick=i+j,duration_ticks=480,pitch=60,velocity=80)
            for j in (0,1920)]) for i in range(2)]),'test')
    pd=PD.parse(lp.main_data(dest))
    rr=pd.records
    ai=pd._arrange_audio_evsq(rr)
    tmpl=rr[ai].raw[36:116]
    region=u32(tmpl,32)<<16
    def get(tag,uid):return next(r.raw for r in rr if r.tag==tag and u32(r.raw,8)==uid and len(r.raw)>36)
    def record(b):
        set32(b,28,len(b)-36)
        return Record(bytes(b[:4]),bytes(b))
    sel=[r for r in rr if r.tag==b'karT' and u32(r.raw,8)==0x40000 and len(r.raw)>36]
    k=sel[0].raw
    iv=get(b'ivnE',u32(k,KART_CHAN))
    ms=get(b'qeSM',region)
    qs=get(b'qSvE',region)
    extra=[]
    def channel(row):return 10000+row
    ntracks=305
    for row in range(1,ntracks+2):
        master=row==ntracks+1
        rowdata=bytearray(sel[-1].raw if master else k)
        rowdata.append(0)
        rowdata[4]=6
        set32(rowdata,16,(row-1)<<16)
        if not master:
            ch=channel(row)
            set32(rowdata,KART_CHAN,ch<<16)
            env=bytearray(iv)
            set32(env,8,ch<<16)
            set32(env,52,ch)
            extra.append(record(env))
        extra.append(record(rowdata))
    # Exactly 305 rows, 367 MIDI + 100 audio placements, 154 rows above 255 and five bounded FF records.
    placements=bytearray()
    mid=aud=0
    positions=range(1,473)
    for pos in positions:
        if pos in (161,175,308,389,433):
            if pos==161:
                placements+=bytes([0xff])+bytes(15)
            else:
                opaque=bytearray(tmpl)
                opaque[0]=0xff
                if pos==175 and variant=='badff':opaque[55]=0
                placements+=opaque
            continue
        isaudio=pos==22 or 133<=pos<=232 and pos not in (161,175) or pos==233
        e=bytearray(tmpl)
        row=1 if mid%2==0 else 255
        if isaudio:
            aud+=1
            row=260 if 2<=aud<=56 else 24
            e[0]=0x24;e[39]=0xbc;e[71]=0x89
            if 2<=aud<=62:set16(e,2,0x8000)
            set32(e,40,0);set32(e,44,30000+(aud-1)%23)
        else:
            mid+=1
            if 54<=mid<=97 or 153<=mid<=207:
                high=[i for i in range(256,289) if i!=260]+[305]
                row=high[(mid-54)%len(high)]
            cid=20000+mid
            set32(e,32,cid)
            rb=bytearray(ms);set32(rb,8,cid<<16)
            d=(u16(rb,52)+1)//2*2-6
            set16(rb,272+d,65536-row)
            set32(rb,284+d,pos*400)
            set32(rb,64+d,2 if mid<=17 else 0)
            set32(rb,120+d,380)
            rb[138+d]=e[12]=int(mid==162)
            extra.append(record(rb))
            note=bytearray(qs[36:68]);set32(note,4,38400+int(mid%2));set32(note,28,144)
            note[12]=50+mid%23
            cc=bytearray(16);cc[0]=0xb1;set32(cc,4,38400+32);cc[11]=77;cc[12]=11
            program=bytearray(cc);program[0]=0xc1;program[11]=5;program[12]=0
            payload=bytearray()
            if mid>90:
                count=(35+int(mid<=103)) if mid<=131 else (27+int(mid<=259))
                for index in range(count):
                    set32(note,4,38400+index*8+int((mid==91 or 132<=mid<=241) and index==0))
                    set32(note,28,6)
                    payload+=note
            if mid<=125 or 132<=mid<=189:
                count=(7+int(mid<=108)) if mid<=125 else (252+int(mid<=154))
                for index in range(count):
                    set32(cc,4,38400+32+(index*2+int(mid<=21 and index==0) if mid<=125 else index))
                    payload+=cc
            if mid in (126,127):payload+=program
            if 100<=mid<158:
                note[11]=0
                set32(note,4,38400+362)
                payload+=note
            sequence=bytearray(qs[:36]);set32(sequence,8,cid<<16)
            extra.append(record(sequence+payload+PD.NOTE_QSVE_TAIL))
        set32(e,4,34560+pos*400);set32(e,16,channel(row));set16(e,20,row)
        if pos==55 and variant=='alias':set16(e,20,row & 255)
        if pos==133 and variant=='unknown':e[0]=0x48
        placements+=e
        if pos in (133,452):placements+=bytes(7)+b'\xbe'+bytes(8)
    assert (mid,aud)==(367,100),(mid,aud)
    for n in range(23):
        fn=('Pulse%02d'%n)+('.aif' if n==22 else '.wav')
        lf=bytearray(46)+fn.encode('utf-16-le')
        lf[:4]=b'lFuA';set32(lf,8,(30000+n)<<16);set16(lf,44,len(fn))
        gr=bytearray(112);gr[:4]=b'gRuA';set32(gr,8,(30000+n)<<16)
        gr[36]=1;set32(gr,42,40);set32(gr,58,400)
        extra.extend([record(lf),record(gr)])
        if variant!='missing':
            folder=dest/'Media'/'Audio Files';folder.mkdir(parents=True,exist_ok=True)
            pulse=bytes(200)+bytes([32+n,7])+bytes(1000)
            if n==22:
                common=struct.pack('>HIHHQ',1,len(pulse)//2,16,0x400e,0xbb80000000000000)
                chunk=b'AIFFCOMM'+struct.pack('>I',18)+common+b'SSND'+struct.pack('>III',8+len(pulse),0,0)+pulse
                (folder/fn).write_bytes(b'FORM'+struct.pack('>I',len(chunk))+chunk)
            elif n==21:
                fmt=struct.pack('<HHIIHHHHI',65534,1,48000,96000,2,16,22,16,4)+bytes.fromhex('0100000000001000800000aa00389b71')
                chunk=b'WAVEfmt '+struct.pack('<I',40)+fmt+b'data'+struct.pack('<I',len(pulse))+pulse
                (folder/fn).write_bytes(b'RIFF'+struct.pack('<I',len(chunk))+chunk)
            else:
                with wave.open(str(folder/fn),'wb') as wavefile:
                    wavefile.setparams((1,2,48000,0,'NONE','not compressed'))
                    wavefile.writeframes(pulse)
    rr[ai]=record(bytearray(rr[ai].raw[:36])+placements+PD.NOTE_QSVE_TAIL)
    for r in rr:
        if r.tag==b'qSvE' and r.raw[6:8]==b'\x03\x00' and r.raw[36:40]==b'\x60\0\0\0':
            tempo=bytearray(r.raw);set32(tempo,40,38400+23040)
            r.raw=bytes(tempo)
    # AU fixtures without third-party code or actual settings.
    def blob(fmt,b):
        return plistlib.dumps(dict(type=int.from_bytes(b'aufx','big'),
            subtype=int.from_bytes(b'Tst1','big'),manufacturer=int.from_bytes(b'QQDA','big'),
            name='PRIVATE_SAMPLE',data=b,**{'Processor State':b'abc'}),fmt=fmt)
    x=blob(plistlib.FMT_XML,b'Size'+bytes(12))
    x2=blob(plistlib.FMT_XML,b'VstW'+bytes(20))
    b=blob(plistlib.FMT_BINARY,b'xyz')
    au=bytearray(208);au[:4]=b'UCuA';set32(au,188,len(x))
    ext=bytearray(20);set32(ext,16,len(x2))
    binary=bytearray(56);binary[:4]=b'UCuA';set32(binary,52,len(b))
    extra.extend([record(au+x+ext+x2),record(binary+b)])
    pd.records[:]=[r for r in rr if r not in sel]+extra
    raw=bytearray(pd.serialize());raw[4:6]=b'\xd1\x09'
    (dest/lp.DATA).write_bytes(raw)
    (dest/lp.DATA).with_name('MetaData.plist').write_bytes(plistlib.dumps(dict(NumberOfTracks=305,
        AudioFiles=['Audio Files/Pulse%02d'%n+('.aif' if n==22 else '.wav') for n in range(23)])))
    return dest

if __name__=='__main__':main()
