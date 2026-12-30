"""Inspect the saved arrangement independently of the whole-project transfer rules."""
import bisect
import hashlib
import math
import struct
from pathlib import Path

from native_events import Arrangement, need
from native_mixer import _device, _standard_pan
from parameter_model import Index, Row, scalar, number


def coordinates(a, rows):
    tempos, meters = {}, {}
    for kind, name, start, end, attrs, limit, parents in rows:
        if kind == 'MTempoTrackEvent':
            tempos[start] = end
        elif kind == 'MSignatureTrackEvent':
            meters[start] = end
        if attrs is not None and a.archive.uint(attrs, 4, limit) == 0:
            tk, s, e, p = a.archive.obj(attrs+4,limit)
            mk, ms, me, _ = a.archive.obj(p,limit)
            if (tk,mk) == ('MTempoTrackEvent','MSignatureTrackEvent'):
                tempos[s], meters[ms] = e, me
    if not tempos or not meters:
        # Use the existing bounded root-footer parser for linear-time projects.
        _, s, e, _ = a.archive.obj(0,len(a.view))
        _, s, e, _ = a.archive.obj(s,e)
        _, _, _, tail = a.archive.obj(s+26,e)
        bounds = a.archive.root_clock_bounds(tail, e)
        if bounds:
            tb, te, mb, me = bounds
            tempos[tb], meters[mb] = te, me
    return tempos, meters


def clocks(a, idx, rows):
    tempos, meters = coordinates(a, rows)
    clock = None
    for d,(s,e) in enumerate(tempos.items()):
        n = a.archive.uint(s,4,e)
        stop = s+4+n*22
        need(0<n<=1000000 and stop+6<=e,'Invalid tempo table')
        fixed, mode = struct.unpack_from('>fH',a.view,stop)
        rec = list(struct.iter_unpack('>fddH',a.view[s+4:stop]))
        ok = mode==0 and rec[0][1:3]==(0,0) and all(
            math.isfinite(p) and p>0 and math.isfinite(t) and math.isfinite(sec) and flag==0
            for p,sec,t,flag in rec)
        ok = ok and all(b[2]>v[2] and abs(b[1]-v[1]-(b[2]-v[2])*v[0]/480)<1e-5
                        for v,b in zip(rec,rec[1:]))
        for i,(period,sec,tick,flag) in enumerate(rec):
            need(period>0 and math.isfinite(period),'Invalid tempo period')
            idx.add(Row(f'tempo/{d}/{i}','','tempo',dict(bpm=60/period,tick=tick,
                        mode=mode,curve_flag=flag,fixed_bpm=fixed),tick,sec))
        if len(tempos)!=1: continue
        if ok:
            clock=rec
            # Downstream cached second positions depend on the previous period.
            for i in range(n):
                row=idx.rows[f'tempo/{d}/{i}']
                row.setters['bpm']=scalar(a.offset+s+4+22*i,'>f',1,1000,lambda v:60/v)
                if i>0:
                    row.setters['tick']=scalar(a.offset+s+16+22*i,'>d',0,1e12)
            def recache(buf, changed, at=a.offset+s+4, count=n):
                if not any(r.startswith('tempo/') for r in changed):return []
                sec=0.
                edits=[]
                for i in range(count-1):
                    p,_,t,_=struct.unpack_from('>fddH',buf,at+i*22)
                    nxt=at+(i+1)*22
                    nt=struct.unpack_from('>d',buf,nxt+12)[0]
                    if nt<=t:raise ValueError('Tempo points must remain in strictly increasing order')
                    sec+=(nt-t)*p/480
                    edits.append((nxt+4,struct.pack('>d',sec)))
                return edits
            idx.finalizers.append(recache)
        elif mode==1 and fixed>0:
            clock=[(60/fixed,0.,0.,0)]
        else:
            idx.gaps.append('Time conversion unavailable for this tempo curve')
    for d,(s,e) in enumerate(meters.items()):
        n=a.archive.uint(s,4,e)
        need(0<n<=1000000 and s+4+16*n<=e,'Invalid meter table')
        for i in range(n):
            p=s+4+16*i
            tick,num,den=struct.unpack_from('>IHH',a.view,p)
            need(num>0 and den>0,'Invalid meter')
            row=idx.add(Row(f'meter/{d}/{i}','','meter',dict(numerator=num,denominator=den,tick=tick),tick))
            if i==n-1 and len(meters)==1:
                row.setters['numerator']=scalar(a.offset+p+4,'>H',1,32)
                def denominator(v,at=a.offset+p+6):
                    v=number(v,1,64,True)
                    if v&(v-1):raise ValueError('Expected a power-of-two denominator')
                    return [(at,struct.pack('>H',v))]
                row.setters['denominator']=denominator
        def update_meter_cache(buf, changes, index=d, body=s, project=a.project):
            if not any(key.startswith(f'meter/{index}/') for key in changes):
                return []
            from native_archive_graph import ArchiveGraph
            from native_clock_fields import rebuild_signature_cache
            with Arrangement(project) as doc:
                graph = ArchiveGraph(doc)
                layout = graph.clock_fields[body]
                slot = layout.get('cache_slot')
                if slot is None:
                    return []
                kind, begin, end, _ = doc.archive.obj(slot[0], layout['end'])
                need(kind == 'FAttributes', 'Unexpected signature cache')
                offset = doc.offset + body + 4
                meters = [r[:3] for r in struct.iter_unpack('>IHHII', buf[offset:offset + 16 * layout['count']])]
                previous = graph.data[begin:end]
                rebuilt = rebuild_signature_cache(previous, meters)
                if previous == rebuilt:
                    return []
                cache_node = graph.by_body[begin]
                refs = sum(node is cache_node for entries in graph._entries.values() for _, _, node in entries)
                need(refs == 1 and len(rebuilt) == len(previous),
                     'Use set_tempo_map to separate a shared or resized metronome signature cache')
                return [(doc.offset + begin, rebuilt)]
        idx.finalizers.append(update_meter_cache)
    idx.clock=clock or []
    return clock


