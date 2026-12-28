"""REAPER transfer metadata. Points retain their project time, not the plug-in's state."""
from collections import defaultdict
from math import isfinite
from xml.etree import ElementTree as E
from native_events import need

def bend(s,key,name,start,channel,value):
    s.size+=1
    need(s.size<=250000 and 0<=start<=86400 and 1<=channel<=16 and 0<=value<=16383,'Invalid pitch bend')
    s.track(key,name,'midi').setdefault('bends',[]).append(dict(start=start,channel=channel,value=value))

def mixer(t,volume=1.,pan=0.,muted=False):
    need(isfinite(volume) and 0<=volume<=64 and -1<=pan<=1,'Invalid mixer level')
    t.update(volume=volume,pan=pan,muted=bool(muted),exchange_volume=volume,exchange_pan=(pan+1)/2)

def rpp_metadata(session,data):
    from reaper_project import Document
    doc=Document(data)
    levels={}
    points=defaultdict(list)
    enabled=set()
    for r in doc.idx.rows.values():
        v=r.values
        if r.kind=='track':levels[r.track]=v
        if r.kind=='automation_lane' and v['active']:enabled.add((r.track,v['lane']))
        if r.kind=='automation' and (r.track,v['lane']) in enabled:
            if v['lane'] not in ('volume','pan') or v['shape'] not in (0,1):
                session.warn('复杂自动化和曲线形状未转换。')
                continue
            points[r.track].append({k:v[k] for k in ('lane','seconds','value','shape')})
    for (i,kind),t in session.rows.items():
        key='track-'+str(i)
        v=levels.get(key,{})
        mixer(t,v.get('volume',1.),v.get('pan',0.),v.get('mute'))
        if points[key]:t['automation']=points[key]
    if doc.idx.gaps:session.warn('RPP 有未支持的片段或效果器。请检查原工程中的循环、共享或复杂控制点。')

def emit(lane,t,beat,i):
    groups=defaultdict(list)
    for b in t.get('bends',()):groups['bend',b['channel']].append(b)
    for v in t.get('automation',()):groups[v['lane'],None].append(v)
    for (k,ch),pts in groups.items():
        group=E.SubElement(lane,'Points',unit='linear' if k=='volume' else 'normalized',timeUnit='beats')
        if ch:E.SubElement(group,'Target',expression='pitchBend',channel=str(ch-1))
        else:E.SubElement(group,'Target',parameter=k+str(i))
        for p in pts:
            value=p['value']
            if ch:value=(value-8192)/8192
            if k=='pan':value=(value+1)/2
            E.SubElement(group,'RealPoint',time=beat(p['start'] if ch else p['seconds']),value=str(value),
                         interpolation='hold' if ch or p['shape']==1 else 'linear')

