"""RPP CLI regression. Synthetic calibration signals only. No host unless --host is given."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave

app=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(app),str(app/'prism')]


def sig(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def run(args):
    import product_edition
    product_edition.current=product_edition.LITE if args.lite else product_edition.FULL
    import project_api
    root=Path(tempfile.mkdtemp(prefix='RPP 校验 ',dir=args.output))
    log=dict(version=product_edition.current.version,edition=product_edition.current.name,work=str(root),
             passed=[],blocked=[],host=None)
    if args.host:
        os.environ['QQ_DADDY_REAPER']=str(args.host.resolve())
    else:
        os.environ['QQ_DADDY_REAPER']=str(root/'no-host'/'reaper.exe')
    def call(op,**params):
        payload=dict(op=op,**params)
        if args.cli:
            p=subprocess.run([str(args.cli),'--project-api','-'],input=json.dumps(payload).encode(),
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=145)
            answer=json.loads(p.stdout.decode('utf-8-sig'))
            if p.returncode:
                if answer.get('type')!='ValueError':raise AssertionError(answer)
                raise ValueError(answer['error'])
        else:
            answer=project_api.execute(payload)
        assert answer['version']==log['version']
        return answer
    def ok(k,cond):
        assert cond,k
        log['passed'].append(k)
    def block(k,op,**kw):
        try:call(op,**kw)
        except ValueError:
            log['blocked'].append(k)
            return
        raise AssertionError('Unexpected success: '+k)
    def query(f,kind):
        return call('query',source=str(f),kind=kind,limit=100)['items']
    def ch(r,key,x):
        return dict(id=r['id'],parameter=key,expect=r['values'][key],value=x)
    def edit(f,file_stem,op='apply',**kw):
        target=root/(file_stem+'.rpp')
        before=sig(f)
        data=call(op,source=str(f),source_sha256=before,destination=str(target),**kw)['result']
        assert sig(f)==before and sig(target)==data['destination_sha256']
        return target
    wav=root/'pulse.wav'
    with wave.open(str(wav),'wb') as w:
        w.setparams((1,2,48000,0,'NONE','not compressed'))
        raw=bytearray(2*48000)
        for at in (12000,18000,24000):struct.pack_into('<h',raw,at*2,4096)
        w.writeframes(raw)
    note=dict(kind='note',pitch=60,velocity=80,channel=1,start_tick=0,duration_ticks=480)
    cc=dict(kind='cc',controller=11,channel=1,start_tick=0,value=100)
    bend=dict(kind='pitch_bend',channel=1,start_tick=240,value=8192)
    midi=dict(type='midi',length_ticks=1920,position_seconds=.25,events=[cc,note,bend])
    waveitem=dict(type='wav',path=str(wav),name='音频',position_seconds=2,length_seconds=.75)
    tracks=[dict(name='Twin',items=[midi]),dict(name='Twin',items=[waveitem])]
    f=root/'created.rpp'
    saved=call('reaper.create',destination=str(f),tracks=tracks,bpm=120)['result']
    original=sig(f)
    ok('create',saved['verified_events']==3 and saved['tracks']==2)
    summary=call('summary',source=str(f))
    ok('summary',summary['counts']==dict(track=2,clip=2,cc=1,note=1,pitch_bend=1) and not summary['host_required'])
    ok('hash',summary['source_sha256']==original)
    block('existing','reaper.create',destination=str(f),tracks=tracks)
    t1,t2=query(f,'track')
    m,a=query(f,'clip')
    n,c,b=[query(f,k)[0] for k in ('note','cc','pitch_bend')]
    ok('ppq',n['values']['ppq']==960 and m['values']['midi_editable'])
    ok('duplicate_names',t2['values']['NAME']==t1['values']['NAME'] and t2['track']=='track-2')
    mods=[ch(t1,'volume',.5),ch(t1,'pan',.25),ch(t2,'NAME','二号 "A"'),ch(t2,'mute',1),
          ch(a,'fadein_seconds',.05),ch(a,'fadeout_seconds',.08),ch(a,'item_gain',.75),
          ch(n,'pitch',61),ch(n,'velocity',92),ch(n,'start_tick',120),ch(n,'duration_ticks',240),
          ch(n,'channel',3),ch(c,'value',70),ch(c,'shape',5),ch(c,'tension',.35),ch(b,'value',8704)]
    added=[dict(note,start_tick=960,duration_ticks=240,channel=3,pitch=61),
           dict(cc,start_tick=480,value=90,shape=1),
           dict(kind='automation',lane='volume',track='track-1',seconds=0,value=1),
           dict(kind='automation',lane='volume',track='track-1',seconds=1,value=.75),
           dict(kind='automation',lane='pan',track='track-1',seconds=.25,value=-.1)]
    for e in added[:2]:e.update(clip_id=m['id'])
    g=edit(f,'edited','reaper.events',changes=mods,insert=added)
    nt=query(g,'note')
    ok('notes',[(x['values']['pitch'],x['values']['start_tick'],x['values']['duration_ticks']) for x in nt]==[(61,120,240),(61,960,240)])
    ok('channels',nt[0]['values']['channel']==3 and nt[0]['values']['velocity']==92)
    ctrl=query(g,'cc')
    ok('curve',[(x['values']['shape'],x['values']['tension']) for x in ctrl]==[(5,.35),(1,0)])
    ok('bend',query(g,'pitch_bend')[0]['values']['value']==8704)
    tr=query(g,'track')
    ok('mixer',tr[0]['values']['volume']==.5 and tr[0]['values']['pan']==.25 and tr[1]['values']['mute']==1)
    ok('names',tr[1]['values']['NAME']=='二号 "A"' and tr[0]['values']['NAME']=='Twin')
    item=query(g,'clip')[1]['values']
    ok('item',item['item_gain']==.75 and item['fadeout_seconds']==.08 and item['fadein_seconds']==.05)
    env=query(g,'automation')
    ok('envelopes',len(env)==3 and env[1]['values']['value']==.75 and env[2]['values']['lane']=='pan')
    h=edit(g,'reduced','reaper.events',changes=[ch(env[1],'seconds',.9),ch(env[1],'value',.6)],
        delete=[dict(id=x['id'],expect=x['values']) for x in (nt[1],ctrl[1],env[0])])
    ok('event_delete',len(query(h,'note'))==len(query(h,'cc'))==1)
    ok('auto_edit_delete',query(h,'automation')[0]['values']['seconds']==.9 and len(query(h,'automation'))==2)
    i=edit(g,'solo',changes=[ch(tr[0],'solo',1),ch(ctrl[1],'start_tick',110)])
    ok('solo',query(i,'track')[0]['values']['solo']==1)
    ok('cc_move',query(i,'cc')[1]['values']['start_tick']==110)
    ok('source_preserved',original==sig(f))
    ok('wave_reference',str(wav).encode('utf8') in h.read_bytes())
    ok('pagination',call('query',source=str(g),limit=1)['next_offset']==1)
    missing=root/'no.rpp'
    def bad(k,op='apply',**kw):
        data=dict(source=str(f),source_sha256=original,destination=str(missing))
        block(k,op,**dict(data,**kw))
        assert not missing.exists()
    bad('stale_source',source_sha256='a'*64,changes=mods)
    bad('stale_value',changes=[dict(mods[0],expect=12)])
    bad('repeat',changes=[mods[0],mods[0]])
    bad('wrong_filter',changes=mods,track='track-3')
    bad('volume',changes=[ch(t1,'volume',-1)])
    bad('pan',changes=[ch(t2,'pan',1.01)])
    bad('key',changes=[ch(n,'pitch',128)])
    bad('velocity',changes=[ch(n,'velocity',0)])
    bad('fractional_tick',changes=[ch(n,'start_tick',1.5)])
    bad('overrun',changes=[ch(n,'duration_ticks',1921)])
    bad('boolean',changes=[ch(n,'pitch',True)])
    bad('invalid_cc',changes=[ch(c,'controller',123)])
    bad('bend_overflow',changes=[ch(b,'value',16384)])
    bad('bad_name',changes=[ch(t1,'NAME','X\n  <TRACK')])
    bad('invalid_fade',changes=[ch(a,'fadein_seconds',3)])
    bad('overlap','reaper.events',insert=[dict(note,clip_id=m['id'])])
    bad('cc_collision','reaper.events',insert=[dict(cc,clip_id=m['id'])])
    bad('delete_requires_expect','reaper.events',delete=[{'id':n['id']}])
    bad('coincident_point','reaper.events',insert=[added[-1],added[-1]])
    bad('untrusted','reaper.fx',action='add',track='track-1',name='VST: ReaEQ (Cockos)')
    block('no_implicit_host','reaper.fx',action='catalog')
    block('no_implicit_render','reaper.render',action='render',source=str(f),destination=str(root/'no.wav'))
    for key,sub in [('loop',b'      LOOP 1'),('offset',b'      LOOP 0\n      SOFFS 1')]:
        candidate=root/(key+'.rpp')
        candidate.write_bytes(f.read_bytes().replace(b'      LOOP 0',sub,1))
        ok(key+'_read',not query(candidate,'note')[0]['writable'])
        bad(key+'_write',source=str(candidate),source_sha256=sig(candidate),changes=[ch(n,'pitch',64)])
    loop=root/'loop.rpp'
    answer=edit(loop,'loopcopy','reaper.events',edit_loop_source=True,changes=[ch(n,'pitch',64)])
    ok('explicit_all_loops',query(answer,'note')[0]['values']['pitch']==64)
    protected=root/'pool.rpp'
    protected.write_bytes(f.read_bytes().replace(b'        HASDATA',b'        POOLEDEVTS {ABC}\n        HASDATA').replace(
        b'      <SOURCE WAVE',b'      <SOURCE WAVE\n        POOLEDEVTS   {abc}'))
    ok('shared_locked',not query(protected,'note')[0]['writable'])
    bad('shared_write',source=str(protected),source_sha256=sig(protected),changes=[ch(n,'pitch',64)])
    bad('shared_loop_guard','reaper.events',source=str(protected),source_sha256=sig(protected),
        edit_loop_source=True,changes=[ch(n,'pitch',64)])
    rich=root/'rich.rpp'
    rich.write_bytes(b'\xef\xbb\xbf'+f.read_bytes().replace(b'E 0 90 3c 50',b'em 0 90 3c 50').replace(
        b'E 240 e0 00 40',b'<X 120 0 0 0 1 sample\n          /wFDTElQ\n        >\n        E 120 e0 00 40').replace(
        b'E 240 80 3c 00',b'em 240 80 3c 00').replace(b'\n',b'\r\n'))
    before=rich.read_bytes()
    x=edit(rich,'rich2',changes=[ch(query(rich,'note')[0],'pitch',64)])
    ok('opaque_bytes',x.read_bytes()==before.replace(b'90 3c 50',b'90 40 50').replace(b'80 3c 00',b'80 40 00'))
    ok('muted',query(x,'note')[0]['values']['muted'])
    minimalist=root/'sparse.rpp'
    minimalist.write_bytes(b'<REAPER_PROJECT 0.1\n  <TRACK\n    NAME "T"\n  >\n>\n')
    empty=query(minimalist,'track')[0]
    k=edit(minimalist,'filled',changes=[ch(empty,'volume',.6),ch(empty,'pan',-.4),ch(empty,'mute',1)])
    ok('missing_fields',k.read_bytes().count(b'VOLPAN')==1 and query(k,'track')[0]['values']['pan']==-.4)
    if not args.cli:
        import mcp_projects
        mreq=dict(source=str(f),kind='note')
        ok('mcp_query',mcp_projects.execute('project_query',mreq)['items']==[n])
        edited=mcp_projects.execute('project_apply_copy',dict(source=str(f),destination=str(root/'mcp.rpp'),
            source_sha256=original,changes=[ch(n,'pitch',64)]))
        ok('mcp_apply',edited['result']['verified_changes']==1)
    if args.host:
        fx='track-1/fx0'
        listed=call('reaper.fx',action='catalog',trusted=True,search='ReaSynth')
        ok('catalog',any(p['name']=='VSTi: ReaSynth (Cockos)' for p in listed['plugins']))
        a=edit(f,'synth','reaper.fx',action='add',name='VSTi: ReaSynth (Cockos)',track='track-1',trusted=True)
        par=call('reaper.fx',action='parameters',fx_id=fx,source=str(a),source_sha256=sig(a),trusted=True)
        attack=par['parameters'][0]
        ok('synth',attack['name']=='Attack' and query(a,'fx')[0]['values']['bypass']==0)
        change=dict(index=0,name='Attack',expect=attack['normalized'],value=.33)
        b=edit(a,'attack','reaper.fx',action='set',fx_id=fx,changes=[change],trusted=True)
        c=edit(b,'eq','reaper.fx',action='add',name='VST: ReaEQ (Cockos)',track='track-1',trusted=True)
        eqid='track-1/fx1'
        eq=call('reaper.fx',action='parameters',fx_id=eqid,source=str(c),source_sha256=sig(c),trusted=True)
        gain=next(p for p in eq['parameters'] if p['name']=='Global Gain')
        d=edit(c,'gain','reaper.fx',action='set',fx_id=eqid,trusted=True,
            changes=[dict(index=gain['index'],name=gain['name'],expect=gain['normalized'],value=.25)])
        ok('other_slot_intact',query(b,'fx')[0]==query(d,'fx')[0])
        bypass=edit(d,'bypass',changes=[ch(query(d,'fx')[1],'bypass',1)])
        bad('param_guard','reaper.fx',source=str(b),source_sha256=sig(b),action='set',trusted=True,
            fx_id=fx,changes=[change])
        signals=[]
        for rpp in [a,b,c,d,bypass]:
            dest=rpp.with_suffix('.wav')
            req=dict(source=str(rpp),destination=str(dest),start=0,end=1.5,sample_rate=48000)
            check=call('reaper.render',action='check',**req)
            assert check['ready'],check
            result=call('reaper.render',action='render',source_sha256=check['source_sha256'],trusted=True,**req)
            assert result['verification']['file_verified']
            with wave.open(str(dest)) as wf:
                assert (wf.getnchannels(),wf.getnframes(),wf.getsampwidth())==(2,72000,3)
                raw=wf.readframes(72000)
                signals.append([int.from_bytes(raw[i:i+3],'little',signed=True) for i in range(0,len(raw),3)])
        rms=[math.sqrt(sum(v*v for v in s)/len(s))/8388608 for s in signals]
        ok('synth_a_b',rms[0]>2*rms[1]>0)
        ok('eq_a_b',abs(rms[3]/rms[2]-.5)<.0002)
        err=max(abs(x-y) for x,y in zip(signals[2],signals[4]))
        ok('bypass_pcm',err<=1)
        log['host']=dict(version=par['reaper'],rms=rms,eq_db=20*math.log10(rms[3]/rms[2]),max_bypass_error_lsb=err)
    assert sig(f)==original
    (root/'results.json').write_text(json.dumps(log,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(dict(passed=len(log['passed']),blocked=len(log['blocked']),work=str(root),host=log['host'])))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--cli',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--host',type=Path,help='Optional REAPER executable with cached stock ReaSynth and ReaEQ')
    p.add_argument('--lite',action='store_true')
    run(p.parse_args())
