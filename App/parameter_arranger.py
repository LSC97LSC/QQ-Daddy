"""Arranger sections and chains in the measured Steinberg track layout."""
import struct

from native_events import need
from parameter_model import Row, scalar


def rename_slot(at,text):
    def write(value):
        if not isinstance(value,str) or chr(0) in value or len(value.encode('utf8'))!=len(text.encode('utf8')):
            raise ValueError('The new name must have the same UTF-8 byte length')
        return [(at,value.encode('utf8'))]
    return write


def arranger(a,row,tid,track):
    _,_,s,e,t,ne,_=row
    events=list(a.events(t,ne))
    rows=[]
    for j,(kind,b,z,mode,_) in enumerate(events):
        need(kind=='MPlayRangeEvent' and mode==0,'Unknown arranger section layout')
        _,tick,length,_=a.geometry(b,z)
        need(a.archive.uint(b+26,a.width,z)==0,'Unknown arranger section child')
        _,p=a.attributes(b+26+a.width,z,True)
        title,tail=a.text(p,z)
        need(tail==z,'Unknown arranger name layout')
        vals=dict(name=title,start_tick=tick,length_ticks=length)
        r=Row(f'{tid}/section{j}',track,'arranger_section',vals,tick)
        if title:r.setters['name']=rename_slot(a.offset+p+4,title)
        rows.append((r,b))
    for j,(r,b) in enumerate(rows):
        prev=rows[j-1][0] if j else None
        lo=prev.tick+prev.values['length_ticks'] if prev else 0
        hi=rows[j+1][0].tick if j+1<len(rows) else a.geometry(s,e)[2]
        if lo<=r.tick and r.tick+r.values['length_ticks']<=hi:
            r.setters['start_tick']=scalar(a.offset+b+2,'>d',lo,hi-r.values['length_ticks'])
            r.setters['length_ticks']=scalar(a.offset+b+10,'>d',1e-8,hi-r.tick)
    result=[r for r,_ in rows]
    _,p=a.attributes(ne,e,True)
    _,_,_,p=a.archive.obj(p,e)
    count=a.archive.uint(p+22,4,e)
    p+=26
    need(count<=(e-p)//a.width,'Invalid arranger chain count')
    for j in range(count):
        cls,b,z,p=a.archive.obj(p,e)
        need(cls=='MPlayOrderList','Unknown arranger chain')
        n=a.archive.uint(b+2,4,z)
        vals=dict(stored_entry_count=n)
        r=Row(f'{tid}/chain{j}',track,'arranger_chain',vals)
        if n==0:
            name,q=a.text(b+6,z)
            _,q=a.text(q,z)
            need(q==z,'Unknown empty chain layout')
            vals['name']=name
            if name:r.setters['name']=rename_slot(a.offset+b+10,name)
        result.append(r)
    return result
