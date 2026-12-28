"""Loss-averse edits of a single embedded REAPER MIDI source. Ticks are source-local."""
from collections import defaultdict, Counter
from dataclasses import dataclass
import re

from parameter_model import Row, number
from mcp_mixdown import need

END = 0x7fffffff
FIELDS = {
    'note': dict(start_tick=(0, END), duration_ticks=(1, END), channel=(1,16), pitch=(0,127), velocity=(1,127)),
    'cc': dict(start_tick=(0, END), channel=(1,16), controller=(0,119), value=(0,127)),
    'pitch_bend': dict(start_tick=(0, END), channel=(1,16), value=(0,16383)),
}


for k in ('cc','pitch_bend'):
    FIELDS[k].update(shape=(0,5),tension=(-1,1))


def validate(kind, values):
    if kind in ('cc','pitch_bend'):
        values=dict({'shape':0,'tension':0},**values)
        need(values['shape']==5 or values['tension']==0,'Tension requires shape 5')
    need(kind in FIELDS and set(values)==set(FIELDS[kind]),'Check MIDI event fields for '+str(kind))
    return {k:number(values[k], *limits, k!="tension") for k,limits in FIELDS[kind].items()}


def check(rows, end):
    notes = defaultdict(list)
    hits = set()
    for kind, v in rows:
        at, ch = v['start_tick'], v['channel']
        need(at < end,'MIDI starts outside its source')
        if kind=='note':
            stop=at+v['duration_ticks']
            need(stop<=end,'Note extends past the MIDI source end')
            notes[ch,v['pitch']].append((at,stop))
        else:
            key=(at,ch,kind,v.get('controller'))
            need(key not in hits,'Ambiguous simultaneous MIDI controls')
            hits.add(key)
    for spans in notes.values():
        last=-1
        for a,b in sorted(spans):
            need(a>=last,'Overlapping notes on the same pitch and channel')
            last=b


def message(kind, v, off=False, release=0, zero_vel=False):
    ch=v['channel']-1
    if kind=='note':
        return ((0x80 if off and not zero_vel else 0x90)+ch,v['pitch'],release if off else v['velocity'])
    if kind=='cc':
        return 0xB0+ch,v['controller'],v['value']
    return 0xE0+ch,v['value']&127,v['value']>>7


@dataclass
class Event:
    tick: int
    raw: bytes
    msg: tuple
    mode: bytes
    # Retain selection, muted flags, attached CC shapes, raw SysEx/text payloads and line endings.
    def line(self,delta,msg):
        head,sep,tail=self.raw.partition(b'\n')
        parts=list(re.finditer(rb'\S+',head))
        changes=[]
        if int(parts[1][0])!=delta:
            changes.append((parts[1],str(delta).encode()))
        if msg!=self.msg:
            changes.extend((parts[i+2],('%02x'%v).encode()) for i,v in enumerate(msg) if v!=self.msg[i])
        for m,b in reversed(changes):
            head=head[:m.start()]+b+head[m.end():]
        return head+sep+tail


def shaped(event,v,pad,nl):
    if 'shape' not in v:return event
    raw=event.raw.split(b'\n',1)[0].rstrip(b'\r')+nl
    if v['shape']!=0:
        raw+=pad+(b'ENV %d 0 %.17g'%(v['shape'],v['tension']))+nl
    return Event(event.tick,raw,event.msg,event.mode)


def fresh(tick,msg,pad,nl):
    return Event(tick, pad+b'E 0 '+(b'%02x %02x %02x'%msg)+nl,msg,b'E')


