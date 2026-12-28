"""Read Bitwig's saved object stream. Positions in a note container are clip-local beats."""
import math
import re
import struct
from parameter_model import Index, Row

# Field group boundaries are part of the serialization revision rather than the field tag.
BASE_GROUPS = {144, 138, 1833, 109, 163, 573, 4725, 4116, 422, 238}
SCALARS = {1: '>B', 2: '>h', 3: '>i', 4: '>q', 5: '>?', 6: '>f', 7: '>d'}
MAX_BODY = 192 * 1024**2


class Reference:
    def __init__(self, index):
        self.index = index


class Node(dict):
    pass


class Reader:
    def __init__(self, data, revision, extra):
        self.data = memoryview(data)
        self.pos = 0
        self.objects = [None]
        self.fields = 0
        self.groups = BASE_GROUPS | ({46, 3831, 191, 60} if revision >= 192 else {71})
        self.pad = (self.groups - {46} | {215, 477}) if revision >= 192 else self.groups | {477}
        if extra:
            self.groups = self.groups | {477}

    def take(self, size):
        end = self.pos + size
        if end > len(self.data):
            raise ValueError('Truncated Bitwig object at byte ' + str(self.pos))
        view = self.data[self.pos:end]
        self.pos = end
        return view

    def integer(self):
        return int.from_bytes(self.take(4), 'big')

    def string(self):
        size = self.integer()
        wide = size >= 0x80000000
        size = (size & 0x7fffffff) * (2 if wide else 1)
        if size > 8 * 1024**2:
            raise ValueError('Bitwig text is too large')
        return bytes(self.take(size)).decode('utf-16-be' if wide else 'utf-8')

    def value(self, kind, depth):
        if kind in SCALARS:
            fmt = SCALARS[kind]
            value = struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]
            return value
        if kind in (0, 10):
            return None
        if kind == 8:
            return self.string()
        if kind == 11:
            return Reference(self.integer())
        if kind == 9:
            return self.node(self.integer(), depth)
        if kind == 26:
            value = self.node(self.integer(), depth)
            self.string()
            return value
        if kind == 18:
            items = []
            while True:
                cls = self.integer()
                if cls == 3:
                    return items
                if len(items) >= 500000:
                    raise ValueError('Too many Bitwig list entries')
                items.append(self.node(cls, depth))
        if kind == 20:
            self.objects.append(None)
            names = [self.string() for _ in range(self.take(1)[0])]
            self.integer()
            return names
        if kind in (13, 15, 23, 25):
            self.take(self.integer() * (1 if kind == 13 else 4))
            return None
        if kind in (21, 22):
            self.take(16)
            return None
        raise ValueError(f'Unknown Bitwig field type {kind} at body offset {self.pos}')

    def node(self, cls, depth=0):
        if cls == 1:
            return Reference(self.integer())
        if not 1 < cls <= 65536 or depth >= 120 or len(self.objects) >= 700000:
            raise ValueError(f'Invalid Bitwig object {cls} at body offset {self.pos}')
        obj = Node()
        obj.cls = cls
        self.objects.append(obj)
        for group in range(2 if cls in self.groups else 1):
            while field := self.integer():
                self.fields += 1
                if self.fields > 2500000:
                    raise ValueError('Bitwig project exceeds the field budget')
                obj[field] = self.value(self.take(1)[0], depth + 1)
            if group == 0 and cls in self.pad:
                self.take(1)
        return obj

    def resolve(self, value):
        if isinstance(value, Reference):
            if not 0 < value.index < len(self.objects):
                raise ValueError('Unresolved Bitwig object reference')
            return self.objects[value.index]
        return value

    def get(self, obj, *path):
        for field in path:
            obj = self.resolve(obj.get(field)) if isinstance(obj, Node) else None
        return obj

    def sequence(self, obj, *path):
        raw = self.get(obj, *path)
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError('Unexpected Bitwig list layout')
        items = [self.resolve(item) for item in raw]
        if not all(isinstance(item, Node) for item in items):
            raise ValueError('Invalid Bitwig list item')
        return items


