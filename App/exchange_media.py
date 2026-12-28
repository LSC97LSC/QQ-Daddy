"""ACE audio preparation and bounded verification of QQ Daddy's DAWproject exports."""
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from migration_in import need, num, label


def _wav(s, src, db, cache):
    """Preserve the source clock and offsets. Only decode or rescale a given source once."""
    import soundfile as sf
    import numpy as np
    from pt_aaf import scalar
    if (src,db) in cache:
        return cache[src,db]
    with sf.SoundFile(src) as f:
        need(f.channels in (1,2) and f.frames>0, '需要非空的单声道或立体声音频 · '+src.name)
        if db==0 and f.format in ('WAV','WAVEX') and src.suffix.lower() in ('.wav','.wave'):
            return src
        need(f.frames*f.channels*4 < 2**32-4096, '解码后的单个 WAV 超过容量，请分段 · '+src.name)
        dest=s.work/('Media-%05d.wav'%len(cache))
        gain=scalar(db)
        with sf.SoundFile(dest,'x',samplerate=f.samplerate,channels=f.channels,subtype='FLOAT') as out:
            for data in f.blocks(blocksize=65536,dtype='float32',always_2d=True):
                data*=gain
                need(np.isfinite(data).all(),'无效音频采样 · '+src.name)
                out.write(data)
            need(out.tell()==f.frames,'源素材解码长度不一致 · '+src.name)
    cache[src,db]=dest
    return dest


def ace_track(s,doc,t,i,solo,cache):
    from pt_aaf import media,scalar
    name=label(t.get('name'))
    clips=[c for c in t.get('patterns',[]) if c.get('enabled',True)]
    if not clips:return
    if t.get('mute') or (solo and not t.get('solo')):
        s.warn(name+' · 跳过静音或未参与独奏的音频轨。')
        return
    pan=num(t.get('pan',0))
    need(-10<=pan<=10,'声像值超出范围 · '+name)
    # DAWproject Clip has no universal gain field. Keep the highest effective gain
    # on the channel and print only the relative attenuation of quieter events.
    common=max(num(c.get('gain',0)) for c in clips)
    volume=scalar(common+num(t.get('gain',0))+num(doc.get('master',{}).get('gain',0)))
    for c in clips:
        need(c.get('timeUnit')=='sec','请先把非秒制音频渲染为 WAV · '+name)
        src=media(c['path'],s.path.parent)
        path=_wav(s,src,num(c.get('gain',0))-common,cache)
        if src!=path:s.warn(name+' · 已将音频解码或调整电平后内嵌为浮点 WAV。')
        off=num(c.get('clipPos',0))
        at=num(c['pos'])+off
        length=num(c['clipDur'] if 'clipDur' in c else c['dur'])
        if at<0:
            off-=at
            length+=at
            at=0
            s.warn(name+' · 已裁去工程零点前的音频。')
        if length<=0:continue
        previous=len(s.rows.get((i,'audio'),{}).get('events',[]))
        s.audio(i,name,path,at,off,length,c.get('name') or src.stem)
        track=s.rows.get((i,'audio'))
        need(track and len(track['events'])==previous+1,'无法加入音频 · '+src.name)
        track.update(exchange_pan=(pan+10)/20,exchange_volume=volume)
        event=track['events'][-1]
        for key,out in (('fadeIn','fade_in'),('fadeOut','fade_out')):
            fade=c.get(key) or {}
            event[out]=min(event['duration'],max(0,num(fade.get('length',0))))
            if event[out] and (fade.get('crossfade') or any((fade.get('shape') or {}).values())):
                s.warn(name+' · 特殊曲线和交叉关系无法精确重建，将按各片段的淡化时长近似处理。')


def prepare_fades(session,tracks,bake):
    """Render only affected events. Never modify a shared source or apply a fade twice."""
    import soundfile as sf
    import numpy as np
    from pt_aaf import fade_curve
    entries=[]
    for ti,track in enumerate(tracks):
        for ci,e in enumerate(track.get('events',[])):
            fi,fo=e['fade_in'],e['fade_out']
            if not (fi or fo):continue
            entries.append(dict(track_index=ti,clip_index=ci,name=e['name'],start=e['start'],
                                duration=e['duration'],source_offset=e['offset'],fade_in=fi,fade_out=fo))
            if not bake:continue
            target=session.work/('Fade-%05d.wav'%len(entries))
            with sf.SoundFile(e['path']) as src:
                sr=src.samplerate
                first=round(e['offset']*sr)
                count=min(round(e['duration']*sr),src.frames-first)
                need(count>0 and count*src.channels*4<2**32-4096,'淡化片段长度无效或超出 WAV 容量 · '+e['name'])
                spec=dict(n=count,fi=min(count,round(fi*sr)),fo=min(count,round(fo*sr)))
                need(spec['fi'] or spec['fo'],'淡化短于半个采样 · '+e['name'])
                src.seek(first)
                with sf.SoundFile(target,'x',samplerate=sr,channels=src.channels,subtype='FLOAT') as out:
                    for i in range(0,count,65536):
                        frames=min(count-i,65536)
                        data=src.read(frames,dtype='float32',always_2d=True)
                        need(len(data)==frames and np.isfinite(data).all(),'无法读取完整淡化片段 · '+e['name'])
                        data*=fade_curve(spec,i,frames)[:,None]
                        out.write(data)
                    need(out.tell()==count,'淡化后的 WAV 长度不符 · '+e['name'])
            e.update(path=str(target),offset=0.,fade_in=0.,fade_out=0.)
    return dict(mode='rendered' if bake else 'clip',unit='seconds',events=entries)


