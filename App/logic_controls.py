"""Transfer ordinary MIDI lanes between Steinberg and the known Logic template.
No private sidecar: CC and pitch bend are events in ProjectData itself.
"""
from dataclasses import replace
import struct
from logic_project import DATA, PD, PPQ, Session, main_data, need, u32

ORIGIN = PD.MIDI_NOTE_ORIGIN


def prepare(project, native_tracks, clock):
    """Restore a lane even if the generic importer dropped its empty Notes node."""
    from daw2logic import ir
    scale = project.transport.tempo / 60
    beat = (lambda sec: clock[0].tick(sec) / 480) if clock else (lambda sec: sec * scale)
    tick = lambda sec: round(beat(sec) * PPQ)
    need(len(native_tracks) == len(project.tracks), 'Logic input track count mismatch')
    lanes = []
    for i, (src, track) in enumerate(zip(native_tracks, project.tracks)):
        need(track.id == 'track'+str(i), 'Logic input track order changed')
        if src['type'] != 'midi':
            continue
        events, notes = [], []
        stop = 0
        for n in src['notes']:
            a, b = n['start'], n['start'] + n['duration']
            length = round((beat(b) - beat(a)) * PPQ)
            ch = n.get('channel', 1)
            need(length > 0, 'Note shorter than one Logic tick')
            events.append((tick(a), 'note', ch, n['pitch'], n['velocity'], length))
            notes.append(ir.Note(a*scale, n['duration']*scale, n['pitch'], n['velocity']/127, channel=ch-1))
            stop = max(stop, b)
        for c in src.get('cc', ()):
            events.append((tick(c['start']), 'cc', c['channel'], c['controller'], c['value'], 0))
            stop = max(stop, c['start'] + .001)
        for b in src.get('bends', ()):
            v = b['value']
            events.append((tick(b['start']), 'pitch_bend', b['channel'], v & 127, v >> 7, 0))
            stop = max(stop, b['start'] + .001)
        need(events and not track.audio_clips, 'Empty or ambiguous Logic MIDI track')
        need(all(0 <= t < PPQ*1000000 and 1 <= ch <= 16 and 0 <= x <= 127 and 0 <= y <= 127
                 for t, _, ch, x, y, _ in events), 'Invalid Logic event')
        clip = ir.MidiClip(0, stop*scale, tuple(notes), name=track.name)
        project.tracks[i] = replace(track, midi_clips=(clip,), automation=())
        # State changes before notes, preserving order among controls at a tick.
        events.sort(key=lambda ev: (ev[0], ev[1] == 'note'))
        lanes.append((track.id, events))
    project.warnings[:] = [m for m in project.warnings if m not in (
        'MIDI channels are not reproduced individually.',
        'Automation may be omitted or stored as reference data only.')]
    return lanes


def encode(event, last_note):
    tick, kind, channel, x, y, length = event
    if kind == 'note':
        block = bytearray(PD._enc_note_event(tick, x, y, length, last_note))
        block[0] |= channel - 1
    else:
        block = bytearray(16)
        block[0] = (0xb0 if kind == 'cc' else 0xe0) | (channel - 1)
        struct.pack_into('<I', block, 4, ORIGIN + tick)
        block[12], block[11], block[15] = x, y, 1
        if kind == 'pitch_bend':
            block[10] = x << 1
    return bytes(block)


