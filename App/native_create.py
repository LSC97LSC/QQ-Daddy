"""Create editable Steinberg 14 documents offline from a bounded request."""
import hashlib
import math
import os
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from native_document import Abstract, Node, Seed, assemble, pack, string
from native_events import Arrangement, need
from native_folder_shape import audio_mute_state, folder_track, is_system_folder
from native_inventory import _Archive, read_project_timing
from native_mixer import _Fields
from native_review import midi_track
from native_score import Score, fields
from native_xml import event, track, val, wavinfo
from parameter_model import number


def keys(item, allowed):
    need(isinstance(item, dict), 'Expected a JSON object')
    unknown = item.keys() - set(allowed.split())
    need(not unknown, 'Unknown field(s): ' + ', '.join(sorted(unknown)))


def text(value):
    need(isinstance(value, str) and value.strip() and '\0' not in value
         and len(value.encode('utf8')) <= 1024, 'Expected a non-empty name of at most 1024 UTF-8 bytes')
    return value


def path_value(value, extensions):
    path = Path(text(value))
    need(path.is_absolute() and path.suffix.lower() in extensions, f'Expected an absolute {"/".join(extensions)} path')
    return path.resolve()


class _Grid:
    seconds = (0.,)

    def __init__(self, bpm):
        self.durations = (60. / bpm,)

    def beat(self, seconds):
        return seconds / self.durations[0]


class _DeviceFields(_Fields):
    """Parse field boundaries while retaining legacy narrow strings and opaque plugin bytes."""
    def fields(self, parent, depth=0):
        start = self.pos
        super().fields(parent,depth)
        if parent.get('name')=='InsertFolder':
            self.locations[parent]=(start,self.pos)

    def text(self):
        at = self.pos
        raw = bytes(self.take(self.num(4)))
        wide = raw.endswith(b'\0\xef\xbb\xbf')
        content = raw[:-4] if wide else raw.removesuffix(b'\0')
        try:
            value = content.decode('utf8')
        except UnicodeDecodeError:
            if wide:
                raise
            value = content.decode('latin1')
        self.strings.append((at, self.pos, value, wide))
        return value, wide


def _devices(file_data):
    """Read the separate Devices archive, including the instrument's virtual MIDI ports."""
    width = {b'RIFF':4,b'RIF2':8}.get(file_data[:4])
    need(width is not None, 'Invalid template header')
    p=8+width
    label=b''
    while p<len(file_data):
        start=p+4+width
        kind=file_data[p:p+4]
        end=start+int.from_bytes(file_data[p+4:start],'big')
        need(start<=end<=len(file_data),'Invalid device archive boundary')
        if kind==b'ROOT':
            label=bytes(file_data[start:end])
        elif kind==b'ARCH' and label==pack('I',7)+b'Devices'+pack('I',11)+b'FAttributes':
            break
        p=end
    else:
        raise ValueError('Missing global mixer/device archive')
    chunk=bytes(file_data[start:end])
    archive=_Archive(chunk,width)
    kind,body,limit,after=archive.obj(0,len(chunk))
    need(kind=='FAttributes' and after==limit==len(chunk),'Unexpected global device object')
    f=_DeviceFields(chunk,body,limit)
    f.locations={}
    f.strings=[]
    root=ET.Element('Devices')
    f.fields(root)
    need(f.pos==limit,'Unsupported global device fields')
    return root,f,width,start,end,body


def _ports(root, instance):
    prefix='O|'+instance+'|'
    port_list=root.find("list[@name='PortDescriptors']")
    need(port_list is not None,'Missing global MIDI port list')
    return [item for item in port_list if any(n.get('value','').startswith(prefix)
            for n in item.findall("string[@name='ID']"))]


def _main_output(root):
    outlets=[bus for bus in root.iter('member') if bus.get('name')=='OwnInputBus'
             and any(n.get('value')=='Stereo Out' for n in bus.findall("string[@name='Name']"))]
    need(len(outlets)==1,'Could not identify the default stereo output on the host mixer')
    return int(outlets[0].find("int[@name='Bus UID']").get('value'))


def _channel_outputs(root):
    return [root,*root.findall("member[@name='Synth Slot']/list/item/member[@name='Output Channel']")]


