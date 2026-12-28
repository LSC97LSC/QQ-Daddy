"""Offline edits of selected, explicitly mapped fields in DAW project documents."""
import copy
import gzip
import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile
import zlib
from xml.parsers import expat
from xml.sax.saxutils import escape

from parameter_model import Index, Row, number

FORMATS = {'.flp': 'FL Studio', '.dawproject': 'DAWproject', '.als': 'Ableton Live', '.rpp': 'REAPER',
           '.mmp': 'LMMS', '.mmpz': 'LMMS', '.ardour': 'Ardour'}
MAX_DOCUMENT = 256 * 1024 * 1024
ATTR = re.compile(rb"""\s+([:\w.-]+)\s*=\s*(["'])(.*?)\2""", re.S)
TEXT, BOOL, FLAG = 'text', 'bool', 'flag'
FLOAT = ('float', -1e12, 1e12)
POS = ('float', 0, 1e12)
DURATION = ('float', 0, 1e12)
KEY = ('int', 0, 127)
UNIT = ('float', 0, 1)
BPM = ('float', 1, 1000)
INT = ('int', 0, 2**31-1)

# Native units are intentionally exposed by name. Note time is relative to its container.
DAW = {
    'Track': ('track', {'name': TEXT}),
    'Note': ('note', {'key': KEY, 'time': FLOAT, 'duration': DURATION, 'vel': UNIT, 'rel': UNIT}),
    'Clip': ('clip', {'name': TEXT, 'time': FLOAT, 'duration': DURATION}),
    'Marker': ('marker', {'name': TEXT, 'time': FLOAT}),
    'Tempo': ('tempo', {'value': BPM}),
    'Volume': ('volume', {'value': POS}),
    'Pan': ('pan', {'value': UNIT}),
    'Mute': ('mute', {'value': BOOL}),
}
LMMS = {
    'track': ('track', {'name': TEXT, 'muted': FLAG, 'solo': FLAG}),
    'pattern': ('clip', {'name': TEXT, 'pos': INT, 'muted': FLAG}),
    'note': ('note', {'key': KEY, 'pos': INT, 'vol': ('int', 0, 200), 'pan': ('int', -100, 100)}),
    'head': ('transport', {'bpm': BPM}),
}
ARDOUR = {'Region': ('clip', {'name': TEXT}), 'Location': ('marker', {'name': TEXT})}
ALS_TRACKS = {'AudioTrack', 'MidiTrack', 'GroupTrack', 'ReturnTrack', 'MasterTrack', 'MainTrack'}


def digest(stream):
    stream.seek(0)
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        result.update(block)
    stream.seek(0)
    return result.hexdigest()


def limited(stream):
    data = stream.read(MAX_DOCUMENT + 1)
    if len(data) > MAX_DOCUMENT:
        raise ValueError('Project document exceeds 256 MiB')
    return data


def read_document(stream, suffix):
    stream.seek(0)
    if suffix == '.dawproject':
        with zipfile.ZipFile(stream) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or 'project.xml' not in names:
                raise ValueError('Ambiguous archive or missing project.xml')
            with archive.open('project.xml') as project:
                return limited(project)
    if suffix == '.als':
        with gzip.GzipFile(fileobj=stream) as project:
            return limited(project)
    if suffix == '.mmpz':
        expected = int.from_bytes(stream.read(4), 'big')
        if not 0 < expected <= MAX_DOCUMENT:
            raise ValueError('Invalid Qt compressed project size')
        dec = zlib.decompressobj()
        data = dec.decompress(limited(stream), expected + 1)
        if len(data) != expected or not dec.eof or dec.unused_data:
            raise ValueError('Incomplete compressed project')
        return data
    return limited(stream)


def convert(value, rule, writing=False):
    if rule == TEXT:
        if not isinstance(value, str) or (writing and (len(value) > 4096 or any(ord(c) < 32 for c in value))):
            raise ValueError('Invalid text value')
        return value
    if rule in (BOOL, FLAG):
        if writing:
            if type(value) is not bool:
                raise ValueError('Expected true or false')
            return value
        return {'true': True, '1': True, 'false': False, '0': False}[value]
    kind, low, high = rule
    n = value if writing else float(value)
    return number(n, low, high, kind == 'int')


def encoded(value, rule, rpp):
    val = convert(value, rule, True)
    if rule == TEXT:
        if rpp:
            for quote in ('"', "'", chr(96)):
                if quote not in val:
                    return (quote + val + quote).encode()
            raise ValueError('Name cannot be represented as a REAPER quoted token')
        return escape(val, {'"': '&quot;', "'": '&apos;'}).encode()
    if rule in (BOOL, FLAG):
        return (('1' if val else '0') if rule == FLAG else ('true' if val else 'false')).encode()
    return str(val).encode('ascii')


