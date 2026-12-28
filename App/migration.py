"""Common timeline conversion. Native ACE paths stay in app.transfer."""
import json
from pathlib import Path
import tempfile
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
    return dict(midi_notes=sum(len(t.get('notes',())) for t in rows),
                midi_tracks=sum(t['type']=='midi' for t in rows),
                audio_tracks=sum(t['type']=='audio' for t in rows),
                audio_events=sum(len(t.get('events',())) for t in rows))


def inspect(source):
    p=Path(source).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='qd-inspect-') as tmp:
        s=Session(p,Path(tmp)).read()
        return dict(source_sha256=digest(p),bpm=s.bpm,**counts(s.rows.values()),tracks=[t['name'] for t in s.rows.values()],
                    warnings=s.warnings,outputs=outputs(p.suffix.lower()))


def needs_general(p,target):
    if target=='acep' and fmt(p) in ('cpr','npr','xml'):return False
    if fmt(p)=='acep' and target in ('cpr','npr','xml'):
        from ace_file import load_project
        d,_=load_project(p)
        return (any(t.get('type')!='audio' and t.get('patterns') for t in d['tracks'])
                or len(d.get('tempos',[]))!=1 or d.get('timeSignatures')!=[dict(barPos=0,numerator=4,denominator=4)])
    return True


def verify(dest,tracks,work,bpm):
    kind=fmt(dest)
    expected=counts(tracks)
    if kind=='logicx':
        import logic_project as lp
        cnt=lp.Session(lp.main_data(dest)).report()['counts']
        need(cnt.get('note',0)==expected['midi_notes'] and cnt.get('audio_region',0)==expected['audio_events'],'Logic region count mismatch')
        return
    r=Session(dest,work).read()
    got=counts(r.rows.values())
    need(all(expected[k]==got[k] for k in ('midi_notes','audio_events')),f'输出回读不一致 · {expected} / {got}')
    def score(rows):
        return sorted((n['pitch'],round(n['start'],7),n['duration']) for t in rows for n in t.get('notes',[]))
    tick=60/bpm/(48 if kind in ('mmp','mmpz') else 480)
    for (a,x,l),(b,y,m) in zip(score(tracks),score(r.rows.values())):
        need(a==b and abs(x-y)<=tick+.0001 and abs(l-m)<=tick+.0001,'音符音高、位置或时值回读失败。')
    clips=lambda rows:sorted((a['start'],a['duration'],a['offset']) for t in rows for a in t.get('events',[]))
    for a,b in zip(clips(tracks),clips(r.rows.values())):
        need(max(abs(x-y) for x,y in zip(a,b))<=(max(.001,tick) if kind=='flp' else .001),'音频片段时间回读不一致。')


def transfer(p,parent,target,log):
    import logic_import
    p=Path(p).resolve(strict=True)
    parent=Path(parent).resolve()
    need(not any(x.suffix.lower()=='.logicx' for x in (parent,*parent.parents)),'请选择 Logic 工程包外的目录。')
    need(target in outputs(p.suffix.lower()),'请选择不同且受支持的目标格式。')
    original=digest(p)
    log('正在读取轨道、音符和音频片段…')
    with tempfile.TemporaryDirectory(prefix='qd-read-') as a,tempfile.TemporaryDirectory(prefix='qd-check-') as b:
        s=Session(p,Path(a)).read()
        tracks=list(s.rows.values())
        found=counts(tracks)
        s.warn('试用迁徙 · 请在目标 DAW 核对。仅重建可识别的音符和音频片段，未还原音源、效果器、CC、自动化、混音、路由和特殊轨道。')
        s.warn('输出使用固定速度和 4/4 拍。请保留原始媒体与工程。')
        if target in ('mid','mmp','mmpz'):
            if found['audio_events']:s.warn('此目标仅转写 MIDI 音符，音频未迁徙。')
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
        if target in ('npr','cpr'):
            from native_create import create_from_request
            create_from_request(dict(op='create_project',destination=str(dest),tracks=tracks,bpm=s.bpm))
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
            data=logic_import.generate(dict(op='logic.import',source=str(dp),source_sha256=sha(dp),destination=str(dest)))
            for w in data.get('warnings',[]):s.warn(w)
        elif target=='xml':
            from app import convert
            temp=Path(a)/'Transfer.acep'
            emit.ace(temp,tracks,s.bpm)
            result=convert(temp,folder,log,compatible=True)
            dest=Path(result['xml'])
            for w in result.get('warnings',[]):s.warn(w)
        else:
            {'mid':emit.midi,'acep':emit.ace,'mmp':emit.lmms,'mmpz':emit.lmms,
             'rpp':emit.rpp,'dawproject':emit.exchange}[target](dest,tracks,s.bpm)
        verify(dest,tracks,Path(b),s.bpm)
        need(digest(p)==original,'源文件已变更，请重新转换。')
        result=dict(version=VERSION,source=str(p),source_sha256=original,format=target,status='complete',
                    experimental=True,readback_verified=True,host_open_verified=False,
                    output_directory=str(folder),project=str(dest),output_sha256=digest(dest),
                    source_counts=found,**counts(tracks),bpm=s.bpm,warnings=s.warnings)
        if target=='flp':result.update(fl_version=fl_info['fl_version'],media=fl_info['media'],ppq=fl_info['ppq'])
        if target=='acep':result['ace_project']=str(dest)
        if target=='xml':result['xml']=str(dest)
        (folder/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        (folder/'迁徙说明.txt').write_text(f"QQ Daddy {VERSION} · {target.upper()}\n{dest.name}\nMIDI {result['midi_notes']} 个音符 · 音频 {result['audio_events']} 个片段\n\n"+'\n'.join(s.warnings),encoding='utf8')
        for w in s.warnings[:10]:log(w)
        log('已回读 · '+str(dest))
        return result
