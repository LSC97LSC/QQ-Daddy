"""Verified copy-only edits to independent, musical-time point markers."""
from native_document import Node, pack, string
from native_events import need
from native_score import geometry
from parameter_model import number


def title(x):
    need(isinstance(x,str) and '\0' not in x and len(x.encode('utf8'))<=1024,
         'Expected a marker label of up to 1024 UTF-8 bytes')
    return x


def point(width,mid,tick,name):
    # Fresh, empty marker metadata. Never copy another marker's private payload.
    return Node('MMarkerEvent',string(name)+pack('I',mid)+geometry(0,tick,0)+bytes(width)+
                pack('I4sH',1,b'AMAt',0x22),Node('FAttributes',bytes(4)))


def points(a,track):
    need(track is not None and track.kind=='marker' and not track.protected,'Expected an existing point marker track ID')
    _,_,start,end,_,_,_=track.row
    _,origin,length,_=a.geometry(start,end)
    _,_,attrs,stop=a.archive.node(start,end)
    mode,_,count_pos=a.domain(attrs,stop)
    need(origin==0 and mode==0,'Marker track must use musical ticks with a zero origin')
    items={}
    for typ,b,z,_,_ in a.events(attrs,stop):
        need(typ=='MMarkerEvent','Range markers are not supported by edit_markers')
        name,pos=a.text(b,z)
        mid=a.archive.uint(pos,4,z)
        _,tick,size,_=a.geometry(pos+4,z)
        need(mid>0 and mid not in items and size==0 and 0<=tick<=length,'Invalid or ambiguous point marker')
        items[mid]=(tick,name,b,pos)
        need(len(items)<=10000,'Too many markers for a verified edit')
    return items,count_pos,stop,length


def stage(a,graph,tree,q):
    from native_create import keys
    keys(q,'op source source_sha256 destination track_id changes')
    tid=q.get('track_id')
    need(type(tid)==str,'Supply track_id from track_tree')
    track=tree.by_id.get(tid)
    current,first,last,limit=points(a,track)
    need(graph.versions.get('MMarkerEvent',0)==0 and graph.versions.get('FAttributes',0)==0,
         'Unmeasured marker metadata version')
    graph.versions.setdefault('FAttributes',0)
    # Only touch a locally owned list. Shared event identity outside it must be retained.
    bodies={v[2] for v in current.values()}
    nodes={graph.by_body[b] for b in bodies}
    from collections import Counter
    uses=Counter(node for entries in graph._entries.values() for _,_,node in entries if node in nodes)
    need(all(uses[node]==1 for node in nodes),'Marker referenced by other objects')
    original={mid:(v[0],v[1]) for mid,v in current.items()}
    desired=original.copy()
    changes=q.get('changes')
    need(isinstance(changes,list) and 0<len(changes)<=2048,'Expected 1..2048 marker edits')
    touched=set()
    for item in changes:
        need(isinstance(item,dict),'Expected a marker change')
        mid=number(item.get('marker_id'),1,0x7fffffff,True)
        need(mid not in touched,'Duplicate marker change')
        touched.add(mid)
        action=item.get('action')
        if action=='add':
            keys(item,'action marker_id start_tick name')
            need(mid not in current,'Marker ID already exists')
            desired[mid]=(number(item.get('start_tick'),0,limit),title(item.get('name','')))
        else:
            need(action in ('delete','update') and mid in current,'Expected update or delete of a known marker_id')
            prior=original[mid]
            need((number(item.get('expect_start_tick'),0,limit),title(item.get('expect_name')))==prior,
                 'Marker has changed. Query marker again.')
            allowed='action marker_id expect_start_tick expect_name'
            if action=='delete':
                keys(item,allowed)
                del desired[mid]
            else:
                keys(item,allowed+' start_tick name')
                desired[mid]=(number(item.get('start_tick',prior[0]),0,limit),title(item.get('name',prior[1])))
                need(desired[mid]!=prior,'No change to marker')
    order=sorted(desired,key=lambda k:desired[k][0])
    need(len(desired)<=10000 and len(set(t for t,_ in desired.values()))==len(desired),
         'Use distinct ticks for point markers and at most 10000 markers')
    output=[pack('I',len(order))]
    for mid in order:
        tick,name=desired[mid]
        if mid not in current:
            output.append(point(a.width,mid,tick,name))
            continue
        old,oldname,b,pos=current[mid]
        if name!=oldname:
            graph.replace_range(b,pos,[string(name)])
        if tick!=old:
            graph.replace_range(pos+6,pos+14,[pack('d',tick)])
        output.append(graph.by_body[b])
    graph.replace_range(first,last,output)

    def verify(check,checked,readback):
        actual,_,_,_=points(check,readback.by_id.get(tid))
        need(list(actual)==order and {k:v[:2] for k,v in actual.items()}==desired,'Marker read-back mismatch')
        return dict(track_id=tid,markers=len(actual),added=len(desired.keys()-original.keys()),
                    deleted=len(original.keys()-desired.keys()),updated=sum(
                        original[k]!=desired[k] for k in original.keys() & desired.keys()),
                    readback_verified=True,host_open_verified=False)
    return verify


