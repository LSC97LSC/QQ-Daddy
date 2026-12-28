"""Offline inspection of saved Studio One and Bitwig projects; external media stay in place."""
from collections import Counter
import hashlib
import math
import zipfile
from xml.parsers import expat

from parameter_model import Index, Row

FORMATS = {'.song': 'Studio One song', '.bwproject': 'Bitwig Studio'}
MAX_XML = 48 * 1024**2


def xml_rows(archive, name, start, end, observe=None):
    info = archive.getinfo(name)
    if info.file_size > MAX_XML:
        raise ValueError('Project XML exceeds the per-document size limit')
    # The native XML uses undeclared x:id attributes. Parse the original qualified names.
    parser = expat.ParserCreate()
    stack = []
    total = 0

    def begin(tag, attrs):
        nonlocal total
        total += 1
        if len(stack) >= 128 or total > 500000:
            raise ValueError('Project XML exceeds the structural limit')
        stack.append((tag,attrs))
        row = start(tag, attrs, stack)
        if observe:
            observe(name, tag, attrs, stack, parser.CurrentByteIndex, row)

    def finish(tag):
        end(tag)
        stack.pop()

    def reject(*_):
        raise ValueError('External entities and document types are unsupported in project XML')

    parser.StartElementHandler, parser.EndElementHandler = begin, finish
    parser.StartDoctypeDeclHandler = parser.ExternalEntityRefHandler = reject
    with archive.open(info) as src:
        parser.ParseFile(src)


def studio(stream):
    from studio_xml import Layout
    layout = Layout()
    idx = Index()
    serial = Counter()
    track_stack = []
    performances = {}
    references = Counter()
    pool = {}
    edit_info = {}
    metadata = {}
    roots = set()
    def add(prefix, kind, attrs, track=''):
        key = (prefix,kind)
        serial[key] += 1
        row = Row(f'{prefix}/{kind}{serial[key]}',track,kind,dict(attrs))
        idx.add(row)
        return row

    def song_node(tag, a, stack):
        if 'clipID' in a:
            references[a['clipID']]+=1
        parent = stack[-2][1] if len(stack) >= 2 else {}
        if len(stack)==1:
            if tag != 'Song':
                raise ValueError('Invalid Studio One song root')
        if tag=='List' and a.get('x:id')=='Tracks':
            roots.add('tracks')
        if tag.endswith('Track') and (parent.get('x:id')=='Tracks' or track_stack):
            prefix = track_stack[-1][0].id if track_stack else 'song'
            name = a.get('name',tag)
            row = add(prefix,'track',dict(a,native_type=tag),name)
            track_stack.append((row,len(stack)))
            return row
        track = track_stack[-1][0] if track_stack else None
        if track and tag=='UID' and a.get('x:id')=='channelID' and len(stack)==track_stack[-1][1]+1:
            track.values['channelID']=a.get('uid')
        elif track and tag.endswith('Event'):
            kind = {'MarkerEvent':'marker','NoteEvent':'note','MusicNoteEvent':'note',
                    'ChordEvent':'chord','ArrangerEvent':'section'}.get(tag,'event')
            return add(track.id,kind,dict(a,native_type=tag),track.track)
        elif track and tag.endswith('Part'):
            return add(track.id,'clip',dict(a,native_type=tag),track.track)
        elif tag=='TempoMapSegment':
            values=dict(a)
            seconds_per_beat=float(a.get('tempo',0))
            if seconds_per_beat>0 and math.isfinite(seconds_per_beat):
                values['bpm']=round(60/seconds_per_beat,8)
            return add('song','tempo',values)
        elif tag=='TimeSignatureMapSegment':
            add('song','time_signature',a)
        elif a.get('x:id')=='timeContext':
            add('song','time_context',a)

    def song_end(tag):
        if track_stack and tag==track_stack[-1][0].values['native_type']:
            track_stack.pop()

    def mixer_node(tag,a,stack):
        if tag.endswith('Channel') and any(e[0]=='ChannelGroup' for e in stack):
            add('mixer','mixer_channel',dict(a,native_type=tag),a.get('label',a.get('name','')))
        elif a.get('x:id')=='classInfo' and a.get('name'):
            add('mixer','device', {k:v for k,v in a.items() if k in ('name','classID','category','subCategory','vendor')})

    def pool_node(tag,a,stack):
        if tag=='MusicClip' and 'mediaID' in a:
            count=a.get('useCount','1')
            pool.setdefault(a['mediaID'],[]).append(1 if count=='1' else 0)
        if tag=='Url' and any(s.get('x:id')=='rootFolder' for _,s in stack):
            owner = next(((t,attrs) for t,attrs in reversed(stack[:-1]) if 'mediaID' in attrs),None)
            if owner:
                typ,attrs = owner
                add('pool','media',dict(a,native_type=typ,mediaID=attrs['mediaID']))
                url=a.get('url','')
                if typ=='MusicClip' and url.startswith('media:///') and url.lower().endswith('.musicx'):
                    from urllib.parse import unquote
                    if attrs['mediaID'] in performances:
                        pool[attrs['mediaID']].append(0)
                    performances[attrs['mediaID']]=unquote(url[9:])


    with zipfile.ZipFile(stream) as archive:
        entries = archive.infolist()
        names = {e.filename for e in entries}
        if len(names)!=len(entries) or len(entries)>100000 or not {'Song/song.xml','metainfo.xml'} <= names:
            raise ValueError('This is not a recognizable Studio One song archive')
        def meta(tag,a,_):
            if tag=='Attribute' and 'id' in a:
                metadata[a['id']]=a.get('value','')
        xml_rows(archive,'metainfo.xml',meta,lambda _:None)
        mimetype = metadata.get('Document:MimeType','')
        if mimetype and mimetype not in ('application/x-presonus-song','application/x.presonus-song'):
            raise ValueError('Unrecognized song document type: '+mimetype)
        add('song','project',{'title':metadata.get('Document:Title',''),'generator':metadata.get('Document:Generator',''),
            'format_version':metadata.get('Document:FormatVersion','')})
        xml_rows(archive,'Song/song.xml',song_node,song_end,layout)
        if 'tracks' not in roots:
            raise ValueError('Studio One song has no recognized Tracks collection')
        for name,handler in [('Devices/audiomixer.xml',mixer_node),('Devices/audiosynthfolder.xml',mixer_node),
                             ('Song/mediapool.xml',pool_node), ('Devices/musictrackdevice.xml',lambda *_:None)]:
            if name in names:
                xml_rows(archive,name,handler,lambda _:None,layout)
        from studio_performance import decode
        from studio_write import eligible,bind
        cache = {}
        used_bytes = 0
        for clip in [r for r in idx.rows.values() if r.kind=='clip']:
            member=performances.get(clip.values.get('clipID'))
            if not member:
                if clip.values.get('native_type')=='MusicPart':
                    idx.gaps.append({'id':clip.id,'reason':'No linked musicx performance'})
                continue
            if member not in cache:
                try:
                    info=archive.getinfo(member)
                    if info.file_size>16*1024**2 or used_bytes+info.file_size>64*1024**2:
                        raise ValueError('Performance exceeds size budget')
                    used_bytes+=info.file_size
                    content=decode(archive.read(info))
                    events=content.get('events',[])
                    if not isinstance(events,list):
                        raise ValueError('Unexpected musicx event collection')
                    edit_info[member]=eligible(content)
                    cache[member]=(content.get('timeFormat'),[n for n in events if isinstance(n,dict) and 'pitch' in n and 'length' in n])
                except (ValueError,KeyError) as exc:
                    idx.gaps.append({'member':member,'reason':str(exc)})
                    cache[member]=(None,[])
            time_format,notes=cache[member]
            for note in notes:
                if len(idx.rows)>=500000:
                    raise ValueError('Song exceeds 500000 inspection rows')
                add(clip.id,'note',dict(pitch=note['pitch'],content_start=note.get('start',0),
                    length=note['length'],velocity=note.get('velocity'),timeFormat=time_format),clip.track)
        bind(idx,performances,references,pool,edit_info)
        layout.bind(idx,references)
        for e in entries:
            if e.filename.startswith('Presets/') and not e.is_dir():
                add('presets','preset',{'path':e.filename,'bytes':e.file_size})
    idx.gaps.append({'reason':'Event attributes and time formats retain native units. Native musicx notes have clip-local positions. Plug-in state internals, alternate performance encodings and automation curves are not decoded.'})
    return idx