def read(stream):
    stream.seek(0)
    header = stream.read(40)
    if not re.fullmatch(rb'BtWg00030002[0-9A-Fa-f]{28}', header):
        raise ValueError('Unrecognized Bitwig project header')
    revision, start, boundary = (int(header[a:b], 16) for a,b in ((12,16),(16,24),(24,40)))
    if not (0xb0 <= revision <= 0xba or revision in (0xc0, 0xc1)):
        raise ValueError(f'Unsupported Bitwig file revision 0x{revision:x}')
    length = stream.seek(0, 2)
    end = boundary or length
    if not 40 <= start < end <= length or end-start > MAX_BODY:
        raise ValueError('Invalid or oversized Bitwig body')
    stream.seek(start)
    body = stream.read(end-start)
    error = None
    for extra in (False, True):
        reader = Reader(body, revision, extra)
        try:
            project = reader.node(reader.integer())
            if not boundary and revision in (0xb1, 0xb3) and bytes(reader.data[reader.pos:reader.pos+4]) == bytes.fromhex('00000987'):
                # These revisions save three additional property groups after the track collection.
                for index, first_id in enumerate((0x987, 0xaa1, 0x172d)):
                    if index and reader.take(1)[0] != 0:
                        raise ValueError('Invalid Bitwig property group separator')
                    field = reader.integer()
                    if field != first_id:
                        raise ValueError('Unknown trailing Bitwig property group')
                    while field:
                        reader.value(reader.take(1)[0], 1)
                        field = reader.integer()
            if not isinstance(project, Node) or project.cls != 46 or 0x4de not in project or any(reader.data[reader.pos:]):
                raise ValueError('Unmapped data after Bitwig project or missing track list')
            return arrangement(reader, project, revision)
        except (ValueError, UnicodeError) as exc:
            if error is None:
                error = exc
    raise ValueError(f'Unsupported Bitwig layout 0x{revision:x}: {error}')


def arrangement(r, project, revision):
    idx = Index()
    def add(rid, track, kind, values):
        fields = {k:v for k,v in values.items() if v is not None}
        if any(isinstance(v,float) and not math.isfinite(v) for v in fields.values()):
            raise ValueError('Invalid non-finite Bitwig parameter')
        idx.add(Row(rid, track, kind, fields))
    add('project','', 'project', {'file_revision':hex(revision)})
    transport = r.get(project,0xbd9)
    bpm = r.get(transport if transport is not None else project,0x211,0x2c8)
    if bpm is not None:
        add('tempo','', 'tempo', {'bpm':bpm})
    for category, tracks in [('track',r.sequence(project,0x4de)),('effect',r.sequence(project,0x4df)),
                             ('master',[r.get(project,0x4e0)])]:
        for i, track in enumerate(tracks):
            if track is None:
                continue
            key = f'{category}{i+1}'
            name = r.get(track,0x15b) or ''
            mix = r.get(track,0x165)
            add(key,name,'track',{'name':name,'role':category,'fader_native':r.get(mix,0x1a4,0x2c8),
                'pan':r.get(mix,0x1a5,0x2c8),'mute':r.get(mix,0x1a6,0xd2)})
            for j,slot in enumerate(r.sequence(track,0x164,0x144)):
                device=r.get(slot,0x197)
                if device is not None:
                    add(f'{key}/device{j+1}',name,'device',{'name':r.get(device,0x9a),'enabled':r.get(device,0xa3),
                        'plugin_id':r.get(device,0xce4),'clap_id':r.get(device,0x2ec9)})
            lane = r.get(track,0x2bf8,0x2d8e) if revision>=192 else r.get(track,0x15d,0x238)
            for j,clip in enumerate(r.sequence(lane,0x21f)):
                clip_id=f'{key}/clip{j+1}'
                content = r.get(clip,0x2ae9,0x10e9) if revision>=192 else r.get(clip,0x288)
                add(clip_id,name,'clip',{'start_beats':r.get(clip,0x2af),'length_beats':r.get(clip,0x26),
                    'muted':r.get(clip,0x10f8),'content_class':getattr(content,'cls',None)})
                for k,row in enumerate(r.sequence(content,0x49c,0x18cb)):
                    pitch = r.get(row,0xee)
                    for n,note in enumerate(r.sequence(row,0x21f)):
                        add(f'{clip_id}/row{k+1}/note{n+1}',name,'note',{'pitch':pitch,
                            'content_start_beats':r.get(note,0x2af),'length_beats':r.get(note,0x26),
                            'velocity':r.get(note,0xef),'muted':r.get(note,0x10f8)})
    idx.gaps.append({'reason':'Arrangement rows describe stored clip content. Launcher scenes, loop expansion, nested devices, automation and plug-in state are not mapped.'})
    return idx
