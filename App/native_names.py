"""Strict, typed name edits for existing Cubase/Nuendo track objects."""
import xml.etree.ElementTree as ET
from native_create import _DeviceFields, _channel_outputs, keys, text
from native_document import string
from native_events import need


def plan_names(tree, changes):
    need(isinstance(changes,list) and 1<=len(changes)<=2048, 'Expected 1 to 2048 checked names')
    edits={}
    for change in changes:
        keys(change,'id expect name')
        tid=change.get('id')
        track=tree.by_id.get(tid) if isinstance(tid,str) else None
        need(track is not None and not track.protected and tid not in edits,
             'Unknown, protected or duplicate track ID. Use track_tree.')
        need(track.kind in ('audio','instrument','midi','folder'), 'Only ordinary audio, MIDI, instrument and folder tracks can be renamed')
        need(track.name==change.get('expect'), f'{tid} name changed. Read track_tree again.')
        edits[tid]=text(change.get('name'))
    def layout(t):
        item=dict(id=t.id)
        if t.id in edits:item['name']=edits[t.id]
        if t.kind=='folder':item['children']=[layout(c) for c in t.children if not c.protected]
        return item
    return [layout(t) for t in tree.roots if not t.protected]


def spans(a,g,t):
    """Never match names by scanning strings. Take only direct owner fields."""
    kind,_,s,e,*_=t.row
    _,b,z,after=a.archive.obj(s+26,e)
    need(s<b<z==after,'Shared track data cannot be renamed independently')
    def label(begin,end):
        name,stop=a.text(begin,end)
        return begin,stop,name,bytes(a.view[stop-4:stop])==b'\0\xef\xbb\xbf'
    result={'track':label(b,z)}
    if t.kind=='folder':return result
    need(t.kind in ('audio','midi','instrument'),'Only ordinary audio, MIDI, instrument and folder tracks can be renamed')
    # The device slot follows the track list and FourCC properties. It must
    # be owned by this track. Do not edit an indirect or nested device.
    entries=g.children_of(s,kind.removesuffix('Event'))
    need(len(entries)==1,'No unique track-owned device')
    db,de=entries[0]
    if t.kind=='midi':
        channels=g.children_of(db,'PMidiChannel')
        need(len(channels)==1,'No unique MIDI channel label')
        result['midi']=label(*channels[0])
        return result
    f=_DeviceFields(a.view,db,de)
    f.strings=[]
    f.string_spans={}
    f.locations={}
    need(f.num(2)==1 and f.text()[0]=='VST Multitrack' and f.num(4)==(8 if t.kind=='instrument' else 1),
         'Unsupported channel name header')
    f.take(4)
    root=ET.Element('channel')
    f.fields(root)
    def prop(channel,path,role):
        nodes=channel.findall(path)
        need(len(nodes)<=1,'Ambiguous mixer label')
        if nodes:
            node=nodes[0]
            lo,hi,wide=f.string_spans[node]
            result[role]=(lo,hi,node.get('value'),wide)
    def rid(ch):
        field=ch.find("int[@name='RuntimeID']")
        return field.get('value') if field is not None else None
    for i,ch in enumerate(_channel_outputs(root)):
        if i and (rid(root) is None or rid(ch)!=rid(root)):continue
        prop(ch,"member[@name='Name']/string[@name='String']",f'label{i}')
        if not i and t.kind=='audio':
            prop(ch,"member[@name='OwnInputBus']/string[@name='Name']",'audio_bus')
    need('label0' in result,'Missing main mixer name')
    return result


def rename(a,g,t,new):
    found=spans(a,g,t)
    expected={}
    for key,(start,end,current,wide) in found.items():
        # Preserve independently named output channels and bus labels.
        linked=key=='track' or current==t.name and bool(current)
        if key in ('track','midi','label0'):
            need(current==t.name,f'{t.id} has an independent or unrecognized {key} name')
            linked=True
        if linked:
            raw=bytes(a.view[start:end])
            need(raw==string(current,wide) or (not current and raw in (string('',True),b'\0\0\0\1\0')),
                 'Cannot prove track name encoding')
            g.replace_range(start,end,[string(new,wide if current else True)])
        expected[key]=new if linked else current
    return expected

