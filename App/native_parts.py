"""Saved CPR/NPR MIDI Parts. Keep the owning track, device and mixer untouched."""
from collections import Counter
from dataclasses import dataclass
import hashlib
import re
import struct

from native_cc import parse_cc, encode_cc
from native_create import keys, path_value, text
from native_document import Node, pack, string
from native_events import Arrangement, need
from native_score import geometry
from parameter_model import number
from parameter_native import midi_part

TYPES = ('MMidiNote', 'MMidiPolyPressure', 'MMidiAfterTouch', 'MMidiProgramChange',
         'MMidiController', 'MMidiPitchBend', 'MMidiSysex')
VERSIONS = dict(MMidiPartEvent=2, MPartNode=0, MMidiPart=2, MMidiEvent=2,
                **{k: int(k == 'MMidiNote') for k in TYPES})
TRAILER = pack('I4sHqiI', 1, b'treV', 1, 0, -1, 0)
COMMON = 'op source source_sha256 destination action track_id expect_name '
FIELDS = dict(create='name start_tick length_ticks notes cc', insert='part_id notes cc',
              move='part_id start_tick', copy='part_id start_tick')


@dataclass
class Part:
    ident: str
    start: float
    length: float
    offset: float
    flags: int
    body: int
    end: int
    inner: int
    stop: int
    tail: int
    name: str


class Lane:
    def __init__(self, a, track, *, inspect=False):
        need(track and (track.kind in ('midi', 'instrument') or (inspect and track.kind=='MDrumTrackEvent')) and not track.protected,
             'Choose an ordinary MIDI or instrument track from midi_parts.')
        self.track = track
        s, e = track.row[2:4]
        _, origin, self.length, offset = a.geometry(s, e)
        need(origin == offset == 0, 'Unsupported MIDI track origin or offset')
        kind, b, z, after = a.archive.obj(s + 26, e)
        need(kind == 'MListNode' and s < b <= z == after, 'Independent MIDI track list required')
        self.body, self.limit = b, z
        _, attrs = a.text(b, z)
        mode, _, self.at = a.domain(attrs, z)
        need(mode == 0, 'Only musical-time tracks are supported')
        self.parts = []
        self.patterns = []
        for i, (typ, x, y, _, _) in enumerate(a.events(attrs, z)):
            if typ == 'MPatternEvent':
                need(inspect,'Cannot restructure a Pattern lane. Convert Pattern to MIDI Part in a project copy first.')
                self.patterns.append(dict(id=f'{track.id}/e{i}',**a.pattern(x,y,mode)))
                continue
            need(typ == 'MMidiPartEvent', 'Unexpected MIDI track event type')
            flags, start, length, shift = a.geometry(x, y)
            kind, pos, end, tail = a.archive.obj(x+26, y)
            need(kind == 'MMidiPart', 'Expected an ordinary MIDI Part')
            name, _ = a.text(pos, end)
            self.parts.append(Part(f'{track.id}/e{i}', start, length, shift, flags, x, y,
                                   pos, end, tail, name))

    def bind(self, g, refs):
        self.node = g.by_body[self.body]
        need(refs[self.node] == 1, 'Shared track data cannot be changed')
        self.clock = tuple(n for p, _, n in g._entries[self.node] if p < self.at)
        need(tuple(k.kind for k in self.clock) == ('MTempoTrackEvent','MSignatureTrackEvent'),
             'Unsupported musical clock')
        need(all(x.start <= y.start for x,y in zip(self.parts,self.parts[1:])), 'Unordered MIDI Part list')
        self.items = [g.by_body[p.body] for p in self.parts]

    def write(self, g):
        need(len(self.items) <= 1000000, 'Too many Parts')
        g.replace_range(self.at, self.limit, [pack('I',len(self.items)), *self.items])


