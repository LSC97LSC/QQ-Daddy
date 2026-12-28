"""Bounded Cubase clip history. The process stream has its own 32-bit, LE address space."""
from pathlib import PurePosixPath, PureWindowsPath

from native_events import need


# Standalone process streams can contain filenames, arbitrary VST state and
# integers resembling ARCH addresses. Resolve only typed fields, never scan.
_CLASSES = {
    'PAudioProcess': 2, 'PAudioWork': 2, 'CmObject': 0,
    'PAFxProcess': 4, 'PReverse': 0, 'AudioStream': 0,
    'AudioCluster': 0, 'FPath': 0, 'FNPath': 0, 'AudioFile': 1, 'AClusterSegment': 0
}


class _Process:
    def __init__(self, data, start, end):
        self.data = data
        self.pos = start
        self.end = end
        self.base = 0
        self.classes = {}
        self.objects = {}
        self.paths = []

    def take(self, n):
        p = self.pos
        need(0 <= n <= self.end - p, 'Truncated audio process data')
        self.pos += n
        return p

    def uint(self, n=4):
        p = self.take(n)
        return int.from_bytes(self.data[p:p+n], 'little')

    def text(self):
        n = self.uint()
        need(n <= 4*1024*1024, 'Audio process text is too long')
        p = self.take(n)
        raw = self.data[p:p+n]
        if raw.endswith(b'\0\xef\xbb\xbf'):
            raw = raw[:-4]
        elif raw.endswith(b'\0'):
            raw = raw[:-1]
        need(b'\0' not in raw, 'Invalid audio process text')
        return raw.decode('utf-8')

    def object(self, *types):
        while True:
            offset = self.pos - self.base
            tag = self.uint()
            if tag in (0xfffffffe, 0xffffffff):
                kind = self.text()
                version = self.uint(2)
                need(_CLASSES.get(kind) == version and kind not in self.classes.values(),
                     'Unknown audio process class or version')
                self.classes[offset] = kind
                if tag == 0xfffffffe:
                    need(kind in ('PAudioProcess', 'PAudioWork', 'CmObject', 'AudioStream', 'FPath'),
                         'Unknown process base class')
                    continue
            elif tag & 0x80000000:
                kind = self.classes.get(tag & 0x7fffffff)
            else:
                need(self.objects.get(tag) in types, 'Bad local audio process object reference')
                return
            break
        need(kind in types, 'Unexpected audio process object')
        size_at = self.pos - self.base
        n = self.uint()
        parent = self.end
        need(n <= parent - self.pos, 'Audio process object exceeds parent')
        self.end = self.pos + n
        if kind in ('PAFxProcess', 'PReverse'):
            self.text()
            self.take(70)
            self.object('AudioCluster')
            self.object('AudioCluster')
            self.take(2)
            if kind == 'PAFxProcess':
                self.take(self.uint())  # private, length-delimited effect state
        elif kind == 'AudioCluster':
            self.object('FNPath')
            for entry in ('AudioFile', 'AClusterSegment'):
                self.take(2)
                count = self.uint()
                need(count <= min(1000000, (self.end-self.pos)//4), 'Invalid process cluster list')
                for _ in range(count):
                    self.object(entry)
        elif kind == 'FNPath':
            name = self.text()
            self.take(4)
            for _ in range(3):
                self.text()
            self.take(6)
            directory = self.text()
            need(name and PureWindowsPath(name).name == name, 'Invalid process media name')
            self.paths.append((name, directory))
        elif kind == 'AudioFile':
            self.take(18)
            self.object('FNPath')
            self.take(4)
        elif kind == 'AClusterSegment':
            self.object('AudioFile')
            self.take(24)
        need(self.pos == self.end, 'Unexpected audio process object trailer')
        self.end = parent
        self.objects[size_at] = kind

    def parse(self):
        self.text()
        self.base = self.pos
        self.object('PAFxProcess', 'PReverse')
        need(self.pos == self.end and self.paths, 'Unknown audio process stream')
        return tuple(self.paths)


def read_clip_tail(g, pos, end):
    # A six-byte tail with no records is the pre-existing, supported layout.
    # A nonzero count cannot silently turn into an empty tail on truncation.
    need(pos+6 <= end, 'Unknown audio clip trailer')
    revision = g.uint(pos, 2, end)
    count = g.uint(pos+2, 4, end)
    if pos+6 == end:
        need(count == 0, 'Missing audio edit history')
        return
    clip = g._owner
    need(clip.kind == 'PAudioClip' and g.versions[clip.kind] == 4 and revision == 1
         and 0 < count <= min(1000000, (end-pos-6)//g.width),
         'Unknown audio clip trailer')
    need(g.history_owner is None, 'Nested clip history')
    g.history_owner = clip
    g.processing[clip] = []
    try:
        pos += 6
        for _ in range(count):
            need(pos+g.width <= end, 'Missing audio edit record')
            pos = g.object(pos, end, expected=('PAudioEditData',))
        need(pos == end and len(g.processing[clip]) == count, 'Incomplete or shared audio edit history')
    finally:
        g.history_owner = None


def read_edit(g, kind, p, end):
    clip = g.history_owner
    need(clip is not None, 'Audio edit outside its clip')
    if kind == 'PAudioEditData':
        need(g.versions[kind] == 1, 'Unknown audio edit record version')
        p = g.object(p, end, expected=('PAudioProcessCommand',))
        need(p+1 == end and g.uint(p, 1, end) == 4, 'Unknown audio edit record trailer')
        return
    need(g.versions[kind] == 2 and g.versions.get('PAudioCommand') == 3
         and g.versions.get('MCommand') == 0, 'Unknown audio command version')
    # The first slot is a back-reference to THIS still-active clip. Register
    # that one cycle for relocation without relaxing generic recursion checks.
    w = g.width
    need(g.by_size.get(g.uint(p, w, end)) is clip and clip in g._active,
         'Audio process points to another clip')
    g._entries[g._owner].append((p, p+w, clip))
    p += w + 54
    need(g.uint(p, 4, end) == end-p-4, 'Invalid audio process stream length')
    paths = _Process(g.data, p+4, end).parse()
    g.processing[clip].append(paths)


def require_portable(a, graph):
    """Never fix up one path table while leaving the process stream behind."""
    def absolute(directory):
        return PureWindowsPath(directory).is_absolute() or PurePosixPath(directory).is_absolute()

    msg = 'Relative media in a processed project. Save a new file next to the source.'
    for records in graph.processing.values():
        for record in records:
            need(all(absolute(folder) for _, folder in record), msg)
    for owner, entries in graph._entries.items():
        if getattr(owner, 'kind', None) not in ('AudioFile', 'VideoFile', 'PVideoClip', 'PAudioClip',
                                                'PSamplerTrackAudioClip', 'AudioCluster'):
            continue
        for lo, hi, node in entries:
            if getattr(node, 'kind', None) == 'FNPath':
                _, begin, end, _ = a.archive.obj(lo, hi)
                _, folder = a.fnpath(begin, end)
                need(absolute(folder), msg)


_LINKS = frozenset(('FNPath', 'PPool', 'PAudioClip', 'PSamplerTrackAudioClip', 'PVideoClip',
                    'AudioCluster', 'AClusterSegment', 'AudioFile', 'VideoFile',
                    'PAudioEditData', 'PAudioProcessCommand', 'MRegionMarker',
                    'VolumeCurveDataNode', 'VolumeCurveEvent', 'MParamEventCurveRationalBezier'))


def verify_saved(before, after):
    """Check typed slots by relocated object identity. Existing paths stay byte-exact."""
    if not before.processing:
        need(not after.processing, 'Unexpected new process history')
        return {}
    need(len(before.processing) == len(after.processing), 'Clip history count changed')
    offsets = before.written_sizes
    need(before.width == after.width and offsets, 'Missing original media map')

    def links(g, owner):
        return [node for _, _, node in g._entries.get(owner, ())
                if getattr(node, 'kind', None) in _LINKS]

    def mapped(node):
        address = offsets.get(node)
        target = after.by_size.get(address)
        need(target is not None and target.kind == node.kind,
             'Original media object missing or replaced: ' + node.kind)
        return target

    paths = 0
    for body, node in before.by_body.items():
        old = links(before, node)
        if old or node.kind in _LINKS:
            other = mapped(node)
            if old:
                need(links(after, other) == [mapped(x) for x in old],
                     'Saved media link changed on ' + node.kind)
            if node.kind in ('FNPath', 'PAudioProcessCommand', 'MRegionMarker',
                             'MParamEventCurveRationalBezier'):
                # Only the first pointer of PAudioProcessCommand may move.
                skip = before.width if node.kind == 'PAudioProcessCommand' else 0
                new = offsets[node] + after.width
                need(before.data[body+skip:before._ends[body]] == after.data[new+skip:after._ends[new]],
                     'Saved media or process data changed: ' + node.kind)
                paths += int(node.kind == 'FNPath')
    for clip, records in before.processing.items():
        need(after.processing.get(mapped(clip)) == records, 'Nested media or edit order changed')
    return dict(media_check=dict(policy='preserve_saved_references', path_objects=paths,
                processed_clips=len(before.processing), commands=sum(map(len, before.processing.values())),
                embedded_paths=sum(len(paths) for items in before.processing.values() for paths in items),
                references_verified=True, media_files_verified=False, host_verified=False))
