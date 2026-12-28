"""Recognize a WAV offline and export review scores in source or project time."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import tempfile
from uuid import uuid4

from beat_grid import BeatGrid, detect
from convert_project import VERSION
from parameter_midi import packed, read


def file_sha(path):
    h = hashlib.sha256()
    with path.open('rb') as src:
        for block in iter(lambda: src.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def track_chunk(events):
    out = bytearray()
    last = 0
    for tick,priority,body in sorted(events,key=lambda event:(event[0],event[1])):
        out.extend(packed(tick-last))
        out.extend(body)
        last = tick
    out.extend(b'\x00\xff\x2f\x00')
    return b'MTrk'+struct.pack('>I',len(out))+out


def save_midi(path, grid, notes, meter, signatures=None):
    ppq = 960
    lead_ticks = round(grid.seconds[0]/grid.durations[0]*ppq)
    n,d = meter
    if type(n) is not int or type(d) is not int or not 1<=n<=255 or d not in (1,2,4,8,16,32):
        raise ValueError('Invalid time signature')
    tempos = {0:grid.durations[0]}
    for i,interval in enumerate(grid.durations):
        tempos[lead_ticks+round(grid.beats[i]*ppq)] = interval
    meter_events=[]
    for signature in signatures or [dict(beat=0,numerator=n,denominator=d)]:
        n, d = signature['numerator'], signature['denominator']
        if type(n) is not int or not 1<=n<=255 or d not in (1,2,4,8,16,32,64,128):
            raise ValueError('Invalid project time signature')
        tick = round(signature['beat'] * ppq)
        if tick < 0:
            raise ValueError('Negative meter position')
        meter_events.append((tick,0,b'\xff\x58\x04'+bytes([n,d.bit_length()-1,24,8])))
    for tick,duration in tempos.items():
        meter_events.append((tick,1,b'\xff\x51\x03'+round(duration*1e6).to_bytes(3,'big')))
    events=[]
    for note in notes:
        start=max(0,lead_ticks+round(grid.beat(note['start_s'])*ppq))
        end=max(start+1,lead_ticks+round(grid.beat(note['end_s'])*ppq))
        key=note['pitch_midi']
        velocity=max(1,min(127,round(note['volume']*127)))
        events.extend(((start,1,bytes([0x90,key,velocity])),(end,0,bytes([0x80,key,0]))))
    midi = b'MThd'+struct.pack('>IHHH',6,1,2,ppq)+track_chunk(meter_events)+track_chunk(events)
    path.write_bytes(midi)
    check=read(path)
    count=sum(row.kind=='note' for row in check.rows.values())
    if count!=len(notes):raise ValueError(f'MIDI readback count differs ({count} vs {len(notes)})')
    return {'notes':count,'ppq':ppq,'beat_zero_tick':lead_ticks,'sha256':file_sha(path)}



def timing(req, wav, duration, score_only=False):
    context = None
    if req.get('tempo_source'):
        from project_beat_grid import load_project_grid
        context = load_project_grid(req, duration)
        return context['local_grid'], dict(method='saved_project_conductor', downbeat_confirmed=True), context
    if any(req.get(k) is not None for k in ('project_start_seconds','source_offset_seconds','region_duration_seconds','project_duration_seconds')):
        raise ValueError('Placement requires tempo_source')
    if 'anchors' in req:
        return BeatGrid([(a['beat'], a['seconds']) for a in req['anchors']]), dict(method='supplied_anchors',downbeat_confirmed=True), None
    if not score_only:
        import soundfile as sf
        reference = Path(req.get('beat_reference',wav)).resolve(strict=True)
        if reference != wav:
            with sf.SoundFile(reference) as ref:
                if abs(ref.frames / ref.samplerate - duration) > .1:
                    raise ValueError('Beat reference and stem must share an origin and duration')
        hint = req.get('bpm_hint')
        if hint is not None and not 30 <= float(hint) <= 300:
            raise ValueError('bpm_hint must be 30 to 300')
        try:
            anchors, result = detect(reference, hint)
            result.update(reference_audio=str(reference))
            return BeatGrid(anchors), result, None
        except ValueError as exc:
            if req.get('beat_reference'):
                raise
            reason = str(exc)
    else:
        reason = 'The ARA host supplies the project clock.'
    return BeatGrid([(0,0),(1,.5)]), dict(method='unconfirmed_display_grid', bpm=120,
            downbeat_confirmed=False, review_recommended=True, reason=reason), context


def project_notes(notes, context):
    start, length = context['source_start_s'], context['source_duration_s']
    placement, span = context['project_start_s'], context['project_duration_s']
    scale = span / length
    result = []
    for note in notes:
        a = max(start, note['start_s'])
        b = min(start + length, note['end_s'])
        if a < b:
            a = max(0., placement + (a - start) * scale)
            b = placement + (b - start) * scale
            if b > a:
                result.append(dict(note, start_s=a, end_s=b))
    return result


def align_notes(notes, local, phase, left, right, division, tolerance, scale=1.):
    aligned, changed = [], 0
    for note in notes:
        start, end = note['start_s'], note['end_s']
        beat = (local.beat(start) + phase) * division
        nearest = math.floor(beat+.5) if beat >= 0 else math.ceil(beat-.5)
        shift = local.time(nearest/division - phase) - start
        if (left <= start < right and 1.e-7 < abs(shift) * scale <= tolerance + 1.e-10
                and left <= start+shift and end+shift <= right):
            note = dict(note, start_s=start+shift, end_s=end+shift)
            changed += 1
        aligned.append(note)
    return aligned, changed


def _analysis(req, wav, duration, work, final_directory, audio_digest, progress=None):
    if req.get('archive'):
        from edit.archive_notes import edit_archive_bytes, inspect_archive_bytes
        from pitch_capture import capture
        payload = Path(req['archive']).resolve(strict=True).read_bytes()
        doc = inspect_archive_bytes(payload)
        index = req.get('region',0)
        if ('region' not in req and len(doc['regions']) != 1) or type(index) is not int or not 0 <= index < len(doc['regions']):
            raise ValueError('Select a valid archive region index')
        region = doc['regions'][index]
        if not region['model_present']:
            raise ValueError('No saved analysis in this region')
        fields = region['analysis_fields']
        left, right = fields['modification_start_s'], fields['modification_end_s']
        if left < -.001 or right > duration+.05:
            raise ValueError('Archive region is outside the supplied WAV')
        left, right = max(0.,left), min(duration,right)
        def visible(rows):
            return [dict(n, start_s=max(left,n['start_s']),end_s=min(right,n['end_s']))
                    for n in rows if math.isfinite(n['volume']) and n['start_s']<right and n['end_s']>left]
        before = visible(region['current_notes'])
        after = before
        edited = payload
        if req.get('operations'):
            if req.get('source_sha256') != doc['sha256']:
                raise ValueError('Provide the archive fingerprint for explicit edits')
            edited,_ = edit_archive_bytes(payload,expected_sha256=doc['sha256'], target=region['target'],operations=req['operations'])
            after = visible(inspect_archive_bytes(edited)['regions'][index]['current_notes'])
        display = capture(payload,index,duration,directory=work,final_directory=final_directory)
        return before, after, display, (left,right), dict(archive_source='existing_archive',
                original_archive_sha256=doc['sha256'], edited_archive_sha256=hashlib.sha256(edited).hexdigest())
    if req.get('operations') or 'region' in req:
        raise ValueError('Use score.edit with the resulting QQ score for independent note edits')
    from recognition_profiles import build_independent
    device = req.get('device')
    if device is None:
        from gui_preferences import load
        device = load().get('inference_device','auto')
    bank, profiles = build_independent(wav,work,final_directory,audio_digest,device,.6,progress)
    default = profiles['auto']
    notes = default['original']
    display = {k:v for k,v in default.items() if k!='original'}
    display['analysis'] = dict(default['analysis'],algorithm='auto')
    display['recognition_banks'] = {'B':bank}
    return notes, notes, display, (0.,duration), dict(archive_source='independent_audio', **display['analysis'])


def _make(req, wav, duration, work, score_path, score_only=False, progress=None):
    from score_document import make_score, encode
    division = req.get('subdivision',4)
    if type(division) is not int or division not in (1,2,3,4,6,8,12):
        raise ValueError('Unsupported subdivisions per quarter note')
    tolerance = float(req.get('max_shift_ms',0))/1000
    if not math.isfinite(tolerance) or not 0 <= tolerance <= .5:
        raise ValueError('Invalid maximum onset shift')
    use_reference = bool(req.get('prism_reference') or req.get('generate_prism_reference'))
    if use_reference and req.get('archive'):
        raise ValueError('A/B comparison requires a fresh independent B transcription')
    if req.get('prism_reference') and req.get('generate_prism_reference'):
        raise ValueError('Choose either a saved Prism reference or a fresh original analysis')
    audio_digest = file_sha(wav)
    grid, diagnostic, context = timing(req, wav, duration, score_only)
    before, current, display, (left,right), details = _analysis(req, wav, duration, work, score_path.parent, audio_digest, progress)
    meter = req.get('meter',[4,4])
    phase, scale = 0., 1.
    if context:
        meta = context['metadata']
        meter = meta['source_meter']
        left = max(left,meta['source_start_s'])
        right = min(right,meta['source_start_s']+meta['source_duration_s'])
        phase = meta['quarter_at_source_zero']
        scale = meta['project_duration_s']/meta['source_duration_s']
    if diagnostic['method'] == 'unconfirmed_display_grid':
        tolerance = 0.
    notes,count = align_notes(current,grid,phase,left,right,division,tolerance,scale)
    report = dict(version=VERSION,audio=str(wav),duration_seconds=duration,**details,
                  estimated_grid=diagnostic,anchors=[dict(beat=b,seconds=s) for b,s in zip(grid.beats,grid.seconds)],
                  meter=meter,aligned_onsets=count,max_shift_ms=tolerance*1000,subdivision=division)
    score = make_score(wav,duration,before,notes,report,score_path)
    score.update(display, audio_sha256=audio_digest)
    report['audio_sha256'] = audio_digest
    if use_reference:
        from prism_reference import capture_for_score
        try:
            if req.get('generate_prism_reference'):
                from recognition_profiles import build_prism
                bank, refs = build_prism(req,wav,duration,work,score_path.parent,audio_digest)
                score.setdefault('recognition_banks',{})['A']=bank
                reference=refs[req.get('profile','general')]
            else:
                reference = capture_for_score(req, wav, duration, work, score_path.parent, audio_digest)
        except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
            if not req.get('generate_prism_reference'):
                raise
            report['prism_reference_warning'] = str(exc)
        else:
            if reference is None:
                raise ValueError('Prism returned no reference for the requested audio')
            score['prism_reference'] = reference
            report['prism_reference'] = dict(engine='Prism', version=reference['version'], notes=len(reference['notes']),
                                              audio_sha256=audio_digest, archive_sha256=reference['archive_sha256'])
    if context:
        report['project_grid'] = score['project_grid'] = context['metadata']
    (work/score_path.name).write_bytes(encode(score))
    return score, report, grid, context


def analyze_score(audio, destination, *, report_progress=False, standalone=False):
    import soundfile as sf
    wav = Path(audio).expanduser().resolve(strict=True)
    target = Path(destination).expanduser().absolute()
    if target.suffix.lower() != '.qqscore' or target.exists() or not target.parent.is_dir():
        raise ValueError('Choose a new .qqscore path in an existing folder')
    with sf.SoundFile(wav) as stream:
        duration = stream.frames/stream.samplerate
    with tempfile.TemporaryDirectory(prefix='.qq-analysis-',dir=target.parent) as private:
        work = Path(private)
        last_percent = 10
        def report_inference(fraction):
            nonlocal last_percent
            percent = min(95, 10 + int(85 * fraction))
            if percent <= last_percent:
                return
            # Both files are in this job's unique directory and on the same volume.
            pending = work / 'progress.tmp'
            try:
                pending.write_text(str(percent), encoding='ascii')
                os.replace(pending, target.parent / 'analysis-progress.txt')
                last_percent = percent
            except OSError:
                pass  # Telemetry is optional; a reader may hold the old file open on Windows.

        _,report,_,_ = _make({}, wav, duration, work, target, not standalone,
                             progress=report_inference if report_progress else None)
        from score_document import publish_pitch_parts
        publish_pitch_parts(work, target.parent)
        if os.name=='nt':
            os.rename(work/target.name,target)
        else:
            os.link(work/target.name,target)
    return dict(file=str(target),engine=report['engine'])


def transcribe(req):
    import soundfile as sf
    from native_review import project, review_state, verify
    from review_page import write_review
    from stem_output import _rename_new
    wav = Path(req['audio']).expanduser().resolve(strict=True)
    dest = Path(req['destination']).expanduser().absolute()
    if dest.exists() or not dest.parent.is_dir():
        raise ValueError('Choose a new review folder inside an existing directory')
    with sf.SoundFile(wav) as audio:
        duration, channels = audio.frames/audio.samplerate, audio.channels
    formats = req.get('native_formats',['cpr','npr'])
    if not isinstance(formats,list) or any(f not in ('cpr','npr') for f in formats):
        raise ValueError('native_formats must list cpr and/or npr')
    with tempfile.TemporaryDirectory(prefix='.qq-transcription-',dir=dest.parent) as private:
        work = Path(private)/'review'
        work.mkdir()
        score,report,grid,context = _make(req,wav,duration,work,dest/'Review.qqscore')
        before, after, meter = score['original'],score['notes'],score['meter']
        report.update(original_midi=save_midi(work/'Original.mid',grid,before,meter),
                      edited_midi=save_midi(work/'Edited.mid',grid,after,meter),
                      review='Review.html',notes='Edited.mid',score='Review.qqscore')
        if 'prism_reference' in score:
            a_notes = score['prism_reference']['notes']
            report['prism_reference']['midi'] = dict(file='A-Prism.mid', **save_midi(work/'A-Prism.mid',grid,a_notes,meter))
            report['independent_midi'] = dict(file='Edited.mid', **report['edited_midi'])
        native_grid, native_notes, native_meter, meta = grid, after, meter, None
        if context:
            meta = context['metadata']
            native_grid = context['grid']
            signatures = context['signatures']
            native_meter = [signatures[0]['numerator'],signatures[0]['denominator']]
            native_notes = project_notes(after,meta)
            report['project_midi'] = dict(file='Project.mid',**save_midi(work/'Project.mid',native_grid,native_notes,native_meter,signatures))
        if formats and channels not in (1,2):
            raise ValueError('Native audio review requires mono or stereo WAV')
        if formats and meta and abs(meta['project_duration_s']-meta['source_duration_s']) > 1e-7:
            report['native_skipped'] = 'Native review cannot encode stretched audio. Project.mid preserves the project placement and tempo.'
            formats = []
        if formats:
            report['native_projects'] = {}
            for fmt in dict.fromkeys(formats):
                filename = 'QQ Review.' + fmt
                state = review_state(uuid4(),score)
                target = work/filename
                target.write_bytes(project(dest/filename,wav,native_notes,native_grid,native_meter,state,duration,score['id'],project_grid=meta))
                report['native_projects'][filename]=verify(target,wav,native_notes,state,native_grid,project_grid=meta)
        write_review(work/'Review.html',wav,before,after,grid,report)
        (work/'transcription.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        _rename_new(work,dest)
    return dict(report,directory=str(dest))
