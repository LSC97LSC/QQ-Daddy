"""AAF audio timeline import. Do not open a locator as a URL or a machine-specific path."""
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import unquote, urlsplit
import shutil

import aaf2
from aaf2 import components as ac, essence, mobs
import numpy as np
import soundfile as sf
from migration_in import label, need, num
from pt_aaf import OPS, BLOCK


class ReadStream:
    """The underlying CFB seek() can extend streams. Expose only existing bytes."""
    def __init__(self, data):
        self.stream=data.open('r')
        self.size=self.stream.dir.byte_size

    def tell(self):
        return self.stream.tell()

    def read(self, n):
        return self.stream.read(min(n,self.size-self.tell()))

    def seek(self, offset, whence=0):
        target=(0,self.tell(),self.size)[whence]+offset
        if not 0<=target<=self.size:return -1
        return self.stream.seek(target)


def local_audio(root,desc):
    names=set()
    for loc in desc['Locator'].value or []:
        if loc.get('URLString') is None:continue
        name=unquote(urlsplit(loc['URLString'].value).path).replace('\\','/').split('/')[-1]
        if ':' in name or '\0' in name or Path(name).suffix.lower() not in ('.wav','.wave'):continue
        for base in (root,root/'Audio Files',root/'Media'):
            p=base/name
            if p.is_symlink() or base.is_symlink() or p.is_reserved():continue
            if p.resolve().is_relative_to(root) and p.is_file():names.add(p.resolve())
    need(len(names)==1,'AAF 外链 WAV 缺失或存在多个同名文件。请导出内嵌 AAF 或将唯一的 WAV 放到 AAF 同目录。')
    return str(names.pop())


