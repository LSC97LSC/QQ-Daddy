"""Offline cross-DAW acceptance using generated fixtures, no access to attached MIDI devices."""
from pathlib import Path
import argparse, hashlib, json, subprocess, sys, tempfile
from unittest.mock import patch
from check_studio_song import fixture,control_fixture

def simulate():
    import mcp_hosts as m
    import mcp_studio as mc
    passed=[]
    for host in mc.HOSTS:
        with patch.object(mc,'running',return_value=54321) as pid:
            b=mc.bridge=mc.Bridge(host)
            class Response:
                events=[]
                reply=True
                def send_message(self,d):
                    self.events.append(d)
                    status,n,v=d
                    if not self.reply:return
                    if status==224:b.feedback(d)
                    if status==144 and v and n<32:b.feedback(d)
                    if v and n==86:b.feedback(d)
                    if v and n in (93,94):
                        b.feedback([144,93,127 if n==93 else 0])
                        b.feedback([144,94,127 if n==94 else 0])
                def close_port(self):pass
            o=b.output=Response()
            b.input=object()
            def call(tool='host_status',**kwargs):
                q=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=tool,arguments=dict(host=host,**kwargs)))
                return m.response(q)['result']
            def snapshot():return call()['structuredContent']['snapshot']
            def prime():
                for n in (50,95,94,86,8,16,24,0):b.feedback([144,n,0])
                for n in (93,42):b.feedback([144,n,127])
                for v in ([176,75,16],[176,74,14],[224,35,97],[240,0,0,102,20,18,0,*b'TrackA TrackB ',247]):b.feedback(v)
            def strip(field='mute',old=False,new=True,tok=None,**args):
                return call('studio_channel',**dict(dict(channel=1,name='TrackA',field=field,value=new,expected=old,
                                                         snapshot=tok or snapshot(),confirmed=True),**args))
            def reject(label,**args):
                n=len(o.events)
                assert strip(**args).get('isError') and len(o.events)==n,label
                passed.append(label)
            assert 'snapshot' not in call()['structuredContent']
            prime()
            assert call()['structuredContent']['normal_pan']
            reject('wrong name',name='TrackB')
            reject('wrong value',old=True)
            reject('unconfirmed',confirmed=False)
            reject('non-integer fader',field='fader',old=12451,new=False)
            token=snapshot()
            b.feedback([144,16,127])
            reject('stale bank',tok=token)
            prime()
            b.feedback([240,0,0,102,20,18,7,*b'TrackA ',247])
            reject('duplicate')
            prime()
            b.feedback([144,50,127]);reject('flip')
            prime()
            b.feedback([144,0,127]);reject('armed')
            prime()
            token=snapshot();b.feedback([144,95,127]);reject('record',tok=token)
            prime()
            token=snapshot();pid.return_value=123;reject('process changed',tok=token);pid.return_value=54321
            token=snapshot()
            with patch.object(mc.time,'monotonic',return_value=mc.time.monotonic()+91):
                reject('too old',tok=token)
            for field in ('select','solo','mute'):
                token=snapshot()
                assert strip(field,tok=token)['structuredContent']['verified']
                reject('consumed '+field,field=field,tok=token)
                passed.append(field)
            assert strip('fader',12451,8192)['structuredContent']['verified'] and o.events[-3:]==[[144,104,127],[224,0,64],[144,104,0]]
            passed.append('fader')
            for key,old,new in [('loop',False,True),('playing',False,True),('playing',True,False)]:
                assert call('studio_transport',field=key,expected=old,value=new,confirmed=True,snapshot=snapshot())['structuredContent']['verified']
                if key=='playing' and new:reject('fader while playing',field='fader',old=8192,new=10000)
                passed.append(key)
            o.reply=False
            n=len(o.events)
            assert strip(old=True,new=False).get('isError') and len(o.events)==n+2 and 'snapshot' not in call()['structuredContent']
            passed.append('missing ack, no retry')
            mc.shutdown()
    return passed