def midi_fields(a,p,end):
    n=a.archive.uint(p,4,end)
    need(n<=(end-p)//6,'Invalid MIDI attributes')
    p+=4
    fields={}
    for _ in range(n):
        key=bytes(a.view[p:p+4]).decode('latin1')
        typ=a.archive.uint(p+4,2,end)
        p+=6
        if typ in (1,4):
            need(p+8<=end,'Truncated MIDI attribute')
            fields[key]=(p,typ)
            p+=8
        elif typ in (2,8,18,34,130,146,162,0x822):
            cls,b,z,p=a.archive.obj(p,end)
            if key=='ONcS' and cls=='CmString':fields[key]=(b,typ)
        else: raise ValueError(f'Unknown MIDI attribute {key!r}/{typ}')
    return fields,p


def midi_part(a,part_id,track,b,z,origin,*,event_spans=None):
    _,start,length,offset=a.geometry(b,z)
    cls,g,h,_=a.archive.obj(b+26,z)
    need(cls=='MMidiPart','Unknown MIDI part')
    part,p=a.text(g,h)
    mode,_,p=a.domain(p,h)
    need(mode==0,'MIDI part outside musical time')
    count=a.archive.uint(p,4,h)
    need(count<=1000000,'Invalid MIDI event count')
    p+=4
    if not count:return []
    declarations=a.archive.uint(p,1,h)
    p+=1
    for _ in range(declarations):
        cls,g0,h0,p=a.archive.obj(p,h)
        need(cls.startswith('MMidi') and g0==h0,'Unknown MIDI declaration')
    rows=[]
    origin+=start-offset
    for i in range(count):
        need(p+14<=h,'Truncated MIDI event')
        tag=a.view[p]
        names={144:'note',176:'cc',192:'program',224:'pitch_bend',208:'aftertouch',160:'poly_pressure',112:'chord'}
        need(tag in names,f'Unknown MIDI event type {tag}')
        local,ch,d1,d2=struct.unpack_from('>dBBB',a.view,p+1)
        need(math.isfinite(local) and ch<16,'Invalid MIDI coordinates')
        fields,q=midi_fields(a,p+14,h)
        pos=a.offset+p
        tick=origin+local
        vals=dict(start_tick=tick,channel=ch+1,part=part)
        if tag in (144,176):vals["_start_address"]=pos+1
        setters={}
        if tag in (144,176):
            key='pitch' if tag==144 else 'controller'
            vals[key]=d1
            setters[key]=scalar(pos+10,'>B',0,127)
            key='velocity' if tag==144 else 'value'
            vals[key]=d2
            hr=fields.get('TDRH')
            if hr and hr[1]==4:
                vals['high_resolution']=struct.unpack_from('>d',a.view,hr[0])[0]
                def strength(v, at=pos+11, hi=a.offset+hr[0], low=int(tag==144)):
                    v=number(v,low,127,True)
                    return [(at,bytes([v])),(hi,struct.pack('>d',v/127))]
                setters[key]=strength
        else:
            vals.update(data1=d1,data2=d2)
            if tag==192:
                vals['program']=d1
                setters['program']=scalar(pos+10,'>B',0,127)
            elif tag==224:
                vals['bend']=((d2<<7)|d1)-8192
                def bend(v,at=pos+10):
                    v=number(v,-8192,8191,True)+8192
                    return [(at,bytes((v&127,v>>7)))]
                setters['bend']=bend
        if tag in (208,160):
            key='data1' if tag==208 else 'data2'
            setters[key]=scalar(pos+10+(tag==160),'>B',0,127)
        if tag in (144,176,192,224,208,160):
            setters['channel']=scalar(pos+9,'>B',1,16,lambda v:number(v,1,16,True)-1)
        if tag==144 and fields.get('VffO',(None,None))[1]==4:
            at=fields['VffO'][0]
            vals['off_velocity_normalized']=struct.unpack_from('>d',a.view,at)[0]
            if q+25<=h and round(vals['off_velocity_normalized']*127)==a.view[q+24]:
                def release_velocity(v,lo=a.offset+q+24,hi=a.offset+at):
                    v=number(v,0,1)
                    return [(lo,bytes([round(v*127)])),(hi,struct.pack('>d',v))]
                setters['off_velocity_normalized']=release_velocity
        if tag in (144,176) and 'high_resolution' in vals:
            def set_hr(v,at=pos+11,hi=a.offset+fields['TDRH'][0],note=(tag==144)):
                v=number(v,1/127 if note else 0,1)
                return [(at,bytes([round(v*127)])),(hi,struct.pack('>d',v))]
            setters['high_resolution']=set_hr
        if tag in (112,144):
            need(q+25<=h,'Invalid MIDI note length')
            duration=struct.unpack_from('>d',a.view,q)[0]
            need(math.isfinite(duration) and duration>=0,'Invalid note duration')
            vals['end_tick']=tick+duration
            if tag==144:
                setters['end_tick']=scalar(a.offset+q,'>d',tick,tick+1e9,lambda v, t=tick:v-t)
            q+=26 if tag==112 else 25
        if event_spans is not None:event_spans.append((p,q))
        rows.append(Row(f'{part_id}/{i}',track,names[tag],vals,tick,setters=setters))
        p=q
    # Part attributes may follow the counted event list; never rewrite them.
    for i,row in enumerate(rows):
        if row.kind not in ('note','cc'):continue
        # Events are serialized in order. Keep neighboring events in their original order.
        lo=max(origin+offset,rows[i-1].tick if i else -1e12)
        hi=min(origin+offset+length,rows[i+1].tick if i+1<len(rows) else 1e12)
        address=row.values.pop('_start_address')
        if lo<=hi:
            # A start edit moves the note as a unit, retaining duration.
            row.setters['start_tick']=scalar(address,'>d',lo,hi,lambda v,o=origin:v-o)
    return rows


def mixer(a,row,idx,tid,track):
    kind,_,_,end,_,node_end,_=row
    if kind not in ('MAudioTrackEvent','MInstrumentTrackEvent'):return
    loc={}
    legacy=[]
    attrs,flags,_=_device(a.archive,node_end,end,kind.removesuffix('Event'),locations=loc,legacy_values=legacy)
    vals={'device_flags':flags} if kind=='MAudioTrackEvent' else {}
    setters={}
    def walk(el,path):
        for i,child in enumerate(el):
            key=child.get('name') or (child.tag+str(i))
            full=(path+'/'+key).strip('/')
            if child.tag=='bin':
                blob=bytes.fromhex(child.text or '')
                vals[full]=dict(bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest())
            elif child.get('value') is not None:
                v=child.get('value')
                vals[full]=int(v) if child.tag=='int' else float(v) if child.tag=='float' else v
                # MIDI modifiers store the editable scalar and its declared bounds together.
                if full.startswith('Midi Channel/') and key=='Value' and child in loc and child.tag in ('int','float'):
                    low=el.find(child.tag+"[@name='Min']")
                    high=el.find(child.tag+"[@name='Max']")
                    if low is not None and high is not None and el.find("*[@name='AnchorValue']") is None:
                        lo,hi=float(low.get('value')),float(high.get('value'))
                        if math.isfinite(lo) and math.isfinite(hi) and lo<=vals[full]<=hi:
                            setters[full]=scalar(a.offset+loc[child],'>q' if child.tag=='int' else '>d',lo,hi)
                switch=(full in ('InputPhase','InsertFolder/Bypass') or
                        (full.startswith('InsertFolder/Slot/item') and full.endswith('/Plugin/Active')))
                if switch and child in loc and child.tag=='int' and vals[full] in (0,1):
                    setters[full]=scalar(a.offset+loc[child],'>q',0,1)
            elif child.get('ref') is not None:vals[full]={'object_ref':child.get('ref')}
            else:walk(child,full)
    walk(attrs,'')
    if legacy:
        vals['_text_encoding_warning']=dict(count=len(legacy),offsets=legacy[:16],
            mode='narrow_non_utf8_escaped',read_only=True,
            message='Legacy byte escapes are for display only. Identify by track ID. Original bytes preserved.')
    vol=attrs.find("member[@name='Volume']")
    if vol is not None:
        db=vol.find("float[@name='AnchorValue']")
        fv=vol.find("float[@name='Value']")
        if db in loc and fv in loc:
            vals['fader_db']=float(db.get('value'))
            # Capture coordinates only; release large binary mixer state after indexing.
            da,fa=a.offset+loc[db],a.offset+loc[fv]
            def encode_db(v):
                v=number(v,-20,0)
                value=24517 if v==0 else struct.unpack('f',struct.pack('f',685.1803826148858*v+24516.60714534251))[0]
                return [(da,struct.pack('>d',v)),(fa,struct.pack('>d',value))]
            setters['fader_db']=encode_db
    pan=attrs.find("member[@name='Panner']")
    try:val=_standard_pan(pan)
    except ValueError:pass
    else:
        vals['pan']=val
        setters['pan']=scalar(a.offset+loc[pan.find("bin[@name='audioComponent']")],'<f',-10,10,lambda v:(v+10)/20)
    idx.add(Row(tid+'/channel',track,'channel',vals,setters=setters))


def audio(a,b,z,tid,track,mode,period,origin):
    flags,pos,length,offset=a.geometry(b,z)
    cls,s,e,p=a.archive.obj(b+26,z)
    need(cls=='PAudioClip','Unknown pool object')
    name,g=a.text(s,e)
    domain,unit,g=a.domain(g,e)
    need(domain==10,'Unknown pool timebase')
    rate=1/unit
    cnt=a.archive.uint(g,4,e)
    g+=4
    for _ in range(cnt):_,_,_,g=a.archive.obj(g,e)
    cls,fs,fe,_=a.archive.obj(g,e)
    need(cls=='FNPath','Unknown pool path')
    filename,folder=a.fnpath(fs,fe)
    vals=dict(name=name,file=filename,folder=folder,pool_offset_seconds=offset/rate,
              duration_seconds=length/rate,muted=bool(flags&2))
    row=Row(tid,track,'audio',vals)
    if mode==0:row.tick=origin+pos
    elif mode==1:row.second=(origin+pos)*period
    def mute(v):
        if type(v)!=bool:raise ValueError('Expected true or false')
        return [(absolute,struct.pack('>H',(flags&~2)|(2 if v else 0)))]
    absolute=a.offset+b
    row.setters['muted']=mute
    try:
        _,segments,frames=a.audio_source(s,e,inspect_rates=True)
    except (OSError,ValueError,RuntimeError):
        segments=[]
    if len(segments)==1:
        seg=segments[0]
        if 'mixed_period' in seg:
            # The legacy seconds fields above describe only the pool clock.
            # Keep the identity separate from source_path: that field would
            # enable consumers expecting usable playback geometry.
            vals['mixed_rate']=dict(media_path=seg['path'],source_rate=seg['rate'],
                pool_rate=rate,track_period=period,segment_start=seg['offset'],segment_frames=frames,
                offset_units=offset,length_units=length,geometry_verified=False)
            vals['pool_duration_seconds']=vals['duration_seconds']
            vals['duration_seconds']=None
            vals['geometry_status']='mixed_rate_unverified'
        else:
            vals.update(source_path=seg['path'],source_offset_seconds=(seg['offset']+offset)/rate)
            if getattr(a,'local_transfer_media',False):
                vals['transfer_media_rate']=seg['rate']
        if 'mixed_period' not in seg and not flags&~2 and 0<=offset<=frames-length:
            bias=seg['offset']
            row.setters['duration_seconds']=scalar(absolute+10,'>d',1/rate,(frames-offset)/rate,lambda v:v*rate)
            row.setters['source_offset_seconds']=scalar(absolute+18,'>d',bias/rate,(bias+frames-length)/rate,
                                                        lambda v:v*rate-bias)
    _,p=a.attributes(p,z,True)
    p+=4
    for cls,key in [('MFadeIn','fade_in'),('MFadeOut','fade_out')]:
        if a.archive.uint(p,a.width,z)==0:p+=a.width;vals[key+'_samples']=0
        else:
            typ,x,y,p=a.archive.obj(p,z)
            need(typ==cls,'Unexpected fade')
            typ,x,y,_=a.archive.obj(x,y)
            if typ=='MLinearInterpolator' and y-x>=36:
                count=a.archive.uint(x,4,y)
                if count and x+4+count*16+32==y:
                    vals[key+'_samples']=struct.unpack_from('>d',a.view,x+4+(count-1)*16)[0]
    _,q=a.text(p+8,z)
    cls,env_start,env_end,after=a.archive.obj(q+14,z)
    need(cls=='VolumeCurveDataNode' and after==z,'Unknown clip gain layout')
    _,env_pos=a.text(env_start,env_end)
    _,_,env_pos=a.domain(env_pos,env_end)
    if vals.get('fade_in_samples')!=0 or vals.get('fade_out_samples')!=0 or a.archive.uint(env_pos,4,env_end):
        row.setters.pop('duration_seconds',None)
    gain=struct.unpack_from('>f',a.view,q+4)[0]
    if gain>0 and math.isfinite(gain):
        vals['gain_db']=20*math.log10(gain)
        row.setters['gain_db']=scalar(a.offset+q+4,'>f',-120,24,lambda v:10**(v/20))
    return row


def read(path, *, local_transfer_media=False):
    from parameter_lanes import automation,harmony
    from parameter_arranger import arranger
    idx=Index()
    idx.audio_positions = {}
    with Arrangement(path) as a:
        if local_transfer_media:a.local_transfer_media=True
        idx.sha=hashlib.sha256(a.mapping).hexdigest()
        rows=[]
        for row in a.track_rows():
            kind,name,s,e,t,ne,parents=row
            if kind in ('MInstrumentTrackEvent','MMidiTrackEvent','MDrumTrackEvent','MPlayRangeTrackEvent'):
                _,name,t,ne=a.archive.node(s,e)
            elif kind=='MChordTrackEvent':
                cls,base,ne,_=a.archive.obj(s+26,e)
                need(cls=='MChordTrackNode','Unsupported chord track layout')
                name,t=a.text(base,ne)
            rows.append((kind,name,s,e,t,ne,parents))
        clock=clocks(a,idx,rows)
        for i,row in enumerate(rows):
            kind,name,s,e,t,ne,parents=row
            tid=f't{i}'
            idx.add(Row(tid,name,'track',dict(class_name=kind,folders=list(parents))))
            if kind in ('MChordTrackEvent','MPlayRangeTrackEvent'):
                try:
                    events=(harmony(a,row,tid,name) if kind=='MChordTrackEvent'
                            else arranger(a,row,tid,name,idx.gaps))
                    for ev in events:idx.add(ev)
                except (ValueError,IndexError,struct.error) as exc:idx.gaps.append(tid+'/harmony '+str(exc))
                continue
            if t is not None:
                try:
                    for item in automation(a,row,tid,name):idx.add(item)
                except (ValueError,IndexError,struct.error) as exc:idx.gaps.append(tid+'/automation '+str(exc))
            if t is None or kind not in ('MInstrumentTrackEvent','MMidiTrackEvent','MDrumTrackEvent','MAudioTrackEvent','MMarkerTrackEvent','MVideoTrackEvent'):continue
            try:mixer(a,row,idx,tid,name)
            except (ValueError,struct.error) as ex:idx.gaps.append(tid+'/channel '+str(ex))
            _,origin,_,_=a.geometry(s,e)
            if origin!=0:
                idx.gaps.append(tid+' nonzero track origin: timeline coordinates unavailable')
                continue
            try:
                stored=list(a.events(t,ne))
                for j,(k,b,z,mode,period) in enumerate(stored):
                    eid=f'{tid}/e{j}'
                    try:
                        if k=='MMidiPartEvent' and mode==0:
                            for note in midi_part(a,eid,name,b,z,origin):idx.add(note)
                        elif k=='MPatternEvent':
                            data = a.pattern(b,z,mode)
                            idx.add(Row(eid,name,'pattern',data,data['start_tick']))
                            idx.gaps.append(eid+' Pattern steps not decoded. Convert Pattern to MIDI Part in a copy.')
                        elif k=='MAudioEvent':
                            clip=idx.add(audio(a,b,z,eid,name,mode,period,origin))
                            # A fixed-width position edit must keep sibling event order and the original extent.
                            if mode in (0,1) and all(x[0]=='MAudioEvent' for x in stored[max(0,j-1):j+2]):
                                left=a.geometry(stored[j-1][1],stored[j-1][2])[1] if j else 0
                                right=a.geometry(stored[j+1][1],stored[j+1][2])[1] if j+1<len(stored) else a.geometry(s,e)[2]
                                key='start_tick' if mode==0 else 'start_seconds'
                                scale=1 if mode==0 else period
                                val=clip.tick if mode==0 else clip.second
                                clip.values[key]=val
                                if 'mixed_rate' not in clip.values and left*scale<=val<=right*scale:
                                    clip.setters[key]=scalar(a.offset+b+2,'>d',left*scale,right*scale,lambda v,u=scale:v/u)
                                    idx.audio_positions[eid] = (
                                        key, a.offset+b+2, scale, left*scale, right*scale,
                                        f'{tid}/e{j-1}' if j else None,
                                        f'{tid}/e{j+1}' if j+1<len(stored) else None,
                                        a.geometry(s,e)[2]*scale)
                        elif k in ('MMarkerEvent','MRangeMarkerEvent'):
                            title,p=a.text(b,z)
                            _,pos,length,_=a.geometry(p+4,z)
                            mid=a.archive.uint(p,4,z)
                            r=idx.add(Row(eid,name,'marker',dict(name=title,marker_id=mid,marker_type=k,length_native=length),
                                        origin+pos if mode==0 else None,(origin+pos)*period if mode==1 else None))
                            old=title.encode('utf8')
                            def rename(v,at=a.offset+b+4,raw=old):
                                if not isinstance(v,str) or chr(0) in v or len(v.encode('utf8'))!=len(raw):
                                    raise ValueError('Marker rename needs the same encoded UTF-8 byte length')
                                return [(at,v.encode('utf8'))]
                            if old and bytes(a.view[b+4:b+4+len(old)])==old:r.setters['name']=rename
                            if mode in (0,1):
                                scale=1 if mode==0 else period
                                key='start_tick' if mode==0 else 'start_seconds'
                                r.values[key]=pos*scale
                                def neighbor(ix,default):
                                    if not 0<=ix<len(stored):return default
                                    mk,ms,me,_,_=stored[ix]
                                    if mk not in ('MMarkerEvent','MRangeMarkerEvent'):return pos
                                    _,pp=a.text(ms,me)
                                    return a.geometry(pp+4,me)[1]
                                lo=neighbor(j-1,0);hi=neighbor(j+1,a.geometry(s,e)[2]-length)
                                r.marker_limits=dict(parameter=key,minimum=lo*scale,maximum=hi*scale,
                                                     track_end=a.geometry(s,e)[2]*scale,scope='apply')
                                if lo<=pos<=hi:r.setters[key]=scalar(a.offset+p+6,'>d',lo*scale,hi*scale,lambda v,u=scale:v/u)
                                if k=='MRangeMarkerEvent':
                                    r.setters['length_native']=scalar(a.offset+p+14,'>d',0,a.geometry(s,e)[2]-pos)
                        elif k=='MVideoEvent' and mode==1:
                            v=a.read_video(b,z,period,origin*period)
                            idx.add(Row(eid,name,'video',v,second=v['start']))
                        else:idx.gaps.append(eid+' '+k)
                    except (ValueError,IndexError,struct.error) as ex:idx.gaps.append(eid+' '+str(ex))
            except (ValueError,struct.error) as ex:idx.gaps.append(tid+' '+str(ex))
    if clock:
        ticks=[r[2] for r in clock]
        times=[r[1] for r in clock]
        for row in idx.rows.values():
            if row.tick is not None:
                period,sec,t,_=clock[max(0,bisect.bisect_right(ticks,row.tick)-1)]
                row.second=sec+(row.tick-t)*period/480
            elif row.second is not None:
                period,sec,t,_=clock[max(0,bisect.bisect_right(times,row.second)-1)]
                row.tick=t+(row.second-sec)*480/period
    return idx
