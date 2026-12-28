"""Write a single-source ARA review directly as Cubase/Nuendo 14 project data."""
import hashlib
import json
import math
import struct
import uuid
import zlib
from pathlib import Path

from native_clock_fields import pack_meter_table, pack_tempo_table, rebuild_signature_cache, tempo_trailer
from native_document import Abstract, BASE, Node, NULL, Seed, assemble, pack, string
from native_score import Score, geometry
from native_xml import event, track, val


def guid():
    return str(uuid.uuid4()).upper()


def midi_properties(seed, channel_name=None):
    fixture = json.loads((BASE/'review-midi-device.json').read_text(encoding='utf8'))
    seed.index['versions'].update(fixture['versions'])

    def decode(part):
        if isinstance(part, str):
            return bytes.fromhex(part)
        if part[0]=='@MTempoTrackEvent': return seed.nodes[611]
        if part[0]=='@MSignatureTrackEvent': return seed.nodes[708]
        if len(part) == 1:
            return Abstract(part[0])
        node = Node(part[0], *(decode(child) for child in part[1]))
        if channel_name and node.kind == 'PMidiChannel':
            old = string('Prism MIDI')
            if not node.parts[0].startswith(old):
                raise ValueError('Unknown native MIDI channel name field')
            node.parts[0] = string(channel_name) + node.parts[0][len(old):]
        return node

    return [decode(item) for item in fixture['parts']]


def encode_note(at, channel_zero, pitch, velocity, duration):
    return (pack('BdBBBH',144,at,channel_zero,pitch,velocity,0)
            + pack('I4sHq4sHd4sHd4sHd4sHq',5,b'GLFX',1,0,b'Pler',4,0.,
                   b'TDRH',4,velocity/127,b'VffO',4,0.,b'adcn',1,0x2000000000)
            + pack('d',duration) + bytes(17))


def midi_track(seed, notes, grid, duration, channel_name=None, *, controllers=(), event_channels=False):
    musical = [pack('I', 0), seed.nodes[611], seed.nodes[708]]
    offset = grid.seconds[0]/grid.durations[0] * 480
    def tick(seconds):
        return max(0., offset + 480 * grid.beat(seconds))
    length = max(tick(duration), max((tick(n['end_s']) for n in notes),default=0.)) + 1.
    events = bytearray()
    pos=0
    def through(seconds):
        nonlocal pos
        while pos<len(controllers) and controllers[pos]['start']<=seconds:
            from native_cc import encode_cc
            c=controllers[pos]
            events.extend(encode_cc(c, tick(c['start'])))
            pos+=1
    for n in sorted(notes, key=lambda n: (n['start_s'], n['pitch_midi'], n['end_s'], n['volume'])):
        if controllers:through(n['start_s'])
        at = tick(n['start_s'])
        velocity = min(127, max(1, round(127*n['volume'])))
        events.extend(encode_note(at, n.get('channel',1)-1 if event_channels else 0,
                                  n['pitch_midi'],velocity,max(.001,tick(n['end_s'])-at)))
    if controllers:through(float('inf'))
    types = ('MMidiNote','MMidiPolyPressure','MMidiAfterTouch','MMidiProgramChange',
             'MMidiController','MMidiPitchBend','MMidiSysex')
    seed.index['versions'].update({kind:0 for kind in types[1:]})
    part = Node('MMidiPart', string('QQ MIDI'), *musical, pack('IB', len(notes)+len(controllers), len(types)),
                Abstract('MMidiEvent'), *(Node(kind) for kind in types), bytes(events))
    clip = Node('MMidiPartEvent', geometry(0, 0, length), Abstract('MPartNode'), part,
                pack('I4sHq', 1, b'treV', 1, 0) + pack('iI', -1, 0))
    listing = Node('MListNode', string('QQ MIDI'), *musical, pack('I', 1), clip)
    return Node('MMidiTrackEvent',geometry(0,0,length),listing,*midi_properties(seed,channel_name))


