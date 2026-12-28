"""Portable QQ note documents shared by the agent, the desktop editor and the ARA view."""
import hashlib
import json
import math
import os
from pathlib import Path
from uuid import UUID, uuid4


def plain_note(note):
    return {key: note[key] for key in ('start_s', 'end_s', 'pitch_midi', 'volume')}


def take(score, request):
    label = request.get('take', 'B')
    if label == 'B':
        return score
    if label != 'A':
        raise ValueError('take must be A (Prism) or B (QQ Daddy)')
    ref = score.get('prism_reference')
    if not (isinstance(ref, dict) and ref.get('format') == 'qq-prism-reference-1' and ref.get('engine') == 'Prism'
            and isinstance(ref.get('audio_sha256'), str) and len(ref['audio_sha256']) == 64
            and ref['audio_sha256'] == score.get('audio_sha256') and isinstance(ref.get('notes'), list)):
        raise ValueError('This score has no matching original Prism reference')
    archive=ref.get('archive_sha256','')
    if len(archive)!=64 or any(ch not in '0123456789abcdef' for ch in archive.lower()):
        raise ValueError('Invalid Prism archive identity')
    notes=score.get('prism_note_edits',{}).get('a'+archive.lower(),ref['notes'])
    return dict(ref, notes=notes, original=ref['notes'])


def audio_path(score, source):
    for value in (score.get('audio_relative'), score.get('audio')):
        if not isinstance(value, str) or not value:
            continue
        path = Path(value)
        if not path.is_absolute():
            if '..' in path.parts:
                continue
            path = source.parent / path
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f'Could not locate the WAV for {source.name}')


def validate(score):
    if score.get('format') != 'qq-score-1' or not score.get('id') or not score.get('revision'):
        raise ValueError('Invalid QQ score identity')
    for key in ('id','revision'):
        if str(UUID(score[key])) != score[key].lower():raise ValueError('Expected a dashed score UUID')
    duration = score['duration']
    if not isinstance(duration, (float, int)) or not math.isfinite(duration) or not 0 < duration <= 48*3600:
        raise ValueError('Invalid audio duration')
    for name in ('original', 'notes'):
        rows = score[name]
        if not isinstance(rows, list) or len(rows) > 120000:
            raise ValueError('Invalid note list')
        for note in rows:
            if (not 0 <= note['start_s'] < note['end_s'] <= duration + .00001
                    or type(note['pitch_midi']) is not int or not 0 <= note['pitch_midi'] <= 127
                    or not 0 <= note['volume'] <= 1):
                raise ValueError('Invalid note position, pitch or velocity')
    from beat_grid import BeatGrid
    BeatGrid([(a['beat'], a['seconds']) for a in score['anchors']])
    meter=score['meter']
    if not isinstance(meter,list) or len(meter)!=2 or type(meter[0]) is not int or not 1<=meter[0]<=255 or meter[1] not in (1,2,4,8,16,32):
        raise ValueError('Invalid meter')
    return score


def waveform(wav):
    import numpy as np
    import soundfile as sf
    with sf.SoundFile(wav) as stream:
        step = max(1, math.ceil(stream.frames / 2048))
        data = []
        for block in stream.blocks(blocksize=step*128, dtype='float32', always_2d=True):
            peak = np.max(np.abs(block), axis=1)
            data.extend(int(round(127*min(1, p))) for p in np.maximum.reduceat(peak, np.arange(0, len(peak), step)))
        return data


def pitch_display(archive, region_index, duration, *, directory=None, final_directory=None):
    from pitch_capture import capture
    return capture(archive,region_index,duration,directory=directory,final_directory=final_directory)


def make_score(wav, duration, before, after, report, dest):
    return validate(dict(format='qq-score-1', id=str(uuid4()), revision=str(uuid4()), audio=str(wav),
                         file=str(dest), duration=duration, title=wav.stem, anchors=report['anchors'],
                         meter=report['meter'], waveform=waveform(wav),
                         original=[plain_note(n) for n in before], notes=[plain_note(n) for n in after]))