def exchange(session,project,sec):
    root=E.parse(project.extract_dir/'project.xml').getroot()
    channels={t.get('id'):t.find('Channel') for t in root.findall('Structure/Track')}
    lanes={n.get('track'):n for n in root.findall('Arrangement//Lanes') if n.get('track')}
    for i,t in enumerate(project.tracks):
        channel=channels.get(t.id)
        lane=lanes.get(t.id)
        if channel is None or lane is None:continue
        refs={c.get('id'):c.tag.lower() for c in channel if c.tag in ('Volume','Pan') and c.get('id')}
        automation=[]
        for group in lane.findall('Points'):
            target=group.find('Target')
            if target is None:continue
            pitch=target.get('expression')=='pitchBend'
            k=refs.get(target.get('parameter'))
            if not pitch and not k:continue
            if (group.get('timeUnit',lane.get('timeUnit','beats'))!='beats' or target.get('key') is not None
                or group.get('unit')!=('linear' if k=='volume' else 'normalized')):
                session.warn('暂不转换非拍点、逐音或未知单位的自动化。')
                continue
            for pt in group.findall('RealPoint'):
                when=sec(float(pt.attrib['time']))
                v=float(pt.attrib['value'])
                need(0<=when<=86400 and isfinite(v),'Invalid automation point')
                if pitch:
                    need(-1<=v<=1,'Invalid normalized bend')
                    bend(session,i,t.name,when,int(target.get('channel',0))+1,min(16383,round(v*8192)+8192))
                else:
                    if k=='pan':v=v*2-1
                    need((-1<=v<=1 if k=='pan' else 0<=v<=16),'Invalid volume or pan')
                    automation.append(dict(lane=k,seconds=when,value=v,shape=int(pt.get('interpolation')=='hold')))
        clip_nodes=lane.findall('Clips/Clip')
        for kind in ('midi','audio'):
            track=session.rows.get((i,kind))
            if track is None:continue
            mixer(track,1 if t.volume is None else t.volume,0 if t.pan is None else t.pan*2-1,t.mute)
            track['automation']=automation
            if kind=='audio' and len(clip_nodes)==len(track['events']):
                for c,e in zip(clip_nodes,track['events']):
                    e['enabled']=c.get('enabled','true')!='false'
                    gain=c.find('Gain')
                    if gain is not None and gain.get('unit')=='linear':e['item_gain']=float(gain.get('value',1))

def verify(expected,actual,delta):
    for kind in ('midi','audio'):
        rows=[t for t in expected if t['type']==kind]
        got=[t for t in actual if t['type']==kind]
        need(len(rows)==len(got),'RPP track count changed')
        for t,a in zip(rows,got):
            if kind=='midi':
                for key,fields in (('notes',('channel','pitch','velocity')),('bends',('channel','value'))):
                    def sig(obj):
                        return sorted((tuple(n.get(f,1) for f in fields),n['start']) for n in obj.get(key,()))
                    x,y=sig(t),sig(a)
                    need(len(x)==len(y) and all(k==m and abs(l-n)<=delta for (k,l),(m,n) in zip(x,y)),
                         'MIDI note channels, velocity or bends changed')
            if 'volume' in t and 'volume' in a:
                need(abs(t['volume']-a['volume'])<.0001 and abs(t['pan']-a['pan'])<.0001 and
                     t['muted']==a['muted'],'RPP mixer mismatch')
                def env(track):return sorted((x['lane'],x['shape'],x['seconds'],x['value']) for x in track.get('automation',()))
                x,y=env(t),env(a)
                need(len(x)==len(y) and all(k[:2]==m[:2] and abs(k[2]-m[2])<delta and abs(k[3]-m[3])<.0001
                                           for k,m in zip(x,y)),'Volume or pan automation mismatch')
                for e,f in zip(t.get('events',()),a.get('events',())):
                    need(e.get('enabled',True)==f.get('enabled',True) and
                         all(abs(e.get(k,v)-f.get(k,v))<.0001 for k,v in [('fade_in',0),('fade_out',0),('item_gain',1)]),
                         'Audio clip level or fades changed')

def gain_audio(tracks,directory,warn):
    import soundfile as sf
    import numpy as np
    for i,t in enumerate(tracks):
        for j,e in enumerate(t.get('events',())):
            gain=e.get('item_gain',1.)
            if gain==1:continue
            warn('REAPER 片段增益已写入独立浮点 WAV，淡化保留为可编辑时长。')
            new=directory/('clip-%s-%s.wav'%(i,j))
            with sf.SoundFile(e['path']) as src:
                frames=round(src.samplerate*e['duration'])
                src.seek(round(src.samplerate*e['offset']))
                with sf.SoundFile(str(new),'x',samplerate=src.samplerate,channels=src.channels,subtype='FLOAT') as dest:
                    while frames:
                        block=src.read(min(32768,frames),dtype='float32')*gain
                        need(len(block) and np.isfinite(block).all(),'Clip gain or audio range invalid')
                        dest.write(block)
                        frames-=len(block)
            e.update(path=str(new),offset=0.,item_gain=1.)
