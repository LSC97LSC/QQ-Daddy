"""Synthetic Logic-to-Steinberg coverage, counts and redacted feedback. Never opens a DAW."""
import argparse, json, sys, tempfile, subprocess
from pathlib import Path

APP=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(APP),str(APP/'prism')]
import product_edition, logic_project as lp
from logicx.projectdata import KART_CHAN
from logic_recheck import fixture, u32, u16, set16, set32, compare_previous, check, field_note


def small(parent,variant='plain'):
    """23 saved rows, 6 MIDI placements, 1 PCM placement. No data from a user's project."""
    dest=fixture(parent,variant)
    pd=lp.PD.parse(lp.main_data(dest))
    marked=variant=='marked'
    def patch(rec,b):
        set32(b,28,len(b)-36)
        rec.raw=bytes(b)
    rr=pd.records
    ka=[r for r in rr if r.tag==b'karT' and len(r.raw)>36 and u32(r.raw,8)==0x40000]
    skip={id(r) for r in ka[23:-1]}
    for i,r in enumerate(ka[:23],1):
        b=bytearray(r.raw)
        b[76]&=~64
        if marked and i==8:b[76]|=64
        if marked and i==9:set32(b,KART_CHAN,u32(ka[0].raw,KART_CHAN))
        r.raw=bytes(b)
    idx=pd._arrange_audio_evsq(rr)
    arrange=rr[idx]
    data=arrange.raw[36:]
    placements=bytearray()
    for i in range(1,8):
        off=((i-1) if i<=6 else 21)*80
        e=bytearray(data[off:off+80])
        set16(e,20,i)
        set32(e,16,10000+i)
        set32(e,4,34560+400*i)
        if i==7:
            placements+=e
            continue
        cid=u32(e,32)<<16
        def rec(t):
            return next(r for r in rr if r.tag==t and u32(r.raw,8)==cid)
        reg=rec(b'qeSM')
        b=bytearray(reg.raw)
        n=u16(b,52)
        d=n+n%2-6
        set16(b,272+d,65536-i)
        set32(b,64+d,0)
        set32(b,284+d,400*i)
        set32(b,120+d,380)
        if marked and i==2:b[138+d]=e[12]=1
        reg.raw=bytes(b)
        seq=rec(b'qSvE')
        events=bytearray()
        for j in range(62+int(i==1)):
            events+=lp.PD._enc_note_event(j*4,60,90,2,j==61+int(i==1))
        for j in range(257+int(i<=4)):
            b=bytearray(16)
            b[0]=0xe1;b[10]=2*(j%128);b[11]=64;b[12]=j%128;b[15]=1
            set32(b,4,38400+j)
            events+=b
        if (marked and i in (1,2)) or (variant=='outside' and i==1):
            for tick in ((70,410) if marked else (410,)):
                m=bytearray(16);m[0]=0xbf;m[11]=83;m[12]=11;m[15]=1
                set32(m,4,38400+tick)
                events+=m
        patch(seq,bytearray(seq.raw[:36])+events+lp.PD.NOTE_QSVE_TAIL)
        placements+=e
    patch(arrange,bytearray(arrange.raw[:36])+placements+lp.PD.NOTE_QSVE_TAIL)
    for r in rr:
        if r.tag==b'qSvE' and r.raw[6:8]==b'\x03\0' and r.raw[36]==96:
            b=bytearray(r.raw)
            set32(b,40,38400)
            set32(b,52,1800002)
            r.raw=bytes(b)
    b=bytearray(rr[0].raw)
    for k in lp.PD.GNOS_TEMPO_RELOFFS:set32(b,k,1800002)
    rr[0].raw=bytes(b)
    pd.records[:]=[r for r in rr if id(r) not in skip]
    (dest/lp.DATA).write_bytes(pd.serialize())
    import plistlib
    (dest/lp.DATA).with_name('MetaData.plist').write_bytes(plistlib.dumps(dict(NumberOfTracks=23,
        AudioFiles=['Audio Files/Pulse00.wav'])))
    return dest


