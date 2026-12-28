"""Smoke-test cross-format MCP transfers using only synthetic files and an isolated output."""
import gzip, json, subprocess, sys, tempfile, wave
from pathlib import Path


def check(cli, work):
    als = work / 'Notes.als'
    als.write_bytes(gzip.compress(b"""<Ableton><LiveSet><Tracks><MidiTrack><DeviceChain><MainSequencer>
    <ClipTimeable><ArrangerAutomation><Events><MidiClip Time="2"><CurrentEnd Value="5"/>
    <Notes><KeyTracks><KeyTrack><Notes><MidiNoteEvent Time="0" Duration="1" Velocity="93"/>
    <MidiNoteEvent Time="1" Duration="1" IsEnabled="false"/></Notes><MidiKey Value="63"/></KeyTrack>
    </KeyTracks></Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable>
    </MainSequencer></DeviceChain></MidiTrack></Tracks></LiveSet></Ableton>"""))
    session = work / 'Audio.ardour'
    session.write_text("""<Session sample-rate="48000"><Sources><Source id="1" name="test.wav"/></Sources>
    <Playlists><Playlist name="one"><Region source-0="1" position="4800" length="9600" start="48"/>
    </Playlist></Playlists></Session>""", encoding='utf8')
    wav = work / 'interchange/Audio/audiofiles/test.wav'
    wav.parent.mkdir(parents=True)
    with wave.open(str(wav), 'wb') as f:
        f.setparams((1, 2, 48000, 0, 'NONE', 'normal'))
        f.writeframes(b'\x01\x00' * 48000)
    proc = subprocess.Popen([str(cli), '--daw-mcp'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    seq = 0

    def request(method, **data):
        nonlocal seq
        seq += 1
        payload = dict(jsonrpc="2.0", id=seq, method=method, params=data)
        proc.stdin.write((json.dumps(payload) + '\n').encode())
        proc.stdin.flush()
        result = json.loads(proc.stdout.readline())
        assert result.get('id') == seq and 'result' in result, result
        return result['result']

    def call(name, reject=False, **args):
        reply = request('tools/call', name=name, arguments=args)
        assert bool(reply.get('isError')) == reject, str(reply)[:500]
        if not reject:
            return reply['structuredContent']

    try:
        request('initialize', protocolVersion='2025-06-18')
        routes = call('transfer_formats')['routes']
        assert len(routes) == 19 and len(routes['.als']) == 12 and 'ptx' in routes['.als'] and 'flp' in routes['.als'] and 'flp' not in routes['.flp']
        assert 'aaf' in routes['.acep'] and 'aaf' in routes['.wav'] and len(routes['.aaf'])==9 and 'ptx' in routes['.aaf']
        assert 'aaf' not in routes['.als'] and 'mid' not in routes['.aaf']
        for source, target, key in [(wav, 'aaf', 'audio_events'), (wav,'ptx','audio_events'), (session,'ptx','audio_events'), (als, 'cpr', 'midi_notes'), (als, 'flp', 'midi_notes'), (session, 'flp', 'audio_events'), (session, 'dawproject', 'audio_events')]:
            meta = call('transfer_inspect', source=str(source))
            assert meta[key] == 1
            args = dict(source=str(source), format=target, output_dir=str(work))
            call('transfer_project', reject=True, source_sha256='0'*64, **args)
            result = call('transfer_project', source_sha256=meta['source_sha256'], **args)['result']
            assert result[key] == 1 and result['readback_verified'] and not result['host_open_verified']
            assert call('transfer_inspect', source=result['project'])[key] == 1
            if target=='aaf':
                assert result['mono_tracks']==2 and result['sample_rate']==48000
                for name,details in result['aaf_files'].items():
                    saved=str(Path(result['project']).with_name(name))
                    info=call('transfer_inspect',source=saved)
                    assert info['audio_events']==1 and info['source_sha256']==details['sha256']
                    result2=call('transfer_project',source=saved,source_sha256=info['source_sha256'],
                                 format='acep',output_dir=str(work))['result']
                    assert result2['audio_events']==1 and result2['readback_verified']
            print(source.suffix, target, key, 'ok')
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='qd-transfer-') as temp:
        check(Path(sys.argv[1]), Path(temp))
