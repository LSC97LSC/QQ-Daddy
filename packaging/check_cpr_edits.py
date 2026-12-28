"""Offline CPR / NPR regression. Only generated files, no installed host, plugins or user media."""
import argparse,hashlib,json,os,platform,subprocess,sys,tempfile,wave
from pathlib import Path
APP=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(APP),str(APP/'prism')]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def warp(src,p,n,broken=False):
    from native_events import Arrangement
    from native_document import Node,pack,string
    from native_archive_graph import ArchiveGraph
    import native_graph_fields as gf
    with Arrangement(src) as a:
        g=ArchiveGraph(a)
        b=next(b for b,v in g.by_body.items() if v.kind=='PAudioClip')
        z=g._ends[b]
        pos=g._entries[g.by_body[b]]
        post=next(stop for _,stop,x in pos if x.kind=='FNPath')
        ct=g.text_end(post,z)+14
        count=g.uint(ct,4,z)
        last=next(start for start,_,x in pos if x.kind=='AudioCluster')
        data=pack('I',n)+b''.join(pack('dd',i*10,i*12) for i in range(n))
        data+=pack('dddd',1.,1.,1.,1.)+bytes(8*n-int(broken))+bytes([1])*int(broken)
        g.versions.setdefault('PAudioWarpScale',1)
        g.replace_range(ct,ct+4,[pack('I',count+1)])
        g.replace_range(last,last,[string('Warpscale',False)+pack('H',34),Node('PAudioWarpScale',data)])
        with p.open('xb') as f:a.write_arrangement(f,g.render())
    return data


