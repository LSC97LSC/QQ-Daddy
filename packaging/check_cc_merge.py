"""Synthetic split, joined and partially edited MIDI. Both editions, source or CLI."""
import argparse
import platform
import tempfile
from pathlib import Path
from check_cc_rescue import bindings, sha


def check(d,cli,lite):
    ask,mcp=bindings(cli,lite)
    import product_edition
    for ext in ['.cpr','.npr']:
        root=d/ext[1:]
        root.mkdir()
        def file(label):
            return root/(label+ext)
        title='Test'
        def note(t):
            return dict(start_tick=t,duration_ticks=48,pitch=60,velocity=61,channel=2)
        def cc(t,value=68,channel=2,control=11):
            return dict(start_tick=t,channel=channel,controller=control,value=value)

        def make(label,blocks):
            base=file(label+'-empty')
            ask('create_project',destination=str(base),bpm=120,tracks=[
                dict(type='midi',name=title),dict(type='midi',name='Guard',
                    notes=[dict(start=0,duration=.125,channel=1,pitch=60,velocity=17)])])
            for i,(start,length,notes,points) in enumerate(blocks):
                path=file(label+'-'+str(i))
                target=ask('midi_parts',source=str(base))['tracks'][0]
                a=ask('edit_midi_parts',action='create',source=str(base),source_sha256=sha(base),
                    destination=str(path),track_id=target['track_id'],expect_name=title,name='Part',
                    start_tick=start,length_ticks=length,notes=notes,cc=points)
                assert a['result']['verified']
                base=path
            return base

        n0,n1=note(60),note(2000)
        first=[cc(0,9,2,1),cc(120)]
        last=[cc(1920,11),cc(2222.25,61),cc(3839,0,2,64)]
        local=cc(0,89,2,7)
        t=make('双段',[(0,1920,[n0],[local,first[1]]),(1920,1920,[n1],[last[1]])])
        b=make('单段',[(0,3840,[n0,n1],first+last)])
        r=make('双段参考',[(0,1920,[n0],first),(1920,1920,[n1],last)])
        empty=make('缺失',[(0,3840,[n0,n1],[])])
        def req(a,b):
            x,y=[ask('midi_parts',source=str(f))['tracks'][0] for f in (a,b)]
            return dict(source=str(a),reference=str(b),source_sha256=sha(a),reference_sha256=sha(b),
                        targets=[dict(track_id=x['track_id'],reference_track_id=y['track_id'],expect_name=title)],
                        mode='missing_only')
        q=req(t,b)
        name='restore_midi_cc'
        method='project_restore_midi_cc'
        def attempt(request):
            dest=file('must-not-exist')
            result=ask(name,action='save',destination=str(dest),fail=True,**request)
            assert not dest.exists()
            return result
        def success(request,label):
            probe=mcp(method,action='check',**request)['result']
            assert probe['can_apply'] and not probe['written'] and probe['reason']=='ready'
            dest=file(label)
            res=mcp(method,action='save',destination=str(dest),**request)['result']
            assert res['verified'] and res['inverse_arrangement_verified'] and res['sha256']==sha(dest)
            assert probe['tracks']==res['tracks'] and not res['track_output_changed']
            for path in ('source','reference'):
                assert sha(Path(request[path]))==request[path+'_sha256']
            return dest,res
        attempt(dict(q,mode='strict'))
        attempt(dict(q,mode='other'))
        attempt(dict(q,reference_sha256='0'*64))
        out,res=success(q,'合并')
        assert (res['added_cc'],res['existing_cc'],res['matching_cc'],res['target_only_cc'])==(3,3,2,1)
        assert res['parts']==res['changed_parts']==2 and res['tracks'][0]['reference_parts']==1
        def events(f):
            items=ask('query',source=str(f),kind='cc')['items']
            return sorted((row['id'].split('/')[1],row['tick'],row['values']['value'],row['values']['controller'],row['values']['channel']) for row in items)
        expected=sorted(('e'+str(int(c['start_tick']>=1920)),c['start_tick'],c['value'],c['controller'],c['channel']) for c in first+last+[local])
        assert events(out)==expected
        unchanged=req(out,b)
        repeat=ask(name,action='check',**unchanged)['result']
        assert repeat['reason']=='nothing_missing' and not repeat['can_apply'] and not repeat['written']
        attempt(unchanged)
        out2,res=success(req(empty,r),'反向')
        assert res['added_cc']==5 and events(out2)==events(b)
        subset=req(t,r)
        spec=subset['targets'][0]
        def pair(i,j):
            return dict(part_id=spec['track_id']+'/e'+str(i),reference_part_id=spec['reference_track_id']+'/e'+str(j))
        def sel(*parts):
            return dict(subset,targets=[dict(spec,parts=list(parts))])
        chosen,res=success(sel(pair(1,1)),'单选')
        assert res['added_cc']==2 and res['parts']==1 and res['changed_parts']==1
        assert [e for e in events(chosen) if e[0]=='e0']==[e for e in events(t) if e[0]=='e0']
        for invalid in [sel(pair(0,1)),sel(pair(0,0),pair(1,0)),sel(pair(1,1),pair(1,0)),
                        sel(pair(5,5)),sel(),dict(sel(pair(0,0)),mode='strict')]:
            attempt(invalid)
        print('PASS',ext,'1:2 and 2:1, partial CC, local points, boundaries, part pairs, stale IDs, no-op',flush=True)
        for i,(point,reason) in enumerate([(cc(120,33),'different_value'),
                               (cc(120,68,3),'possible_channel_change'),(cc(125),'possible_moved_point')]):
            conflict=make('冲突'+str(i),[(0,3840,[n0,n1],[point])])
            change=req(conflict,b)
            bad=mcp(method,action='check',**change)['result']
            assert bad['reason']=='conflict' and not bad['can_apply'] and bad['added_cc']==0
            assert bad['conflicting_cc'] and reason in bad['tracks'][0]['conflicts']
            assert bad['tracks'][0]['conflict_examples'][0]['part_id'].endswith('/e0')
            attempt(change)
            assert sha(conflict)==change['source_sha256']
        # The second part starts later, so the donor's tick 1920 has no owner.
        gap=make('空隙',[(0,1800,[n0],[]),(1950,1890,[n1],[])])
        assert 'outside target' in attempt(req(gap,b))['error']
        print('PASS',ext,'value conflicts, shifted channel, moved controls and unowned gaps',flush=True)
    print('CC_MERGE_PASS',product_edition.current.name,product_edition.current.version,platform.machine(),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    check(Path(tempfile.mkdtemp(prefix='cc-merge-',dir=args.output.resolve())),args.cli,args.lite)
