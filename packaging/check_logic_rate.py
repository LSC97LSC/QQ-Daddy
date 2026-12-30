"""Mixed-rate regression with generated impulses only. Run with the packaged CLI."""
import argparse, hashlib, json, os, struct, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'App'))
from logic_recheck import fixture
import logic_project as lp
from logic_reader import pcm_header


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def conversion(cli, folder):
    project = fixture(folder)
    data = lp.PD.parse(lp.main_data(project))
    cases = [(248062, 0, 41343), (165375, 82687, 82688)]
    expected = [(0, 44999), (89999, 180000)]
    for i, (total, start, span) in enumerate(cases):
        region = next(r for r in data.records if r.tag == b'gRuA' and
                      struct.unpack_from('<I', r.raw, 8)[0] == (30000 + i) << 16)
        b = bytearray(region.raw)
        struct.pack_into('<Q', b, 42, start)
        struct.pack_into('<Q', b, 58, span)
        region.raw = bytes(b)
        raw = bytearray(total * 8)
        for index, amplitude in zip((882, span // 2, span-883), (.06, -.075, .09)):
            struct.pack_into('<ff', raw, (start+index)*8, amplitude, -amplitude)
        head = struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 36+len(raw), b'WAVE', b'fmt ',
                           16, 3, 2, 44100, 352800, 8, 32, b'data', len(raw))
        (project / 'Media' / 'Audio Files' / f'Pulse{i:02d}.wav').write_bytes(head + raw)
    (project / lp.DATA).write_bytes(data.serialize())

    def fingerprint():
        return {f: (sha(f), f.stat().st_mtime_ns) for f in project.rglob('*') if f.is_file()}

    before = fingerprint()
    def call(op, **kw):
        args = dict(op=op, source=str(project), **kw)
        proc = subprocess.run([str(cli), '--project-api', '-'], input=json.dumps(args).encode(),
                              capture_output=True, timeout=240)
        if proc.returncode:
            raise ValueError((proc.stderr + proc.stdout)[-750:])
        return json.loads(proc.stdout)['result']

    results = {}
    for fmt in ('cpr', 'npr'):
        report = call('transfer', format=fmt, output_dir=str(folder))
        dest = Path(report['project'])
        stats = report['logic_transfer']['audio_copy']
        assert (stats['resampled_files'], stats['unchanged_pcm_files'], stats['target_rate']) == (2, 21, 48000)
        assert stats['resampled_regions'] > 2 and len(stats['copies']) == 2
        diff = []
        for proof in sorted(stats['copies'], key=lambda x: -x['source_frames']):
            i = [x[0] for x in cases].index(proof['source_frames'])
            wav = dest.parent / 'Audio' / proof['file']
            info = pcm_header(wav)
            assert (info.channels, info.samplerate, info.frames, info.subtype) == (2, 48000, [269999,180000][i], 'FLOAT')
            raw = wav.read_bytes()[info.data_offset:][:info.frames*8]
            assert hashlib.sha256(raw).hexdigest() == proof['target_pcm_sha256']
            a, b = expected[i]
            span = cases[i][-1]
            errors = []
            for k in (882, span//2, span-883):
                want = round(k*48000/44100)
                peak = max(range(want-8, want+9), key=lambda x: abs(struct.unpack_from('<f', raw, 8*(a+x))[0]))
                l, r = struct.unpack_from('<ff', raw, 8*(a+peak))
                assert peak < b-a and abs(l) > .04 and abs(l+r) < 1e-6
                errors.append(peak-want)
            diff.append(errors)
        assert diff == [[0,0,0],[0,1,1]], diff
        args = dict(target=str(dest), source_sha256=report['source_sha256'], target_sha256=sha(dest))
        v = call('logic.verify_transfer', **args)
        assert v['status'] in ('events_match','limited_match') and not v['different_rows']
        assert v['pcm_verified'] and v['audio_geometry_match'] and v['tempo_match'] and v['meter_match']
        assert v['pcm']['matched'] == 100 and v['pcm']['resampled'] == stats['resampled_regions']
        assert v['midi_part_events_verified'] and not v['host_open_verified']
        # Change an unused tail or head. All regions sharing this file must fail.
        content = wav.read_bytes()
        test = bytearray(content)
        test[info.data_offset+8] ^= 1
        wav.write_bytes(test)
        try:
            changed = call('logic.verify_transfer', **args)
            assert changed['status'] == 'differences' and changed['pcm']['different'] > 1
            assert not changed['pcm_verified'] and changed['audio_geometry_match']
        finally:
            wav.write_bytes(content)
        assert fingerprint() == before
        results[fmt] = dict(pcm=v['pcm'], parts=v['midi_parts']['matched'], max_offsets=diff,
                            altered_copy_blocked=True, source_unchanged=True, host_opened=False)
    return results


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--cli', type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix='qq-rate-') as root:
        print(json.dumps(conversion(args.cli.resolve(strict=True), Path(root).resolve())))