def encode(score):
    data = json.dumps(validate(score), ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf8')
    if len(data) > 32*1024*1024:
        raise ValueError('QQ score exceeds 32 MiB')
    return data


def execute(req):
    source = Path(req['source']).resolve(strict=True)
    if source.suffix.lower() != '.qqscore' or source.stat().st_size > 32*1024*1024:
        raise ValueError('Expected a QQ score file up to 32 MiB')
    score = validate(json.loads(source.read_bytes()))
    op = req['op']
    if op == 'score.recognize':
        return recognize(score, source, req)
    if op == 'score.pitch':
        from pitch_capture import query
        return query(take(score, req),source,req)
    if op == 'score.reference':
        return attach_reference(score, source, req)
    if op == 'score.export':
        return export(score,source,req)
    if op == 'score.read':
        start, limit = req.get('offset',0), req.get('limit',128)
        if type(start) is not int or start < 0 or type(limit) is not int or not 1 <= limit <= 1024:
            raise ValueError('Invalid page')
        selected = take(score, req)
        rows = selected['original' if req.get('original', False) else 'notes']
        reference = score.get('prism_reference') or {}
        return dict(id=score['id'],revision=score['revision'],duration=score['duration'],anchors=score['anchors'],
                    meter=score['meter'],project_grid=score.get('project_grid'),analysis=score.get('analysis'),
                    take=req.get('take','B'), prism_reference=({key:reference.get(key) for key in
                          ('engine','version','audio_sha256','archive_sha256')} if reference else None),
                    count=len(rows),offset=start,items=rows[start:start+limit])
    if op != 'score.edit' or score['revision'] != req['revision']:
        raise ValueError('The QQ score revision changed or the operation is unknown')
    ops=req['changes']
    if not isinstance(ops,list) or not ops or len(ops)>120000:raise ValueError('Invalid changes')
    selected=take(score,req)
    rows=[dict(note) for note in selected['notes']]
    deleted=set()
    for change in ops:
        kind=change['op']
        if kind=='add':
            rows.append(plain_note(change))
        elif kind in ('delete','update'):
            i=change['index']
            if type(i) is not int or not 0<=i<len(rows) or i in deleted:raise ValueError('Invalid note index')
            if kind=='delete':deleted.add(i)
            else:
                for key in ('start_s','end_s','pitch_midi','volume'):
                    if key in change:rows[i][key]=change[key]
        else:raise ValueError('Unknown note edit')
    rows=[n for i,n in enumerate(rows) if i not in deleted]
    if selected is score:
        score['notes']=rows
    else:
        validate(dict(score,notes=rows))
        score.setdefault('prism_note_edits',{})['a'+selected['archive_sha256'].lower()]=rows
    result=commit(score,source,req)
    result['count']=len(rows)
    return result


def attach_reference(score, source, request):
    from prism_reference import capture_for_score
    from transcription import file_sha
    import tempfile
    if request.get('revision') != score['revision']:
        raise ValueError('The QQ score revision changed')
    if bool(request.get('prism_reference')) == bool(request.get('generate_prism_reference')):
        raise ValueError('Choose one original Prism reference or request a fresh capture')
    if score.get('analysis', {}).get('source') != 'qq_independent':
        raise ValueError('A/B requires a QQ Daddy independent B transcription')
    wav = audio_path(score, source)
    digest = file_sha(wav)
    if score.get('audio_sha256', digest) != digest:
        raise ValueError('Source audio changed since this independent transcription')
    dest = Path(request.get('destination', source)).absolute()
    with tempfile.TemporaryDirectory(prefix='.qq-reference-', dir=dest.parent) as name:
        work = Path(name)
        if request.get('generate_prism_reference'):
            from recognition_profiles import build_prism
            bank, refs=build_prism(request,wav,score['duration'],work,dest.parent,digest)
            reference=refs[request.get('profile','general')]
            score.setdefault('recognition_banks',{})['A']=bank
        else:
            reference = capture_for_score(request, wav, score['duration'], work, dest.parent, digest)
            score.get('recognition_banks',{}).pop('A',None)
        if not reference:
            raise ValueError('No original Prism result was available')
        score['prism_reference'] = reference
        score['audio_sha256'] = digest
        publish_pitch_parts(work, dest.parent)
        return commit(score, source, request)


def merge_recognition(original, edited, detected):
    """Keep added, moved and deleted notes when replacing the previous automatic take."""
    from collections import Counter, defaultdict
    from bisect import bisect_left
    def identity(n):
        return (n['pitch_midi'], *(round(n[k], 8) for k in ('start_s','end_s','volume')))
    remaining = Counter(map(identity, original))
    added = []
    for n in edited:
        key = identity(n)
        if remaining[key]:
            remaining[key] -= 1
        else:
            added.append(n)
    protected = defaultdict(list)
    for n in added:
        protected[n['pitch_midi']].append((n['start_s'],n['end_s']))
    for (pitch,start,end,_),count in remaining.items():
        if count:
            protected[pitch].append((start,end))
    intervals = {}
    for pitch,limits in protected.items():
        merged = []
        for a,b in sorted(limits):
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0],max(merged[-1][1],b))
            else:
                merged.append((a,b))
        intervals[pitch] = ([a for a,_ in merged], [b for _,b in merged])
    result = list(added)
    for n in detected:
        starts,ends = intervals.get(n['pitch_midi'], ((),()))
        i = bisect_left(starts,n['end_s']) - 1
        if i < 0 or ends[i] <= n['start_s']:
            result.append(n)
    return sorted(result,key=lambda n:(n['start_s'],n['pitch_midi']))