def run(args):
    import product_edition
    product_edition.current=product_edition.LITE if args.lite else product_edition.FULL
    import project_api,rich_native,migration_out,mcp_hosts
    import soundfile as sf
    import numpy as np
    root=Path(tempfile.mkdtemp(prefix='Cross DAW ',dir=args.output))
    passed=[]
    def run_cli(q):
        if args.cli:
            result=subprocess.run([str(args.cli),'--project-api','-'],input=json.dumps(q).encode(),capture_output=True,timeout=120)
            info=json.loads(result.stdout.decode('utf-8-sig'))
            if result.returncode:raise ValueError(info)
        else:info=project_api.execute(q)
        assert info['version']==product_edition.current.version
        return info['result']
    def convert(p,format,**kwargs):
        h=sha(p)
        r=run_cli(dict(op='transfer',source=str(p),output_dir=str(root),format=format,**kwargs))
        assert r['readback_verified'] and not r['host_open_verified'] and h==sha(p) and Path(r['project']).exists()
        passed.append(p.suffix+' -> '+format)
        return r
    def sha(f):return hashlib.sha256((f/'Alternatives/000/ProjectData' if f.is_dir() else f).read_bytes()).hexdigest()
    wav=root/'Test & 检查.wav'
    pcm=np.zeros(96000,dtype='int16')
    pcm[::1800]=1600
    sf.write(str(wav),pcm,48000)
    source=root/'source.rpp'
    tracks=[dict(type='midi',name='T 1',notes=[dict(start=.25,duration=.125,pitch=65,velocity=81,channel=10)],
              cc=[dict(start=.12,channel=16,controller=11,value=83)],
              bends=[dict(start=.24,channel=6,value=33),dict(start=.3,channel=2,value=16383)],
              volume=.75,pan=-.25,muted=False,
              automation=[dict(lane='volume',shape=0,seconds=.4,value=.6),dict(lane='pan',shape=1,seconds=.1,value=.25)]),
            dict(type='audio',name='T 2',volume=.5,pan=.45,muted=True,
               events=[dict(start=start,offset=.125,duration=.5,fade_in=.05,fade_out=.08,item_gain=.75,
                             path=str(wav),name='A & B') for start in (1.,2.)])]
    migration_out.rpp(source,tracks,120)
    for kind in ('mid','cpr','npr','dawproject'):
        r=convert(source,kind)
        assert (r['midi_notes'],r['midi_bends'],r['midi_cc'],r['audio_events'])==(1,2,1,0 if kind=='mid' else 2)
        z=convert(Path(r['project']),'rpp')
        assert z['midi_cc']==1 and z['midi_bends']==2 and z['audio_events']==r['audio_events']
        if kind=='dawproject':assert len(z['source_mix'][0]['automation'])==2
        if kind in ('cpr','npr'):
            assert abs(z['source_mix'][1]['pan']-.45)<.0001 and z['source_mix'][1]['muted']
    seed=root/'Seed.song'
    fixture(seed)
    song=control_fixture(root,seed,'audio-ok')
    h=sha(song)
    z=convert(source,'song',song_template=str(song),song_template_sha256=h)
    assert z['audio_events']==2 and z['midi_notes']==1 and z['partial'] and sha(song)==h
    folder=Path(z['output_directory'])
    assert len(list((folder/'Media').glob('*.wav')))==2
    for kind in ('rpp','dawproject','cpr','npr'):
        r=convert(Path(z['project']),kind)
        assert r['audio_events']==2 and r['midi_notes']==1
    try:convert(source,'song',song_template=str(song),song_template_sha256='0'*64)
    except ValueError:passed.append('blocked changed template')
    else:raise AssertionError('changed template')
    for t in tracks:
        t.pop('automation',None)
    native=root/'Multi.cpr'
    rich_native.write(native,tracks,120,lambda msg:None,[(0,120),(1920,130.1234)],[(0,4,4),(1920,3,4)])
    r=convert(native,'logicx')
    assert r['tempo_points']==2 and r['meter_points']==2
    assert (r['midi_cc'],r['midi_bends'])==(1,2) and r['logic_midi']['readback_verified']
    a=convert(Path(r['project']),'npr')
    assert a['audio_events']==2 and a['tempo_points']==2 and a['meter_points']==2
    assert (a['midi_cc'],a['midi_bends'])==(1,2) and a['logic_midi']['readback_verified']
    sim=simulate()
    assert {'studio_transport','studio_channel'} <= {t['name'] for t in mcp_hosts.catalog()}
    results=dict(version=product_edition.current.version,edition=product_edition.current.name,
                 routes=passed,simulated_mcu=sim,real_mcu=False,host_open_verified=False)
    (root/'cross-check.json').write_text(json.dumps(results,indent=2),'utf8')
    print(json.dumps(dict(routes=len(passed),simulated=len(sim),work=str(root))))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--cli',type=Path)
    p.add_argument('--lite',action='store_true')
    run(p.parse_args())
