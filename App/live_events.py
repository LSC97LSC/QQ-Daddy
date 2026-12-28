"""Structural edits on a saved Arrangement. Note IDs are scoped to a single clip."""
from collections import Counter
from live_set import safe_text, value, num, flag, need, number, convert, TEXT, changed

def snapshot(idx,clip):
    return {k:dict(r.values) for k,r in idx.rows.items() if idx.parents.get(k)==clip}

def state(notes):
    return Counter((int(v['note_id']),v['pitch'],float(v['Time']),float(v['Duration']),float(v['Velocity']),v.get('IsEnabled',True))
                   for v in notes.values())

def make_note(nid,time,dur,pitch,vel):
    pitch=number(pitch,0,127,True)
    time=number(time,0,1e8)
    dur=number(dur,.000001,1e8)
    vel=number(vel,1,127)
    raw=(f'<MidiNoteEvent Time="{time}" Duration="{dur}" Velocity="{vel}" VelocityDeviation="0" OffVelocity="64" Probability="1" IsEnabled="true" NoteId="{nid}" />').encode()
    return raw,dict(note_id=nid,pitch=pitch,Time=time,Duration=dur,Velocity=vel)

def lane_xml(i,pitch,notes):
    return f'<KeyTrack Id="{i}"><Notes>'.encode()+b''.join(notes)+f'</Notes><MidiKey Value="{pitch}" /></KeyTrack>'.encode()

def notes(idx,clip,ops):
    c=idx.byrow.get(clip)
    need(clip in idx.clips and c.tag=='MidiClip','Query a MIDI clip first')
    store=c.find('Notes/KeyTracks')
    need(store is not None and c.find('Notes/NoteIdGenerator/NextId') is not None,'Requires a Live clip with a note ID generator')
    prev=snapshot(idx,clip)
    ids=[int(v['note_id']) for v in prev.values() if v['note_id'] is not None]
    nid=int(value(c,'Notes/NoteIdGenerator/NextId'))
    need(len(set(ids))==len(prev) and nid>max(ids,default=-1) and nid+len(ops)<2147483647,'Invalid Live note IDs')
    need(not c.findall('Notes/PerNoteEventStore/EventLists/*'),'Preserve per-note expression. Edit this clip inside Live.')
    edits=[]
    lanes={}
    for lane in store:
        key=int(value(lane,'MidiKey',-1))
        need(lane.tag=='KeyTrack' and 0<=key<=127 and key not in lanes and lane.get('Id') is not None,'Ambiguous key track')
        lanes[key]=lane
    lid=max([int(n.get('Id')) for n in lanes.values()],default=-1)+1
    affected=set()
    data={k:idx.raw(idx.byrow[k]) for k in prev}
    for op in ops:
        if op.get('op')=='add' and set(op)=={'op','pitch','time','duration','velocity'}:
            k='new'+str(nid)
            data[k],prev[k]=make_note(nid,op['time'],op['duration'],op['pitch'],op['velocity'])
            nid+=1
        else:
            k=op.get('id')
            need(k in prev and idx.parents.get(k)==clip and k not in affected,'Missing, repeated or foreign note')
            affected.add(k)
            v=prev[k]
            need(str(op.get('note_id'))==str(v['note_id']),'Check NoteId')
            if op.get('op')=='delete' and set(op)=={'op','id','note_id'}:
                del prev[k]
            else:
                need(op.get('op')=='pitch' and set(op)=={'op','id','note_id','pitch'},'Invalid note edit')
                v['pitch']=number(op['pitch'],0,127,True)
    idx.setval(edits,c,'Notes/NoteIdGenerator/NextId',nid)
    items={}
    for k,v in prev.items():
        items.setdefault(v['pitch'],[]).append((v['Time'],int(v['note_id']),data[k]))
    new=[]
    for pitch in sorted(set(items)|set(lanes)):
        rows=[r[2] for r in sorted(items.get(pitch,[]))]
        if pitch not in lanes:
            new.append(lane_xml(lid,pitch,rows));lid+=1
        else:
            container=lanes[pitch].find('Notes')
            need(container is not None and all(n.tag=='MidiNoteEvent' for n in container) and not container.attrib,'Unknown note container')
            if rows!=[idx.raw(n) for n in container]:
                idx.replace(edits,container,b'<Notes>'+b''.join(rows)+b'</Notes>')
    if new:idx.insert(edits,store,b''.join(new))
    expected=state(prev)
    def verify(back):
        need(expected==state(snapshot(back,clip)),'Changed note count, pitch, ID or timing')
        need(int(value(back.byrow[clip],'Notes/NoteIdGenerator/NextId'))==nid,'Wrong next note ID')
    return edits,verify,dict(notes=len(prev),verified_changes=len(ops))

def markers(idx,ops):
    loc=idx.locators
    need(loc is not None,'Save a locator in Live first')
    nxt=max([int(n.get('Id')) for n in loc if n.tag=='Locator'],default=-1)+1
    expected={r.id:(r.values['Value'],r.values['time']) for r in idx.markers}
    insert=[]
    edits=[]
    for op in ops:
        if op.get('op')=='add' and set(op)=={'op','name','time'}:
            t=number(op['time'],0,1e8)
            name=convert(op['name'],TEXT,True)
            need(name.strip() and not any(t==v[1] for v in expected.values()),'Empty or coincident locator')
            expected[str(nxt)]=(name,t)
            insert.append(f'<Locator Id="{nxt}"><LomId Value="0" /><Time Value="{t}" /><Name Value="'.encode()+safe_text(name)+b'" /><Annotation Value="" /><IsSongStart Value="false" /></Locator>')
            nxt+=1
        else:
            k=op.get('id')
            need(set(op)=={'op','id','name','time'} and op['op']=='delete' and k in idx.rows and k in expected and
                 expected[k]==(op['name'],op['time']) and not flag(idx.byrow[k],'IsSongStart'),'Invalid or protected locator')
            idx.replace(edits,idx.byrow[k],b'')
            del expected[k]
    if insert:idx.insert(edits,loc,b''.join(insert))
    def verify(back):
        need(Counter(expected.values())==Counter((r.values['Value'],r.values['time']) for r in back.markers),'Locator mismatch')
    return edits,verify,dict(locators=len(expected),verified_changes=len(ops))

def edit(idx,q):
    ops=q['edits']
    need(isinstance(ops,list) and 1<=len(ops)<=2048 and all(type(e)==dict for e in ops),'Use 1..2048 edits')
    if q['op']=='als.notes':return notes(idx,q['clip_id'],ops)
    need(q['op']=='als.markers','Unknown Live operation')
    return markers(idx,ops)
