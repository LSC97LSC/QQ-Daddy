"""Cross-platform interface checks. No DAW, private project, plug-in or model download."""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import CancelledError
from unittest.mock import patch

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get('QQ_DADDY_QA_APP',str(ROOT/'App')))
import instrument_stream as stream
import stem_catalog
import stem_io


def reject(fn, error=ValueError, match=None):
    try:
        fn()
    except error as exc:
        if match is not None:
            assert match in str(exc), exc
        return
    raise AssertionError('Invalid request succeeded')


def audio(work):
    # The engine here is a WAV-only stub. All file and codec operations are real.
    src = work/'对照 白噪声.MP3'
    wave = work/'input.WAVE'
    rng = np.random.default_rng(36)
    x = rng.normal(0, .07, (24097, 2)).astype('float32')
    sf.write(str(wave), x, 44100, format='WAV', subtype='FLOAT')
    sf.write(str(src), x, 44100, format='MP3', subtype='MPEG_LAYER_III')
    paths = [src, wave]
    before = [hashlib.sha256(p.read_bytes()).digest() for p in paths]
    old = work/src.stem
    old.mkdir()
    keep = old/'keep'
    keep.write_bytes(b'old')
    seen = set()

    def engine(source, *, model, output_parent, cancel, progress, **kwargs):
        assert source.suffix.lower() in ('.wav','.wave') and output_parent.is_dir()
        y, sr = sf.read(str(source), dtype='float32', always_2d=True)
        assert sr == 44100 and y.shape == x.shape
        seen.add(model)
        folder = Path(tempfile.mkdtemp(dir=output_parent))
        f = folder/'Stem.wav'
        sf.write(str(f), y, sr, format='WAV', subtype='FLOAT')
        progress(1)
        return dict(model=model, frames=len(y), sample_rate=sr, channels=2, stems={'Stem':str(f)},output_dir=str(folder))

    with patch.object(stem_catalog, 'separate', engine):
        count = 0
        for model in stem_catalog.MODELS:
            for p, choice, expected in [(src,'auto','mp3'),(wave,'auto','wav'),(src,'wav','wav'),(wave,'mp3','mp3')]:
                res = stem_io.separate(p,model=model,output_parent=work,output_format=choice)
                dst = Path(res['stems']['Stem'])
                assert dst.parent == Path(res['output_dir']) and dst.suffix == '.'+expected
                assert res['output_format'] == expected and dst.parent != old
                data, rate = sf.read(str(dst),always_2d=True)
                assert rate == 44100 and data.shape == x.shape and np.isfinite(data).all() and np.max(np.abs(data)) > .01
                count += 1
        assert seen == set(stem_catalog.MODELS) and keep.read_bytes() == b'old'
        assert before == [hashlib.sha256(p.read_bytes()).digest() for p in paths]
        invalid = work/'invalid.mp3'
        invalid.write_bytes(wave.read_bytes())
        high = work/'high.wav'
        sf.write(str(high), x, 96000)
        existing = set(work.iterdir())
        reject(lambda:stem_io.separate(src,output_format='aiff'))
        reject(lambda:stem_io.separate(invalid))
        reject(lambda:stem_io.separate(high,output_format='mp3'))
        event = threading.Event()
        reject(lambda:stem_io.separate(src,cancel=event,progress=lambda _:event.set()), CancelledError)
        with patch.object(stem_io,'verify',side_effect=ValueError('test verification failure')):
            reject(lambda:stem_io.separate(wave,output_format='mp3'))
        assert existing == set(work.iterdir())
    print('Formats:',len(seen),'models,',count,'routes. Cancellation, rejection and non-replacement PASS')


def midi():
    rate = 48000
    q = dict(seconds=120,preroll=2,notes=[dict(start=.5,duration=118,pitch=62,velocity=70,channel=7)],
             cc=[dict(time=t,controller=k,value=64,channel=7) for k in (11,1) for t in (80,3,0)])
    frames = rate*120
    notes,cc,pre,bpm,_ = stream.sequence(None,q,frames,rate)
    assert notes == [(120000,62,70,0,6),(120500*48,62,0,0,6)] and len(cc)==6 and bpm==120
    assert pre==96000 and cc[0]==(pre,1,64,6) and cc[-1]==(82*rate,11,64,6)
    for bad in [dict(from_track=True),dict(cc=[dict(q['cc'][0],time=120)]),
                dict(cc=[q['cc'][1],dict(q['cc'][1],value=3)]),dict(track_start=0)]:
        reject(lambda:stream.sequence(None,{**q,**bad},frames,rate))
    import native_events
    import native_inventory
    note = dict(pos=960,dur=6720,pitch=63,velocity=71,channel=4)
    parts = [dict(enabled=True,start_tick=0,notes=[note],
                  cc=[dict(pos=pos,controller=11,channel=4,value=v) for pos,v in [(0,40),(480,60),(4800,85)]]),
             dict(enabled=False,start_tick=0,notes=[note],cc=[])]
    tracks = [dict(type='midi',_native_index=4,events=parts)]
    timing = dict(tempo_rows=[(.5,0,0,None)],meter_rows=[(0,4,4)])
    with patch.object(native_events,'read_native_events',return_value=(tracks,[])), \
         patch.object(native_inventory,'read_project_timing',return_value=timing):
        n,c,p,_,_ = stream.saved_sequence(Path('example.cpr'),'track-4',rate*4,rate*3,rate,rate)
        assert p==rate*3 and len(n)==1 and n[0][:2]==(0,rate*6-1)
        assert [(at,pt['value']) for at,pt in c]==[(0,60),(rate*4,85)]
    print('MIDI: 120s one attack and release, channels, CC sort, chase, boundary and conflicts PASS')


def protocol():
    # Run a short stand-in process. A partial reply or nonzero exit must fail even with valid PCM.
    popen = subprocess.Popen
    frames = 32769
    def trial(returned,receipt=1,exitcode=0):
        prog = ('import sys,struct;sys.stdin.buffer.read();'
                'sys.stdout.buffer.write(struct.pack("<4sII",b"QDS2",13,%d)+bytes(%d));'
                'sys.stderr.write("Render failed: Unmapped CC11 on channel 1\\n");sys.exit(%d)' %
                (receipt,returned*8,exitcode))
        chunks = []
        def spawn(args,**kw):return popen([sys.executable,'-B','-c',prog],**kw)
        with patch.object(subprocess,'Popen',spawn):
            _,delay = stream.run_stream('fake','test',dict(cid='test',name='fake'),bytearray(b'x'),
                                        frames,48000,1,lambda v:chunks.append(len(v)))
        assert delay==13 and chunks==[16384,16384,1]
    trial(frames)
    reject(lambda:trial(frames-1))
    reject(lambda:trial(frames+1))
    reject(lambda:trial(frames,receipt=0))
    reject(lambda:trial(frames,exitcode=7),match='Unmapped CC11')
    print('Stream: bounded reads, exact frames, receipt, unmapped CC and worker failure PASS')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(dir=a.output,prefix='qqd-audio-qa-') as t:
        audio(Path(t))
        midi()
        protocol()
