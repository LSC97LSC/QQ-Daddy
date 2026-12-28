"""No host or private files. Exercise native musical/linear CPR/NPR clocks and section analysis."""
from pathlib import Path
import hashlib
import math
import shutil
import struct
import sys
import tempfile
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'App'))
from project_api import execute
from mcp_projects import execute as mcp
from product_edition import FULL
from native_document import Seed, pack, assemble
from native_score import Score
from native_xml import event, track, val


def make(folder, music, wav):
    path=folder/('musical.cpr' if music else 'linear.cpr')
    seed=Seed()
    seconds=480
    score=Score.for_tracks(seconds,seed)
    tracks=[]
    for i in range(16):
        if i==0:
            times=[0]
        elif i==1:
            times=[174537.008,180000.,187138.359]
        elif i<=8:
            times=[(20+i*4)*960,(21+i*4)*960,(196+i*9)*960]
        else:
            times=[(55+i*5)*960,(330+i*4)*960]
        musical=music and i!=0
        events=[]
        for j,tick in enumerate(times):
            start=tick if musical else tick/960
            events.append(event(wav,'Tone',start,9 if not i else 3.25,(j+0.25) if i else 0,not(i>0 and i%4==0 and j==1),0,0))
        node=track(f'Voice{i:02d}' if i else 'Backing',0,events)
        val(node,'Length',seconds*960 if musical else seconds)
        item=score.track(node)
        if musical:
            listing=item.parts[1]
            assert listing.kind=='MListNode'
            assert listing.parts[1]==pack('Id',1,1.0)
            listing.parts[1:2]=[pack('I',0),seed.nodes[611],seed.nodes[708]]
        tracks.append(item)
    raw=assemble(path,tracks,score.media,seconds,120,[],seed)
    with path.open('xb') as f:
        f.write(raw)
    return path

def request(op,**opts):
    reply = execute(dict(op=op,**opts))
    assert reply['version']==FULL.version
    return reply
def fail(includes,fn,*args,**kwargs):
    try:fn(*args,**kwargs)
    except Exception as ex:
        assert includes in str(ex),str(ex)
        return
    raise AssertionError('Should reject '+includes)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def query(path,kind='audio'):
    return request('query',source=str(path),kind=kind,limit=100)['items']