def inspect(path, format_hint=None):
    suffix=format_hint or path.suffix.lower()
    if suffix not in FORMATS:
        raise ValueError('Choose .song or .bwproject')
    with path.open('rb') as stream:
        before=hashlib.file_digest(stream,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else None
        if before is None:
            from portable_projects import digest
            before=digest(stream)
        stream.seek(0)
        if suffix=='.song':
            idx=studio(stream)
        else:
            from native_bitwig_read import read
            idx=read(stream)
        from os import fstat, path as ospath
        # A DAW may atomically replace or modify its file during a query.
        current=path.stat()
        opened=fstat(stream.fileno())
        if not ospath.samestat(opened,current):
            raise ValueError('The project was replaced while reading. Please retry.')
        stream.seek(0)
        from portable_projects import digest
        if digest(stream)!=before:
            raise ValueError('The project changed while reading. Please retry.')
    return idx,before


def execute(path,q,version):
    from project_api import page,records
    op=q['op']
    fields={'summary':set(),'query':{'offset','limit','id','kind','track','parameter'},'gaps':{'offset','limit'}}
    song=path.suffix.lower()=='.song'
    if song and op in ('apply','song.replace_notes'):
        from studio_write import edit
        return edit(path,q,version)
    if op not in fields or q.keys()-({'source','op'}|fields[op]):
        raise ValueError('Invalid fields or operation for this project. Inspect with summary, query or gaps.')
    idx,fingerprint=inspect(path)
    result=dict(version=version,format=FORMATS[path.suffix.lower()],source_sha256=fingerprint,access='read_only')
    if song:
        controls=idx.song_layout.summary(idx)
        result.update(access='copy_only' if idx.song_parts or any(controls.values()) else 'read_only', **controls,
                      editable_parts=len(idx.song_parts),blocked_parts=len(idx.song_blocked))
    if op=='summary':
        if song:
            result.update(editable_clip_ids=list(idx.song_parts)[:100],
                          blocked_examples=list(idx.song_blocked.items())[:10],
                          edit_scope='Query writable fields on track, tempo, audio or note. apply or song.replace_notes to a new .song.')
        result['counts']=dict(Counter(row.kind for row in idx.rows.values()))
        result['limitations']=idx.gaps
    elif song and op=='query' and q.get('kind')=='audio':
        audio=(item for item in records(idx,dict(q,kind='event')) if item['id'] in idx.song_layout.audio)
        result.update(page(audio,q))
    else:
        result.update(page(idx.gaps if op=='gaps' else records(idx,q),q))
    return result