def inject(out, project, lanes):
    """Only touch the freshly generated, unpublished template, one region per lane."""
    if not lanes:
        return {}
    from daw2logic.logicx_channels import instrument_channels
    stage = Session(main_data(out))
    channels = instrument_channels(stage.pd)
    midi = [t for t in project.tracks if t.midi_clips]
    need(len(midi) == len(lanes), 'Logic MIDI lane omitted')
    wanted = {}
    for i, (track, (src_id, events)) in enumerate(zip(midi, lanes), 1):
        need(track.id == src_id and channels.get(i) in stage.tracks, 'Logic channel mismatch')
        tid, label = stage.tracks[channels[i]]
        rids = [rid for rid, r in stage.rows.items() if r['kind']=='region' and r['track_id']==tid]
        need(label == track.name and len(rids)==1 and tid not in wanted, 'Ambiguous Logic lane')
        rid = rids[0]
        need(rid in stage.regions and stage.rows[rid]['values']['start_tick']==0, 'Unexpected Logic template')
        wanted[tid] = (label, rid, events)
        if all(k == 'note' and ch == 1 for _, k, ch, *_ in events):
            continue
        seq = stage.regions[rid]
        last = max((j for j,e in enumerate(events) if e[1]=='note'), default=-1)
        seq.raw = stage.reframe(seq.raw, [encode(e, j==last) for j,e in enumerate(events)])
        # Template sizes by last note. A CC-only region and a late bend also need a span.
        end = max(e[0]+max(1, e[-1]) for e in events)
        region = stage.records[rid]
        b = bytearray(region.raw)
        size = struct.unpack_from('<H', b, 52)[0]
        at = 120 + size + size%2 - 6
        if u32(b, at) < end:
            bar = 4*PPQ
            struct.pack_into('<I', b, at, ((end + bar - 1)//bar)*bar)
            region.raw = bytes(b)
    (out/DATA).write_bytes(stage.pd.serialize())
    return wanted


def verify(session, wanted):
    """Compare the re-parsed native file to source events, not to intermediate counts."""
    got = {}
    for row in session.rows.values():
        k = row['kind']
        if k not in ('note', 'cc', 'pitch_bend'):
            continue
        tid, v = row['track_id'], row['values']
        need(tid in wanted and wanted[tid][:2] == (row['track'], row['region_id']), 'Logic event on wrong track')
        if k == 'note':
            x, y = v['pitch'], v['velocity']
        elif k == 'cc':
            x, y = v['controller'], v['value']
        else:
            x, y = (v['bend'] + 8192) & 127, (v['bend'] + 8192) >> 7
        got.setdefault(tid, []).append((v['start_tick'], k, v.get('channel', 1), x, y, v.get('duration_ticks', 0)))
    for tid, (_, _, expected) in wanted.items():
        actual = got.get(tid, [])
        need(sorted(expected) == sorted(actual) and
             [e for e in expected if e[1]!='note'] == [e for e in actual if e[1]!='note'],
             'Logic note/CC/pitch bend readback mismatch on '+tid)


def attach(session, rid, tid, name, start, span, payload):
    """Read whole known short-event streams or reject the entire region. Never edit them."""
    if span <= 0 or len(payload)%16 or payload[-16:] != PD.NOTE_QSVE_TAIL:
        return False
    pos, stop, events = 0, len(payload)-16, []
    while pos < stop:
        b = payload[pos:pos+16]
        tag, ch = b[0] & 240, (b[0] & 15)+1
        tick = u32(b, 4) - ORIGIN
        x, y = b[12], b[11]
        if not (0 <= tick < span and x <= 127 and y <= 127 and b[1:4] == bytes(3) and b[15] in (1, 65, 129)):
            return False
        v = dict(channel=ch, start_tick=start+tick)
        pos += 16
        if tag == 0x90:
            if pos+16 > stop or payload[pos+7]!=0x89 or not y or not u32(payload, pos+12):
                return False
            kind = 'note'
            v.update(pitch=x, velocity=y, duration_ticks=u32(payload, pos+12))
            pos += 16
        elif tag == 0xb0:
            kind = 'cc'
            v.update(controller=x, value=y)
        elif tag == 0xe0 and (b[10]>>1) == x:
            kind = 'pitch_bend'
            v.update(bend=x+(y<<7)-8192)
        else:
            return False
        events.append((kind, v))
    for i, (kind, v) in enumerate(events):
        session.add(f'{rid}/{kind}/{i}', kind, name, v, [], track_id=tid, region_id=rid)
    return True