def midi_selector(a,track):
    """Return measured output for a plain MIDI track, never infer a plugin's routing."""
    if track.kind!='midi':
        return None
    from native_inventory import property_list_end
    try:
        ar=a.archive
        s,e=track.row[2:4]
        after=ar.obj(s+26,e)[3]
        def skip(_,at,limit):
            return ar.obj(at,limit)[3] if ar.uint(at,a.width,limit) else at+a.width
        cur=property_list_end(a.view,ar.uint,after,e,skip)
        cls,b,end,_=ar.obj(cur,e)
        if cls!='MMidiTrack' or not cur<b<end<=e or ar.uint(b,2,end)!=3:return None
        pos=b+2
        for extra in (4,0):
            pos+=4+ar.uint(pos,4,end)+extra
        stamp=pack('H',3)+string('All MIDI Inputs',False)+bytes(2)+string('All MIDI Inputs',False)
        if bytes(a.view[pos:pos+len(stamp)])!=stamp:return None
        pos+=len(stamp)
        if pos+12>=end or ar.obj(pos+12,end)[0]!='PMidiChannel':return None
        value=ar.uint(pos,4,end)
        return 'any' if value==0xffffffff else value+1 if 0<=value<16 else None
    except (ValueError,IndexError,struct.error):
        return None



def output_info(a,track):
    value=midi_selector(a,track)
    return dict(output_channel=value if isinstance(value,int) else None,
                output_mode='any' if value=='any' else 'fixed' if value else 'unknown')


def inventory(q):
    from native_arrange import TrackTree, NATIVE
    keys(q, 'op source track_id')
    with Arrangement(path_value(q.get('source'), NATIVE)) as a:
        tree = TrackTree(a)
        chosen = q.get('track_id')
        if 'track_id' in q:
            need(isinstance(chosen,str) and chosen in tree.by_id and tree.by_id[chosen].kind in ('midi','instrument','MDrumTrackEvent')
                 and not tree.by_id[chosen].protected, 'Use a MIDI or instrument track ID from track_tree')
        tracks = []
        for t in tree.by_id.values():
            if t.protected or t.kind not in ('midi','instrument','MDrumTrackEvent') or (chosen and chosen != t.id):
                continue
            row = dict(track_id=t.id, name=t.name, type=t.kind, **output_info(a,t))
            try:
                lane = Lane(a, t, inspect=True)
                if lane.patterns or t.kind=='MDrumTrackEvent':
                    row.update(patterns=lane.patterns,part_edits=False,steps_decoded=False)
                row.update(track_length_ticks=lane.length, parts=[
                    dict(part_id=p.ident,name=p.name,start_tick=p.start,length_ticks=p.length,
                         end_tick=p.start+p.length,offset_ticks=p.offset,flags=p.flags,
                         events=a.archive.uint(a.domain(a.text(p.inner,p.stop)[1],p.stop)[2],4,p.stop))
                    for p in lane.parts])
            except (ValueError, IndexError, struct.error) as e:
                row.update(unavailable=str(e))
            tracks.append(row)
        return dict(source_sha256=hashlib.sha256(a.mapping).hexdigest(), ppq=480,
                    scope='saved_file',tracks=tracks, write_preflight_done=False)


def _inputs(q, start, length):
    notes = q.get('notes', [])
    need(isinstance(notes,list) and len(notes) <= 100000, 'Expected up to 100000 notes')
    data = []
    for n in notes:
        keys(n, 'start_tick duration_ticks channel pitch velocity')
        tick = number(n.get('start_tick'),0,1e12)
        duration = number(n.get('duration_ticks'),.001,1e9)
        need(tick+duration <= start+length and tick+duration > tick, 'Note exceeds the selected Part')
        data.append(dict(start_tick=tick,duration_ticks=duration,pitch=number(n.get('pitch'),0,127,True),
                         velocity=number(n.get('velocity',96),1,127,True),
                         channel=number(n.get('channel',1),1,16,True)))
    data.extend(parse_cc(q.get('cc',[]),'start_tick'))
    need(data,'Provide notes or CC points')
    for r in data:
        need(start <= r['start_tick'] < start+length, 'Use absolute ticks inside the Part')
    return sorted(data,key=lambda r:(r['start_tick'],'pitch' in r))


def _key(e):
    field = 'pitch' if 'pitch' in e else 'controller'
    return round(e['start_tick'],7),e['channel'],field,e[field]


def _encode(e, tick):
    if 'pitch' not in e:
        return encode_cc(e,tick)
    from native_review import encode_note
    return encode_note(tick,e['channel']-1,e['pitch'],e['velocity'],e['duration_ticks'])


