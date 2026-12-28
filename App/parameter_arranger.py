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


def arranger(a,row,tid,track,gaps=None):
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
            r.section_limit=a.geometry(s,e)[2]
            r.setters['start_tick']=scalar(a.offset+b+2,'>d',lo,hi-r.values['length_ticks'])
            r.setters['length_ticks']=scalar(a.offset+b+10,'>d',1e-8,hi-r.tick)
    result=[r for r,_ in rows]
    # A chain is not a section. One unsupported chain must not hide the timeline.
    try:
        result.extend(chains(a,ne,e,tid,track))
    except (ValueError,IndexError,struct.error) as exc:
        if gaps is None:raise
        gaps.append(tid+'/arranger_chain '+str(exc))
    return result


def chains(a,ne,e,tid,track):
    result=[]
    _,p=a.attributes(ne,e,True)
    _,_,_,p=a.archive.obj(p,e)
    # MTrack tail: 12 fixed bytes, one native object slot, 2 bytes of flags.
    # RIFF and RIF2 have different widths, and that slot can be an inline object.
    p+=12
    if a.archive.uint(p,a.width,e):
        _,_,_,p=a.archive.obj(p,e)
    else:
        p+=a.width
    count=a.archive.uint(p+2,4,e)
    p+=6
    need(count<=(e-p)//a.width,'Invalid arranger chain count')
    for j in range(count):
        cls,b,z,p=a.archive.obj(p,e)
        need(cls=='MPlayOrderList','Unknown arranger chain')
        n=a.archive.uint(b+2,4,z)
        vals=dict(stored_entry_count=n,entries_decoded=(n==0))
        r=Row(f'{tid}/chain{j}',track,'arranger_chain',vals)
        if n==0:
            name,q=a.text(b+6,z)
            if q<z:_,q=a.text(q,z)
            need(q==z,'Unknown empty chain layout')
            vals.update(name=name,entries=[])
            if name:r.setters['name']=rename_slot(a.offset+b+10,name)
        result.append(r)
    return result


def validate_edits(idx,changes):
    # Two individually valid moves can still overlap when applied together.
    groups={key.rsplit('/',1)[0] for key,fields in changes.items()
            if idx.rows[key].kind=='arranger_section' and ('start_tick' in fields or 'length_ticks' in fields)}
    if not groups:
        return
    last={}
    for r in idx.rows.values():
        if r.kind!='arranger_section':continue
        tid=r.id.rsplit('/',1)[0]
        if tid not in groups:continue
        v={**r.values,**changes.get(r.id,{})}
        end=v['start_tick']+v['length_ticks']
        need(v['start_tick']>=last.get(tid,0) and end<=getattr(r,'section_limit',-1),
             'Final arranger sections must remain ordered, inside the track and non-overlapping')
        last[tid]=end