def _version(a, body):
    size=body-a.width
    tag=a.archive.uint(size-a.width,a.width,size)
    if a.archive.ref_bit<=tag<a.archive.declare-1:
        _,address=a.archive.typename(tag-a.archive.ref_bit+a.width,size)
    else:
        address=size
    return a.archive.uint(address-2,2,address)


def _bind_ports(data, ports):
    if not ports:
        return data
    root,f,width,start,end,body=_devices(data)
    current=root.find("list[@name='PortDescriptors']")
    need(root[-1] is current, 'Port descriptor list must end the empty-template device archive')
    spots=[finish+4 for _,finish,v,_ in f.strings if v=='PortDescriptors' and
           f.data[finish:finish+4]==pack('HH',2,5)]
    need(len(spots)==1,'Cannot locate MIDI port list count')
    count_at=start+spots[0]
    need(int.from_bytes(data[count_at:count_at+4],'big')==len(current),'Unexpected MIDI port count')
    extra=b''.join(fields(p) for p in ports)
    result=bytearray(data[:end]+extra+data[end:])
    for offset,w,value in ((4,width,len(result)-width-8),
                           (start-width,width,end-start+len(extra)),
                           (start+body-width,width,end-start-body+len(extra)),
                           (count_at,4,len(current)+len(ports))):
        result[offset:offset+w]=value.to_bytes(w,'big')
    return bytes(result)


def _instrument(a, row):
    kind, _, start, end, *_ = row
    need(kind == 'MInstrumentTrackEvent', 'Template track is not an instrument')
    _, name, _, listing_end = a.archive.node(start, end)
    _, device = a.attributes(listing_end, end, True)
    kind, begin, stop, _ = a.archive.obj(device, end)
    need(kind == 'MInstrumentTrack', 'Template has no native instrument device')
    need(_version(a,start)==4 and _version(a,begin) in (9,10),'Unmeasured native instrument class version')
    f = _DeviceFields(a.view, begin, stop)
    f.locations = {}
    f.strings = []
    need(f.num(2) == 1 and f.text()[0] == 'VST Multitrack' and f.num(4) == 8,
         'Unsupported instrument device format')
    f.num(4)
    attrs = ET.Element('device')
    f.fields(attrs)
    midi_tail = (pack('H', 3) + string('All MIDI Inputs', False) + bytes(2)
                 + string('All MIDI Inputs', False) + bytes(20) + bytes([255]) * a.width)
    # Cubase/Nuendo 14 also serialize the All MIDI Inputs trailer with a
    # first 32-bit word of 1 (Kontakt 8 / Claire). Preserve this exact form.
    stored_tail = bytes(a.view[f.pos:stop])
    alternative = midi_tail[:-20-a.width] + pack('I', 1) + midi_tail[-16-a.width:]
    # Cubase Artist 14 Symphonic Orchestra uses a -1 sentinel in the
    # third 32-bit word. Accept and preserve only this exact layout.
    orchestra = midi_tail[:-12-a.width] + b'\xff'*4 + midi_tail[-8-a.width:]
    # Cubase Pro 14 Symphonic Orchestra stores a Unicode MIDI alias
    # instead of a zero-length word. Retain the exact alias and flags.
    base=midi_tail[:-20-a.width]
    alias_ok=False
    if _version(a,begin) in (9,10) and stored_tail.startswith(base+pack('II',0,1)):
        pos=len(base)+8
        size=int.from_bytes(stored_tail[pos:pos+4],'big')
        if 4<size<=1028 and pos+4+size+12+a.width==len(stored_tail):
            encoded=stored_tail[pos+4:pos+4+size]
            alias_ok=(encoded.endswith(b'\0\xef\xbb\xbf') and b'\0' not in encoded[:-4]
                      and bool(encoded[:-4].decode('utf8').strip())
                      and stored_tail[pos+4+size:]==b'\xff'*4+bytes(8)+b'\xff'*a.width)
    need(alias_ok or stored_tail in (midi_tail, alternative, orchestra),
         'Unrecognized MIDI device trailer. Save one instrument with All MIDI Inputs in a fresh template. Do not patch the source.')
    midi_tail = stored_tail
    slot = attrs.find("./member[@name='Synth Slot']")
    plugin = None if slot is None else slot.find("./member[@name='Plugin']")
    has_synth = attrs.find("./int[@name='hasVSTi']")
    need(plugin is not None and has_synth is not None and has_synth.get('value') == '1',
         'Choose an instrument track with a saved VST instrument')
    def get(where, query):
        node = where.find(query)
        need(node is not None, 'Missing instrument field: ' + query)
        return node.get('value')
    plugin_name = get(plugin, "string[@name='Plugin Name']")
    uid = get(plugin, "member[@name='Plugin UID']/string[@name='GUID']")
    output_count = int(get(plugin, "int[@name='Audio Output Count']"))
    outputs = slot.find("list[@name='Output Channels']")
    need(outputs is not None and 0 < output_count <= 1024, 'Unrecognised template instrument outputs')
    digest = lambda raw: hashlib.sha256(raw).hexdigest()
    states = {n.get('name'):digest(bytes.fromhex(n.text or '')) for n in plugin.findall('bin')}
    need('audioComponent' in states, 'Instrument template has no saved component state')
    active = [int(get(it, "int[@name='Output Index']")) for it in outputs
              if it.find("member[@name='Output Channel']") is not None]
    need(active and all(0 <= i < output_count for i in active), 'Invalid saved instrument output configuration')
    signature = dict(plugin=plugin_name, guid=uid, instance=get(plugin,"string[@name='IDString']"),
                     state_sha256=states, output_count=output_count,
                     configured_output_indices=active)
    return name, begin, f.pos, midi_tail, attrs, f, signature