def _check_inputs(rows, events):
    need(len(rows)==len(events),'Wrong event count after save')
    for row, event in zip(rows,events):
        v=row.values
        need(_key(v)==_key(event) and row.kind==('note' if 'pitch' in event else 'cc'),
             'Unexpected MIDI event location after save')
        value='velocity' if 'pitch' in event else 'value'
        need(v[value]==event[value] and v.get('high_resolution')==event[value]/127,
             'MIDI event strength changed')
        if 'pitch' in event:
            need(abs(v['end_tick']-row.tick-event['duration_ticks'])<1e-6,'MIDI note duration changed')


def _check_part(a, g, refs, lane, p):
    need(lane.body < p.body < p.inner < p.stop <= p.end <= lane.limit and
         refs[g.by_body[p.body]] == refs[g.by_body[p.inner]] == 1,
         'Linked or shared Part. Use an independent copy first.')
    need(p.flags==0 and p.offset==0 and p.length>0 and p.start>=0 and g.data[p.tail:p.end]==TRAILER,
         'Only ordinary, untrimmed MIDI Parts with a known event trailer can be edited')
    part = g.by_body[p.inner]
    need(tuple(n for _,_,n in g._entries[part][:2])==lane.clock,'MIDI Part uses another clock')
    spans=[]
    rows=midi_part(a,p.ident,lane.track.name,p.body,p.end,0,event_spans=spans)
    need(rows and spans[-1][1]==p.stop and all(x.tick<=y.tick for x,y in zip(rows,rows[1:])),
         'Empty, unordered or extended MIDI Part. Original retained.')
    _,_,at=a.domain(a.text(p.inner,p.stop)[1],p.stop)
    return rows,spans,at


def _new(g, lane, start, length, name, count, payload):
    for kind,ver in VERSIONS.items():
        need(g.versions.setdefault(kind,ver)==ver, 'Unsupported native MIDI class version: '+kind)
    g.bases.setdefault('MMidiPart',['MPartNode'])
    g.bases.setdefault('MMidiNote',['MMidiEvent'])
    inner=Node('MMidiPart',string(name),pack('I',0),*lane.clock,pack('IB',count,len(TYPES)),
               *(Node(k) for k in TYPES),payload)
    return Node('MMidiPartEvent',geometry(0,start,length),inner,TRAILER)


def _original_bytes(g):
    data=g.data
    if g.legacy_midi_sizes:
        data=bytearray(data)
        for pos,n in g.legacy_midi_sizes.items():
            data[pos:pos+4]=pack('I',n)
    return data


