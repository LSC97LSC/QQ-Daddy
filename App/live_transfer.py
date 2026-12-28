"""Ableton arrangement time and media, independent of the Live audio engine."""
import math, os, bisect, tempfile
from pathlib import Path, PureWindowsPath
import xml.etree.ElementTree as ET
from live_set import load, value, num, flag, need, number, changed

def points(idx,track,key,default):
    pts=idx.envelopes.get((track,key),[])
    data={0.:default}
    for e in pts:
        t,v=float(e.get('Time')),float(e.get('Value'))
        need(math.isfinite(t) and math.isfinite(v),'Invalid Live automation')
        data[max(0.,t)]=v
    return sorted(data.items())

class Clock:
    def __init__(self,idx):
        track=next((k for k,t in idx.tracks.items() if t is idx.main),'')
        bpm=num(idx.main,'DeviceChain/Mixer/Tempo/Manual',120.)
        self.tempo=points(idx,track,'bpm',bpm)
        self.meter=points(idx,track,'meter',num(idx.main,'DeviceChain/Mixer/TimeSignature/Manual',201))
        self.starts,self.bpms=map(list,zip(*self.tempo))
        need(all(1<=b<=999 for b in self.bpms),'Invalid Live tempo')
        self.rates=[]
        self.times=[0.]
        for i,(x,b) in enumerate(self.tempo):
            if i+1==len(self.tempo):self.rates.append(0.);break
            delta=self.starts[i+1]-x
            slope=(self.bpms[i+1]-b)/delta
            self.rates.append(slope)
            self.times.append(self.times[-1]+self.integral(i,delta))
    def integral(self,i,d):
        slope=self.rates[i]
        return 60*math.log1p(slope*d/self.bpms[i])/slope if slope else d*60/self.bpms[i]
    def sec(self,x):
        i=max(0,bisect.bisect_right(self.starts,x)-1)
        return self.times[i]+self.integral(i,x-self.starts[i])
    def beats(self,seconds):
        import numpy as np
        if len(self.tempo)==1:return seconds*(self.bpms[0]/60)
        ix=np.maximum(0,np.searchsorted(self.times,seconds,'right')-1)
        slope=np.asarray(self.rates)[ix]
        elapsed=(seconds-np.asarray(self.times)[ix])/60
        d=np.expm1(slope*elapsed)/np.where(slope==0.,1.,slope)
        return np.asarray(self.starts)[ix]+np.asarray(self.bpms)[ix]*np.where(slope==0.,elapsed,d)

def local(path):
    p=Path(path)
    need(p.is_absolute() and not str(p).replace('\\','/').startswith('//') and p.suffix.lower() in
         ('.wav','.wave','.flac','.aif','.aiff','.mp3') and not p.is_symlink() and p.is_file(),'Missing or unsupported local media')
    p=p.resolve(strict=True)
    need(not p.as_posix().startswith('//'),'Use local audio')
    return p

def info(p,c):
    import soundfile as sf
    file=sf.info(str(p))
    need(file.channels in (1,2) and file.frames>0 and 8000<=file.samplerate<=384000,'Unsupported audio format')
    rate=num(c,'SampleRef/DefaultSampleRate')
    size=num(c,'SampleRef/DefaultDuration')
    need(not rate or rate==file.samplerate,'Media sample rate differs from Live')
    need(not size or abs(size-file.frames)<=(2304 if p.suffix.lower()=='.mp3' else 1),'Media length differs from Live')
    return file

def resolve(p,c):
    rel=value(c,'SampleRef/FileRef/RelativePath').replace('\\','/')
    absolute=value(c,'SampleRef/FileRef/Path')
    candidates=[]
    if rel and not PureWindowsPath(rel).anchor and '..' not in Path(rel).parts:
        f=p.parent/rel
        if f.resolve().is_relative_to(p.parent.resolve()):candidates.append(f)
    if absolute:candidates.append(Path(absolute))
    for f in candidates:
        try:return local(f)
        except (OSError,ValueError):pass
    raise ValueError('Missing local media')

def relink(idx,edits,c,path,dest,reset=False):
    p=local(path)
    need(str(p)==path,'Use the exact absolute media path')
    if not reset:info(p,c)
    ref=c.find('SampleRef/FileRef')
    rel=p.relative_to(dest.parent).as_posix() if p.is_relative_to(dest.parent) else ''
    idx.setval(edits,ref,'Path',str(p))
    idx.setval(edits,ref,'RelativePath',rel)
    idx.setval(edits,ref,'RelativePathType',3 if rel else 0,True)
    idx.setval(edits,ref,'OriginalFileSize',p.stat().st_size,True)
    idx.setval(edits,ref,'OriginalCrc',0,True)

