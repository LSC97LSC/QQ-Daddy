"""Generated fixtures and no live host. Can check source or a built QQ Daddy CLI."""
import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

APP=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(APP),str(APP/'prism')]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def bindings(cli,lite):
    import product_edition
    product_edition.current=product_edition.LITE if lite else product_edition.FULL
    import project_api, mcp_projects
    def ask(op, fail=False, **kwargs):
        data=dict(op=op,**kwargs)
        if cli:
            p=subprocess.run([str(cli),'--project-api','-'],input=json.dumps(data).encode(),capture_output=True,timeout=150)
            result=json.loads(p.stdout)
            assert (p.returncode!=0)==('error' in result),str(result)[:200]
        else:
            try: result=project_api.execute(data)
            except (ValueError,FileExistsError) as e: result=dict(error=str(e))
        assert ('error' in result)==fail,(op,str(result)[:275])
        if not fail:assert result['version']==product_edition.current.version
        return result
    def mcp(tool_name,**args):
        name=tool_name
        if not cli:return mcp_projects.execute(name,args)
        req=[dict(method='initialize',id=1,params=dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='offline-test',version='1'))),
             dict(method='notifications/initialized'),dict(method='tools/call',id=2,params=dict(name=name,arguments=args))]
        buf=b''.join((json.dumps(dict(it,jsonrpc='2.0'))+'\n').encode() for it in req)
        p=subprocess.run([str(cli),'--daw-mcp'],input=buf,capture_output=True,timeout=120)
        hello,ret=[json.loads(line) for line in p.stdout.splitlines()]
        assert not p.returncode and not ret['result'].get('isError'),str(ret)[:170]
        return ret['result']['structuredContent']
    return ask,mcp


def check(d,cli,lite):
    ask,mcp=bindings(cli,lite)
    import product_edition
    for ext in ['.cpr','.npr']:
        root=d/('DO_NOT_SHARE_secret_' + ext[1:])
        root.mkdir()
        def file(name):
            return root/(name+ext)
        from xml.etree import ElementTree as ET
        from daw2logic.flatten import _collect_notes
        xml=ET.fromstring('<Clips><Clip time="1" duration="2"><Lanes><Notes><Note key="60" channel="5" time="0" duration="1"/></Notes><Points/></Lanes></Clip></Clips>')
        clip,=_collect_notes(xml,2.)
        assert clip.start==3 and clip.notes[0].channel==5
        xml.find('.//Lanes').set('timeUnit','seconds')
        try:_collect_notes(xml,2.)
        except ValueError:pass
        else:raise AssertionError('Unexpected clock accepted')
        def create(name,mode):
            p=file(name)
            tracks=[]
            for i,ch in enumerate([1,2,16]):
                c=1 if mode=='source' else ch
                notes=[dict(start=0.125,duration=0.25,pitch=60,velocity=63,channel=c)]
                if mode=='bad' and i==2:notes[0]['duration']+=.125
                t=dict(type='midi',name='Check '+str(i),notes=notes)
                if mode!='source':
                    t['cc']=[dict(start=.125,controller=11,value=60+i,channel=c),dict(start=.25,controller=64,value=127,channel=c)]
                tracks.append(t)
            ask('create_project',destination=str(p),tracks=tracks,bpm=120)
            return p,mcp('project_midi_parts',source=str(p))
        a,x=create('原始','source')
        b,y=create('控制器参考','ref')
        c,z=create('不符合','bad')
        assert [t['output_channel'] for t in y['tracks']]==[1,2,16]
        pairs=[dict(track_id=t['track_id'],reference_track_id=u['track_id'],expect_name=t['name']) for t,u in zip(x['tracks'],y['tracks'])]
        options=dict(source=str(a),source_sha256=sha(a),reference=str(b),reference_sha256=sha(b),targets=pairs)
        name='restore_midi_cc'
        out=file('应用')
        for change in [dict(),dict(reference_sha256='f'*64,restore_channels=True),dict(source_sha256='1'*64,restore_channels=True),
                       dict(reference=str(c),reference_sha256=sha(c),restore_channels=True),
                       dict(targets=[pairs[0],pairs[0]]),dict(targets=[dict(pairs[0],expect_name='wrong')])]:
            ask(name,action='save',destination=str(out),fail=True,**dict(options,**change))
            assert not out.exists()
        options['restore_channels']=True
        probe=mcp('project_restore_midi_cc',action='check',**options)['result']
        assert probe['can_apply'] and not probe['written'] and probe['added_cc']==6 and probe['note_channels_changed']==2
        assert not out.exists()
        result=mcp('project_restore_midi_cc',action='save',destination=str(out),**options)['result']
        assert result['verified'] and result['inverse_arrangement_verified'] and result['sha256']==sha(out)
        assert result['added_cc']==6 and not result['track_output_changed']
        assert [r['output_check'] for r in result['tracks']]==['consistent','fixed_override','fixed_override']
        assert result['output_review_tracks']==[v['track_id'] for v in pairs[1:]]
        multi=file('Any')
        ask('create_project',destination=str(multi),tracks=[dict(type='midi',name='Mixed',
            notes=[dict(start=0,duration=.125,pitch=60,channel=1,velocity=61)],
            cc=[dict(start=.12,controller=11,value=65,channel=16)])],bpm=120)
        mixed,=ask('midi_parts',source=str(multi))['tracks']
        assert mixed['output_mode']=='any' and mixed['output_channel'] is None
        assert sha(a)==options['source_sha256'] and sha(b)==options['reference_sha256']
        ask(name,action='save',destination=str(out),fail=True,**options)
        ask(name,action='check',fail=True,**dict(options,source=str(out),source_sha256=sha(out)))
        assert [t['output_channel'] for t in ask('midi_parts',source=str(out))['tracks']]==[1,1,1]
        print('PASS',ext,'restore, preflight, stale hashes, mismatched notes, duplicate, re-open and inverse',flush=True)
    print('CC_RESCUE_PASS',product_edition.current.name,product_edition.current.version,platform.machine(),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    check(Path(tempfile.mkdtemp(prefix='parts-',dir=args.output.resolve())),args.cli,args.lite)

