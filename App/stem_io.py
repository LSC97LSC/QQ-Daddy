"""Common audio boundary for all separation models. Engines always work on WAV."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from stem_output import check_cancelled, publish

FORMATS=('auto','wav','mp3')
EXTENSIONS=('.wav','.wave','.mp3')
MP3_RATES=(8000,11025,12000,16000,22050,24000,32000,44100,48000)


def separate(source, *, model='mdx5', layout='native', device='auto', cancel=None, progress=lambda value: None,
             output_parent=None,output_format='auto'):
    from stem_catalog import separate as separate_wav
    return separate_audio(separate_wav,source,model=model,layout=layout,device=device,cancel=cancel,
                          progress=progress,output_parent=output_parent,output_format=output_format)


def transcode(src,dst,fmt,cancel):
    import numpy as np
    import soundfile as sf
    with sf.SoundFile(str(src)) as stream:
        if stream.channels not in (1,2) or stream.frames<=0:
            raise ValueError('请选择非空的单声道或立体声音频 / Select a non-empty mono or stereo file')
        rate,channels=stream.samplerate,stream.channels
        if fmt=='mp3':
            codec,subtype='MP3','MPEG_LAYER_III'
        else:
            if stream.format not in ('MP3','MPEG') or stream.subtype!='MPEG_LAYER_III':
                raise ValueError('文件内容不是 MP3 / Expected MPEG Layer III audio')
            codec='RF64' if stream.frames*channels*4>=2**32-4096 else 'WAV'
            subtype='FLOAT'
        count=0
        with sf.SoundFile(str(dst),'x',rate,channels,format=codec,subtype=subtype) as sink:
            while True:
                check_cancelled(cancel)
                block=stream.read(65536,dtype='float32',always_2d=True)
                if not len(block):break
                if not np.isfinite(block).all():raise ValueError('音频数据无效 / Nonfinite audio')
                sink.write(block)
                count+=len(block)
        if not count or (fmt=='mp3' and count!=stream.frames):
            raise ValueError('音频读取不完整 / Incomplete audio')
    return count,rate,channels


def verify(path,expected,fmt,cancel):
    import soundfile as sf
    import numpy as np
    with sf.SoundFile(str(path)) as file:
        if fmt=='mp3' and file.subtype!='MPEG_LAYER_III':
            raise ValueError('分轨 MP3 编码失败 / MP3 encoding failed')
        if (file.frames,file.samplerate,file.channels)!=expected:
            raise ValueError('分轨时长、采样率或声道不一致 / Incorrect stem duration or format')
        if fmt=='mp3':
            frames=0
            for block in file.blocks(blocksize=65536,dtype='float32',always_2d=True):
                check_cancelled(cancel)
                if not np.isfinite(block).all():raise ValueError('MP3 解码校验失败 / Invalid MP3 audio')
                frames+=len(block)
            if frames!=expected[0]:raise ValueError('MP3 长度校验失败 / Incomplete MP3 audio')


def separate_audio(engine,source,*,output_format='auto',output_parent=None,cancel=None,progress=lambda n:None,**options):
    check_cancelled(cancel)
    source=Path(source).expanduser()
    ext=source.suffix.lower()
    if ext not in EXTENSIONS or output_format not in FORMATS:
        raise ValueError('请选择 WAV 或 MP3，输出格式选 auto、wav 或 mp3 / Choose WAV or MP3 and auto, wav or mp3 output')
    original='mp3' if ext=='.mp3' else 'wav'
    target=original if output_format=='auto' else output_format
    if original==target=='wav':
        result=engine(source,output_parent=output_parent,cancel=cancel,progress=progress,**options)
        return dict(result,input_format=original,output_format=target)
    import soundfile as sf
    source=source.resolve(strict=True)
    parent=Path(output_parent).expanduser().resolve(strict=True) if output_parent else source.parent
    if not parent.is_dir():raise NotADirectoryError(parent)
    if not sf.check_format('MP3','MPEG_LAYER_III'):
        raise ValueError('当前运行库缺少 MP3 编解码器 / MP3 codec unavailable in this build')
    if target=='mp3' and sf.info(str(source)).samplerate not in MP3_RATES:
        raise ValueError('此采样率无法直接写入 MP3，请选 WAV / Select WAV to keep this sample rate')
    with TemporaryDirectory(dir=parent,prefix='.qq-audio-') as work:
        work=Path(work)
        audio=source
        if original=='mp3':
            audio=work/'input.wav'
            shape=transcode(source,audio,'wav',cancel)
            verify(audio,shape,'wav',cancel)
        else:
            info=sf.info(str(source))
            shape=info.frames,info.samplerate,info.channels
        check_cancelled(cancel)
        engine_dir=work/'engine'
        engine_dir.mkdir()
        result=engine(audio,output_parent=engine_dir,cancel=cancel,progress=lambda n:progress(.04+.84*n),**options)
        stems=result['stems']
        if not stems or (result['frames'],result['sample_rate'],result['channels'])!=shape:
            raise ValueError('分轨结果与音源不匹配 / Separation result mismatch')
        staged=work/'complete'
        staged.mkdir()
        names={}
        for i,(key,wav) in enumerate(stems.items(),1):
            check_cancelled(cancel)
            dest=staged/(Path(wav).stem+'.'+target)
            if target=='mp3':transcode(wav,dest,target,cancel)
            else:os.rename(wav,dest)
            verify(dest,shape,target,cancel)
            names[key]=dest.name
            progress(.88+.11*i/len(stems))
        folder=publish(staged,source,parent,cancel)
    progress(1.)
    return dict(result,output_dir=str(folder),stems={k:str(folder/n) for k,n in names.items()},
                input_format=original,output_format=target)