def warp(c):
    m=[(float(n.get('BeatTime')),float(n.get('SecTime'))) for n in c.findall('WarpMarkers/WarpMarker')]
    need(len(m)>=2 and all(math.isfinite(x) and math.isfinite(y) for x,y in m) and
         all(b>a and d>e for (a,e),(b,d) in zip(m,m[1:])),'Missing or non-monotonic Warp markers')
    return m

def interval(c,clock):
    start=num(c,'CurrentStart',c.get('Time',0))
    end=num(c,'CurrentEnd',start+4.)
    need(0<=start<end and clock.sec(end)<=86400,'Invalid clip range')
    return start,end,clock.sec(start),clock.sec(end)

def check_range(idx,edits,node):
    a,b,_=idx.span[node]
    c=ET.fromstring(changed(idx.raw(node),[(u-a,v-a,d) for u,v,d in edits if a<=u<=v<=b]))
    start,end,t,e=interval(c,Clock(idx))
    if flag(c,'Loop/LoopOn'):return
    off=num(c,'Loop/LoopStart')+num(c,'Loop/StartRelative')
    rate=num(c,'SampleRef/DefaultSampleRate')
    size=num(c,'SampleRef/DefaultDuration')
    if flag(c,'IsWarped'):
        m=warp(c)
        for x in (off,off+end-start):
            i=max(0,min(len(m)-2,bisect.bisect_right(m,(x,math.inf))-1))
            (x0,y0),(x1,y1)=m[i:i+2]
            pos=y0+(x-x0)*(y1-y0)/(x1-x0)
            need(pos>=-.0001 and (not size or not rate or pos<=size/rate+.0001),'Beyond warped source')
    else:need(off>=0 and (not size or not rate or off+e-t<=size/rate+.0001),'Beyond source')

def midi(s,key,name,c,clock):
    start,end,t,e=interval(c,clock)
    left=num(c,'Loop/LoopStart')
    off=left+num(c,'Loop/StartRelative')
    loop=flag(c,'Loop/LoopOn')
    period=num(c,'Loop/LoopEnd')-left
    need(not loop or period>0,'Invalid MIDI loop')
    for lane in c.findall('Notes/KeyTracks/KeyTrack'):
        pitch=int(value(lane,'MidiKey',-1))
        for n in lane.findall('Notes/MidiNoteEvent'):
            if n.get('IsEnabled') in ('false','0'):continue
            a=float(n.get('Time'))-off
            dur=float(n.get('Duration'))
            if loop:
                if a+off>=left+period:continue
                if a+off>=left:
                    dur=min(dur,left+period-a-off)
                    a+=max(0,math.floor(-a/period))*period
            count=1 if not loop or a+off<left else max(0,math.ceil((end-start-a)/period))
            need(count<=250000 and dur>0 and 0<=pitch<=127,'Invalid Live note or excessive loop')
            for k in range(count):
                x=start+a+k*period
                u,v=max(start,x),min(end,x+dur)
                if v>u:s.note(key,name,clock.sec(u),clock.sec(v)-clock.sec(u),pitch,float(n.get('Velocity',96)))

def fades(c,clock):
    a,b,t,e=interval(c,clock)
    fi=num(c,'Fades/FadeInLength')
    fo=num(c,'Fades/FadeOutLength')
    need(fi>=0 and fo>=0,'Invalid fade')
    if flag(c,'IsWarped'):
        fi=clock.sec(min(b,a+fi))-t
        fo=e-clock.sec(max(a,b-fo))
    return min(e-t,fi),min(e-t,fo)

