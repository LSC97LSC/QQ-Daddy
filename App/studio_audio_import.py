"""Native SONG audio import. Replace only independent placeholders on matched tracks."""
import math
import uuid
from pathlib import Path
from xml.sax.saxutils import quoteattr
from studio_write import require
from studio_xml import SONG, POOL, OPEN

def span(raw,pos,kind):
    m=OPEN.match(raw,pos)
    require(m and m[0].startswith(b'<'+kind+b' '),'Unexpected template element')
    if m[0].endswith(b'/>'):return m[0]
    close=b'</'+kind+b'>'
    end=raw.find(close,m.end())
    require(end>=0 and end-pos<65536 and b'<'+kind+b' ' not in raw[m.end():end],'Complex placeholder')
    return raw[pos:end+len(close)]

def sample(e,dest):
    import soundfile as sf
    import numpy as np
    gain=e.get('item_gain',1.)
    require(0<=gain<=16 and e.get('enabled',True),'请先移除禁用的片段或整理增益。')
    peak=0.
    with sf.SoundFile(e['path']) as src:
        rate=src.samplerate
        start=round(e['offset']*rate)
        count=round(e['duration']*rate)
        require(0<count<=min(src.frames-start,rate*86400) and src.channels in (1,2),'素材区间或声道数无效。')
        depth=16 if src.subtype=='PCM_16' and gain==1 else 24
        src.seek(start)
        with sf.SoundFile(str(dest),'x',rate,src.channels,subtype='PCM_'+str(depth)) as out:
            left=count
            while left:
                block=src.read(min(65536,left),dtype='float64')*gain
                require(len(block) and np.isfinite(block).all(),'截取音频失败。')
                peak=max(peak,float(np.max(np.abs(block))))
                require(peak<=1,'片段电平超过 PCM 范围。已停止，避免削波。')
                out.write(block)
                left-=len(block)
        src.seek(start)
        with sf.SoundFile(str(dest)) as check:
            require((check.frames,check.channels,check.samplerate)==(count,src.channels,rate),'WAV metadata mismatch')
            for block in check.blocks(blocksize=65536,dtype='float64'):
                require(np.allclose(block,src.read(len(block))*gain,rtol=0,atol=2**(1-depth)+1e-10),'WAV samples mismatch')
        return rate,count,src.channels,depth,peak

def prepare(idx,tracks,folder,bpm):
    layout=idx.song_layout
    bytrack=layout.audio_tracks
    require(len(tracks)==len(bytrack),f'源工程有 {len(tracks)} 条音频轨，模板有 {len(bytrack)} 条含音频的轨道。每条放一个独立 WAV 占位。')
    require(0<sum(len(t['events']) for t in tracks)<=4096,'Expected 1..4096 audio events')
    media=folder/'Media'
    media.mkdir()
    plan=[]
    metadata={}
    for i,((tid,rows),t) in enumerate(zip(bytrack.items(),tracks),1):
        require(len(rows)==1 and tid in layout.mutes and rows[0].setters and tid not in layout.unsafe_tracks,
                '每条音频轨请只放一个未切割、未共享的普通占位 WAV。')
        row=rows[0]
        old=row.values['clipID']
        require(old in layout.pool_pos and len(layout.urls[old])==1 and len(layout.formats[old])==1,
                '无法确认模板的 WAV 引用。')
        if bool(t.get('muted'))!=idx.rows[tid].values.get('muted'):metadata[tid]={'muted':bool(t.get('muted'))}
        clips=[]
        stop=0.
        for j,e in enumerate(t['events'],1):
            wav=media/f'Track-{i:03d}-{j:04d}.wav'
            rate,count,channels,depth,peak=sample(e,wav)
            require(channels==row.values['source_channels'],'模板 WAV 的声道数与输入不同，请使用相同声道数的占位文件。')
            start=e['start']
            fi,fo=e.get('fade_in',0.),e.get('fade_out',0.)
            duration=count/rate
            require(start>=stop-1e-7 and min(fi,fo)>=0 and fi+fo<=duration+1e-7,
                    '同轨有重叠音频或淡化超长，请先分轨或缩短淡化。')
            stop=start+duration
            key=old if j==1 else '{'+str(uuid.uuid4()).upper()+'}'
            clips.append(dict(key=key,start=start,length=duration,fi=fi,fo=fo,wav=wav,rate=rate,
                              frames=count,channels=channels,depth=depth,peak=peak,name=e['name']))
        plan.append(dict(tid=tid,placeholder=row.id,old=old,clips=clips))
    return plan,metadata

def apply(z,members,layout,plan,bpm):
    original={k:z.read(k) for k in (SONG,POOL)}
    for item in plan:
        old=item['old']
        events=[]
        clips=[]
        for c in item['clips']:
            key=quoteattr(c['key'])
            title=quoteattr(c['name'])
            url=quoteattr('Media/'+c['wav'].name)
            events.append((f'<AudioEvent clipID={key} start="{c["start"]*bpm/60:.17g}" length="{c["length"]*bpm/60:.17g}" '
                           f'timeFormat="2" name={title} speed="1" transpose="0" tune="0" normalize="0" modification="0">'
                           f'<Attributes x:id="volumeCurve" fadeIn.length="{c["fi"]:.17g}" fadeOut.length="{c["fo"]:.17g}"/>'
                           '</AudioEvent>').encode())
            clips.append((f'<AudioClip mediaID={key} useCount="1" peak="{c["peak"]:.17g}"><Url x:id="path" type="1" url={url}/>'
                          f'<AudioTempoMap x:id="tempoMap" tempoApproved="0"><AudioTempoMapSegment offset="0" tempo="{60/bpm:.17g}"/></AudioTempoMap>'
                          f'<Attributes x:id="format" frameCount="{c["frames"]}" sampleRate="{c["rate"]}" numChannels="{c["channels"]}" bitDepth="{c["depth"]}"/>'
                          '<List x:id="modifications"><AudioModification id="0"><List x:id="propertySets">'
                          '<AudioBendProperties threshold="0.2" visible="0"/><AudioChordProperties tuningFrequency="440"/>'
                          '</List></AudioModification></List></AudioClip>').encode())
        for k,tag,pos,values in [(SONG,b'AudioEvent',layout.nodes[item['placeholder']],events),
                                 (POOL,b'AudioClip',layout.pool_pos[old],clips)]:
            raw=members.get(k,original[k])
            block=span(original[k],pos,tag)
            require(raw.count(block)==1,'Cannot identify an independent placeholder')
            members[k]=raw.replace(block,b'\n'.join(values),1)

def verify(back,plan,folder):
    from studio_media import local_wave
    layout=back.song_layout
    require(len(layout.audio)==sum(len(i['clips']) for i in plan),'Unexpected SONG audio event count')
    for item in plan:
        rows=layout.audio_tracks[item['tid']]
        require(len(rows)==len(item['clips']),'Wrong track assignment')
        for row,c in zip(rows,item['clips']):
            v=row.values
            require(row.setters and v['clipID']==c['key'] and v.get('name')==c['name'] and
                    local_wave(folder,layout.urls[c['key']][0])==c['wav'] and
                    all(math.isclose(v[k],c[field],abs_tol=1e-7) for k,field in
                        [('start_seconds','start'),('duration_seconds','length'),('fade_in_seconds','fi'),('fade_out_seconds','fo')]),
                    'SONG WAV link, position or fade mismatch')
