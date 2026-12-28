"""Synthetic Cubase/Nuendo projects only. No installed DAW, plugins or personal media."""
import argparse
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'App'
sys.path[:0] = [str(APP), str(APP/'prism')]
from native_archive_graph import ArchiveGraph
from native_document import Node, pack
from native_events import Arrangement
from native_processing import verify_saved


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stream(files, effect):
    """Construct a small independent LE archive including shared object slots."""
    def u(value):
        return struct.pack('<I', value)

    def txt(s):
        raw = s.encode('utf-8') + b'\0'
        return u(len(raw)) + raw

    buf = bytearray()
    decl = {}

    def obj(kind, version, write, bases=()):
        if kind in decl:
            buf.extend(u(0x80000000 + decl[kind]))
        else:
            for base, v in bases:
                buf.extend(u(0xfffffffe) + txt(base) + struct.pack('<H', v))
            decl[kind] = len(buf)
            buf.extend(u(0xffffffff) + txt(kind) + struct.pack('<H', version))
        here = len(buf)
        buf.extend(u(0))
        write()
        buf[here:here+4] = u(len(buf)-here-4)
        return here

    def cluster(file):
        payload = txt(file.name) + bytes(4) + txt('wav')*2 + txt('Wave') + bytes(6) + txt(str(file.parent))
        path = obj('FNPath', 0, lambda:buf.extend(payload), [('FPath', 0)])
        buf.extend(struct.pack('<HI', 2, 1))
        audio = obj('AudioFile', 1, lambda:buf.extend(bytes(18)+u(path)+bytes(4)))
        buf.extend(struct.pack('<HI', 1, 1))
        obj('AClusterSegment', 0, lambda:buf.extend(u(audio)+bytes(24)))

    def process():
        buf.extend(txt('process') + bytes(70))
        for file in files:
            obj('AudioCluster', 0, lambda:cluster(file), [('AudioStream', 0)])
        buf.extend(bytes(2))
        if effect:
            state = b'VST3' + u(0xffffffff) + txt('FNPath') + b'opaque.wav'
            buf.extend(u(len(state))+state)

    obj('PAFxProcess' if effect else 'PReverse', 4 if effect else 0, process,
        [('PAudioProcess', 2), ('PAudioWork', 2), ('CmObject', 0)])
    return txt('process') + buf


def fixture(src, target, files, variant=''):
    with Arrangement(src) as a:
        g = ArchiveGraph(a)
        body, clip = next((p,n) for p,n in g.by_body.items() if n.kind=='PAudioClip')
        g.versions.update(PAudioEditData=1, PAudioCommand=3, MCommand=0, PAudioProcessCommand=2,
                          VolumeCurveEvent=0, MParamEventCurveRationalBezier=0, MRegionMarker=2)
        g.bases['PAudioProcessCommand'] = ['PAudioCommand', 'MCommand']
        if variant == 'revision':
            g.versions['PAudioEditData'] = 9
        count_at = next(lo for lo,_,n in g._entries[clip] if n.kind=='FNPath')-4
        marker = Node('MRegionMarker', pack('IdddIII', 0,0.,50.,-1.,0,0,0))
        g.replace_range(count_at, count_at+4, [pack('I',1),marker])
        vc = next(p for p,n in g.by_body.items() if n.kind=='VolumeCurveDataNode')
        curve = Node('MParamEventCurveRationalBezier', pack('fff', .4,.1,2.))
        point = Node('VolumeCurveEvent', pack('ddH', 313.,.8,1), curve)
        g.replace_range(g._ends[vc]-4, g._ends[vc], [pack('I',1),point])
        parts = [pack('HI', 1, 3 if variant=='count' else 2)]
        for effect in (False, True):
            data = stream(files, effect)
            if variant == 'inner':
                data = data.replace(b'FNPath\0', b'BadRef\0', 1)
            if variant == 'truncated':
                data = data[:-1]
            owner = bytes(g.width) if variant=='owner' else clip
            command = Node('PAudioProcessCommand', owner, bytes(54), pack('I',len(data)), data)
            parts.append(Node('PAudioEditData', command, b'\x04'))
        g.replace_range(g._ends[body]-6, g._ends[body], parts)
        with target.open('xb') as f:
            a.write_arrangement(f, g.render())