def reject_silent_changes(src,target,call):
    """Unchanged totals and a valid CPR are insufficient proof of a faithful conversion."""
    import plistlib,struct
    from native_events import Arrangement
    from logic_media import packaged_source
    from collections import Counter
    def verify(path):
        return call(src,'logic.verify_transfer',target=str(path))['result']
    with Arrangement(target) as a:
        _,_,b,e,*_=next(x for x in a.track_rows() if x[0]=='MMidiTrackEvent')
        _,_,attrs,lim=a.archive.node(b,e)
        _,start,stop,_,_=next(iter(a.events(attrs,lim)))
        flags,origin,length,offset=a.geometry(start,stop)
        marker=bytes(a.view[start:start+39])
    plain=target.read_bytes()
    assert plain.count(marker)==1
    pos=plain.index(marker)
    for field,at,fmt,value in (('muted',0,'>H',flags^2),('length_ticks',10,'>d',length-2)):
        clone=target.with_name('changed-'+field+'.cpr')
        changed=bytearray(plain)
        struct.pack_into(fmt,changed,pos+at,value)
        clone.write_bytes(changed)
        r=verify(clone)
        assert r['status']=='differences' and r['pcm_verified'] and not r['midi_part_mute_verified']
        assert r['different_rows'][0]['differences']['midi_parts']['different_fields']==[field]
        assert r['midi']['note']['matched']==373 and r['midi']['pitch_bend']['matched']==1546
    path=target.parent/'Audio/Audio-0001.wav'
    pcm=path.read_bytes()
    changed=bytearray(pcm)
    changed[pcm.index(b'data')+8+180]^=1
    try:
        path.write_bytes(changed)
        r=verify(target)
        assert r['audio_geometry_match'] and r['status']=='differences' and not r['pcm_verified']
        assert r['different_rows']==[dict(row=7,differences=dict(pcm=dict(count=1,different_fields=['samples'])))]
        path.write_bytes(b'incomplete')
        r=verify(target)
        assert r['status']=='limited_match' and not r['pcm_verified'] and r['pcm']['unchecked_rows']==[7]
        assert r['audio_geometry_match'] is None and r['audio_geometry_unchecked_rows']==[7]
    finally:path.write_bytes(pcm)
    meta=(src/lp.DATA).with_name('MetaData.plist')
    raw=meta.read_bytes()
    try:
        meta.write_bytes(plistlib.dumps(dict(NumberOfTracks=24,AudioFiles=['/not-a-source/do-not-read.wav'])))
        r=verify(target)
        assert r['metadata']['status']=='conflict' and r['status']=='limited_match' and r['pcm_verified']
        assert 'do-not-read' not in json.dumps(r)
    finally:meta.write_bytes(raw)
    assert verify(target)['status']=='limited_match'
    # The event bytes are intact but forcing two input channels to one changes playback.
    from native_arrange import TrackTree
    from native_parts import midi_selector
    import struct
    with Arrangement(target) as a:
        tr=next(t for t in TrackTree(a).by_id.values() if t.kind=='midi')
        assert midi_selector(a,tr)=='any'
        first,last=tr.row[2:4]
        data=bytes(a.view[first:last])
        assert plain.count(data)==1
        from native_document import string
        marker=string('All MIDI Inputs',False)
        off=data.rfind(marker)
        assert off>0 and data[off+len(marker):][:4]==bytes.fromhex('ffffffff')
        at=plain.index(data)+off+len(marker)
    changed=bytearray(plain)
    struct.pack_into('>I',changed,at,2)
    copy=target.with_name('changed-channel.cpr')
    copy.write_bytes(changed)
    result=verify(copy)
    assert result['status']=='differences' and result['midi_part_events_verified']
    assert result['different_rows']==[dict(row=1,differences=dict(midi_output_selector=dict(changed=True)))]
    count=Counter()
    folder=target.parent/'unicode.logicx'/'Media'/'Audio Files'
    folder.mkdir(parents=True)
    (folder/'e\u0301.wav').write_bytes(pcm)
    f=packaged_source(folder.parent.parent,'\xe9.wav',{},count)
    assert f and f.read_bytes()==pcm
    print('LOGIC_CONTENT_PASS',flush=True)


