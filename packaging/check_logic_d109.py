"""Run from a development tree using disposable files only. No DAW or user data."""
from pathlib import Path
import argparse,os,sys,tempfile
parser=argparse.ArgumentParser()
parser.add_argument('--output',required=True,type=Path)
parser.add_argument('--lite',action='store_true')
args=parser.parse_args()
app=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(app),str(app/'prism')]
import product_edition
product_edition.current=product_edition.LITE if args.lite else product_edition.FULL
from logic_recheck import fixture
import logic_project as lp,migration
from logic_reader import pcm_header
from project_api import execute
w=Path(tempfile.mkdtemp(dir=args.output))
print(w,flush=True)
def fail(fn,*args,**kw):
    try:fn(*args,**kw)
    except (ValueError,RuntimeError) as e:return str(e)
    raise AssertionError('Unsafe success')
for v in ['field','badff','unknown','alias','missing','multiple']:
    p=fixture(w,v)
    if v=='multiple':(p/'Alternatives/001').mkdir()
    before=lp.digest(lp.main_data(p))
    def call(op='summary',**extra):return execute(dict(op=op,source=str(p),**extra))
    s=call()
    st=s['logic_arrangement']
    print(v,s['version'],s['counts'],s['transfer_ready'],st.get('blocked',{}),flush=True)
    pre=migration.inspect(p)
    diag=s['logic_diagnostics']
    assert diag==pre['logic_diagnostics']
    assert pre['logic_arrangement']==st and all(s[k]==pre[k] for k in ('parse_status','gap_count','transfer_ready','source_sha256'))
    assert bool(s['transfer_ready'])==(v=='field')
    if v=='field':
        assert diag['no_region_count']==268 and diag['cc']['muted']==252 and diag['cc']['active']==15370
        assert st['high_tracks']==34 and st['high_track_placements']==154 and st['subtick_fields']==61 and st['half_tick_note']==111
        assert st['pure_cc_regions']==90 and st['zero_velocity']==58 and st['notes_with_cc_regions']==93
        assert st['ff_positions']==[161,175,308,389,433] and st['trimmed_regions']==17
        au=call('query',kind='au')
        assert au['inventory']['state_fields_differ']==1
        print('AU',au['inventory'])
        for path in (p/'Media/Audio Files').iterdir():
            header=pcm_header(path)
            assert header and (header.frames,header.channels,header.samplerate)==(601,1,48000)
            bad=w/'too-short'
            bad.write_bytes(path.read_bytes()[:-1])
            assert pcm_header(bad) is None
        assert au['inventory']['multiple_blocks']==1 and au['inventory']['identified']>=2
        assert 'PRIVATE_SAMPLE' not in str(au)
        for row in [255,256,257,305]:
            tr=call('query',kind='track',offset=row-1,limit=1)['items'][0]
            assert tr['values']['arrange_row']==row and not tr['writable']
            assert call('query',kind='region',track=tr['id'])['total']>0
        for fmt in ['cpr','npr']:
            r=call('transfer',output_dir=str(w/'out'),format=fmt)
            if 'verified_counts' not in r: print(list(r.keys()));r=r['result']
            assert r['logic_diagnostics']==diag and r['partial']
            assert r['logic_transfer']['partial_reasons']==dict(skipped_ff=5,subtick_fields=61,zero_velocity=58,placeholder_rows=diag['no_region_count'])
            print(fmt,r.get('verified_counts'),flush=True)
            assert r['verified_counts']==dict(note=8006,cc=15622,program=2,audio=100)
            assert r['tracks']==305 and not r['host_open_verified'] and r['pcm_verified']==23
        fail(call,'apply',destination=str(w/'edit.logicx'),changes=[],source_sha256=before)
    else:
        if v in ['badff','unknown','alias']:
            assert diag['no_region_count'] is None and not diag['no_region_rows'] and not diag['scan_complete']
            assert diag['cc']['finding']=='partial_scan' and pre['empty_tracks'] is None
            assert st['blocked']['ordinal']==dict(badff=175,unknown=133,alias=55)[v]
        if v=='unknown':assert (st['midi_parts'],st['audio_events'],st['visible_note'],st['visible_cc'],st['high_track_placements'])==(131,1,1480,983,44)
        if v=='missing':assert st['unresolved_audio']==100
        directory=w/('blocked-'+v)
        for f in ('npr','mid'):
            msg=fail(call,'transfer',output_dir=str(directory),format=f)
            print(f,msg[:97],flush=True)
        assert not list(directory.rglob('*'))
    assert before==lp.digest(lp.main_data(p))
print('LOGIC_D109_PASS',product_edition.current.name)