def _insert_specs(items):
    from plugin_state import cid, envelope, make_preset, parse_preset, MAX_STATE
    need(isinstance(items,list) and len(items)<=14,'Expected at most 14 pre-fader inserts')
    result=[]
    for row in items:
        keys(row,'name cid preset')
        uid=cid(text(row.get('cid')))
        if 'preset' in row:
            preset=path_value(row['preset'],('.vstpreset',))
            need(preset.stat().st_size<=MAX_STATE,'Preset too large')
            raw=preset.read_bytes()
            need(parse_preset(raw)[0]==uid,'Preset class differs from the requested VST3')
        else:
            raw=make_preset(uid,{b'Comp':b'',b'Cont':b''})
        result.append(dict(name=text(row.get('name')),cid=uid,enabled=True,bypassed=False,preset=envelope(raw)))
    return result


def _populate_inserts(folder,plugins,used):
    from plugin_xml import write_inserts
    need(folder is not None and folder.find('.//member[@name="Plugin"]') is None,
         'Expected an empty insert rack. Existing template inserts cannot be overwritten')
    slots=folder.findall('list[@name="Slot"]/item')
    need(len(slots)>=len(plugins),'Insufficient insert slots')
    old_ids=[s.find('int[@name="RuntimeID"]') for s in slots[:len(plugins)]]
    need(all(n is not None for n in old_ids),'Missing insert slot ID')
    write_inserts(folder,plugins)
    slots=folder.findall('list[@name="Slot"]/item')
    # Retain the slot IDs and allocate a distinct instance for each VST3.
    for old,slot in zip(old_ids,slots):
        slot.find('int[@name="RuntimeID"]').set('value',old.get('value'))
        for runtime in slot.findall('member[@name="Plugin"]//int[@name="RuntimeID"]'):
            uid=max(used|{1000000})+1
            need(uid<2147483647,'No free plugin instance ID')
            used.add(uid)
            runtime.set('value',str(uid))


def _verify_inserts(channel,plugins):
    from plugin_state import parse_preset,from_envelope
    actual=channel.findall('member[@name="InsertFolder"]/list[@name="Slot"]/item/member[@name="Plugin"]')
    need(len(actual)==len(plugins),'Saved insert count differs')
    for node,want in zip(actual,plugins):
        uid,chunks=parse_preset(from_envelope(want['preset']))
        need(node.find('member[@name="Plugin UID"]/string[@name="GUID"]').get('value')==uid and
             node.find('string[@name="Plugin Name"]').get('value')==want['name'],'Saved insert identity differs')
        for tag,key in [(b'Comp','audioComponent'),(b'Cont','editController')]:
            saved=node.find(f'bin[@name="{key}"]')
            need((None if saved is None else bytes.fromhex(saved.text or ''))==chunks.get(tag),
                 'Saved insert state differs')


