"""Read-only WAV timing proposals and explicitly reviewed beat anchors.

The same code runs in both CLIs and the Agent kit, without a running DAW.
Beats are quarter notes and all times are absolute project seconds.
"""
from bisect import bisect_left, bisect_right
import math
from pathlib import Path
from statistics import median
import wave


def check(valid, detail):
    if not valid:
        raise ValueError(detail)


def real(x):
    return type(x) in (int, float) and math.isfinite(x)


def anchor_tempos(points):
    check(type(points) is list and 2 <= len(points) <= 100000,
          'Provide at least two reviewed {beat, seconds} anchors, starting with 0,0.')
    for i,p in enumerate(points):
        check(type(p) is dict and set(p) == {'beat','seconds'} and
              all(real(x) and x >= 0 for x in p.values()), f'Invalid anchor {i}. Use beat and seconds.')
    check(points[0]['beat'] == points[0]['seconds'] == 0,
          'The first anchor must be (0, 0). Keep the lead-in. Identify a later beat instead of shifting audio.')
    result = []
    for i, (a,b) in enumerate(zip(points,points[1:])):
        beats = b['beat'] - a['beat']
        span = b['seconds'] - a['seconds']
        check(beats > 0 and span > 0, f'Anchor {i+1} must increase in beats and seconds.')
        bpm = 60 * beats / span
        check(1 <= bpm <= 1000 and b['beat']*480 <= 1e12, f'Check BPM or beat units at anchor {i+1}.')
        result.append(dict(tick=a['beat']*480, bpm=bpm))
    return result


