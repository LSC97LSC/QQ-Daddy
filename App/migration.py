"""Common timeline conversion. Native ACE paths stay in app.transfer."""
import json
from pathlib import Path
import tempfile
import time
import shutil
from collections import Counter
from migration_in import Session, INPUTS, OUTPUTS, outputs, fmt, need
import migration_out as emit
from convert_project import sha,VERSION


def digest(p):
    if fmt(p)=='logicx':
        import logic_project
        return logic_project.digest(logic_project.main_data(p))
    return sha(p)


def counts(rows):
    return dict(midi_bends=sum(len(t.get('bends',())) for t in rows),midi_cc=sum(len(t.get('cc',())) for t in rows),midi_notes=sum(len(t.get('notes',())) for t in rows),
                midi_tracks=sum(t['type']=='midi' for t in rows),
                audio_tracks=sum(t['type']=='audio' for t in rows),
                audio_events=sum(len(t.get('events',())) for t in rows))


def inspect(source):
    p=Path(source).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='qd-inspect-') as tmp:
        s=Session(p,Path(tmp))
        s.inspect_only=True
        if fmt(p)=='logicx':
            import logic_arrangement
            arr=logic_arrangement.probe(p)
            if arr:return logic_arrangement.summary(p,arr)
        aaf={}
        if fmt(p)=='ptx':
            from ptx_audio import inspect_request
            meta=inspect_request(dict(source=str(p),limit=1))
            x=meta['ptx']
            return dict(source_sha256=meta['source_sha256'],ptx=x,outputs=meta['outputs'],
                        bpm=x['fixed_bpm'] or 120.,tempo_known=bool(x['fixed_bpm']),midi_tracks=0,midi_notes=0,
                        audio_tracks=len(x['tracks']),audio_events=x['readable'],
                        tracks=[t['name'] for t in x['tracks']],warnings=meta['warnings'])
        if fmt(p)=='acep':
            from pt_aaf import source_session
            try:
                live=source_session(p,Path(tmp))
                aaf['aaf_audio']=dict(**counts(live.rows.values()),warnings=live.warnings,tracks=[t["name"] for t in live.rows.values()])
            except (OSError,ValueError,RuntimeError) as exc:aaf['aaf_error']=str(exc)
        try:s.read()
        except ValueError:
            if 'aaf_audio' not in aaf:raise
            s=live
        if hasattr(s,'live_report'):aaf['live']=s.live_report
        aaf.update(getattr(s,'pattern_losses',{}))
        if hasattr(s,'song_audio'):aaf['song_audio']=s.song_audio
        return dict(**aaf,source_sha256=digest(p),bpm=s.bpm,**counts(s.rows.values()),tracks=[t['name'] for t in s.rows.values()],
                    warnings=s.warnings,outputs=outputs(p.suffix.lower()),cc_skipped=getattr(s,'skipped_cc',0))


def needs_general(p,target):
    if target=='acep' and fmt(p) in ('cpr','npr','xml'):return False
    if fmt(p)=='acep' and target in ('cpr','npr','xml'):
        from ace_file import load_project
        d,_=load_project(p)
        return (any(t.get('type')!='audio' and t.get('patterns') for t in d['tracks'])
                or len(d.get('tempos',[]))!=1 or d.get('timeSignatures')!=[dict(barPos=0,numerator=4,denominator=4)])
    return True


def verify(dest,tracks,work,bpm,rich=False):
    kind=fmt(dest)
    expected=counts(tracks)
    if kind=='logicx':
        import logic_project as lp
        cnt=lp.Session(lp.main_data(dest)).report()['counts']
        need(cnt.get('note',0)==expected['midi_notes'] and cnt.get('audio_region',0)==expected['audio_events'],'Logic region count mismatch')
        need(cnt.get('cc',0)==expected['midi_cc'] and cnt.get('pitch_bend',0)==expected['midi_bends'],
             'Logic CC or pitch bend count mismatch')
        return
    r=Session(dest,work)
    r.with_cc=kind in ('cpr','npr','mid','dawproject','rpp')
    r.rich=rich
    r.logic_controls=kind in ('cpr','npr') and bool(expected['midi_bends'])
    r.read()
    got=counts(r.rows.values())
    need(all(expected[k]==got[k] for k in ('midi_notes','audio_events')),f'输出回读不一致 · {expected} / {got}')
    def score(rows):
        return sorted((n['pitch'],round(n['start'],7),n['duration']) for t in rows for n in t.get('notes',[]))
    tick=60/bpm/(48 if kind in ('mmp','mmpz') else 480)
    if r.logic_controls:need(expected['midi_bends']==got['midi_bends'],'Pitch bend count mismatch')
    if rich:
        from rpp_transfer import verify as verify_extra
        verify_extra(tracks,r.rows.values(),tick+.0001)
    if expected['midi_cc'] or got['midi_cc']:
        from migration_cc import verify as verify_controllers
        verify_controllers(tracks,r.rows.values(),tick+.0001)
    for (a,x,l),(b,y,m) in zip(score(tracks),score(r.rows.values())):
        need(a==b and abs(x-y)<=tick+.0001 and abs(l-m)<=tick+.0001,'音符音高、位置或时值回读失败。')
    clips=lambda rows:sorted((a['start'],a['duration'],a['offset']) for t in rows for a in t.get('events',[]))
    for a,b in zip(clips(tracks),clips(r.rows.values())):
        need(max(abs(x-y) for x,y in zip(a,b))<=(max(.001,tick) if kind=='flp' else .001),'音频片段时间回读不一致。')


