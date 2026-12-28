"""Identity-preserving reader/writer for measured Steinberg arrangement archives.

Only object slots reached through a native field are registered. In particular a
plug-in state, integer, image, or sample buffer cannot become an archive pointer
because its bytes happen to look like an address.
"""
import bisect
from collections import defaultdict

from native_document import Abstract, Node, PARENTS, VERSIONS
from native_events import need
from native_graph_fields import read_children


_SIZE_TO_END = object()


class ArchiveGraph:
    """Positions are relative to ARCH. Edits bind to the original owning object."""
    def __init__(self, arrangement):
        self.width = arrangement.width
        self.data = bytes(arrangement.view)
        self.archive = arrangement.archive
        self.by_body = {}
        self.by_size = {}
        self.versions = {}
        self.bases = {}
        self._declared = {}
        self._entries = defaultdict(list)
        self._ends = {}
        self._edits = defaultdict(list)
        self._owner = None
        self.legacy_midi_sizes = {}
        self._depth = 0
        self._active = set()
        self.history_owner = None
        self.processing = {}
        self.registry_marker = None
        self.automation_ranges = {}
        stop = self.object(0, len(self.data), expected=('PArrangement',))
        need(stop == len(self.data), 'Unknown data after PArrangement')
        self._starts = sorted(self.by_body)
        self._original_versions = self.versions.copy()
        # Reject class orders, stream layouts and aliasing we cannot reproduce.
        expected=self.data
        if self.legacy_midi_sizes:
            expected=bytearray(expected)
            for loc,value in self.legacy_midi_sizes.items():
                expected[loc:loc+4]=value.to_bytes(4,'big')
        need(self.render() == expected, 'This native archive did not round-trip byte-for-byte')

    def uint(self, pos, n, end):
        return self.archive.uint(pos, n, end)

    def text_end(self, pos, end):
        length = self.uint(pos, 4, end)
        need(length <= end-pos-4, 'Native string exceeds its object')
        return pos+4+length

    def object(self, pos, limit, *, expected=None, nullable=False, allow_active=False):
        """Consume one object slot, including any preceding abstract declarations."""
        w = self.width
        first = pos
        tag = self.uint(pos, w, limit)
        if nullable and tag == 0:
            return pos+w
        prefixes = []
        while tag in (self.archive.declare, self.archive.declare-1):
            kind, stop = self.archive.typename(pos+w, limit)
            version = self.uint(stop-2, 2, stop)
            need(kind not in self.versions, 'Repeated native class declaration: '+kind)
            self.versions[kind] = version
            self._declared[pos] = kind
            pos = stop
            if tag == self.archive.declare:
                break
            prefixes.append(kind)
            need(len(prefixes)<64, 'Excessive native class hierarchy')
            tag = self.uint(pos,w,limit)
        else:
            if tag & self.archive.ref_bit:
                address = tag-self.archive.ref_bit
                need(address in self._declared, f'Undeclared native class at {first}: {address}')
                kind = self._declared[address]
                pos += w
            else:
                node = self.by_size.get(tag)
                need(node is not None, f'Unknown native object reference at {first}: {tag}')
                if node in self._active:
                    # A clock variation's time domain can refer back to its enclosing clock.
                    need(allow_active and expected == (node.kind,)
                         and node.kind in ('MTempoTrackEvent', 'MSignatureTrackEvent')
                         and self._owner.kind in ('MTempoTrackNode', 'MSignatureTrackNode'),
                         f'Unexpected recursive native object reference at {first}: {tag}')
                need(expected is None or node.kind in expected, f'Unexpected reference to {node.kind} at {first}')
                self._entries[self._owner].append((first,pos+w,node))
                return pos+w
        need(expected is None or kind in expected, f'Unexpected {kind} at {first}')
        size = pos
        body = size+w
        stop = body+self.uint(size,w,limit)
        need(stop<=limit, f'{kind} exceeds enclosing object at {first}')
        need(self._depth<192, 'Native archive object nesting is excessive')
        node = Node(kind)
        self.by_body[body] = self.by_size[size] = node
        self._ends[body] = stop
        self._entries[self._owner].append((first,stop,node))
        if prefixes:
            self.bases[kind] = prefixes
        parent = self._owner
        self._owner = node
        self._active.add(node)
        self._depth += 1
        try:
            read_children(self,kind,body,stop)
        except (ValueError,IndexError,KeyError) as ex:
            if self._depth > 1 and str(ex).startswith('Native archive '):
                raise
            raise ValueError(f'Native archive {kind} at {body}: {ex}') from ex
        finally:
            self._depth -= 1
            self._active.remove(node)
            self._owner = parent
        return stop

    def children_of(self, body, kind):
        """Return direct, locally stored children. Never follow a shared label."""
        children=[]
        for lo,hi,node in self._entries[self.by_body[body]]:
            if getattr(node,'kind',None)==kind:
                cls,start,end,after=self.archive.obj(lo,hi)
                need(cls==kind and lo<start<=end==after==hi and self.by_body.get(start) is node,
                     'Shared device needs an independent track')
                children.append((start,end))
        return children

    def size_to_end(self, address, end):
        need(self.legacy_midi_sizes.get(address,self.uint(address,4,end))==end-address-4,'Native embedded payload size mismatch')
        self._entries[self._owner].append((address,address+4,_SIZE_TO_END))

    def replace_range(self, start, end, parts):
        """Replace consecutive fields in their original owner, even after a move."""
        need(0<=start<=end<=len(self.data), 'Native edit outside arrangement')
        # The last body starting before start might be a finished nested object.
        # Explicit bounds distinguish a whole child record from its payload.
        idx = bisect.bisect_right(self._starts,start)-1
        while idx>=0:
            body = self._starts[idx]
            limit = self._ends[body]
            if start < limit and end <= limit or start == end == body == limit:
                break
            idx -= 1
        need(idx>=0, 'Native edit has no owning object')
        node = self.by_body[body]
        for lo,hi,_ in self._entries[node]:
            if (lo < start < hi) or (lo < end < hi):
                raise ValueError(f'Native edit crosses a {node.kind} child boundary')
        edits = self._edits[node]
        need(all(end<=lo or start>=hi for lo,hi,_ in edits),'Overlapping native field edits')
        edits.append((start,end,list(parts)))

    def _segments(self, owner, start, end):
        edits = sorted(self._edits.get(owner,()),key=lambda entry:entry[0])
        entries = self._entries.get(owner,())
        p = start
        i = 0
        for lo,hi,parts in edits:
            while i < len(entries) and entries[i][1] <= lo:
                a,z,node = entries[i]
                yield self.data[p:a]
                yield node
                p=z
                i+=1
            yield self.data[p:lo]
            yield from parts
            p=hi
            while i<len(entries) and entries[i][0]<hi:
                need(entries[i][1]<=hi,'Native edit partially covers a child')
                i+=1
        for a,z,node in entries[i:]:
            yield self.data[p:a]
            yield node
            p=z
        yield self.data[p:end]

    def render(self, *, keep_offsets=False):
        writer = _Writer(self)
        for body,node in self.by_body.items():
            node.parts=list(self._segments(node,body,self._ends[body]))
        for part in self._segments(None,0,len(self.data)):
            writer.emit(part)
        if self.processing or keep_offsets:
            self.written_sizes = writer.objects
        return bytes(writer.data)