def _features(path):
    """One feature every ~5 ms. Treat channels independently to avoid anti-phase cancellation."""
    try:
        f = wave.open(str(path),'rb')
    except (wave.Error, EOFError):
        try:
            import soundfile
        except ImportError:
            raise ValueError('Use a standard integer PCM WAV, or use QQ Daddy CLI for float WAV.')
        f = soundfile.SoundFile(str(path))
    with f:
        pcm = isinstance(f, wave.Wave_read)
        if pcm:
            sr, width, channels, frames = f.getframerate(), f.getsampwidth(), f.getnchannels(), f.getnframes()
            check(width in (2,3,4) and f.getcomptype()=='NONE', 'Use a PCM 16/24/32 WAV.')
        else:
            sr, width, channels, frames = f.samplerate, 2, f.channels, len(f)
        duration = frames/sr
        check(channels in (1,2) and 8000<=sr<=384000 and 2<=duration<=3600,
              'Use a 2 s to 60 min mono or stereo WAV, 8 to 384 kHz.')
        hop = round(sr*.005)
        step = max(1,sr//12000)
        last = [0]*channels
        vals = []
        for i in range(0,frames,hop):
            count = min(hop,frames-i)
            raw = f.readframes(count) if pcm else bytes(f.buffer_read(count, dtype='int16'))
            check(len(raw) == count*width*channels, 'Truncated WAV')
            energy = attack = 0.
            for ch in range(channels):
                off = ch*width + width-2
                prev = last[ch]
                for j in range(off,len(raw),width*channels*step):
                    value = raw[j] | (raw[j+1]<<8)
                    if value>=32768:
                        value-=65536
                    energy += abs(value)
                    attack += abs(value-prev)
                    prev = value
                last[ch] = prev
            norm = max(1, math.ceil(count/step)*channels)
            vals.append((math.log1p(energy/norm),math.log1p(attack/norm)))
    return duration, hop/sr, vals


def _peaks(values, hop):
    # Find rises above the local energy floor, not the loudest part of each fixed time bin.
    novelty=[]
    s=h=0.
    for a,b in values:
        novelty.append(max(0,a-s)+.75*max(0,b-h))
        s,h=.64*s+.36*a,.64*h+.36*b
    edge=round(.045/hop)
    window=round(.35/hop)
    c=[0.]
    for v in novelty:c.append(c[-1]+v)
    candidates=[]
    for i,v in enumerate(novelty):
        if v<.09 or (i and novelty[i-1]>=v) or (i+1<len(novelty) and novelty[i+1]>v):
            continue
        l,r=max(0,i-window),min(len(novelty),i+window+1)
        floor=(c[r]-c[l])/(r-l)
        if v<1.7*floor or v<max(novelty[max(0,i-edge):i+edge+1]):
            continue
        j=i
        while j and j>i-4 and novelty[j-1]>.16*v:j-=1
        w=v/(.35+floor)**.5
        if candidates and j*hop-candidates[-1][0]<.085:
            if candidates[-1][1]>=w:continue
            candidates.pop()
        candidates.append((j*hop,w))
    check(len(candidates)>=4,'Too few rhythmic attacks. Supply reviewed anchors or use a clearer backing track.')
    return candidates


def _period(times, weights, hint):
    # Evaluate several neighboring beat distances. The prior only breaks octave ambiguities.
    lo,hi=(max(30,.7*hint),min(300,1.4*hint)) if hint else (45,200)
    lags={}
    for i,x in enumerate(times):
        for j in range(i+1,len(times)):
            gap=times[j]-x
            if gap>60/lo+.006:break
            if gap<60/hi-.006:continue
            bin_id=round(gap/.01)
            lags[bin_id]=lags.get(bin_id,0)+min(weights[i],weights[j])
    if not lags:return None
    scores=[]
    for bin_id in sorted(lags,key=lags.get,reverse=True)[:10]:
        d=bin_id*.01
        agree=total=0.
        for i,t in enumerate(times):
            for n,factor in ((1,1.),(2,.5),(3,.25)):
                end=t+n*d
                if end>times[-1]+.045:continue
                total+=factor*weights[i]
                j=bisect_left(times,end)
                err,k=min((abs(times[k]-end),k) for k in (j-1,j) if 0<=k<len(times))
                agree+=max(0,1-err/(.040*n))*factor*min(weights[i],weights[k])
        reliability=agree/(total+1e-10)
        preference=math.exp(-(.8 if hint else .23)*abs(math.log2(60/d/(hint or 108))))
        scores.append((reliability*preference,d,reliability))
    _,period,quality=max(scores)
    return period,quality


def _pulse(onsets,hint):
    t=[x for x,_ in onsets]
    weights=[w for _,w in onsets]
    n=len(t)
    gaps=[b-a for a,b in zip(t,t[1:])]
    # For a clear click or isolated quarter pulses retain even abrupt song boundaries.
    lo,hi=(.7*hint,1.4*hint) if hint else (45,200)
    if all(60/hi-.005<=d<=60/lo+.005 for d in gaps) and sum(
            abs(b-a)<=.06*max(a,b) for a,b in zip(gaps,gaps[1:]))>=.65*(n-2):
        return onsets, 'isolated_pulses'
    # Check repeated subdivisions before dynamic programming. A weaker eighth
    # note between each pair of quarter notes is not a sudden doubling of BPM.
    for group in (2,3,4):
        if len(onsets) < 8*group:continue
        medians = [median(weights[k::group]) for k in range(group)]
        idx = medians.index(max(medians))
        if min(medians)*1.35 > medians[idx]:continue
        strong = onsets[idx::group]
        intervals = [b[0]-a[0] for a,b in zip(strong,strong[1:])]
        accent = sum(w>=1.2*median(weights[i:i+group]) for i,(_,w)
                     in zip(range(0,n-group+1,group),strong))
        if (accent >= .8*(n//group) and all(60/hi-.005<=d<=60/lo+.005 for d in intervals)
                and sum(abs(b-a)<.055*a for a,b in zip(intervals,intervals[1:]))>=.8*(len(intervals)-1)):
            return strong, 'accented_subdivisions'
    # Dynamic programming joins salient attacks using locally estimated periods.
    # Missed beats incur a cost. Do not invent attacks across silent stretches.
    costs=[]
    prev=[]
    bucket=None
    for i,now in enumerate(t):
        if bucket != int(now):
            bucket=int(now)
            l,r=bisect_left(t,bucket-3.5),bisect_right(t,bucket+4.5)
            window=weights[l:r]
            norm=median(window)
            fit=_period(t[l:r],window,hint)
            period,quality=fit or (60/(hint or 110),0.)
        best,back=0.,None
        for j in range(i-1,-1,-1):
            span=now-t[j]
            if span>2.32*period:break
            scale=span/period
            size=2 if scale>1.55 else 1
            if abs(scale-size)>.34:continue
            score=costs[j]+.55*quality-4.5*abs(math.log(scale/size))-(size-1)*.7
            if score>best:best,back=score,j
        # A restart preserves earlier sections after a pause or a tempo jump.
        if i and costs[peak]-1.1>best and now-t[peak]>.46*period:
            best,back=costs[peak]-1.1,peak
        costs.append(best+min(1.5,weights[i]/max(norm,.01))*.68)
        prev.append(back)
        if i==0 or costs[i]>costs[peak]:peak=i
    chosen=[]
    while peak is not None:
        chosen.append(onsets[peak])
        peak=prev[peak]
    return chosen[::-1],'local_pulse'


def _sections(pulses, hint):
    times=[t for t,_ in pulses]
    gaps=[y-x for x,y in zip(times,times[1:])]
    cuts=[0]
    for i in range(1,len(gaps)):
        left=median(gaps[max(cuts[-1],i-5):i])
        right=median(gaps[i:i+5])
        if (gaps[i]>1.55*left or gaps[i-1]>1.6*max(.01,right)
                or (abs(math.log(right/left))>.075 and abs(gaps[i]-right)<abs(gaps[i]-left))):
            cuts.append(i)
    cuts.append(len(gaps))
    sections=[]
    for a,b in zip(cuts,cuts[1:]):
        g=gaps[a:b]
        period=median(g)
        bpm=60/period
        fit=sum(abs(x-period)<=.05*period for x in g)/len(g)
        strength=[w for _,w in pulses[a:b]]
        meters=[]
        for m in (3,4):
            if len(g)<m*3:continue
            levels=[median(strength[k::m]) for k in range(m)]
            gap=(max(levels)-median(levels))/max(.001,max(levels))
            meters.append((gap,m,levels.index(max(levels))))
        accent,meter,k=max(meters,default=(0,None,None))
        sections.append(dict(first_pulse=a,last_pulse=b,start_seconds=times[a],end_seconds=times[b],
                    bpm=round(bpm,5),alternate_bpms=[round(v,4) for v in (.5*bpm,2*bpm) if 30<=v<=300],
                    timing_confidence=round(fit*min(1,len(g)/8),3),
                    beats_per_bar_candidate=meter if accent>.12 else None,
                    accent_pulse_candidate=a+k if accent>.12 else None,
                    needs_anchor=len(g)<4 or fit<.75 or not 30<=bpm<=300 or
                                 bool(hint and max(bpm/hint,hint/bpm)>1.5)))
    return sections


def analyze(q):
    unsupported=set(q)-{'op','source','anchors','bpm_hint','project_start_seconds'}
    check(not unsupported, 'Unknown analysis fields: '+str(sorted(unsupported)))
    if 'anchors' in q:
        check(not set(q).intersection({'source','bpm_hint','project_start_seconds'}),
              'Use a separate analysis for reviewed anchors, in project seconds.')
        return dict(method='explicit_beat_anchors',tempos=anchor_tempos(q['anchors']),ppq=480,
                    last_anchor_seconds=q['anchors'][-1]['seconds'],host_playback_verified=False)
    hint=q.get('bpm_hint')
    check(hint is None or (real(hint) and 30<=hint<=300), 'bpm_hint must be 30 to 300')
    offset=q.get('project_start_seconds',0.)
    check(real(offset) and 0<=offset<=86400, 'Use nonnegative project_start_seconds')
    path=Path(q.get('source',''))
    check(path.is_absolute() and path.is_file() and path.suffix.lower() in ('.wav','.wave'),
          'Supply the absolute path of a WAV backing track, or reviewed anchors.')
    stamp=path.stat()
    duration,hop,env=_features(path)
    check((stamp.st_mtime_ns,stamp.st_size)==(path.stat().st_mtime_ns,path.stat().st_size),
          'The backing track changed. Analyze the saved WAV again.')
    onsets=_peaks(env,hop)
    pulse,method=_pulse(onsets,hint)
    check(len(pulse)>=4,'No continuous pulse. Try a BPM hint or explicit beat/second anchors.')
    pulse=[(round(offset+t,7),w) for t,w in pulse]
    sections=_sections(pulse,hint)
    return dict(method=method,source_seconds=duration,project_start_seconds=offset,onsets=len(onsets),
                pulses_seconds=[t for t,_ in pulse],sections=sections,review_required=True,
                downbeat_confirmed=False,grid_verified=False,
                next_step='Check downbeats, sections, gaps and half/double time. '
                          'Submit reviewed quarter-note anchors from (0,0). Do not treat pulse indices as beats.')
