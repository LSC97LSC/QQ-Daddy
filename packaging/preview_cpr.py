"""List saved tracks or compare eight seconds offline. Default pre-fader. Does not launch a DAW."""
import argparse
import base64
import io
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import wave
from create_and_verify import INDEX, backend, require
from saved_cpr import digest, write_new


class Local:
    def __init__(self, command):
        self.p = subprocess.Popen([*command, '--daw-mcp'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.lines = queue.Queue()
        self.serial = 0
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            for line in self.p.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def rpc(self, method, **params):
        self.serial += 1
        msg = dict(jsonrpc='2.0', method=method, params=params)
        if not method.startswith('notifications/'):
            msg['id'] = self.serial
        self.p.stdin.write((json.dumps(msg) + '\n').encode())
        self.p.stdin.flush()
        if 'id' not in msg:
            return
        try:
            line = self.lines.get(timeout=180)
        except queue.Empty:
            self.p.kill()
            raise TimeoutError('Local render timeout')
        require(line, 'Local renderer disconnected')
        reply = json.loads(line)
        require(reply.get('id') == self.serial and 'result' in reply, str(reply.get('error', 'Unexpected reply')))
        return reply['result']

    def tool(self, name, **args):
        reply = self.rpc('tools/call', name=name, arguments=args)
        if reply.get('isError'):
            raise RuntimeError(name + ' ' + reply['content'][0]['text'])
        return reply['structuredContent'], reply['content']

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=5)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            self.p.kill()
            self.p.wait()


def listen(client, handle):
    parts, gains = [], []
    for offset in (0, 4):
        info, content = client.tool('listen_render', handle=handle, offset=offset, seconds=4)
        gain = info.get('encoding_gain')
        require(isinstance(gain, (float, int)) and 0 < gain <= 1, 'Unknown audio scaling')
        gains.append(gain)
        block, = [b for b in content if b['type'] == 'audio' and b['mimeType'] == 'audio/wav']
        with wave.open(io.BytesIO(base64.b64decode(block['data'], validate=True))) as w:
            require(w.getparams()[:4] == (2, 2, 48000, 192000), 'Unexpected audio format')
            parts.append(w.readframes(192000))
    # One WAV, one scale. Avoid a gain jump between the two four-second requests.
    common = min(gains)
    if max(gains) != common:
        import struct
        for i, gain in enumerate(gains):
            if gain > common:
                decoded = struct.iter_unpack('<h', parts[i])
                parts[i] = struct.pack('<384000h', *(round(v*common/gain) for v, in decoded))
    data = b''.join(parts)
    require(len(data) == 384000 * 4, 'Incomplete audio')
    return data, common


def preview(client, source, track, args, folder, log):
    key = dict(source=str(source), track_id=track['track_id'], source_sha256=args.sha256)
    handles = []
    try:
        variants = ['dry', 'saved'] if args.saved else ['dry']
        if args.compare_layouts:
            variants = ['mono', 'stereo_balance']
        if args.demo_gain:
            variants.append('gain')
        for variant in variants:
            chain = 'saved' if variant == 'gain' else variant
            if args.compare_layouts:
                chain = 'saved' if args.saved else 'dry'
            log['stage'] = chain + ' render_chain'
            plan, _ = client.tool('render_chain', chain=chain, **key)
            require(plan['track'] == track and not plan['live_host'], 'Wrong preview target')
            require(not plan['chain'] or args.allow_plugins, 'Only use --allow-plugins for trusted plugins')
            overrides = []
            if variant == 'gain':
                log['stage'] = 'render_parameters'
                plugin, = plan['chain']
                require(plugin['cid'] == 'ABCDEF019182FAEB51696E6751736370' and plugin['slot'] == 0,
                        'Demo requires QQ Super Compression as the only insert in slot 1')
                params, _ = client.tool('render_parameters', **key, chain=chain, slot=plugin['slot'],
                                        query='Output Gain')
                param, = [r for r in params['items'] if r['name'] == 'Output Gain']
                overrides.append(dict(slot=plugin['slot'], cid=plugin['cid'], id=param['id'],
                                      name=param['name'], value=0.6))
                log['parameter_before'] = param
            opts = {}
            if args.post_equal_power:
                opts['post_fader'] = {'pan_law': 'equal_power'}
            if args.compare_layouts:
                opts['preview_layout'] = variant
            if args.levels or args.compare_layouts:
                opts['levels'] = True
            if args.input_trim_db is not None:
                opts['input_trim_db'] = args.input_trim_db
            if args.sum:
                opts['sum_tracks'] = args.track[1:]
                for member in args.track[1:]:
                    other, _ = client.tool('render_chain', chain=chain, **dict(key,track_id=member))
                    require(other['track']['track_id'] == member and not other['live_host'], 'Wrong sum target')
                    require(not other['chain'] or args.allow_plugins, 'Use --allow-plugins only for trusted plugins')
            log['stage'] = variant + ' render_segment'
            info, _ = client.tool('render_segment', chain=chain, start=args.start, seconds=8,
                                  preroll=args.preroll, changes=overrides, **opts, **key)
            h = info['handle']
            handles.append(h)
            log[variant] = {k: v for k, v in info.items() if k != 'handle'}
            require(info['source_sha256'] == args.sha256 and not info['live_host']
                    and info['frames'] == 384000, 'Check project and duration')
            if args.sum:
                require([v['track']['track_id'] for v in info['members']] == args.track, 'Wrong track sum')
            else:
                require(info['track'] == track, 'Wrong track')
            log['stage'] = variant + ' listen_render'
            audio, gain = listen(client, h)
            log[variant]['wav_encoding_gain'] = gain
            with (folder / (variant + '.wav')).open('xb') as f, wave.open(f, 'wb') as w:
                w.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
                w.writeframes(audio)
            require(not info['metrics']['silent'], 'Silent preview. Verify the range, media and instrument.')
        if args.saved or args.compare_layouts:
            log['compared'] = variants[:2]
            log['stage'] = 'compare_renders'
            log['difference'], _ = client.tool('compare_renders', before=handles[0], after=handles[1])
            if args.demo_gain:
                log['saved_vs_gain'], _ = client.tool('compare_renders', before=handles[1], after=handles[2])
    finally:
        log['released'] = []
        for h in handles:
            try:
                receipt, _ = client.tool('release_render', handle=h)
                log['released'].append(bool(receipt['released']))
            except Exception as exc:
                log['released'].append(False)
                log['release_error'] = str(exc)
    log['stage'] = 'release_render'
    require(all(log['released']), 'Could not confirm release')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--track', action='append', help='Exact render_sources ID. Repeat to batch.')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--sha256')
    parser.add_argument('--start', type=float, default=0)
    parser.add_argument('--preroll', type=float, default=0)
    parser.add_argument('--saved', action='store_true', help='Also process the supported saved inserts.')
    parser.add_argument('--allow-plugins', action='store_true')
    parser.add_argument('--demo-gain', action='store_true', help='Add a preview-only Output Gain test on the demo compressor')
    parser.add_argument('--levels', action='store_true', help='Report per-second stereo RMS, sample peaks and loudness.')
    parser.add_argument('--post-equal-power', action='store_true', help='Static fader model. Mono equal power or stereo balance.')
    parser.add_argument('--compare-layouts', action='store_true', help='Compare mono and stereo balance with the same mono media.')
    parser.add_argument('--sum', action='store_true', help='Sum 2 to 8 tracks with --post-equal-power.')
    parser.add_argument('--input-trim-db', type=float, help='Explicit preview gain before the inserts, -90 to +24 dB.')
    parser.add_argument('--cli')
    args = parser.parse_args()
    require(not args.sum or (args.post_equal_power and 2 <= len(args.track or []) <= 8),
            'Use --sum with --post-equal-power and two to eight unique --track IDs.')
    require(not args.compare_layouts or not args.demo_gain, 'Use one comparison at a time.')
    require(not args.saved or not (args.sum or args.compare_layouts) or args.allow_plugins,
            'Use --allow-plugins only for trusted saved inserts.')
    require(args.input_trim_db is None or -90 <= args.input_trim_db <= 24, 'Input trim must be -90 to 24 dB.')
    require(not args.demo_gain or (not args.sum and args.saved and args.allow_plugins and args.source.name == 'Demo.cpr'),
            'Use --demo-gain only with --saved --allow-plugins on Demo.cpr')
    path = args.source.expanduser().resolve(strict=True)
    require(path.suffix.lower() in ('.cpr', '.npr'), 'Choose CPR/NPR')
    require(0 <= args.start <= 864000 and 0 <= args.preroll <= 10, 'Check start and preroll in seconds')
    client = Local(backend(args.cli, False))
    try:
        hello = client.rpc('initialize', protocolVersion='2025-06-18', capabilities={},
                           clientInfo=dict(name='saved-preview', version=INDEX['version']))
        require(hello['serverInfo']['version'] == INDEX['version'], 'Use the matching CLI and Agent ZIP.')
        client.rpc('notifications/initialized')
        sha = digest(path)
        tracks = {}
        while True:
            page, _ = client.tool('render_sources', source=str(path), offset=len(tracks))
            require(page['source_sha256'] == sha and not page['live_host'], 'Source changed')
            for t in page['items']:
                require(t['track_id'] not in tracks, 'Duplicate track ID')
                tracks[t['track_id']] = t
            if len(tracks) >= page['total']:
                break
            require(page['items'], 'Missing page')
        if not args.track:
            print(json.dumps(dict(source_sha256=sha, tracks=list(tracks.values())), ensure_ascii=False, indent=2))
            return
        require(args.out and args.sha256 == sha, 'List tracks first. Supply --sha256 and a fresh --out directory.')
        require(len(args.track) == len(set(args.track)) and all(t in tracks for t in args.track),
                'Use unique track IDs from render_sources')
        if args.post_equal_power or args.compare_layouts or args.input_trim_db is not None:
            require(all(tracks[t]['type']=='audio' for t in args.track), 'Select saved audio tracks only')
        args.out.mkdir(parents=True, exist_ok=False)
        failed = []
        for i, tid in enumerate(args.track[:1] if args.sum else args.track, 1):
            folder = args.out / ('%03d' % i)
            folder.mkdir()
            log = dict(track=tracks[tid], source_sha256=sha, stage='start', ok=False,
                       tap='static_post_fader' if args.post_equal_power else 'before_fader')
            if args.sum:
                log['tracks'] = [tracks[t] for t in args.track]
            try:
                preview(client, path, tracks[tid], args, folder, log)
                require(digest(path) == sha, 'Project changed during render')
                log.update(ok=True, stage='done')
            except Exception as exc:
                failed.append(tid)
                log['error'] = str(exc)
            write_new(folder / 'preview.json', log)
            print(tid, folder, log.get('error', 'OK'), flush=True)
        require(not failed, 'Failed tracks ' + ', '.join(failed))
    finally:
        client.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.exit('preview_cpr: ' + str(error))
