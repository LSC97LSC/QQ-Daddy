"""Bounded streaming checks for a completed Cubase stereo export."""
import math
import os
import struct

from mcp_mixdown import need, local, stamp, digest


class _AudioSpan:
    """Expose only MPEG frames. Some libsndfile versions count ID3 bytes as samples."""
    def __init__(self,file,start,end):
        self.file=file
        self.start=start
        self.end=end
        file.seek(start)

    def tell(self):
        return self.file.tell()-self.start

    def seek(self,offset,whence=0):
        origin=(self.start,self.file.tell(),self.end)[whence]
        pos=max(self.start,min(origin+offset,self.end))
        return self.file.seek(pos)-self.start

    def read(self,n=-1):
        left=self.end-self.file.tell()
        return self.file.read(left if n<0 else min(n,left))

    def readinto(self,buf):
        data=self.read(len(buf))
        buf[:len(data)]=data
        return len(data)


def mp3_frames(f,size,rate):
    # 44.1/48 kHz, MPEG-1 Layer III. Do not trust a duration from file size alone.
    h=f.read(10)
    need(len(h)==10,'Truncated MP3')
    offset=0
    if h[:3]==b'ID3':
        need(h[3] in (2,3,4) and max(h[6:])<128,'Invalid ID3 header')
        offset=10+sum(x<<(7*(9-i)) for i,x in enumerate(h[6:],6))
        if h[3]==4 and h[5]&16:
            offset+=10
    if size>=128:
        f.seek(-128,2)
        if f.read(3)==b'TAG':
            size-=128
    start_byte=offset
    f.seek(offset)
    frames=audio=0
    while offset<size:
        hd=f.read(4)
        need(len(hd)==4 and hd[0]==255 and hd[1]&254==250,'Incomplete or unsupported MP3 frame')
        need(hd[2]&12 in (0,4) and (44100,48000)[(hd[2]>>2)&3]==rate,'Unexpected MP3 rate')
        kbps=(0,32,40,48,56,64,80,96,112,128,160,192,224,256,320,0)[hd[2]>>4]
        need(kbps and hd[3]>>6!=3,'Invalid bitrate or mono MP3')
        length=144000*kbps//rate+((hd[2]>>1)&1)
        body=f.read(length-4)
        need(len(body)==length-4 and offset+length<=size,'Truncated MP3 frame')
        start=32+(0 if hd[1]&1 else 2)
        if frames or body[start:start+4] not in (b'Info',b'Xing'):
            need(kbps==320,'Expected 320 kbps CBR audio frames')
            audio+=1
        frames+=1
        offset+=length
    need(audio>0,'MP3 has no audio frames')
    return audio,start_byte,size


def wav_data(f,size):
    h=f.read(12)
    need(h[:4]==b'RIFF' and h[8:12]==b'WAVE' and int.from_bytes(h[4:8],'little')+8==size,
         'Expected a complete RIFF WAVE file')
    data=None
    while f.tell()<size:
        b=f.read(8)
        need(len(b)==8,'Truncated WAV chunk')
        tag,n=struct.unpack('<4sI',b)
        need(f.tell()+n+(n&1)<=size,'WAV chunk exceeds file size')
        if tag==b'data':
            need(data is None,'Multiple WAV payloads')
            data=n
        f.seek(n+(n&1),1)
    need(data,'No WAV audio')
    return data


def db(v):
    return 20*math.log10(v) if v else None


