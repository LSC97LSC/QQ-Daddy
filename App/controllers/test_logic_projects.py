"""Regression checks for both shipped CLIs, with optional public Logic control projects."""
import os,sys,zipfile,json,wave,tempfile,io,math,struct
from pathlib import Path
def fixture(path):
 b=io.BytesIO()
 with wave.open(b,'wb') as w:
  w.setparams((2,2,48000,0,'NONE',''))
  w.writeframes(b''.join(struct.pack('<h',round(4096*math.sin(2*math.pi*440*j/48000)))*2 for j in range(48000)))
 with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('audio/probe.wav',b.getvalue())
  z.writestr('project.xml',"<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<Project version=\"1.0\">\n<Application name=\"QQ Daddy\" version=\"1.4.63\"/>\n<Transport><Tempo value=\"120\" unit=\"bpm\" id=\"tempo\"/><TimeSignature numerator=\"4\" denominator=\"4\" id=\"meter\"/></Transport>\n<Structure>\n<Track id=\"t1\" contentType=\"notes\" name=\"Keys\"><Channel role=\"regular\" audioChannels=\"2\" id=\"c1\"/></Track>\n<Track id=\"t2\" contentType=\"audio\" name=\"Reference\"><Channel role=\"regular\" audioChannels=\"2\" id=\"c2\"/></Track>\n</Structure>\n<Arrangement id=\"arr\"><Lanes timeUnit=\"beats\" id=\"lanes\">\n<Lanes track=\"t1\"><Clips><Clip time=\"4\" duration=\"4\" name=\"Melody\"><Notes>\n<Note time=\"0\" duration=\"0.5\" key=\"60\" vel=\"0.8\"/>\n<Note time=\"1\" duration=\"0.5\" key=\"64\" vel=\"0.7\"/>\n<Note time=\"2\" duration=\"1\" key=\"67\" vel=\"0.75\"/>\n</Notes></Clip></Clips></Lanes>\n<Lanes track=\"t2\"><Clips><Clip time=\"1\" duration=\"2\" name=\"Probe\" loopEnd=\"2\"><Warps timeUnit=\"beats\" contentTimeUnit=\"seconds\">\n<Audio algorithm=\"none\" channels=\"2\" sampleRate=\"48000\" duration=\"1\"><File path=\"audio/probe.wav\"/></Audio>\n<Warp time=\"0\" contentTime=\"0\"/><Warp time=\"2\" contentTime=\"1\"/></Warps></Clip></Clips></Lanes>\n</Lanes></Arrangement></Project>")
  z.writestr('metadata.xml','<MetaData><Title>QQ Daddy Logic</Title></MetaData>')

import hashlib
import subprocess
import shutil
import plistlib

PD = Path('Alternatives/000/ProjectData')


def hash_tree(d):
    return {p.relative_to(d):hashlib.sha256(p.read_bytes()).hexdigest() for p in d.rglob('*') if p.is_file()}


