"""Offline Cubase 14 drum exercise. New projects only. Requires Python 3.10+ on Windows or macOS."""
import argparse
import base64
import copy
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import uuid
import wave
import xml.etree.ElementTree as ET
import zlib

HERE = Path(__file__).resolve().parent
LAYOUT = 'drum_machine14.layout.gz'
LAYOUT_SHA256 = '522714e3c5ad2670e7a3be449a0924a896919121c92601f3a2deb22c5132ed31'
RATE = 48000
PPQ = 480
CID = '596A0C40E8D8BD428A8C8E25CBCB56F2'
PROJECT = 'Drum Machine.cpr'
PRINT = 'QQ Drum Print.wav'


def need(ok, why):
    if not ok:
        raise ValueError(why)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def guid(label):
    return uuid.uuid5(uuid.NAMESPACE_URL, 'urn:qqdaddy:drum14:' + label)


def store_id(key):
    return guid('store/' + str(key)).hex.upper()


def pitch(key):
    return 'C C# D D# E F F# G G# A A# B'.split()[key % 12].ljust(2) + ' ' + str(key//12 - 2)


def pack(fmt, *values):
    return struct.pack('>' + fmt, *values)


def text(s, wide=True):
    raw = s.encode('utf-8') + (b'\0\xef\xbb\xbf' if wide else b'\0') if s else b''
    return pack('I', len(raw)) + raw


# The two compressed Drum Machine states have their own little-endian attribute format.
class Field:
    def __init__(self, kind, data):
        self.kind, self.data = kind, data

    def __getitem__(self, k):
        return self.data[str(k)]

    def fields(self, prefix=''):
        if self.kind == 0x60002:
            for key, value in self.data.items():
                path = prefix + '/' + key
                yield path, value
                yield from value.fields(path)


def decode(raw):
    pos = 0

    def take(n):
        nonlocal pos
        pos += n
        need(pos <= len(raw), 'Truncated drum data')
        return raw[pos-n:pos]

    def num(fmt='I'):
        return struct.unpack('<' + fmt, take(struct.calcsize('<' + fmt)))[0]

    def item(t):
        if t in (1, 4):
            return num('q' if t == 1 else 'd')
        if t in (8, 0x70002):
            return take(num())
        if t == 0x60002:
            result = {}
            for _ in range(num()):
                key = take(num()).removesuffix(b'\0').decode('utf8')
                need(key not in result, 'Duplicate key')
                kind = num('H')
                if kind == 2:
                    kind |= num('H') << 16
                result[key] = Field(kind, item(kind))
            return result
        if t in LISTS:
            return [item(LISTS[t]) for _ in range(num())]
        raise ValueError('Unknown Drum Machine field ' + str(t))

    tree = Field(0x60002, item(0x60002))
    need(pos == len(raw) and encode(tree) == raw, 'State round trip failed')
    return tree


LISTS = {0x20002:1, 0x30002:4, 0x40002:8, 0x50002:0x60002}


def encode(tree):
    def count(v):
        return struct.pack('<I', len(v))

    def emit(t, v):
        if t in (1, 4):
            return struct.pack('<q' if t == 1 else '<d', v)
        if t in (8, 0x70002):
            return count(v) + v
        if t in LISTS:
            return count(v) + b''.join(emit(LISTS[t], s) for s in v)
        need(t == 0x60002, 'Unsupported field type')
        buf = bytearray(count(v))
        for key, part in v.items():
            buf += emit(8, key.encode() + b'\0')
            buf += struct.pack('<H' if part.kind < 65536 else '<I', part.kind)
            buf += emit(part.kind, part.data)
        return bytes(buf)

    return emit(tree.kind, tree.data)


def zones(blob):
    at = 0
    while at < len(blob):
        tag, size = struct.unpack_from('<HH', blob, at)
        need(4 <= size <= len(blob)-at, 'Zone length out of range')
        yield tag, blob[at+4:at+size]
        at += size


def property_range(data, tag):
    binary = tag in (0xa0065, 0xa0001)
    marker = (b'\xff'*4 if binary else b'') + struct.pack('<I', tag)
    need(data.count(marker) == 1, 'Missing or ambiguous zone descriptor')
    start = data.index(marker) + len(marker)
    end = start + 4 + struct.unpack_from('<I', data, start)[0] if binary else data.index(0, start) + 1
    need(end <= len(data), 'Property length out of range')
    return start, end, binary


def read_property(data, tag):
    a, b, binary = property_range(data, tag)
    return data[a+4:b] if binary else data[a:b-1].decode()


def make_zone(raw, pad):
    key, path, frames = pad['key'], pad['path'], pad['frames']
    parts = []
    for tag, value in zones(raw):
        if tag == 0:
            value = guid('zone/' + str(key)).bytes_le
        elif tag == 1:
            value = path.stem.encode()
        elif tag == 5:
            value = struct.pack('<4H', key, key, 0, 127)
        elif tag == 13:
            old = read_property(value, 0xa0065)
            filename = path.name.encode('utf-16le')
            file_info = (old[:2] + struct.pack('<IIQ', *pad['times'], 44+6*frames) + old[18:42] +
                         struct.pack('<QQQI', frames, 44, 0, len(filename)//2) + filename + b'\0\0')
            for prop, new in [(0xa0065, file_info), (0xa0001, str(path).encode('utf-16le') + b'\0\0'),
                              (0xa0002, pitch(key)), (0xa000b, str(frames-1)),
                              (0x340005, str(key+1)), (0x34000d, str(key+1))]:
                a, b, binary = property_range(value, prop)
                payload = struct.pack('<I', len(new)) + new if binary else new.encode() + b'\0'
                value = value[:a] + payload + value[b:]
        parts.append(struct.pack('<HH', tag, len(value)+4) + value)
    return b''.join(parts)


def pad_bank(component):
    return component['bank']['programs'][0]['sublayers']


def make_pad(proto, target, pad):
    result = copy.deepcopy(proto)
    key = pad['key']
    swaps = {}
    for path, field in result.fields():
        if path.endswith(('/uid', '/alternateuid')):
            uid = guid('pad/' + str(key) + path).hex
            internal = ('-'.join(uid[i:i+8] for i in range(0,32,8)) + '\0').encode()
            swaps[field.data] = target[path[1:]].data if path in ('/uid','/alternateuid') else internal
    for _, field in result.fields():
        if isinstance(field.data, bytes) and field.data in swaps:
            field.data = swaps[field.data]
    layer = result['sublayers'][0]
    label = pad['path'].stem.encode()
    result['name'].data = layer['name'].data = label + b'\0\xef\xbb\xbf'
    for name, field in layer.fields():
        if name.endswith('/Assign'):
            field.data = field.data.replace(b'QQPad', label)
    zone = layer['zones'][0]['zdata']
    zone.data = make_zone(zone.data, pad)
    return result


def pack_state(state, header):
    data = zlib.compress(encode(state), 3)
    block = bytes.fromhex(header) + struct.pack('<I', len(data)) + data
    return pack('I',len(block)) + block


def states(template, pads):
    comp = decode(base64.b64decode(template['component']))
    editor = decode(base64.b64decode(template['editor']))
    bank = pad_bank(comp)
    store = editor['ProductSettings']['ProjectStore']
    need(len(bank.data) == 128 and not store.data, 'Unexpected template contents')
    proto = bank[36]
    for pad in pads:
        k = pad['key']
        bank.data[str(k)] = make_pad(proto, bank[k], pad)
        store.data[store_id(k)] = Field(8, pad['path'].as_posix().encode() + b'\0')
    return pack_state(comp, template['prefix_a']), pack_state(editor, template['prefix_e'])


def ps_bytes(node):
    """Big-endian ProjectStore attributes, including local object links and wide UID strings."""
    def obj(t):
        return text(t.get('class'), False) + pack('Q', int(t.get('ID'))) + ps_bytes(t)
    buf = bytearray(pack('I', len(node)))
    for t in node:
        buf += text(t.get('name'), False)
        if t.tag == 'int':
            buf += pack('Hq', 1, int(t.get('value')))
        elif t.tag == 'float':
            buf += pack('Hd', 4, float(t.get('value')))
        elif t.tag == 'string':
            buf += pack('H', 8) + text(t.get('value'), t.get('wide') == 'true')
        elif t.tag == 'member':
            buf += pack('HH', 2, 6) + ps_bytes(t)
        elif t.tag == 'obj':
            if 'ref' in t.attrib:
                buf += pack('HHQ', 2, 21, int(t.get('ref')))
            else:
                buf += pack('HH', 2, 20) + obj(t)
        elif t.tag == 'list':
            kind = t.get('type')
            buf += pack('HHI', 2, {'obj':201, 'list':5, 'string':4}[kind], len(t))
            for item in t:
                if kind == 'string':
                    buf += text(item.get('value'), t.get('name') == 'UID' or item.get('wide') == 'true')
                elif kind == 'list':
                    buf += ps_bytes(item)
                else:
                    buf += pack('H',20) + obj(item)
        else:
            raise ValueError('Unsupported ProjectStore field')
    return bytes(buf)


def make_store(template, pads):
    store = ET.fromstring(template['store'])
    proto, = list(store[1])
    store[1].remove(proto)
    for i, pad in enumerate(pads):
        entry = copy.deepcopy(proto)
        path = pad['path']
        asset = guid('asset/' + str(pad['key']) + '/' + pad['sha256']).hex.upper()
        ids = {t.get('ID'):str(0x58410000 + 256*i + 16*j)
               for j, t in enumerate(entry.findall('.//obj[@ID]'))}
        values = {'@store':store_id(pad['key']), '@file':path.as_posix(), '@name':path.stem,
                  '@asset':asset, '@folder':str(path.parent) + os.sep, '@wav':path.name,
                  '@frames':str(pad['frames'])}
        for node in entry.iter():
            if node.get('value') in values:
                node.set('value', values[node.get('value')])
            for key in ('ID', 'ref'):
                if key in node.attrib:
                    node.set(key, ids[node.get(key)])
        store[1].append(entry)
    payload = ps_bytes(store)
    return pack('Q',len(payload)) + payload


def audio_path(path):
    return (text(path.name) + b'WAVE' + text('wav')*2 + text('Wave 文件') +
            pack('IH',1,0) + text(str(path.parent)+os.sep))


def media_nodes(pads, print_id):
    # Each file has its own FNPath and AudioFile. References use the same object ID.
    result = [pack('I',len(pads)+1)]
    for i, pad in enumerate(pads):
        j = 10000 + i*10
        fr, path = pad['frames'], pad['path']
        fn = ['FNPath',j,audio_path(path)]
        file = ['AudioFile',j+1,pack('QHHHf',fr,24,6,2,RATE),j,bytes(8)]
        segment = ['AClusterSegment',j+2,j+1,pack('QQQ',0,fr,0)]
        cluster = ['AudioCluster',j+3,j,pack('HI',2,1),file,pack('HI',1,1),segment]
        clip = ['PAudioClip',j+4,text(path.stem)+pack('IdI',10,1/RATE,0),fn,
                text('')+bytes.fromhex('0000000000030000000000000000')+pack('I',0),cluster,pack('HI',1,0)]
        result.append(['GTreeEntry',j+5,clip,pack('HI',0x263,0)+text(path.stem)+pack('I',i+5)])
    result.append(['GTreeEntry',11000,print_id,pack('HI',0x263,0)+text(Path(PRINT).stem)+pack('I',len(pads)+5)])
    return result


def render_graph(template, fields):
    """Resolve variable data, type declarations, object lengths and offsets afresh."""
    data = bytearray()
    classes, objects = {}, {}

    def descriptor(name, abstract):
        if name in classes:
            if not abstract:
                data.extend(pack('Q', (1 << 63) + classes[name]))
        else:
            classes[name] = len(data)
            data.extend(pack('q', -2 if abstract else -1) + text(name,False) +
                        pack('H', template['versions'][name]))

    def emit(node):
        if isinstance(node, bytes):
            data.extend(node)
        elif isinstance(node, str):
            if node.startswith('$'):
                for item in fields[node[1:]]:
                    emit(item)
            else:
                data.extend(base64.b64decode(node, validate=True))
        elif isinstance(node, int):
            data.extend(pack('Q', objects[node]))
        elif len(node) == 1:
            descriptor(node[0], True)
        else:
            kind, key, *items = node
            for parent in template['parents'].get(kind, ()):
                descriptor(parent, True)
            descriptor(kind, False)
            need(key not in objects, 'Duplicate object')
            objects[key] = at = len(data)
            data.extend(bytes(8))
            for child in items:
                emit(child)
            struct.pack_into('>Q', data, at, len(data)-at-8)
    for part in template['graph']:
        emit(part)
    return bytes(data)


def note_bytes(notes):
    result = bytearray()
    for start, key, velocity, duration in notes:
        result += pack('BdBBBH',144,start,0,key,velocity,0)
        result += pack('I4sHq4sHd4sHd4sHd4sHq',5,b'GLFX',1,0,b'Pler',4,0.0,b'TDRH',4,
                       velocity/127,b'VffO',4,0.0,b'adcn',1,0x2000000000)
        result += pack('d',duration) + bytes(17)
    return bytes(result)


def assemble(template, folder, pads, notes, bpm, ticks, frames):
    left = base64.b64decode(template['header'])
    right = bytearray(base64.b64decode(template['trailer']))
    for off in template['right_positions']:
        struct.pack_into('>d',right,off,ticks/PPQ*60/bpm)
    state, editor = states(template, pads)
    fields = dict(component=[state], editor=[editor], store=[make_store(template, pads)],
                  media=media_nodes(pads,template['print_id']), bpm=[pack('f',bpm)], beat=[pack('f',60/bpm)],
                  ticks=[pack('Hddd',0,0,ticks,0)], count=[pack('IB',len(notes),7)], hits=[note_bytes(notes)],
                  print_length=[pack('Hddd',0,0,frames,0)], print_frames=[pack('QHHHf',frames,24,6,2,RATE)],
                  print_segment=[pack('QQQ',0,frames,0)],
                  print_path=[audio_path(folder/'Audio'/PRINT)],
                  folder=[text(folder.name),template['folder_format'],text(str(folder.parent)+os.sep)],
                  project=[text(PROJECT),template['document_format'],text(str(folder)+os.sep)])
    body = render_graph(template, fields)
    out = bytearray(left + pack('Q',len(body)) + body + right)
    struct.pack_into('>Q',out,4,len(out)-16)
    return bytes(out)


def read_state(data, field, lead):
    marker = text(field,False) + pack('HH',2,7)
    magic = bytes.fromhex('00000038030000200000007f' if lead==16 else '0000003878563412030000200000007f')
    need(data.count(magic)==1, 'Expected one Drum Machine ' + field)
    pos = data.index(magic) - 4
    need(data[pos-len(marker):pos] == marker, 'Wrong state header')
    n = struct.unpack_from('>I',data,pos)[0]
    block = data[pos+4:pos+4+n]
    need(len(block) == n and n >= lead and struct.unpack_from('<I',block,lead-4)[0] == n-lead,
         'Bad length in ' + field)
    z = zlib.decompressobj()
    raw = z.decompress(block[lead:], 1024*1024)
    need(z.eof and not z.unused_data, 'Incomplete or oversized ' + field)
    return decode(raw)


def audit_states(data, pads):
    comp = read_state(data,'audioComponent',16)
    editor = read_state(data,'editController',20)
    bank = pad_bank(comp)
    paths = editor['ProductSettings']['ProjectStore'].data
    wanted = {p['key'] for p in pads}
    need(len(bank.data)==128 and {i for i in range(128) if 'sublayers' in bank[i].data} == wanted,
         'Wrong set of loaded pads')
    need(set(paths) == {store_id(k) for k in wanted}, 'Editor StorageUID mismatch')
    seen = set()
    for pad in pads:
        k, path, frames = pad['key'], pad['path'], pad['frames']
        layer = bank[k]['sublayers'][0]
        need(paths[store_id(k)].data == path.as_posix().encode() + b'\0', 'Editor path mismatch')
        need(comp['bank']['programs'][0]['attributes']['layerPadPosition_'+str(k)].data.split(b'\0')[0] ==
             str(k).encode(), 'Wrong layer position')
        need(bank[k]['name'].data == layer['name'].data == path.stem.encode() + b'\0\xef\xbb\xbf', 'Wrong pad name')
        fields = dict(zones(layer['zones'][0]['zdata'].data))
        ids = [x.data for name,x in bank[k].fields() if name.endswith(('/uid','/alternateuid'))] + [fields[0]]
        need(len(ids)==len(set(ids)) and seen.isdisjoint(ids),'Duplicate pad identity')
        seen.update(ids)
        need(fields[1].decode() == path.stem and struct.unpack('<4H',fields[5]) == (k,k,0,127),
             'Zone name or key range mismatch')
        props = fields[13]
        need(read_property(props,0xa0001) == str(path).encode('utf-16le')+b'\0\0', 'Component path mismatch')
        for tag, val in [(0xa0002,pitch(k)),(0xa0004,'One-Shot'),(0xa000b,str(frames-1)),
                         (0x340005,str(k+1)), (0x34000d,str(k+1))]:
            need(read_property(props,tag) == val, 'Wrong trigger or boundary on pad '+str(k))
        desc = read_property(props,0xa0065)
        need(struct.unpack_from('<Q',desc,10)[0] == 44+frames*6 and
             struct.unpack_from('<IIf',desc,26) == (2,3,48000.) and
             struct.unpack_from('<QQQI',desc,42) == (frames,44,0,len(path.name.encode('utf-16le'))//2) and
             desc[70:].decode('utf-16le') == path.name+'\0', 'Bad sample descriptor')


def verify_bytes(data, template, folder, pads, notes, bpm, ticks, frames):
    need(data[:4]==b'RIF2' and struct.unpack_from('>Q',data,4)[0] == len(data)-16, 'RIF2 length mismatch')
    need(data.count(text('MDrumTrackEvent',False))==1 and data.count(text('MAudioTrackEvent',False))==1,
         'Unexpected track layout')
    need(data.count(text('O|'+CID+'-0|Input 1',False))==1, 'Drum port mismatch')
    audit_states(data,pads)
    need(data.count(make_store(template,pads)) == 1, 'ProjectStore mismatch')
    need(data.count(note_bytes(notes))==1, 'MIDI mismatch')
    for pad in pads:
        need(data.count(audio_path(pad['path'])) == 1, 'Media pool mismatch')
    need(data == assemble(template,folder,pads,notes,bpm,ticks,frames), 'Project differs from generated layout')


def pcm(raw):
    need(len(raw) >= 50 and raw[:4]==b'RIFF' and raw[8:16]==b'WAVEfmt ' and
         struct.unpack_from('<I',raw,4)[0]==len(raw)-8 and
         struct.unpack_from('<IHHIIHH',raw,16)==(16,1,2,RATE,RATE*6,6,24) and
         raw[36:40]==b'data' and struct.unpack_from('<I',raw,40)[0]==len(raw)-44 and
         (len(raw)-44)%6==0, 'Expected stereo PCM24 48 kHz WAV with a 44-byte header and no extra chunks')
    return raw[44:]


def read_audio(path):
    need(path.is_file() and path.suffix.lower()=='.wav' and path.stat().st_size <= 44+RATE*6*30,
         'Missing or oversized WAV (30 seconds maximum) ' + str(path))
    raw = path.read_bytes()
    pcm(raw)
    return raw


def as_wave(samples):
    return (b'RIFF' + struct.pack('<I',36+len(samples)) + b'WAVEfmt ' +
            struct.pack('<IHHIIHH',16,1,2,RATE,RATE*6,6,24) + b'data' + struct.pack('<I',len(samples)) + samples)


def synth(key):
    buf = bytearray()
    for i in range((key-35)*240+3600):
        s = round(1600000*math.exp(-i/880)*math.sin(math.tau*(110+47*(key-36))*i/RATE))
        buf.extend(s.to_bytes(3, 'little', signed=True)*2)
    return as_wave(buf)


def mix(pads, notes, bpm, frames):
    # Independent illustration only. No claim about Cubase's gain or voice rules.
    from array import array
    waveforms = {p['key']:pcm(p['path'].read_bytes()) for p in pads}
    need(sum(len(waveforms[key])//6 for _,key,_,_ in notes)<=24000000, 'Split this large preview into shorter examples')
    samples = array('d',[0.])*(2*frames)
    for tick, key, v, _ in notes:
        base = round(tick/PPQ*60/bpm*RATE)*2
        gain = (v/127)**2
        raw = waveforms[key]
        for j in range(0,len(raw),3):
            samples[(base+j//3)%len(samples)] += gain * int.from_bytes(raw[j:j+3], 'little', signed=True)
    peak = max(map(abs,samples))
    scale = min(1.0, 8000000/max(1,peak))
    buf = bytearray()
    for value in samples:
        buf.extend(round(value*scale).to_bytes(3, 'little', signed=True))
    return as_wave(buf), scale


def score(kit):
    need(type(kit) is dict and set(kit)=={'bpm','bars','pads','notes'}, 'Expected bpm, bars, pads and notes')
    bpm,bars,items,notes=(kit[k] for k in ('bpm','bars','pads','notes'))
    need(type(bpm) in (int,float) and 20<=bpm<=300 and type(bars) is int and 1<=bars<=32,
         'Use 20..300 BPM and 1..32 whole bars')
    ticks = bars*4*PPQ
    need(ticks/PPQ*60/bpm<=30,'Maximum 30 seconds per loop')
    need(isinstance(items,list) and 1<=len(items)<=16, 'Use 1..16 pads')
    keys = set()
    for pad in items:
        need(type(pad) is dict and set(pad)=={'key','file'} and type(pad['key']) is int
             and 36<=pad['key']<=51 and pad['key'] not in keys and type(pad['file']) is str
             and pad['file'].strip(),'Each pad needs a distinct key 36..51 and a WAV file')
        keys.add(pad['key'])
    need(36 in keys, 'This single-pad layout requires a sample at MIDI 36')
    need(type(notes) is list and 1<=len(notes)<=4096, 'Expected 1..4096 notes')
    for row in notes:
        need(type(row) is list and len(row)==4 and all(type(x) is int for x in row),
             'Use integer arrays [tick,key,velocity,duration_ticks]')
        tick,key,v,duration=row
        need(0<=tick<tick+duration<=ticks and key in keys and 1<=v<=127, 'Check note, mapping or loop boundary '+str(row))
    return bpm, ticks, round(ticks/PPQ*60/bpm*RATE), sorted(notes,key=lambda r:(r[0],r[1],r[3],r[2]))


def put(path, content):
    with path.open('xb') as f:
        f.write(content)


def load_json(path):
    need(path.stat().st_size<4*1024*1024, 'Unexpected input size')
    return json.loads(path.read_text(encoding='utf-8-sig'))


def manifest_pads(kit, folder):
    pads = []
    for item in sorted(kit['pads'],key=lambda r:r['key']):
        path = folder/item['file']
        need(path.parent == folder/'Audio' and not path.is_symlink() and path.resolve().parent == folder/'Audio',
             'Expected a local file inside the generated Audio directory')
        raw = read_audio(path)
        stat = path.stat()
        times = (int(stat.st_mtime)+2177510400, int(getattr(stat,'st_birthtime',stat.st_ctime))+2177510400)
        need(all(0<=x<2**32 for x in times), 'Timestamp outside the measured layout')
        pads.append(dict(key=item['key'],path=path,frames=(len(raw)-44)//6,times=times,sha256=sha(raw)))
    return pads


def verify(folder, template):
    kit = load_json(folder/'kit.json')
    bpm, ticks, frames, notes = score(kit)
    pads = manifest_pads(kit, folder)
    preview, scale = mix(pads, notes, bpm, frames)
    need(read_audio(folder/'Audio'/PRINT) == preview, 'Independent preview differs')
    data = (folder/PROJECT).read_bytes()
    verify_bytes(data, template, folder, pads, notes, bpm, ticks, frames)
    return dict(project=PROJECT, sha256=sha(data), status='file_check_only', host_open_verified=False,
                host_sound_verified=False, offline_mix_only=True, preview_muted=True, preview_scale=scale,
                preview_sha256=sha(preview), bpm=bpm, ppq=PPQ, ticks=ticks, notes=len(notes),
                kit_sha256=sha((folder/'kit.json').read_bytes()),
                pads=[dict(key=p['key'], name=pitch(p['key']).replace(' ',''), file=p['path'].name,
                           hits=sum(n[1]==p['key'] for n in notes), frames=p['frames'], sha256=p['sha256'],
                           storage_uid=store_id(p['key'])) for p in pads])


def create(kit, parent, folder, template, demo):
    bpm, ticks, frames, notes = score(kit)
    inputs = []
    for pad in kit['pads']:
        k = pad['key']
        src = parent / pad['file']
        need(not str(src).startswith('\\\\'), 'Use local files')
        raw = synth(k) if demo else read_audio(src)
        stem = src.stem
        need(0<len(stem)<=64 and not any(c in stem for c in '<>:"/\\|?*') and
             not any(ord(c)<32 for c in stem), 'Use short local sample names')
        fn = str(k) + ' ' + stem + '.wav'
        if stem.startswith(str(k)+' '):
            fn = stem+'.wav'
        need(len(str(folder/'Audio'/fn).encode('utf-16le')) < 500, 'Use a shorter output directory')
        pad['file']='Audio/'+fn
        inputs.append((pad['file'], raw))
    folder.mkdir(parents=True, exist_ok=False)
    (folder/'Audio').mkdir()
    for name, raw in inputs:
        put(folder/name, raw)
    put(folder/'kit.json', (json.dumps(kit,ensure_ascii=False,indent=2)+'\n').encode())
    pads = manifest_pads(kit, folder)
    preview, _ = mix(pads, notes, bpm, frames)
    put(folder/'Audio'/PRINT,preview)
    data = assemble(template,folder,pads,notes,bpm,ticks,frames)
    verify_bytes(data,template,folder,pads,notes,bpm,ticks,frames)
    put(folder/PROJECT,data)
    receipt = verify(folder,template)
    put(folder/'verified.json',(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode())
    return receipt


def midi_notes(kit, source, cli):
    """Use the exact CLI matched by Agent接口索引.json for the optional standard MIDI route."""
    sys.path.insert(0, str(HERE))
    from create_and_verify import backend, call
    command = backend(cli, False)
    path = source.resolve(strict=True)
    need(path.suffix.lower() in ('.mid','.midi') and path.stat().st_size < 4*1024*1024,
         'Expected a small standard MIDI drum clip')
    need(kit['notes']==[], 'Use notes: [] when importing MIDI. Refusing to discard existing notes.')
    source_hash = sha(path.read_bytes())
    summary = call(command,op='summary',source=str(path))
    need(summary['source_sha256']==source_hash and summary['gap_count']==0,
         'Source changed or note pairing is ambiguous')
    counts = summary['counts']
    need(0<counts.get('note',0)<=4096 and sum(counts.values())<=8192, 'Check the number of MIDI events')
    need(set(counts)<={'track','note','meter','tempo','text'}, 'Export an isolated notes-only drum clip')
    mapping = {}
    for pad in kit['pads']:
        key = pad.pop('from_key',pad['key'])
        need(type(key) is int and 0<=key<=127 and key not in mapping, 'Duplicate or invalid MIDI source key')
        mapping[key] = pad['key']
    inputs = set()
    ppq = summary['ppq']

    def tick(n):
        result, rem = divmod(n*PPQ,ppq)
        need(not rem, 'Position cannot be represented exactly at 480 PPQ')
        return result

    offset = 0
    while True:
        page = call(command,op='query',source=str(path),limit=100,offset=offset)
        need(page['source_sha256']==source_hash, 'MIDI source changed during inventory')
        for row in page['items']:
            values = row['values']
            if row['kind']=='note':
                inputs.add((row['id'].split('/')[0],values['channel']))
                start = tick(values['start_tick'])
                end = tick(values['end_tick'])
                key = values['pitch']
                need(key in mapping, 'Unmapped input MIDI note ' + str(key))
                kit['notes'].append([start,mapping[key],values['velocity'],end-start])
            elif row['kind']=='tempo':
                need(abs(values['bpm']-kit['bpm'])<0.002, 'Tempo mismatch. Use one matching BPM.')
            elif row['kind']=='meter':
                need((values['numerator'],values['denominator'])==(4,4), 'Use a 4/4 MIDI clip')
        n = page['next_offset']
        if n is None:
            break
        need(n>offset,'Bad MIDI cursor')
        offset=n
    need(len(inputs)==1 and len(kit['notes'])==counts['note'] and sha(path.read_bytes())==source_hash,
         'Use one stable MIDI source with one drum track and channel')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    demo = commands.add_parser('demo', help='16 synthesized test tones, no source files needed')
    demo.add_argument('--out', required=True, type=Path)
    build = commands.add_parser('build', help='Use a kit JSON and its WAV files')
    build.add_argument('kit',type=Path)
    build.add_argument('--out', required=True, type=Path)
    build.add_argument('--midi',type=Path,help='One drum track and channel, via the matching QQ Daddy CLI')
    build.add_argument('--cli',help='Absolute QQ Daddy CLI path for --midi')
    check = commands.add_parser('verify',help='Check an unmodified generated folder at its original path')
    check.add_argument('folder',type=Path)
    args = parser.parse_args()
    need(sys.platform in ('win32','darwin') and sys.version_info>=(3,10),'Requires Windows or macOS and Python 3.10+')
    recipe = (HERE/LAYOUT).read_bytes()
    need(sha(recipe)==LAYOUT_SHA256, 'Wrong layout. Extract the entire ZIP again.')
    template = json.loads(gzip.decompress(recipe))
    if args.mode=='verify':
        folder = args.folder.resolve(strict=True)
        receipt = verify(folder,template)
        need(receipt == load_json(folder/'verified.json'), 'Receipt mismatch')
    else:
        folder = args.out.expanduser().resolve()
        need(not folder.exists() and folder.name and not str(folder).startswith('\\\\'), 'Choose a new local folder')
        if args.mode=='demo':
            kit = dict(bpm=120,bars=1,pads=[dict(key=k,file='Tone.wav') for k in range(36,52)],
                       notes=[[i*120,36+i,80+i,60] for i in range(16)])
            parent = HERE
        else:
            parent = args.kit.resolve(strict=True).parent
            kit = load_json(args.kit)
            if args.midi:
                midi_notes(kit,args.midi,args.cli)
            else:
                need(not args.cli, '--cli applies only with --midi')
        receipt = create(kit,parent,folder,template,args.mode=='demo')
    print(json.dumps(dict(folder=str(folder),pads=len(receipt['pads']),notes=receipt['notes'],
                          sha256=receipt['sha256'],status=receipt['status'],host_open_verified=False),
                     ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        sys.exit('drum_machine14: ' + str(exc) + '. No output is ready without verified.json.')
