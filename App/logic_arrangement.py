"""Read and cross-check Logic arrangements. Never edit the original package."""
import json, struct, tempfile
from collections import Counter
from pathlib import Path
from native_events import need
from logic_reader import probe, require_output, readiness, cautions, gaps
from logic_audit import describe, reading_notes, audit_transfer, receipt, status_text, export_parts
from logic_media import stamp
import logic_project as lp
from logicx.projectdata import _u32 as u

def exchange(session,arr):
    from migration_in import clock
    tracks,tempos,_,stats,media=arr
    require_output(stats)
    session.bpm,seconds=clock(tempos,480)
    session.with_cc=getattr(session,'target',None) in ('mid','dawproject','rpp')
    for msg in cautions(stats):session.warn(msg)
    session.warn('当前目标按秒迁徙可用音符与 WAV，跳过静音区域。完整分片、速度与拍号请优先转入 CPR 或 NPR。')
    dropped=Counter()
    for tr in tracks:
        key,name=tr['id'],tr['name']
        for p in tr['parts']:
            if p['muted']:
                dropped['muted_regions']+=1
                continue
            for tick,k,ch,a,b,dur in p['events']:
                start=seconds(p['start']+tick)
                if k=='note' and b:
                    session.note(key,name,start,seconds(p['start']+tick+dur)-start,a,b,ch+1)
                elif k=='cc' and session.with_cc:session.control(key,name,start,a,b,ch+1)
                else:dropped[k]+=1
        for item in tr['audio']:
            if not item['enabled']:
                dropped['muted_audio']+=1
                continue
            session.audio(key,name,media[item['key']]['path'],item['start'],item['offset'],item['duration'],item['name'])
    session.skipped_cc+=dropped.get('cc',0)
    if dropped:session.warn('目标未写入的 Logic 事件 '+', '.join(f'{k} {v}' for k,v in dropped.items()))

def summary(p,arr,*,portable=False):
    if portable:
        def digest(path):return lp.digest(lp.main_data(path))
        def outputs(_):return ['cpr','npr']
    else:
        from migration import digest,outputs
    tracks,tempo,meter,stats,_=arr
    diag=describe(tracks,stats)
    audio=sum(bool(t['audio']) for t in tracks)
    notes=sum(bool(t['parts']) for t in tracks)
    return dict(source_sha256=digest(p),bpm=None if stats.get('unknown_initial_tempo') else tempo[0][1],midi_tracks=notes,audio_tracks=audio,empty_tracks=diag['no_region_count'],
                midi_notes=stats.get('visible_note',0),midi_cc=stats.get('visible_cc',0),
                midi_bends=stats.get('visible_pitch_bend',0),midi_programs=stats.get('visible_program',0),audio_events=stats['audio_events'],
                logic_arrangement=stats,logic_diagnostics=diag,tracks=[t['name'] for t in tracks],outputs=outputs('.logicx'),
                transfer_ready=readiness(stats),gap_count=gaps(stats),parse_status='partial' if gaps(stats) else 'read',
                warnings=cautions(stats)+reading_notes(diag)+['复杂 Logic 编排的原始速度图、变拍和区域仅对 CPR / NPR 有效。其他格式走基础转换。'])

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

def save_supplementary(folder,source_sha,tracks,stats,*,version=None):
    """Local companion only. Keep untranslatable bytes out of the destination events and feedback."""
    kinds=('score_chord','note_attachment','other_0x51','framed_fe','prefix_32','unplaced_descriptor','unplaced_sequence','signature_key')
    expected=sum(stats.get(k,0) for k in kinds)
    if not expected:return None
    records=[]
    for tr in tracks:
        for index,data in tr.pop('_signature_keys',()):
            records.append(dict(row=None,placement=None,block=index,kind='signature_key',raw_hex=data.hex()))
        for key,header,seq in tr.pop('_unplaced_pairs',()):
            for kind,data in (('unplaced_descriptor',header),('unplaced_sequence',seq)):
                records.append(dict(row=tr['id'],placement=None,block=None,kind=kind,
                                    source_key=key,raw_hex=data.hex()))
        for number,payload in tr.pop('_unplaced_frames',()):
            records.append(dict(row=None,placement=number,block=None,kind='framed_fe',raw_hex=payload.hex()))
        for part in tr['parts']:
            for kind,index,payload in part.get('_logic_extra',()):
                records.append(dict(row=tr['id'],placement=part['idx']+1,block=index,
                                    kind=kind,raw_hex=payload.hex()))
    counts=Counter(item['kind'] for item in records)
    need(len(records)==expected and all(counts[k]==stats.get(k,0) for k in kinds),
         'Logic 附加记录计数与源编排不符，已停止。')
    if version is None:
        from product_edition import current
        version=current.version
    obj=dict(schema=2,generator_version=version,record_kinds=dict(sorted(counts.items())),scope='unmapped_logic_records',source_sha256=source_sha,
             applied_to_target=False,records=records)
    dest=folder/'Logic附加记录.json'
    payload=json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode('utf8')
    with dest.open('xb') as file:file.write(payload)
    need(dest.read_bytes()==payload and json.loads(payload)==obj,'Logic 附加记录回读不一致。')
    return dict(file=dest.name,records=expected,sha256=lp.digest(payload),applied_to_target=False)


