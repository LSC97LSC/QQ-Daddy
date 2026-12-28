"""Isolated, no-install Studio One / Fender .song verification. No DAW control and no uploads."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys

APP=Path(__file__).with_name('QQ Daddy SONG.pyz')
CASES=('Edit','Transfer','Long','Multi','Tempo96','Mute','AudioFade','AudioMove')


def call(q):
    p=subprocess.run([sys.executable,'-I',str(APP),'--project-api','-'],
        input=json.dumps(q).encode(),capture_output=True,timeout=120)
    r=json.loads(p.stdout)
    if p.returncode:
        raise ValueError(r.get('error','Read or write failed'))
    return r


def query(path,kind):
    r=call(dict(op='query',source=str(path),kind=kind,limit=100))
    if r['next_offset'] is not None:raise ValueError('Use a clean test template')
    return r['items']


def new(p,data):
    with p.open('xb') as f:f.write(data)


def triggers(tracks,base,extended=False):
    """A pair of repeated test triggers, or three for length and count changes."""
    data=b'MThd'+struct.pack('>IHHH',6,int(tracks>1),tracks,480)
    for i in range(tracks):
        title=f'QD {i+1}'.encode()
        seq=b'\0\xff\x03'+bytes([len(title)])+title
        if not i:seq+=bytes.fromhex('00ff510307a12000ff580404021808')
        def pair(pre,velocity,length):
            return pre+bytes([144,base+i,velocity])+length+bytes([128,base+i,0])
        seq+=pair(b'\0',96,b'\x78')+pair(b'\x84\x58',72,b'\x81\x70')
        if extended:seq+=pair(b'\x87\x40',66,b'\x78')
        seq+=bytes.fromhex('8740ff2f00')
        data+=b'MTrk'+struct.pack('>I',len(seq))+seq
    return data



def probe(path):
    """One second of non-musical test pulses for the optional audio fixture."""
    import wave
    samples=bytearray(48000*2)
    for frame in range(0,48000,480):
        struct.pack_into('<hh',samples,2*frame,1800,-1800)
    with path.open('xb') as target, wave.open(target,'wb') as w:
        w.setparams((1,2,48000,0,'NONE',''))
        w.writeframes(samples)


def observed_version(p):
    # Allow numeric versions only. Never copy paths, names or arbitrary generator strings.
    meta=query(p,'project')[0]['values']
    m=re.fullmatch(r'(?:Studio One|Studio Pro|Fender Studio Pro)/([0-9]{1,4}(?:\.[0-9]{1,6}){1,3})',
                   meta.get('generator',''))
    return m[1] if m else 'unknown'


def single(rows,field):
    candidates=[r for r in rows if field in r.get('writable',[])]
    if len(candidates)!=1:
        raise ValueError('Expected exactly one editable row for '+field)
    return candidates[0]


def audio_values(path):
    rows=query(path,'audio')
    if len(rows)!=1:
        raise ValueError('Need one simple audio event')
    r=single(rows,'fade_in_seconds')
    v=r['values']
    if v['source_channels']!=1 or abs(v['source_seconds']-1)>1e-6 or abs(query(path,'tempo')[0]['values']['bpm']-120)>1e-6:
        raise ValueError('Use the one-second mono probe and 120 BPM')
    return r


def check_audio(path,name):
    r=audio_values(path)
    v=r['values']
    want={'Audio':(4,2,0,0),'AudioFade':(4,2,.1,.2),'AudioMove':(6,1.5,0,0)}[name]
    for key,expected in zip(('start_beats','length_beats','fade_in_seconds','fade_out_seconds'),want):
        if abs(v[key]-expected)>1e-6:
            raise ValueError('Check audio '+key)
    return r


def controls(path,name):
    if name.startswith('Audio'):
        row=check_audio(path,'Audio')
        fields={'fade_in_seconds':.1,'fade_out_seconds':.2} if name=='AudioFade' else {'start_beats':6,'length_beats':1.5}
    else:
        row=single(query(path,'track'),'muted')
        if row['values']['muted']:raise ValueError('Use an unmuted test track')
        fields={'muted':True}
    return [dict(id=row['id'],parameter=k,expect=row['values'][k],value=v) for k,v in fields.items()]


def timing(path):
    rows=query(path,'tempo')
    if len(rows)!=1:raise ValueError('Expected a single fixed tempo')
    v=rows[0]['values']
    if 'bpm' not in rows[0]['writable']:raise ValueError('Check template clock and time zone')
    return v


def clock_evidence(path):
    v=timing(path)
    return {k:round(v[k],10) for k in ('bpm','tempo_envelope_value','time_zone_end_seconds') if k in v}


def values(p,bpm=120):
    tempo=query(p,'tempo')
    if len(tempo)!=1 or abs(tempo[0]['values']['bpm']-bpm)>.00001:raise ValueError('Unexpected tempo')
    clips={c['id']:c for c in query(p,'clip') if c['values'].get('native_type')=='MusicPart'}
    if len({c.rpartition('/clip')[0] for c in clips})!=len(clips):raise ValueError('Need one part per track')
    groups={k:[] for k in clips}
    for row in query(p,'note'):
        item=row['values']
        key=row['id'].rpartition('/note')[0]
        part=clips[key]['values']
        if str(item['timeFormat'])!='2' or str(part.get('timeFormat'))!='2' or float(part.get('transpose',0))!=0:
            raise ValueError('Unexpected native time or transpose')
        pos=float(part.get('start',0))+item['content_start']-float(part.get('offset',0))
        groups[key].append((pos,item['length'],item['pitch'],round(item['velocity']*127)))
    return list(groups.values())


def check(p,name):
    if name.startswith('Audio'):
        check_audio(p,name)
        return
    if name=='Mute' and not single(query(p,'track'),'muted')['values']['muted']:
        raise ValueError('Track and linked channel must be muted')
    if name=='Tempo96':timing(p)
    content=values(p,96 if name=='Tempo96' else 120)
    n=2 if name in ('Multi','Seed2') else 1
    if len(content)!=n:raise ValueError('Unexpected test track count')
    for i,events in enumerate(content):
        if name in ('Edit','Seed','Seed2','Mute'):
            expected=[(0,.5,61 if name=='Edit' else 60,80),(2,.5,60,80)]
        else:
            expected=[(0,.25,65+i,96),(1.5,.5,65+i,72)]
            if name=='Long':expected.append((4,.25,65,66))
        if len(events)!=len(expected):raise ValueError('Unexpected note count')
        for a,b in zip(events,expected):
            if a[2]!=b[2] or abs(a[3]-b[3])>1 or max(abs(a[j]-b[j]) for j in (0,1))>1e-5:
                raise ValueError('Unexpected timing, pitch or velocity')


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(folder,mode,report):
    if mode=='prepare':
        folder.mkdir(parents=True,exist_ok=False)
        for name,n in [('Seed',1),('Seed2',2)]:
            subprocess.run([sys.executable,'-I',str(APP),'--make-seed',str(folder/(name+'.mid')),
                            '--tracks',str(n)],check=True,capture_output=True)
        probe(folder/'Pulse.wav')
        (folder/'Evidence').mkdir()
        return
    if not folder.is_dir():raise ValueError('Run prepare first')
    for name in CASES:
        sample=folder/(name+'.song')
        seed=folder/('Audio.song' if name.startswith('Audio') else 'Seed2.song' if name=='Multi' else 'Seed.song')
        stage='template'
        if mode=='verify':
            sample=folder/'Evidence'/sample.name
            stage='resave'
        if not (sample if mode=='verify' else seed).is_file():
            report[name]='missing_'+stage
            continue
        try:
            if mode=='run':
                check(seed,seed.stem)
                before=sha(seed)
                if name=='Mute' or name.startswith('Audio'):
                    stage='apply'
                    call(dict(op='apply',source=str(seed),source_sha256=before,destination=str(sample),
                              changes=controls(seed,name)))
                elif name=='Edit':
                    stage='apply'
                    row=query(seed,'note')[0]
                    call(dict(op='apply',source=str(seed),source_sha256=before,destination=str(sample),
                              changes=[dict(id=row['id'],parameter='pitch',expect=60,value=61)]))
                else:
                    stage='transfer'
                    mid=folder/(name+'.mid')
                    stimulus=triggers(2 if name=='Multi' else 1,65,name=='Long')
                    if name=='Tempo96':
                        timing(seed)
                        stimulus=stimulus.replace(bytes.fromhex('ff510307a120'),bytes.fromhex('ff5103098968'),1)
                    new(mid,stimulus)
                    r=call(dict(op='transfer',format='song',source=str(mid),song_template=str(seed),
                                song_template_sha256=before,output_dir=str(folder)))['result']
                    new(sample,Path(r['project']).read_bytes())
                if sha(seed)!=before:raise ValueError('Test template changed')
            stage='readback'
            check(sample,name)
            report.setdefault('generator_versions',{})[name]=observed_version(sample)
            if name=='Tempo96':
                evidence=clock_evidence(sample)
                if seed.is_file():
                    prev=clock_evidence(seed)
                    if 'time_zone_end_seconds' in prev and abs(evidence.get('time_zone_end_seconds',-1)-prev['time_zone_end_seconds']*1.25)>1e-6:
                        raise ValueError('Tempo and time zone end disagree')
                    if 'tempo_envelope_value' in prev and abs(evidence.get('tempo_envelope_value',-1)-(96-10)/390)>1e-8:
                        raise ValueError('Tempo and envelope disagree')
                report['clock96']=evidence
            report[name]='file_match' if mode=='run' else 'resaved_file_match'
            if mode=='verify' and (folder/sample.name).is_file() and sha(sample)==sha(folder/sample.name):
                report[name]='identical_bytes_check_actual_resave'
        except Exception as e:
            report[name]=stage+'_'+type(e).__name__
            print(name,stage,str(e),file=sys.stderr)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['prepare','run','verify'])
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    root=args.folder.absolute()
    result=dict(version=json.loads(subprocess.check_output([sys.executable,'-I',str(APP),'--version']))['version'],
                os=platform.system(),arch=platform.machine(),stage=args.mode,host_observed_by_script=False)
    run(root,args.mode,result)
    if args.mode!='prepare':
        new(root/('SONG-'+args.mode+'.json'),json.dumps(result,indent=2).encode())
    print(json.dumps(result))
