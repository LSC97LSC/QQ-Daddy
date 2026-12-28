"""Exercise native folder edits through the desktop CLI, using only generated music."""
import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
import xml.etree.ElementTree as ET

APP = Path(__file__).resolve().parents[1] / 'App'
sys.path.insert(0, str(APP))
from native_events import Arrangement
from native_inventory import FOLDERS, read_project_timing
from native_mixer import _trackinfo
from native_pool import physical_files
from parameter_native import midi_part


STEMS = ('Drums', 'Bass', 'Guitars', 'Keys', 'Piano', 'Strings', 'Brass', 'Synth',
         'Percussion', 'FX', 'Lead Vocal', 'Backing Vocal')
VOCALS = STEMS[-2:]
CLEAN = ('干净主唱', '干净和声')
FOLDER = 'Suno 分轨'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_audio(directory):
    specs = {}
    for index, name in enumerate(STEMS + CLEAN):
        source = directory / f'{index + 1:02d} {name}.wav'
        samples = array('h', (round(6000 * math.sin(2 * math.pi * (120 + 17 * index) * frame / 48000))
                              for frame in range(24000)))
        if sys.byteorder != 'little':
            samples.byteswap()
        with wave.open(str(source), 'wb') as wav:
            wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
            wav.writeframes(samples.tobytes())
        first = dict(path=str(source), name=f'{name} A', start=1 + index / 4, offset=.025,
                     duration=.375, fade_in=.01, fade_out=.02, enabled=True)
        events = [first]
        if name in (*VOCALS, 'Percussion'):
            events.append(dict(first, name=f'{name} B', start=7.5 + index / 4, offset=.125,
                               duration=.25, enabled=name != 'Percussion'))
        specs[name] = dict(name=name, type='audio', events=events)
    return specs


def request(command, payload, *, success=True):
    ret = subprocess.run([*command, '--project-api', '-'], input=json.dumps(payload, ensure_ascii=False).encode('utf8'),
                         capture_output=True, timeout=120)
    try:
        reply = json.loads(ret.stdout.decode('utf-8-sig'))
    except (UnicodeError, ValueError) as ex:
        raise AssertionError((payload['op'], ret.returncode, ret.stdout[:500], ret.stderr[-500:])) from ex
    if (ret.returncode == 0) != success or ('error' in reply) == success:
        raise AssertionError((payload['op'], payload.get('destination'), ret.returncode, reply))
    return reply


def tree(command, source):
    read = request(command, dict(op='track_tree', source=str(source)))
    assert read['source_sha256'] == sha(source)
    return read['tracks']


def arrange(command, source, target, tracks, *, success=True, digest=None):
    source_hash = sha(source)
    reply = request(command, dict(op='arrange_tracks', source=str(source), source_sha256=digest or source_hash,
                                  destination=str(target), tracks=tracks), success=success)
    assert sha(source) == source_hash
    if not success:
        assert not target.exists(), target
    return reply


def anchors_and_settings(a):
    """Hash other top-level archives directly, including Devices and both layout archives."""
    result = {}
    data, width = a.mapping, a.width
    pos = width + 8
    archive_name = None
    while pos < len(data):
        begin = pos + 4 + width
        end = begin + int.from_bytes(data[pos + 4:begin], 'big')
        assert pos < begin <= end <= len(data)
        if data[pos:pos + 4] == b'ROOT':
            size = int.from_bytes(data[begin:begin + 4], 'big')
            archive_name = data[begin + 4:begin + 4 + size].decode('ascii')
        elif data[pos:pos + 4] == b'ARCH' and begin != a.offset:
            assert archive_name and archive_name not in result
            result[archive_name] = hashlib.sha256(data[begin:end]).hexdigest()
        pos = end
    assert {'Devices', 'WindowLayouts', 'ProjectLayouts', 'Metadata'} <= result.keys()
    return result