def edit_parts(a,g,tree,q):
    """Stage exactly one operation. Undo it in the reopened graph to check all unrelated data."""
    from bisect import bisect_right
    action=q.get('action')
    need(isinstance(action,str) and action in FIELDS,'Choose create, insert, copy or move')
    keys(q,COMMON+FIELDS[action])
    original_bases=dict(g.bases)
    refs=Counter(n for slots in g._entries.values() for _,_,n in slots)
    lanes={}
    def get(tid):
        need(isinstance(tid,str) and tid in tree.by_id,'Unknown MIDI track. Read midi_parts again.')
        if tid not in lanes:
            lanes[tid]=Lane(a,tree.by_id[tid])
            lanes[tid].bind(g,refs)
        return lanes[tid]
    target=get(q.get('track_id'))
    need(target.track.name==q.get('expect_name'),'Target name changed. Read midi_parts again.')
    if action != 'create':
        sel=q.get('part_id')
        match=re.fullmatch(r'(t[0-9]{1,7})/e([0-9]{1,7})',sel) if isinstance(sel,str) else None
        need(match,'Use a Part ID from midi_parts')
        source=get(match[1])
        index=int(match[2])
        need(index<len(source.parts) and source.parts[index].ident==sel,'Missing MIDI Part')
        p=source.parts[index]
        rows,spans,count_at=_check_part(a,g,refs,source,p)
        need(source.clock==target.clock,'Different project clocks')
        length,name=p.length,p.name
    else:
        length=number(q.get('length_ticks'),.001,1e12)
        name=text(q.get('name'))
    start=p.start if action=='insert' else number(q.get('start_tick'),0,1e12)
    need(start+length>start and start+length<=target.length,'Outside the saved track length')
    additions=[]
    if action in ('create','insert'):
        additions=_inputs(q,start,length)
        seen=set()
        if action=='insert':
            need(source is target,'insert requires the track containing part_id')
            seen.update(_key(r.values) for r in rows if r.kind in ('cc','note'))
        for item in additions:
            key=_key(item)
            need(key not in seen,'Duplicate MIDI event at this time, channel and pitch/controller')
            seen.add(key)
    if action=='insert':
        new_index=index
        # Keep every original event byte. Interleave the new ones in timeline order.
        from native_cc import event_types
        decls=event_types(g,p.inner)
        for e in additions:
            need(('MMidiNote' if 'pitch' in e else 'MMidiController') in decls,'Missing MIDI type declaration')
        n=len(rows)+len(additions)
        need(n<=1000000,'Too many events in one Part')
        original=g.data[spans[0][0]:p.stop]
        raw=bytearray()
        added=[]
        j=0
        for i,r in enumerate(rows):
            while j<len(additions) and additions[j]['start_tick']<=r.tick:
                added.append(i+j)
                raw.extend(_encode(additions[j],additions[j]['start_tick']-start))
                j+=1
            raw.extend(g.data[spans[i][0]:spans[i][1]])
        while j<len(additions):
            added.append(len(rows)+j)
            raw.extend(_encode(additions[j],additions[j]['start_tick']-start))
            j+=1
        g.replace_range(count_at,count_at+4,[pack('I',n)])
        g.replace_range(spans[0][0],p.stop,[bytes(raw)])
    else:
        existing=list(target.parts)
        if action=='move':
            need(source is not target or start!=p.start,'The Part is already at that position')
            new=source.items.pop(index)
            if source is target:existing.pop(index)
            g.replace_range(p.body+2,p.body+10,[pack('d',start)])
        elif action=='copy':
            new=_new(g,target,start,length,name,len(rows),g.data[spans[0][0]:p.stop])
        else:
            payload=b''.join(_encode(e,e['start_tick']-start) for e in additions)
            new=_new(g,target,start,length,name,len(additions),payload)
        need(all(start>=old.start+old.length or start+length<=old.start for old in existing),
             'Another Part overlaps this range. Use insert to add events inside one Part.')
        new_index=bisect_right([old.start for old in existing],start)
        target.items.insert(new_index,new)
        for lane in lanes.values():
            if lane is target or action=='move':lane.write(g)
    tid=target.track.id

    def verify(saved,ng,read_tree):
        back={k:Lane(saved,read_tree.by_id[k]) for k in lanes}
        nr=Counter(n for slots in ng._entries.values() for _,_,n in slots)
        for lane in back.values():lane.bind(ng,nr)
        lane=back[tid]
        need(new_index<len(lane.parts),'New Part is missing')
        result=lane.parts[new_index]
        need((result.name,result.start,result.length)==(name,start,length),'MIDI Part geometry or name differs')
        reread,loc,base=_check_part(saved,ng,nr,lane,result)
        if action=='insert':
            _check_inputs([reread[i] for i in added],additions)
            inserted=set(added)
            kept=b''.join(ng.data[x:y] for i,(x,y) in enumerate(loc) if i not in inserted)
            need(kept==original,'An existing event changed')
            ng.replace_range(base,base+4,[pack('I',len(rows))])
            ng.replace_range(loc[0][0],result.stop,[original])
        else:
            if action=='create':
                _check_inputs(reread,additions)
            else:
                need(len(reread)==len(rows) and ng.data[loc[0][0]:result.stop]==g.data[spans[0][0]:p.stop],
                     'Copied or moved events differ')
            item=lane.items.pop(new_index)
            if action=='move':
                back[source.track.id].items.insert(index,item)
                ng.replace_range(result.body+2,result.body+10,[pack('d',p.start)])
            for other in back.values():
                if other is lane or action=='move':other.write(ng)
        # A template with empty instrument tracks can declare MPartNode on
        # ScGlobalPart. Adding the first MIDI Part moves that declaration.
        # Restore its original owner on the inverse-only graph before comparison.
        ng.bases = original_bases
        need(ng.render()==_original_bytes(g),'Unrelated arrangement bytes changed. No output published.')
        return dict(action=action,track_id=tid,part_id=result.ident,start_tick=start,length_ticks=length,
                    events=len(reread),notes=sum(r.kind=='note' for r in reread),cc=sum(r.kind=='cc' for r in reread),
                    inserted=len(additions),ppq=480,refresh_ids=True,inverse_arrangement_verified=True,
                    host_playback_verified=False)
    return verify

