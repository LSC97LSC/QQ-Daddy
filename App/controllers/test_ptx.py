"""Regression against a supplied 12.5.0 session or the ptformat 12.8.3 TestPTX.ptx.
Run with python test_ptx.py <QQ Daddy CLI.exe> <session.ptx>. No running host.
"""
from pathlib import Path
import sys, os, json, subprocess, tempfile, hashlib, shutil


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(exe, sample, work):
    original = digest(sample)
    env = dict(os.environ, PYTHONPATH='', QQ_DADDY_SETTINGS_DIR=str(work/'settings'))
    for name in ('QQ_DADDY_INSTRUMENT_HOST', 'QQ_DADDY_MIDI_RUNTIME', 'QQ_DADDY_AUDIO_RUNTIME'):
        env.pop(name, None)
    proc = subprocess.Popen([str(exe), '--daw-mcp'], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, env=env, cwd=work)
    seq = 0

    def request(method, **params):
        nonlocal seq
        seq += 1
        payload = dict(id=seq, jsonrpc="2.0", method=method, params=params)
        proc.stdin.write((json.dumps(payload)+'\n').encode())
        proc.stdin.flush()
        r = json.loads(proc.stdout.readline())
        assert r.get('id') == seq and 'result' in r, str(r)[:320]
        return r['result']

    def call(name, reject=False, **args):
        z = request('tools/call', name=name, arguments=args)
        assert bool(z.get('isError')) == reject, str(z)[:320]
        if not reject:
            return z['structuredContent']

    try:
        request('initialize', protocolVersion='2025-06-18')
        assert 'ptx_inspect' in [t['name'] for t in request('tools/list')['tools']]
        routes = call('transfer_formats')['routes']
        assert routes['.ptx'] == [t for t in routes['.aaf'] if t!='ptx'] and len(routes['.ptx']) == 8
        assert 'ptx' in routes['.acep'] and 'ptx' not in routes['.ptx']
        fmt = call('project_formats')['formats']
        assert next(f for f in fmt if f['suffix']=='.ptx')['access'] == 'read_only'
        path = str(sample)
        bad = work/'cut.ptx'
        bad.write_bytes(sample.read_bytes()[:90])
        call('ptx_inspect', reject=True, source=str(bad))
        call('ptx_inspect', reject=True, source=path, limit=501)
        page = call('ptx_inspect', source=path, limit=1)
        info = page['ptx']
        assert page['source_sha256'] == original and not info['ptx_writable']
        assert call('transfer_inspect', source=path)['audio_events'] == info['readable']
        assert call('project_summary', source=path)['ptx'] == info
        clips = list(page['clips'])
        while page['next_offset'] is not None:
            assert len(clips) == page['next_offset']
            page = call('ptx_inspect', source=path, offset=len(clips), limit=100)
            assert original == page['source_sha256']
            clips.extend(page['clips'])
        assert len(clips) == info['clips'] == info['readable'] + len(info['skipped'])
        assert [c for c in clips if c.get('reason')] == info['skipped']
        shadow = work/'no-media.ptx'
        shutil.copyfile(sample, shadow)
        missing = call('ptx_inspect', source=str(shadow))
        assert missing['ptx']['readable'] == 0 and missing['ptx']['clips'] == len(clips)
        call('transfer_project', reject=True, source=path, source_sha256='0'*64,
             format='acep', output_dir=str(work))
        call('transfer_project', reject=True, source=str(shadow), source_sha256=original,
             format='acep', output_dir=str(work))
        if sample.name=='TestPTX.ptx' and info['version']=='12.8.3':
            import numpy as np
            import soundfile as sf
            folder = work/'Audio Files'
            folder.mkdir()
            for name, value in [('monoTone.1', 0.125), ('stereoTone.L', 0.25), ('stereoTone.R', -0.5)]:
                sf.write(str(folder/(name+'.aif')), np.full(480000, value), 48000, format='AIFF', subtype='PCM_16')
            result = call('transfer_project', source=str(shadow), source_sha256=original,
                          format='rpp', output_dir=str(work))['result']
            assert result['audio_events']==2 and result['audio_tracks']==2
            assert result['readback_verified'] and not result['partial'] and result['status']=='complete'
            signatures = []
            for path in Path(result['output_directory']).rglob('*'):
                if path.suffix.lower() != '.wav':
                    continue
                data,rate = sf.read(str(path), always_2d=True)
                assert len(data)==480000 and rate==48000 and (data==data[0]).all()
                signatures.append(tuple(data[0]))
            assert sorted(signatures)==[(0.125,), (0.25,-0.5)], signatures
            # A short left leg must omit that whole stereo event and report it once.
            sf.write(str(folder/'stereoTone.L.aif'), np.zeros(479999), 48000, format='AIFF')
            result = call('transfer_project', source=str(shadow), source_sha256=original,
                          format='rpp', output_dir=str(work))['result']
            assert result['status']=='partial' and result['partial'] and result['audio_events']==1
            assert len(result['ptx']['skipped'])==1
            skipped = result['ptx']['skipped'][0]
            assert skipped['source_frames']==479999 and skipped['required_end']==480000
            print('12.8.3 AIFF -> RPP stereo polarity, duration and gain passed')
        assert original == digest(sample)
        print(exe.parent.name, info['version'], len(info['tracks']), info['readable'], len(clips), 'ok')
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='qd-ptx-') as temp:
        check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(temp))