class Midi:
    def __init__(self,doc,clip,source):
        self.clip=clip.id
        self.events=[]
        self.rows={}
        self.ppq=number(int(doc.args(source,'HASDATA')[1]),1,10000000,True)
        args=doc.args(source,'HASDATA')
        need(args[0]==b'1' and args[2:]==[b'QN'],'Only embedded quarter-note MIDI is editable')
        nested={c.start:c for c in source.children}
        lines=doc.lines
        tick=0
        stop=None
        i=source.start+1
        active={}
        while i<source.end:
            line=lines[i].split()
            if not line or line[0] not in (b'E',b'e',b'Em',b'em',b'<X',b'<x',b'<Xm',b'<xm'):
                need(i not in nested and (not line or line[0] in (b'HASDATA',b'CCINTERP',b'POOLEDEVTS',b'GUID',b'IGNTEMPO',
                    b'SRCCOLOR',b'EVTFILTER',b'CHASE_CC_TAKEOFFS',b'CFGEDIT',b'CFGEDITVIEW',b'VELLANE',b'KEYSNAP',
                    b'CUSTOM_NOTE_ORDER',b'BANKPROGRAMFILE',b'CCLANE',b'OUTCH')),
                    'Unrecognized MIDI source field. Keep the original source unchanged.')
                i+=1
                continue
            if not self.events:
                self.start=i
            else:
                need(stop==i,'Non-contiguous MIDI events')
            tick+=number(int(line[1]),0,END,True)
            need(tick<=END and len(self.events)<500000,'MIDI source too large')
            ref=len(self.events)
            mode=line[0]
            if i in nested:
                stop=nested[i].end+1
                msg=None
            else:
                need(len(line)==5 and all(re.fullmatch(rb'[0-9a-fA-F]{2}',x) for x in line[2:]),'Unsupported MIDI event bytes')
                msg=tuple(int(x,16) for x in line[2:])
                st,key,val=msg
                need(128<=st<240 and key<128 and val<128,'Invalid MIDI message')
                tag,ch=st>>4,(st&15)+1
                pair=(ch,key)
                if tag==9 and val:
                    need(pair not in active,'Overlapping MIDI note pairs')
                    active[pair]=(ref,tick,val)
                elif tag==8 or tag==9:
                    need(pair in active,'Unmatched note-off')
                    first,at,vel=active.pop(pair)
                    self.rows[first]=('note',dict(start_tick=at,duration_ticks=tick-at,channel=ch,pitch=key,velocity=vel),ref)
                elif tag==11 and key<120:
                    self.rows[ref]=('cc',dict(start_tick=tick,channel=ch,controller=key,value=val),None)
                elif tag==14:
                    self.rows[ref]=('pitch_bend',dict(start_tick=tick,channel=ch,value=key+128*val),None)
                stop=i+1
                if stop<source.end and lines[stop].lstrip().startswith(b'ENV '):
                    need(tag in (11,14),'Unexpected CC shape')
                    env=lines[stop].split()
                    need(len(env)==4 and env[1].isdigit() and env[2]==b'0' and ref in self.rows,'Unexpected CC shape data')
                    self.rows[ref][1].update(shape=int(env[1]),tension=float(env[3]))
                    stop+=1
            self.events.append(Event(tick,b''.join(lines[i:stop]),msg,mode))
            i=stop
        need(not active and self.events and self.events[-1].msg and self.events[-1].msg[0]>>4==11
             and self.events[-1].msg[1:]==(123,0) and tick>0,'Missing source end or unmatched notes')
        self.stop=stop
        self.end=tick
        self.pad=doc.pad(self.start)
        self.nl=doc.nl
        self.ids={}
        for n in sorted(self.rows):
            kind,v,last=self.rows[n]
            self.rows[n]=(kind,validate(kind,v),last)
            self.ids[clip.id+'/m'+str(n)]=n
        check([(k,v) for k,v,_ in self.rows.values()],self.end)

    def index(self,idx,clip,lock):
        clip.values.update(ppq=self.ppq,source_ticks=self.end,midi_editable=not lock)
        for rid,n in self.ids.items():
            kind,v,last=self.rows[n]
            values=dict(v,clip_id=clip.id,ppq=self.ppq,muted=self.events[n].mode.endswith(b'm'))
            row=idx.add(Row(rid,clip.track,kind,values))
            if not lock:
                row.setters.update(dict.fromkeys(v,True))

    def content(self):
        return Counter((k,tuple(sorted(v.items()))) for k,v,_ in self.rows.values())

    def change(self, edits, deletes, inserts):
        rows=[]
        data={}
        dropped=set()
        shapes={}
        extras=[]
        for rid,n in self.ids.items():
            kind,v,last=self.rows[n]
            if rid in deletes:
                dropped.add(n)
                if last is not None:
                    dropped.add(last)
                continue
            new=validate(kind,dict(v,**edits.get(rid,{})))
            rows.append((kind,new))
            if rid not in edits:
                continue
            if 'shape' in new and (new['shape'],new['tension'])!=(v['shape'],v['tension']):
                shapes[n]=shaped(self.events[n],new,self.pad,self.nl)
            data[n]=(new['start_tick'],message(kind,new))
            if last is not None:
                off=self.events[last].msg
                data[last]=(new['start_tick']+new['duration_ticks'],message(kind,new,True,off[2],off[0]>>4==9))
        for kind,values in inserts:
            v=validate(kind,values)
            rows.append((kind,v))
            extras.append(shaped(fresh(v['start_tick'],message(kind,v),self.pad,self.nl),v,self.pad,self.nl))
            if kind=='note':
                extras.append(fresh(v['start_tick']+v['duration_ticks'],message(kind,v,True),self.pad,self.nl))
        check(rows,self.end)
        events=[]
        for i,e in enumerate(self.events+extras):
            if i in dropped:continue
            at,msg=data.get(i,(e.tick,e.msg))
            events.append((at,i,shapes.get(i,e),msg))
        events.sort(key=lambda u:(u[0],u[1]==len(self.events)-1))
        # Resolve same-pitch joins without reordering CC, program and text events otherwise.
        starts={}
        for j,(at,i,e,msg) in enumerate(events):
            if not msg:continue
            k=(at,msg[0]&15,msg[1])
            if msg[0]>>4==9 and msg[2]:
                starts[k]=j
            elif msg[0]>>4 in (8,9) and k in starts:
                a=starts[k]
                events[a],events[j]=events[j],events[a]
        out=[]
        prev=0
        for at,i,e,msg in events:
            out.append(e.line(at-prev,msg))
            prev=at
        return b''.join(out),Counter((k,tuple(sorted(v.items()))) for k,v in rows)