def _load_instrument(spec, name, output_bus, reserved):
    source = path_value(spec.get('template_project'), ('.cpr', '.npr'))
    donor = text(spec.get('template_track'))
    with Arrangement(source) as a:
        matches = [row for row in a.track_rows() if row[0] == 'MInstrumentTrackEvent'
                   and a.archive.node(row[2], row[3])[1] == donor]
        need(len(matches) == 1, 'Expected exactly one native instrument track named ' + donor)
        _, begin, fields_end, tail, root, f, sig = _instrument(a, matches[0])
        # The typed FAttributes contain the complete plugin state. Their internal object
        # IDs are scoped to this device. No arrangement class/object offsets occur here.
        updates = {}
        track_label = root.find("./member[@name='Name']/string[@name='String']")
        need(track_label is not None and track_label.get('value') == donor, 'Unexpected mixer display name')
        spans = {s:(e,v,w) for s,e,v,w in f.strings}
        # Project-local output bus IDs cannot be carried across a new root. The
        # generated audio-track fixture has a saved connection to its stereo output.
        channels = _channel_outputs(root)
        selected = {n for ch in channels for n in
                    (ch.find("member[@name='Name']/string[@name='String']"),
                     ch.find("member[@name='OwnInputBus']/string[@name='Name']"))
                    if n is not None and n.get('value')==donor}
        # Map only the named mixer properties. Plugin-internal strings matching
        # the old track name, such as the name of a preset, remain byte-identical.
        for key in ('Name','String'):
            elements=[n for n in root.iter('string') if n.get('name')==key and n.get('value')==donor]
            locations=[end+2 for _,(end,field,wide) in spans.items() if field==key and not wide
                       and bytes(a.view[end:end+2])==pack('H',8) and end+2 in spans and spans[end+2][1]==donor]
            need(len(elements)==len(locations),'Ambiguous stored mixer display name')
            for el,at in zip(elements,locations):
                if el in selected:
                    finish,_,wide=spans[at]
                    updates[at]=(finish,string(name,wide))
        for ch in channels:
            outlet = ch.find("member[@name='OutputBusValue']/int[@name='Value']")
            need(outlet in f.locations, 'Missing main instrument output routing')
            at = f.locations[outlet]
            updates[at] = (at+8, pack('q', output_bus))
        # Never merge mixer or bus identities across imported devices.
        ids = {int(n.get('value')) for n in root.iter('int') if n.get('name') == 'RuntimeID'}
        buses = {int(n.get('value')) for n in root.iter('int') if n.get('name') == 'Bus UID'}
        # Some older single-output templates allocate their *private* input
        # and recorder buses in the seed's range. Only remap unreferenced
        # owner IDs (mirrored channel copies share one identity). Never patch
        # matching integers in the plugin, external sends or opaque state.
        conflicts=buses.intersection(reserved[1])
        if conflicts and len(channels)==2 and sig['configured_output_indices']==[0]:
            fresh=max(buses|reserved[1]|{0})+1
            for uid in sorted(conflicts):
                if uid<=0 or fresh>=0x7fffffff:break
                targets=[x for x in root.iter('int') if int(x.get('value'))==uid]
                if not any(len(targets)==2 and all(
                    c.find("member[@name='"+field+"']/int[@name='Bus UID']") in targets
                    for c in channels) for field in ('OwnInputBus','RecorderBus')):continue
                for n in targets:
                    at=f.locations[n]
                    updates[at]=(at+8,pack('q',fresh))
                buses.remove(uid)
                buses.add(fresh)
                fresh+=1
        need(not ids.intersection(reserved[0]) and not buses.intersection(reserved[1]),
             'Template mixer IDs overlap another track; use a distinct saved instrument channel')
        reserved[0].update(ids)
        reserved[1].update(buses)
        if spec.get('inserts'):
            # One output may appear twice in the serialized device. Require the
            # same empty rack in both representations, never replace a chain.
            racks=[ch.find('member[@name="InsertFolder"]') for ch in channels]
            need(all(x in f.locations for x in racks),'Missing insert rack boundaries')
            start,end=f.locations[racks[0]]
            need(all(bytes(a.view[lo:hi])==bytes(a.view[start:end])
                     for lo,hi in (f.locations[r] for r in racks)), 'Use a single-output instrument template')
            _populate_inserts(racks[0],spec['inserts'],reserved[0])
            encoded=fields(racks[0])
            for rack in racks:
                start,end=f.locations[rack]
                updates[start]=(end,encoded)
        data = bytearray(a.view[begin:fields_end])
        for lo,(hi,raw) in sorted(updates.items(), reverse=True):
            data[lo-begin:hi-begin] = raw
        # 32-bit RIFF stores the unassigned trailing reference in four bytes.
        data.extend(tail[:-a.width] + b'\xff'*8)
        global_root,*_ = _devices(a.mapping)
        ports = _ports(global_root,sig['instance'])
        need(all(it.find("string[@name='Subtype']") is not None and
                 it.find("string[@name='Subtype']").get('value')=='virtual' for it in ports),
             'Cannot resolve the saved virtual MIDI port for this instrument')
        return Node('MInstrumentTrack', bytes(data)), sig, ports


