"""Optional isolated monitoring only. Nothing runs on the DAW's audio thread."""
import math

from native_events import need


def post(stereo_or_mono, saved, settings):
    """Static, explicit pan model. No assumptions about an unidentified project law."""
    import numpy as np
    signal=stereo_or_mono
    pan=settings.get('pan',saved.get('pan'))
    db=settings.get('fader_db',saved.get('fader_db'))
    need(pan is not None and math.isfinite(pan) and -10<=pan<=10,
         'Unknown saved panner. Choose an explicit preview pan in -10..10.')
    need(db is not None and math.isfinite(db) and -160<=db<=24,
         'Unknown static fader. Choose an explicit preview fader_db.')
    need(settings.get('pan_law')=='equal_power','Choose an explicit pan_law for a static model')
    mono=signal.shape[1]==1
    t=pan/10
    if mono:
        angle=(1+t)*math.pi/4
        lr=[0.0 if t==1 else math.cos(angle),0.0 if t==-1 else math.sin(angle)]
    else:
        lr=[1-max(0,t),1+min(0,t)]
    scale=np.array(lr,dtype=np.float32)*(10.**(db/20))
    return signal*scale,dict(scope='static_post_fader_model',layout='mono' if mono else 'stereo_balance',
               pan=pan,pan_source='explicit' if 'pan' in settings else 'saved',
               fader_db=db,fader_source='explicit' if 'fader_db' in settings else 'saved',
               model='equal_power_sine_cosine' if mono else 'linear_stereo_balance',
               project_pan_law_verified=False,pan_coefficients=lr,automation_rendered=False,
               output_bus_rendered=False)


def weighted_energy(buf):
    """48 kHz K-weighting using the two ITU-R BS.1770 biquads. No SciPy dependency."""
    import numpy as np
    # Each second has 8192 frames of history and at least 9000 frames of zero padding.
    # This bounds FFT memory for long segments and avoids circular wrap at either end.
    size, step, history = 65536, 48000, 8192
    b1=(1.53512485958697,-2.69169618940638,1.19839281085285)
    a1=(1.,-1.69065929318241,.73248077421585)
    b2=(1.,-2.,1.)
    a2=(1.,-1.99004745483398,.99007225036621)
    h=np.fft.rfft(np.convolve(b1,b2),size)/np.fft.rfft(np.convolve(a1,a2),size)
    energy=np.empty(len(buf),dtype=np.float64)
    for start in range(0,len(buf),step):
        before=max(0,start-history)
        end=min(len(buf),start+step)
        window=buf[before:end].astype(np.float64)
        y=np.fft.irfft(np.fft.rfft(window,size,axis=0)*h[:,None],size,axis=0)
        energy[start:end]=np.sum(y[start-before:end-before]**2,axis=1)
    return energy


def integrated(energy):
    import numpy as np
    if len(energy)<19200:
        return None
    # 400 ms blocks, 75 percent overlap. Exclude below the absolute gate,
    # then apply a relative gate 10 LU below the absolute-gated mean.
    blocks=np.lib.stride_tricks.sliding_window_view(energy,19200)[::4800].mean(axis=1)
    blocks=blocks[blocks>10**((-70+.691)/10)]
    if not len(blocks):
        return None
    blocks=blocks[blocks>blocks.mean()/10]
    return round(-.691+10*math.log10(float(blocks.mean())),3)


def measure(buf):
    """Stereo, 48 kHz. Loudness is undefined for silence and sub-400 ms segments."""
    import numpy as np
    need(buf.ndim==2 and buf.shape[1]==2 and len(buf)>0,'Expected a stereo monitor preview')
    energy=weighted_energy(buf) if len(buf)>=19200 else None
    def db(x):
        return round(20*math.log10(x),4) if x>0 else None
    def window(start,end):
        x=buf[start:end]
        rms=np.sqrt(np.mean(np.square(x,dtype=np.float64),axis=0))
        peak=np.abs(x).max(axis=0)
        return dict(offset=start/48000,frames=len(x),rms_dbfs=[db(float(v)) for v in rms],
                    sample_peak_dbfs=[db(float(v)) for v in peak],
                    integrated_lufs=integrated(energy[start:end]) if energy is not None else None)
    return dict(order=['L','R'],combined=window(0,len(buf)),
                windows=[window(i,i+48000) for i in range(0,len(buf),48000)],
                loudness='K-weighted gated stereo estimate, null below gate or shorter than 400 ms')