def blocks(c,clock,p,rate,begin,frames,apply):
    import numpy as np, soundfile as sf
    x,y,t,end=interval(c,clock)
    warped=flag(c,'IsWarped')
    loop=flag(c,'Loop/LoopOn')
    pos=num(c,'Loop/LoopStart')
    shift=num(c,'Loop/StartRelative')
    period=num(c,'Loop/LoopEnd')-pos
    pitch=2**((num(c,'PitchCoarse')+num(c,'PitchFine')/100)/12)
    need(1/32<=pitch<=32 and (not loop or period>0),'Unsupported pitch or loop')
    gain=num(c,'SampleVolume',1)
    fi,fo=fades(c,clock)
    if warped:
        markers=warp(c)
        a,b=map(np.asarray,zip(*markers))
        slopes=np.diff(b)/np.diff(a)
    with sf.SoundFile(str(p)) as src:
        for base in range(0,frames,32768):
            timeline=begin+np.arange(base,min(frames,base+32768))/rate
            delta=clock.beats(timeline)-x if warped else (timeline-t)*pitch
            u=pos+shift+delta
            if loop:u=np.where(u>=pos+period,pos+(u-pos)%period,u)
            if warped:
                i=np.clip(np.searchsorted(a,u,'right')-1,0,len(a)-2)
                u=b[i]+(u-a[i])*slopes[i]
            u=u*src.samplerate
            need(u.min()>=-1.01 and u.max()<src.frames+1,'Live clip exceeds source')
            u=np.clip(u,0,src.frames-1)
            lo=int(u.min());hi=int(u.max())+2
            need(hi-lo<=8000000,'Split this long loop before rendering')
            src.seek(lo)
            data=src.read(hi-lo,dtype='float64',always_2d=True)
            need(len(data)>=hi-lo-1 and np.isfinite(data).all(),'Invalid PCM')
            j=u.astype(int)
            w=(u-j)[:,None]
            audio=data[j-lo]*(1-w)+data[np.minimum(j-lo+1,len(data)-1)]*w
            if apply:
                audio*=gain
                if fi:audio*=np.clip((timeline-t)/fi,0,1)[:,None]
                if fo:audio*=np.clip((end-timeline)/fo,0,1)[:,None]
            yield audio

def preview(idx,p,sha,q):
    import numpy as np, soundfile as sf
    from convert_project import sha as digest
    track=q['track']
    need(track in idx.tracks and idx.tracks[track].tag=='AudioTrack','Select one AudioTrack')
    start=number(q['start'],0,86400);duration=number(q['seconds'],.01,30)
    rate=number(q.get('sample_rate',48000),8000,96000,True)
    dest=Path(q['destination']).absolute()
    need(dest.suffix.lower()=='.wav' and not dest.exists() and not dest.is_symlink(),'Choose a new WAV')
    audio=np.zeros((round(rate*duration),2))
    clock=Clock(idx)
    clips=0
    warped=pitch=False
    for key,row in idx.clips.items():
        if row.track!=track or row.values.get('disabled'):continue
        c=idx.byrow[key]
        a,b,t,e=interval(c,clock)
        off=max(0,round((t-start)*rate))
        n=min(len(audio),round((e-start)*rate))-off
        if n<=0:continue
        clips+=1
        need(clips<=256,'Preview too dense')
        path=resolve(p,c)
        info(path,c)
        warped|=flag(c,'IsWarped')
        pitch|=warped and bool(num(c,'PitchCoarse') or num(c,'PitchFine'))
        for block in blocks(c,clock,path,rate,max(t,start+off/rate),n,True):
            audio[off:off+len(block)]+=block
            off+=len(block)
    need(clips,'No active Arrangement audio in range')
    peak=float(np.max(abs(audio)))
    need(math.isfinite(peak) and peak<1e5,'Invalid preview peak')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent,suffix='.wav',delete=False)as f:tmp=Path(f.name)
    try:
        sf.write(str(tmp),audio,rate,subtype='FLOAT')
        data,hz=sf.read(str(tmp),dtype='float32')
        need(rate==hz and np.array_equal(audio.astype('float32'),data) and digest(p)==sha,'Live preview changed')
        os.link(tmp,dest)
    finally:tmp.unlink(missing_ok=True)
    return dict(destination=str(dest),sample_rate=rate,frames=len(audio),peak=peak,clips=clips,readback_verified=True,
                chain='clip_gain_linear_fades_before_mixer',live_host=False,warp_resampled=warped,warped_pitch_omitted=pitch,
                excluded=['devices','track_mixer','sends','clip_envelopes','Live stretch algorithm'])