def _midi(seed, spec, grid, duration, name, instrument):
    notes = spec['notes']
    node = midi_track(seed, notes, grid, duration, controllers=spec['cc'], event_channels=True)
    listing = node.parts[1]
    listing.parts[0] = string(name)
    part = listing.parts[-1].parts[2]
    part.parts[0] = string(name)
    if not notes and not spec["cc"]:
        listing.parts[-2:] = [pack('I', 0)]
    device_index = next(i for i,p in enumerate(node.parts) if isinstance(p, Node) and p.kind == 'MMidiTrack')
    if instrument is not None:
        node.kind = 'MInstrumentTrackEvent'
        node.parts[device_index:device_index+1] = [Abstract('MMidiTrack'), instrument]
    else:
        device = node.parts[device_index]
        # Match the measured output selector, separate from the channel
        # stored in each event. Never change an imported instrument device.
        channels={n.get('channel',1) for n in notes}
        channels.update(c['channel'] for c in spec['cc'])
        if channels:
            raw=device.parts[0]
            need(len(raw)==70 and raw[58:]==bytes(9)+b'\xff\xff\x00',
                 'Unrecognized new-track MIDI routing')
            # The native import of a Type-1 track with events on channels
            # 1 and 16 uses signed -1 (Any). Channel 5 uses 4.
            selector=next(iter(channels))-1 if len(channels)==1 else -1
            device.parts[0]=raw[:58]+selector.to_bytes(4,'big',signed=True)+raw[62:]
        mixer = next(p for p in device.parts if isinstance(p, Node) and p.kind == 'PMidiChannel')
        old = string('Prism MIDI')
        need(mixer.parts[0].startswith(old), 'Unexpected MIDI channel name')
        mixer.parts[0] = string(name) + mixer.parts[0][len(old):]
    return node


def _audio(spec):
    keys(spec, 'path name start duration offset enabled fade_in fade_out')
    path = path_value(spec.get('path'), ('.wav', '.wave'))
    from native_events import pcm_info
    info = pcm_info(path)
    need(info.format in ('WAV','WAVEX') and info.subtype in ('PCM_16','PCM_24','PCM_32','FLOAT')
         and info.channels in (1,2), 'Use a mono/stereo RIFF PCM 16/24/32-bit or float32 WAV')
    _, frames, _, _, _, rate, ch = wavinfo(path)
    need((frames,rate,ch) == (info.frames,info.samplerate,info.channels) and frames > 0,
         'Inconsistent WAV metadata')
    source_seconds = frames/rate
    start = number(spec.get('start', 0), 0, 86400)
    offset = number(spec.get('offset', 0), 0, source_seconds)
    duration = number(spec.get('duration', source_seconds-offset), 0, source_seconds)
    need(duration > 0 and offset+duration <= source_seconds+1e-10, 'Audio event exceeds WAV bounds')
    fi = number(spec.get('fade_in', 0), 0, duration)
    fo = number(spec.get('fade_out', 0), 0, duration)
    enabled = spec.get('enabled', True)
    need(type(enabled) is bool, 'enabled must be a boolean')
    return dict(path=path,name=text(spec.get('name',path.stem)),start=start,duration=duration,
                offset=offset,enabled=enabled,fade_in=fi,fade_out=fo)


