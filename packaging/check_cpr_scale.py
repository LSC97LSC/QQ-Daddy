"""Scale and integrity test. No host or plugin execution. Use only an independent template."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from collections import Counter

app=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(app),str(app/'prism')]

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def states(path):
    from instrument_api import native_instances
    from native_events import Arrangement
    with Arrangement(path) as a:
        rows=[]
        for info,spans in native_instances(a):
            assert 'unavailable' not in info and b'Comp' in spans
            rows.append((info,{k:hashlib.sha256(a.view[pos:pos+n]).hexdigest() for k,(pos,n) in spans.items()}))
        return rows

def run(args):
    from parameter_native import read
    d=Path(tempfile.mkdtemp(prefix='count-test-',dir=args.output.resolve()))
    def ask(op,**kw):
        q=dict(op=op,**kw)
        if not args.cli:
            from project_api import execute
            return execute(q)
        p=subprocess.run([str(args.cli),'--project-api','-'],input=json.dumps(q).encode(),capture_output=True,timeout=150)
        r=json.loads(p.stdout)
        if p.returncode or 'error' in r: raise ValueError(str(r)[:250])
        return r
    def get(p):return ask('midi_parts',source=str(p))
    def key(track,record):
        return (track,record['channel'],round(record['start_tick'],6),
            ('cc',record['controller'],record['value']) if 'controller' in record else
            ('note',record['pitch'],record['velocity'],round(record['duration_ticks'],6)))
    def signature(p):
        idx=read(p)
        assert not idx.gaps,idx.gaps[:2]
        counts=Counter()
        for row in idx.rows.values():
            if row.kind not in ('cc','note'):continue
            v=row.values.copy()
            if row.kind=='note':v['duration_ticks']=v['end_tick']-v['start_tick']
            counts[key(row.track,v)]+=1
        return counts
    tracks=[dict(name='Check %02d'%i,type='midi') for i in range(40)]
    if args.template:
        p=args.template.resolve(strict=True)
        before=digest(p)
        sources=[t for t in get(p)['tracks'] if t['type']=='instrument' and not t.get('unavailable')]
        assert len(sources)>=21,'Supply a test CPR with 21 distinct, supported instrument tracks'
        for t,s in zip(tracks[:21],sources):
            t.update(type='instrument',template_project=str(p),template_track=s['name'])
    totals={1:4592,11:1240,58:765,64:275}
    plan={1:153,11:59,58:32,64:13}
    def share(total,first,i):
        if i==0:return first
        return (total-first)//20+(i<=(total-first)%20)
    def data(i):
        # Constant test note, no melody or project-derived event content.
        notes=[dict(start_tick=24*j,duration_ticks=12,velocity=1+j%127,channel=i%16+1,pitch=60)
               for j in range(share(2856,82,i))]
        cc=[dict(start_tick=j*12,channel=i%16+1,controller=c,value=(i+j*7+c)%128)
            for c,n in totals.items() for j in range(share(n,plan[c],i))]
        return notes,cc
    n,c=data(0)
    tracks[21].update(notes=[dict(start=r['start_tick']/960,duration=r['duration_ticks']/960,
        pitch=r['pitch'],channel=r['channel'],velocity=r['velocity']) for r in n],
        cc=[dict(start=r['start_tick']/960,controller=r['controller'],value=r['value'],channel=r['channel']) for r in c])
    first=d/'input.cpr'
    made=ask('create_project',bpm=120,destination=str(first),tracks=tracks)['result']
    assert made['verified'] and len(made['tracks'])==40
    inst=states(first)
    assert len(inst)==(21 if args.template else 0)
    assert len({meta['instance'] for meta,blobs in inst})==len(inst)
    print('PASS 40 tracks,',len(inst),'saved instances. Constructed independent test',flush=True)
    src=first
    expected=Counter()
    for i in range(21):
        n,c=data(i)
        info=get(src)
        assert len(info['tracks'])==40
        tr=info['tracks'][i]
        assert not tr['parts'] and tr['name']==tracks[i]['name']
        dest=d/('%02d.cpr'%(i+1))
        opts=(dict(action='move',part_id=info['tracks'][21]['parts'][0]['part_id']) if i==0 else
              dict(action='create',name='Check Part',length_ticks=3840,notes=n,cc=c))
        item=ask('edit_midi_parts',source=str(src),destination=str(dest),source_sha256=info['source_sha256'],
                 track_id=tr['track_id'],expect_name=tr['name'],start_tick=0,**opts)['result']
        assert item['verified'] and item['inverse_arrangement_verified'] and not item['host_playback_verified']
        assert item['notes']==len(n) and item['cc']==len(c) and info['source_sha256']==digest(src)
        expected.update(key(tr['name'],r) for r in n+c)
        if i==0:
            assert signature(dest)==expected and not get(dest)['tracks'][21]['parts']
            print('PASS MIDI to target Part move. 82 notes, 257 CC, source track empty on copy',flush=True)
        src=dest
    final=signature(src)
    if final!=expected:
        raise AssertionError((list((expected-final).items())[:1],list((final-expected).items())[:1]))
    assert states(src)==inst and made['sha256']==digest(first)
    if args.template:assert digest(p)==before
    diag=ask('diagnose_project',source=str(first),compare_to=str(src))
    result=diag['comparison_stats']
    assert result['notes']==2856 and result['cc']==6872 and result['gap_count']==0 and result['status']=='read'
    assert result['cc_by_controller']=={str(k):v for k,v in totals.items()}
    assert sum(final.values())==9728
    evidence=dict(version=diag['version'],edition=diag['edition'],tracks=40,instruments=len(inst),
        all_states_unchanged=True,original_unchanged=True,matched_events=9728,verified_inverses=21,
        first_part=dict(notes=82,cc=257),final=result,host_playback_verified=False)
    (d/'results.json').write_text(json.dumps(evidence,indent=2),encoding='utf8')
    print('PASS SCALE',json.dumps(evidence),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--cli',type=Path)
    p.add_argument('--template',type=Path,help='Independent factory Symphonic Orchestra CPR, optional')
    p.add_argument('--output',required=True,type=Path)
    run(p.parse_args())

