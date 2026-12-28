"""Typed Steinberg automation and harmony lanes. Keep device and curve payloads attached."""
import hashlib
import math
import struct

from native_events import need
from parameter_model import Row, scalar


def automation(a,row,tid,name):
    kind,_,_,end,_,node_end,_=row
    if kind not in ('MAudioTrackEvent','MInstrumentTrackEvent','MDeviceTrackEvent','MMidiTrackEvent'):return []
    # The track's attribute map is followed by its device and automation node.
    _,p=a.attributes(node_end,end,True)
    _,_,_,device_end=a.archive.obj(p,end)
    p=device_end+4+a.width
    if p+a.width>end or a.archive.uint(p,a.width,end)==0:return []
    cls,b,z,_=a.archive.obj(p,end)
    need(cls=='MAutomationNode','Unknown automation container')
    _,p=a.text(b,z)
    _,_,p=a.domain(p,z)
    n=a.archive.uint(p+2,4,z)
    p+=6
    need(n<=(z-p)//a.width,'Invalid automation lane count')
    result=[]
    for j in range(n):
        cls,s,e,p=a.archive.obj(p,z)
        need(cls=='MAutomationTrackEvent','Unknown automation lane')
        kn,b,h,after=a.archive.obj(s+26,e)
        if kn!='MAutoListNode':continue
        title,u=a.text(b,h)
        mode,period,u=a.domain(u,h)
        count=a.archive.uint(u,4,h)
        u+=4
        need(count<=(h-u)//a.width,'Invalid automation point count')
        _,ad=a.attributes(after,e,True)
        kd,ds,de,tail=a.archive.obj(ad,e)
        need(kd=='MAutomationTrack' and e-tail==30 and ds+14<=de,'Unknown automation destination')
        tag=a.archive.uint(tail+20,4,e)
        connection=a.archive.uint(ds+2,4,de)
        target,extra=a.text(ds+6,de)
        need(extra+4==de,'Unrecognized automation device payload')
        lane_id=f'{tid}/lane{j}'
        info=dict(lane_id=lane_id,tag=tag,connection=connection,target=target,name=title)
        result.append(Row(lane_id,name,'automation_lane',dict(info,point_count=count)))
        points=[]
        for i in range(count):
            cls,ps,pe,u=a.archive.obj(u,h)
            need(cls=='MParamEvent' and pe-ps>=18,'Unknown automation point')
            pos,value,reserved,shape=struct.unpack_from('>dfIH',a.view,ps)
            need(math.isfinite(pos) and math.isfinite(value),'Invalid automation point')
            curve=None
            if ps+18<pe:
                curve,_,_,last=a.archive.obj(ps+18,pe)
                need(last==pe,'Unknown trailing curve data')
            fields=dict(info,value=value,shape=shape,curve=curve)
            if curve:fields['curve_sha256']=hashlib.sha256(a.view[ps+18:pe]).hexdigest()
            key='start_tick' if mode==0 else 'start_seconds'
            need(mode in (0,1),'Unsupported automation clock')
            scale=1 if mode==0 else period
            fields[key]=pos*scale
            point=Row(f'{lane_id}/p{i}',name,'automation',fields,
                      pos if mode==0 else None,pos*period if mode==1 else None)
            if reserved==0 and 0<=value<=1:point.setters['value']=scalar(a.offset+ps+8,'>f',0,1)
            points.append((point,ps,pos))
        need(u==h,'Unknown data at automation list boundary')
        for i,(point,ps,pos) in enumerate(points):
            lo=points[i-1][2] if i else 0
            hi=points[i+1][2] if i+1<len(points) else a.geometry(s,e)[2]
            if lo<=pos<=hi:
                point.setters[key]=scalar(a.offset+ps,'>d',lo*scale,hi*scale,lambda v,u=scale:v/u)
            result.append(point)
    return result


def harmony(a,row,tid,name):
    from parameter_native import midi_fields
    _,_,start,end,attrs,limit,_=row
    _,origin,_,off=a.geometry(start,end)
    need(origin==0 and off==0,'Unknown chord track origin')
    rows=[]
    for j,(kind,b,z,mode,_) in enumerate(a.events(attrs,limit)):
        need(mode==0 and kind in ('MChordEvent','MScaleEvent'),'Unknown harmony event')
        need(b+13<=z,'Truncated harmony event')
        tick,ch,d1,d2=struct.unpack_from('>dBBB',a.view,b)
        need(math.isfinite(tick),'Invalid harmony position')
        meta,q=midi_fields(a,b+13,z)
        vals=dict(start_tick=tick,data1=d1,data2=d2)
        for key,(at,typ) in meta.items():
            if key=='ONcS':vals['scale_name']=a.text(at,z)[0]
            if key in ('DRHC','GLFX'):
                vals[key[::-1]]=struct.unpack_from('>q',a.view,at)[0]
        # Preserve scale spelling, chord voicing and private attributes on relocation.
        vals['payload_sha256']=hashlib.sha256(a.view[b+8:z]).hexdigest()
        rows.append((Row(f'{tid}/h{j}',name,'chord' if kind=='MChordEvent' else 'scale',vals,tick),b))
    for i,(r,b) in enumerate(rows):
        lo=rows[i-1][0].tick if i else 0
        hi=rows[i+1][0].tick if i+1<len(rows) else a.geometry(start,end)[2]
        if lo<=r.tick<=hi:r.setters['start_tick']=scalar(a.offset+b,'>d',lo,hi)
    return [r for r,b in rows]
