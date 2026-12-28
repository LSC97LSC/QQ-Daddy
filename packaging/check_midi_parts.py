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


def check(d,cli,lite):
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
    for ext in ['.cpr','.npr']:
        root=d/('DO_NOT_SHARE_secret_' + ext[1:])
        root.mkdir()
        def file(name):
            return root/(name+ext)
        s=file('原始文件')
        ask('create_project',destination=str(s),tracks=[dict(type='folder',name='DO_NOT_SHARE',children=[
            dict(type='midi',name='同名'),dict(type='midi',name='同名')]),dict(type='audio',name='DO_NOT_SHARE')],bpm=120)
        h=sha(s)
        info=mcp('project_midi_parts',source=str(s))
        assert info['source_sha256']==h and info['live_host']==False and info['ppq']==480
        t,b=info['tracks']
        assert t['name']==b['name'] and t['track_id']!=b['track_id'] and not t['parts']
        def request(src,dest,tr,action,**changes):
            return dict(source=str(src),destination=str(dest),source_sha256=sha(src),action=action,
                        track_id=tr['track_id'],expect_name=tr['name'],**changes)
        def success(q,via_mcp=False):
            result=(mcp('project_edit_midi_parts',**q) if via_mcp else ask('edit_midi_parts',**q))['result']
            assert result['verified'] and result['inverse_arrangement_verified'] and not result['host_playback_verified']
            assert result['sha256']==sha(Path(q['destination'])) and q['source_sha256']==sha(Path(q['source']))
            return result
        n=dict(start_tick=1960,pitch=72,channel=5,velocity=81,duration_ticks=250)
        c=dict(start_tick=1920,channel=14,controller=58,value=72)
        q=request(s,file('01'),t,'create',name='DO_NOT_SHARE',start_tick=1920,length_ticks=1920,notes=[n],cc=[c])
        r=success(q,True)
        assert (r['notes'],r['cc'])==(1,1)
        original_id=r['part_id']
        changes=request(file('01'),file('02'),t,'insert',part_id=original_id,
            notes=[dict(n,pitch=60),dict(n,pitch=61,start_tick=1920)],
            cc=[dict(c,controller=1),dict(c,controller=11,start_tick=2399.5),dict(c,controller=64,start_tick=3839)])
        r=success(changes)
        assert (r['notes'],r['cc'],r['inserted'])==(3,4,5)
        r=success(request(file('02'),file('03'),b,'copy',start_tick=4800,part_id=r['part_id']))
        assert (r['notes'],r['cc'])==(3,4)
        r=success(request(file('03'),file('04'),t,'move',start_tick=0,part_id=r['part_id']))
        parts=ask('midi_parts',source=str(file('04')))['tracks']
        assert [p['start_tick'] for p in parts[0]['parts']]==[0,1920] and parts[1]['parts']==[]
        assert [p['events'] for p in parts[0]['parts']]==[7,7]
        r=success(request(file('04'),file('05'),t,'move',start_tick=3840,part_id=r['part_id']))
        assert r['part_id'].endswith('/e1')
        check=ask('query',source=str(file('05')),kind='cc')['items']
        assert [i['values']['start_tick'] for i in check]==[1920,1920,2399.5,3839,3840,3840,4319.5,5759]
        assert [i['values']['channel'] for i in check]==[14]*8
        assert ask('summary',source=str(file('05')))['counts']['note']==6
        assert sha(s)==h
        print('PASS',ext,'empty twins, create, insert, copy across tracks, move/reorder, inverse bytes',flush=True)
        bad=file('invalid')
        conflict=dict(q,destination=str(bad))
        add=dict(changes,destination=str(bad))
        for req in [dict(conflict,source_sha256='f'*64),dict(conflict,expect_name='not the target'),
                    dict(conflict,track_id='t0'),dict(conflict,start_tick=-1),dict(conflict,notes=[],cc=[]),
                    dict(conflict,notes=[dict(n,channel=0)]),dict(conflict,cc=[dict(c,value=128)]),
                    dict(conflict,notes=[dict(n,duration_ticks=4000)]),dict(conflict,length_ticks=1e12),
                    dict(conflict,notes=[n,n]),dict(conflict,cc=[dict(c,start_tick=3840)]),
                    dict(add,notes=[n]),dict(add,cc=[c]),dict(add,part_id='tx/e0'),
                    dict(add,track_id=b['track_id']),dict(add,start_tick=1),
                    request(file('01'),bad,t,'copy',start_tick=3839,part_id=original_id),
                    request(file('01'),bad,t,'move',start_tick=1920,part_id=original_id)]:
            ask('edit_midi_parts',fail=True,**req)
            assert not bad.exists()
        elsewhere=d/bad.name
        ask('edit_midi_parts',fail=True,**dict(conflict,destination=str(elsewhere)))
        assert not elsewhere.exists()
        first=sha(file('01'))
        ask('edit_midi_parts',fail=True,**q)
        assert sha(file('01'))==first and sha(s)==h
        print('PASS',ext,'20 rejection cases; absent destinations and retained sources',flush=True)
        def diag(src,other):
            report=mcp('project_diagnose',source=str(src),compare_to=str(other))
            raw=json.dumps(report,ensure_ascii=False)
            for token in ('DO_NOT_SHARE','同名',str(d),'sha256','1960','原始文件','source_sha','pitch','velocity','start_tick'):
                assert token not in raw,(token,raw[:100])
            assert report['edition']==('lite' if lite else 'full')
            return report
        diff=diag(file('02'),file('05'))
        assert diff['comparison']=='counts_differ' and diff['observed_delta']['cc']==4
        assert diff['observed_delta']['notes']==3 and diff['observed_delta']['cc_by_controller']==dict.fromkeys(['1','11','58','64'],1)
        missing=diag(s,bad)
        assert missing['comparison']=='unknown' and missing['comparison_stats']['cc'] is None
        broken=file('DO_NOT_SHARE')
        broken.write_bytes(b'not a project DO_NOT_SHARE')
        assert diag(broken,s)['source_stats']['status']=='unavailable'
        if ext=='.cpr':
            for fmt in ('dawproject','mid'):
                out=ask('transfer',source=str(file('02')),format=fmt,output_dir=str(root))['result']
                equal=diag(file('02'),out['project'])
                assert equal['comparison_stats']['cc']==4 and equal['observed_delta']['cc']==0,equal
                assert equal['comparison'] in ('counts_match_only','incomplete')
        print('PASS',ext,'allowlisted report, unknown if unreadable, CC breakdown, MCP',flush=True)
    print('MIDI_PARTS_PASS',product_edition.current.name,product_edition.current.version,
          platform.system(),platform.machine(),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    check(Path(tempfile.mkdtemp(prefix='parts-',dir=args.output.resolve())),args.cli,args.lite)

