"""Create a conductor MIDI file from manually identified picture/music sync points."""
import math
import os
from pathlib import Path
import struct
import tempfile

from parameter_midi import packed, read
from parameter_model import number


def create(q):
    dest=Path(q['destination']).absolute()
    if dest.suffix.lower() not in ('.mid','.midi') or dest.exists():
        raise ValueError('Choose a new MIDI file')
    ppq=number(q.get('ppq',960),24,32767,True)
    anchors=q['anchors']
    if not isinstance(anchors,list) or not 2<=len(anchors)<=100000:
        raise ValueError('Specify at least two beat/seconds anchors')
    def to_tick(beat):
        value=number(beat,0,1e9)*ppq
        if abs(round(value)-value)>1e-6:raise ValueError('Beat is not representable at this PPQ')
        return round(value)
    pairs=[(to_tick(a['beat']),number(a['seconds'],0,1e9)) for a in anchors]
    if pairs[0][0]!=0:raise ValueError('The first anchor must have beat 0')
    events=[]
    for (a,s),(b,t) in zip(pairs,pairs[1:]):
        if b<=a or t<=s:raise ValueError('Anchors must increase in both beat and seconds')
        us=round(1e6*(t-s)*ppq/(b-a))
        if not 1<=us<=0xffffff:raise ValueError('Interval exceeds MIDI tempo range')
        events.append((a,b'\xff\x51\x03'+us.to_bytes(3,'big')))
    used=set()
    for meter in q.get('meters',[dict(beat=0,numerator=4,denominator=4)]):
        tick=to_tick(meter['beat'])
        n=number(meter['numerator'],1,255,True)
        d=number(meter['denominator'],1,128,True)
        if d&(d-1) or tick in used or tick>pairs[-1][0]:raise ValueError('Invalid meter position or denominator')
        used.add(tick)
        events.append((tick,bytes([255,88,4,n,d.bit_length()-1,24,8])))
    if 0 not in used:raise ValueError('Supply the initial meter at beat zero')
    prior=0
    track=bytearray()
    for tick,msg in sorted(events,key=lambda p:p[0]):
        track.extend(packed(tick-prior)+msg)
        prior=tick
    track.extend(packed(pairs[-1][0]-prior)+b'\xff\x2f\x00')
    payload=b'MThd'+struct.pack('>IHHH',6,0,1,ppq)+b'MTrk'+struct.pack('>I',len(track))+track
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent,suffix='.mid',delete=False) as f:
        temp=Path(f.name)
    try:
        temp.write_bytes(payload)
        idx=read(temp)
        points=[r for r in idx.rows.values() if r.kind=='tempo']
        if len(points)!=len(pairs)-1:raise ValueError('Tempo point count differs')
        error=0
        for row,(tick,seconds) in zip(points,pairs):
            if row.tick!=tick:raise ValueError('Tempo anchor misplaced')
            error=max(error,abs(row.second+pairs[0][1]-seconds))
        last=points[-1]
        end=last.second+(pairs[-1][0]-last.tick)/ppq*60/last.values['bpm']
        error=max(error,abs(end+pairs[0][1]-pairs[-1][1]))
        if error>q.get('max_error_seconds',.001):raise ValueError(f'MIDI tempo rounding exceeds tolerance: {error}')
        os.link(temp,dest)
        return dict(write_mode='new_conductor_midi',destination=str(dest),output_sha256=idx.sha,
                    place_tick_zero_at_seconds=pairs[0][1],tempo_points=len(points),meter_points=len(used),
                    max_anchor_error_seconds=error)
    finally:temp.unlink(missing_ok=True)