def inspect(path):
    """Use the pre-existing arrangement, mixer and event readers independently of track_tree."""
    rows, audio, notes, devices = [], {}, [], {}
    buses, runtime_ids = [], []
    with Arrangement(path) as a:
        saved = list(a.track_rows())
        io_name, = next(r[-1] for r in saved if r[:2] == ('MDeviceTrackEvent', 'Stereo Out'))
        for kind, name, start, stop, attrs, limit, parents in saved:
            if (not parents and name == io_name) or parents[:1] == (io_name,):
                continue
            if kind == 'MMidiTrackEvent':
                _, name, attrs, limit = a.archive.node(start, stop)
            key = (*parents, name)
            if kind in FOLDERS:
                rows.append((key, 'folder', None))
                continue
            if kind == 'MMidiTrackEvent':
                rows.append((key, 'midi', None))
                for typ, begin, end, mode, _ in a.events(attrs, limit):
                    assert typ == 'MMidiPartEvent' and mode == 0
                    for n in midi_part(a, 'part', name, begin, end, 0):
                        notes.append((key, n.tick, n.values['end_tick'], n.values['pitch'], n.values['velocity']))
                continue
            assert kind == 'MAudioTrackEvent', (path, key, kind)
            _, channel, flags, _ = _trackinfo(a.archive, start, stop)
            solo = channel.find("int[@name='SoloFlag']")
            muted = bool(flags & 2)
            assert int(solo.get('value')) == int(muted) if solo is not None else not muted
            if solo is not None:
                channel.remove(solo)
            devices[key] = (flags & ~2, ET.tostring(channel, encoding='utf-8'))
            buses.append(channel.find("member[@name='OwnInputBus']/int[@name='Bus UID']").get('value'))
            runtime_ids.extend(x.get('value') for x in channel.iter('int') if x.get('name') == 'RuntimeID')
            rows.append((key, 'audio', muted))
            events = []
            for typ, begin, end, mode, period in a.events(attrs, limit):
                assert typ == 'MAudioEvent' and mode == 1
                clip = a.read_audio(begin, end, period, 0, [], name)
                clip['path'] = str(Path(clip['path']).resolve())
                events.append(clip)
            audio[key] = events
        pool = {Path(folder, name).resolve() for name, folder, kind in physical_files(a) if kind == 'Audio'}
        outer = anchors_and_settings(a)
    return dict(rows=rows, audio=audio, notes=notes, devices=devices,
                pool=pool, outer=outer, timing=read_project_timing(path), buses=buses, runtime_ids=runtime_ids)


def api_rows(tracks, parents=()):
    for track in tracks:
        key = (*parents, track['name'])
        assert isinstance(track['id'], str) and track['id']
        yield key, track['type'], track['muted'] if track['type'] == 'audio' else None
        if track['type'] == 'folder':
            yield from api_rows(track['children'], key)


def check_clips(actual, spec):
    assert len(actual) == len(spec['events'])
    for clip, expected in zip(actual, spec['events']):
        assert (clip['name'], clip['path'], clip['enabled']) == (expected['name'], expected['path'], expected['enabled'])
        for param in ('start', 'duration', 'offset'):
            assert math.isclose(clip[param], expected[param], abs_tol=1e-8)
        for fade in ('fade_in', 'fade_out'):
            assert math.isclose(clip[fade]['length'], expected[fade], abs_tol=1e-8)


