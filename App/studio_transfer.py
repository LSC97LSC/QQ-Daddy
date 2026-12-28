"""Native MIDI-to-song transfer using an explicit host-saved, disposable musical template."""
from bisect import bisect_right
from collections import defaultdict
import json
import math
from pathlib import Path
import tempfile

from studio_write import digest, require, publish, EPS


def plan(idx, tracks, bpm,with_audio=False):
    tempo=[r.values for r in idx.rows.values() if r.kind=='tempo']
    require(len(tempo)==1 and tempo[0].get('bpm',0)>0 and float(tempo[0].get('start',0))==0
            and float(tempo[0].get('curveType',0))==0,'模板须为从第 0 拍开始的单一固定速度。')
    meters=[r.values for r in idx.rows.values() if r.kind=='time_signature']
    require(not meters or (len(meters)==1 and meters[0].get('numerator')=='4' and meters[0].get('denominator')=='4'),
            '请使用 4/4 拍的独立测试模板。')
    groups=defaultdict(list)
    for r in idx.rows.values():
        if r.kind=='note':
            require(r.id.rpartition('/note')[0] in idx.song_parts,'模板有未识别或共享的音符，请使用独立片段。')
        if r.kind=='event' and r.values.get('native_type') in ('AudioEvent','MusicEvent'):
            if with_audio and r.id in idx.song_layout.audio:continue
            raise ValueError('请使用不含多余事件的独立模板。')
        if r.kind!='clip':
            continue
        require(r.values.get('native_type')=='MusicPart','模板只能含独立的乐器片段。')
        require(r.id in idx.song_parts,idx.song_blocked.get(r.id,'Unsupported part: '+r.id))
        require(idx.song_parts[r.id][1],r.id+' 含额外演奏数据，不能替换。')
        tid=r.id.rpartition('/clip')[0]
        attrs=idx.rows[tid].values
        require(attrs.get('mediaType','Music')=='Music' and attrs.get('timeFormat','2')=='2',
                '模板轨道必须采用音乐拍位。')
        groups[tid].append((float(r.values.get('start',0)),float(r.values['length']),r.id))
    require(len(groups)==len(tracks),
            f'源工程有 {len(tracks)} 条含音符的轨道，模板有 {len(groups)} 条。请匹配轨数，每轨放一个从第 0 拍开始的独立音符片段。')
    mapped=[]
    lengths={}
    replacements={}
    for (tid,parts),track in zip(groups.items(),tracks):
        parts.sort()
        starts=[a for a,_,_ in parts]
        for i,(a,length,cid) in enumerate(parts):
            require(not i or a>=parts[i-1][0]+parts[i-1][1]-EPS,'模板片段重叠，无法唯一定位。')
            replacements[cid]=[]
        for note in track['notes']:
            beat=note['start']*bpm/60
            dur=note['duration']*bpm/60
            ix=bisect_right(starts,beat+EPS)-1
            require(ix>=0,'音符早于模板的第一个片段，请从第 0 拍开始。')
            a,length,cid=parts[ix]
            local=max(0.,beat-a)
            end=local+dur
            if end>length+EPS:
                require(ix==len(parts)-1,'音符跨越模板片段或落在空隙内，请使用一轨一个长片段。')
                lengths[cid]=max(lengths.get(cid,0),math.ceil(end/4)*4)
            replacements[cid].append(dict(pitch=note['pitch'],start=local,length=dur,velocity=note['velocity']/127))
        require(all(replacements[c] for _,_,c in parts),'模板有未匹配的片段，请精简模板，避免残留示范音符。')
        mapped.append(dict(source_track=track['name'],target_id=tid,target_track=idx.rows[tid].track,
                           parts=[c for _,_,c in parts],notes=len(track['notes'])))
    return replacements,lengths,mapped


def transfer(source,parent,template,log,template_sha=None,source_sha=None):
    from native_session_read import inspect
    from migration_in import Session,outputs
    from migration import counts,VERSION
    p=Path(source).resolve(strict=True)
    require('song' in outputs(p.suffix.lower()),'请选择 MIDI、CPR、NPR、RPP、DAWproject、WAV 或 ACEP。')
    require(template and Path(template).suffix.lower()=='.song',
            '请用 Studio One / Fender Studio Pro 保存一个 .song 模板，每条乐器轨放一个独立音符片段，每条音频轨放一个独立完整 WAV。指定 song_template 或 --song-template。')
    template=Path(template).resolve(strict=True)
    require(template.suffix.lower()=='.song' and template.is_file(),'Expected a saved SONG template')
    original=digest(p)
    require(source_sha is None or source_sha==original,'Source changed. Refresh transfer_inspect.')
    idx,seed=inspect(template)
    require(template_sha is None or template_sha==seed,'模板已变化，请重新读取 .song 摘要。')
    log('正在匹配原生 SONG 模板和乐器轨…')
    with tempfile.TemporaryDirectory(prefix='qd-song-') as work:
        s=Session(p,Path(work))
        s.target='song'
        s.with_cc=True
        s.read()
        return finish(s,p,parent,template,original,idx,seed,log)

