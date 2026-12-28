"""Conservative native SONG metadata edits. Retain unknown XML, BOMs and source media."""
from collections import Counter, defaultdict
import math
import re
from parameter_model import number
from studio_write import require, EPS

SONG = 'Song/song.xml'
POOL = 'Song/mediapool.xml'
CHANNELS = {
    'Music': ('Devices/musictrackdevice.xml', 'MusicTrackChannel'),
    'Audio': ('Devices/audiomixer.xml', 'AudioTrackChannel'),
}
FADE = {'fade_in_seconds': 'fadeIn.length', 'fade_out_seconds': 'fadeOut.length'}
AUDIO = ('start_beats', 'length_beats', *FADE)
OPEN = re.compile(rb"""<(?:[^<>"']|"[^"]*"|'[^']*')*>""")
ATTR = re.compile(rb"""(\s+)([^\s=<>]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def numeric(x):
    v = float(x)
    require(math.isfinite(v), 'Non-finite song value')
    return v


def close(a, b):
    return math.isclose(a, b, rel_tol=1e-11, abs_tol=EPS)


def encode(v):
    return format(v, '.17g').encode('ascii')


def patch(raw, edits):
    """Positions come from the same bounded Expat read as the row IDs."""
    raw.decode('utf-8-sig')
    result = bytearray()
    cursor = 0
    for pos, fields in sorted(edits.items()):
        node = OPEN.match(raw, pos, min(pos+65536, len(raw)))
        require(pos >= cursor and node, 'Unrecognized or overlapping native XML edits')
        tag = node[0]
        result.extend(raw[cursor:pos])
        cursor = node.end()
        child = fields.get('_curve')
        todo = {k.encode('ascii'):v for k,v in fields.items() if k!='_curve'}
        changes = []
        for m in ATTR.finditer(tag):
            if m[2] not in todo:
                continue
            value = todo.pop(m[2])
            a,b = m.span(3 if m[3] is not None else 4)
            numeric(tag[a:b])
            changes.append((m.start(),m.end(),b'') if value is None else (a,b,encode(value)))
        for a,b,v in reversed(changes):
            tag = tag[:a]+v+tag[b:]
        ending = b'/>' if tag.endswith(b'/>') else b'>'
        extra = b''.join(b' '+k+b'="'+encode(v)+b'"' for k,v in todo.items() if v is not None)
        if child:
            require(re.match(rb'<AudioEvent\s',tag),
                    'Unexpected event element')
            curve = b'<Attributes x:id="volumeCurve"'+b''.join(
                b' '+k.encode('ascii')+b'="'+encode(v)+b'"' for k,v in child.items() if v)+b'/>'
            tail = b'>'+curve+(b'</AudioEvent>' if ending==b'/>' else b'')
        else:
            tail = ending
        result.extend(tag[:-len(ending)]+extra+tail)
    result.extend(raw[cursor:])
    return bytes(result)


class Layout:
    def __init__(self):
        self.nodes = {}
        self.channels = defaultdict(list)
        self.track_uids = defaultdict(list)
        self.audio = {}
        self.pool_pos = {}
        self.replace_clock = None
        self.curves = defaultdict(list)
        self.complex = set()
        self.media = defaultdict(list)
        self.formats = defaultdict(list)
        self.urls = defaultdict(list)
        self.refs = {}
        self.points = []
        self.zones = []
        self.envelopes = self.zone_maps = self.tempo_maps = 0
        self.mutes = {}
        self.clock = None
        self.seconds = None
        self.audio_tracks = defaultdict(list)
        self.unsafe_tracks = set()

    def __call__(self, name, tag, a, stack, pos, row):
        parent, p = stack[-2] if len(stack)>1 else ('',{})
        if name == SONG:
            if row and row.kind in ('track','clip','tempo','event'):
                self.nodes[row.id] = pos
            if tag == 'MediaTrack' and row:
                self.refs[id(a)] = row.id
            if parent=='MediaTrack' and tag=='UID' and a.get('x:id')=='channelID' and id(p) in self.refs:
                self.track_uids[self.refs[id(p)]].append(a.get('uid'))
            if tag=='TempoMap':
                self.tempo_maps += 1
            if parent=='TempoMap' and a.get('x:id')=='envelope':
                self.envelopes += 1
            if tag=='EnvelopePoint' and any(t=='TempoMap' for t,_ in stack[:-1]):
                self.points.append((pos,a,parent=='Attributes' and p.get('x:id')=='envelope'))
            if tag=='TimeZoneMap':
                self.zone_maps += 1
            if tag=='TimeZone':
                self.zones.append((pos,a,parent=='TimeZoneMap'))
            if tag=='AudioEvent' and row:
                rid = row.id
                self.refs[id(a)] = rid
                self.audio[rid] = a
                if not (parent=='List' and p.get('x:id')=='Events' and len(stack)>2 and stack[-3][0]=='MediaTrack'):
                    self.complex.add(rid)
            if parent=='AudioEvent' and id(p) in self.refs:
                rid = self.refs[id(p)]
                if tag=='Attributes' and a.get('x:id')=='volumeCurve':
                    self.curves[rid].append((pos,a))
                else:
                    self.complex.add(rid)
            if len(stack)>2 and stack[-3][0]=='AudioEvent':
                self.complex.add(self.refs.get(id(stack[-3][1])))
        elif name==POOL:
            if tag=='AudioClip':
                self.pool_pos[a.get('mediaID')] = pos
                self.media[a.get('mediaID')].append(a)
            if parent=='AudioClip' and tag=='Url' and a.get('x:id')=='path':
                self.urls[p.get('mediaID')].append(a.get('url',''))
            if parent=='AudioClip' and a.get('x:id')=='format':
                self.formats[p.get('mediaID')].append(a)
        elif (name,tag) in CHANNELS.values():
            self.refs[id(a)] = (name,tag,pos,a,[])
        elif tag=='UID' and a.get('x:id')=='uniqueID' and (name,parent) in CHANNELS.values():
            node = self.refs[id(p)]
            node[-1].append(a.get('uid'))
            self.channels[a.get('uid')].append(node)

    def bind_clock(self, idx, tempos):
        if len(tempos)!=1:
            return
        row = tempos[0]
        a = row.values
        try:
            require(numeric(a.get('start',0))==0 and numeric(a.get('curveType',0))==0 and
                    10<=a.get('bpm',0)<=400 and self.tempo_maps<=1, '需要从第 0 拍开始的单一固定速度。')
            seconds = numeric(a['tempo'])
            if self.points or self.envelopes:
                require(self.envelopes==len(self.points)==1 and self.points[0][2],
                        '暂不改写多点或未知的速度包络。')
                point = self.points[0][1]
                val = numeric(point['value'])
                a['tempo_envelope_value'] = val
                require(close(val,(60/seconds-10)/390) and numeric(point.get('time',0))==0
                        and numeric(point.get('start',0))==0,'速度包络和固定速度不一致。请在宿主确认后另存。')
            self.seconds = seconds
            if self.zones or self.zone_maps:
                require(len(self.zones)==self.zone_maps==1 and self.zones[0][2],'无法同步多个或自定义时间区域。')
                zone = self.zones[0][1]
                end = numeric(zone['end'])
                a['time_zone_end_seconds'] = end
                markers = [r.values for r in idx.rows.values() if r.kind=='marker' and r.values.get('markerType')=='3']
                meters = [r.values for r in idx.rows.values() if r.kind=='time_signature']
                require(len(meters)==1 and meters[0].get('numerator')==meters[0].get('denominator')=='4'
                        and len(markers)==1 and markers[0].get('timeFormat')=='2' and not zone.get('name')
                        and numeric(zone.get('start',0))==0 and end>0 and
                        close(end,(numeric(markers[0]['start'])+32)*seconds),
                        '时间区域与标准结束标记不匹配。请使用同速模板或在宿主另存标准 4/4 模板。')
                self.zone_beats = numeric(markers[0]['start'])+32
            self.replace_clock = row.id
            require(not self.audio and not any(r.kind=='clip' and r.values['native_type']!='MusicPart'
                    for r in idx.rows.values()), '存在音频或复合片段时不改写速度。')
            self.clock = row.id
            row.setters['bpm'] = None
        except (TypeError,ValueError,KeyError,OverflowError) as exc:
            a['edit_reason'] = str(exc)

    def bind_mute(self,row,counts):
        v = row.values
        kind = v.get('mediaType')
        if v['native_type']!='MediaTrack' or kind not in CHANNELS:
            return
        try:
            state = v.get('mute','0')
            require(state in ('0','1'),'未知轨道静音状态。')
            v['muted'] = state=='1'
            uid = v.get('channelID')
            require(uid and self.track_uids[row.id]==[uid] and counts[uid]==1 and len(self.channels[uid])==1,
                    '轨道与通道没有唯一对应。')
            name,tag,pos,a,uids = self.channels[uid][0]
            require(uids==[uid] and (name,tag)==CHANNELS[kind] and a.get('mute')==state,
                    '轨道与通道的类型或静音状态不一致。')
            self.mutes[row.id] = name,pos
            row.setters['muted'] = None
        except ValueError as exc:
            v['mute_edit_reason'] = str(exc)

    def bind_audio(self,idx,rid,refs):
        row = idx.rows[rid]
        v = row.values
        a = self.audio[rid]
        tid = rid.rpartition('/event')[0]
        track = idx.rows[tid].values
        self.audio_tracks[tid].append(row)
        try:
            curves = self.curves[rid]
            require(len(curves)<=1,'存在多个事件音量包络。')
            curve = curves[0][1] if curves else {}
            for k,field in FADE.items():
                v[k] = round(numeric(curve.get(field,0)),12)
            require(a.get('timeFormat')==track.get('timeFormat')=='2' and track.get('mediaType')=='Audio',
                    '仅支持以拍为单位的音频事件。')
            start = numeric(a.get('start',0))
            length = numeric(a['length'])
            v.update(start_beats=start,length_beats=length)
            require(self.seconds,'需要唯一且一致的固定速度。')
            v.update(start_seconds=start*self.seconds,duration_seconds=length*self.seconds)
            require(rid not in self.complex and set(curve)<=set(FADE.values())|{'x:id'},
                    '复杂音量包络或嵌套音频事件须在宿主编辑。')
            require(set(a)<={'clipID','timeFormat','start','length','speed','transpose','tune','normalize',
                             'modification','name','offset','color','mute','gain','volume','reverse','loop','stretch'}
                    and numeric(a.get('speed',1))==1 and
                    all(numeric(a.get(k,0))==0 for k in ('offset','transpose','tune','normalize','modification',
                                                        'reverse','loop','stretch')),
                    '未知音频字段、偏移、伸缩或变调不支持离线改写。')
            key = a.get('clipID')
            require(key and refs[key]==len(self.media[key])==len(self.formats[key])==1 and
                    self.media[key][0].get('useCount')=='1','音频素材缺失、共享或引用不明确。')
            fmt = self.formats[key][0]
            frames,rate = int(fmt['frameCount']),numeric(fmt['sampleRate'])
            require(frames>0 and rate>0,'无有效素材时长。')
            v.update(source_seconds=frames/rate,source_channels=int(fmt['numChannels']))
            self.validate_audio(v)
            row.setters.update(dict.fromkeys(AUDIO))
        except (TypeError,ValueError,KeyError,OverflowError) as exc:
            v['edit_reason'] = str(exc)
            if 'length_beats' not in v or v['length_beats']<=0 or v['start_beats']<0 or rid in self.complex:
                self.unsafe_tracks.add(tid)

    def validate_audio(self, v):
        length = v['length_beats']
        require(0<=v['start_beats']<1e8 and 0<length<=1e8 and length*self.seconds<=v['source_seconds']+EPS,
                '音频事件位置或时长超出范围。不能超过素材池记录的时长。')
        require(min(v[k] for k in FADE)>=0 and sum(v[k] for k in FADE)<=length*self.seconds+EPS,
                '淡入和淡出的秒数之和不能超过事件时长。')

    def bind(self, idx, refs):
        idx.song_layout = self
        self.refs.clear()
        self.bind_clock(idx,[r for r in idx.rows.values() if r.kind=='tempo'])
        counts = Counter(uid for names in self.track_uids.values() for uid in names)
        for row in idx.rows.values():
            if row.kind=='track':
                self.bind_mute(row,counts)
            if row.kind=='clip' or (row.kind=='event' and row.id not in self.audio):
                self.unsafe_tracks.add(row.id.rsplit('/',1)[0])
        for rid in self.audio:
            self.bind_audio(idx,rid,refs)
        for tid,rows in self.audio_tracks.items():
            if tid in self.unsafe_tracks:
                for row in rows:
                    if row.setters:
                        row.setters.clear()
                        row.values['edit_reason'] = '同轨含未知事件，无法核对布局。'

    def summary(self,idx):
        return dict(editable_mutes=len(self.mutes),editable_audio_events=sum(
            bool(idx.rows[k].setters) for k in self.audio),editable_tempo=bool(self.clock))

    def prepare(self, z, idx, metadata, lengths, bpm, replacing=False):
        changes = defaultdict(lambda:defaultdict(dict))
        song = changes[SONG]
        checks = []
        for cid,length in lengths.items():
            song[self.nodes[cid]]['length'] = length
        moved = set()
        for rid,fields in metadata.items():
            r = idx.rows[rid]
            if r.kind=='tempo':
                bpm = fields['bpm']
            elif r.kind=='track':
                state = int(fields['muted'])
                name,pos = self.mutes[rid]
                changes[name][pos]['mute'] = state
                song[self.nodes[rid]]['mute'] = state or None
                checks.append((rid,'muted',bool(state)))
            else:
                v = {**r.values,**fields}
                self.validate_audio(v)
                node = song[self.nodes[rid]]
                if 'start_beats' in fields or 'length_beats' in fields:
                    moved.add(rid.rsplit('/',1)[0])
                    for k,attr in [('start_beats','start'),('length_beats','length')]:
                        if k in fields:
                            node[attr] = v[k]
                fade = {field:v[k] for k,field in FADE.items() if k in fields}
                if fade:
                    if self.curves[rid]:
                        song[self.curves[rid][0][0]].update(fade)
                    else:
                        node['_curve'] = fade
                checks.extend((rid,k,v[k]) for k in AUDIO)
        for tid in moved:
            end = 0
            for row in self.audio_tracks[tid]:
                v = {**row.values,**metadata.get(row.id,{})}
                require(v['start_beats']>=end-EPS,'不能让音频事件交叠或改变原有顺序。')
                end = v['start_beats']+v['length_beats']
        if bpm is not None:
            rows = [r for r in idx.rows.values() if r.kind=='tempo']
            require(len(rows)==1,'需要单一速度。')
            row = rows[0]
            require(self.seconds is not None, row.values.get('edit_reason','无法验证速度。'))
            if not close(row.values['bpm'],bpm):
                require(self.clock or (replacing and self.replace_clock),row.values.get('edit_reason','无法同步速度。请使用同速模板。'))
                number(bpm,10,400)
                song[self.nodes[row.id]]['tempo'] = 60/bpm
                checks.append((row.id,'bpm',bpm))
                if self.points:
                    val = (bpm-10)/390
                    song[self.points[0][0]]['value'] = val
                    checks.append((row.id,'tempo_envelope_value',val))
                if self.zones:
                    val = self.zone_beats*60/bpm
                    song[self.zones[0][0]]['end'] = val
                    checks.append((row.id,'time_zone_end_seconds',val))
        return {name:patch(z.read(name),mods) for name,mods in changes.items() if mods},checks


def verify(idx,checks):
    for rid,k,want in checks:
        row = idx.rows.get(rid)
        require(row and row.setters and k in row.values,'Incomplete native read-back: '+rid)
        actual = row.values[k]
        require(actual is want if isinstance(want,bool) else close(actual,want),
                'Native read-back mismatch: '+rid+' / '+k)


def add_change(r,k,change,edits):
    require(k in r.setters,r.values.get('edit_reason') or r.values.get('mute_edit_reason') or
            'Field is read only. Query writable fields first.')
    before,value = change['expect'],change['value']
    if k=='muted':
        require(type(before) is bool and type(value) is bool,'muted needs true or false')
    else:
        number(before,0,1e8)
        number(value,10,400) if k=='bpm' else number(value,0,1e8)
    require(r.values[k]==before,'Stale value. Repeat query.')
    require(value!=before and (k!='bpm' or not close(before,value)),'Requested value equals current value')
    target = edits.setdefault(r.id,{})
    require(k not in target,'Repeated edit of the same field')
    target[k] = value