def xml_index(data, suffix):
    idx = Index()
    parser = expat.ParserCreate()
    stack = []
    contexts = []
    sequence = 0
    roots = {'.dawproject': 'Project', '.als': 'Ableton', '.ardour': 'Session',
             '.mmp': 'lmms-project', '.mmpz': 'lmms-project'}
    def reject(*args):
        raise ValueError('Unsupported external declaration or character encoding')
    def declaration(version, encoding, standalone):
        if encoding and encoding.lower().replace('-', '') not in ('utf8', 'usascii'):
            reject()
    parser.XmlDeclHandler = declaration
    parser.EntityDeclHandler = parser.ExternalEntityRefHandler = reject
    if data[:2] in (b'\xff\xfe', b'\xfe\xff') or b'\0' in data[:80]:
        reject()

    def start(tag, attrs):
        nonlocal sequence
        sequence += 1
        parent = stack[-1] if stack else ''
        track = contexts[-1][0] if contexts else ''
        unit = contexts[-1][1] if contexts else ''
        if not stack and tag != roots[suffix]:
            raise ValueError('Unexpected document root: ' + tag)
        spec = None
        details = {}
        if suffix == '.dawproject':
            if not stack and attrs.get('version') != '1.0':
                raise ValueError('Expected DAWproject 1.0')
            if tag == 'Track':
                track = attrs.get('id', 'track-' + str(sequence))
            elif tag == 'Lanes':
                track = attrs.get('track', track)
            unit = attrs.get('timeUnit', unit)
            spec = DAW.get(tag)
            if tag in ('Volume', 'Pan', 'Mute') and parent != 'Channel':
                spec = None
            if tag == 'Tempo' and parent != 'Transport':
                spec = None
            if tag in ('Note', 'Clip', 'Marker'):
                details['timeUnit'] = unit or 'inherited'
            if tag in ('Volume', 'Pan','Tempo'):
                details.update({k: attrs[k] for k in ('unit','min','max') if k in attrs})
            if parent == 'Points' and tag in ('RealPoint','IntegerPoint','BoolPoint'):
                rules = {'RealPoint': FLOAT, 'IntegerPoint': ('int',-2147483648,2147483647), 'BoolPoint': BOOL}
                spec = ('automation_point', {'value':rules[tag]})
                details.update(time=attrs.get('time'),timeUnit=unit or 'inherited',lane=str(contexts[-1][2]))
            if tag == 'Target' and parent == 'Points':
                spec = ('automation_target', {})
                details.update(attrs)
                details['lane'] = str(contexts[-1][2])
            if tag == 'Clip':
                unit = attrs.get('contentTimeUnit', unit)
            if tag == 'File' and 'path' in attrs:
                spec = ('file', {})
                details.update({k: attrs[k] for k in ('path', 'external') if k in attrs})
            if tag.endswith('Plugin') and 'deviceID' in attrs:
                spec = ('plugin', {})
                details.update({k: attrs[k] for k in ('deviceID', 'deviceName') if k in attrs})
        elif suffix in ('.mmp', '.mmpz'):
            if tag == 'track' and parent == 'trackcontainer':
                track = 'track-' + str(sequence)
            if (tag, parent) in {('track','trackcontainer'), ('note','pattern'), ('pattern','track'),
                                  ('head','lmms-project'), ('note','midiclip'), ('midiclip','track')}:
                spec = LMMS.get(tag, LMMS['pattern'])
                if tag == 'note' and int(attrs.get('len', '0')) > 0:
                    spec = (spec[0], dict(spec[1], len=('int', 1, 2**31-1)))
        elif suffix == '.ardour':
            if (tag, parent) in {('Region', 'Playlist'), ('Location', 'Locations')}:
                if parent == 'Locations' and 'IsSessionRange' in attrs.get('flags',''):
                    spec = None
                else:
                    spec = ARDOUR[tag]
                    details.update({k: attrs[k] for k in ('position', 'length', 'start', 'end') if k in attrs})
            if tag == 'Playlist':
                track = attrs.get('name', '')
        else:
            if tag in ALS_TRACKS and parent in ('Tracks','LiveSet'):
                track = tag + '-' + attrs.get('Id', str(sequence))
                spec = ('track', {})
                details['type'] = tag
            if tag == 'EffectiveName' and parent == 'Name' and len(stack) >= 2 and stack[-2] in ALS_TRACKS:
                spec = ('track_name', {})
                details['name'] = attrs.get('Value','')
            if tag == 'MidiNoteEvent' and parent == 'Notes' and 'KeyTrack' in stack:
                spec = ('note', {'Time': FLOAT, 'Duration': DURATION, 'Velocity': ('float',1,127),
                                 'OffVelocity': ('float',0,127), 'IsEnabled': BOOL})
                details['key_lane'] = contexts[-1][2]
            if tag == 'MidiKey' and parent == 'KeyTrack':
                spec = ('key_lane', {})
                details.update(key_lane=contexts[-1][2], pitch=int(attrs['Value']))
            if tag == 'Name' and parent in ('AudioClip', 'MidiClip', 'Locator') and 'Value' in attrs:
                spec = ('marker' if parent == 'Locator' else 'clip', {'Value': TEXT})
        lane = contexts[-1][2] if contexts else ''
        if tag in ('KeyTrack','Points'):
            lane = str(sequence)
        stack.append(tag)
        contexts.append((track,unit,lane))
        if spec is None:
            return
        kind, rules = spec
        row = idx.add(Row('node/' + str(sequence), track, kind, details))
        needed = attrs.keys() & rules.keys()
        if not needed:
            return
        pos = parser.CurrentByteIndex
        begin = pos + 1 + len(tag.encode())
        for m in iter_attrs(data, begin):
            key = m[1].decode('utf8')
            if key not in needed:
                continue
            rule = rules[key]
            try:
                row.values[key] = convert(attrs[key], rule)
            except (ValueError, KeyError, OverflowError):
                row.values[key] = attrs[key]
                continue
            row.setters[key] = (*m.span(3), rule)

    def end(tag):
        stack.pop()
        contexts.pop()
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.Parse(data, True)
    return idx