def finish(s,p,parent,template,original,idx,seed,log):
    from migration import counts,VERSION
    sound=[r for r in s.rows.values() if r.get('events') and r['type']=='audio']
    use_audio=bool(sound and idx.song_layout.audio)
    tracks=[r for r in s.rows.values() if r.get('notes')]
    require(tracks or use_audio,'没有可写入的音符，请准备带有独立 WAV 占位的音频轨模板。')
    replacements,lengths,mapped=plan(idx,tracks,s.bpm,use_audio)
    found=counts(s.rows.values())
    warnings=['仅迁徙音符。按含音符的轨道顺序匹配，保留模板轨名及设备。源工程的 CC、通道、音频、音源、插件、自动化和路由不写入。',
              '使用源工程首段速度和 4/4 拍。请在宿主另存、关闭、重开并检查音符及演奏。']+s.warnings
    written=found['audio_events'] if use_audio else 0
    skipped=found['audio_events']-written
    if use_audio:
        warnings[0]='按有内容的轨道顺序匹配模板。音频按源区间另存到 Media，保留淡化时长，需连同工程一起交付。设备、推子、声像、自动化及路由沿用模板。'
    if found.get('midi_bends'):warnings.append('弯音点未迁移。')
    non_default_channels=any(n.get('channel',1)!=1 for t in tracks for n in t['notes'])
    if skipped or found['midi_cc'] or s.skipped_cc or non_default_channels:
        warnings.insert(0,f"已跳过 {skipped} 个音频片段、{found['midi_cc']+s.skipped_cc} 个 CC 点。"
                        +('目标使用模板通道。' if non_default_channels else ''))
    parent=Path(parent).resolve()
    parent.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='QQ Daddy - SONG - ',dir=parent))
    dest=folder/'Project.song'
    log('正在逐音核对原生 SONG 副本…')
    plan_audio=None
    metadata={}
    if use_audio:
        from studio_audio_import import prepare
        plan_audio,metadata=prepare(idx,sound,folder,s.bpm)
        for item,t in zip(plan_audio,sound):
            mapped.append(dict(source_track=t['name'],target_id=item['tid'],target_track=idx.rows[item['tid']].track,audio_events=len(t['events'])))
    try:
        report=publish(template,idx,seed,dest,{},replacements,lengths=lengths,
                       source=(p,original),bpm=s.bpm,metadata=metadata,audio=plan_audio)
    except Exception:
        try:folder.rmdir()
        except OSError:pass
        raise
    partial=bool(non_default_channels or skipped or found.get('midi_bends') or found['midi_cc'] or s.skipped_cc or s.warnings)
    result=dict(**report,version=VERSION,source=str(p),source_sha256=original,format='song',
                song_template_sha256=seed,status='partial' if partial else 'complete',partial=partial,
                experimental=True,output_directory=str(folder),project=str(dest),
                source_counts=found,midi_cc=0,midi_tracks=len(tracks),audio_tracks=len(sound) if use_audio else 0,audio_events=written,
                midi_notes=found['midi_notes'],bpm=s.bpm,warnings=warnings,
                track_mapping=mapped,extended_parts=lengths,scope='notes_and_wav' if use_audio else 'notes_only')
    if use_audio:result['song_audio']=dict(total=written,migrated=written,skipped=0,pcm_verified=True)
    result.update(getattr(s,'pattern_losses',{}))
    (folder/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    (folder/'迁徙说明.txt').write_text(f'QQ Daddy {VERSION} · Project.song\n{len(mapped)} 轨，{written} 个 WAV 片段，{found["midi_notes"]} 个音符\n'
        +'\n'.join(warnings)+ '\n'+ '\n'.join(f"{v['source_track']} → {v['target_track']} ({v.get('notes',v.get('audio_events'))})" for v in mapped),encoding='utf8')
    for warning in warnings[:10]:log(warning)
    log('已回读 · '+str(dest))
    return result
