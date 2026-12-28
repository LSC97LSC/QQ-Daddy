"""Offline regression. No host or user media. Test the CLI and on-disk events independently."""
import argparse, hashlib, json, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]/'App'
sys.path[:0] = [str(APP), str(APP/'prism')]
import product_edition, logic_controls, logic_project as lp, rich_native


def midi(name, notes=(), cc=(), bends=()):
    return dict(type='midi', name=name, notes=list(notes), cc=list(cc), bends=list(bends))


def note(a, ch):
    return dict(start=a, duration=.25, channel=ch, pitch=60, velocity=99)


def cc(a, ch, v, controller=11):
    return dict(start=a, channel=ch, controller=controller, value=v)


def bend(a, ch, v):
    return dict(start=a, channel=ch, value=v)


def sha(p):
    return hashlib.sha256(((p/lp.DATA) if p.is_dir() else p).read_bytes()).hexdigest()


def run(args):
    product_edition.current = product_edition.LITE if args.lite else product_edition.FULL
    import project_api
    version = product_edition.current.version
    def call(op, src, **kw):
        req = dict(op=op, source=str(src), **kw)
        if args.cli:
            proc = subprocess.run([str(args.cli),'--project-api','-'], input=json.dumps(req).encode(),
                                  capture_output=True, timeout=120)
            assert not proc.returncode, proc.stdout[:500]
            reply = json.loads(proc.stdout)
        else:
            reply = project_api.execute(req)
        assert reply['version'] == version
        return reply
    def events(p):
        rows = []
        for kind in ('note','cc','pitch_bend'):
            info = call('query',p,kind=kind,limit=100)
            for r in info['items']:
                v=r['values']
                a=v['start_tick']
                factor=960/info['ppq']
                data = ((v['pitch'],v['velocity'],(v['duration_ticks'] if 'duration_ticks' in v else v['end_tick']-a)*factor)
                        if kind=='note' else ((v['controller'],v['value']) if kind=='cc' else (v['bend'],)))
                rows.append((r['track'],kind,a*factor,v['channel'],*data))
        return sorted(rows)
    cases = [
      ('cc11','npr',[midi('Tone',[note(.25,3)]),midi('Expression',cc=[cc(.125,16,83)])],(1,1,0,1)),
      ('only','cpr',[midi('CC',cc=[cc(0,16,0),cc(13.5,4,127)])],(0,2,0,1)),
      ('wheel','npr',[midi('Bend',bends=[bend(.25,6,0),bend(.5,8,8192),bend(1,1,16383)])],(0,0,3,1)),
      ('mix','cpr',[midi('Same',[note(0,1),note(.25,4),note(2.25,2)],
                   [cc(.25,3,83),cc(2.25,1,64,64),cc(5.125,16,0)],
                   [bend(.25,3,0),bend(1.5,1,8192),bend(5.5,2,16383)]),
                   midi('Same',cc=[cc(.125,1,83)])],(3,4,3,1)),
      ('clock','npr',[midi('One',[note(.125,3),note(1.75,5)],
                     [cc(.125,2,21),cc(2.25,3,60),cc(2.2625,6,97)],
                     [bend(.25,15,12345)]),midi('Solo',[note(.5,5)])],(3,3,1,0)),
    ]
    details = {}
    with tempfile.TemporaryDirectory(dir=args.output, prefix='logic-cc-') as loc:
        folder=Path(loc)
        for key, ext, tracks, want in cases:
            src=folder/(key+'.'+ext)
            changes=([(0,120),(1920,90)],[(0,4,4),(1920,3,4)]) if key=='clock' else ()
            rich_native.write(src,tracks,120,lambda _:None,*changes)
            expect=events(src)
            assert len(expect)==sum(want[:3])
            if key=='cc11':assert ('Expression','cc',240,16,11,83) in expect
            p=src
            for target in ('logicx',ext):
                old=sha(p)
                result=call('transfer',p,format=target,output_dir=str(folder))['result']
                assert old==sha(p)==result['source_sha256']
                assert result['readback_verified'] and not result['host_open_verified'] and result['status']=='complete'
                assert result['logic_midi']['readback_verified']
                for d in (result,result['source_counts']):
                    assert tuple(d[k] for k in ('midi_notes','midi_cc','midi_bends'))==want[:3]
                    assert d['midi_tracks']==len(tracks)
                assert result['logic_midi']['controls_only_tracks']==want[3]
                if changes:assert result['tempo_points']==result['meter_points']==2
                p=Path(result['project'])
                actual=events(p)
                assert expect==actual,(key,expect,actual)
                if target=='logicx' and key=='cc11':
                    # Wrong value, correct count must never be sufficient.
                    obj=lp.Session(lp.main_data(p))
                    one=next(r for r in obj.rows.values() if r['kind']=='cc')
                    assert not one['writable'] and one['track']=='Expression'
                    assert not obj.rows[one['region_id']]['editable_notes']
                    # Editing the independent melody must not reset its channel or disturb the CC track.
                    before=sha(p)
                    row=call('query',p,kind='note')['items'][0]
                    assert row['values']['channel']==3 and 'velocity' in row['writable']
                    edited=folder/'Velocity.logicx'
                    reply=call('apply',p,source_sha256=before,destination=str(edited),
                               changes=[dict(id=row['id'],parameter='velocity',expect=99,value=70)])
                    assert reply['result']['verified'] and before==sha(p)
                    assert events(edited)==sorted([('Tone','note',480,3,60,70,480),('Expression','cc',240,16,11,83)])
                    raw=lp.main_data(p)
                    child=folder/'Damaged.logicx'
                    (child/lp.DATA).parent.mkdir(parents=True)
                    block=logic_controls.encode((240,'cc',16,11,83,0),False)
                    assert raw.count(block)==1
                    (child/lp.DATA).write_bytes(raw.replace(block,b'\xf2'+block[1:]))
                    bad=lp.Session(lp.main_data(child)).report()
                    assert not bad['transfer_ready'] and bad['parse_status']=='partial'
                    try:project_api.execute(dict(op='transfer',source=str(child),format='npr',output_dir=str(folder)))
                    except ValueError as e:assert 'MIDI' in str(e)
                    else:raise AssertionError('unknown block exported')
            details[key]=want
        enc=logic_controls.encode
        def wrong_value(event, last):
            b=bytearray(enc(event,last))
            if event[1]=='cc':b[11]^=1
            return bytes(b)
        with patch.object(logic_controls,'encode',side_effect=wrong_value):
            try:project_api.execute(dict(op='transfer',source=str(folder/'cc11.npr'),format='logicx',
                                         output_dir=str(folder/'Mismatch')))
            except ValueError as e:assert 'readback mismatch' in str(e),e
            else:raise AssertionError('Wrong value published')
            assert not list((folder/'Mismatch').rglob('*.logicx'))
    return dict(version=version, edition=product_edition.current.name, cases=details, cli=bool(args.cli),
                roundtrips=len(cases), corruption_checks=2, host_open_verified=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--cli',type=Path)
    print(json.dumps(run(parser.parse_args()),ensure_ascii=True))