def open_audio(root,src):
    desc=src.descriptor
    opts={}
    if src.essence is None:
        data=local_audio(root,desc)
    else:
        data=ReadStream(src.essence)
        if isinstance(desc,essence.PCMDescriptor):
            bits=desc['QuantizationBits'].value
            rate=int(desc['AudioSamplingRate'].value)
            channels=desc['Channels'].value
            need(bits in (16,24,32) and channels in (1,2) and 8000<=rate<=384000
                 and desc['BlockAlign'].value==channels*(bits//8),'暂不支持此 PCM 声道或位深。')
            opts=dict(format='RAW',subtype=f'PCM_{bits}',endian='LITTLE',samplerate=rate,channels=channels)
        else:
            need(isinstance(desc,essence.WAVEDescriptor),'仅支持内嵌 WAV、线性 PCM 或本地 WAV。')
    audio=sf.SoundFile(data,mode='r',**opts)
    if audio.format not in ('RAW','WAV','WAVEX') or audio.channels not in (1,2) or not 8000<=audio.samplerate<=384000:
        audio.close()
        raise ValueError('AAF 音频必须是单声道或双声道 PCM / WAV。')
    return audio


def source(clip,rate):
    offset=0.
    for _ in range(10):
        need(isinstance(clip,ac.SourceClip) and clip.mob is not None,'不支持嵌套的 AAF 合成。')
        offset+=clip.start/rate
        slot=clip.slot
        rate=num(slot.edit_rate)
        need(rate>0 and not slot.origin,'不支持非零媒体原点。')
        if isinstance(clip.mob,mobs.SourceMob):return clip.mob,offset
        clip=slot.segment
    raise ValueError('AAF 素材引用层次过深。')


def effect(group,start,length,session):
    for kind in ('Gain','Pan'):
        if str(group.operation.auid)!=OPS[kind][0]:continue
        for p in group.parameters:
            if str(p.parameterdef.auid)!=OPS[kind][2]:continue
            if hasattr(p,'pointlist'):
                need(0<len(p.pointlist)<=100000,'AAF 自动化点数量无效。')
                points=sorted((start+num(k.time)*length,num(k.value)) for k in p.pointlist)
                if len({v for _,v in points})>1:
                    session.warn('连续增益或声像已按控制点线性近似并写入音频。')
            else:points=[(start,num(p.value))]
            need(all(0<=v<=(1 if kind=='Pan' else 256) for _,v in points),'增益或声像超出范围。')
            return [(kind,*zip(*points))]
    session.warn('AAF 中存在无法还原的处理器，已读取其输入音频。')
    return []


def collect(slot,session):
    rate=num(slot.edit_rate)
    need(rate>0 and not slot.origin,'暂不支持非零轨道原点。')
    result=[]
    def visit(item,at,fx,fi,fo,depth):
        need(depth<20 and len(result)<50000,'AAF 片段数量或嵌套层次超限。')
        if isinstance(item,(ac.Filler,ac.Transition)):return
        start=at/rate
        duration=item.length/rate
        if isinstance(item,ac.Sequence):
            children=list(item.positions())
            def fade(i):
                if 0<=i<len(children) and isinstance(children[i][2],ac.Transition):
                    session.warn('AAF 淡化按线性曲线写入音频，请核对交叉区。')
                    return children[i][2].length/rate
                return 0.
            for i,pos,c in children:
                visit(c,at+pos,fx,fade(i-1) or (fi if i==0 else 0),fade(i+1) or (fo if i==len(children)-1 else 0),depth+1)
        elif isinstance(item,ac.OperationGroup):
            need(len(item.segments)==1 and not item.operation['IsTimeWarp'].value,'暂不支持多输入效果或变速。')
            visit(item.segments[0],at,fx+effect(item,start,duration,session),fi,fo,depth+1)
        elif isinstance(item,ac.SourceClip):
            src,off=source(item,rate)
            need(0<=start<=86400 and off>=0 and 0<duration<=86400,'AAF 片段时间无效。')
            result.append(dict(start=start,duration=duration,offset=off,src=src,fx=fx,fi=fi,fo=fo,title=item.mob.name))
        else:
            raise ValueError('暂不支持的 AAF 音频结构 · '+type(item).__name__)
    visit(slot.segment,0,[],0.,0.,0)
    return result


def process(audio,event,i,n,side):
    a=audio.read(n,always_2d=True,dtype='float64')
    need(len(a)==n and np.isfinite(a).all(),'AAF 音频不完整。')
    if not event['fx'] and not event['fi'] and not event['fo']:return a
    t=np.arange(i,i+n,dtype=np.float64)/audio.samplerate
    for key,x in (('fi',t),('fo',event['duration']-1/audio.samplerate-t)):
        if event[key]:a*=np.clip(x/event[key],0,1)[:,None]
    for kind,x,y in event['fx']:
        value=np.interp(t+event['start'],x,y)[:,None]
        if kind=='Gain':a*=value
        elif side is not None:
            # Keep dual-mono pairs aligned, including the balance from an exported Edit timeline.
            a*=value if side else 1-value
        elif a.shape[1]==1:
            a=a*np.hstack((np.cos(value*np.pi/2),np.sin(value*np.pi/2)))
        else:a*=np.minimum(1,np.hstack((2-2*value,2*value)))
    return a


def materialize(session,key,name,items,index):
    e=items[0]
    with ExitStack() as stack:
        handles=[stack.enter_context(open_audio(session.path.parent,r['src'])) for r in items]
        rate=handles[0].samplerate
        pair=len(items)==2
        need(not pair or all(h.channels==1 and h.samplerate==rate for h in handles),'左右声道必须是同采样率的单声道。')
        n=round(e['duration']*rate)
        for h,event in zip(handles,items):
            start=round(event['offset']*rate)
            need(n>0 and start+n<=len(h)+1,'AAF 片段超出源素材 · '+name)
            n=min(n,len(h)-start)
            h.seek(start)
        need(n>0,'空片段')
        if getattr(session,'inspect_only',False):
            session.track(key,name,'audio')['events'].append(dict(start=e['start'],duration=n/rate,offset=0))
            return
        path=session.work/f'AAF-{index:06d}.wav'
        stereo=pair or handles[0].channels==2 or any(k=='Pan' for k,*_ in e['fx'])
        converter=None
        output_rate=rate
        if getattr(session,'target',None)=='logicx' and rate not in (44100,48000):
            import soxr
            output_rate=48000
            converter=soxr.ResampleStream(rate,output_rate,2 if stereo else 1,dtype='float64',quality='HQ')
            session.warn('Logic 的非 44.1 / 48 kHz 片段已重采样为 48 kHz。')
        size=round(n*output_rate/rate)*(6 if stereo else 3)
        need(size<2**32-1024 and shutil.disk_usage(session.work).free>size+1048576,'WAV 超过单文件上限或空间不足。')
        with sf.SoundFile(str(path),'x',output_rate,2 if stereo else 1,subtype='PCM_24') as writer:
            for i in range(0,n,BLOCK):
                data=np.hstack([process(h,event,i,min(BLOCK,n-i),j if pair else None)
                                for j,(h,event) in enumerate(zip(handles,items))])
                if converter is not None:
                    data=converter.resample_chunk(data,last=i+BLOCK>=n)
                    if not len(data):continue
                need(np.max(np.abs(data))<=1.000001,'应用增益后会削波，请在来源工程降低轨道电平 · '+name)
                writer.write(data)
        session.audio(key,name,path,e['start'],0.,n/rate,e['title'])


def read_aaf(session):
    session.warn('AAF 试用 · 按绝对秒保留音频块。已识别的音量、声像和淡化写入片段，未恢复可编辑混音、原始时间码或插件。')
    session.work.mkdir(parents=True,exist_ok=True)
    with aaf2.open(str(session.path),'r') as f:
        tops=list(f.content.toplevel()) or list(f.content.compositionmobs())
        need(len(tops)==1,'需要单一时间线的音频 AAF。')
        tracks=[(slot.name or f'Audio {slot.slot_id}',collect(slot,session))
                for slot in tops[0].slots if slot.media_kind=='Sound']
        def timing(events):
            return [(e['start'],e['duration']) for e in events]
        index=0
        i=0
        while i<len(tracks):
            name,left=tracks[i]
            i+=1
            paired=False
            if name.endswith('.L') and i<len(tracks):
                other,right=tracks[i]
                if other==name[:-2]+'.R' and timing(left)==timing(right):
                    name=name[:-2]
                    paired=True
                    i+=1
            for j,item in enumerate(left):
                index+=1
                need(index<=50000,'AAF 片段过多。')
                materialize(session,i,label(name),[item,right[j]] if paired else [item],index)
    need(index,'未发现 AAF 音频片段。')