def convert(p,parent,target,log,original,arr,logic_stacks=None,*,portable=False,reference=False):
    from logic_audit import confirmed_folders, review_rows
    if portable:
        from product_edition import current
        from logic_target import file_sha
        from logic_media import copy_pcm
        VERSION=current.version
        def digest(path):return lp.digest(lp.main_data(path)) if path==p else file_sha(path)
        need(target in ('cpr','npr'),'Expected CPR or NPR')
    else:
        from migration import VERSION,digest
    import rich_native
    tracks,tempos,meters,stats,media=arr
    if reference:
        from logic_reference import validate, messages
        need(logic_stacks is None,'Unexpected reference folder mapping')
        validate(arr,original)
    else:
        require_output(stats,preserve_extras=target in ("cpr","npr"))
    folders=confirmed_folders(tracks,stats,logic_stacks,original)
    review=review_rows(tracks,folders)
    source=summary(p,arr,portable=portable)
    need(source['source_sha256']==original,'Source has changed')
    parent.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix=('REVIEW ONLY - ' if reference else 'QQ Daddy - ')+target.upper()+' - ',dir=parent))
    supplemental=save_supplementary(folder,original,tracks,stats,version=VERSION)
    if supplemental:
        for tr in tracks:
            for part in tr['parts']:part.pop('_logic_extra',None)
    from logic_rate import bounds, project_clock, render
    from native_document import BASE
    rate=project_clock(BASE/'ACE-Empty-14.npr') if media else None
    converted={}
    resampled={}
    remapped=0
    stamps={f['path']:stamp(f['path']) for f in media.values()}
    if media:(folder/'Audio').mkdir()
    for i,(k,f) in enumerate(media.items(),1):
        new=folder/'Audio'/('Audio-%04d.wav'%i)
        if f['info'].samplerate==rate:
            (copy_pcm if portable else copy_audio)(f['path'],new)
        else:
            log(f"正在生成独立音频副本 {i}/{len(media)} · {f['info'].samplerate} → {rate} Hz")
            _,proof=render(f['path'],rate,new)
            need(proof['source_rate']==f['info'].samplerate and proof['source_frames']==f['info'].frames
                 and proof['channels']==f['info'].channels,'Source media changed')
            resampled[k]=dict(proof,file=new.name)
        converted[k]=str(new)
    for t in tracks:
        t['type']='midi' if not t['audio'] else 'audio'
        t['parts']=export_parts(t['parts'])
        for ev in t['audio']:
            ev['path']=converted[ev['key']]
            if ev['key'] in resampled:
                begin,end=bounds(ev,rate)
                need(end<=resampled[ev['key']]['target_frames'],'Clip exceeds the resampled copy')
                ev.update(sample_rate=rate,source_frame=begin,frames=end-begin,
                          offset=begin/rate,duration=(end-begin)/rate)
                remapped+=1
            # Match the independent verifier's tolerance for this source.
            ev['_verification_seconds']=min(.00005,.5/ev['sample_rate'])
        if t['audio']:t['events']=t['audio']
    log('正在写入速度图、拍号和分片，并回读逐条核对…')
    warnings=['文件级核对只覆盖编排、速度、拍号和可识别的媒体。请另行核对轨道静音、独奏及乐器分配。',
              '未自动推断堆栈层级，未重建音源、插件、混音、轨道自动化或路由。']
    if reference:
        warnings=messages(stats)+warnings
    else:
        warnings.extend(cautions(stats))
    dest=folder/(('REVIEW-ONLY.' if reference else 'Project.')+target)
    verified=rich_native.write(dest,tracks,tempos[0][1],warnings.append,tempos,meters,folder_ends=folders)
    need(not media or project_clock(dest)==rate,'目标与模板的采样率不同，请勿使用本次输出。')
    need(digest(p)==original,'Logic project changed')
    need(all(stamp(path)==value for path,value in stamps.items()),'Logic 音频在转换期间发生变化。请勿使用本次输出。')
    count={k:v for k,v in source.items() if k in ('audio_events','midi_notes','midi_cc','midi_bends','midi_programs','midi_tracks','audio_tracks','empty_tracks')}
    audit=audit_transfer(source,verified,len(converted),review)
    audit['audio_copy']=dict(target_rate=rate,unchanged_pcm_files=len(converted)-len(resampled),
                             resampled_files=len(resampled),resampled_regions=remapped,
                             copies=list(resampled.values()))
    if resampled:
        warnings.append(f'已按工程采样率 {rate} Hz 转换 {len(resampled)} 份独立音频副本，重算 {remapped} 个片段的剪口。原文件未改。')
    if supplemental:audit["unmapped_records"]=supplemental
    # Keep raw placement evidence local. Do not round unknown fractions or discard them from the receipt.
    audit['unresolved_placement_fields']=[
        dict(row=t['id'],kind=kind,placement=p['idx']+1,raw=p['subtick_raw'],
             whole_tick_960=p['start_tick'] if kind=='audio' else int(2*p['start']))
        for t in tracks for kind,items in (('midi',t['parts']),('audio',t['audio']))
        for p in items if p.get('subtick_raw')]
    # One placement may split into two parts when it contains silent zero-velocity notes.
    audit['unresolved_placement_fields']=list({p['placement']:p for p in audit['unresolved_placement_fields']}.values())
    audit['midi_parts_verified']=sum(len(t['parts']) for t in tracks)
    audit['midi_part_mute_verified']=bool(audit['midi_parts_verified'])
    partial=bool(audit['partial_reasons'])
    result=dict(**count,**verified,version=VERSION,source=str(p),source_sha256=original,format=target,
                status='partial' if partial else 'complete',partial=partial,logic_transfer=audit,
                logic_diagnostics=source['logic_diagnostics'],parse_status=source['parse_status'],gap_count=source['gap_count'],
                experimental=True,readback_verified=True,host_open_verified=False,source_counts=count,
                output_directory=str(folder),project=str(dest),output_sha256=digest(dest),bpm=tempos[0][1],warnings=warnings,
                logic_arrangement=stats,pcm_verified=len(converted))
    if reference:
        need(partial and not source['transfer_ready'],'Unexpected reference classification')
        result.update(status='reference_only',reference_only=True,transfer_complete=False)
        audit.update(scope='reference_only',reference_info=stats['reference_info'])
    (folder/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    (folder/'迁徙说明.txt').write_text(receipt(result),encoding='utf8')
    log(status_text(result))
    for msg in reading_notes(result['logic_diagnostics']):log(msg)
    log(f"已核对 {count['midi_notes']} 个音符、{count['midi_cc']} 个 CC、{count['midi_bends']} 个弯音和 {count['audio_events']} 个音频区域。详见迁徙说明.txt。")
    log('已回读 · '+str(dest))
    return result

def reference_copy(q):
    """Explicit review-only operation. Ordinary transfer never falls back to this."""
    from logic_reference import prepare
    need(set(q)<={'op','source','source_sha256','format','output_dir','logic_review'}
         and q.get('format') in ('cpr','npr'),'Expected a Logic reference copy request')
    p=lp.location(q['source'])
    parent=q.get('output_dir')
    need(type(parent) is str and Path(parent).is_absolute(),'请指定本机输出目录的绝对路径。')
    parent=Path(parent).resolve()
    need(not parent.as_posix().startswith('//') and
         not any(x.suffix.lower()=='.logicx' for x in (parent,*parent.parents)),'请选择 Logic 工程包外的目录。')
    raw=lp.main_data(p)
    digest=lp.digest(raw)
    need(q.get('source_sha256')==digest,'制作核对副本时需要匹配源工程指纹。')
    arr=prepare(p,raw,digest,q.get('logic_review'))
    return convert(p,parent,q['format'],lambda _:None,digest,arr,reference=True)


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
