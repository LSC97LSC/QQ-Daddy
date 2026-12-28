"""SMF 0/1 readers preserve original running status, meta data and unknown chunks."""
from bisect import bisect_right
from collections import defaultdict
import hashlib
import struct

from parameter_model import Index, Row, number, scalar


def vlq(data,pos,end):
    start=pos
    value=0
    for _ in range(4):
        if pos>=end:break
        byte=data[pos]
        pos+=1
        value=(value<<7)|(byte&127)
        if byte<128:return value,start,pos
    raise ValueError('Invalid MIDI variable-length field')


def packed(value):
    if not 0<=value<=0x0fffffff:raise ValueError('MIDI delta out of range')
    out=[value&127]
    value>>=7
    while value:
        out.append(128|(value&127))
        value>>=7
    return bytes(reversed(out))


def read(path):
    data=path.read_bytes()
    if len(data)<14 or data[:4]!=b'MThd':raise ValueError('Expected a Standard MIDI File')
    size,fmt,tracks,ppq=struct.unpack_from('>IHHH',data,4)
    if size<6 or fmt not in (0,1) or not tracks or (fmt==0 and tracks!=1) or not 0<ppq<32768:
        raise ValueError('Expected synchronous PPQ MIDI format 0 or 1')
    idx=Index()
    idx.sha=hashlib.sha256(data).hexdigest()
    idx.ppq=ppq
    p=8+size
    count=0
    tempos=[]
    chunks=[]
    while p<len(data):
        if p+8>len(data):raise ValueError('Truncated MIDI chunk')
        kind=data[p:p+4]
        n=struct.unpack_from('>I',data,p+4)[0]
        end=p+8+n
        if end>len(data):raise ValueError('Invalid MIDI chunk size')
        if kind==b'MTrk':
            chunk=parse_track(idx,data,p,end,count,tempos)
            chunks.append(chunk)
            count+=1
        p=end
    if count!=tracks:raise ValueError('MIDI track count mismatch')
    # Integrate elapsed time once per tempo point; same-tick events retain file order.
    changes=[(0,500000),*sorted(tempos,key=lambda pair:pair[0])]
    timeline=[]
    old_tick=sec=0
    old_us=500000
    for tick,us in changes:
        sec+=(tick-old_tick)*old_us/(ppq*1e6)
        timeline.append((tick,sec,us))
        old_tick,old_us=tick,us
    idx.clock=[(us/1e6,sec,t,0) for t,sec,us in timeline]
    ticks=[r[0] for r in timeline]
    for row in idx.rows.values():
        if row.tick is not None:
            t,sec,us=timeline[bisect_right(ticks,row.tick)-1]
            row.second=sec+(row.tick-t)*us/(ppq*1e6)
    def delta_edits(buf, changed):
        edits=[]
        for header,end,events in chunks:
            prev=0
            size_change=0
            for original,pos,stop,rid,field in events:
                tick=changed.get(rid,{}).get(field,original)
                if tick<prev:raise ValueError('Requested time crosses another stored MIDI event')
                if tick-prev!=vlq(buf,pos,stop)[0]:
                    enc=packed(tick-prev)
                    edits.append((pos,stop-pos,enc))
                    size_change+=len(enc)-(stop-pos)
                prev=tick
            if size_change:
                edits.append((header+4,struct.pack('>I',end-header-8+size_change)))
        return edits
    idx.finalizers.append(delta_edits)
    return idx