def iter_attrs(data, pos):
    while True:
        m = ATTR.match(data, pos)
        if not m:
            return
        yield m
        pos = m.end()


def rpp_index(data):
    idx = Index()
    stack = []
    offset = 0
    tracks = 0
    for line in data.splitlines(keepends=True):
        text = line.strip()
        if text.startswith(b'<'):
            block = text[1:].split(None, 1)[0]
            if not stack and block != b'REAPER_PROJECT':
                raise ValueError('Unexpected REAPER project header')
            track = stack[-1][1] if stack else ''
            row = None
            if (block == b'TRACK' and len(stack)==1) or (block == b'ITEM' and stack and stack[-1][0] == b'TRACK'):
                if block == b'TRACK':
                    tracks += 1
                    track = 'track-' + str(tracks)
                row = idx.add(Row('node/' + str(len(idx.rows)+1), track,
                                  'track' if block == b'TRACK' else 'clip', {}))
            stack.append((block,track,row))
        elif text == b'>':
            if not stack:
                raise ValueError('Unexpected REAPER block end')
            stack.pop()
        elif stack and stack[-1][2] is not None:
            block, track, row = stack[-1]
            pair = text.split(None, 1)
            if len(pair)==2 and (pair[0]==b'NAME' or (block==b'ITEM' and pair[0] in (b'POSITION',b'LENGTH'))):
                field = pair[0].decode()
                raw = pair[1]
                pos = offset + line.index(raw, line.index(pair[0])+len(pair[0]))
                rule = TEXT if field=='NAME' else (FLOAT if field=='POSITION' else DURATION)
                val = raw
                if rule==TEXT and raw[:1] in (b'"',b"'",bytes([96])) and raw[-1:]==raw[:1]:
                    val = raw[1:-1]
                row.values[field] = convert(val.decode('utf8'),rule)
                row.setters[field] = (pos,pos+len(raw),rule)
        offset += len(line)
    if stack or not data.lstrip().startswith(b'<REAPER_PROJECT'):
        raise ValueError('Incomplete REAPER project')
    return idx


def write_document(source, target, suffix, data):
    source.seek(0)
    if suffix == '.dawproject':
        with zipfile.ZipFile(source) as old, zipfile.ZipFile(target,'w',allowZip64=True) as new:
            new.comment = old.comment
            for entry in old.infolist():
                meta = copy.copy(entry)
                if entry.filename == 'project.xml':
                    new.writestr(meta, data)
                else:
                    with old.open(entry) as a, new.open(meta,'w',force_zip64=entry.file_size>=2**31) as b:
                        shutil.copyfileobj(a,b,1024*1024)
    elif suffix == '.als':
        with gzip.open(target,'wb',compresslevel=5) as out:
            out.write(data)
    elif suffix == '.mmpz':
        target.write_bytes(len(data).to_bytes(4,'big') + zlib.compress(data))
    else:
        target.write_bytes(data)


