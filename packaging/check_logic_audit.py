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
    return dest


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
            assert vfy['status']==('events_match' if variant=='plain' else 'limited_match'),vfy
            assert vfy['both_hashes_supplied'] and vfy['source_unchanged'] and vfy['target_unchanged']
            assert not vfy['host_open_verified'] and not vfy['pcm_verified'] and not vfy['midi_part_mute_verified']
            assert vfy['tempo_match'] and vfy['meter_match'] and vfy['audio_geometry_match']
            assert vfy['no_region_rows']==vfy['placeholder_rows_without_events']==16
            assert vfy['midi']['pitch_bend']['matched']==1546 and vfy['midi']['note']['matched']==373
            assert vfy['midi']['cc']['matched']==(2 if variant=='marked' else 0)
            if variant=='marked':
                assert d['no_region_stack_rows']==[8] and d['no_region_shared_rows']==[9]
            if variant=='plain' and fmt=='cpr':
                # Make a real copy with two wrong MIDI values. All totals stay identical.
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
                    test=logic_target.compare(src,digest,target,call(target,'summary'),skew)
                    assert [x['row'] for x in test['different_rows']]==[1,7]
                    assert test['different_rows'][0]['differences']['pitch_bend']['different_fields']==['position']
                    assert not test['tempo_match'] and not test['audio_geometry_match'] and test['meter_match']
            a=r['logic_transfer']
            assert a['review_placeholder_rows']==16 and a['counts']['audio']['readback']==1
            assert a['counts']['pitch_bend']['readback']==1546 and a['counts']['note']['readback']==373
            assert a['counts']['cc']==dict(in_regions=2 if variant=='marked' else 0,readback=2 if variant=='marked' else 0)
            assert r['partial']==(variant!='plain') and r['status']==('complete' if variant=='plain' else 'partial')
            if variant=='marked':assert a['partial_reasons']==dict(stack_header_hints=1,shared_channel_rows=2,outside_events=2)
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