def parse_track(idx,data,header,end,track,tempos):
    p=header+8
    tick=running=0
    tid=f't{track}'
    name=tid
    events=[]
    notes=defaultdict(list)
    rows=[]
    eot=False
    while p<end:
        delta,pos,p=vlq(data,p,end)
        stop=p
        tick+=delta
        if p>=end:raise ValueError('Missing MIDI event')
        tag=data[p]
        if tag>=128:p+=1
        elif running:tag=running
        else:raise ValueError('Missing MIDI running status')
        rid=f'{tid}/e{len(events)}'
        field='start_tick'
        row=None
        if tag==255 or tag in (240,247):
            running=0
            typ=None
            if tag==255:
                if p>=end:raise ValueError('Truncated MIDI meta event')
                typ=data[p];p+=1
            n,_,p=vlq(data,p,end)
            if p+n>end:raise ValueError('Truncated meta or SysEx event')
            payload=data[p:p+n]
            if typ==3 and name==tid:name=payload.decode('utf8','replace')
            if typ==0x51 and n==3:
                us=int.from_bytes(payload,'big')
                if not us:raise ValueError('Invalid MIDI tempo')
                tempos.append((tick,us))
                def bpm(v,at=p):
                    us=round(60000000/number(v,4,1000))
                    return [(at,us.to_bytes(3,'big'))]
                row=Row(rid,name,'tempo',dict(bpm=60000000/us),tick,setters={'bpm':bpm})
            elif typ==0x58 and n==4:
                if not payload[0] or payload[1]>7:raise ValueError('Invalid MIDI meter')
                def denominator(v,at=p+1):
                    v=number(v,1,128,True)
                    if v&(v-1):raise ValueError('Expected a power-of-two denominator')
                    return [(at,bytes([v.bit_length()-1]))]
                row=Row(rid,name,'meter',dict(numerator=payload[0],denominator=1<<payload[1]),tick,
                        setters=dict(numerator=scalar(p,'>B',1,255),denominator=denominator))
            elif typ in (1,5,6,7):row=Row(rid,name,'text',dict(meta_type=typ,text=payload.decode('utf8','replace')),tick)
            if typ==47:
                if n or p!=end:raise ValueError('Invalid end-of-track event')
                eot=True
            p+=n
        elif 0x80<=tag<=0xef:
            running=tag
            op,ch=tag>>4,tag&15
            count=1 if op in (12,13) else 2
            if p+count>end or any(v>=128 for v in data[p:p+count]):raise ValueError('Invalid MIDI message')
            d1=data[p]
            d2=data[p+1] if count==2 else None
            key=(ch,d1)
            if op==9 and d2:
                row=Row(rid,name,'note',dict(channel=ch+1,pitch=d1,velocity=d2,start_tick=tick),tick,
                        setters={'velocity':scalar(p+1,'>B',1,127)})
                pending=notes[key]
                if pending:
                    idx.gaps.append(rid+' overlapping same-pitch note; pairing is ambiguous')
                    for note in pending:note[2]=True
                pending.append([row,p,bool(pending)])
            elif op==8 or (op==9 and d2==0):
                if notes[key]:
                    on,on_pos,ambiguous=notes[key].pop(0)
                    if not ambiguous:
                        rid,field=on.id,'end_tick'
                        on.values[field]=tick
                        def pitch(v,a=on_pos,b=p):
                            v=bytes([number(v,0,127,True)])
                            return [(a,v),(b,v)]
                        on.setters.update(pitch=pitch,start_tick=time_edit,end_tick=time_edit)
                else:idx.gaps.append(rid+' unpaired note-off')
            elif op==11:
                row=Row(rid,name,'cc',dict(channel=ch+1,controller=d1,value=d2,start_tick=tick),tick,
                        setters=dict(value=scalar(p+1,'>B',0,127),controller=scalar(p,'>B',0,127),start_tick=time_edit))
            else:
                row=Row(rid,name,{10:'poly_pressure',12:'program',13:'aftertouch',14:'pitch_bend'}[op],
                        dict(channel=ch+1,data1=d1,data2=d2),tick)
            if row and row.kind=='program':
                row.values['program']=d1
                row.setters['program']=scalar(p,'>B',0,127)
            if row and row.kind=='pitch_bend':
                row.values['bend']=((d2<<7)|d1)-8192
                def bend(v,at=p):
                    v=number(v,-8192,8191,True)+8192
                    return [(at,bytes((v&127,v>>7)))]
                row.setters['bend']=bend
            if row and row.kind in ('poly_pressure','aftertouch'):
                key='data2' if count==2 else 'data1'
                row.setters[key]=scalar(p+count-1,'>B',0,127)
            p+=count
        else:raise ValueError('Unsupported SMF event status')
        events.append((tick,pos,stop,rid,field))
        if row:rows.append(row)
    if not eot:raise ValueError('Missing end-of-track')
    for pending in notes.values():
        for row,_,_ in pending:idx.gaps.append(row.id+' unpaired note-on')
    idx.add(Row(tid,name,'track',dict(events=len(events))))
    for row in rows:
        row.track=name
        idx.add(row)
    return header,end,events


def time_edit(v):
    if type(v)!=int:raise ValueError('MIDI ticks must be integers')
    number(v,0,2**52,True)
    return []