def attach(seed, audio, state, mod_id):
    track_id, event_id = guid(), guid()
    def attr(key, typ):
        return key + pack('H', typ)
    def text_attribute(key, txt, typ=8, wide=False):
        return [attr(key, typ), Node('CmString', string(txt, wide))]
    listing = audio.parts[1]
    clip = listing.parts[-1]
    # The audio event's first four bytes following its PAudioClip are an attribute count.
    clip.parts[2:3] = [
        pack('I', 8), attr(b'IMXA',18), Node('AXtModificationId',pack('I',2)+string(mod_id,False)+pack('I',1)),
        *text_attribute(b'IUEX',event_id), *text_attribute(b'IUSX','ABCDEF01-A1B2-C3D4-6461-645161676E51'),
        attr(b'OPXA',34), Node('AXtProjectAudioEvent'), *text_attribute(b'UMXA',mod_id),
        attr(b'VtXA',1)+pack('q',2), *text_attribute(b'aNSX','QQ Daddy',0x408,True),
        *text_attribute(b'dISX','com.qingaudio.qqaidaddy.ara.factory.1'), pack('i',-1)]
    existing = audio.parts[2]
    audio.parts[2:3] = [pack('I', int.from_bytes(existing[:4],'big')+2),
                        *text_attribute(b'IUEX',track_id), attr(b'OPXA',34), Node('AXtProjectTrackEvent'),
                        existing[4:]]
    blob = (BASE/'review-ara-component.bin').read_bytes()
    blob = blob.replace(b'1'*36, track_id.encode()).replace(b'2'*36, event_id.encode())
    # These two root attributes hold VST3 component state and ARA document data.
    existing_count = int.from_bytes(seed.data[1963:1967], 'big')
    seed.edits[1963] = (1967, [pack('I',existing_count+2), attr(bytes.fromhex('05723eea'),34),
                              Abstract('FStream'), Node('FMemoryStream',blob),
                              attr(bytes.fromhex('0d8155fd'),34), Node('FMemoryStream',pack('I',len(state))+state)])


def _placement(duration, project_grid):
    if project_grid is None:
        return 0., 0., duration
    start = project_grid['project_start_s']
    offset = project_grid['source_start_s']
    length = project_grid['source_duration_s']
    if not math.isclose(length, project_grid['project_duration_s'], rel_tol=0., abs_tol=1.e-8):
        raise ValueError('原生工程尚未校准音频拉伸，请导出 Project.mid。 / Use Project.mid for stretched clips.')
    # MIDI starts at project tick zero. Trim the same pre-roll from the audio event.
    if start < 0:
        offset -= start
        length += start
        start = 0.
    if length <= 0 or offset < 0 or offset + length > duration + 1.e-8:
        raise ValueError('No valid audible source region at or after project time zero.')
    return start, offset, length


def _meter_points(meter, project_grid):
    if project_grid is None:
        return [(0, *meter)]
    points = []
    for row in project_grid['signatures']:
        tick = round(480 * row['beat'])
        if tick < 0 or tick > 0xffffffff or (points and tick <= points[-1][0]):
            raise ValueError('拍号位置超出原生工程分辨率，请导出 Project.mid。 / Use Project.mid for these meter changes.')
        points.append((tick, row['numerator'], row['denominator']))
    return points


def project(destination, audio_path, notes, grid, meter, state, duration, source_id, project_grid=None):
    """The extension is bound at event creation; the song is referenced in place."""
    seed = Seed()
    versions = {'MMidiTrackEvent':4,'MMidiPartEvent':2,'MMidiPart':2,'MPartNode':0,'MMidiEvent':2,
                'MMidiNote':1,'FStream':0,'FMemoryStream':0,'AXtModificationId':0,
                'AXtProjectAudioEvent':0,'AXtProjectTrackEvent':0}
    seed.index['versions'].update(versions)
    start, offset, length = _placement(duration, project_grid)
    total = max(30., start + length + 5.)
    row = track('QQ Audio',0,[event(audio_path,audio_path.stem,start,length,offset,True,0,0)])
    val(row,'Length',total)
    score = Score.for_tracks(total,seed)
    audio = score.track(row)
    attach(seed,audio,state,str(uuid.UUID(source_id)).upper())
    midi = midi_track(seed,notes,grid,total,channel_name='QQ MIDI')
    lead = grid.seconds[0]/grid.durations[0]*480
    periods = {0.:grid.durations[0]}
    for i,period in enumerate(grid.durations):
        periods[lead+480*grid.beats[i]] = period
    tempos = []
    prev = None
    previous_tick = seconds = 0.
    for tick,period in sorted(periods.items()):
        # Native periods are float32, but tick positions and cached seconds are float64.
        stored_period = struct.unpack('>f', pack('f', period))[0]
        if prev == stored_period:
            continue
        if prev is not None:
            seconds += (tick - previous_tick) * prev / 480
        tempos.append((stored_period, seconds, tick, 0))
        prev, previous_tick = stored_period, tick
    bpm=60/grid.durations[0]
    # References to the tempo object must retain the same Node identity.
    seed.edits[619] = (651, [pack_tempo_table(tempos) + pack('fH', bpm, 0)])
    # In the hash-checked seed, the per-event words follow the tempo attributes.
    seed.edits[669] = (673, [tempo_trailer(len(tempos))])
    signatures = _meter_points(meter, project_grid)
    seed.edits[716] = (736, [pack_meter_table(signatures)])
    seed.edits[794] = (1055, [rebuild_signature_cache(seed.data[794:1055], signatures)])
    raw=assemble(destination,[audio,midi],score.media,total,bpm,[],seed)
    return raw


