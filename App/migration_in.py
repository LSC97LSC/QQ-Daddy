"""Adapters for the cross-format trial. Track identities are independent of display names."""
from pathlib import Path
from collections import defaultdict
from bisect import bisect_right
import math
import re
import xml.etree.ElementTree as ET
from native_events import need

INPUTS={
    '.acep':'ACE Studio', '.cpr':'Cubase', '.npr':'Nuendo', '.xml':'Steinberg',
    '.dawproject':'DAWproject', '.mid':'MIDI', '.midi':'MIDI', '.logicx':'Logic Pro',
    '.song':'Studio One / Fender Studio Pro', '.bwproject':'Bitwig Studio', '.als':'Ableton Live',
    '.flp':'FL Studio', '.rpp':'REAPER', '.mmp':'LMMS', '.mmpz':'LMMS', '.ardour':'Ardour',
    '.wav':'WAV', '.aaf':'Pro Tools / AAF', '.ptx':'Pro Tools 12'}
OUTPUTS=('npr','cpr','xml','acep','dawproject','logicx','flp','rpp','mid','mmp','mmpz','aaf','ptx','song','als')
PTX_AUDIO_INPUTS={'.acep','.wav','.cpr','.npr','.xml','.dawproject','.rpp','.als','.flp','.ardour','.mmp','.mmpz','.aaf'}

def fmt(p):
    return 'mid' if p.suffix.lower()=='.midi' else p.suffix[1:].lower()

def outputs(suffix):
    allowed=OUTPUTS if suffix in PTX_AUDIO_INPUTS else tuple(x for x in OUTPUTS if x!='ptx')
    if suffix not in ('.mid','.midi','.cpr','.npr','.rpp','.dawproject','.wav','.acep'):
        allowed=tuple(x for x in allowed if x!='song')
    if suffix not in ('.mid','.midi','.wav','.acep','.rpp','.dawproject','.song','.cpr','.npr'):
        allowed=tuple(x for x in allowed if x!='als')
    if suffix in ('.ptx','.aaf'):return tuple(x for x in allowed if x not in ('mid','mmp','mmpz','aaf'))
    if suffix not in ('.acep','.wav'):
        return tuple(f for f in allowed if f not in ('aaf','mid' if suffix=='.midi' else suffix[1:])) if suffix in INPUTS else ()
    return tuple(f for f in allowed if f!=('mid' if suffix=='.midi' else suffix[1:])) if suffix in INPUTS else ()

def label(s):
    return re.sub(r'[\x00-\x1f\x7f]+',' ',str(s or 'Track')).strip()[:90] or 'Track'

def num(x):
    v=float(x)
    need(math.isfinite(v),'Invalid time or parameter')
    return v

def velocity(v):
    v=num(v if v is not None else 1.)
    return round(v*127) if v<=1 else round(v)

def clock(points,ppq):
    d={0:120.}
    for t,v in points:
        if t>=0 and 1<=v<=1000:d[t]=v
    ticks=sorted(d)
    sec=[0.]
    for a,b in zip(ticks,ticks[1:]):sec.append(sec[-1]+(b-a)*60/d[a]/ppq)
    def seconds(t):
        i=max(0,bisect_right(ticks,t)-1)
        return sec[i]+(t-ticks[i])*60/d[ticks[i]]/ppq
    return d[0],seconds

