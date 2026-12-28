"""Exercise saved CPR MIDI Parts without a DAW. --source is strictly read-only."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from create_and_verify import backend, call, require

def demo(cmd, d):
    d=d.expanduser().resolve()
    d.mkdir(exist_ok=False)
    def step(**q):
        nonlocal number
        number+=1
        (d/('request-%02d.json'%number)).write_text(json.dumps(q,ensure_ascii=False,indent=2),encoding='utf-8')
        return call(cmd,**q)
    number=0
    paths=[d/('%02d.cpr'%n) for n in range(5)]
    step(op='create_project',destination=str(paths[0]),bpm=120,
         tracks=[dict(type='midi',name='Demo'),dict(type='midi',name='Demo')])
    before=hashlib.sha256(paths[0].read_bytes()).hexdigest()
    for i,(action,target) in enumerate([('create',0),('insert',0),('copy',1),('move',0)]):
        info=step(op='midi_parts',source=str(paths[i]))
        tr=info['tracks'][target]
        require(info['ppq']==480 and len(info['tracks'])==2 and 'parts' in tr, 'Unexpected track layout')
        if i==0:
            more=dict(name='Part A',start_tick=1920,length_ticks=1920,
                      notes=[dict(start_tick=1920,duration_ticks=240,pitch=60,velocity=80,channel=1)],
                      cc=[dict(start_tick=1920,controller=1,channel=1,value=80)])
        else:
            source=info['tracks'][1 if action=='move' else 0]
            part,=source['parts']
            more=dict(part_id=part['part_id'])
            if action=='insert':
                more.update(notes=[dict(start_tick=2400,duration_ticks=120,pitch=62,velocity=90,channel=2)],
                            cc=[dict(start_tick=2400,controller=11,channel=2,value=76)])
            else:
                more.update(start_tick=3840 if action=='copy' else 0)
        r=step(op='edit_midi_parts',action=action,source=str(paths[i]),destination=str(paths[i+1]),
               track_id=tr['track_id'],expect_name=tr['name'],source_sha256=info['source_sha256'],**more)['result']
        require(r['verified'] and r['inverse_arrangement_verified'] and r['host_playback_verified'] is False,
                'Unverified Part change')
        require(hashlib.sha256(paths[i].read_bytes()).hexdigest()==info['source_sha256'],'Source changed')
    final=step(op='midi_parts',source=str(paths[-1]))
    a,b=final['tracks']
    require([p['start_tick'] for p in a['parts']]==[0,1920] and b['parts']==[],'Wrong Part positions')
    report=step(op='diagnose_project',source=str(paths[-1]))
    counts=report['source_stats']
    require(counts['status']=='read' and counts['notes']==4 and counts['cc']==4 and
            counts['cc_by_controller']=={'1':2,'11':2},'Check the final events')
    require(hashlib.sha256(paths[0].read_bytes()).hexdigest()==before,'Original changed')
    return dict(verified=True,parts=2,notes=4,cc=4,starts=[0,1920],requests=number,
                original_unchanged=True,host_playback_verified=False)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    group=ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--source',type=Path,help='Read a saved CPR or NPR. Results include track names. Keep local.')
    group.add_argument('--demo',type=Path,help='New directory for an isolated example')
    ap.add_argument('--cli')
    args=ap.parse_args()
    cmd=backend(args.cli,False)
    if args.source:
        return call(cmd,op='midi_parts',source=str(args.source.expanduser().resolve(strict=True)))
    # Probe first so an obsolete CLI cannot create even the demo project.
    call(cmd,op='midi_parts',source=str(Path(__file__).resolve().with_name('Melody.cpr')))
    return demo(cmd,args.demo)

if __name__=='__main__':
    try:
        print(json.dumps(main(),ensure_ascii=True,indent=2))
    except Exception as error:
        print(str(error),file=sys.stderr)
        sys.exit(1)

