"""New Logic projects and self-contained DAWproject imports. No host or AU loading."""
from dataclasses import replace
import json
import math
from pathlib import Path, PureWindowsPath
import shutil
import tempfile
import wave
import zipfile
from xml.etree import ElementTree as ET

from daw2logic import ir, convert, parser
from daw2logic.audio import content_range_seconds
from daw2logic.time import beats_to_seconds
from logic_project import (PPQ, Session, ascii_name, bpm_value, check_fields,
                           location, main_data, need, note_values, publish)


def member(path):
    parts = path.rstrip('/').split('/')
    need(0<len(path)<=1024 and '\\' not in path and ':' not in path
         and all(p not in ('','.','..') and p==p.rstrip(' .') and not PureWindowsPath(p).is_reserved()
                 for p in parts),'Unsafe or unsupported DAWproject member')
    return Path(*parts)


def fingerprint(src):
    import hashlib
    h = hashlib.sha256()
    with src.open('rb') as file:
        for block in iter(lambda:file.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


IMPORT_LIMIT=512*1024**2

def unpack(src,work,expected):
    need(src.stat().st_size<=IMPORT_LIMIT,'外部 DAWproject 文件超过 512 MiB 导入上限。请拆分后导入。')
    need(fingerprint(src)==expected,'DAWproject 文件已变更。请重新读取工程后再转换。')
    extraction = work/'input'
    extraction.mkdir()
    keys = set()
    with zipfile.ZipFile(src) as archive:
        files = archive.infolist()
        need(len(files)<=10000,'DAWproject 归档超过 10000 项。')
        need(sum(i.file_size for i in files)<=IMPORT_LIMIT,'外部 DAWproject 解压后超过 512 MiB 导入上限。请拆分后导入。')
        for info in files:
            path = member(info.filename)
            key = path.as_posix().casefold()
            need(key not in keys and not (info.flag_bits & 1) and ((info.external_attr>>16)&0xf000)!=0xa000,
                 'Duplicate, encrypted or linked archive member')
            keys.add(key)
            if info.is_dir():continue
            target = extraction/path
            target.parent.mkdir(parents=True,exist_ok=True)
            with archive.open(info) as inp, target.open('xb') as out:
                shutil.copyfileobj(inp,out)
    xml = extraction/'project.xml'
    need(xml.is_file(),'Missing project.xml')
    for file in (xml,extraction/'metadata.xml'):
        if not file.exists():continue
        need(file.stat().st_size<=32*1024**2,'XML too large')
        data = file.read_bytes()
        need(b'<!DOCTYPE' not in data.upper() and b'\x00' not in data,'Use UTF-8 project XML without a DTD')
        doc = ET.fromstring(data)
        for item in doc.iter():
            if item.get('path') is not None:
                member(item.get('path'))
                need(item.get('external','false').lower()!='true','Use embedded media only')
        if file==xml:root=doc
    need(root.tag=='Project' and root.find('Arrangement') is not None, 'Missing DAWproject arrangement')
    for clip in root.findall('.//Clip[@loopEnd]'):
        need(float(clip.get('loopEnd')) + 1e-6 >= float(clip.get('duration','0')) + float(clip.get('playStart','0')),
             'Flatten repeated clips before importing')
    need(all(i.get('timeUnit','beats')=='beats' for i in root.findall('.//Clips')),
         'Requires a beat-based arrangement')
    project = parser.load(src,extract_dir=extraction)
    if project.transport.tempo_map and project.transport.tempo_map[0].time>0:
        project.transport = replace(project.transport,tempo_map=(
            ir.TempoPoint(0,project.transport.tempo),*project.transport.tempo_map))
    if project.transport.tempo_map:
        project.transport = replace(project.transport,tempo=project.transport.tempo_map[0].bpm)
    need(fingerprint(src)==expected,'Source changed during conversion')
    if len(root.findall('.//Note'))!=sum(len(c.notes) for t in project.tracks for c in t.midi_clips):
        project.warnings.append('Some notes outside imported arrangement lanes were omitted.')
    if len(root.findall('.//Audio'))>sum(len(t.audio_clips) for t in project.tracks):
        project.warnings.append('Some audio objects could not be represented. Check imported media and counts.')
    if root.find('.//Points') is not None:
        project.warnings.append('Automation may be omitted or stored as reference data only.')
    if root.find('.//Note[@channel]') is not None:
        project.warnings.append('MIDI channels are not reproduced individually.')
    return project


def new_midi(q,work):
    check_fields(q,['destination','tracks','bpm'])
    tracks = q['tracks']
    need(type(tracks) is list and 1<=len(tracks)<=32,'Choose 1..32 MIDI tracks')
    rows = []
    for i,t in enumerate(tracks):
        need(type(t) is dict and set(t)=={'name','notes'} and type(t['name']) is str and
             0<len(t['name'])<=100 and type(t['notes']) is list and 1<=len(t['notes'])<=10000,
             'Expected a track name and 1..10000 notes')
        notes = []
        for n in t['notes']:
            note_values(n)
            notes.append(ir.Note(n['start_tick']/PPQ,n['duration_ticks']/PPQ,n['pitch'],n['velocity']/127))
        region = ir.MidiClip(0,max(n.time+n.duration for n in notes),tuple(notes),name=t['name'])
        rows.append(ir.Track(str(i),t['name'],'notes','regular',midi_clips=(region,)))
    return ir.Project(ir.Transport(bpm_value(q.get('bpm',120)),4,4), ir.Metadata(),rows,(),work,work)


def normalize(project,native=False):
    aliases = []
    def safe(value,fallback):
        if ascii_name(value):return value
        if value:aliases.append(dict(original=value,alias=fallback))
        return fallback

    exported = [t for t in project.tracks if t.audio_clips or t.midi_clips]
    if len(exported)<len(project.tracks):
        project.warnings.append('Tracks with no supported audio or MIDI clips were omitted.')
    need(1<=len(exported)<=32,'Expected 1..32 tracks with supported audio or MIDI')
    need(sum(len(t.midi_clips)+len(t.audio_clips) for t in exported)<=512,'Too many regions')
    bpm_value(project.transport.tempo)
    for point in project.transport.tempo_map:
        bpm_value(point.bpm)
    need(native or (project.transport.numerator,project.transport.denominator)==(4,4) and
         all((m.numerator,m.denominator)==(4,4) for m in project.transport.meter_map),
         'This importer currently verifies 4/4 only')
    total = 0
    rates = set()
    tracks = []
    for i,t in enumerate(exported,1):
        name = safe(t.name,f'Track {i}')
        mids,auds = [],[]
        for j,c in enumerate(t.midi_clips,1):
            need(0<=c.start<=1000000 and 0<=c.duration<=1000000,'Unsupported MIDI clip position')
            for n in c.notes:
                need(0<=n.pitch<=127 and 0<n.velocity<=1 and round(n.duration*PPQ)>0 and
                     0<=n.time-c.play_start and c.start+n.time-c.play_start+n.duration<1000000,
                     'Unsupported note or clipped note start')
            mids.append(replace(c,name=safe(c.name or name,f'MIDI {i}-{j}')))
        for j,c in enumerate(t.audio_clips,1):
            path = project.extract_dir/member(c.path)
            need(path.is_file() and path.suffix.lower()=='.wav','Requires embedded PCM WAV audio')
            with wave.open(str(path),'rb') as wavefile:
                rate,ch,width = wavefile.getframerate(),wavefile.getnchannels(),wavefile.getsampwidth()
                need(rate in (44100,48000) and ch in (1,2) and width in (2,3),'Unsupported PCM layout')
                start,end = content_range_seconds(c)
                need(0<=start<end<=wavefile.getnframes()/rate+0.001 and 0<=c.start<1000000,
                     'Unsupported audio clip range')
                total += max(end-start,beats_to_seconds(c.duration,project.transport))*rate*ch*width
                need(total<=256*1024**2,'Prepared audio exceeds 256 MiB')
                rates.add(rate)
            need(0<c.duration and c.warps and c.warp_time_unit=='beats' and c.content_time_unit=='seconds',
                 'Audio imports require a beat-to-seconds warp map')
            auds.append(replace(c,name=safe(c.name or name,f'Audio {i}-{j}')))
        tracks.append(replace(t,name=name,midi_clips=tuple(mids),audio_clips=tuple(auds)))
    need(len(rates)<=1,'Use a single audio sample rate')
    project.tracks = tracks
    project.markers = tuple(replace(m,name=safe(m.name,f'Marker {i}')) for i,m in enumerate(project.markers,1))
    if aliases:
        project.warnings.append('Non-ASCII or unsupported labels use aliases. See Media/QQ Daddy/Names.json.')
    if not rates or not any(t.midi_clips for t in tracks):
        project.warnings.append('The Logic template may include an unused audio or instrument track.')
    project.warnings.append('Region lengths may be rounded to bars. Verify instruments, routing and mix in Logic.')
    return aliases


def generate(q,*,native_clock=None,native_tracks=None):
    dest = location(q['destination'],new=True)
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.qq-create-') as tmp:
        work = Path(tmp)
        if q['op']=='logic.import':
            check_fields(q,['destination','source','source_sha256'])
            project = unpack(location(q['source'],'.dawproject'),work,q['source_sha256'])
        else:
            project = new_midi(q,work)
        if native_tracks is not None:
            import logic_controls
            lanes = logic_controls.prepare(project,native_tracks,native_clock)
        if native_clock:
            from logic_arrangement import transport
            transport(project,native_clock)
        aliases = normalize(project,native=bool(native_clock))
        out = work/dest.name
        report = convert(project,out)
        if native_tracks is not None:
            wanted = logic_controls.inject(out,project,lanes)
        if aliases:
            path = out/'Media/QQ Daddy/Names.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(aliases,ensure_ascii=False,indent=2),encoding='utf8')
        session = Session(main_data(out))
        if native_tracks is not None:
            logic_controls.verify(session,wanted)
        info = session.report()
        expected = sorted((round(c.start*PPQ)+round((n.time-c.play_start)*PPQ),n.pitch,
                           max(1,round(n.velocity*127)),round(n.duration*PPQ))
                          for t in project.tracks for c in t.midi_clips for n in c.notes)
        actual = sorted((v['start_tick'],v['pitch'],v['velocity'],v['duration_ticks'])
                        for v in (r['values'] for r in session.rows.values() if r['kind']=='note'))
        need(expected==actual and info['counts'].get('region',0)==report.midi_regions and
             info['counts'].get('audio_region',0)==report.audio_regions,'Logic event readback mismatch')
        if report.audio_regions:
            need(len(list((out/'Media/Audio Files').glob('*.wav')))==report.audio_regions,'Media count mismatch')
        if len(project.transport.tempo_map)<=1:
            need(session.rows['tempo/0']['values']['bpm']==project.transport.tempo,'Tempo verification failed')
        if native_clock:
            need(session.pd.get_tempo_map()==[(round(x.time*PPQ),x.bpm) for x in project.transport.tempo_map]
                 and session.pd.get_meter_map()==[(round(x.time*PPQ),x.numerator,x.denominator) for x in project.transport.meter_map],
                 'Logic transport readback mismatch')
        info['warnings'].extend(report.warnings+report.skipped)
        publish(out,dest)
    return dict(info,destination=str(dest),verified=True,aliases=aliases,source_tracks=len(project.tracks))