def _ordered_tracks(tracks, parents=()):
    for spec in tracks:
        yield spec, parents
        if spec['type'] == 'folder':
            yield from _ordered_tracks(spec['children'], parents + (spec['name'],))


def _prepare(layout,bpm=120):
    timelines=set()
    track_count = 0
    duration = 0.

    def visit(items, depth):
        nonlocal track_count, duration
        need(isinstance(items, list), 'Expected a list of tracks')
        need(depth < 128, 'Too many nested track folders')
        track_count += len(items)
        need(track_count <= 1024, 'Expected at most 1024 tracks including folders')
        result = []
        for item in items:
            need(isinstance(item, dict), 'Expected a track object')
            kind = item.get('type')
            current = dict(type=kind, name=text(item.get('name')))
            if kind == 'folder':
                keys(item, 'type name children')
                current['children'] = visit(item.get('children', []), depth + 1)
            elif kind == 'audio':
                keys(item, 'type name events muted inserts')
                current['inserts']=_insert_specs(item.get('inserts',[]))
                muted = item.get('muted', False)
                need(type(muted) is bool, 'muted must be a boolean')
                current['muted'] = muted
                events = item.get('events', [])
                need(isinstance(events, list) and len(events) <= 10000, 'Expected at most 10000 audio events')
                current['events'] = sorted((_audio(ev) for ev in events), key=lambda ev: ev['start'])
                for ev in current['events']:
                    duration = max(duration, ev['start'] + ev['duration'])
            elif kind in ('midi', 'instrument'):
                accepted = 'type name notes cc' + (' template_project template_track inserts' if kind == 'instrument' else '')
                keys(item, accepted)
                if kind == 'instrument':
                    current['inserts']=_insert_specs(item.get('inserts',[]))
                    current.update(template_project=str(path_value(item.get('template_project'), ('.cpr', '.npr'))),
                                   template_track=text(item.get('template_track')))
                notes = item.get('notes', [])
                need(isinstance(notes, list) and len(notes) <= 100000, 'Expected at most 100000 notes')
                current['notes'] = []
                for n in notes:
                    keys(n, 'start duration pitch velocity channel')
                    start = number(n.get('start'), 0, 86400)
                    length = number(n.get('duration'), 1e-4, 86400)
                    pitch = number(n.get('pitch'), 0, 127, True)
                    velocity = number(n.get('velocity', 96), 1, 127, True)
                    current['notes'].append(dict(start_s=start, end_s=start+length, pitch_midi=pitch, volume=velocity/127, channel=number(n.get('channel',1),1,16,True)))
                    duration = max(duration, start+length)
                from native_cc import parse_cc
                current['cc']=parse_cc(item.get('cc',[]),'start')
                if current['cc']:
                    duration=max(duration,current['cc'][-1]['start'])
                current['notes'].sort(key=lambda n: (n['start_s'], n['pitch_midi'], n['end_s'], n['volume']))
            elif kind in ('marker','arranger'):
                from native_markers import prepare
                need(depth==0 and kind not in timelines,'Use at most one top-level track of each timeline type')
                timelines.add(kind)
                current['events'],tail=prepare(item,bpm)
                duration=max(duration,tail)
            else:
                raise ValueError('Supported track types are audio, midi, instrument, folder, marker and arranger')
            result.append(current)
        return result

    tracks = visit(layout, 0)
    return tracks, max(30., duration + 5.)