def read_session(s):
    import soundfile as sf
    from rpp_transfer import mixer
    idx,sha=load(s.path)
    clock=Clock(idx)
    s.bpm=clock.bpms[0]
    target=getattr(s,'target',None)
    s.rich=target in ('cpr','npr','rpp','dawproject','song') or getattr(s,'inspect_only',False)
    s.with_cc=s.rich
    report=s.live_report=dict(scope='arrangement',excluded=dict(idx.excluded),tempo_points=len(clock.tempo),
          meter_points=len(clock.meter),initial_meter=[int(clock.meter[0][1])%99+1,2**(int(clock.meter[0][1])//99)],
          skipped=[],resampled=0,disabled=0,pitch_omitted=0,loops=0)
    s.warn('Live 仅迁徙编排。跳过 Session、Groove、设备、发送与路由。Warp 按锚点变速重采样，淡化按时长近似，不含 Live 保调算法。')
    if len(clock.tempo)>1:s.warn('Live 速度点间按线性 BPM 计算秒数，曲线张力未还原。')
    tracks={r.track:r.values for r in idx.rows.values() if r.kind=='track'}
    total=0
    for key,r in idx.clips.items():
        c=idx.byrow[key]
        if flag(c,'Disabled'):
            report['disabled']+=1
            continue
        name=tracks[r.track]['name'] or r.track
        if flag(c,'Loop/LoopOn'):report['loops']+=1
        if c.tag=='MidiClip':
            midi(s,r.track,name,c,clock)
            continue
        try:
            p=resolve(s.path,c)
            f=info(p,c)
            x,y,t,e=interval(c,clock)
            gain=number(num(c,'SampleVolume',1),0,16)
            fi,fo=fades(c,clock)
            warped=flag(c,'IsWarped')
            pitch=bool(num(c,'PitchCoarse') or num(c,'PitchFine'))
            if warped:warp(c)
            offset=num(c,'Loop/LoopStart')+num(c,'Loop/StartRelative')
            bake=(not s.rich and (gain!=1 or fo or fi))
            convert=warped or pitch or (target=='logicx' and f.subtype not in ('PCM_16','PCM_24')) or flag(c,'Loop/LoopOn') or bake or f.format not in ('WAV','WAVEX')
            if convert:
                frames=round((e-t)*f.samplerate)
                total+=frames*f.channels
                need(0<frames and total<=600000000,'Split large Live transfers')
                tmp=s.work/('ALS-%08d.wav'%idx.span[c][2])
                if not getattr(s,'inspect_only',False):
                    with sf.SoundFile(str(tmp),'x',f.samplerate,f.channels,subtype=('PCM_24' if target=='logicx' else 'FLOAT'),format='WAV') as dst:
                        for block in blocks(c,clock,p,f.samplerate,t,frames,bake):
                            if target=='logicx' and abs(block).max()>1:s.warn('部分片段超过 0 dBFS，Logic 的 24 位音频可能削波。')
                            dst.write(block)
                    p=tmp
                offset=0.
                report['resampled']+=int(warped or pitch)
            event=s.audio(r.track,name,p,t,offset,e-t,value(c,'Name') or r.track)
            need(event,'No valid audio range')
            if s.rich:event.update(item_gain=gain,fade_in=fi,fade_out=fo)
            if warped and pitch:report['pitch_omitted']+=1
        except (OSError,ValueError,RuntimeError) as exc:
            report['skipped'].append(dict(track=r.track,clip=key,reason=str(exc)[:160]))
    if report['pitch_omitted']:s.warn('已变速音频的独立移调未写入，请在 Live 渲染后替换。')
    if report['skipped']:s.warn(f"跳过 {len(report['skipped'])} 个缺失或不支持的 Live 音频片段。请用 Live 收集全部并保存。")
    if not s.rows and report['skipped'] and not getattr(s,'inspect_only',False):
        raise ValueError('Live 编排缺少可用素材。请先收集全部并保存，或运行检查源工程。'+report['skipped'][0]['reason'])
    if s.rich:
        for (key,kind),track in s.rows.items():
            v=tracks[key]
            vol,pan=v.get('volume',1.),v.get('pan',0.)
            mixer(track,vol,pan,not v.get('enabled',True))
            if target in ('cpr','npr') and (vol>1 or 0<vol<.1):
                s.warn('部分推子超出 CPR 校准范围，已改为单位增益。')
                mixer(track,1.,pan,not v.get('enabled',True))
            if 'enabled' in v.get('automated',[]):s.warn('轨道开关自动化仅取静态值。')
            for lane in ('volume','pan'):
                if lane in v.get('automated',[]):
                    for beat,level in points(idx,key,lane,v.get(lane,0.)):
                        track.setdefault('automation',[]).append(dict(lane=lane,seconds=clock.sec(beat),value=level,shape=0))
