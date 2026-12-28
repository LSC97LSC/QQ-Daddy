"""Native MIDI CC operations on copies. JSON channels are one-based."""
from native_document import pack
from native_events import need
from parameter_model import number


def parse_cc(rows,unit):
    from native_create import keys
    need(isinstance(rows,list) and len(rows)<=100000,'Expected an array of at most 100000 CC events')
    parsed=[]
    for row in rows:
        keys(row,unit+' controller value channel')
        parsed.append({unit:number(row.get(unit),0,86400 if unit=='start' else 1e12),
            'controller':number(row.get('controller'),0,127,True),
            'value':number(row.get('value'),0,127,True),
            'channel':number(row.get('channel',1),1,16,True)})
    return sorted(parsed,key=lambda row:row[unit])


def encode_cc(c,tick):
    return pack('BdBBBHI4sHd',176,tick,c['channel']-1,c['controller'],c['value'],0,1,b'TDRH',4,c['value']/127)


def match_cc(row,c,tick):
    need(row.kind=='cc' and all(row.values[k]==c[k] for k in ('channel','controller','value'))
         and abs(row.tick-tick)<1e-6 and row.values.get('high_resolution')==c['value']/127,
         'MIDI CC controller, time, value or channel mismatch')

def event_types(g, pos):
    """14.0.41 declares the seven types only in the first nonempty Part."""
    entries=g._entries[g.by_body[pos]][2:]
    if entries:
        return {item.kind for _,_,item in entries if hasattr(item,'kind')}
    # Do not infer from arbitrary class names elsewhere or a later Part.
    from native_parts import TYPES, VERSIONS
    if g.versions.get('MMidiEvent')!=2 or g.versions.get('MMidiPart')!=2 or any(
            g.versions.get(t)!=VERSIONS[t] for t in TYPES):
        return set()
    if not hasattr(g,'_first_midi_table'):
        g._first_midi_table=min((g._ends[b] for b,n in g.by_body.items() if n.kind=='MMidiPart'
            and tuple(obj.kind for _,_,obj in g._entries[n][2:])==TYPES),default=len(g.data))
    return set(TYPES) if g._first_midi_table<=pos else set()


def _part(a,graph,tree,part_id):
    import re
    from parameter_native import midi_part
    ident=re.fullmatch(r'(t(?:0|[1-9][0-9]{0,6}))/e(0|[1-9][0-9]{0,6})',part_id) if isinstance(part_id,str) else None
    need(ident,'Use the tN/eM prefix of a note or CC ID from query')
    track=tree.by_id.get(ident[1])
    need(track is not None and not track.protected and track.kind in ('midi','instrument'),
         'Choose a MIDI or instrument track')
    _,_,s,e,*_=track.row
    need(a.geometry(s,e)[1]==0,'Unsupported track origin')
    _,_,attrs,limit=a.archive.node(s,e)
    events=list(a.events(attrs,limit))
    index=int(ident[2])
    need(index<len(events),'Missing MIDI Part')
    cls,b,z,mode,_=events[index]
    need(cls=='MMidiPartEvent' and mode==0 and s<b<z<=e,'Use an owned musical-time MIDI Part')
    _,start,length,offset=a.geometry(b,z)
    kind,pos,end,_=a.archive.obj(b+26,z)
    need(kind=='MMidiPart' and b<pos<end<=z,'Linked MIDI Parts must be made independent first')
    # References may also be held by another event or track. Never change
    # the backing Part of a shared copy or an alternate take.
    targets={graph.by_body[v] for v in (pos,b,a.archive.obj(s+26,e)[1])}
    refs=sum(1 for slots in graph._entries.values() for _,_,obj in slots if obj in targets)
    need(refs==len(targets),'Shared MIDI Part or event. Make an independent copy first.')
    _,p=a.text(pos,end)
    _,_,count_at=a.domain(p,end)
    spans=[]
    rows=midi_part(a,part_id,track.name,b,z,0,event_spans=spans)
    need(rows and all(x.tick<=y.tick for x,y in zip(rows,rows[1:])),
         'Select a nonempty MIDI Part with ordered events')
    need('MMidiController' in event_types(graph,pos),'Missing native controller declaration')
    return pos,count_at,rows,spans,start,length,offset


def merge(a,graph,tree,q):
    import bisect
    part_id=q.get('part_id')
    events=parse_cc(q.get('cc'),'start_tick')
    need(events,'At least one CC event is required')
    pos,at,rows,spans,start,length,offset=_part(a,graph,tree,part_id)
    need(len(rows)+len(events)<=1000000,'Too many events in a Part')
    seen={(round(r.tick,7),r.values['channel'],r.values['controller']) for r in rows if r.kind=='cc'}
    insertions={}
    times=[r.tick for r in rows]
    added={}
    for n,c in enumerate(events):
        tick=c['start_tick']
        need(start<=tick<start+length,'CC must be inside the chosen Part, in absolute project ticks')
        key=round(tick,7),c['channel'],c['controller']
        need(key not in seen,'Duplicate CC at this time and channel. Use apply for an existing event.')
        seen.add(key)
        i=bisect.bisect_left(times,tick)
        loc=spans[i][0] if i<len(spans) else spans[-1][1]
        local=tick-(start-offset)
        need(0<=local<=1e12,'Invalid local CC position')
        insertions.setdefault(loc,bytearray()).extend(encode_cc(c,local))
        added[n+i]=c
    graph.replace_range(at,at+4,[pack('I',len(rows)+len(events))])
    # The first event may start exactly at the end of a zero-length type
    # declaration. Bind insertions to the Part, never to that declaration.
    owner=graph.by_body[pos]
    slots=graph._entries[owner]
    j=0
    for ptr,body in insertions.items():
        while j<len(slots) and slots[j][1]<=ptr:j+=1
        need(at+4<=ptr<=graph._ends[pos] and (j==len(slots) or ptr<=slots[j][0]),
             'CC would cut through a nested object')
        graph._edits[owner].append((ptr,ptr,[bytes(body)]))

    def check(saved,read_graph,read_tree):
        _,_,out,_,*bounds=_part(saved,read_graph,read_tree,part_id)
        need(bounds==[start,length,offset] and len(out)==len(rows)+len(events),'Part bounds or count differ')
        old=iter(rows)
        for i,row in enumerate(out):
            if i in added:
                c=added[i]
                match_cc(row,c,c['start_tick'])
            else:
                before=next(old)
                need((row.kind,row.values)==(before.kind,before.values),'Existing MIDI event changed')
        return dict(part_id=part_id,added_cc=len(added),events_before=len(rows),events_after=len(out),
                    refresh_ids=True,unit='absolute_ticks',ppq=480)
    return check

