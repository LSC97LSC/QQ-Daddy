"""Round-trip independent conductor fixtures and verify clip/quarter mappings against an analytic schedule."""
import argparse
from bisect import bisect_right
import json
from pathlib import Path
import sys
import tempfile

import mido

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'App'))

# All periods are exactly representable by both IEEE float32 native records and the SMF tempo integer.
B = [0., 4., 7., 11.5]
S = [0., 2., 4.25, 5.9375]
P = [.5, .75, .375, .625]
M = [(0, 4, 4), (4, 3, 4), (10, 5, 8)]


def beat_at(sec):
    i = max(0, bisect_right(S, sec) - 1)
    return B[i] + (sec - S[i]) / P[i]


def time_at(beat):
    i = max(0, bisect_right(B, beat) - 1)
    return S[i] + (beat - B[i]) * P[i]


def write_smf(path):
    project = mido.MidiFile(type=1, ticks_per_beat=960)
    conductor = project.add_track()
    events = [(int(q * 960), mido.MetaMessage('set_tempo', tempo=round(p * 1.e6))) for q, p in zip(B, P)]
    events.extend((int(q * 960), mido.MetaMessage('time_signature', numerator=n, denominator=d)) for q, n, d in M)
    previous = 0
    for tick, message in sorted(events, key=lambda pair: pair[0]):
        conductor.append(message.copy(time=tick - previous))
        previous = tick
    project.add_track('Empty performance')
    project.save(path)


def write_native(path, flag=0, mode=0):
    from native_document import Seed, assemble, pack
    from native_clock_fields import pack_meter_table, pack_tempo_table, rebuild_signature_cache, tempo_trailer
    seed = Seed()
    tempos = [(p, s, beat * 480, flag if i == 1 else 0) for i, (p, s, beat) in enumerate(zip(P, S, B))]
    signatures = [(int(q * 480), n, d) for q, n, d in M]
    seed.edits[619] = (651, [pack_tempo_table(tempos) + pack('fH', 96., mode)])
    seed.edits[669] = (673, [tempo_trailer(len(tempos))])
    seed.edits[716] = (736, [pack_meter_table(signatures)])
    seed.edits[794] = (1055, [rebuild_signature_cache(seed.data[794:1055], signatures)])
    path.write_bytes(assemble(path, [], [], 45, 96, [], seed))


def main(folder):
    from project_beat_grid import load_project_grid

    folder = Path(tempfile.mkdtemp(prefix='clock-validation-', dir=folder))
    duration = 13.2
    records = {}
    placement = [('ordinary', 2.625, .83, 7.7, 7.7), ('stretched', 3.05, 1.25, 7.7, 10.7),
                 ('pre_project_zero', -.52, 1.3, 9.2, 9.2), ('late_project', 7301.7, .2, 10, 10)]
    for ext in ('.mid', '.cpr', '.npr'):
        source = folder / ('Conductor' + ext)
        write_smf(source) if ext == '.mid' else write_native(source)
        for name, at, offset, local_length, project_length in placement:
            req = dict(tempo_source=str(source), project_start_seconds=at, source_offset_seconds=offset,
                       region_duration_seconds=local_length, project_duration_seconds=project_length)
            out = load_project_grid(req, duration)
            g, local, meta = out['grid'], out['local_grid'], out['metadata']
            assert [(r['beat'], r['numerator'], r['denominator'], r['bar']) for r in out['signatures']] == [
                (0, 4, 4, 1), (4, 3, 4, 2), (10, 5, 8, 4)]
            errors = []
            for i in range(501):
                source_time = duration * i / 500
                expected_project_time = at + (source_time - offset) * project_length / local_length
                quarter = beat_at(expected_project_time)
                errors.extend([abs(local.beat(source_time) + meta['quarter_at_source_zero'] - quarter),
                               abs(g.beat(expected_project_time) - quarter)])
                assert abs(local.time(quarter - meta['quarter_at_source_zero']) - source_time) < 1.e-8
                assert abs(g.time(quarter) - expected_project_time) < 1.e-8
            assert max(errors) < 1.e-8, max(errors)
            records[ext[1:] + '-' + name] = dict(points=501, max_quarter_error=max(errors))
    fixed = folder / 'Inactive-track.cpr'
    write_native(fixed, flag=1, mode=1)
    g = load_project_grid({'tempo_source': str(fixed)}, duration)['grid']
    assert abs(g.beat(37.) - 37. * 96 / 60) < 1.e-10
    records['native_fixed_ignores_inactive_ramp'] = True
    ramp = folder / 'Unverified-active-ramp.npr'
    write_native(ramp, flag=1)
    try:
        load_project_grid({'tempo_source': str(ramp)}, duration)
    except ValueError as exc:
        assert 'conductor MIDI' in str(exc)
        records['native_active_ramp_explains_conductor'] = True
    else:
        raise AssertionError('An unsupported native ramp was silently extrapolated')
    (folder / 'results.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf8')
    print(folder)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory', type=Path)
    main(p.parse_args().directory)
