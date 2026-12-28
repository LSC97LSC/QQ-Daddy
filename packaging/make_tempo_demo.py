"""Regenerate the synthetic, portable mixed-timebase fixture. Run in an empty writable directory."""
import json
import math
from pathlib import Path
import struct
import wave

from native_document import Seed, pack, assemble
from native_score import Score
from native_xml import event, track, val


def build():
    wav=Path('tempo-click.wav')
    dest=Path('TempoDemo.cpr')
    marks=Path('tempo-map.json')
    if any(p.exists() for p in (dest,wav,marks)):
        raise FileExistsError('Use a new directory')
    # Two 4/4 bars at each tempo. Accented beat one is the first sample of each bar.
    with wave.open(str(wav),'wb') as f:
        f.setparams((2,2,48000,0,'NONE',''))
        for i in range(16):
            gap=24000 if i<8 else 30000
            attack=bytearray(gap*4)
            for k in range(1250):
                v=round((7200 if i%4==0 else 3800)*math.sin(math.tau*k/48)*math.exp(-k/255))
                struct.pack_into('<hh',attack,4*k,v,v)
            f.writeframes(attack)
    seed=Seed()
    score=Score.for_tracks(12,seed)
    tracks=[]
    for musical in (False,True):
        events=[event(wav,'Click',tick,0.15,0,True,0,0) for tick in (4800,4980,5160)] if musical else [
            event(wav,'Backing',0,9,0,True,0,0)]
        node=track('Pulses' if musical else 'Reference',0,events)
        val(node,'Length',12*960 if musical else 12)
        row=score.track(node)
        if musical:
            listing=row.parts[1]
            assert listing.kind=='MListNode' and listing.parts[1]==pack('Id',1,1.)
            listing.parts[1:2]=[pack('I',0),seed.nodes[611],seed.nodes[708]]
        tracks.append(row)
    raw=assemble(dest,tracks,score.media,12,120,[],seed)
    dest.write_bytes(raw)
    marks.write_bytes(json.dumps(dict(anchors=[dict(beat=i,seconds=t) for i,t in ((0,0),(8,4),(16,9))]),indent=2).encode())


if __name__=='__main__':
    build()