def recognize(score, source, req):
    import tempfile
    from transcription import file_sha
    if req.get('revision') != score['revision']:
        raise ValueError('谱面已修改 / Score revision changed')
    sensitivity = req.get('sensitivity')
    if type(sensitivity) not in (int,float) or not 0 <= sensitivity <= 1:
        raise ValueError('灵敏度须介于 0 到 1 / Invalid sensitivity')
    from recognition_profiles import load_entry, build_independent, remember_edits, apply_independent
    take=req.get('take')
    profile=req['profile']
    allowed={'B':('auto','polyphonic','bass','piano'),'A':('general','ac piano','guitar dist')}
    if profile not in allowed.get(take,()):
        raise ValueError('Invalid recognition profile')
    if score.get('analysis',{}).get('source') != 'qq_independent':
        raise ValueError('Expected an independent score')
    bank=score.get('recognition_banks',{}).get(take,{})
    if bank.get('sensitivity')==sensitivity and Path(req.get('destination',source)).resolve().parent==source.parent:
        entry=load_entry(score,source.parent,take,profile)
        if entry is not None:
            if take=='B':
                remember_edits(score)
                apply_independent(score,entry,profile)
            else:
                score['prism_reference']=entry
            return commit(score,source,req)
    if take=='A':
        return attach_reference(score,source,dict(req,generate_prism_reference=True))
    from gui_preferences import load
    wav = audio_path(score,source)
    if file_sha(wav) != score.get('audio_sha256'):
        raise ValueError('原录音已变化 / Source audio changed')
    progress_path = Path(req['progress_file']) if req.get('progress_file') else None
    if progress_path and (progress_path.parent.resolve()!=source.parent or not progress_path.name.startswith('.qq-progress-') or progress_path.suffix!='.txt'):
        raise ValueError('Invalid recognition progress path')
    last_percent = -1
    def progress(fraction):
        nonlocal last_percent
        percent = min(99,round(100*fraction))
        if progress_path and percent>last_percent:
            progress_path.write_text(str(percent),encoding='ascii')
            last_percent = percent
    if progress_path:
        progress_path.touch(exist_ok=False)
    try:
        destination = Path(req.get('destination',source)).resolve()
        with tempfile.TemporaryDirectory(dir=destination.parent,prefix='.qq-pitch-') as directory:
            work=Path(directory)
            bank,entries=build_independent(wav,work,destination.parent,score['audio_sha256'],
                                           req.get('device') or load().get('inference_device','auto'),sensitivity,progress)
            active=score['analysis'].get('algorithm','auto')
            remember_edits(score)
            drafts=score.get('profile_notes',{})
            for key,rows in list(drafts.items()):
                prior=load_entry(score,source.parent,'B',key) if key!=active else {'original':score['original']}
                if prior is not None and key in entries:
                    drafts[key]=merge_recognition(prior['original'],rows,entries[key]['original'])
            if active!=profile and 'B' not in score.get('recognition_banks',{}) and active in drafts:
                drafts[profile]=merge_recognition(score['original'],score['notes'],entries[profile]['original'])
            score.setdefault('recognition_banks',{})['B']=bank
            apply_independent(score,entries[profile],profile)
            publish_pitch_parts(work,destination.parent)
            return commit(score,source,req)
    finally:
        if progress_path:
            progress_path.unlink(missing_ok=True)


def publish_pitch_parts(work, folder):
    from transcription import file_sha
    for part in (*work.glob('*.qqpitch'), *work.glob('Profile-*.qqtake')):
        try:
            os.link(part, folder / part.name)
        except FileExistsError:
            if file_sha(part) != file_sha(folder / part.name):
                raise ValueError('Different pitch data already occupies the sidecar path')


