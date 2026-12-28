"""Measure onset alignment and read back the five stems in isolated CPR and NPR projects."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf
from scipy.signal import correlate

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE/'App'))
from native_events import Arrangement
from native_folder_shape import audio_mute_state
from drum_stems import STEMS


def digest(path):
    with path.open('rb') as s:
        h = hashlib.sha256()
        for part in iter(lambda: s.read(1024*1024), b''):
            h.update(part)
        return h.hexdigest()


def measure(wav, directory):
    files = [directory/(name+'.wav') for name in STEMS]
    with sf.SoundFile(wav) as original:
        frames, rate, channels = original.frames, original.samplerate, original.channels
        assert frames and channels == 2
        for f in files:
            info = sf.info(str(f))
            assert (info.frames,info.samplerate,info.channels,info.subtype) == (frames,rate,channels,'FLOAT')
        # Pick a strong transient in each part from the original alone. Correlate the
        # recombined waveform against the original and allow either sign of displacement.
        blocks = (0, frames//2, frames)
        width = min(rate*8, frames//4)
        windows = []
        for anchor in blocks:
            start = min(max(0,anchor-width//2),frames-width)
            original.seek(start)
            x = original.read(width, dtype='float32', always_2d=True).mean(axis=1)
            y = sum(sf.read(f, start=start, frames=width, dtype='float32', always_2d=True)[0].mean(axis=1) for f in files)
            hop = rate//100
            residual = np.diff(x, prepend=x[:1])
            n = len(residual)//hop
            energy = np.mean(residual[:n*hop].reshape(n, hop)**2, axis=1)
            peak = int(np.argmax(energy))*hop
            L = min(rate, width//3)
            p = min(max(0,peak-L//2), width-L)
            # Use only overlapping interior samples for every candidate lag.
            radius = min(2400,L//5)
            a = x[p:p+L].astype('float64')
            b = y[p:p+L].astype('float64')
            mid = a[radius:L-radius]
            cov = correlate(b, mid, mode='valid', method='fft')
            lag = int(np.argmax(cov))-radius
            A = mid
            B = b[radius+lag:L-radius+lag]
            correlation = float(np.dot(A,B)/(np.linalg.norm(A)*np.linalg.norm(B)))
            assert correlation > .35 and abs(lag) <= 2, (start/rate,lag,correlation)
            windows.append(dict(near_seconds=round((start+p+L/2)/rate,3),
                                lag_samples=lag,correlation=round(correlation,6)))
        assert max(w['lag_samples'] for w in windows)-min(w['lag_samples'] for w in windows) <= 2
    return dict(frames=frames, rate=rate, channels=channels, windows=windows)


def check_projects(wav, stems_dir, output, cli):
    tool = [str(cli)] if cli else [sys.executable, str(BASE/'App'/'qq_ai_daddy.py')]
    def call(**req):
        p=subprocess.run([*tool,'--project-api','-'],input=json.dumps(req,ensure_ascii=False).encode(),
                         capture_output=True)
        returned=json.loads(p.stdout.decode('utf8'))
        assert not p.returncode, returned
        return returned
    for ext in ('cpr','npr'):
        original=output/('鼓编排.'+ext)
        dest=output/('鼓五分轨.'+ext)
        call(op='create_project',destination=str(original),bpm=103,meter=[4,4],tracks=[
            dict(type='folder',name='Suno 分轨',children=[
                dict(type='audio',name='鼓原轨',events=[dict(path=str(wav),start=3.25,offset=.125,
                                                          duration=120.25,fade_in=.05,fade_out=.1)]),
                dict(type='audio',name='其余分轨')])])
        before = digest(original)
        tree=call(op='track_tree',source=str(original))
        item=tree['tracks'][0]['children'][0]
        out=call(op='drums.attach',source=str(original),source_sha256=before,destination=str(dest),
                 track_id=item['id'],stems_dir=str(stems_dir))['result']
        assert out['verified'] and out['event_starts_seconds']==[3.25] and digest(original)==before
        with Arrangement(dest) as a:
            children = []
            for row in a.track_rows():
                cls,name,b,z,at,ne,parents = row
                if cls != 'MAudioTrackEvent' or not parents or parents[0] != 'Suno 分轨':
                    continue
                if name=='其余分轨':
                    continue
                mute = audio_mute_state(a,row)
                _,begin,end,_,period=next(a.events(at,ne))
                clip=a.read_audio(begin,end,period,0,[],name)
                assert clip['enabled'] is True and math.isclose(clip['start'],3.25)
                assert abs(clip['duration']-120.25)<1e-7 and abs(clip['offset']-.125)<1e-7
                assert abs(clip['fade_in']['length']-.05)<1e-7 and abs(clip['fade_out']['length']-.1)<1e-7
                if len(parents)==1:
                    assert name=='鼓原轨' and Path(clip['path']).samefile(wav) and mute is True
                else:
                    assert parents==('Suno 分轨','鼓原轨') and mute is False
                    assert Path(clip['path']).samefile(stems_dir/(name+'.wav'))
                    children.append(name)
            assert tuple(children)==STEMS
    return {ext:str(output/('鼓五分轨.'+ext)) for ext in ('cpr','npr')}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('wav',type=Path)
    parser.add_argument('stems',nargs='+',type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--cli',type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    output=Path(tempfile.mkdtemp(prefix='drum-check-',dir=args.output))
    results={str(d):measure(args.wav,d) for d in args.stems}
    results['projects']=check_projects(args.wav,args.stems[0],output,args.cli)
    results['original_sha256']=digest(args.wav)
    (output/'drum-check.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(results,ensure_ascii=False))
