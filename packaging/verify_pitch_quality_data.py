"""Reproduce the frozen research excerpts. Private evaluation media stays in --directory."""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import sys
import wave
import xml.etree.ElementTree as ET

from verify_pitch_quality_remote import dataset
from verify_pitch_quality_synth import synth_cases

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'App' / 'prism' / 'midi'))
from read_midi import Cursor, TempoMap, read_midi, track_events

BASS = {'dev': [2, 6], 'holdout': [9, 12, 16]}
GUITAR = {
    'dev': ['00_BN1-129-Eb_solo', '01_Funk2-108-Eb_comp'],
    'holdout': ['03_Rock3-117-Bb_solo', '04_Jazz2-110-Bb_comp', '05_SS3-84-Bb_comp'],
}
PIANO = {'dev': ['Wolfgang Amadeus Mozart'], 'holdout': ['Robert Schumann', 'Claude Debussy']}
PROTOCOL = 'qq-pitch-project-eval-1'
FROZEN_MANIFEST = {
    'dev': 'b7838c65211fa21a67ccb227337cb650fa5a94b7827cd264c2e32c53aeeda369',
    'holdout': '9f939d2c29dc8bd0c6f9a8bd453ed02adf7c2cc6494729cbf3276d3d26052cd0',
}


def digest(raw):
    return sha256(raw).hexdigest()


def save_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf8')


def note(key, start, end, **extra):
    return {'pitch_midi': int(key), 'start_s': float(start), 'end_s': float(end), **extra}


def excerpt(archive, member, wav, origin, duration):
    with archive.open(member) as stream, wave.open(stream, 'rb') as source:
        rate = source.getframerate()
        first = round(origin * rate)
        last = min(source.getnframes(), first + round(duration * rate))
        source.setpos(first)
        n, width = source.getnchannels(), source.getsampwidth()
        data = source.readframes(last - first)
    if len(data) != (last - first) * n * width or last <= first:
        raise ValueError(f'Incomplete public audio excerpt: {member}')
    with wave.open(str(wav), 'wb') as sink:
        sink.setparams((n, width, rate, last - first, 'NONE', 'not compressed'))
        sink.writeframes(data)
    return first / rate, (last - first) / rate


def in_excerpt(rows, origin, duration):
    end = origin + duration
    return [{**r, 'start_s': r['start_s'] - origin, 'end_s': r['end_s'] - origin,
             **({'key_end_s': r['key_end_s'] - origin} if 'key_end_s' in r else {})}
            for r in rows if origin <= r['start_s'] < end]


def record(wav, label, member, url, annotation, notes, duration, start=0, end=None, **extra):
    notes = sorted(notes, key=lambda r: (r['start_s'], r['pitch_midi'], r['end_s']))
    if any(not 0 <= r['pitch_midi'] <= 127 or not math.isfinite(r['end_s'])
           or not 0 <= r['start_s'] < r['end_s'] for r in notes):
        raise ValueError(f'Invalid source note in {wav.name}')
    return {'id': wav.stem, 'class': label, 'wav': wav.name, 'wav_sha256': digest(wav.read_bytes()),
            'source_url': url, 'source_member': member, 'annotation_sha256': digest(annotation),
            'duration_s': duration, 'score_start_s': start, 'score_end_s': duration if end is None else end,
            'reference_notes': notes, **extra}


def bass_cases(folder, cache, split):
    out = []
    with dataset('bass', cache) as archive:
        for index in BASS[split]:
            member = f'audio/{index:03d}.wav'
            wav = folder / f'bass-{index:03d}.wav'
            wav.write_bytes(archive.read(member))
            labels = archive.read(f'annotation/{index:03d}.xml')
            root = ET.fromstring(labels)
            rows = []
            for event in root.iter('event'):
                pitch = int(event.findtext('pitch'))
                start, end = float(event.findtext('onsetSec')), float(event.findtext('offsetSec'))
                if 0 <= pitch <= 127 and end > start:
                    rows.append(note(pitch, start, end, expression=event.findtext('expressionStyle')))
            with wave.open(str(wav), 'rb') as audio:
                duration = audio.getnframes() / audio.getframerate()
            out.append(record(wav, 'electric-bass', member, 'https://zenodo.org/records/7544099',
                              labels, rows, duration, offset_definition='annotated_offsetSec'))
    return out