def verify_exchange(dest,tracks,bpm):
    """Only for the newly emitted local archive. Compare each shared payload once."""
    from logic_import import IMPORT_LIMIT
    def equal(actual,expected):
        need(abs(float(actual)-expected)<1e-6,'DAWproject 数值回读不符')
    with ZipFile(dest) as z:
        files=z.infolist()
        need(len(set(z.namelist()))==len(files),'DAWproject 归档条目重名')
        need(z.getinfo('project.xml').file_size<=64*1024**2 and z.getinfo('metadata.xml').file_size<=1024**2,
             'DAWproject 编排 XML 过大')
        root=ET.fromstring(z.read('project.xml'))
        need(ET.fromstring(z.read('metadata.xml')).tag=='MetaData','DAWproject 元数据无效')
        equal(root.find('Transport/Tempo').get('value'),bpm)
        lanes=root.findall('Arrangement/Lanes/Lanes')
        structure=root.findall('Structure/Track')
        need(len(lanes)==len(tracks) and len(structure)==len(tracks)+1,'DAWproject 轨道数量不符')
        media={}
        for i,(track,lane) in enumerate(zip(tracks,lanes)):
            channel=structure[i].find('Channel')
            clips=lane.findall('Clips/Clip')
            need(lane.get('track')==structure[i].get('id')==f'track{i}' and structure[i].get('name')==track['name'],
                 'DAWproject 轨道身份不符')
            if track['type']=='midi':
                notes=lane.findall('Clips/Clip/Notes/Note')
                need(len(clips)==1 and len(notes)==len(track['notes']),'DAWproject 音符计数不符')
                equal(clips[0].get('time'),0)
                # Large output files skip the external 512 MiB re-import.
                # Verify all emitted MIDI lanes here against the source plan.
                from collections import defaultdict
                expected_cc=defaultdict(list)
                for c in track.get('cc',()):
                    expected_cc[(str(c['channel']-1),str(c['controller']))].append(c)
                got_cc=[x for x in lane.findall('Points') if x.find('Target') is not None and x.find('Target').get('expression')=='channelController']
                need(len(got_cc)==len(expected_cc),'DAWproject CC 分组数量不符')
                for points in got_cc:
                    target=points.find('Target')
                    need(target is not None and target.get('expression')=='channelController' and
                         points.get('unit')=='normalized' and points.get('timeUnit')=='beats','DAWproject CC 目标不符')
                    rows=expected_cc.pop((target.get('channel'),target.get('controller')),None)
                    actual=points.findall('RealPoint')
                    need(rows is not None and len(rows)==len(actual),'DAWproject CC 点数或通道不符')
                    for c,x in zip(rows,actual):
                        equal(x.get('time'),c['start']*bpm/60)
                        equal(x.get('value'),c['value']/127)
                for n,x in zip(track['notes'],notes):
                    equal(x.get('channel'),n.get('channel',1)-1)
                    equal(x.get('key'),n['pitch'])
                    equal(x.get('time'),n['start']*bpm/60)
                    equal(x.get('duration'),n['duration']*bpm/60)
                    equal(x.get('vel'),n['velocity']/127)
                continue
            need(len(clips)==len(track['events']),'DAWproject 片段计数不符')
            if 'exchange_volume' in track:
                equal(channel.find('Volume').get('value'),track['exchange_volume'])
                equal(channel.find('Pan').get('value'),track['exchange_pan'])
            for e,c in zip(track['events'],clips):
                equal(c.get('time'),e['start']*bpm/60)
                equal(c.get('duration'),e['duration']*bpm/60)
                if 'exchange_volume' in track:
                    need(c.get('fadeTimeUnit')=='seconds','DAWproject 淡化单位不符')
                    equal(c.get('fadeInTime'),e['fade_in'])
                    equal(c.get('fadeOutTime'),e['fade_out'])
                first,last=c.findall('Warps/Warp')
                equal(first.get('contentTime'),e['offset'])
                equal(last.get('contentTime'),e['offset']+e['duration'])
                item=c.find('Warps/Audio/File')
                member=media.setdefault(e['path'],'Audio/source-%04d.wav'%(len(media)+1))
                need(item.get('path')==member and item.get('external')=='false','DAWproject 素材引用不符')
        need(set(z.namelist())=={'project.xml','metadata.xml',*media.values()},'DAWproject 归档清单不符')
        for path,member in media.items():
            with z.open(member) as audio, open(path,'rb') as original:
                while True:
                    data=audio.read(1<<20)
                    need(data==original.read(1<<20),'DAWproject WAV 内容不符')
                    if not data:break
        return dest.stat().st_size>IMPORT_LIMIT or sum(i.file_size for i in files)>IMPORT_LIMIT