def test(directory, cli, suffix):
    from project_api import execute

    def ask(op, source=None, fail=False, **kw):
        if source:
            kw.update(source=str(source), source_sha256=digest(source))
        q = dict(op=op, **kw)
        if cli:
            result = subprocess.run([str(cli),'--project-api','-'],input=json.dumps(q).encode(),
                                    capture_output=True, timeout=60)
            response = json.loads(result.stdout)
            assert result.returncode == int(fail), str(response.get('error'))[:150]
        else:
            try:
                response = execute(q)
            except ValueError as ex:
                if not fail:
                    raise
                response = dict(error=str(ex))
        if fail:
            assert 'error' in response and not Path(kw['destination']).exists()
            return response['error']
        assert 'error' not in response
        return response['result']

    files = [directory/f/'a.wav' for f in ('Audio','Edits','New')]
    for i,path in enumerate(files):
        path.parent.mkdir()
        with wave.open(str(path),'wb') as wav:
            wav.setparams((1,2,48000,0,'NONE','NONE'))
            wav.writeframes(struct.pack('<hhhh',0,0,10+i,0)*12000)
    sigs = [digest(p) for p in files]
    seed = directory/('seed.'+suffix)
    req = [dict(type='audio',name='A',events=[dict(path=str(files[0]),name='A')]),
           dict(type='audio',name='B',muted=True)]
    ask('create_project', destination=str(seed), tracks=req)
    src = directory/('history.'+suffix)
    fixture(seed,src,files[:2])
    original = digest(src)
    with Arrangement(src) as a:
        g = ArchiveGraph(a)
        assert g.render()==bytes(a.view)
        folded = next(iter(g.processing.values()))
        assert len(folded)==2 and all([Path(d)/n for n,d in paths]==files[:2] for paths in folded)
        from native_arrange import TrackTree
        order = [dict(id=t['id']) for t in TrackTree(a).visible()]
    def path(name):
        return str(directory/(name+'.'+suffix))
    def check(reply):
        audit = reply['media_check']
        assert audit['commands']==2 and audit['embedded_paths']==4 and audit['references_verified']
        assert not audit['media_files_verified'] and not audit['host_verified']
    check(ask('arrange_tracks',src,destination=path('copy'),tracks=order))
    assert digest(Path(path('copy')))==original
    edits = [dict(id=order[1]['id'],expect='B',name='新轨 2')]
    check(ask('rename_tracks',src,destination=path('renamed'),changes=edits))
    check(ask('rename_tracks',Path(path('renamed')),destination=path('back'),
              changes=[dict(id=order[1]['id'],expect='新轨 2',name='B')]))
    assert digest(Path(path('back')))==original
    extra = dict(type='audio',name='Added',events=[dict(path=str(files[2]),name='FX')])
    check(ask('arrange_tracks',src,destination=path('added'),tracks=[extra,*reversed(order)]))
    check(ask('arrange_tracks',src,destination=path('order'),tracks=order[::-1]))
    for case, expected in [('owner','another clip'),('revision','record version'),('inner','class or version'),
                           ('truncated','exceeds parent'),('count','Missing audio edit record')]:
        bad = Path(path(case))
        fixture(seed,bad,files[:2],case)
        sig = digest(bad)
        reason = ask('arrange_tracks',bad,fail=True,destination=path('reject'),tracks=order)
        assert expected in reason, (case,reason)
        assert digest(bad)==sig
    relative = Path(path('relative'))
    fixture(seed, relative, [Path('Audio/a.wav'),Path('Edits/a.wav')])
    msg = ask('arrange_tracks',relative,fail=True,destination=str(directory/'New'/src.name),tracks=order)
    assert 'Relative media' in msg
    with Arrangement(src) as a:
        g = ArchiveGraph(a)
        remapped = Path(path('corrupt'))
        # Keep the byte count, name and actual files valid. Redirect only one
        # embedded filename to a different same-name file, outside the CLI.
        data = src.read_bytes()
        old = b'Audio\0'
        first = data.index(b'PAudioProcessCommand\0')
        at = data.index(old, first)
        remapped.write_bytes(data[:at]+b'Edits\0'+data[at+len(old):])
        with Arrangement(remapped) as other:
            saved = ArchiveGraph(other)
            try:
                verify_saved(g,saved)
            except ValueError as exc:
                assert 'process data changed' in str(exc)
            else:
                raise AssertionError('unintended media relink accepted')
    assert not list(directory.glob('.qq-folders-*'))
    assert digest(src)==original and [digest(p) for p in files]==sigs
    print(suffix,'PASS roundtrip, rename+inverse, add+reorder, nested references, malformed and relink rejection')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--cli',type=Path)
    p.add_argument('--lite',action='store_true')
    args = p.parse_args()
    import product_edition
    if args.lite:
        product_edition.current = product_edition.LITE
    for ext in ('cpr','npr'):
        test(Path(tempfile.mkdtemp(dir=args.output.resolve(),prefix='clip-history-')),args.cli,ext)