def guitar_cases(folder, cache, split):
    out = []
    with dataset('guitar-mic', cache) as audio, dataset('guitar-notes', cache) as annotations:
        for name in GUITAR[split]:
            member = name + '_mic.wav'
            wav = folder / ('guitar-' + name + '.wav')
            origin, duration = excerpt(audio, member, wav, 2.0, 16.0)
            labels = annotations.read(name + '.jams')
            rows, beats = [], []
            for lane in json.loads(labels)['annotations']:
                if lane['namespace'] == 'note_midi':
                    for item in lane['data']:
                        start, length = item['time'], item['duration']
                        if length > 0:
                            rows.append(note(round(item['value']), start, start + length))
                if lane['namespace'] == 'beat_position':
                    for i, beat in enumerate(lane['data']):
                        beats.append({'beat': i, 'seconds': beat['time'] - origin})
            out.append(record(wav, 'guitar-' + name.split('_')[-1], member, 'https://zenodo.org/records/3371780',
                              labels, in_excerpt(rows, origin, duration), duration, 0.6, duration - 2.0,
                              source_origin_s=origin, anchors=beats,
                              offset_definition='per-string note_midi JAMS duration'))
    return out


def pedal_notes(path):
    smf = read_midi(path)
    clock = TempoMap(smf['ppq'], smf['tempo_events'])
    raw = Cursor(path.read_bytes())
    raw.chunk()
    switches = defaultdict(list)
    while not raw.at_end():
        kind, chunk = raw.chunk()
        if kind == b'MTrk':
            for tick, status, meta, fields in track_events(chunk):
                if status >> 4 == 11 and fields[0] == 64:
                    switches[(status & 15) + 1].append((tick, fields[1] >= 64))
    sustain = {}
    for channel, events in switches.items():
        times, states = [], []
        for tick, down in sorted(events, key=lambda x: x[0]):
            if not states or states[-1] != down:
                times.append(tick)
                states.append(down)
        sustain[channel] = times, states
    next_start = {}
    rows = []
    for e in reversed(smf['notes']):
        key, channel, off = e['key'], e['channel'], e['end_tick']
        if off is None:
            continue
        ticks, down = sustain.get(channel, ([], []))
        i = bisect_right(ticks, off) - 1
        release_tick = ticks[i + 1] if i >= 0 and down[i] and i + 1 < len(ticks) else off
        cut = next_start.get((channel, key), release_tick)
        end_tick = min(release_tick, cut)
        if end_tick > e['start_tick']:
            rows.append(note(key, e['start_file_sec'], clock.seconds(end_tick),
                             key_end_s=e['end_file_sec'], velocity=e['on_velocity']))
        next_start[channel, key] = e['start_tick']
    return rows


def piano_cases(folder, cache, split):
    out = []
    with dataset('piano', cache) as archive:
        prefix = 'maestro-v3.0.0/'
        table = csv.DictReader(io.StringIO(archive.read(prefix + 'maestro-v3.0.0.csv').decode('utf8')))
        entries = sorted(table, key=lambda row: row['midi_filename'])
        official = 'validation' if split == 'dev' else 'test'
        for composer in PIANO[split]:
            row = next(r for r in entries if r['split'] == official and r['canonical_composer'] == composer)
            labels = archive.read(prefix + row['midi_filename'])
            identifier = 'piano-' + composer.split()[-1].lower()
            path = folder / (identifier + '-reference-original.mid')
            path.write_bytes(labels)
            rows = pedal_notes(path)
            wav = folder / (identifier + '.wav')
            origin = max(0, min(r['start_s'] for r in rows) - 0.75)
            origin, duration = excerpt(archive, prefix + row['audio_filename'], wav, origin, 22.0)
            out.append(record(wav, 'concert-piano', row['audio_filename'],
                              'https://magenta.tensorflow.org/datasets/maestro', labels, in_excerpt(rows, origin, duration),
                              duration, 0.6, duration - 3.0, source_origin_s=origin, official_split=official,
                              work=row['canonical_title'], offset_definition='key release sustained to CC64-up or next same key'))
    return out


def make(directory, split):
    folder = directory / split
    folder.mkdir(parents=True, exist_ok=True)
    cache = directory / 'upstream'
    groups = [bass_cases, guitar_cases, piano_cases, synth_cases]
    with ThreadPoolExecutor(max_workers=len(groups)) as executor:
        work = [(group.__name__, executor.submit(group, folder, cache, split)) for group in groups]
        cases = []
        for label, future in work:
            rows = future.result()
            cases.extend(rows)
            save_json(folder / (label + '.json'), {'protocol': PROTOCOL, 'split': split, 'cases': rows})
            print(split, label, [(r['id'],len(r['reference_notes'])) for r in rows], flush=True)
    manifest = {'protocol': PROTOCOL, 'split': split, 'cases': sorted(cases, key=lambda c: c['id'])}
    canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    if digest(canonical.encode('utf8')) != FROZEN_MANIFEST[split]:
        raise ValueError('Rebuilt audio or annotations differ from the frozen evaluation manifest.')
    save_json(folder / 'manifest.json', manifest)
    print('manifest SHA256', digest((folder / 'manifest.json').read_bytes()), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True, type=Path)
    parser.add_argument('--split', choices=['dev', 'holdout'], required=True)
    args = parser.parse_args()
    make(args.directory, args.split)
