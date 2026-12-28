"""End-to-end source or installed CLI, independent SMF decoder, clipped/unclipped MIDI and editing time checks."""
import argparse
from collections import defaultdict, deque
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

import mido

from verify_pitch_quality_grid import ROOT, B, M, P, beat_at, time_at, write_native, write_smf


def call(command, q):
    result = subprocess.run(command + ['--project-api', '-'], input=json.dumps(q).encode('utf8'),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=360)
    if result.returncode:
        raise AssertionError(result.stdout.decode('utf8', errors='replace') + result.stderr.decode('utf8', errors='replace'))
    return json.loads(result.stdout)


def read_export(path):
    midi = mido.MidiFile(path)
    tempo, meters, notes = [], [], []
    for track in midi.tracks:
        after = 0
        pending = defaultdict(deque)
        for e in track:
            after += e.time
            if e.type == 'set_tempo':
                tempo.append((after, e.tempo))
            if e.type == 'time_signature':
                meters.append((after, e.numerator, e.denominator))
            if e.type == 'note_on' and e.velocity:
                pending[(e.channel, e.note)].append((after, e.velocity))
            if e.type == 'note_off' or e.type == 'note_on' and not e.velocity:
                begin, velocity = pending[(e.channel, e.note)].popleft()
                notes.append((begin, e.note, after, velocity))
        assert not any(pending.values()), 'Unpaired note-ons in project MIDI'
    return midi.ticks_per_beat, tempo, meters, sorted(notes)


def time_edges(note, placement, left, span, stretch):
    start, end = max(left, note['start_s']), min(left + span, note['end_s'])
    return max(0., placement + (start - left) * stretch), placement + (end - left) * stretch


def test(command, wav, directory, source, tolerance, stretch):
    folder = directory / ('run-' + source.suffix[1:])
    with wave.open(str(wav), 'rb') as audio:
        duration = audio.getnframes() / audio.getframerate()
    placement, offset, span = 1.41, .48, 7.78
    assert span + offset < duration
    formats = [] if stretch != 1 else ['cpr', 'npr']
    request = dict(op='transcribe', audio=str(wav), tempo_source=str(source), project_start_seconds=placement,
                   source_offset_seconds=offset, region_duration_seconds=span, project_duration_seconds=span * stretch,
                   subdivision=4, max_shift_ms=tolerance, device='cpu', native_formats=formats, destination=str(folder))
    report = call(command, request)
    score = json.loads((folder / 'Review.qqscore').read_bytes())
    expected, shifted, crosses = [], 0, [0, 0]
    assert len(score['original']) == len(score['notes']) > 5
    for raw, edited in zip(score['original'], score['notes']):
        assert edited['pitch_midi'] == raw['pitch_midi']
        begin, end = raw['start_s'], raw['end_s']
        absolute = placement + (begin - offset) * stretch
        target = time_at(round(4 * beat_at(absolute)) / 4)
        delta_project = target - absolute
        move = delta_project / stretch
        if (offset <= begin < offset + span and 1.e-7 < abs(delta_project) <= tolerance / 1000 + 1.e-10
                and offset <= begin + move and end + move <= offset + span):
            shifted += 1
        else:
            move = 0
        assert abs(edited['start_s'] - begin - move) < 1.e-8
        assert abs(edited['end_s'] - end - move) < 1.e-8
        begin, end = edited['start_s'], edited['end_s']
        crosses[0] += int(begin < offset < end)
        crosses[1] += int(begin < offset + span < end)
        if end > offset and begin < offset + span:
            a, b = time_edges(edited, placement, offset, span, stretch)
            if b > a:
                expected.append((beat_at(a), edited['pitch_midi'], beat_at(b), max(1, min(127, round(edited['volume'] * 127)))))
    assert shifted == report['aligned_onsets']
    if tolerance:
        assert shifted, 'Test did not exercise any quantization'
    resolution, tempo, meters, notes = read_export(folder / 'Project.mid')
    assert tempo == [(round(q * resolution), round(period * 1.e6)) for q, period in zip(B, P)], tempo
    assert meters == [(round(q * resolution), n, d) for q, n, d in M], meters
    ideal = sorted((q * resolution, key, end * resolution, vel) for q, key, end, vel in expected)
    assert len(ideal) == len(notes) > 5
    residual = []
    for (start, key, end, v), (x, k, y, vel) in zip(ideal, notes):
        assert (key, v) == (k, vel)
        residual.extend([abs(start - x), abs(end - y)])
    assert max(residual) <= .500001
    exports = {}
    for fmt in formats:
        entry = report['native_projects']['QQ Review.' + fmt]
        assert len(notes) == entry['notes']
        assert max(abs(entry['audio_event'][k] - want) for k, want in (
            ('project_start_seconds',placement),('source_offset_seconds',offset),('duration_seconds',span))) < 1.e-9
        exports[fmt] = entry['max_onset_error_seconds']
    return dict(original_notes=len(score['original']), exported_notes=len(notes), aligned=shifted,
                crosses_start_and_end=crosses, ppq=resolution, max_midi_rounding_ticks=max(residual),
                native_onset_errors_seconds=exports, engine=score.get('analysis',{}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory', required=True, type=Path)
    p.add_argument('--wav', type=Path, required=True)
    p.add_argument('--cli', type=Path)
    args = p.parse_args()
    work = Path(tempfile.mkdtemp(prefix='project-export-', dir=args.directory))
    command = [str(args.cli)] if args.cli else [sys.executable, str(ROOT / 'App' / 'qq_ai_daddy.py')]
    results = {}
    for suffix, tolerance, stretch in [('mid', 0, 1), ('cpr', 43, 1), ('npr', 43, 1.25)]:
        fixture = work / ('Source.' + suffix)
        write_smf(fixture) if suffix == 'mid' else write_native(fixture)
        results[suffix] = test(command, args.wav, work, fixture, tolerance, stretch)
        print(suffix, results[suffix], flush=True)
    (work / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf8')
    print(work)