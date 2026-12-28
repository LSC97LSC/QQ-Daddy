"""Synthetic CPR/NPR registry checks. No DAW, installed plug-in or user project."""
import argparse
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import wave
from collections import Counter
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'App'
sys.path[:0] = [str(APP), str(APP/'prism')]
from native_archive_graph import ArchiveGraph
from native_arrange import TrackTree, verify_registration
from native_document import pack
from native_events import Arrangement


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def slots(g):
    lo, end = g.track_registry
    w = g.width
    assert end-lo == 2+g.uint(lo, 2, end)*(2+w)
    return [(g.uint(p, 2, end), g.by_size[g.uint(p+2, w, end)]) for p in range(lo+2, end, w+2)]


def write(a, g, path, entries):
    parts = [pack('H', len(entries))]
    for identifier, node in entries:
        parts.extend((pack('H', identifier), node))
    g.replace_range(*g.track_registry, parts)
    with path.open('xb') as out:
        a.write_arrangement(out, g.render())


def test(directory, cli, suffix):
    from project_api import execute

    def ask(q, fail=False):
        if cli:
            done = subprocess.run([cli, '--project-api', '-'], input=json.dumps(q).encode(),
                                  capture_output=True, timeout=90)
            reply = json.loads(done.stdout)
            assert done.returncode == int(fail), str(reply.get('error'))[:200]
        else:
            try:
                reply = execute(q)
            except ValueError as ex:
                if not fail:
                    raise
                reply = dict(error=str(ex))
        if fail:
            assert reply.get('error') and not Path(q['destination']).exists()
            return reply['error']
        return reply['result']

    def path(stem):
        return directory/(stem+'.'+suffix)

    wav = directory/'sample.wav'
    with wave.open(str(wav), 'wb') as file:
        file.setparams((2, 2, 48000, 0, 'NONE', 'NONE'))
        file.writeframes(struct.pack('<hhhh', 0, 0, 12, 12)*24000)

    def audio(name, muted=False):
        return dict(type='audio', name=name, muted=muted, events=[dict(path=str(wav), name=name)])

    seed, src, out = path('seed'), path('mixed'), path('after')
    ask(dict(op='create_project', destination=str(seed), tracks=[
        audio('One'), audio('Two'), dict(type='midi', name='Three',
                                         notes=[dict(start=.1, duration=.3, pitch=60)])]))
    with Arrangement(seed) as a:
        g = ArchiveGraph(a)
        base = slots(g)
        assert len(base)==5 and g.registry_marker is not None
        def nodes(kind):
            return [n for n in g.by_body.values() if n.kind==kind]
        events = nodes('MAudioEvent')
        assert len(events)==2
        extra = [(7, events[0]), (30, events[1]), (211, nodes('MMidiPartEvent')[0]),
                 (230, nodes('MAutomationTrackEvent')[0]), (65535, g.registry_marker)]
        write(a, g, src, base+extra)

    original = digest(src)
    with Arrangement(src) as a:
        g = ArchiveGraph(a)
        order = [dict(id=r['id']) for r in TrackTree(a).visible()]
        assert len(order)==3
        old = slots(g)
        lo, end = g.track_registry
        w = g.width
        last = end-2-w
        first = lo+2
        alien = next(s for s,n in g.by_size.items() if n.kind=='FNPath')
        changes = dict(zero=(last, bytes(2)), duplicate_id=(last, g.data[first:first+2]),
                       duplicate_pointer=(last+2, g.data[first+2:first+2+w]),
                       unrelated=(last+2, alien.to_bytes(w, 'big')),
                       dangling=(last+2, (lo+1).to_bytes(w, 'big')))
        for case,(pos, value) in changes.items():
            buf = bytearray(g.data)
            buf[pos:pos+len(value)] = value
            with path(case).open('xb') as stream:
                a.write_arrangement(stream, buf)
    tracks = [audio('A',True), *reversed(order), audio('B'), audio('C',True)]

    def request(start, target, layout):
        return dict(op='arrange_tracks', source=str(start), source_sha256=digest(start),
                    destination=str(target), tracks=layout)

    check = ask(request(src, out, tracks))['registry_check']
    expected = dict(Counter(n.kind for _,n in extra))
    assert check==dict(existing=10, added=3, total=13, auxiliary=expected, references_verified=True)
    with Arrangement(out) as a:
        g = ArchiveGraph(a)
        tree = TrackTree(a)
        after = slots(g)
        assert [v for v,_ in after]==[v for v,_ in old]+[6,8,9]
        assert len({v for _,v in after})==13
        by_id = dict(after)
        assert by_id[65535] is g.registry_marker
        for track, identifier in [(3,7),(4,30),(5,211)]:
            owner = g._entries[by_id[track]][0][2]
            assert by_id[identifier] in [n for _,_,n in g._entries[owner]]
        assert [t.name for t in tree.roots if not t.protected]==['A','Three','Two','One','B','C']
        # Swapping two same-type targets keeps all counts and IDs valid.
        # The pre-commit check must detect the identity mismatch.
        g.render(keep_offsets=True)
        plan = (10, after, expected)
        swapped = list(after)
        swapped[5], swapped[6] = (7,by_id[30]), (30,by_id[7])
        write(a, g, path('swapped'), swapped)
        with Arrangement(path('swapped')) as other:
            try:
                verify_registration(g, ArchiveGraph(other), TrackTree(other), plan)
            except ValueError as ex:
                assert 'registry object changed' in str(ex), str(ex)
            else:
                raise AssertionError('wrong target accepted')

    # The default 0 dB position and input assignment must come from the project.
    # Stored hardware receiver and DAW sender IDs are different even in the seed.
    from native_create import _devices
    from native_mixer import _trackinfo
    from native_arrange import _field

    def altered(name, pairs):
        buf = bytearray(src.read_bytes())
        with Arrangement(src) as a:
            devices, fields, _, base_offset, _, _ = _devices(a.mapping)
            mixer = devices.find("member[@name='VST Mixer']")
            for group, (value, gain) in zip(('Input Channels', 'Output Channels'), pairs):
                item = mixer.find("list[@name='" + group + "']/item/member[@name='Volume']")
                for field, target in (('Value', value), ('AnchorValue', gain)):
                    attr = item.find("float[@name='" + field + "']")
                    addr = base_offset+fields.locations[attr]
                    assert struct.unpack_from('>d', buf, addr)[0] == float(attr.get('value'))
                    struct.pack_into('>d', buf, addr, target)
        path(name).write_bytes(buf)
        return path(name)

    for stem, pairs, unity, evidence in [
        ('other-scale', [(25856,0), (25856,0)], 25856, 'mixer'),
        ('trimmed', [(20379,-4.18),(20379,-4.18)], 24517, 'audio_tracks'),
    ]:
        source = altered(stem, pairs)
        target = path(stem+'-out')
        sig = digest(source)
        report = ask(request(source, target, tracks))['mixer_check']
        assert report['unity_value']==unity and report['unity_source']==evidence
        assert report['fader_db']==0 and report['saved_fields_verified'] and not report['host_verified']
        assert len(report['tracks'])==3 and digest(source)==sig
        with Arrangement(target) as saved:
            devices = _devices(saved.mapping)[0].find("member[@name='VST Mixer']")
            inp = devices.find("list[@name='Input Channels']/item")
            receiver = _field(inp.find("member[@name='OwnInputBus']"), 'Bus UID')
            sender = _field(inp.find("member[@name='OutputBus']"), 'Bus UID')
            output = _field(devices.find("list[@name='Output Channels']/item/member[@name='OwnInputBus']"), 'Bus UID')
            assert receiver != sender and sender == str(report['input_bus'])
            tree = TrackTree(saved)
            for token in report['tracks']:
                attrs = _trackinfo(saved.archive, *tree.by_id[token].row[2:4])[1]
                assert _field(attrs.find("member[@name='InputBusValue']"), 'Value') == sender
                assert _field(attrs.find("member[@name='OutputBusValue']"), 'Value') == output
                volume = attrs.find("member[@name='Volume']")
                assert float(_field(volume,'Value'))==unity and float(_field(volume,'AnchorValue'))==0
    for stem, pairs in [('conflict', [(24517,0),(25856,0)]), ('unknown', [(12345,0),(12345,0)])]:
        source = altered(stem, pairs)
        assert '0 dB' in ask(request(source, path(stem+'-out'), tracks), fail=True)
    print(suffix, 'PASS saved unity pairs, stereo input and output, fallback, conflict/unknown rejected')

    for case in changes:
        q = request(path(case), path('reject-'+case), tracks)
        error = ask(q, fail=True)
        assert ('reference' if case=='dangling' else 'registry') in error, (case, error)
        assert digest(path(case))==q['source_sha256']
    assert digest(src)==original and not list(directory.glob('.qq-folders-*'))
    print(suffix, 'PASS mixed registry, reordered events, ID wrap, same-class swap, five invalid inputs denied')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--cli', type=Path)
    parser.add_argument('--lite', action='store_true')
    args = parser.parse_args()
    import product_edition
    if args.lite:
        product_edition.current = product_edition.LITE
    for ext in ('cpr','npr'):
        test(Path(tempfile.mkdtemp(dir=args.output.resolve(), prefix='track-registry-')), args.cli, ext)
