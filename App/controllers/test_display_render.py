"""Windows and macOS stdio regression using only a synthetic WAV or the test MCP-Sound fixture.

Example: python test_display_render.py "C:/.../QQ Daddy CLI.exe" --cid <effect CID>
Use --fixture /path/to/MCP-Sound.cpr only with the private synthetic QA project.
"""
import argparse
import base64
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import wave


def check(cli, cid, src):
    p = subprocess.Popen([str(cli), '--daw-mcp'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    counter = 0

    def rpc(method, **params):
        nonlocal counter
        counter += 1
        p.stdin.write((json.dumps(dict(jsonrpc='2.0', id=counter, method=method, params=params))+'\n').encode())
        p.stdin.flush()
        packet = json.loads(p.stdout.readline())
        assert packet['id'] == counter and 'result' in packet, str(packet)[:250]
        return packet['result']

    def call(tool, error=False, **kwargs):
        result = rpc('tools/call', name=tool, arguments=kwargs)
        assert bool(result.get('isError')) == error, str(result)[:260]
        if error:
            return
        if tool == 'render_display':
            row = result['structuredContent']['display']
            assert not row['live_host'] and row['scope'] == 'isolated_offline_reproduction'
            frames = result['content'][1:]
            if row['audio_fallback']:
                assert not frames and not row['same_instance_audio'] and row['status'] == 'unsupported'
            else:
                assert len(frames) == len(kwargs['phases']), row
                for frame in frames:
                    blob = base64.b64decode(frame['data'], validate=True)
                    assert frame['type'] == 'image' and frame['mimeType'] == 'image/png'
                    assert blob.startswith(b'\x89PNG\r\n\x1a\n')
                    assert list(struct.unpack_from('>II', blob, 16)) == row['client_size_px']
        return result['structuredContent']

    fingerprint = hashlib.sha256(src.read_bytes()).hexdigest()
    try:
        version = rpc('initialize', protocolVersion='2025-06-18')['serverInfo']['version']
        tools = [t['name'] for t in rpc('tools/list')['tools']]
        assert len(tools) == len(set(tools)) and 'render_display' in tools
        info = call('render_sources', source=str(src))
        assert info['source_sha256'] == fingerprint
        opts = dict(source=str(src), source_sha256=fingerprint)
        if src.suffix.lower() == '.cpr':
            opts.update(track_id=next(t['track_id'] for t in info['items'] if t['name'] == 'MCP FX'), chain='saved')
        else:
            opts.update(track_id='audio', effects=[dict(cid=cid)])
        rack = call('render_chain', **opts)['chain']
        assert len(rack) == 1 and rack[0]['cid'] == cid
        selection = dict(cid=cid, slot=rack[0]['slot'])
        query = dict(opts, start=.35, seconds=1.2, preroll=.25)
        display = dict(query, **selection, at=.55, phases=['before', 'during', 'end', 'stopped'])
        for bad in [dict(cid='0'*32),dict(source_sha256='0'*64),dict(at=2),dict(phases=['during']*2),
                    dict(seconds=12),dict(region=dict(x=-1,y=0,width=100,height=100))]:
            call('render_display', True, **dict(display, **bad))
        assert call('render_status')['bytes'] == 0
        dry = call('render_segment', **query)
        preview = call('render_display', **display)
        data = preview['display']
        assert data['same_instance_audio'], data
        assert data['preset_sha256'] == rack[0]['preset_sha256']
        assert preview['chain'][0]['compensated_latency'] == dry['chain'][0]['compensated_latency']
        ab = call('compare_renders', before=dry['handle'], after=preview['handle'])
        assert ab['difference']['silent'], ab
        assert call('release_render',handle=dry['handle'])['released']
        assert call('listen_render', handle=preview['handle'], release=True)['released']
        call('listen_render', True, handle=preview['handle'])
        fallback = call('render_display', **dict(display, region=dict(x=3838,y=2158,width=12,height=12)))
        assert fallback['display']['audio_fallback'] and fallback['metrics'] == dry['metrics']
        assert call('release_render',handle=fallback['handle'])['released']
        assert call('render_status')['bytes'] == 0
        assert hashlib.sha256(src.read_bytes()).hexdigest() == fingerprint
        print(json.dumps(dict(version=version, tools=len(tools), cid=cid, source=src.suffix,
                              phases=len(data['samples']), saved_preset=bool(data['preset_sha256']),
                              response=data['during_to_end'], audio_equal=True, bad_region='audio only',
                              released=True)), flush=True)
    finally:
        p.stdin.close()
        assert p.wait(timeout=20) == 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cli', type=Path)
    parser.add_argument('--cid', default='ABCDEF019182FAEB51696E6751736370')
    parser.add_argument('--fixture', type=Path)
    args = parser.parse_args()
    if args.fixture:
        assert args.fixture.name == 'MCP-Sound.cpr'
        check(args.cli, args.cid, args.fixture.resolve(strict=True))
    else:
        with tempfile.TemporaryDirectory() as d:
            source = Path(d)/'Test.wav'
            with wave.open(str(source), 'wb') as f:
                f.setparams((2,2,48000,0,'NONE','not compressed'))
                f.writeframes(b''.join(struct.pack('<hh',v,v) for v in
                    (int(15000*math.sin(2*math.pi*(220 if i<48000 else 1320)*i/48000)) for i in range(96000))))
            check(args.cli, args.cid, source.resolve())