def execute(path, q, version):
    from project_api import matches, records, page
    from collections import Counter
    op, suffix = q['op'], path.suffix.lower()
    common = {'op','source'}
    query_fields = {'kind','track','id','parameter'}
    accepted = {'summary': set(), 'query': query_fields | {'offset','limit'},
                'apply': query_fields | {'source_sha256','destination','changes'}, 'gaps': {'offset','limit'}}
    if op not in accepted or q.keys() - (common | accepted[op]):
        raise ValueError('Unsupported operation or filter for ' + FORMATS[suffix])
    with path.open('rb') as source:
        fingerprint = digest(source)
        data = read_document(source, suffix)
        if suffix == '.flp':
            from portable_flp import index_flp
            indexer = index_flp
        elif suffix == '.rpp':
            indexer = rpp_index
        else:
            def indexer(raw):
                return xml_index(raw,suffix)
        idx = indexer(data)
        base = dict(version=version,format=FORMATS[suffix],source_sha256=fingerprint)
        if suffix=='.flp':
            base.update(fl_version=idx.fl_version,ppq=idx.ppq,bpm=idx.bpm,selected_arrangement=idx.active)
        if op == 'summary':
            return dict(base,counts=dict(Counter(r.kind for r in idx.rows.values())))
        if op == 'gaps':
            if suffix=='.flp':
                return dict(base,**page([{'reason':'Use transfer_project for fixed-tempo patterns and WAV. Check external media, automation, instruments and clip offsets in FL.'}],q))
            return dict(base,**page([{'reason':'Only listed fields are mapped. Times use native container units; review or cross-format conversion is unavailable.'}],q))
        if op == 'query':
            return dict(base,**page(records(idx,q),q))
        if q.get('source_sha256') != fingerprint:
            raise ValueError('Source fingerprint changed or missing')
        dest = Path(q['destination']).absolute()
        if dest.exists() or dest.suffix.lower()!=suffix:
            raise ValueError('Choose a new file with the same extension')
        changes = q.get('changes')
        if type(changes)!=list or not 1<=len(changes)<=2048:
            raise ValueError('Expected 1–2048 changes')
        patches, wanted = [], {}
        for change in changes:
            rid,key = change['id'], change['parameter']
            row = idx.rows[rid]
            if not matches(row,q,idx.ppq) or q.get('parameter','').casefold() not in key.casefold():
                raise ValueError('Edit outside requested filter')
            if (rid,key) in wanted or key not in row.setters or row.values[key]!=change['expect']:
                raise ValueError('Unsupported, repeated or stale field: ' + rid + '/' + key)
            start,end,rule = row.setters[key]
            value = change['value']
            if suffix == '.dawproject' and key == 'value' and rule not in (BOOL,FLAG):
                for limit,sign in [('min',-1),('max',1)]:
                    if limit in row.values and sign*convert(value,rule,True)>sign*float(row.values[limit]):
                        raise ValueError('Value outside the parameter range')
            if suffix == '.flp':
                replacement = convert(value,rule,True).to_bytes(end-start,'little')
            else:
                replacement = encoded(value,rule,suffix=='.rpp')
            patches.append((start,end,replacement))
            wanted[rid,key] = value
        result = bytearray()
        previous = 0
        for start,end,chunk in sorted(patches):
            if start < previous:
                raise ValueError('Overlapping fields')
            result.extend(memoryview(data)[previous:start])
            result.extend(chunk)
            previous = end
        result.extend(memoryview(data)[previous:])
        dest.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent,prefix='.qq-project-',delete=False) as tmp:
            candidate = Path(tmp.name)
        try:
            write_document(source,candidate,suffix,result)
            with candidate.open('rb') as check:
                actual = read_document(check,suffix)
            if actual!=result:
                raise ValueError('Saved document differs from requested edits')
            back = indexer(actual)
            if back.rows.keys()!=idx.rows.keys() or any(back.rows[r].values[k]!=v for (r,k),v in wanted.items()):
                raise ValueError('Read-back mismatch')
            if not os.path.samestat(path.stat(), os.fstat(source.fileno())) or digest(source)!=fingerprint:
                raise ValueError('Source changed while editing')
            os.link(candidate,dest)
        finally:
            candidate.unlink(missing_ok=True)
        return dict(base,result={'destination':str(dest),'verified_changes':len(wanted),
                                 'relative_media_base_changed':path.parent.resolve()!=dest.parent.resolve()})