class _Writer:
    def __init__(self, graph):
        self.width=graph.width
        self.versions=VERSIONS | graph.versions | graph._original_versions
        self.bases=graph.bases
        self.classes={}
        self.objects={}
        self.data=bytearray()
        self.ref=1<<(8*self.width-1)

    def uint(self, value):
        self.data.extend(value.to_bytes(self.width,'big'))

    def describe(self,kind,abstract):
        if kind in self.classes:
            if not abstract:
                self.uint(self.ref+self.classes[kind])
            return
        need(kind in self.versions,'Missing native class version: '+kind)
        self.classes[kind]=len(self.data)
        self.uint(self.ref*2-(2 if abstract else 1))
        name=kind.encode('ascii')+b'\0'
        self.data.extend(len(name).to_bytes(4,'big')+name+self.versions[kind].to_bytes(2,'big'))

    def emit(self,part):
        if isinstance(part,bytes):
            self.data.extend(part)
        elif isinstance(part,Abstract):
            self.describe(part.kind,True)
        elif part in self.objects:
            self.uint(self.objects[part])
        else:
            need(isinstance(part,Node),'Unexpected value in native object graph')
            for base in self.bases.get(part.kind,PARENTS.get(part.kind,())):
                self.describe(base,True)
            self.describe(part.kind,False)
            size=len(self.data)
            self.objects[part]=size
            self.uint(0)
            nested_sizes=[]
            for child in part.parts:
                if child is _SIZE_TO_END:
                    nested_sizes.append(len(self.data))
                    self.data.extend(bytes(4))
                else:
                    self.emit(child)
            for position in nested_sizes:
                self.data[position:position+4]=(len(self.data)-position-4).to_bytes(4,'big')
            length=len(self.data)-size-self.width
            self.data[size:size+self.width]=length.to_bytes(self.width,'big')