def _verify(path, destination, tracks, bpm, meter):
    from native_pool import physical_files, saved_project_folder
    from parameter_native import midi_part
    timing = read_project_timing(path)
    need(math.isclose(timing['bpm'],bpm,rel_tol=1e-6) and [timing['numerator'],timing['denominator']] == meter,
         'Saved tempo/meter mismatch')
    classes = dict(audio='MAudioTrackEvent', midi='MMidiTrackEvent', instrument='MInstrumentTrackEvent',
                   folder='MFolderTrack',marker='MMarkerTrackEvent',arranger='MPlayRangeTrackEvent')
    wanted = list(_ordered_tracks(tracks))
    with Arrangement(path) as a:
        global_root,*_=_devices(a.mapping)
        rows = [r for r in a.track_rows() if r[0] in classes.values() and not is_system_folder(a, r)]
        need(len(rows)==len(wanted) and saved_project_folder(a)==destination.parent, 'Saved track table or media folder mismatch')
        need(len({r[2] for r in rows}) == len(rows), 'A track occurs twice in the saved arrangement')
        media = {Path(p, name).resolve() for name,p,_ in physical_files(a)}
        expected_media = {e['path'] for spec, _ in wanted if spec['type']=='audio' for e in spec.get('events', [])}
        need(media==expected_media,'Saved original WAV references differ')
        for (spec, parents), row in zip(wanted, rows):
            kind, _, s, e, *_ = row
            _, name, attrs, limit = a.archive.node(s,e)
            need((kind, name, row[6]) == (classes[spec['type']], spec['name'], parents),
                 'Saved track hierarchy, order or name mismatch')
            if spec['type'] == 'folder':
                need(a.archive.uint(attrs + 14, 4, limit) == len(spec['children']), 'Saved folder child count mismatch')
                continue
            if spec['type'] in ('marker','arranger'):
                from native_markers import check_timeline
                check_timeline(a,row,spec)
                continue
            items = list(a.events(attrs,limit))
            if spec['type']=='audio':
                if spec.get('inserts'):
                    from native_mixer import _trackinfo
                    _verify_inserts(_trackinfo(a.archive,s,e)[1],spec['inserts'])
                need(audio_mute_state(a, row) is spec['muted'], 'Saved audio track mute mismatch')
                need(len(items)==len(spec['events']), 'Audio event count mismatch')
                for (kind,b,z,mode,period),ev in zip(items,spec['events']):
                    need(kind=='MAudioEvent' and mode==1, 'Unexpected audio event')
                    got = a.read_audio(b,z,period,0,[],name)
                    need(Path(got['path']).resolve()==ev['path'] and got['enabled']==ev['enabled'] and got['name']==ev['name']
                         and all(abs(got[k]-ev[k])<1e-7 for k in ('start','duration','offset'))
                         and all(abs(got[k]['length']-ev[k])<1e-7 for k in ('fade_in','fade_out')), 'Audio readback mismatch')
            else:
                notes = spec['notes']
                controllers = spec['cc']
                need(len(items)==int(bool(notes or controllers)), 'MIDI part count mismatch')
                if notes or controllers:
                    typ,b,z,mode,_=items[0]
                    need(typ=='MMidiPartEvent' and mode==0, 'Unexpected MIDI part or time domain')
                    rows = midi_part(a,'p',name,b,z,0)
                    got = [r for r in rows if r.kind=='note']
                    cc = [r for r in rows if r.kind=='cc']
                    need(len(rows)==len(notes)+len(controllers) and len(got)==len(notes) and
                         len(cc)==len(controllers),'MIDI event count mismatch')
                    from native_cc import match_cc
                    for r,c in zip(cc,controllers):
                        match_cc(r,c,480*bpm/60*c['start'])
                    for r,n in zip(got,notes):
                        scale = 480*bpm/60
                        need(r.kind=='note' and r.values['channel']==n['channel'] and r.values['pitch']==n['pitch_midi'] and r.values['velocity']==round(n['volume']*127)
                             and abs(r.tick-n['start_s']*scale)<1e-6 and abs(r.values['end_tick']-n['end_s']*scale)<1e-6,
                             'MIDI pitch/velocity/time readback mismatch')
                if spec['type']=='instrument':
                    _,_,_,_,device,_,signature=_instrument(a,row)
                    if spec.get('inserts'):
                        for ch in _channel_outputs(device):
                            _verify_inserts(ch,spec['inserts'])
                    need(signature==spec['instrument'],'Saved VSTi identity, output layout or state differs')
                    need(all(int(ch.find("member[@name='OutputBusValue']/int[@name='Value']").get('value'))
                             ==_main_output(global_root) for ch in _channel_outputs(device)),
                         'Saved VSTi channel output is not connected to the project stereo bus')
                    need([fields(p) for p in _ports(global_root,spec['instrument']['instance'])]==spec['_port_bytes'],
                         'Instrument MIDI port registration mismatch')
    return timing