def prepare(item,bpm):
    """Only point markers and independent timeline sections, no playback-order programming."""
    from native_create import keys,text
    keys(item,'type name events')
    marker=item['type']=='marker'
    events=item.get('events',[])
    need(type(events)==list and len(events)<=10000,'Expected up to 10000 timeline events')
    result=[]
    end=0
    ids=set()
    for ev in events:
        keys(ev,'start_tick name marker_id' if marker else 'start_tick length_ticks name')
        tick=number(ev.get('start_tick'),0,86400*bpm*8)
        if marker:
            mid=number(ev.get('marker_id'),1,0x7fffffff,True)
            need(mid not in ids and (not result or tick>end),'Expected unique marker IDs and ascending point markers')
            ids.add(mid)
            result.append(dict(start_tick=tick,name=title(ev.get('name','')),marker_id=mid))
            end=tick
        else:
            length=number(ev.get('length_ticks'),1e-8,86400*bpm*8-tick)
            need(tick>=end,'Arranger sections cannot overlap or change order')
            end=tick+length
            result.append(dict(start_tick=tick,length_ticks=length,name=text(ev.get('name'))))
    return result,end/(8*bpm)


def timeline_node(seed,spec,ticks):
    from native_document import Abstract
    marker=spec['type']=='marker'
    events=spec['events']
    listing=Node('MListNode',string(spec['name']),pack('I',0),seed.nodes[611],seed.nodes[708],pack('I',len(events)))
    device=Node('MTrack',pack('HQ',2,0))
    if marker:
        listing.parts.extend(point(8,m['marker_id'],m['start_tick'],m['name']) for m in events)
        return Node('MMarkerTrackEvent',geometry(1,0,ticks),listing,bytes(4),device,pack('IQQ',42,0,0))
    seed.index['versions'].update(MPlayRangeTrackEvent=0,MPlayRangeEvent=0,CmLinkedList=0,MPlayOrderList=0)
    for section in events:
        listing.parts.append(Node('MPlayRangeEvent',geometry(0,section['start_tick'],section['length_ticks']),
                                  bytes(8),bytes(4),string(section['name'])))
    chain=Node('MPlayOrderList',pack('HI',1,0),string('Chain 1'),string(''))
    return Node('MPlayRangeTrackEvent',geometry(0,0,ticks),listing,bytes(4),device,
                pack('IQQHI',42,0,0,1,1),Abstract('CmLinkedList'),chain,chain)


def check_timeline(a,row,spec):
    from parameter_arranger import arranger
    if spec['type']=='arranger':
        _,name,t,ne=a.archive.node(row[2],row[3])
        rows=arranger(a,(*row[:4],t,ne,row[6]),'check',name)
        need(rows[-1].kind=='arranger_chain' and rows[-1].values['stored_entry_count']==0,'Unexpected chain')
        got=[r.values for r in rows[:-1]]
    else:
        _,_,t,ne=a.archive.node(row[2],row[3])
        got=[]
        for k,b,z,mode,_ in a.events(t,ne):
            name,p=a.text(b,z)
            _,tick,length,_=a.geometry(p+4,z)
            need(k=='MMarkerEvent' and mode==0 and length==0,'Unexpected point marker')
            got.append(dict(name=name,marker_id=a.archive.uint(p,4,z),start_tick=tick))
    need(got==spec['events'],'Native timeline events differ after write')