class Session:
    def __init__(self,path,work):
        self.path,self.work=path,work
        self.bpm=120.
        self.rows={}
        self.warnings=[]
        self.size=0
        self.with_cc=False
        self.rich=False
        self.logic_controls=False
        self.skipped_cc=0
        self.media={}
    def warn(self,msg):
        if len(self.warnings)<150 and msg not in self.warnings:self.warnings.append(str(msg))
    def track(self,key,name,kind):
        need(len(self.rows)<4096 or (key,kind) in self.rows,'Too many tracks')
        return self.rows.setdefault((key,kind),dict(type=kind,name=label(name),**({'notes':[]} if kind=='midi' else {'events':[]})))
    def control(self,key,name,start,controller,value,channel):
        self.size+=1
        need(self.size<=250000,'超过 25 万个 MIDI 事件，建议分段。')
        need(0<=num(start)<=86400 and 0<=controller<=127 and 0<=value<=127 and 1<=channel<=16,
             'Invalid CC event')
        self.track(key,name,'midi').setdefault('cc',[]).append(dict(start=start,channel=channel,controller=controller,value=value))

    def note(self,key,name,start,duration,pitch,vel,channel=1):
        start,duration=num(start),num(duration)
        pitch=int(pitch)
        if not (0<=start<=86400 and .0001<=duration<=86400 and 0<=pitch<128 and vel>0):
            self.warn('跳过范围外、零时长或无力度音符。')
            return
        self.size+=1
        need(self.size<=250000,'超过 25 万个音符，建议分段。')
        self.track(key,name,'midi')['notes'].append(dict(start=start,duration=duration,pitch=pitch,velocity=max(1,min(127,round(vel)))))
        if self.with_cc:
            need(1<=channel<=16,'Invalid note channel')
            self.track(key,name,'midi')['notes'][-1]['channel']=channel
    def audio(self,key,name,path,start,off,duration,title=None):
        import soundfile as sf
        path=Path(path)
        if not path.is_absolute():path=self.path.parent/path
        if path.as_posix().startswith('//') or path.suffix.lower() not in ('.wav','.wave') or path.is_symlink():
            self.warn('已跳过非本机 WAV 或不支持的媒体。')
            return
        try:
            path=path.resolve(strict=True)
            if path.as_posix().startswith('//'):raise ValueError()
            if path not in self.media:self.media[path]=sf.info(str(path))
            info=self.media[path]
            need(info.channels in (1,2) and info.format in ('WAV','WAVEX'),'Unsupported WAV')
        except (RuntimeError,OSError,ValueError):
            self.warn('缺失或不支持的 WAV · '+label(path.name))
            return
        start,off,duration=num(start),num(off),num(duration)
        length=min(duration,info.duration-off)
        if off<0 or length<=0 or start<0 or start>86400:
            self.warn('已跳过媒体范围外的片段。')
            return
        if duration-length>.0001:self.warn('超出素材尾端的音频已裁短。')
        self.track(key,name,'audio')['events'].append(dict(name=label(title or path.stem),path=str(path),start=start,offset=off,duration=length))
        return self.track(key,name,'audio')['events'][-1]
    def timing(self,points,ppq):
        pairs=list(points)
        self.bpm,fn=clock(pairs,ppq)
        if len(pairs)>1:self.warn('多段速度按时间换算为固定拍速，拍号按 4/4 写入。')
        return fn
    def read(self):
        p=self.path
        ext=fmt(p)
        cc_formats=('mid','dawproject','cpr','npr','rpp')
        self.with_cc=ext in cc_formats and (getattr(self,'target',None) in cc_formats or self.with_cc or getattr(self,'inspect_only',False))
        if ext in ('cpr','npr') and getattr(self,'target',None)=='logicx':
            self.logic_controls=self.with_cc=True
        self.rich=self.rich or (self.with_cc and ('rpp' in (ext,getattr(self,'target',None)) or getattr(self,'target',None)=='song'))
        need(p.suffix.lower() in INPUTS,'未支持的源文件格式。')
        if ext in ('cpr','npr','xml'):self.steinberg()
        elif ext=='ptx':
            from ptx_audio import load
            load(self)
            if getattr(self,'inspect_only',False):return self
        elif ext=='aaf':
            from pt_aaf_read import read_aaf
            read_aaf(self)
        elif ext=='acep':self.ace()
        elif ext=='mid':self.midi(p)
        elif ext=='logicx':self.logic()
        elif ext=='dawproject':self.exchange()
        elif ext in ('song','bwproject'):self.sessions()
        elif ext=='als':
            from live_transfer import read_session
            read_session(self)
            if getattr(self,'inspect_only',False):return self
        elif ext=='wav':self.audio('a',p.stem,p,0,0,__import__('soundfile').info(str(p)).duration)
        else:self.other(ext)
        need(self.rows,'未找到可迁徙的有效 MIDI 音符或本机 WAV 片段。请检查源文件和媒体，或导出含媒体的 DAWproject。')
        if not 20<=self.bpm<=360:
            self.bpm=120.
            self.warn('速度超出范围，已按秒保留位置，目标速度使用 120 BPM。')
        for t in self.rows.values():
            t.get('notes',t.get('events')).sort(key=lambda n:n['start'])
            if 'cc' in t:t['cc'].sort(key=lambda c:c['start'])
        return self

    def steinberg(self):
        if self.path.suffix.lower()=='.xml':
            from archive_reader import Archive
            arc=Archive(self.path,False,True)
            tracks=arc.tracks
            self.bpm=arc.bpm
            for message in arc.warnings:self.warn(message)
        else:
            from ace_conductor import Conductor
            from native_inventory import read_project_timing
            from native_events import read_native_events,materialize_native_media,pattern_losses
            meta=read_project_timing(self.path,include_map=True)
            self.bpm=meta['bpm']
            c=Conductor(meta)
            if getattr(self,'target',None)=='logicx' and all(x=='step' or c.rows[j][0]==c.rows[j+1][0] for j,x in enumerate(c.kinds)) and all(20<=round(60/x[0],4)<=300 for x in c.rows):
                self.logic_clock=(c,meta['meter_rows'])
                self.bpm=round(60/c.rows[0][0],4)
            elif len(c.rows)>1:self.warn('已按源工程速度图换算绝对时间，目标使用首段拍速。')
            tracks,warnings=read_native_events(self.path,clock=c,with_cc=self.with_cc,with_bends=self.rich or self.logic_controls or getattr(self,'inspect_only',False))
            if self.rich:
                from native_mixer import read_native_mixer
                channels,issues,_=read_native_mixer(self.path,static_only=True)
                mix={x['_native_index']:x for x in channels}
                if issues:self.warn('仅迁移已确认的静态混音值。原生通道的自动化、路由与插件需人工核对。')
            self.pattern_losses=pattern_losses(tracks)
            for msg in warnings:self.warn(msg)
            if any(e.get('_native_segments') for t in tracks for e in t['events']):
                materialize_native_media(tracks,self.work/'Edits')
        for i,t in enumerate(tracks):
            for e in t['events']:
                if not e.get('enabled',True) and not (self.rich and t['type']=='audio'):
                    self.warn('已跳过禁用片段。')
                    continue
                if t['type']=='midi':
                    for n in e['notes']:
                        a=e['start_tick']+n['pos']
                        self.note(i,t['name'],c.time(a),c.time(a+n['dur'])-c.time(a),n['pitch'],n['velocity'],n.get('channel',1))
                    for x in e.get('cc',()):
                        self.control(i,t['name'],c.time(e['start_tick']+x['pos']),x['controller'],x['value'],x['channel'])
                    for x in e.get('bends',()):
                        from rpp_transfer import bend
                        bend(self,i,t['name'],c.time(e['start_tick']+x['pos']),x['channel'],x['value'])
                elif t['type']=='audio':
                    clip=self.audio(i,t['name'],e['path'],e['start'],e['offset'],e['duration'],e.get('name'))
                    if self.rich and clip:
                        from rpp_transfer import mixer
                        m=mix.get(t['_native_index'],{})
                        mixer(self.track(i,t['name'],'audio'),10**(m.get('gain',0)/20),m.get('pan',0)/10,m.get('mute'))
                        clip.update(fade_in=e['fade_in']['length'],fade_out=e['fade_out']['length'],
                                    item_gain=10**(e['gain']/20),enabled=e.get('enabled',True))
                else:self.warn('通用迁徙未写入视频、标记或其他特殊轨。')
    def ace(self):
        from ace_file import load_project
        project,_=load_project(self.path)
        sec=self.timing(((num(k['position']),num(k['bpm'])) for k in project['tempos']),480)
        if any(v.get('bend') for v in project['tempos']):self.warn('渐变速度按分段拍速近似。')
        exchange=getattr(self,'target',None)=='dawproject'
        if exchange:
            from exchange_media import ace_track
            solo=any(t.get('solo') and t.get('patterns') for t in project['tracks'])
            cache={}
        for i,t in enumerate(project['tracks']):
            name=t.get('name')
            if exchange and t['type']=='audio':
                ace_track(self,project,t,i,solo,cache)
                continue
            for clip in t.get('patterns',[]):
                if not clip.get('enabled',True):continue
                pos=num(clip['pos'])
                offset=num(clip.get('clipPos',0))
                length=num(clip['clipDur'] if 'clipDur' in clip else clip['dur'])
                if t['type']=='audio' and clip.get('timeUnit')=='sec':
                    event=self.audio(i,name,clip['path'],pos+offset,offset,length,clip.get('name'))
                    if event and getattr(self,'target',None)=='song':
                        for f,k in [('fadeIn','fade_in'),('fadeOut','fade_out')]:
                            v=clip.get(f,0)
                            if isinstance(v,(int,float)):event[k]=max(0,v)
                elif clip.get('notes') and clip.get('timeUnit','tick')=='tick':
                    for n in clip['notes']:
                        a=max(offset,num(n['pos']))
                        b=min(offset+length,num(n['pos'])+num(n['dur']))
                        if b>a:self.note(i,name,sec(pos+a),sec(pos+b)-sec(pos+a),n['pitch'],n.get('velocity',95))
                else:self.warn('部分 ACE 歌声、合成或特殊片段没有可直接迁徙的音符或 WAV。')
    def midi(self,path,base=0,key=None,name=None):
        import parameter_midi
        idx=parameter_midi.read(path)
        points=[(r.tick,r.values['bpm']) for r in idx.rows.values() if r.kind=='tempo']
        sec=self.timing(points,idx.ppq) if key is None else clock(points,idx.ppq)[1]
        for r in idx.rows.values():
            if self.rich and r.kind=='pitch_bend':
                from rpp_transfer import bend
                bend(self,(key,r.id.split('/')[0]),name or r.track,base+r.second,r.values['channel'],r.values['bend']+8192)
            if self.with_cc and r.kind=='cc':
                v=r.values
                self.control((key,r.id.split('/')[0]),name or r.track,base+r.second,v['controller'],v['value'],v['channel'])
            if r.kind!='note':continue
            v=r.values
            if 'end_tick' not in v:
                self.warn('跳过未配对或时长有歧义的 MIDI 音符。')
                continue
            self.note((key,r.id.split('/')[0]),name or r.track,base+r.second,sec(v['end_tick'])-r.second,v['pitch'],v['velocity'],v['channel'])
    def logic(self):
        import logic_project as logic
        sess=logic.Session(logic.main_data(self.path),self.path)
        if sess.arrangement:
            from logic_arrangement import exchange
            return exchange(self,sess.arrangement)
        tempi=sess.pd.get_tempo_map() if sess.known else []
        meters=sess.pd.get_meter_map() if sess.known else []
        keep=(getattr(self,'target',None) in ('cpr','npr') and tempi and meters and tempi[0][0]==meters[0][0]==0
              and all(t%2==0 for t,_,_ in meters) and all(20<=v<=360 for _,v in tempi))
        if keep:
            self.bpm,sec=clock(tempi,logic.PPQ)
            self.from_logic=([(t/2,v) for t,v in tempi],[(t//2,n,d) for t,n,d in meters])
        else:
            sec=self.timing(((r['values']['start_tick'],r['values']['bpm']) for r in sess.rows.values() if r['kind']=='tempo'),logic.PPQ)
        native=getattr(self,'target',None) in ('cpr','npr')
        if native:
            need(not getattr(sess,'incomplete_midi',False),'Logic 中有未识别的 MIDI 片段，已停止写入以防漏轨。')
            self.logic_controls=self.with_cc=bool(keep)
        elif getattr(self,'inspect_only',False):
            self.with_cc=True
        for r in sess.rows.values():
            k=r['kind']
            if k not in ('note','cc','pitch_bend'):continue
            v=r['values']
            tid,name=r['track_id'],r['track']
            a,ch=v['start_tick'],v.get('channel',1)
            dur=v.get('duration_ticks',0)/2
            if k=='note':
                x,y=v['pitch'],v['velocity']
                self.note(tid,name,sec(a),sec(a+v['duration_ticks'])-sec(a),x,y,ch)
            elif not self.with_cc:
                need(not native,'无法可靠转换当前 Logic 速度图及 MIDI 控制点。')
                self.warn('此目标未写入 Logic 的 MIDI 控制点。')
                continue
            elif k=='cc':
                x,y=v['controller'],v['value']
                self.control(tid,name,sec(a),x,y,ch)
            else:
                from rpp_transfer import bend
                value=v['bend']+8192
                x,y=value&127,value>>7
                bend(self,tid,name,sec(a),ch,value)
            if keep:
                t=self.track(tid,name,'midi')
                region=sess.rows[r['region_id']]['values']
                parts=t.setdefault('by_id',{})
                part=parts.setdefault(r['region_id'],dict(name=region['name'],start=region['start_tick']/2,
                                                          span=region['duration_ticks']/2,events=[]))
                start=a/2-part['start']
                need(start>=0,'Ambiguous Logic event offset')
                part['span']=max(part['span'],start+dur)
                part['events'].append((start,k,ch-1,x,y,dur))
        if keep:
            for t in self.rows.values():
                t['parts']=sorted(t.pop('by_id').values(),key=lambda v:v['start'])
        if any(r['kind']=='audio_region' for r in sess.rows.values()):
            if sess.known:
                from logic_arrangement import read_audio
                read_audio(self,sess,sec)
            else:self.warn('Logic 音频区只读到位置，未导出媒体。')
        for msg in sess.warnings:self.warn(msg)
    def exchange(self):
        import logic_import as li
        from convert_project import sha
        project=li.unpack(self.path,self.work,sha(self.path))
        tr=project.transport
        self.bpm=tr.tempo
        from daw2logic.time import build_time_map,beats_to_tick
        tm=build_time_map(tr)
        def sec(b):return tm.tick_to_seconds(beats_to_tick(b,tm))
        if len(tr.tempo_map)>1:self.warn('已按 DAWproject 速度图换算为秒，输出使用首段速度。')
        for msg in project.warnings:
            if not (self.with_cc and msg=='MIDI channels are not reproduced individually.'):self.warn(msg)
        if self.with_cc:
            from migration_cc import exchange_lanes
            controls=exchange_lanes(self,project,sec)
        for i,t in enumerate(project.tracks):
            if self.with_cc:
                for values in controls.get(i,()):self.control(i,t.name,*values)
            for c in t.midi_clips:
                for n in c.notes:
                    a=max(0,n.time-c.play_start)
                    b=min(c.duration,n.time-c.play_start+n.duration)
                    if b>a:self.note(i,t.name,sec(c.start+a),sec(c.start+b)-sec(c.start+a),n.pitch,velocity(n.velocity),n.channel+1)
            for c in t.audio_clips:
                begin,end=li.content_range_seconds(c)
                dur=sec(c.start+c.duration)-sec(c.start)
                if abs(end-begin-dur)>.001:self.warn('伸缩音频按原速截取，未重建 Warp。')
                clip=self.audio(i,t.name,project.extract_dir/li.member(c.path),sec(c.start),begin,min(dur,end-begin),c.name)
                if self.rich and clip:
                    def fade(v,tail):
                        if not v:return 0.
                        if c.fade_time_unit=='seconds':return v
                        e=c.start+c.duration
                        return sec(e)-sec(e-v) if tail else sec(c.start+v)-sec(c.start)
                    clip.update(fade_in=fade(c.fade_in,False),fade_out=fade(c.fade_out,True))
        if self.rich:
            from rpp_transfer import exchange
            exchange(self,project,sec)
    def sessions(self):
        from native_session_read import inspect
        idx,_=inspect(self.path)
        bw=fmt(self.path)=='bwproject'
        tempos=[r.values['bpm'] for r in idx.rows.values() if r.kind=='tempo' and 'bpm' in r.values]
        if tempos:self.bpm=num(tempos[0])
        else:self.warn('没有可识别的初始速度，使用 120 BPM。')
        if bw:self.warn('原生试读只迁徙可定位的编排音符，使用首段速度，不展开循环、场景或设备。')
        else:self.warn('SONG 读取可定位的音符，使用首段速度，不重建乐器轨静音、循环、场景或设备。')
        for r in idx.rows.values():
            if r.kind!='note':continue
            key=r.id.split('/row' if bw else '/note')[0]
            if key not in idx.rows:continue
            c=idx.rows[key].values
            n=r.values
            if bw:
                if c.get('muted') or n.get('muted'):continue
                pos=c.get('start_beats',0)
                start=n.get('content_start_beats',0)
                length=n.get('length_beats',0)
                span=c.get('length_beats')
            else:
                if str(n.get('timeFormat'))!='2' or str(c.get('timeFormat'))!='2':
                    self.warn('跳过未确认时间单位的 Studio One 音符。')
                    continue
                pos=c.get('start',0)
                start=num(n.get('content_start',0))-num(c.get('offset',0))
                length=n.get('length',0)
                span=c.get('length')
            a=max(0,num(start))
            b=min(num(span) if span else 1e9,num(start)+num(length))
            if b>a:self.note(key.split('/clip')[0],r.track,(num(pos)+a)*60/self.bpm,(b-a)*60/self.bpm,
                             int(n['pitch'])+int(float(c.get('transpose',0))),velocity(n.get('velocity')))
        if not bw and idx.song_layout.audio:
            from studio_media import transfer_audio
            transfer_audio(self,idx)

    def other(self,ext):
        from portable_projects import read_document
        with self.path.open('rb') as f:data=read_document(f,self.path.suffix.lower())
        if ext=='flp':
            from fl_project import import_tracks
            return import_tracks(self,data)
        if ext=='rpp':return self.rpp(data)
        data=data.replace(b'<!DOCTYPE lmms-project>',b'')
        need(b'<!entity' not in data.lower() and b'\x00' not in data[:96],'Unsupported XML')
        root=ET.fromstring(data)
        if ext in ('mmp','mmpz'):
            need(root.tag=='lmms-project' and root.find('head') is not None,'Invalid LMMS project')
            self.bpm=num(root.find('head').get('bpm',140))
            scale=60/self.bpm/48
            for i,t in enumerate(root.findall('./song/trackcontainer/track')):
                if t.get('muted')=='1':continue
                for c in t.findall('pattern')+t.findall('midiclip'):
                    if c.get('muted')=='1':continue
                    for n in c.findall('note'):
                        length=num(n.get('len',0))
                        if length<0:
                            length=12
                            self.warn('LMMS 步进音符按十六分音符转写。')
                        self.note(i,t.get('name'),(num(c.get('pos',0))+num(n.get('pos',0)))*scale,length*scale,
                                  int(n.get('key',57))+12,num(n.get('vol',100))*1.27)
                for c in t.findall('sampletco')+t.findall('sampleclip'):
                    if c.get('src'):self.audio(i,t.get('name'),c.get('src'),num(c.get('pos',0))*scale,0,num(c.get('len',0))*scale)
            self.warn('LMMS 解析歌曲编排，未展开节拍编辑器和自动化。')
        elif ext=='ardour':
            rate=num(root.get('sample-rate',48000))
            tm=root.find('.//Tempo')
            if tm is not None:self.bpm=num(tm.get('beats-per-minute',120))
            files={r.get('id'):r.get('name') for r in root.findall('./Sources/Source')}
            self.warn('Ardour 只迁徙使用采样位置并能定位媒体的播放列表区域。')
            for i,t in enumerate(root.findall('./Playlists/Playlist')):
                for c in t.findall('Region'):
                    filename=files.get(c.get('source-0'))
                    if not filename or not c.get('position','').isdigit() or not c.get('length','').isdigit():continue
                    media=self.path.parent/'interchange'/self.path.stem
                    pos=num(c.get('position'))/rate
                    if filename.lower().endswith('.mid'):
                        src=media/'midifiles'/Path(filename).name
                        if src.is_file():self.midi(src,pos,i,t.get('name'))
                    else:self.audio(i,t.get('name'),media/'audiofiles'/Path(filename).name,pos,num(c.get('start',0))/rate,num(c.get('length'))/rate)
    def rpp(self,data):
        stack=[]
        i=0
        name=''
        self.warn('REAPER 仅解析普通 WAV 与内嵌 MIDI，未展开循环、拉伸或多 Take。')
        for line in data.decode('utf-8-sig').splitlines():
            line=line.strip()
            if not line:continue
            if line.startswith('<'):
                k=line[1:].split()[0]
                stack.append(k)
                if k=='TRACK':i+=1;name='Track '+str(i)
                if k=='ITEM':pos=0.;off=0.;dur=0.;taken=False;opts={};title=None;rate=1.
                if k=='SOURCE':ticks=0;ppq=960;active=defaultdict(list)
                continue
            if line=='>':
                need(stack,'Invalid project nesting')
                stack.pop()
                continue
            part=line.split(None,1)
            if len(part)<2 or not stack:continue
            k,v=part
            fields=v.split()
            if stack[-1]=='REAPER_PROJECT' and k=='TEMPO':self.bpm=num(fields[0])
            if stack[-1]=='TRACK' and k=='NAME':name=v[1:-1] if v[0] in ('"',chr(39),chr(96)) and v.endswith(v[0]) else v
            if stack[-1]=='ITEM':
                if k=='POSITION':pos=num(fields[0])
                if k=='LENGTH':dur=num(fields[0])
                if k=='SOFFS':off=num(fields[0])
                if k=='TAKE':taken=True
                if k=='NAME':title=v[1:-1] if v[0] in ('"',chr(39),chr(96)) and v.endswith(v[0]) else v
                if k=='PLAYRATE':rate=num(fields[0])
                if k=='MUTE':opts['enabled']=not int(fields[0])
                if k=='VOLPAN':opts['item_gain']=abs(num(fields[0]))
                if k in ('FADEIN','FADEOUT') and len(fields)>1:opts['fade_in' if k=='FADEIN' else 'fade_out']=max(0,num(fields[1]))
            if stack[-2:]==['ITEM','SOURCE'] and not taken:
                if k=='FILE':
                    match=re.match(r"""^["'](.*?)["']""",v)
                    clip=self.audio(i,name,match[1] if match else v.strip('"'+chr(96)),pos,off,dur,title)
                    if self.rich and clip:
                        clip.update(dict(fade_in=0.,fade_out=0.,item_gain=1.,enabled=True)|opts)
                        if rate!=1:self.warn('非原速 Take 按原速截取。')
                if k=='HASDATA' and len(fields)>1:ppq=int(fields[1])
                if k in ('E','e','Em','em') and fields:
                    ticks+=int(fields[0])
                    if len(fields)<4 or ppq<=0:continue
                    tag,pitch,vel=(int(x,16) for x in fields[1:4])
                    key=(tag&15,pitch)
                    at=ticks*60/ppq/self.bpm-off
                    if self.rich:
                        if k.endswith('m') or not opts.get('enabled',True):continue
                        if 0<=at<dur:
                            if tag>>4==11 and pitch<120:self.control(i,name,pos+at,pitch,vel,key[0]+1)
                            if tag>>4==14:
                                from rpp_transfer import bend
                                bend(self,i,name,pos+at,key[0]+1,pitch+(vel<<7))
                    if tag>>4==9 and vel:active[key].append((at,vel))
                    if (tag>>4==8 or tag>>4==9 and not vel) and active[key]:
                        a,v0=active[key].pop(0)
                        b=min(at,dur)
                        if b>max(0,a):self.note(i,name,pos+max(0,a),b-max(0,a),pitch,v0,key[0]+1)
        need(not stack,'Truncated REAPER project')
        if self.rich:
            from rpp_transfer import rpp_metadata
            rpp_metadata(self,data)