def check_unplaced(root,call):
    """A MIDI sequence still has its row backlink but no active placement."""
    src=small(root,'detached')
    pd=lp.PD.parse(lp.main_data(src))
    seq=pd.records[pd._arrange_audio_evsq(pd.records)]
    b=bytearray(seq.raw)
    assert u16(b,36+80*3+20)==4
    del b[36+80*3:36+80*4]
    set32(b,28,len(b)-36)
    # Independent unresolved audio position field. No guessing its units.
    set16(b,36+80*5+2,214)
    seq.raw=bytes(b)
    (src/lp.DATA).write_bytes(pd.serialize())
    info=call(src,'summary')
    d=info['logic_diagnostics']
    assert d['unplaced_midi_rows']==[4] and 4 in d['no_region_rows'] and d['subtick_audio_rows']==[7],d
    r=call(src,'transfer',format='npr',output_dir=str(root))['result']
    t=r['logic_transfer']
    assert r['partial'] and t['partial_reasons']['unplaced_midi_hints']==1
    assert t['unresolved_placement_fields']==[dict(row=7,kind='audio',placement=6,raw=214,whole_tick_960=2800)]
    v=call(src,'logic.verify_transfer',target=r['project'])['result']
    assert v['status']=='limited_match' and not v['different_rows'] and v['placeholder_names_matched']==17
    assert v['midi_parts']['matched']==5 and v['midi']['note']['matched']==311
    print('LOGIC_UNPLACED_PASS',flush=True)


def check_folders(root,call,src):
    """Move synthetic placements to leave two explicit stack headers, no real music."""
    from logic_audit import confirmed_folders
    pd=lp.PD.parse(lp.main_data(src))
    rr=pd.records
    ka=[r for r in rr if r.tag==b'karT' and len(r.raw)>36 and u32(r.raw,8)==0x40000]
    for n in (3,11):
        r=ka[n-1]
        raw=bytearray(r.raw)
        raw[76]|=64
        r.raw=bytes(raw)
    ar=rr[pd._arrange_audio_evsq(rr)]
    raw=bytearray(ar.raw)
    for j,row in enumerate((6,7,8,9,10,12,1)):
        off=36+80*j
        set16(raw,off+20,row)
        set32(raw,off+16,u32(ka[row-1].raw,KART_CHAN)>>16)
        if j==6:
            raw[off+12]=1
            continue
        cid=u32(raw,off+32)<<16
        reg=next(r for r in rr if r.tag==b'qeSM' and u32(r.raw,8)==cid)
        b=bytearray(reg.raw)
        k=u16(b,52)
        set16(b,272+k+k%2-6,65536-row)
        reg.raw=bytes(b)
    ar.raw=bytes(raw)
    (src/lp.DATA).write_bytes(pd.serialize())
    report=call(src,'summary')
    sha=report['source_sha256']
    d=report['logic_diagnostics']
    assert d['no_region_stack_rows']==[3,11] and d['no_region_count']==16
    def option(*pairs):
        return dict(source_sha256=sha,ranges=[dict(header_row=a,last_row=b) for a,b in pairs])
    arr=lp.Session(lp.main_data(src),src).arrangement
    def parse(v):return confirmed_folders(arr[0],arr[3],v,sha)
    valid=option((3,10),(11,22))
    assert parse(valid)=={3:10,11:22}
    for bad in [option(),option((3,3)),option((3,11)),option((3,13),(11,22)),
                option((3,7),(3,8)),option((3,24)),option((True,4)),option((2,8)),
                option((3,4.5)),option((12,18)),dict(valid,source_sha256='0'*64)]:
        try:parse(bad)
        except ValueError:pass
        else:raise AssertionError('Unsafe mapping accepted')
    for fmt,binding in [('cpr',valid),('npr',option((3,22),(11,16)))]:
        a=call(src,'transfer',format=fmt,output_dir=str(root),logic_stacks=binding)['result']
        target=Path(a['project'])
        review=a['logic_transfer']['host_review']
        assert a['partial'] and a['tracks']==23 and a['logic_transfer']['review_placeholder_rows']==14
        assert a['logic_transfer']['partial_reasons']==dict(folder_substitution=2,placeholder_rows=14)
        assert review['all_audio_regions_muted_rows']==[1] and not review['output_connections_verified']
        assert [x['row'] for x in review['midi_rows']]==[6,7,8,9,10,12]
        assert sum(x['unmuted_notes'] for x in review['midi_rows'])==373
        tree=call(target,'track_tree')['tracks']
        assert tree[2]['type']=='folder'
        if fmt=='cpr':assert len(tree[2]['children'])==7 and len(tree[3]['children'])==11
        else:assert len(tree[2]['children'][7]['children'])==5
        args=dict(source_sha256=sha,target_sha256=a['output_sha256'],target=str(target))
        v=call(src,'logic.verify_transfer',logic_stacks=binding,**args)['result']
        assert v['status']=='limited_match' and v['folder_layout_verified'] and not v['different_rows'],v
        assert v['midi_part_events_verified'] and v['midi_parts']['matched']==6 and v['pcm_verified']
        assert v['midi']['note']['matched']==373 and v['midi']['pitch_bend']['matched']==1546
        assert v['placeholder_names_matched']==v['placeholder_rows_without_events']==14
        assert v['host_review']==review and not v['host_open_verified']
        bad=call(src,'logic.verify_transfer',logic_stacks=option((3,9),(11,22)),**args)['result']
        assert bad['status']=='layout_mismatch' and 10 in bad['different_folder_rows']
        assert call(src,'logic.verify_transfer',**args)['result']['status']=='layout_mismatch'
        assert lp.digest(lp.main_data(src))==sha
    print('LOGIC_CONFIRMED_FOLDERS_PASS',flush=True)


