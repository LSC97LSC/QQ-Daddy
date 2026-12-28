"""Estimate quarter-note timing from a WAV and map source seconds to musical position."""
import bisect
import math


def variable_pulse(times, weights, duration, min_bpm, max_bpm):
    """Accept a moving grid only when strong, isolated attacks form a continuous pulse."""
    import numpy as np
    if len(times)<18:return None
    threshold=np.quantile(weights,.85)*.65
    selected=[]
    for t,w in zip(times,weights):
        if w<threshold:continue
        if selected and t-selected[-1][0]<.18:
            if w>selected[-1][1]:selected[-1]=(t,w)
        else:selected.append((t,w))
    if len(selected)<18:return None
    beats=np.asarray([t for t,_ in selected])
    spacing=np.diff(beats)
    if beats[-1]-beats[0]<.80*duration or beats[0]>2.0:return None
    if np.min(spacing)<60/max_bpm-.015 or np.max(spacing)>60/min_bpm+.015:return None
    # Disallow irregular note streams and isolated dropped/inserted beats.
    smooth=np.array([np.median(spacing[max(0,i-2):i+3]) for i in range(len(spacing))])
    if np.quantile(np.abs(spacing-smooth),.9)>.025 or np.max(np.abs(spacing-smooth))>.060:return None
    if np.quantile(smooth,.90)-np.quantile(smooth,.10)<.045:return None
    # Preserve audible tempo changes while coalescing timing jitter below 25 ms.
    keep={0,len(beats)-1}
    pending=[(0,len(beats)-1)]
    while pending:
        first,last=pending.pop()
        if last-first<2:continue
        errors=np.abs(beats[first:last+1]-np.linspace(beats[first],beats[last],last-first+1))
        k=int(errors.argmax())
        if errors[k]>.025:
            middle=first+k
            keep.add(middle)
            pending.extend(((first,middle),(middle,last)))
    if len(keep)<3:return None
    return [(float(i),float(beats[i])) for i in sorted(keep)]


def detect(path, bpm_hint=None):
    import numpy as np
    import soundfile as sf
    hop_s = 0.01
    values = []
    with sf.SoundFile(path) as audio:
        hop = max(1, round(audio.samplerate*hop_s))
        win = hop*4
        taper = np.hanning(win)
        prior = None
        tail = np.zeros(win-hop)
        for block in audio.blocks(blocksize=hop*512, dtype='float32', always_2d=True):
            block = np.asarray(block).mean(axis=1)
            block = np.pad(block,(0,(-len(block))%hop))
            samples = np.concatenate((tail,block))
            frames = np.lib.stride_tricks.sliding_window_view(samples,win)[::hop]
            bands = np.log1p(20*np.abs(np.fft.rfft(frames*taper,axis=1)))
            previous = bands[:1] if prior is None else prior
            onset = np.maximum(0,np.diff(bands,axis=0,prepend=previous)).mean(axis=1)
            values.extend(onset.tolist())
            prior,tail = bands[-1:],samples[-(win-hop):]
        hop_s = hop/audio.samplerate
    env = np.asarray(values)
    if len(env)<3/hop_s or float(np.max(env,initial=0))<1e-6:
        raise ValueError('Insufficient rhythmic evidence. Supply two or more beat/seconds anchors.')
    # Remove the slow-moving energy floor before estimating periodicity.
    floor = np.convolve(env, np.ones(61)/61, mode='same')
    flux = np.maximum(0,env-floor)
    if np.dot(flux,flux) < 1e-9:
        raise ValueError('No onset contrast. Supply beat anchors.')
    min_bpm,max_bpm = 52,185
    if bpm_hint is not None:
        if not 30 <= bpm_hint <= 300:
            raise ValueError('bpm_hint must be 30 to 300')
        min_bpm,max_bpm = bpm_hint*.85,bpm_hint*1.15
    lags = np.arange(math.floor(60/(max_bpm*hop_s)), math.ceil(60/(min_bpm*hop_s))+1)
    positive = np.flatnonzero((flux[1:-1]>flux[:-2]) & (flux[1:-1]>=flux[2:]) &
                              (flux[1:-1]>np.quantile(flux,0.72)))+1
    if len(positive)<4:
        raise ValueError('Fewer than four distinct onsets. Supply beat anchors.')
    # Short-lag correlations find the pulse family. Refine period and phase
    # across the whole recording so a rounded 10ms lag does not accumulate drift.
    corr = np.array([np.dot(flux[lag:],flux[:-lag]) / (np.dot(flux,flux)+1e-12) for lag in lags])
    candidates = sorted(range(len(lags)), key=lambda i: corr[i], reverse=True)[:5]
    weights = np.minimum(flux[positive],np.quantile(flux[positive],0.9))
    times = np.maximum(0,(positive-1)*hop_s)
    moving=variable_pulse(times,flux[positive],len(env)*hop_s,min_bpm,max_bpm)
    if moving:
        periods=[(d-c)/(b-a) for (a,c),(b,d) in zip(moving,moving[1:])]
        return moving,{'method':'continuous_variable_pulse','bpm':60/float(np.median(np.diff([t for _,t in moving]) / np.diff([b for b,_ in moving]))),
                       'bpm_range':[60/max(periods),60/min(periods)],'beat_zero_seconds':moving[0][1],
                       'onsets':len(positive),'downbeat_confirmed':False,'review_recommended':True}
    best = None
    for i in candidates:
        for lag in np.linspace(lags[i]-.7,lags[i]+.7,71):
            period=lag*hop_s
            angles = 2*np.pi*times/period
            pulse = np.sum(weights*np.exp(1j*angles))/np.sum(weights)
            prior_score = math.exp(-0.18*abs(math.log2((60/period)/(bpm_hint or 110))))
            score = abs(pulse)*prior_score*(0.35+0.65*max(0,corr[i]))
            if best is None or score>best[0]:
                phase=(np.angle(pulse)/(2*np.pi)*period)%period
                best=(score,period,phase,float(abs(pulse)))
    _,period,phase,confidence=best
    if period-phase < 0.025: phase=0.0
    return [(0.0,phase),(1.0,phase+period)], {
        'method':'audio_onset_period_and_phase', 'bpm':60/period,
        'beat_zero_seconds':phase,'phase_concentration':confidence,
        'onsets':len(positive),'meter_assumed':[4,4],'downbeat_confirmed':False}


class BeatGrid:
    def __init__(self, anchors):
        self.beats=[float(b) for b,s in anchors]
        self.seconds=[float(s) for b,s in anchors]
        if len(anchors)<2 or self.beats[0]!=0 or self.seconds[0]<0:
            raise ValueError('Supply at least two increasing anchors starting at beat zero')
        if not all(map(math.isfinite,self.beats+self.seconds)):
            raise ValueError('Non-finite beat anchor')
        self.durations=[]
        for i in range(1,len(anchors)):
            db=self.beats[i]-self.beats[i-1]
            ds=self.seconds[i]-self.seconds[i-1]
            if db<=0 or ds<=0 or not 1 <= round(ds/db*1e6) <= 0xffffff:
                raise ValueError('Invalid or unrepresentable tempo between anchors')
            self.durations.append(ds/db)

    def beat(self, seconds):
        i=max(0,min(len(self.durations)-1,bisect.bisect_right(self.seconds,seconds)-1))
        return self.beats[i]+(seconds-self.seconds[i])/self.durations[i]

    def time(self, beat):
        i=max(0,min(len(self.durations)-1,bisect.bisect_right(self.beats,beat)-1))
        return self.seconds[i]+(beat-self.beats[i])*self.durations[i]
