"""Offline native timeline regression. No DAW launch. Optional --sample uses a private two-marker fixture."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

app=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(app),str(app/'prism')]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(args):
    root=Path(tempfile.mkdtemp(dir=args.output.resolve(),prefix='timeline-'))
    if args.lite:
        import product_edition
        product_edition.current=product_edition.LITE
    passed=[]
    blocked=[]
    def call(q,fail=None):
        if args.cli:
            proc=subprocess.run([str(args.cli),'--project-api','-'],input=json.dumps(q).encode(),capture_output=True,timeout=60)
            r=json.loads(proc.stdout.decode('utf-8-sig'))
            if fail:
                assert proc.returncode and 'error' in r,fail
            else:
                assert not proc.returncode and 'error' not in r,r
        else:
            from project_api import execute
            try:r=execute(q)
            except (ValueError,FileExistsError):
                if not fail:raise
            else:
                assert not fail,fail
        if fail:
            assert not Path(q['destination']).exists()
            blocked.append(fail)
        else:return r
    def inspect(p,op='summary',**kw):
        return call(dict(op=op,source=str(p),**kw))
    def query(p,k,**kw):return inspect(p,'query',kind=k,**kw)['items']
    def write(p,op,label,fail=None,**args):
        d=p.with_name(label+p.suffix)
        data=dict(op=op,source=str(p),destination=str(d),source_sha256=sha(p))
        result=call({**data,**args},fail)
        if not fail:
            assert d.is_file() and inspect(d)['gap_count']==0
            if 'output_sha256' in result['result']:assert sha(d)==result['result']['output_sha256']
        return d
    def cases(p,tag,original=False):
        before=sha(p)
        stats=inspect(p)
        assert stats['counts']['marker']==2 and stats['gap_count']==0
        tree=inspect(p,'track_tree')['tracks']
        tid=next(t['id'] for t in tree if t['type']=='marker')
        sections=query(p,'arranger_section')
        assert [(r['values']['name'],r['tick'],r['values']['length_ticks'],r['seconds']) for r in sections]==[
            ('A',1920,30720,2),('B',32640,15360,34)]
        assert query(p,'arranger_section',offset=1,limit=1)==[sections[1]]
        assert query(p,'arranger_chain')[0]['values']['entries']==[]
        markers=query(p,'marker')
        assert [m['tick'] for m in markers]==[48000,61440] and markers[0]['position_limits']['maximum']==61440
        assert [m['tick'] for m in query(p,'marker',from_tick=48000,to_tick=61440)]==[48000]
        passed.append(tag+'_query')
        def edit(src,name,changes,fail=None,**kw):
            return write(src,'edit_markers',tag+name,fail,track_id=tid,changes=changes,**kw)
        changes=[dict(action='add',marker_id=i,start_tick=x) for i,x in enumerate([64800,66720,68160,70080],3)]
        six=edit(p,'Six',changes)
        assert [m['tick'] for m in query(six,'marker')]==[48000,61440,64800,66720,68160,70080]
        assert query(six,'arranger_section')==sections
        if original:assert six.stat().st_size-p.stat().st_size==272
        inv=[dict(action='delete',marker_id=c['marker_id'],expect_start_tick=c['start_tick'],expect_name='') for c in changes]
        back=edit(six,'Back',inv)
        assert sha(back)==before
        passed.extend([tag+'_add_four',tag+'_delete_byte_restore'])
        edit2=dict(action='update',marker_id=2,expect_start_tick=61440,expect_name='',start_tick=1800,name='前奏 Intro')
        moved=edit(p,'Named',[edit2])
        m=query(moved,'marker')
        assert m[0]['values']['marker_id']==2 and m[0]['values']['name']=='前奏 Intro' and m[1]['tick']==48000
        assert query(moved,'arranger_section')==sections and inspect(moved,'track_tree')['tracks']==tree
        passed.append(tag+'_rename_move')
        r=write(p,'set_tempo_map',tag+'Same',tempos=[dict(tick=0,bpm=120)],preserve_audio_absolute_seconds=True)
        if original:assert sha(r)==before
        fast=write(p,'set_tempo_map',tag+'Tempo',tempos=[dict(tick=0,bpm=96)],preserve_audio_absolute_seconds=True)
        assert abs(query(fast,'arranger_section')[1]['seconds']-42.5)<1e-5
        assert [m['tick'] for m in query(fast,'marker')]==[48000,61440]
        two=write(p,'set_tempo_map',tag+'Step',tempos=[dict(tick=0,bpm=120),dict(tick=32640,bpm=96)],preserve_audio_absolute_seconds=True)
        assert len(query(two,'tempo'))==2 and abs(query(two,'marker')[0]['seconds']-54)<1e-5
        passed.extend([tag+'_same_clock',tag+'_new_clock',tag+'_clock_two_points'])
        tracks=[dict(id=t['id']) for t in tree]
        tracks[-2:]=reversed(tracks[-2:])
        reordered=write(p,'arrange_tracks',tag+'Order',tracks=tracks)
        assert [t['name'] for t in inspect(reordered,'track_tree')['tracks']][-2:]==[t['name'] for t in tree][-2:][::-1]
        assert query(reordered,'arranger_section')==sections and query(reordered,'marker')==markers
        passed.append(tag+'_reorder')
        sid=sections[0]['id']
        adjusted=write(p,'apply',tag+'Section',changes=[dict(id=sid,parameter='name',expect='A',value='X'),
                                                       dict(id=sid,parameter='length_ticks',expect=30720,value=28800)])
        assert query(adjusted,'arranger_section')[0]['values']['name']=='X' and query(adjusted,'marker')==markers
        passed.append(tag+'_section_edit')
        for i,(why,updates) in enumerate([('existing_id',[dict(changes[0],marker_id=2)]),
            ('same_tick',[dict(changes[0],start_tick=48000)]),('name_conflict',[dict(edit2,expect_name='wrong')]),
            ('missing_delete',inv[:1]),('duplicate_action',changes[:1]*2),('too_late',[dict(changes[0],start_tick=9999999)])]):
            edit(p,'Reject'+str(i),updates,tag+'_'+why)
        edit(p,'RejectStale',changes,tag+'_wrong_hash',source_sha256='0'*64)
        assert sha(p)==before
        return stats['version']

    result={}
    for ext in ('cpr','npr'):
        path=root/('Test.'+ext)
        tracks=[dict(type='arranger',name='Sections',events=[dict(name='A',start_tick=1920,length_ticks=30720),
                 dict(name='B',start_tick=32640,length_ticks=15360)]),
                dict(type='marker',name='Markers',events=[dict(marker_id=1,start_tick=48000),dict(marker_id=2,start_tick=61440)]),
                dict(type='midi',name='M1'),dict(type='midi',name='M2',notes=[dict(start=80,duration=.1,pitch=60,velocity=55)])]
        spec=dict(op='create_project',destination=str(path),tracks=tracks,bpm=120)
        call(spec)
        result['version']=cases(path,ext)
        bad=dict(tracks[0],events=[dict(name='A',start_tick=0,length_ticks=2300),dict(name='B',start_tick=300,length_ticks=900)])
        call(dict(spec,destination=str(root/('bad.'+ext)),tracks=[bad]),ext+'_bad_sections')
    if args.sample:
        original=sha(args.sample)
        path=Path(shutil.copyfile(args.sample,root/'Local.cpr'))
        cases(path,'local12',True)
        assert original==sha(args.sample)==sha(path)
        result['sample_digest_unchanged']=True
    result.update(passed=passed,blocked=blocked,host_open_verified=False)
    print(json.dumps(result))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--sample',type=Path)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--output',required=True,type=Path)
    options=parser.parse_args()
    options.output.mkdir(parents=True,exist_ok=True)
    run(options)