def main_fixture(command, directory, ext, specs):
    seed = directory / ('01-原始分轨.' + ext)
    source = directory / ('02-分轨和电平.' + ext)
    grouped = directory / (FOLDER + '.' + ext)
    revised = directory / ('Suno 分轨-再次排版.' + ext)
    initial_order = (STEMS[10], *STEMS[:5], STEMS[11], *STEMS[5:10])
    request(command, dict(op='create_project', destination=str(seed), bpm=96, meter=[7, 8],
                          tracks=[specs[n] for n in initial_order]))
    fader = request(command, dict(op='query', source=str(seed), track='Bass', kind='channel', parameter='fader_db'))
    entry, = [x for x in fader['items'] if x['parameter'] == 'fader_db']
    request(command, dict(op='apply', source=str(seed), source_sha256=sha(seed), destination=str(source),
                          changes=[dict(id=entry['id'], parameter='fader_db', expect=entry['value'], value=-7.5)]))
    original = inspect(source)
    start_tree = tree(command, source)
    assert list(api_rows(start_tree)) == [( (n,), 'audio', False) for n in initial_order] == original['rows']
    ids = {r['name']: r['id'] for r in start_tree}
    children = [dict(id=ids[n], muted=True) if n in VOCALS else dict(id=ids[n]) for n in STEMS]
    arrange(command, source, grouped, [dict(type='folder', name=FOLDER, children=children), *(specs[n] for n in CLEAN)])

    grouped_tree = tree(command, grouped)
    saved = inspect(grouped)
    expected = [((FOLDER,), 'folder', None), *[((FOLDER, n), 'audio', n in VOCALS) for n in STEMS],
                *[((n,), 'audio', False) for n in CLEAN]]
    assert list(api_rows(grouped_tree)) == saved['rows'] == expected
    assert saved['timing'] == original['timing'] and saved['timing']['bpm'] == 96
    assert (saved['timing']['numerator'], saved['timing']['denominator']) == (7, 8)
    assert saved['outer'] == original['outer']
    assert saved['pool'] == {Path(specs[n]['events'][0]['path']) for n in (*STEMS, *CLEAN)}
    for key, clips in saved['audio'].items():
        name = key[-1]
        check_clips(clips, specs[name])
        if name in STEMS:
            assert (clips, saved['devices'][key]) == (original['audio'][(name,)], original['devices'][(name,)])
    assert len(set(saved['buses'])) == len(saved['buses']), 'Audio input bus IDs collide'
    assert len(set(saved['runtime_ids'])) == len(saved['runtime_ids']), 'Mixer runtime IDs collide'

    folder, clean_lead, clean_back = grouped_tree
    new_name = 'Suno 分轨 · 修订'
    ids = {t['name']: t['id'] for t in folder['children']}
    rhythm = dict(type='folder', name='节奏组', children=[dict(id=ids['Bass']), dict(id=ids['Drums'])])
    rest = [n for n in reversed(STEMS) if n not in ('Bass', 'Drums')]
    changed = [rhythm, dict(type='folder', name='暂空', children=[]),
               *(dict(id=ids[n], muted=False) if n == 'Lead Vocal' else dict(id=ids[n]) for n in rest)]
    arrange(command, grouped, revised, [dict(id=folder['id'], name=new_name, children=changed),
                                        dict(id=clean_back['id']), dict(id=clean_lead['id'])])
    after = inspect(revised)
    expected = [((new_name,), 'folder', None), ((new_name, '节奏组'), 'folder', None),
                *(( (new_name, '节奏组', n), 'audio', False) for n in ('Bass', 'Drums')),
                ((new_name, '暂空'), 'folder', None), *(( (new_name, n), 'audio', n == 'Backing Vocal') for n in rest),
                *(( (n,), 'audio', False) for n in reversed(CLEAN))]
    assert list(api_rows(tree(command, revised))) == after['rows'] == expected
    assert after['outer'] == original['outer'] and after['timing'] == original['timing']
    assert after['pool'] == saved['pool']
    for key, clips in after['audio'].items():
        old_key = (FOLDER, key[-1]) if key[-1] in STEMS else (key[-1],)
        assert (clips, after['devices'][key]) == (saved['audio'][old_key], saved['devices'][old_key])

    # Each rejected edit must leave the source readable and the destination unpublished.
    clean_refs = [dict(id=clean_lead['id']), dict(id=clean_back['id'])]
    negative = [
        ('stale-hash', [dict(id=folder['id']), *clean_refs], '0' * 64),
        ('missing-track', [dict(id=folder['id']), clean_refs[0]], None),
        ('duplicate-track', [dict(id=folder['id']), *clean_refs, clean_refs[0]], None),
        ('folder-cycle', [dict(id=folder['id'], children=[dict(id=folder['id'])]), *clean_refs], None),
        ('unknown-id', [dict(id=folder['id']), *clean_refs, dict(id='t9999999')], None),
    ]
    for label, invalid, digest in negative:
        arrange(command, grouped, directory / (label + '.' + ext), invalid, success=False, digest=digest)
    return dict(source=str(source), source_sha256=sha(source), grouped=str(grouped), grouped_sha256=sha(grouped),
                edited=str(revised), edited_sha256=sha(revised), audio_tracks=len(saved['audio']),
                audio_events=sum(map(len, saved['audio'].values())), muted_tracks=list(VOCALS),
                preserved_global_archives=sorted(original['outer']), rejected=[n[0] for n in negative])


