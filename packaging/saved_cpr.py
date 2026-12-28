"""Read an existing CPR/NPR. Only --demo writes projects, always in a new directory."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from create_and_verify import INDEX, backend, call, require


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_new(path, data):
    with path.open('x', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def demo_tracks(out):
    """Generate fresh local mono/stereo media, no actual inserts or group routing."""
    import wave, math, struct
    tracks = []
    for channels, tone in [(1, 220), (2, 330)]:
        path = out / ('tone-%d.wav' % channels)
        one = b''.join(struct.pack('<h', round(4400 * math.sin(2 * math.pi * f * i / 48000)))
                       for i in range(48000) for f in [tone, 440][:channels])
        with wave.open(str(path), 'wb') as w:
            w.setparams((channels, 2, 48000, 0, 'NONE', 'not compressed'))
            w.writeframes(one * 10)
        tracks.append(dict(type='audio', name='Take', events=[
            dict(path=str(path), start=0.25, offset=0.5, duration=8, fade_in=0.1, fade_out=0.2),
            dict(path=str(path), start=8.5, duration=0.5, enabled=False)]))
    tracks.append(dict(type='audio', name='Bus Print', muted=True, events=[dict(path=str(path), duration=3)]))
    return [dict(type='folder', name='Test', children=tracks)]


def walk(rows, parents=()):
    for r in rows:
        yield r['id'], dict(type=r['type'], name=r['name'], muted=r.get('muted'),
                            folders=list(parents))
        yield from walk(r.get('children', []), (*parents, r['id']))


def rack(rows):
    # Field paths, not the length of the render chain, identify physical slots.
    slots = {}
    fields = {r['parameter']: r['value'] for r in rows}
    boundary = fields.get('InsertFolder/SeparationPosition')
    for k, v in fields.items():
        match = re.fullmatch(r'InsertFolder/Slot/item(\d+)/(.+)', k)
        if match:
            slots.setdefault(int(match[1]), {})[match[2]] = v
    result = []
    for i, values in sorted(slots.items()):
        occupied = any(k == 'Plugin' or k.startswith('Plugin/') for k in values)
        side = 'unknown'
        if type(boundary) is int and 0 <= boundary <= len(slots):
            side = 'pre' if i < boundary else 'post'
        result.append(dict(index=i, ui_slot=i+1, position=side,
                           status='plugin' if occupied else 'no_plugin_field',
                           state=values.get('State'), runtime_id=values.get('RuntimeID'),
                           plugin=values.get('Plugin/Plugin Name'), cid=values.get('Plugin/Plugin UID/GUID'),
                           active=values.get('Plugin/Active'), bypass=values.get('Plugin/Bypass'),
                           sidechain='not_verified', component=values.get('Plugin/audioComponent')))
    return dict(separation=boundary, rack_bypass=fields.get('InsertFolder/Bypass'), slots=result,
                fields_returned=len(fields))


def inspect(args, command):
    out = args.out.expanduser().resolve()
    require(not args.resume or (out.is_dir() and not args.demo), 'Resume a real read-only inventory only.')
    if not args.resume:
        out.mkdir(parents=True, exist_ok=False)
    if args.demo:
        source = out / 'Demo.cpr'
        tracks = demo_tracks(out)
        if args.with_compressor:
            tracks[0]['children'][1]['inserts'] = [
                dict(name='QQ Super Compression', cid='ABCDEF019182FAEB51696E6751736370')]
        receipt = call(command, op='create_project', destination=str(source), tracks=tracks)
        write_new(out / 'created.json', receipt)
    else:
        source = args.source.expanduser().resolve(strict=True)
    require(source.is_file() and source.suffix.lower() in ('.cpr', '.npr'), 'Expected CPR/NPR.')
    fingerprint = digest(source)
    identity = dict(source=str(source), sha256=fingerprint, version=INDEX['version'],
                    product=INDEX['product'], cli_sha256=digest(Path(command[-1])), schema=1)
    manifest = out / 'identity.json'
    cache = out / 'pages'
    if args.resume:
        require(json.loads(manifest.read_bytes()) == identity and not cache.is_symlink(),
                'Source, CLI or version changed. Use a new output folder.')
    else:
        write_new(manifest, identity)
        cache.mkdir()
    report = dict(identity=identity, errors=[], pages_read=0, pages_reused=0,
                  scope='Saved fields only. Media, plugins, audible routing and host playback unverified.')
    run = str(time.time_ns())

    def fetch(op, **filters):
        req = dict(op=op, source=str(source), **filters)
        token = hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest()
        page = cache / (token + '.json')
        if args.resume and op != 'summary' and page.exists():
            record = json.loads(page.read_bytes())
            require(record['request'] == req, 'Cached request mismatch')
            answer = record['response']
            report['pages_reused'] += 1
        else:
            answer = call(command, **req)
            report['pages_read'] += 1
        require(answer['source_sha256'] == fingerprint and answer['version'] == INDEX['version'],
                'Source changed. Do not reuse these pages.')
        if not page.exists():
            temp = cache / (token + '.' + run + '.tmp')
            write_new(temp, dict(request=req, response=answer))
            temp.rename(page)
        return answer

    def collect(op='query', **filters):
        offset = 0
        items = []
        while True:
            try:
                page = fetch(op, offset=offset, limit=100, **filters)
                items.extend(page['items'])
                n = page.get('next_offset')
                if n is None:
                    return items
                require(n > offset, 'Non-advancing cursor')
                offset = n
            except (RuntimeError, OSError, TimeoutError, subprocess.TimeoutExpired) as exc:
                report['errors'].append(dict(op=op, offset=offset, **filters, error=str(exc)))
                return []  # never pass a partial rack as a complete one

    report['summary'] = fetch('summary')
    try:
        tree = dict(walk(fetch('track_tree')['tracks']))
    except RuntimeError as exc:
        report['errors'].append(dict(op='track_tree', error=str(exc)))
        tree = {}
    report['tree'] = tree
    report['gaps'] = collect('gaps') if report['summary']['gap_count'] else []
    channels = collect(kind='channel')
    events = {}
    for r in collect(kind='audio'):
        events.setdefault(r['id'].split('/')[0], []).append(dict(id=r['id'], **r['values']))
    buses = {}
    for r in collect(kind='channel', parameter='Bus'):
        buses.setdefault(r['id'], {})[r['parameter']] = r['value']
    owners = {}
    for key, fields in buses.items():
        uid = fields.get('OwnInputBus/Bus UID')
        if uid is not None:
            owners.setdefault(str(uid), []).append(key)
    report['channels'] = {}
    requested = set(args.rack)
    for channel in channels:
        key = channel['id']
        tid = key.split('/')[0]
        info = tree.get(tid, {})
        clips = events.get(tid, [])
        reason = 'review'
        if info.get('name') != channel['track']:
            reason = 'tree missing or inconsistent'
        elif info.get('muted') is True:
            reason = 'track muted'
        elif info.get('type') == 'audio' and clips:
            if all(e.get('muted') is True for e in clips):
                reason = 'all events muted'
            elif info.get('muted') is False and any(e.get('muted') is False for e in clips):
                reason = 'candidate only, verify enabled state, media, time and routing'
        b = buses.get(key, {})
        dest = b.get('OutputBusValue/Value')
        record = dict(name=channel['track'], channel=channel['values'], tree_id=tid, events=clips,
                      bus=b, possible_next=owners.get(str(dest), []), decision=reason)
        report['channels'][key] = record
        if args.demo or 'all' in requested or tid in requested:
            print('InsertFolder', tid, channel['track'], file=sys.stderr, flush=True)
            fields = collect(kind='channel', parameter='InsertFolder', id=key)
            record['rack'] = rack(fields)
            requested.discard(tid)
    for tid in requested - {'all'}:
        report['errors'].append(dict(op='query', track=tid, error='Missing channel ID'))
    require(digest(source) == fingerprint, 'Source changed during read. Use a fresh folder.')
    report['complete'] = not report['errors'] and len(report['gaps']) == report['summary']['gap_count']
    log = out / ('inventory-' + run + '.json')
    write_new(log, report)
    print(log)
    require(report['complete'], 'Incomplete inventory. See errors, fix the cause and resume.')
    if args.demo:
        demo_edit(out, command, report)


def demo_edit(out, command, report):
    source, dest = out / 'Demo.cpr', out / 'Edited.cpr'
    sha = report['identity']['sha256']
    target = [key for key, data in report['channels'].items() if data['name'] == 'Take' and
              any(e['file'] == 'tone-2.wav' for e in data['events'])]
    require(len(target) == 1 and not report['gaps'], 'Ambiguous demo target or parse gaps')
    key = target[0]
    check = call(command, op='query', source=str(source), id=key, parameter='fader_db')
    row, = check['items']
    require(check['source_sha256'] == sha and row['writable'] and row['value'] == 0, 'Check demo fader')
    edit = dict(id=key, parameter='fader_db', expect=row['value'], value=-6)
    response = call(command, op='apply', source=str(source), source_sha256=sha,
                    destination=str(dest), changes=[edit])
    read = call(command, op='query', source=str(dest), kind='channel', limit=100)
    after = {r['id']: r['values'] for r in read['items']}
    expected = {k: v['channel'].copy() for k,v in report['channels'].items()}
    expected[key]['fader_db'] = -6
    require(after.keys() == expected.keys(), 'Channel list changed')
    for k, values in expected.items():
        for field, v in values.items():
            require(abs(after[k][field] - v) < 0.001, 'Unexpected channel readback')
    require(digest(source) == sha and digest(dest) == read['source_sha256'] == response['result']['output_sha256'],
            'Source or destination changed')
    write_new(out / 'verified.json', dict(request=edit, receipt=response, channels=after,
                                          source_unchanged=True, daw_playback='not_tested'))
    print('Verified', key, '0 to -6 dB', dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, nargs='?')
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--with-compressor', action='store_true', help='Demo only. Reference QQ Super Compression.')
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--rack', action='append', default=[], help='Inspect InsertFolder for tN or all, repeatable')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--cli')
    args = parser.parse_args()
    require(bool(args.source) != args.demo and (not args.with_compressor or args.demo),
            'Choose a saved project or --demo. --with-compressor only applies to --demo.')
    inspect(args, backend(args.cli, False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        sys.exit('saved_cpr: ' + str(error))