def create_from_request(q):
    keys(q,'op destination tracks bpm meter')
    need(q.get('op')=='create_project','Expected create_project')
    destination = path_value(q.get('destination'),('.cpr','.npr'))
    need(destination.parent.is_dir(), 'Destination directory does not exist')
    if destination.exists():
        raise FileExistsError(destination)
    bpm = number(q.get('bpm',120),20,360)
    meter = q.get('meter',[4,4])
    need(isinstance(meter,list) and len(meter)==2, 'Expected [numerator, denominator]')
    meter = [number(meter[0],1,32,True),number(meter[1],1,32,True)]
    need(meter[1] in (1,2,4,8,16,32),'Invalid meter denominator')
    tracks,duration = _prepare(q.get('tracks',[]),bpm)
    seed = Seed()
    seed.index['versions'].update(MMidiTrackEvent=4,MMidiPartEvent=2,MMidiPart=2,MPartNode=0,
                                  MMidiEvent=2,MMidiNote=1,MInstrumentTrackEvent=4,MInstrumentTrack=10)
    seed.edits[724]=(728,[pack('HH',*meter)])
    score = Score.for_tracks(duration,seed)
    grid = _Grid(bpm)
    devices,*_=_devices(seed.file)
    reserved=tuple({int(n.get('value')) for n in devices.iter('int') if n.get('name')==field}
                   for field in ('RuntimeID','Bus UID'))
    ports=[]
    instances=set()
    def make_node(spec):
        if spec['type'] == 'folder':
            node = folder_track(spec['name'], (make_node(child) for child in spec['children']), duration)
        elif spec['type'] in ('marker','arranger'):
            from native_markers import timeline_node
            node=timeline_node(seed,spec,duration*bpm*8)
        elif spec['type']=='audio':
            ev = [event(x['path'],x['name'],x['start'],x['duration'],x['offset'],x['enabled'],x['fade_in'],x['fade_out'])
                  for x in spec['events']]
            channel = track(spec['name'], 0, ev, muted=spec['muted'])
            if spec.get('inserts'):
                _populate_inserts(channel.find('.//member[@name="InsertFolder"]'),spec['inserts'],reserved[0].copy())
            for element in channel.findall(".//int[@name='RuntimeID']"):
                identifier=int(element.get('value'))
                need(identifier not in reserved[0], 'Mixer ID overlaps an instrument template')
                reserved[0].add(identifier)
            bus_id=int(channel.find(".//member[@name='OwnInputBus']/int[@name='Bus UID']").get('value'))
            need(bus_id not in reserved[1],'Audio input bus overlaps another track')
            reserved[1].add(bus_id)
            val(channel,'Length',duration)
            node = score.track(channel)
        else:
            device=None
            if spec['type']=='instrument':
                device,spec['instrument'],new_ports = _load_instrument(spec,spec['name'],_main_output(devices),reserved)
                instance=spec['instrument']['instance']
                need(instance not in instances,'Instrument template instance ID is already present')
                instances.add(instance)
                spec['_port_bytes']=[fields(p) for p in new_ports]
                ports.extend(new_ports)
            node = _midi(seed,spec,grid,duration,spec['name'],device)
        spec['_node'] = node
        return node

    nodes = [make_node(spec) for spec in tracks]
    registered = [spec['_node'] for spec, _ in _ordered_tracks(tracks)]
    data=_bind_ports(assemble(destination,nodes,score.media,duration,bpm,[],seed,track_table=registered),ports)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(prefix='.qq-create-',suffix=destination.suffix,dir=destination.parent,delete=False) as f:
            temp=Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        timing=_verify(temp,destination,tracks,bpm,meter)
        if os.name=='nt':
            os.rename(temp,destination)
        else:
            os.link(temp,destination)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    def describe(s):
        if s['type'] == 'folder':
            return dict(type='folder', name=s['name'], children=[describe(child) for child in s['children']])
        result = dict(name=s['name'], type=s['type'], events=len(s.get('events', [])), notes=len(s.get('notes', [])))
        if 'cc' in s:result['cc']=len(s['cc'])
        if s.get('inserts'):
            result['inserts']=[dict(name=p['name'],cid=p['cid']) for p in s['inserts']]
        result.update((key, s[key]) for key in ('muted', 'instrument') if key in s)
        return result

    summary = [describe(s) for s in tracks]
    return dict(destination=str(destination),sha256=hashlib.sha256(data).hexdigest(),tracks=summary,
                timing=timing,verified=True)
