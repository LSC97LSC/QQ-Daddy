"""Compare an exported Standard MIDI file to the synthetic reference beside this script.
Only aggregate statistics leave this process. Python 3.10+, no QQ Daddy or DAW needed.
"""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

REFERENCE = 'A.mid'
REFERENCE_SHA256 = '205871da4390157e9c6f37e7fe781ed9b85c20db569ee33826d091688cbf1a65'

def check(ok):
    if not ok:
        raise ValueError('Incomplete or unsupported test file')

def parse(path,reference=False):
    check(path.is_file() and not path.is_symlink() and path.suffix.lower() in ('.mid','.midi'))
    with path.open('rb') as fd:
        raw=fd.read(16*1024*1024+1)
    check(0<len(raw)<=16*1024*1024)
    if reference:
        check(hashlib.sha256(raw).hexdigest()==REFERENCE_SHA256)
    i=0
    end=len(raw)
    def take(n):
        nonlocal i
        check(n>=0 and i+n<=end)
        a=i
        i+=n
        return raw[a:i]
    def num(n):
        return int.from_bytes(take(n),'big')
    def vlq():
        v=0
        for _ in range(4):
            b=num(1)
            v=(v<<7)|(b&127)
            if b<128:return v
        raise ValueError()
    check(take(4)==b'MThd' and num(4)==6)
    typ,ntracks,ppq=num(2),num(2),num(2)
    check(typ in (0,1) and 1<=ntracks<=512 and (typ or ntracks==1) and 1<=ppq<32768)
    tracks=[]
    events=0
    for _ in range(ntracks):
        check(take(4)==b'MTrk')
        length=num(4)
        end=i+length
        check(end<=len(raw))
        tick=0
        status=None
        stop=False
        track=[]
        while i<end:
            events+=1
            check(events<=200000)
            tick+=vlq()
            check(i<end)
            if raw[i]>=128:
                status=num(1)
            check(status is not None)
            if status==255:
                code=num(1)
                size=vlq()
                take(size)
                status=None
                if code==47:
                    check(i==end and size==0)
                    stop=True
                    break
                continue
            if status in (240,247):
                take(vlq())
                status=None
                continue
            check(128<=status<240)
            op=status>>4
            values=take(1 if op in (12,13) else 2)
            check(max(values)<128)
            if op not in (8,9,11):
                continue
            k,v=values
            # Compare both ends, independent of note-off encoding and release velocity.
            kind='cc' if op==11 else 'on' if op==9 and v else 'off'
            track.append((kind,Fraction(tick,ppq),1+(status&15),k,0 if kind=='off' else v))
        check(stop)
        end=len(raw)
        if track:tracks.append(tuple(sorted(track)))
    check(i==len(raw))
    return ppq,tracks

def compare(path):
    _,ref=parse(Path(__file__).resolve().with_name(REFERENCE),True)
    ppq,cur=parse(path)
    def group(ts,kind):
        return Counter(e for t in ts for e in t if e[0]==kind)
    def cc_count(ts):
        return Counter(e[3] for t in ts for e in t if e[0]=='cc')
    a,b=cc_count(ref),cc_count(cur)
    report=dict(status='read',ppq=ppq,active_midi_tracks=len(cur),scope='test_notes_and_cc_only',
        host_playback_verified=False,cc_by_controller=dict(sorted(b.items())),
        cc_delta={k:b[k]-a[k] for k in sorted(a.keys()|b.keys()) if a[k]!=b[k]},
        track_groups_match_ignoring_order=Counter(ref)==Counter(cur))
    for key in ('on','off','cc'):
        expected,actual=group(ref,key),group(cur,key)
        report[key]=dict(expected=sum(expected.values()),observed=sum(actual.values()),
                         missing=sum((expected-actual).values()),extra=sum((actual-expected).values()))
    report['event_sets_match']=all(not report[k]['missing'] and not report[k]['extra'] for k in ('on','off','cc'))
    return report

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('midi',type=Path,help='Type 0 or 1 re-export of the synthetic test, in PPQ ticks')
    ap.add_argument('--report',type=Path,help='New local .json report')
    args=ap.parse_args()
    try:
        result=compare(args.midi)
    except (OSError,ValueError,OverflowError):
        result=dict(status='unavailable',event_sets_match=None,issue='check_reference_and_complete_ppq_file')
    text=json.dumps(result,indent=2)
    if args.report:
        if args.report.suffix.lower()!='.json':ap.error('Choose a new .json file.')
        try:
            with args.report.open('x',encoding='utf8') as f:f.write(text+'\n')
        except OSError:
            sys.exit('Choose a new, writable report file.')
    print(text)
    return 0 if result['status']=='read' else 2

if __name__=='__main__':
    sys.exit(main())