def nested_fixture(command, directory, ext, specs):
    source = directory / ('03-嵌套同名与MIDI.' + ext)
    target = directory / ('04-嵌套同名修订.' + ext)
    twin = '同名音轨'
    memo = dict(type='midi', name='旋律', notes=[dict(start=.5, duration=.75, pitch=67, velocity=96)])
    inside = [dict(type='folder', name='空文件夹', children=[]), dict(specs['Bass'], name=twin, muted=True),
              dict(type='folder', name='内层', children=[memo, dict(specs['Drums'], name=twin)])]
    request(command, dict(op='create_project', destination=str(source), bpm=120,
                          tracks=[dict(type='folder', name='外层', children=inside)]))
    before = inspect(source)
    (outer,) = tree(command, source)
    expected = [(('外层',), 'folder', None), (('外层', '空文件夹'), 'folder', None),
                (('外层', twin), 'audio', True), (('外层', '内层'), 'folder', None),
                (('外层', '内层', '旋律'), 'midi', None), (('外层', '内层', twin), 'audio', False)]
    assert list(api_rows([outer])) == before['rows'] == expected
    assert before['notes'] == [(('外层', '内层', '旋律'), 480, 1200, 67, 96)]
    empty, first, subgroup = outer['children']
    assert first['id'] != subgroup['children'][1]['id']
    # Omitting children for an existing folder carries its whole subtree, including MIDI and a same-name track.
    layout = [dict(id=subgroup['id']), dict(id=first['id'], muted=False),
              dict(id=outer['id'], children=[dict(id=empty['id'])])]
    arrange(command, source, target, layout)
    after = inspect(target)
    assert list(api_rows(tree(command, target))) == after['rows'] == [
        (('内层',), 'folder', None), (('内层', '旋律'), 'midi', None), (('内层', twin), 'audio', False),
        ((twin,), 'audio', False), (('外层',), 'folder', None), (('外层', '空文件夹'), 'folder', None)]
    assert after['notes'] == [(('内层', '旋律'), 480, 1200, 67, 96)]
    assert after['audio'][(twin,)] == before['audio'][('外层', twin)]
    assert after['audio'][('内层', twin)] == before['audio'][('外层', '内层', twin)]
    return dict(source=str(source), edited=str(target), sha256=sha(target), midi_notes=len(after['notes']))


def run(output, cli=None):
    output.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix='folder-readback-', dir=output.resolve()))
    media = directory / '原始素材'
    media.mkdir()
    command = [str(cli.resolve())] if cli else [sys.executable, str(APP / 'qq_ai_daddy.py')]
    print(directory, flush=True)
    specs = make_audio(media)
    media_hashes = {p: sha(p) for p in media.glob('*.wav')}
    assert len(set(media_hashes.values())) == 14
    report = {}
    for ext in ('cpr', 'npr'):
        report[ext] = dict(folders=main_fixture(command, directory, ext, specs),
                           nested=nested_fixture(command, directory, ext, specs))
        print(f'{ext.upper()} passed', flush=True)
    assert {p: sha(p) for p in directory.rglob('*.wav')} == media_hashes
    receipt = directory / 'verification.json'
    receipt.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(receipt)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Parent directory for the independent test project')
    parser.add_argument('--cli', type=Path, help='Packaged QQ Daddy CLI executable; defaults to the source entry point')
    args = parser.parse_args()
    run(args.output, args.cli)