def run(args):
    product_edition.current=product_edition.LITE if args.lite else product_edition.FULL
    import project_api, logic_audit, logic_recheck
    root=Path(tempfile.mkdtemp(dir=args.output,prefix='logic-audit-'))
    print(root,flush=True)
    v=product_edition.current.version
    def call(p,op,**spec):
        q=dict(op=op,source=str(p),**spec)
        if args.cli:
            proc=subprocess.run([str(args.cli),'--project-api','-'],input=json.dumps(q).encode(),timeout=100,capture_output=True)
            assert proc.returncode==0, proc.stdout[:500]
            data=json.loads(proc.stdout)
        else:data=project_api.execute(q)
        assert data['version']==v
        return data
    for variant in ('plain','marked','outside'):
        src=small(root,variant)
        digest=lp.digest(lp.main_data(src))
        info=call(src,'summary')
        d=info['logic_diagnostics']
        assert d['no_region_rows']==list(range(8,24)) and d['rows']==23
        tracks=call(src,'query',kind='track',limit=30)['items']
        assert len(tracks)==23 and tracks[7]['values']['content']=='no_region'
        assert [t['values']['arrange_row'] for t in tracks]==list(range(1,24))
        assert info['counts']['note']==373 and info['counts']['pitch_bend']==1546
        if variant=='plain':
            assert d['cc']['finding']=='none_detected'
        elif variant=='marked':
            assert d['no_region_stack_hints']==d['no_region_shared_hints']==1
            assert tracks[7]['values']['stack_header'] and tracks[8]['values']['shared_channel']
            assert d['cc']==dict(raw=4,in_regions=2,active=1,muted=1,outside=2,tracks=2,by_controller={'11':2},finding='identified')
        else:assert d['cc']['finding']=='outside_only' and d['cc']['outside']==1
        for fmt in ('cpr','npr'):
            r=call(src,'transfer',format=fmt,output_dir=str(root))['result']
            assert r['source_sha256']==digest==lp.digest(lp.main_data(src))
            assert r['readback_verified'] and not r['host_open_verified']
            assert (r['tracks'],r['midi_tracks'],r['audio_tracks'],r['empty_tracks'])==(23,6,1,16)
            assert r['pcm_verified']==1 and r['bpm']==180.0002
            assert r['logic_diagnostics']==d
            target=Path(r['project'])
            pair=dict(target=str(target),source_sha256=digest,target_sha256=r['output_sha256'])
            vfy=call(src,'logic.verify_transfer',**pair)['result']
            assert vfy['status']=='limited_match',vfy
            assert vfy['both_hashes_supplied'] and vfy['source_unchanged'] and vfy['target_unchanged']
            assert not vfy['host_open_verified'] and vfy['pcm_verified'] and vfy['midi_part_mute_verified']
            assert vfy['midi_part_events_verified'] and vfy['midi_parts']['matched']==6 and vfy['pcm']['matched']==1
            assert d['metadata']==dict(declared_rows=23,rows_match=True,declared_audio=1,active_media_names_match=True,status='checked')
            assert r['logic_transfer']['midi_parts_verified']==6 and r['logic_transfer']['midi_part_mute_verified']
            assert vfy['tempo_match'] and vfy['meter_match'] and vfy['audio_geometry_match']
            assert vfy['no_region_rows']==vfy['placeholder_rows_without_events']==16
            assert vfy['midi']['pitch_bend']['matched']==1546 and vfy['midi']['note']['matched']==373
            assert vfy['midi']['cc']['matched']==(2 if variant=='marked' else 0)
            if variant=='marked':
                assert d['no_region_stack_rows']==[8] and d['no_region_shared_rows']==[9]
            if variant=='plain' and fmt=='cpr':
                # Make a real copy with two wrong MIDI values. All totals stay identical.
                reject_silent_changes(src,target,call)
                different=root/'same_counts.cpr'
                first=call(target,'query',kind='note',limit=1)['items'][0]
                bend=call(target,'query',kind='pitch_bend',limit=1)['items'][0]
                edits=[dict(id=row['id'],parameter=k,expect=row['values'][k],value=row['values'][k]+1)
                       for row,k in ((first,'pitch'),(bend,'bend'))]
                call(target,'apply',source_sha256=r['output_sha256'],destination=str(different),changes=edits)
                wrong=call(src,'logic.verify_transfer',target=str(different))['result']
                assert wrong['status']=='differences' and not wrong['both_hashes_supplied']
                assert [x['row'] for x in wrong['different_rows']]==[1]
                diff=wrong['different_rows'][0]['differences']
                for kind,want,n in [('note','pitch',373),('pitch_bend','bend',1546)]:
                    assert diff[kind]['different_fields']==[want]
                    assert wrong['midi'][kind]==dict(source=n,target=n,matched=n-1)
                assert not any(k in json.dumps(wrong) for k in (digest,'Test0',str(root),str(target),r['output_sha256']))
                import logic_target
                assert logic_target.file_sha(target)==r['output_sha256']
                if not args.cli:
                    for key in ('source_sha256','target_sha256'):
                        try:call(src,'logic.verify_transfer',**dict(pair,**{key:'0'*64}))
                        except ValueError:pass
                        else:raise AssertionError('Expected fingerprint guard')
                    # Verify timing resolution and file-level audio coverage separately.
                    idx=project_api.index(target)
                    def skew(kind):
                        for k,item in enumerate(project_api.records(idx,dict(kind=kind))):
                            if not k and kind in ('pitch_bend','audio','tempo'):
                                v=dict(item['values'])
                                f={'pitch_bend':'start_tick','audio':'source_offset_seconds','tempo':'bpm'}[kind]
                                v[f]+=.5
                                item=dict(item,values=v)
                            yield item
                    def shifted(kind):
                        for idx2,item in enumerate(project_api.records(idx,dict(kind=kind))):
                            if kind=='audio':
                                v=dict(item['values'])
                                v['start_seconds']+=1/48000
                                item=dict(item,values=v)
                            if kind=='track' and idx2==9:item=dict(item,track='PRIVATE_CHANGED_NAME')
                            if kind=='note' and not idx2:item=dict(item,id=item['id'].replace('/e0/','/e99/'))
                            yield item
                    bad=logic_target.compare(src,digest,target,call(target,'summary'),shifted)
                    assert [x['row'] for x in bad['different_rows']]==[1,7,8]
                    assert bad['different_rows'][0]['differences']['note']['different_fields']==['part']
                    assert not bad['track_names_match'] and bad['placeholder_names_matched']==15
                    assert not bad['audio_geometry_match'] and 'PRIVATE_CHANGED_NAME' not in json.dumps(bad)
                    test=logic_target.compare(src,digest,target,call(target,'summary'),skew)
                    assert [x['row'] for x in test['different_rows']]==[1,7]
                    assert test['different_rows'][0]['differences']['pitch_bend']['different_fields']==['position']
                    assert not test['tempo_match'] and not test['audio_geometry_match'] and test['meter_match']
            a=r['logic_transfer']
            assert a['review_placeholder_rows']==16 and a['counts']['audio']['readback']==1
            assert a['counts']['pitch_bend']['readback']==1546 and a['counts']['note']['readback']==373
            assert a['counts']['cc']==dict(in_regions=2 if variant=='marked' else 0,readback=2 if variant=='marked' else 0)
            assert r['partial'] and r['status']=='partial' and a['partial_reasons']['placeholder_rows']==16
            if variant=='marked':assert a['partial_reasons']==dict(stack_header_hints=1,shared_channel_rows=2,outside_events=2,placeholder_rows=16)
            folder=Path(r['output_directory'])
            assert json.loads((folder/'转换结果.json').read_bytes())==r
            text=(folder/'迁徙说明.txt').read_text('utf8')
            assert '已保留区域静音、音符、CC' not in text and '占位' in text
            assert logic_audit.status_text(r) in text and 'CC    ' in text
            assert ('Partial' in logic_audit.status_text(r,'en'))==r['partial']
        logic_recheck.KIT=args.kit
        report=root/(variant+'.json')
        prev=dict(format='cpr',version='1.5.32',source_sha256=digest,source_counts=dict(r['source_counts']),
                  source='PRIVATE_DO_NOT_INCLUDE',tracks=23,project='NO_PATH')
        prev['source_counts'].pop('midi_programs')
        prev['source_counts']['midi_cc']=0
        report.write_text(json.dumps(prev),'utf8')
        checked=check(src,previous=report)
        assert checked['read_ok'] and checked['source_unchanged']
        assert checked['comparison']['status']=='compared'
        assert checked['comparison']['changed']==(['midi_cc'] if variant=='marked' else [])
        assert 'midi_programs' not in checked['comparison']['counts']
        serialized=json.dumps(checked)+field_note(checked)
        assert not any(s in serialized for s in (digest,'PRIVATE_DO_NOT_INCLUDE','NO_PATH',str(root),'Pulse00','Test0'))
        assert compare_previous(report,'0'*64,checked)==dict(status='different_source')
        paired={k:prev[k] for k in ('format','version','source_counts','tracks')}
        paired['projectdata_match']=logic_recheck.projectdata_match(digest)
        report.write_text(json.dumps(paired),'utf8')
        assert compare_previous(report,digest,checked)==checked['comparison']
        assert compare_previous(report,'0'*64,checked)==dict(status='different_source')
        assert compare_previous(report,digest,dict(checked,arrangement={'multiple_alternatives':1}))['status']=='incomplete_or_other_layout'
        report.write_text(json.dumps(dict(paired,source_sha256=digest)),'utf8')
        assert compare_previous(report,digest,checked)==dict(status='invalid_report')
        bad=root/'bad.json'
        bad.write_text('{"version":1,"version":2}',encoding='utf8')
        assert compare_previous(bad,digest,checked)==dict(status='invalid_report')
        print(variant,'OK',d['cc']['finding'],a['partial_reasons'],flush=True)
    check_folders(root,call,small(root,'stacks'))
    check_unplaced(root,call)
    print('LOGIC_AUDIT_PASS',v,product_edition.current.name)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--cli',type=Path)
    p.add_argument('--kit',type=Path)
    p.add_argument('--lite',action='store_true')
    args=p.parse_args()
    if not args.kit:
        # Exercise the source modules without needing a built desktop program.
        import zipfile
        path=Path(tempfile.mkdtemp(dir=args.output))/'version.zip'
        with zipfile.ZipFile(path,'x') as z:z.writestr('tools.json',json.dumps(dict(version=product_edition.current.version)))
        args.kit=path
    run(args)