def exercise(cli,work,fixtures=None):
    command=([sys.executable,'-I','-S',str(cli)] if cli.suffix=='.pyz' else [str(cli)])
    p=subprocess.Popen([*command,'--daw-mcp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    order=0
    def rpc(method,**args):
        nonlocal order
        order+=1
        p.stdin.write((json.dumps(dict(jsonrpc='2.0',method=method,id=order,params=args))+'\n').encode())
        p.stdin.flush()
        reply=json.loads(p.stdout.readline())
        assert reply['id']==order,reply
        return reply['result']
    def call(name,error=False,**args):
        r=rpc('tools/call',name=name,arguments=args)
        assert bool(r.get('isError'))==error,(name,str(r)[:300])
        if not error:return r['structuredContent']
    def query(src,**kwargs):
        return call('project_query',source=str(src),**kwargs)
    def apply(src,dst,sha,rows,error=False):
        changes=[dict(id=r['id'],parameter=k,expect=r['values'][k],value=v) for r,k,v in rows]
        return call('project_apply_copy',source=str(src),source_sha256=sha,destination=str(dst),changes=changes,error=error)
    try:
        hello=rpc('initialize',protocolVersion='2025-06-18')['serverInfo']
        tools=rpc('tools/list')['tools']
        print(hello,len(tools),flush=True)
        assert {'logic_create','logic_import','logic_edit_notes'}<={t['name'] for t in tools}
        assert '.logicx' in {t['suffix'] for t in call('project_formats')['formats']}
        new=work/'新建.logicx'
        tracks=[dict(name=n,notes=[dict(pitch=k,velocity=90,start_tick=i*960,duration_ticks=480)
                                   for i,k in enumerate(ns)]) for n,ns in [('钢琴',[60,64,67]),('Bass',[42,46])]]
        made=call('logic_create',tracks=tracks,destination=str(new),bpm=112.5)['result']
        assert made['verified'] and made['counts']['note']==5 and not made['logic_open_verified']
        assert json.loads((new/'Media/QQ Daddy/Names.json').read_text('utf8'))[0]['original']=='钢琴'
        call('logic_create',tracks=tracks,destination=str(new),error=True)
        new_notes=query(new,kind='note',track='Bass')['items']
        assert [r['values']['pitch'] for r in new_notes]==[42,46]
        original=hash_tree(new)
        old=query(new)
        note=new_notes[0]
        tempo=next(r for r in old['items'] if r['kind']=='tempo')
        track=next(r for r in old['items'] if r['kind']=='track' and r['track']=='Bass')
        region=next(r for r in old['items'] if r['id']==note['region_id'])
        edits=[(note,'pitch',48),(note,'start_tick',1220),(note,'duration_ticks',245),
               (note,'velocity',72),(tempo,'bpm',93.5),(track,'name','Bass New'),(region,'name','Verse')]
        dst=work/'Edited.logicx'
        sha=old['source_sha256']
        apply(new,dst,'0'*64,edits,True)
        apply(new,dst,sha,[(note,'velocity',128)],True)
        apply(new,dst,sha,[(note,'start_tick',999999)],True)
        apply(new,dst,sha,[(dict(note,values={'pitch':99}),'pitch',48)],True)
        apply(new,new/'Nested.logicx',sha,edits,True)
        assert not dst.exists()
        apply(new,dst,sha,edits)
        assert hash_tree(new)==original
        a=query(dst)
        assert next(r for r in a['items'] if r['kind']=='tempo')['values']['bpm']==93.5
        assert plistlib.loads((dst/PD.with_name('MetaData.plist')).read_bytes())['BeatsPerMinute']==93.5
        rows=query(dst,track='Bass New',kind='note')['items']
        assert [r['values']['pitch'] for r in rows]==[46,48] and rows[-1]['values']==dict(
            start_tick=1220,pitch=48,duration_ticks=245,velocity=72,channel=1)
        assert next(r for r in a['items'] if r['id']==region['id'])['values']['name']=='Verse'
        final=work/'Notes.logicx'
        inserted=dict(region_id=region['id'],start_tick=480,duration_ticks=300,pitch=59,velocity=65)
        call('logic_edit_notes',source=str(dst),source_sha256=a['source_sha256'],destination=str(final),
             insert=[inserted],delete=[rows[0]['id']])
        assert [r['values']['pitch'] for r in query(final,track='Bass New',kind='note')['items']]==[59,48]
        f=work/'Example.dawproject'
        fixture(f)
        h=call('project_summary',source=str(f))['source_sha256']
        out=work/'FromExchange.logicx'
        call('logic_import',source=str(f),source_sha256=h,destination=str(out))
        ns=query(out,kind='note',track='Keys')['items']
        assert [x['values']['start_tick'] for x in ns]==[3840,4800,5760]
        assert query(out,kind='audio_region')['items'][0]['track']=='Reference'
        media=next((out/'Media/Audio Files').glob('*.wav'))
        with wave.open(str(media),'rb') as w:
            assert w.getnframes()==48000 and w.getframerate()==48000
        changed=work/'AudioKept.logicx'
        before=hash_tree(out)
        apply(out,changed,query(out)['source_sha256'],[(ns[0],'pitch',61)])
        after=hash_tree(changed)
        assert [k for k in before if before[k]!=after[k]]==[PD]
        with zipfile.ZipFile(f,'a') as z:z.writestr('../forbidden.txt','invalid')
        call('logic_import',source=str(f),source_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
             destination=str(work/'Bad.logicx'),error=True)
        assert not (work/'Bad.logicx').exists()
        if fixtures:
            ctr=0
            for src in sorted(fixtures.glob('*.logicx')):
                call('project_summary',source=str(src))
                ctr+=1
            for prefix in ('F4b_', 'F4c_'):
                src=next(fixtures.glob(prefix+'*.logicx'))
                old=hash_tree(src)
                reply=query(src,kind='note')
                ns=reply['items']
                assert [x['values']['pitch'] for x in ns]==[36,60,84]
                assert ns[0]['values']['start_tick']==(0 if prefix=='F4b_' else 3840)
                copy=work/src.name
                apply(src,copy,reply['source_sha256'],[(ns[1],'pitch',63)])
                assert query(copy,kind='note')['items'][1]['values']['pitch']==63
                newhash=hash_tree(copy)
                assert old==hash_tree(src) and old.keys()==newhash.keys() and [k for k in old if old[k]!=newhash[k]]==[PD]
                assert sum(a!=b for a,b in zip((src/PD).read_bytes(),(copy/PD).read_bytes()))==1
            assert all(not i['writable'] for i in query(next(fixtures.glob('F2_*')),kind='tempo')['items'])
            print('Existing packages',ctr,'two one-byte edits OK',flush=True)
        print('New, edit, insert/delete, MIDI+WAV import, source hashes, rejection cases OK',flush=True)
    finally:
        p.stdin.close()
        assert p.wait(10)==0


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(sys.argv[1]),Path(tmp),Path(sys.argv[2]) if len(sys.argv)>2 else None)
