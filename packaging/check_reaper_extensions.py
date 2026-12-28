"""REAPER render allowlist. Uses synthetic impulses. Only --host enables real rendering."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
from unittest.mock import patch

from check_reaper_patterns import fixture, impulse, sha
import reaper_render as rr
import product_edition

DEFAULT = '      WATCHER NONE TYPE 0 FOLLOW 0 LEVEL 0 HOLD 0 NOTIFY 1 1\n'
WATCH = '    <OSARA_PEAKWATCHER\n' + DEFAULT * 2 + '    >\n'


def block(contents=''):
    return '  <EXTENSIONS\n' + contents + '  >\n'


def run(args):
    work = Path(tempfile.mkdtemp(dir=args.output, prefix='rpp-ext-')).resolve()
    media = work/'input.wav'
    impulse(media)
    media_hash = sha(media)
    seed = work/'base.rpp'
    fixture(seed, media.name)
    source = seed.read_text(encoding='utf8')
    assert source.endswith('>\n')
    init = source[:-2]
    os.environ['QQ_DADDY_REAPER'] = str(args.host.resolve() if args.host else work/'not-installed/reaper.exe')
    os.environ.update(APPDATA=str(work), LOCALAPPDATA=str(work), QQ_DADDY_SETTINGS_DIR=str(work/'settings'))
    version = product_edition.current.version

    def call(q, via, refusal=None):
        cli = args.cli
        if via == 'cli':
            p = subprocess.run([cli, '--project-api', '-'], input=json.dumps(dict(q, op='reaper.render')).encode(),
                               capture_output=True, timeout=75)
            r = json.loads(p.stdout)
            assert bool(p.returncode) == bool(refusal), (p.returncode, r)
        else:
            request = [dict(id=1, method='initialize', params={'protocolVersion':'2025-06-18'}),
                       dict(method='notifications/initialized'),
                       dict(id=2, method='tools/call', params=dict(name='reaper_render', arguments=q))]
            data = b''.join((json.dumps(dict(row, jsonrpc='2.0'))+'\n').encode() for row in request)
            p = subprocess.run([cli, '--daw-mcp'], input=data, capture_output=True, timeout=75, check=True)
            hello, reply = map(json.loads, p.stdout.splitlines())
            assert hello['result']['serverInfo']['version'] == version
            payload = reply['result']
            assert bool(payload.get('isError')) == bool(refusal), payload
            r = dict(error=payload['content'][0]['text']) if refusal else payload['structuredContent']
        if refusal:
            assert refusal in r['error'], (refusal, r)
        else:
            assert r['version'] == version and 'error' not in r, r
        return r

    def request(path):
        return dict(action='check', source=str(path), destination=str(path.with_suffix('.wav')),
                    start=.125, end=.95, sample_rate=48000, timeout_seconds=35)

    valid = [
        ('ordinary', '', None),
        ('empty', block(), 'empty'),
        ('whitespace', block('   \t\n\n'), 'empty'),
        ('osara', block(WATCH), 'osara_peakwatcher_default'),
        ('tabs', block('\n' + WATCH.replace(' NONE ', '\tNONE\t') + '  \n'), 'osara_peakwatcher_default'),
    ]
    summary = {}
    baseline = None
    for number, (name, extension, expected) in enumerate(valid):
        path = work/(name + '.rpp')
        project = (init + extension + '>\n' if name != 'tabs' else
                   source.replace('  <TRACK\n', extension + '  <TRACK\n'))
        raw = (project.replace('\n','\r\n') if number%2 else project).encode()
        path.write_bytes(raw)
        req = request(path)
        lines, _, _, _, info = rr.inspect_rpp(raw, work)
        assert info.get('extension_block') == expected
        job = work/name
        job.mkdir()
        copy = rr.make_copy(lines, job, .125, .95, 48000).read_text('utf8')
        assert copy.count('<EXTENSIONS') == int(bool(extension))
        assert extension in copy and 'old.wav' not in copy and '$track' not in copy
        assert 'RENDER_NORMALIZE' not in copy and 'RENDER_CFG2' not in copy
        assert 'RENDER_STEMS 0' in copy
        for via in ('cli','mcp'):
            check = call(req, via)
            assert check.get('extension_block') == expected and not check['rendered']
            assert check['expected_frames']==39600 and check['source_sha256']==sha(path)
            assert check['ready']==bool(args.host) and not Path(req['destination']).exists()
        summary[name] = expected
        if args.host:
            render = dict(req, action='render', trusted=True, source_sha256=sha(path))
            result = call(render, 'cli' if name in ('ordinary','empty','tabs') else 'mcp')
            assert result['rendered'] and result.get('extension_block') == expected
            out = Path(req['destination'])
            assert result['verification']['file_verified'] and result['verification']['sha256'] == sha(out)
            with wave.open(str(out), 'rb') as wav:
                assert (wav.getnframes(),wav.getnchannels(),wav.getsampwidth(),wav.getframerate())==(39600,2,3,48000)
                audio = wav.readframes(39600)
            if baseline is None:
                assert any(audio)
                baseline = audio
            assert audio == baseline
        assert path.read_bytes()==raw and sha(media)==media_hash

    refused = {
        'unknown': (block('    <OTHER_EXTENSION\n    >\n'), 'OTHER_EXTENSION'),
        'after': (block(WATCH+'    <OTHER_EXTENSION\n    >\n'), 'OTHER_EXTENSION'),
        'record': (block('    FILE "file.wav"\n'), 'EXTENSIONS'),
        'active': (block(WATCH.replace('NONE','TRACK MASTER',1)), 'OSARA_PEAKWATCHER'),
        'trackfx': (block(WATCH.replace('NONE','TRACKFX MASTER 0',1)), 'OSARA_PEAKWATCHER'),
        'value': (block(WATCH.replace('HOLD 0','HOLD -1',1)), 'OSARA_PEAKWATCHER'),
        'tail': (block(WATCH.replace('1 1\n','1 1 EXTRA\n',1)), 'OSARA_PEAKWATCHER'),
        'one': (block(WATCH.replace(DEFAULT,'',1)), 'OSARA_PEAKWATCHER'),
        'three': (block(WATCH.replace(DEFAULT,DEFAULT*2,1)), 'OSARA_PEAKWATCHER'),
        'duplicate-watcher': (block(WATCH*2), 'EXTENSIONS'),
        'duplicate': (block()*2, 'EXTENSIONS'),
        'header': ('  <EXTENSIONS other\n  >\n', 'EXTENSIONS'),
        'nested': ('  <TRACK\n'+block()+'  >\n', 'EXTENSIONS'),
        'close': (block('   > invalid\n'), 'EXTENSIONS'),
        'truncated': ('  <EXTENSIONS\n', 'incomplete RPP'),
        'bare': (WATCH, 'OSARA_PEAKWATCHER'),
        'queue': (block()+'  <RENDER_QUEUE\n  >\n', 'RENDER_QUEUE'),
        'project-queue': ('  <REAPER_PROJECT_QUEUE\n  >\n'+block(WATCH), 'REAPER_PROJECT_QUEUE'),
        'bay': ('  <REAPER_PROJECT_BAY\n  >\n', 'REAPER_PROJECT_BAY'),
        'project': (block()+'  <SOURCE RPP_PROJECT\n  >\n', 'subproject'),
        'project-file': ('  <SOURCE WAVE\n    FILE "child.rpp"\n  >\n', 'subproject'),
    }
    for name, (extension, reason) in refused.items():
        bad = work/('reject-' + name + '.rpp')
        raw = (init + extension + '>\n').encode()
        bad.write_bytes(raw)
        q = request(bad)
        with patch.object(rr,'launch',side_effect=AssertionError('Unexpected host launch')):
            try:
                rr.execute(dict(q, action='render', trusted=True, source_sha256=sha(bad)))
            except ValueError as exc:
                assert reason in str(exc), (name, exc)
            else:
                raise AssertionError(name)
        if name in ('unknown','active','queue','project'):
            for via in ('cli','mcp'):
                call(q,via,reason)
        assert bad.read_bytes()==raw and not Path(q['destination']).exists()

    # Changing settings after check must not authorize a different source.
    edited = work/'changed.rpp'
    edited.write_text(init+block()+'>\n',encoding='utf8')
    q = request(edited)
    check = call(q,'cli')
    edited.write_text(init+block(WATCH)+'>\n',encoding='utf8')
    with patch.object(rr,'launch',side_effect=AssertionError('Unexpected host launch')):
        try:
            rr.execute(dict(q,action='render',source_sha256=check['source_sha256'],trusted=True))
        except ValueError as exc:
            assert 'hash missing' in str(exc)
        else:
            raise AssertionError('Stale check accepted')
    assert not edited.with_suffix('.wav').exists()
    assert not list(work.glob('qd-reaper-*')) and not (work/'old.wav').exists()
    return dict(version=version, pass_cli_and_mcp=summary, rejected=list(refused),
                stale_hash_blocked=True, source_unchanged=True, render_copy_preserved=True,
                real_host=bool(args.host), pcm_identical=True if args.host else None,
                frames_each=39600 if args.host else None)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--cli',type=Path,required=True)
    p.add_argument('--host',type=Path,help='Explicit separate test REAPER executable')
    args=p.parse_args()
    args.output.mkdir(exist_ok=True,parents=True)
    print(json.dumps(run(args)))