def verify(plan,reference=None,expected_stamp=None):
    from contextlib import ExitStack
    import soundfile as sf
    import numpy as np
    enc=plan['encoding']
    mp3=enc=='MP3_320'
    p=local(plan['output'],('.mp3',) if mp3 else ('.wav',))
    before=stamp(p)
    need(expected_stamp is None or expected_stamp==before,'Output changed. Check status again.')
    length=plan['right_seconds']-plan['left_seconds']
    rate=plan['sample_rate']
    count=round(length*rate)
    need(0<length<=86400 and count>0,'Bad locator interval')
    need(0<before[2]<=min(4294967295,8*count+16777216),'Empty or oversized file')
    if reference:
        need(not mp3,'Use a lossless WAV for sample comparison')
        ref=local(reference,('.wav',))
        ref_before=stamp(ref)
        need(not os.path.samefile(ref,p),'Provide a separate reference file')
    with p.open('rb') as f:
        if mp3:
            audio,start,end=mp3_frames(f,before[2],rate)
            need(-1<=audio*1152-count<=3456,'MP3 frame span differs from locator range')
        else:
            size=wav_data(f,before[2])
    peak=energy=delta=residual=0.
    rows=0
    bands=[0.,0.,0.]
    with ExitStack() as stack:
        source=_AudioSpan(stack.enter_context(p.open('rb')),start,end) if mp3 else str(p)
        stream=stack.enter_context(sf.SoundFile(source))
        need(stream.channels==2 and stream.samplerate==rate,'Expected stereo at the requested sample rate')
        if mp3:
            need(stream.format=='MP3' and stream.subtype=='MPEG_LAYER_III','Incorrect MP3 format')
        else:
            need(stream.format in ('WAV','WAVEX') and stream.subtype==enc,'Unexpected WAV sample format')
            need(size==stream.frames*2*{'PCM_16':2,'PCM_24':3,'FLOAT':4}[enc],'Incomplete PCM data')
        if reference:
            with ref.open('rb') as f:
                wav_data(f,ref_before[2])
            other=stack.enter_context(sf.SoundFile(str(ref)))
            need(other.format in ('WAV','WAVEX') and other.channels==2 and other.samplerate==rate
                 and other.frames==stream.frames,'Reference must have same start, rate, channels and frame count')
        need(-1<=stream.frames-count<=(3456 if mp3 else 1),'Decoded duration outside locator tolerance')
        frames=stream.frames
        radius=min(rate,frames//2)
        spans=((0,min(rate,frames)),(frames//2-radius,frames//2+radius),(max(0,frames-rate),frames))
        for block in stream.blocks(blocksize=32768,always_2d=True,dtype='float64'):
            need(np.isfinite(block).all(),'Non-finite samples')
            absolute=np.abs(block)
            peak=max(peak,float(absolute.max()))
            energy+=float(np.square(block).sum())
            for i,(start,stop) in enumerate(spans):
                lo,hi=max(0,start-rows),min(len(block),stop-rows)
                if lo<hi:
                    bands[i]=max(bands[i],float(absolute[lo:hi].max()))
            if reference:
                y=other.read(len(block),dtype='float64',always_2d=True)
                need(y.shape==block.shape and np.isfinite(y).all(),'Bad reference samples')
                diff=block-y
                delta=max(delta,float(np.abs(diff).max()))
                residual+=float(np.square(diff).sum())
            rows+=len(block)
    need(rows and rows==frames,'Short decode')
    result=dict(file_verified=True,mix_approved=False,output=str(p),bytes=before[2],sha256=digest(p),sample_rate=rate,channels=2,
                encoding=enc,frames=rows,seconds=rows/rate,requested_seconds=length,
                duration_error_frames=rows-count,peak_dbfs=db(peak),rms_dbfs=db(math.sqrt(energy/(rows*2))),
                silent=peak==0,above_full_scale=peak>1,head_middle_tail_peaks_dbfs=[db(x) for x in bands],
                host_state_verified=False,bus_verified=False,listened=False,
                requires_review=['active project','bus and routing','listen to opening, transitions and tail'])
    if mp3:
        result.update(audio_frames=audio,bitrate_kbps=320,codec_padding_possible=True)
    if reference:
        result['comparison']=dict(reference_sha256=digest(ref),offset_samples=0,identical=delta==0,
                                  null_peak_dbfs=db(delta),null_rms_dbfs=db(math.sqrt(residual/(rows*2))))
        need(stamp(ref)==ref_before,'Reference changed during verification')
    need(stamp(p)==before,'File changed during verification')
    return result