def reference_state(document_id):
    body=b'QPRMREF\0'+struct.pack('<HH',1,32)+document_id.bytes
    return body+struct.pack('<I',zlib.crc32(body))


def review_state(document_id, score):
    from score_document import encode
    # This writer creates a fresh event with modification version 1 in attach().
    # Existing host projects must use their actual full modification ID instead.
    modification = str(uuid.UUID(score['id'])).upper() + '.1'
    normalized = json.loads(encode(score))
    payload = json.dumps(dict(format='qq-project-scores-1',regions=[dict(modification=modification,score=normalized)]),
                         ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
    if len(payload)>32*1024*1024:
        packed=zlib.compressobj(wbits=31)
        compressed=packed.compress(payload)+packed.flush()
        return (reference_state(document_id)+b'QQSCOREZ'+struct.pack('<I',len(payload))
                +hashlib.sha256(compressed).digest()+compressed)
    return reference_state(document_id) + b'QQSCORE1' + hashlib.sha256(payload).digest() + payload

def verify(path, wav, notes, state, grid, project_grid=None):
    from native_events import Arrangement
    from native_pool import physical_files
    from parameter_native import read
    with Arrangement(path) as arrangement:
        data = bytes(arrangement.view)
        files = physical_files(arrangement)
    if len(files) != 1 or (Path(files[0][1])/files[0][0]).resolve() != wav.resolve():
        raise ValueError('Native project refers to an unexpected source')
    if data.count(state) != 1 or data.count(b'com.qingaudio.qqaidaddy.ara.factory.1') != 1:
        raise ValueError('Native ARA document attachment failed readback')
    idx = read(path)
    import soundfile as sf
    info = sf.info(wav)
    start, offset, length = _placement(info.frames / info.samplerate, project_grid)
    audio_rows = [r for r in idx.rows.values() if r.kind == 'audio' and r.track == 'QQ Audio']
    if len(audio_rows) != 1:
        raise ValueError('Native audio event missing from QQ Audio')
    clip = audio_rows[0]
    audio_values = (clip.second, clip.values.get('source_offset_seconds'), clip.values['duration_seconds'])
    if any(actual is None or abs(actual - wanted) > 1 / info.samplerate
           for actual, wanted in zip(audio_values, (start, offset, length))):
        raise ValueError('Native audio placement, source offset or duration differs')
    if project_grid is not None:
        actual = [(r.tick, r.values['numerator'], r.values['denominator'])
                  for r in idx.rows.values() if r.kind == 'meter']
        if actual != _meter_points(None, project_grid):
            raise ValueError('Native time signatures changed during writing')
    midi = sorted((r for r in idx.rows.values() if r.kind == 'note' and r.track == 'QQ MIDI'),
                  key=lambda r: (r.tick, r.values['pitch'], r.values['end_tick'], r.values['velocity']))
    expected = sorted(notes, key=lambda n:(n['start_s'],n['pitch_midi'],n['end_s'],n['volume']))
    if len(midi)!=len(notes):raise ValueError('Native MIDI note count differs')
    max_error = 0.
    lead = grid.seconds[0]/grid.durations[0]*480
    for row,n in zip(midi,expected):
        expected_end=lead+480*grid.beat(n['end_s'])
        if (row.values['pitch']!=n['pitch_midi'] or row.values['velocity']!=max(1,min(127,round(n['volume']*127)))
                or abs(row.values['end_tick']-expected_end)>0.001 or row.second is None):
            raise ValueError('Native MIDI note or duration differs')
        max_error=max(max_error,abs(row.second-n['start_s']))
    if max_error>0.001:raise ValueError('Native tempo map moved a note by more than one millisecond')
    return {'notes':len(midi),'max_onset_error_seconds':max_error,'embedded_qq_score':True,'embedded_prism':False,
            'audio_event':dict(project_start_seconds=start, source_offset_seconds=offset, duration_seconds=length)}