def test(cli,d):
    from project_api import execute
    from native_events import Arrangement
    from native_archive_graph import ArchiveGraph
    import mcp_projects as mp
    import migration
    def ask(op,fail=False,**kw):
        q=dict(op=op,**kw)
        if cli:
            ret=subprocess.run([str(cli),'--project-api','-'],input=json.dumps(q).encode('utf8'),
                               capture_output=True,timeout=120)
            if not ret.stdout:raise RuntimeError((ret.returncode,ret.stderr[:300]))
            r=json.loads(ret.stdout)
            assert (ret.returncode!=0)==('error' in r),r
        else:
            try:r=execute(q)
            except (ValueError,FileExistsError) as e:
                if not fail:raise
                r={'error':str(e)}
        assert fail==('error' in r),(op,str(r)[:270])
        if fail and kw.get('destination'):assert not Path(kw['destination']).exists()
        return r
    def move(p,fmt):
        if cli:return ask('transfer',source=str(p),format=fmt,output_dir=str(d))['result']
        return migration.transfer(p,d,fmt,lambda msg:None)
    def fresh(p):
        return dict(source=str(p),source_sha256=sha(p))
    def copy(src,dest,**kwargs):
        return ask('rename_tracks',**fresh(src),destination=str(dest),**kwargs)['result']
    audio=d/'素材.wav'
    with wave.open(str(audio),'wb') as f:
        f.setparams((1,2,48000,0,'NONE','NONE'))
        f.writeframes(bytes(48000*2))
    original_wave=sha(audio)
    src=d/'中文 测试.cpr'
    req=[dict(type='folder',name='A',children=[dict(type='audio',name='Solo',events=[dict(path=str(audio),name='Solo')]),
                dict(type='audio',name='Solo',muted=True)]),dict(type='midi',name='Solo',notes=[dict(start=.2,duration=.4,pitch=60)])]
    r=ask('create_project',destination=str(src),tracks=req)['result']
    assert sha(src)==r['sha256']
    tree=ask('track_tree',source=str(src))
    root,mt=tree['tracks']
    tr=root['children'][0]
    changes=[dict(id=tr['id'],expect='Solo',name='bass'),dict(id=mt['id'],expect='Solo',name='配器 🎻')]
    new=d/'new.cpr'
    saved=copy(src,new,changes=changes)
    assert saved['renamed']==2 and saved['verified'] and saved['sha256']==sha(new)
    assert saved['tracks'][0]['children'][1]==root['children'][1]
    clip=ask('query',source=str(new),kind='audio')['items'][0]
    assert clip['track']=='bass' and b'Solo' in new.read_bytes()
    back=copy(new,d/'restored.cpr',changes=[dict(id=r['id'],expect=r['name'],name=r['expect']) for r in changes])
    assert back['sha256']==sha(src)==tree['source_sha256']
    invalid=d/'not-written.cpr'
    for edits in ([changes[0]]*2,[dict(changes[0],expect='wrong')],[dict(changes[0],id='t0')],[dict(changes[0],name=' ')],[]):
        ask('rename_tracks',**fresh(src),destination=str(invalid),changes=edits,fail=True)
    ask('rename_tracks',source=str(src),source_sha256='0'*64,destination=str(invalid),changes=changes,fail=True)
    ask('arrange_tracks',**fresh(src),destination=str(d/'layout.cpr'),
        tracks=[dict(id=mt['id'],name='n'),dict(id=root['id'],name='F')])
    for n in [5,6,30]:
        warped=d/f'warp{n}.cpr'
        raw=warp(src,warped,n)
        target=d/f'out{n}.cpr'
        copy(warped,target,changes=changes)
        assert target.read_bytes().count(raw)==1
    bad=d/'unsupported.cpr'
    warp(src,bad,5,True)
    err=ask('rename_tracks',**fresh(bad),changes=changes,fail=True,destination=str(invalid))
    assert 'Unknown warp scale fields' in err['error'],err
    assert sha(audio)==original_wave
    print('PASS names, twins, unchanged audio, inverse bytes, layout, warp 5/6/30 and 7 rejections',flush=True)
    p=d/'cc.cpr'
    controls=[(1,4592),(11,1240),(58,765),(64,275)]
    cc=[dict(start=i*.005,channel=j+1,controller=c,value=(i*7+c)%128) for j,(c,n) in enumerate(controls) for i in range(n)]
    tracks=[dict(name='test',type='midi',notes=[dict(start=.1,duration=.8,pitch=60,channel=4)]),
            dict(name='test',type='midi',cc=cc)]
    x=ask('create_project',bpm=123,destination=str(p),tracks=tracks)['result']
    assert x['verified'] and x['tracks'][1]['cc']==6872
    note=ask('query',source=str(p),kind='note')['items'][0]
    assert note['values']['channel']==4
    part=note['id'].rsplit('/',1)[0]
    extra=[dict(start_tick=n,channel=16,controller=64,value=127) for n in (143,0,35)]
    dest=d/'cc2.cpr'
    r=ask('add_cc',**fresh(p),part_id=part,cc=extra,destination=str(dest))['result']
    assert r['added_cc']==3 and r['events_before']==1 and r['events_after']==4
    assert sha(p)==x['sha256'] and sha(dest)==r['sha256']
    for events in (extra,[dict(extra[0],start_tick=1e9)],[dict(extra[0],channel=0)],[dict(extra[0],value=128)],[]):
        ask('add_cc',**fresh(dest),part_id=part,cc=events,destination=str(invalid),fail=True)
    q=ask('query',source=str(dest),kind='cc',limit=4)['items']
    assert [r['values']['start_tick'] for r in q[:3]]==[0,35,143]
    alt=d/'cc3.cpr'
    ask('apply',**fresh(dest),changes=[dict(id=q[0]['id'],parameter='value',expect=127,value=0)],destination=str(alt))
    assert ask('query',source=str(alt),kind='cc',limit=1)['items'][0]['values']['high_resolution']==0.
    print('PASS CC create/insert/apply, limits, no duplicate insertion',flush=True)
    def signature(path):
        from parameter_native import read
        rows=read(path).rows.values()
        return sorted((r.id.split('/')[0],r.values['channel'],r.values['controller'],r.values['value'],round(r.tick,2))
                      for r in rows if r.kind=='cc')
    expected=signature(p)
    for fmt in ('mid','npr','dawproject'):
        r=move(p,fmt)
        assert r['midi_cc']==6872 and r['cc_by_controller']=={str(k):n for k,n in controls} and not r['cc_skipped'],str(r)[:300]
        back=move(Path(r['project']),'cpr')
        assert back['cc_by_controller']==r['cc_by_controller'] and back['midi_notes']==1
        actual=signature(Path(back['project']))
        assert len(actual)==len(expected) and all(c[:4]==a[:4] and abs(c[4]-a[4])<=1.01 for c,a in zip(actual,expected))
        print('PASS',fmt,'6872 CC including per-event channel/time/value',flush=True)
    mp_data=mp.execute('project_track_tree',dict(source=str(src)))
    assert mp_data['source_sha256']==sha(src) and not mp_data['live_host']
    print('PASS offline MCP adapter, version',tree['version'],platform.system(),platform.machine(),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    import product_edition
    if args.lite:product_edition.current=product_edition.LITE
    path=Path(tempfile.mkdtemp(dir=args.output.resolve(),prefix='qd-cpr-'))
    test(args.cli,path)
    print('CPR_EDITS_PASS',product_edition.current.name,sys.version.split()[0],flush=True)