def commit(score, source, req):
    dest=Path(req.get('destination',source)).absolute()
    if dest.suffix.lower()!='.qqscore':raise ValueError('Expected a .qqscore destination')
    if dest.parent != source.parent and not Path(score['audio']).is_absolute():
        score['audio'] = str(audio_path(score, source))
        score.pop('audio_relative', None)
    score['file']=str(dest)
    score['revision']=str(uuid4())
    raw=encode(score)
    if dest!=source and dest.exists():raise FileExistsError(dest)
    import tempfile
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False,prefix='.qq-score-') as tmp:
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
    path=Path(tmp.name)
    try:
        # Both desktop editors and the agent compare revisions under the same Windows mutex.
        with score_lock(dest,score['id']):
            if dest==source:
                if json.loads(source.read_bytes())['revision']!=req['revision']:raise ValueError('Score changed during edit')
                os.replace(path,dest)
            else:
                if dest.exists():raise FileExistsError(dest)
                os.link(path,dest)
    finally:
        path.unlink(missing_ok=True)
    return dict(destination=str(dest),revision=score['revision'],count=len(score['notes']))


from contextlib import contextmanager


def export(score,source,request):
    from beat_grid import BeatGrid
    from transcription import save_midi
    if request.get('revision')!=score['revision']:raise ValueError('The score changed; read it again')
    target=Path(request['destination']).absolute()
    if target.exists():raise FileExistsError(target)
    fmt=target.suffix.lower()
    if fmt == '.qqref':
        if request.get('take','A') != 'A':
            raise ValueError('A .qqref contains the original Prism reference')
        take(score, {'take':'A'})
        import tempfile
        from prism_reference import capture_for_score
        with tempfile.TemporaryDirectory(dir=target.parent, prefix='.qqref-') as scratch:
            work = Path(scratch)
            ref = capture_for_score({'prism_reference':source}, audio_path(score,source), score['duration'],
                                    work, target.parent, score['audio_sha256'])
            tmp = work / target.name
            tmp.write_text(json.dumps(ref,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf8')
            publish_pitch_parts(work, target.parent)
            if os.name == 'nt':os.rename(tmp,target)
            else:os.link(tmp,target)
        return dict(destination=str(target),revision=score['revision'],take='A',notes=len(ref['notes']),
                    archive_sha256=ref['archive_sha256'])
    if fmt not in ('.mid','.cpr','.npr'):raise ValueError('Use .mid, .cpr, .npr or .qqref')
    grid=BeatGrid([(a['beat'],a['seconds']) for a in score['anchors']])
    meta = score.get('project_grid')
    selected = take(score, request)
    if selected is not score and fmt != '.mid':
        raise ValueError('Choose a .mid destination for the original Prism reference')
    notes, meter, signatures = selected['notes'], score['meter'], None
    if meta is not None:
        from transcription import project_notes
        from project_beat_grid import grid_for_export
        grid, meta = grid_for_export(meta)
        notes = project_notes(notes,meta)
        signatures = meta['signatures']
        meter = [signatures[0]['numerator'],signatures[0]['denominator']]
    import tempfile
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.qq-export-') as directory:
        tmp=Path(directory)/target.name
        if fmt=='.mid':
            receipt=save_midi(tmp,grid,notes,meter,signatures)
        else:
            from native_review import project,review_state,verify
            score['file']=str(source)
            wav=audio_path(score,source)
            state=review_state(uuid4(),score)
            tmp.write_bytes(project(target,wav,notes,grid,meter,state,score['duration'],score['id'],project_grid=meta))
            receipt=verify(tmp,wav,notes,state,grid,project_grid=meta)
        if os.name=='nt':os.rename(tmp,target)
        else:os.link(tmp,target)
    return dict(destination=str(target),revision=score['revision'],**receipt)

@contextmanager
def score_lock(path, score_id):
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes as wt
        dll=ctypes.WinDLL('kernel32',use_last_error=True)
        dll.CreateMutexW.argtypes=(ctypes.c_void_p,wt.BOOL,wt.LPCWSTR)
        dll.CreateMutexW.restype=wt.HANDLE
        dll.WaitForSingleObject.argtypes=(wt.HANDLE,wt.DWORD)
        dll.ReleaseMutex.argtypes=(wt.HANDLE,)
        dll.CloseHandle.argtypes=(wt.HANDLE,)
        handle=None
        for namespace in ('Global','Local'):
            handle=dll.CreateMutexW(None,False,namespace+chr(92)+'QQScore-'+score_id)
            if handle:break
        if not handle:raise ctypes.WinError(ctypes.get_last_error())
        try:
            if dll.WaitForSingleObject(handle,5000) not in (0,128):raise TimeoutError('Score is being edited')
            try:yield
            finally:dll.ReleaseMutex(handle)
        finally:dll.CloseHandle(handle)
    else:
        import fcntl
        with path.with_suffix('.qqscore.lock').open('a+b') as handle:
            fcntl.flock(handle,fcntl.LOCK_EX)
            yield