def _publish_exchange(pending,dest,source,original,log):
    """A reader without FILE_SHARE_DELETE can block Windows rename after validation."""
    delays=(.1,.2,.4,.8,1.,1.,1.,1.)
    for attempt in range(len(delays)+1):
        if attempt:
            need(digest(source)==original,'等待期间源文件已变更，请重新转换。')
        try:
            pending.rename(dest)
            return
        except OSError as exc:
            if getattr(exc,'winerror',None) not in (5,32,33):raise
            if attempt==len(delays):
                raise RuntimeError(f'DAWproject 已核验，无法移入结果目录。请关闭占用文件的程序并检查写入权限后重试。'
                                   f' [WinError {exc.winerror}] {dest.parent}') from exc
            if not attempt:log('正在等待 Windows 释放临时工程，稍后自动重试…')
            time.sleep(delays[attempt])


def transfer(p,parent,target,log,*,bake_fades=False,logic_stacks=None,logic_review=None):
    import logic_import
    p=Path(p).resolve(strict=True)
    parent=Path(parent).resolve()
    need(not any(x.suffix.lower()=='.logicx' for x in (parent,*parent.parents)),'请选择 Logic 工程包外的目录。')
    need(target in outputs(p.suffix.lower()),'请选择不同且受支持的目标格式。')
    need(logic_review is None or (fmt(p)=='logicx' and target in ('cpr','npr')),'Logic 核对项仅适用于转入 CPR / NPR。')
    original=digest(p)
    log('正在读取轨道、音符和音频片段…')
    scratch=parent if fmt(p) in ('ptx','aaf') or target=='dawproject' else None
    if scratch:scratch.mkdir(parents=True,exist_ok=True)
    # Python 3.10 may recurse into a locked file on cleanup and mask the original
    # sharing error with WinError 267. Do not let cleanup override the transfer result.
    temp_options=dict(dir=scratch,ignore_cleanup_errors=target=='dawproject')
    with tempfile.TemporaryDirectory(prefix='qd-read-',**temp_options) as a,tempfile.TemporaryDirectory(prefix='qd-check-',**temp_options) as b:
        if target=='ptx':
            import ptx_export
            return ptx_export.export(ptx_export.source_session(p,Path(a)),parent,log,original)
        if target=='aaf':
            from pt_aaf import source_session,export
            return export(source_session(p,Path(a)),parent,log,original)
        s=Session(p,Path(a))
        if fmt(p)=='logicx' and target in ('cpr','npr'):
            import logic_arrangement
            arr=logic_arrangement.probe(p,original,logic_review)
            if arr:return logic_arrangement.convert(p,parent,target,log,original,arr,logic_stacks)
            need(logic_review is None,'Logic 核对项需要可识别的扩展编排。')
            need(logic_stacks is None,'Confirmed folders require a recognized Logic d109 arrangement')
        s.target=target
        s.read()
        tracks=list(s.rows.values())
        found=counts(tracks)
        fades=None
        if fmt(p)=='acep' and target=='dawproject':
            from exchange_media import prepare_fades
            if bake_fades:log('正在将淡化写入独立音频片段…')
            fades=prepare_fades(s,tracks,bake_fades)
            if fades['events']:
                s.warn('渐入渐出已按时长用平滑 S 曲线写入音频。片段可移动，原淡化手柄不可编辑。请勿重复添加淡化。' if bake_fades else
                       '已写入片段淡化时长。若接收软件忽略淡化，请重新转换并勾选「将淡化写入音频」。')
            s.warn('ACE → DAWproject · 片段增益与推子、主输出合并为轨道电平，片段间的差值写入 WAV。保留静态声像。未迁徙音源、效果器、自动化、CC 和路由。')
        elif s.rich:
            s.warn(f"已读取 {found['midi_cc']} 个 CC 和 {found['midi_bends']} 个弯音点。MIDI 控制点保留事件值，不复制曲线张力。未重建插件、总线与路由。")
            if target in ('cpr','npr','mid'):
                s.warn('未写入轨道自动化与 MIDI 轨混音。原值见转换结果中的 source_mix。')
            if target=='dawproject':
                from rpp_transfer import gain_audio
                gain_audio(tracks,Path(a),s.warn)
        elif s.logic_controls:
            s.warn(f"已读取 {found['midi_cc']} 个 CC 和 {found['midi_bends']} 个弯音点，保留事件与通道。请在目标宿主核对音源、路由和播放效果。")
        elif s.with_cc:
            s.warn(f"已读取 {found['midi_cc']} 个 MIDI CC 点，按 7 位值和事件通道写入。未重建自动化曲线、音源、效果器、路由和特殊轨道。请在目标宿主核实 CC 数量。")
        elif not hasattr(s,'ptx'):s.warn('试用迁徙 · 请在目标 DAW 核对。仅重建可识别的音符和音频片段，未还原音源、效果器、CC、自动化、混音、路由和特殊轨道。')
        if hasattr(s,'ptx'):s.warn(f'输出速度 {s.bpm:g} BPM，按 4/4 拍定位。片段、音量控制点和场景标记详见 PTX-编辑信息.json。')
        elif hasattr(s,'from_logic'):s.warn('按 Logic 速度图和拍号定位，保留可读取的普通音符片段与本地 WAV。')
        elif hasattr(s,'logic_clock'):s.warn('已写入分段固定速度及拍号，Logic 的 BPM 保留四位小数。')
        else:s.warn('输出使用固定速度和 4/4 拍。请保留原始媒体与工程。')
        if target in ('mid','mmp','mmpz'):
            if found['audio_events']:s.warn('此目标不包含音频，已跳过音频片段。')
            tracks=[t for t in tracks if t['type']=='midi']
        if target in ('mmp','mmpz'):
            for t in tracks:
                t['notes']=[n for n in t['notes'] if 12<=n['pitch']<=119]
            tracks=[t for t in tracks if t['notes']]
            if counts(tracks)['midi_notes']<found['midi_notes']:s.warn('跳过 LMMS 键域外音符。')
            s.warn('LMMS 使用 48 PPQ 和默认音源，请复核音高与短音符。')
        if target=='xml':
            if found['midi_notes']:s.warn('Steinberg 轨道存档仅转写 WAV。保留音符可改选 CPR、NPR 或 DAWproject。')
            tracks=[t for t in tracks if t['type']=='audio']
        need(tracks,'没有能写入目标格式的素材。纯音频请选择 CPR、NPR、FLP、ACEP、RPP 或 DAWproject，纯音符请勿选择 XML。')
        parent.mkdir(parents=True,exist_ok=True)
        folder=Path(tempfile.mkdtemp(prefix='QQ Daddy - '+target.upper()+' - ',dir=parent))
        dest=folder/('Project.'+target)
        log('正在建立新工程 · '+target.upper())
        if target in ('cpr','npr','rpp','acep','xml'):
            copied={}
            for t in tracks:
                for event in t.get('events',[]):
                    src=Path(event['path'])
                    if src.is_relative_to(Path(a)):
                        if src not in copied:
                            q=folder/'Media'/('Audio-%04d.wav'%(len(copied)+1))
                            q.parent.mkdir(exist_ok=True)
                            shutil.copyfile(src,q)
                            copied[src]=q
                        event['path']=str(copied[src])
        if target in ('npr','cpr') and hasattr(s,'from_logic'):
            import rich_native
            rich_native.write(dest,tracks,s.bpm,s.warn,*s.from_logic)
        elif target in ('npr','cpr') and s.rich:
            import rich_native
            rich_native.write(dest,tracks,s.bpm,s.warn)
        elif target in ('npr','cpr'):
            from native_create import create_from_request
            create_from_request(dict(op='create_project',destination=str(dest),tracks=tracks,bpm=s.bpm))
        elif target=='acep' and hasattr(s,'ptx'):
            emit.ace(dest,tracks,s.bpm,s.ptx)
        elif target=='flp':
            import fl_project
            if round(s.bpm,3)!=s.bpm:s.warn('FL 拍速保留三位小数，按秒保留事件位置。')
            s.bpm=round(s.bpm,3)
            fl_info=fl_project.write(dest,tracks,s.bpm)
            s.warn(fl_project.WARNING)
            if found['audio_events']:s.warn('FL 音频片段按原区间另存为 24 位 WAV。')
        elif target=='logicx':
            dp=p
            if fmt(p)!='dawproject':
                dp=Path(a)/'transfer.dawproject'
                emit.exchange(dp,tracks,s.bpm)
            data=logic_import.generate(dict(op='logic.import',source=str(dp),source_sha256=sha(dp),destination=str(dest)),native_clock=getattr(s,'logic_clock',None),
                                       native_tracks=tracks if s.logic_controls else None)
            for w in data.get('warnings',[]):s.warn(w)
        elif target=='xml':
            from app import convert
            temp=Path(a)/'Transfer.acep'
            emit.ace(temp,tracks,s.bpm)
            result=convert(temp,folder,log,compatible=True)
            dest=Path(result['xml'])
            for w in result.get('warnings',[]):s.warn(w)
        elif target=='dawproject':
            # Validate our own ZIP without applying the external archive extraction cap.
            pending=Path(b)/'Project.dawproject'
            emit.exchange(pending,tracks,s.bpm)
            log('正在核对 DAWproject 内的编排和音频…')
            from exchange_media import verify_exchange
            large=verify_exchange(pending,tracks,s.bpm)
            if large:
                s.warn('大型 DAWproject 已逐项核对编排及音频。当前 QQ Daddy 作为外部文件重新导入时仍有 512 MiB 限制。')
            else:
                verify(pending,tracks,Path(b),s.bpm,s.rich)
        else:
            {'mid':emit.midi,'acep':emit.ace,'mmp':emit.lmms,'mmpz':emit.lmms,
             'rpp':emit.rpp}[target](dest,tracks,s.bpm)
        if target!='dawproject':
            verify(dest,tracks,Path(b),s.bpm,s.rich)
        need(digest(p)==original,'源文件已变更，请重新转换。')
        if target=='dawproject':_publish_exchange(pending,dest,p,original,log)
        result=dict(version=VERSION,source=str(p),source_sha256=original,format=target,status='complete',
                    experimental=True,readback_verified=True,host_open_verified=False,
                    output_directory=str(folder),project=str(dest),output_sha256=digest(dest),
                    source_counts=found,**counts(tracks),bpm=s.bpm,warnings=s.warnings)
        if hasattr(s,'live_report'):
            result['live']=s.live_report
            if any(s.live_report[k] for k in ('skipped','pitch_omitted','disabled')):result.update(partial=True,status='partial')
        if s.logic_controls:
            result['logic_midi']=dict(readback_verified=True,controls_only_tracks=sum(
                1 for t in tracks if t['type']=='midi' and not t['notes'] and (t.get('cc') or t.get('bends'))))
        if hasattr(s,'from_logic'):result.update(tempo_points=len(s.from_logic[0]),meter_points=len(s.from_logic[1]))
        if hasattr(s,'logic_clock'):result.update(tempo_points=len(s.logic_clock[0].rows),meter_points=len(s.logic_clock[1]))
        if s.rich:
            result['source_mix']=[dict(index=i,**{k:t[k] for k in ('name','volume','pan','muted','automation') if k in t}) for i,t in enumerate(s.rows.values())]
            if target in ('cpr','npr','mid') and any(t.get('automation') or t['type']=='midi' and (t.get('volume',1)!=1 or t.get('pan') or t.get('muted')) for t in tracks):
                result.update(partial=True,status='partial')
        if hasattr(s,'song_audio'):
            result['song_audio']=s.song_audio
            if s.song_audio['skipped']:result.update(status='partial',partial=True)
        if s.with_cc:
            from migration_cc import report
            result.update(cc_by_controller=report(tracks),cc_skipped=s.skipped_cc)
            if s.skipped_cc:result.update(partial=True,status='partial')
        if hasattr(s,'ptx'):
            result.update(ptx=s.ptx,tempo_known=bool(s.ptx.get('fixed_bpm')),partial=bool(s.ptx['skipped']))
            (folder/'PTX-编辑信息.json').write_text(json.dumps(dict(
                source_sha256=original,sample_rate=s.ptx['sample_rate'],markers=s.ptx['markers'],
                tracks=s.ptx['tracks'],mix=s.ptx['mix'],clips=s.ptx_entries),
                ensure_ascii=False,indent=2),encoding='utf8')
            if result['partial']:
                result['status']='partial'
        result.update(getattr(s,'pattern_losses',{}))
        if target=='flp':result.update(fl_version=fl_info['fl_version'],media=fl_info['media'],ppq=fl_info['ppq'])
        if target=='acep':result['ace_project']=str(dest)
        if fades is not None:result['dawproject_fades']=fades
        if target=='xml':result['xml']=str(dest)
        (folder/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        (folder/'迁徙说明.txt').write_text(f"QQ Daddy {VERSION} · {target.upper()}\n{dest.name}\nMIDI {result['midi_notes']} 个音符 · CC {result['midi_cc']} 个点 · 音频 {result['audio_events']} 个片段\n\n"+'\n'.join(s.warnings),encoding='utf8')
        for w in s.warnings[:10]:log(w)
        if hasattr(s,'ptx') and s.ptx['skipped']:log(f"PTX · {s.ptx['readable']} / {s.ptx['clips']}")
        log('已回读 · '+str(dest))
        return result