def check(base):
    folder = base/'readback'
    folder.mkdir()
    seeds = base/'qa'
    seeds.mkdir()
    wav = Path(__file__).resolve().parent/'tempo-demo/tempo-click.wav'
    for musical in (True,False):
        make(seeds,musical,wav)
    bpms=[119,105,69,103,119,119,103,51,51,37,38,50,75,74,74]
    tempos=[dict(tick=sum(bpms[:i])*240,bpm=x) for i,x in enumerate(bpms)]
    for ix,(name,ext) in enumerate((('musical','.cpr'),('linear','.cpr'),('musical','.npr'))):
        f=folder/(name+ext)
        shutil.copyfile(base/'qa'/(name+'.cpr'),f)
        before=query(f)
        assert len(before)==39
        hash0=sha(f)
        dest=folder/(name+'-out'+ext)
        opts=dict(source=str(f),destination=str(dest),source_sha256=hash0,tempos=tempos)
        fail('Unknown CPR/NPR kind',query,f,'audio_region')
        fail('true or false',request,'set_tempo_map',**opts,preserve_audio_absolute_seconds=1)
        fail('mismatch',request,'set_tempo_map',**dict(opts,source_sha256='0'*64))
        if not ix:
            fail('ordered track range',request,'set_tempo_map',**dict(opts,tempos=[dict(tick=0,bpm=300)]),preserve_audio_absolute_seconds=True)
        assert not dest.exists()
        if ix==1:
            receipt=mcp('project_set_tempo_map',opts)['result']
        else:
            receipt=request('set_tempo_map',**opts,preserve_audio_absolute_seconds=True)['result']
        info=receipt['audio_timing']
        assert info['checked_events']==39 and info['positions_verified'] and info['retimed_start_ticks']==(0 if ix==1 else 38)
        assert not info['moved_count'] and not receipt['warnings'] and hash0==sha(f) and len(query(dest,'tempo'))==15
        assert receipt['output_sha256']==sha(dest)
        fail('Choose a new destination',request,'set_tempo_map',**opts)
        after=query(dest)
        assert all(a['id']==b['id'] and abs(a['seconds']-b['seconds'])<1/48000 and a['timebase']==b['timebase'] and
                   {k:v for k,v in a['values'].items() if k!='start_tick'}=={k:v for k,v in b['values'].items() if k!='start_tick'} for a,b in zip(before,after))
        print(f.name, info["checked_events"], info["max_error_seconds"], flush=True)
        if ix:continue
        originally_shifted=folder/'unprotected.cpr'
        drift=request('set_tempo_map',**dict(opts,destination=str(originally_shifted)))['result']
        assert drift['audio_timing']['moved_count']==38 and drift['warnings']
        shifted=query(originally_shifted)
        assert shifted[2]['position_limits']['minimum']==174537.008
        changes=[dict(id=a['id'],parameter='start_tick',expect=a['tick'],value=b['tick']) for a,b in zip(shifted[1:],after[1:])]
        apply_opt=dict(source=str(originally_shifted),source_sha256=sha(originally_shifted),destination=str(folder/'all.cpr'))
        fail('t3/e1',request,'apply',**apply_opt,changes=changes[1:2])
        assert not (folder/'all.cpr').exists()
        applied=request('apply',**apply_opt,changes=list(reversed(changes)))['result']
        assert len(applied['changes'])==38 and query(folder/'all.cpr')==after
        print('cross-neighbor simultaneous 38 OK, invalid isolated change rejected')
        anchors=[dict(beat=0,seconds=0),dict(beat=40,seconds=20),dict(beat=136,seconds=80)]
        no_tempo=dict(opts);del no_tempo['tempos']
        reply=mcp('project_set_tempo_map',dict(no_tempo,anchors=anchors,destination=str(folder/'anchor.cpr')))
        assert reply['result']['audio_timing']['positions_verified'] and len(query(folder/'anchor.cpr','tempo'))==2
        assert query(folder/'anchor.cpr','meter')==query(f,'meter')
        fail('must increase',request,'analyze_tempo',anchors=anchors[::-1][::-1]+anchors[-1:])
        fail('must be (0, 0)',request,'analyze_tempo',anchors=anchors[1:])
        print('anchor map OK')
    for name in ['song','silence','dense']:
        path=folder/(name+'.wav')
        sr=48000
        with wave.open(str(path),'wb') as w:
            w.setnchannels(2);w.setsampwidth(2);w.setframerate(sr)
            for bpm,n in [(120,32),(96,32),(150,32)]:
                for beat in range(n):
                    volume=0 if name=='silence' else 30000 if beat%4==0 else 2500
                    x=b''.join(struct.pack('<hh',v,-v) for v in [int(volume*math.sin(j*math.pi/18)) for j in range(480)])
                    step=round(sr*60/bpm)
                    if name=='dense':
                        w.writeframes(x+bytes((step//2-480)*4)+struct.pack('<hh',120,-120)*240+bytes((step//2-240)*4))
                    else:w.writeframes(x+bytes((step-480)*4))
        if name=='silence':
            fail('rhythmic',request,'analyze_tempo',source=str(path));continue
        result=request('analyze_tempo',source=str(path))['result']
        print(name,len(result['pulses_seconds']),[(s['bpm'],s['beats_per_bar_candidate']) for s in result['sections'][:10]])
        if name in ('song','dense'):
            assert len(result['pulses_seconds'])==96
            assert [s['bpm'] for s in result['sections']]==[120,96,150]
            assert result['review_required'] and not result['downbeat_confirmed']
    print('PASS')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Verification requires assertions')
    with tempfile.TemporaryDirectory(prefix='qq-tempo-') as work:
        check(Path(work))
