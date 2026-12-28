"""Arrange saved Steinberg tracks by object identity without flattening the existing document."""
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
import hashlib
import os
import re
import tempfile

from native_create import _audio, _devices, keys, path_value, text
from native_document import Node, VERSIONS, file_path, pack, string
from native_events import Arrangement, need
from native_folder_shape import audio_mute_edits, audio_mute_state, folder_track, is_system_folder
from native_inventory import FOLDERS
from native_pool import objects
from native_score import Score
from native_xml import event, track, val
from platform_support import media_directory, stored_directory


KINDS = {'MAudioTrackEvent': 'audio', 'MInstrumentTrackEvent': 'instrument', 'MMidiTrackEvent': 'midi',
         'MMarkerTrackEvent': 'marker', 'MVideoTrackEvent': 'video', 'MChordTrackEvent': 'chord',
         'MPlayRangeTrackEvent': 'arranger'}
NATIVE = ('.cpr', '.npr')


@dataclass
class Track:
    id: str
    kind: str
    name: str
    row: tuple
    protected: bool
    muted: object = None
    children: list = field(default_factory=list)

    def describe(self, with_id=True):
        info = dict(type=self.kind, name=self.name)
        if with_id:
            info['id'] = self.id
        if self.kind == 'folder':
            info['children'] = [t.describe(with_id) for t in self.children if not t.protected]
        if self.kind == 'audio':
            info['muted'] = self.muted
        return info


class TrackTree:
    def __init__(self, a):
        self.roots = []
        self.by_id = {}
        self.by_body = {}
        parents = []
        for i, row in enumerate(a.track_rows()):
            cls, name, start, end, _, _, path = row
            parents = parents[:len(path)]
            need(len(parents) == len(path), 'Invalid track ancestry')
            is_folder = cls in FOLDERS
            protected = bool(parents and parents[-1].protected) or cls in (
                'MTempoTrackEvent', 'MSignatureTrackEvent', 'MDeviceTrackEvent')
            if is_folder and not protected:
                protected = is_system_folder(a, row)
            if not name:
                try:
                    if cls == 'MChordTrackEvent':
                        _, b, z, _ = a.archive.obj(start + 26, end)
                        name, _ = a.text(b, z)
                    else:
                        _, name, _, _ = a.archive.node(start, end)
                except (ValueError, UnicodeError):
                    pass
            kind = 'folder' if is_folder else KINDS.get(cls, cls)
            muted = None
            if kind == 'audio':
                try:
                    muted = audio_mute_state(a, row)
                except (ValueError, UnicodeError):
                    pass
            current = Track(f't{i}', kind, name, row, protected, muted)
            need(start not in self.by_body, 'The same native track occurs in multiple folder slots')
            self.by_body[start] = current
            (parents[-1].children if parents else self.roots).append(current)
            self.by_id[current.id] = current
            if is_folder:
                parents.append(current)

    def visible(self, with_id=True):
        return [t.describe(with_id) for t in self.roots if not t.protected]


def read_tree(q):
    keys(q, 'op source')
    with Arrangement(path_value(q.get('source'), NATIVE)) as a:
        return dict(source_sha256=hashlib.sha256(a.mapping).hexdigest(), tracks=TrackTree(a).visible())


def listing_range(a, start, end):
    kind, _, attrs, limit = a.archive.node(start, end)
    need(kind == 'MTrackList' and a.archive.uint(attrs, 4, limit) == 1, 'Unknown track-list header')
    return attrs + 14, limit


def keep_system_slots(original, requested, graph):
    nodes = list(requested)
    for i, item in enumerate(original):
        if item.protected:
            nodes.insert(min(i, len(nodes)), graph.by_body[item.row[2]])
    return nodes


def field_ids(blob, field):
    # A conservative superset of allocated identifiers is safe when allocating fresh ones.
    key = string(field, False) + pack('H', 1)
    return {int.from_bytes(blob[m.end():m.end()+8], 'big', signed=True)
            for m in re.finditer(re.escape(key), blob) if m.end()+8 <= len(blob)}


def next_id(used, start):
    while start in used:
        start += 1
    need(start < 0x7fffffff, 'No free native mixer identifier')
    used.add(start)
    return start


def _field(owner, name):
    field = owner.find("*[@name='" + name + "']") if owner is not None else None
    return field.get('value') if field is not None else None


def _level(attrs):
    volume = attrs.find("member[@name='Volume']")
    value, anchor = _field(volume, 'Value'), _field(volume, 'AnchorValue')
    if value is None or anchor is None:
        return None
    return float(value), float(anchor)


def _project_unity(a, tree, channels):
    """Use a saved unity pair, never a dB offset or an uncalibrated fader law."""
    levels = [_level(channel) for channel in channels]
    values = {v[0] for v in levels if v is not None and v[1] == 0}
    source = 'mixer'
    if not values:
        # The input/output faders can both be trimmed. Only use direct audio
        # device records as witnesses, never sends, automation or effect slots.
        from native_mixer import _trackinfo
        source = 'audio_tracks'
        for item in tree.by_body.values():
            if item.kind != 'audio':
                continue
            attrs = _trackinfo(a.archive, *item.row[2:4])[1]
            level = _level(attrs)
            if level is not None and level[1] == 0:
                values.add(level[0])
    need(len(values) == 1 and next(iter(values)) in (24517, 25856),
         'Cannot verify a unique supported 0 dB fader value for this project')
    return int(values.pop()), source


def mixer_routes(a, tree):
    root, *_ = _devices(a.mapping)
    mixer = root.find("member[@name='VST Mixer']")
    need(mixer is not None, 'Cannot find the saved mixer')
    inputs = mixer.findall("list[@name='Input Channels']/item")
    outputs = mixer.findall("list[@name='Output Channels']/item")
    buses = [channel.find("member[@name='OwnInputBus']") for channel in outputs]
    named = [bus for bus in buses if _field(bus, 'Name') == 'Stereo Out']
    need(len(buses) == 1 or len(named) == 1, 'New audio tracks require an unambiguous main output bus')
    output = _field(buses[0] if len(buses) == 1 else named[0], 'Bus UID')
    need(output is not None and int(output) > 0, 'Missing main output bus ID')
    # The track consumes the input channel's OutputBus, never its hardware
    # OwnInputBus or a mono child. Keep ambiguous inputs disconnected.
    source = -1
    if len(inputs) == 1:
        bus = inputs[0].find("member[@name='OutputBus']")
        if bus is not None and _field(bus, 'Bus Type') == '12':
            layout = [e.get('value') for e in bus.findall(
                "member[@name='Output Arrangement']/list[@name='Type']/item")]
            if layout == ['1', '2']:
                uid = _field(bus, 'Bus UID')
                own = _field(inputs[0].find("member[@name='OwnInputBus']"), 'Bus UID')
                need(uid is not None and int(uid) > 0 and int(uid) != int(output)
                     and (own is None or int(uid) != int(own)), 'Invalid stereo input bus ID')
                source = int(uid)
    unity, evidence = _project_unity(a, tree, inputs + outputs)
    return dict(output=int(output), input=source, unity=unity, evidence=evidence)


def verify_new_audio(a, tree, graph, plan):
    if not plan.mixer:
        return {}
    from native_mixer import _trackinfo
    expected = plan.mixer
    devices = []
    for node, uid in expected['audio']:
        track = tree.by_body[graph.written_sizes[node]+a.width]
        need(track.kind == 'audio', 'New mixer channel is not on its intended audio track')
        attrs = _trackinfo(a.archive, *track.row[2:4])[1]
        need(_level(attrs) == (expected['unity'], 0), 'Saved audio fader differs from project unity')
        for key, field, value in [('InputBusValue', 'Value', expected['input']),
                                  ('OutputBusValue', 'Value', expected['output']),
                                  ('OwnInputBus', 'Bus UID', uid)]:
            actual = _field(attrs.find("member[@name='" + key + "']"), field)
            need(actual is not None and int(actual) == value, 'Saved audio routing mismatch: ' + key)
        devices.append(track.id)
    return dict(mixer_check=dict(tracks=devices, unity_value=expected['unity'],
                                 unity_source=expected['evidence'], fader_db=0,
                                 input_bus=expected['input'], output_bus=expected['output'],
                                 saved_fields_verified=True, host_verified=False))


def add_audio_channel(a, item, duration, score, mixer, tree):
    keys(item, 'type name events muted')
    name = text(item.get('name'))
    muted = item.get('muted', False)
    need(type(muted) is bool, 'muted must be a boolean')
    items = item.get('events', [])
    need(isinstance(items, list) and len(items) <= 10000, 'Invalid audio event list')
    events = sorted((_audio(e) for e in items), key=lambda e: e['start'])
    need(all(e['start']+e['duration'] <= duration + 1e-7 for e in events),
         'The added audio would exceed the saved project length')
    if not mixer:
        mixer.update(mixer_routes(a, tree))
        mixer['runtime'] = field_ids(a.mapping, 'RuntimeID')
        mixer['buses'] = field_ids(a.mapping, 'Bus UID')
        mixer['audio'] = []
    channel = track(name, 0, [event(e['path'],e['name'],e['start'],e['duration'],e['offset'],e['enabled'],
                                    e['fade_in'],e['fade_out']) for e in events], muted=muted, fader=mixer['unity'])
    attrs = channel.find("obj[@name='Track Device']/member[@name='DeviceAttributes']")
    for n in attrs.iter('int'):
        if n.get('name') == 'RuntimeID':
            n.set('value', str(next_id(mixer['runtime'], int(n.get('value')))))
    bus = attrs.find("member[@name='OwnInputBus']/int[@name='Bus UID']")
    bus.set('value', str(next_id(mixer['buses'], int(bus.get('value')))))
    attrs.find("member[@name='OutputBusValue']/int[@name='Value']").set('value', str(mixer['output']))
    attrs.find("member[@name='InputBusValue']/int[@name='Value']").set('value', str(mixer['input']))
    val(channel, 'Length', duration)
    node = score.track(channel)
    mixer['audio'].append((node, int(bus.get('value'))))
    return node, dict(type='audio', name=name, muted=muted)


class Layout:
    def __init__(self, a, graph, tree, duration):
        self.a, self.graph, self.tree, self.duration = a, graph, tree, duration
        self.used = set()
        self.renamed = {}
        self.added = []
        self.mixer = {}
        self.score = Score.for_tracks(duration, None, a.width)

    def existing(self, item, depth):
        keys(item, 'id name children muted expect_name')
        tid = item['id']
        need(isinstance(tid, str) and tid in self.tree.by_id, 'Unknown existing track ID')
        old = self.tree.by_id[tid]
        need(not old.protected and tid not in self.used, 'Repeated, cyclic or protected track ID: ' + tid)
        self.used.add(tid)
        a, graph = self.a, self.graph
        cls, _, start, end, _, _, _ = old.row
        obj = graph.by_body[start]
        expected = dict(type=old.kind, name=old.name)
        if 'expect_name' in item:
            need('name' in item and item['expect_name']==old.name, f'{tid} name changed. Read track_tree again.')
        if 'name' in item:
            from native_names import rename
            expected['name']=text(item['name'])
            if old.name!=expected['name']:
                self.renamed[id(expected)]=rename(a,graph,old,expected['name'])
        if 'muted' in item:
            need(old.kind == 'audio', 'Track mute can be changed on an audio track')
            for lo, hi, raw in audio_mute_edits(a, old.row, item['muted']):
                graph.replace_range(lo, hi, [raw])
        if old.kind == 'audio':
            expected['muted'] = item.get('muted', old.muted)
        if old.kind == 'folder':
            children = item.get('children', [dict(id=t.id) for t in old.children if not t.protected])
            nodes, expected['children'] = self.group(children, depth+1)
            if 'children' in item:
                nodes = keep_system_slots(old.children, nodes, graph)
                lo, hi = listing_range(a, start, end)
                graph.replace_range(lo, hi, [pack('I', len(nodes)), *nodes])
        else:
            need('children' not in item, 'Only a folder has child tracks')
        return obj, expected

    def group(self, items, depth=0):
        need(depth <= 64 and isinstance(items, list) and len(items) <= 10000, 'Invalid folder depth or child list')
        nodes, expected = [], []
        for item in items:
            need(isinstance(item, dict), 'Expected a track object')
            if 'id' in item:
                obj, desc = self.existing(item, depth)
            elif item.get('type') == 'folder':
                keys(item, 'type name children')
                name = text(item.get('name'))
                kids, child_desc = self.group(item.get('children', []), depth+1)
                obj = folder_track(name, kids, self.duration, self.a.width)
                desc = dict(type='folder', name=name, children=child_desc)
                self.added.append(obj)
            elif item.get('type') == 'audio':
                obj, desc = add_audio_channel(self.a, item, self.duration, self.score, self.mixer, self.tree)
                self.added.append(obj)
            else:
                raise ValueError('Use an existing track ID or a new folder/audio track')
            need(len(self.added) <= 1024, 'A single edit supports at most 1024 new tracks')
            nodes.append(obj)
            expected.append(desc)
        return nodes, expected


def _saved_registry(graph, tree):
    """Decode only direct references to known, reachable arrangement objects."""
    lo, end = graph.track_registry
    w = graph.width
    count = graph.uint(lo, 2, end)
    need(end-lo == 2 + count*(2+w), 'Invalid saved track-ID registry length')
    entries, ids, seen, extra = [], set(), set(), set()
    for i in range(lo+2, end, 2+w):
        identifier = graph.uint(i, 2, end)
        address = graph.uint(i+2, w, end)
        node = graph.by_size.get(address)
        need(identifier and identifier not in ids, 'Zero or duplicate saved track-ID registry ID')
        need(node is not None and 0 < address < lo and node not in seen,
             'Unknown or duplicate saved track-ID registry reference')
        ids.add(identifier)
        seen.add(node)
        entries.append((identifier, node))
        if address+w not in tree.by_body:
            extra.add(node)

    # A host save can register parts and automation in addition to tracks.
    # A class name alone is insufficient: require the track's own list or
    # the dedicated MRoot marker field. Never accept pool or plugin objects.
    auxiliary = {}
    if extra:
        for node in extra:
            auxiliary[node.kind] = auxiliary.get(node.kind, 0) + 1
        extra.discard(graph.registry_marker)
        for body in tree.by_body:
            if not extra:
                break
            track = graph.by_body[body]
            slots = graph._entries.get(track, ())
            for index, (_, _, child) in enumerate(slots):
                if child.kind == 'MAutomationNode':
                    first, last = graph.automation_ranges[child]
                    expected = 'MAutomationTrackEvent'
                elif index == 0 and child.kind == 'MListNode':
                    if track.kind == 'MAudioTrackEvent':
                        expected = 'MAudioEvent'
                    elif track.kind in ('MMidiTrackEvent','MInstrumentTrackEvent','MDrumTrackEvent'):
                        expected = 'MMidiPartEvent'
                    else:
                        continue
                    # The time-domain slots preceding the list can only be clocks.
                    first, last = 0, len(graph._entries.get(child, ()))
                else:
                    continue
                for slot in range(first, last):
                    event = graph._entries[child][slot][2]
                    if event.kind == expected:
                        extra.discard(event)
        need(not extra, 'Unsupported or detached saved track-ID registry object: ' +
             ', '.join(sorted({n.kind for n in extra})))
    return entries, auxiliary


def add_registration(graph, tree, added):
    if not added:
        return None
    entries, auxiliary = _saved_registry(graph, tree)
    original = len(entries)
    ids = {identifier for identifier, _ in entries}
    need(original+len(added) <= 65535, 'Track-ID registry is full')
    # Reserve every ID, including those of non-track objects. Never renumber.
    cursor = max(ids, default=0)
    for node in added:
        cursor = cursor % 65535 + 1
        while cursor in ids:
            cursor = cursor % 65535 + 1
        ids.add(cursor)
        entries.append((cursor, node))
    # Serialize object identities, never their former offsets.
    lo, end = graph.track_registry
    parts = [pack('H', len(entries))]
    for identifier, node in entries:
        parts.extend((pack('H', identifier), node))
    graph.replace_range(lo, end, parts)
    return original, entries, auxiliary


def verify_registration(graph, check, tree, plan):
    if plan is None:
        return {}
    original, expected, auxiliary = plan
    saved, found_auxiliary = _saved_registry(check, tree)
    need(len(saved) == len(expected) and auxiliary == found_auxiliary,
         'Saved track-ID registry membership changed')
    for (identifier, node), (actual, target) in zip(expected, saved):
        relocated = graph.written_sizes.get(node)
        need(identifier == actual and relocated is not None and node.kind == target.kind
             and check.by_size.get(relocated) is target,
             'Saved track-ID registry object changed for ID ' + str(identifier))
    return dict(registry_check=dict(existing=original, added=len(saved)-original, total=len(saved),
                                    auxiliary=auxiliary, references_verified=True))


def update_pool(a, graph, media, destination, raw):
    ar, w = a.archive, a.width
    pools = list(objects(a, raw, 'PPool'))
    need(len(pools) == 1, 'Cannot identify the saved media pool')
    _, base, end = pools[0]
    cls, tree, te, p = ar.obj(base, end)
    need(cls == 'GTree' and ar.uint(p, w, end) == 0, 'Unsupported project media pool')
    if graph.processing:
        # Keep both saved project roots and all original file identities.
        # New media entries may still be appended to the existing pool.
        if not media:
            return
    elif ar.uint(p+w, w, end) == 0:
        # Factory templates may never have been saved to a project directory.
        graph.replace_range(p+w, p+2*w, [file_path(destination, 'document')])
    else:
        cls, path, pe, _ = ar.obj(p+w, end)
        need(cls == 'FNPath', 'Cannot identify the saved project path')
        _, name_end = a.text(path, pe)
        loc = name_end+4
        for _ in range(3):
            _, loc = a.text(loc, pe)
        loc += 6
        _, finish = a.text(loc, pe)
        need(finish == pe, 'Unknown saved project path layout')
        graph.replace_range(path, name_end, [string(destination.name)])
        graph.replace_range(loc, pe, [string(media_directory(destination.parent))])
    if not media:
        return
    cls, root, rend, tail = ar.obj(tree, te)
    need(cls == 'GTreeEntry' and tail+4 == te, 'Cannot locate the media pool folders')
    audio = []
    taken = set()
    def visit(start, stop, depth):
        need(depth <= 128, 'Invalid pool nesting')
        tagged = ar.uint(start, w, stop)
        after = ar.obj(start, stop)[3] if tagged else start+w
        count_at = after+2
        count = ar.uint(count_at, 4, stop)
        pos = count_at+4
        need(count <= (stop-pos)//w, 'Invalid media pool entry count')
        children = []
        for _ in range(count):
            kind, child, limit, pos = ar.obj(pos, stop)
            need(kind == 'GTreeEntry', 'Unknown media pool entry')
            children.append(graph.by_body[child])
            visit(child, limit, depth+1)
        _, suffix = a.text(pos, stop)
        need(suffix+4 == stop, 'Unknown media pool entry layout')
        serial = ar.uint(suffix, 4, stop)
        if serial < 0xffffffff:
            taken.add(serial)
        if depth == 1 and not tagged and serial == 1:
            audio.append((count_at, pos, children))
    visit(root, rend, 0)
    need(len(audio) == 1, 'Cannot uniquely identify the audio pool folder')
    at, limit, nodes = audio[0]
    serial = max(max(taken, default=4)+1, ar.uint(tail, 4, te))
    for cat, name, clip in media:
        need(cat == 'audio' and serial < 0xffffffff, 'Unsupported media pool addition')
        nodes.append(Node('GTreeEntry', clip, pack('HI', 0x263, 0)+string(name)+pack('I', serial)))
        serial += 1
    graph.replace_range(at, limit, [pack('I', len(nodes)), *nodes])


def fix_relative_audio_paths(a, graph, destination, raw):
    if graph.processing:
        if destination.parent != a.project.parent:
            from native_processing import require_portable
            require_portable(a, graph)
        return
    ar = a.archive
    paths = {}
    for cls in ('AudioFile', 'PVideoClip'):
        for _, start, end in objects(a, raw, cls):
            if cls == 'AudioFile':
                p = start+18
            else:
                _, p = a.text(start, end)
                _, _, p = a.domain(p, end)
                need(ar.uint(p, 4, end) == 0, 'Unsupported video pool timing')
                p += 4
            kind, b, z, _ = ar.obj(p, end)
            need(kind == 'FNPath', 'Unsupported native media path')
            if b in paths:
                continue
            name, directory = a.fnpath(b, z)
            absolute = PurePosixPath(directory).is_absolute() or PureWindowsPath(directory).is_absolute()
            old = stored_directory(directory) / name
            if not absolute and a.project.parent == destination.parent:
                continue
            try:
                resolved = a.resolve_path(name, directory, video=(cls == 'PVideoClip'))
            except ValueError:
                if absolute:
                    continue
                # Keep the original lookup location even when the medium is offline.
                resolved = (a.project.parent / old).resolve()
            if absolute and old.is_absolute() and old.resolve() == resolved:
                continue
            _, loc = a.text(b, z)
            loc += 4
            for _ in range(3):
                _, loc = a.text(loc, z)
            paths[b] = resolved
            graph.replace_range(loc+6, z, [string(media_directory(resolved.parent))])


def arrange(q):
    from native_archive_graph import ArchiveGraph
    from native_document import Seed
    batch=q['op']=='rename_tracks'
    add_cc=q['op']=='add_cc'
    # These operations stage changes in the original tree and need a sibling copy.
    edit_parts=q['op'] in ('edit_midi_parts','restore_midi_cc','edit_markers')
    if not edit_parts:keys(q, 'op source source_sha256 destination '+('changes' if batch else 'part_id cc' if add_cc else 'tracks'))
    source = path_value(q.get('source'), NATIVE)
    dest = path_value(q.get('destination'), NATIVE)
    if edit_parts:
        need(source.parent==dest.parent, 'Use a new file in the original folder to preserve all media references')
    need(source.suffix.lower() == dest.suffix.lower(), 'Keep the saved host format when arranging an existing project')
    need(dest.parent.is_dir(), 'Destination folder does not exist')
    if dest.exists():
        raise FileExistsError(dest)
    temp = None
    try:
        with Arrangement(source) as a:
            digest = hashlib.sha256(a.mapping).hexdigest()
            need(q.get('source_sha256') == digest, 'Source SHA-256 mismatch. Read the current track_tree again.')
            ar = a.archive
            raw = bytes(a.view)
            _, arr, ae, _ = ar.obj(0, len(raw))
            cls, root, re_, _ = ar.obj(arr, ae)
            need(cls == 'MRoot', 'Unrecognized arrangement root')
            duration = a.geometry(root, re_)[2]
            tree = TrackTree(a)
            from native_names import plan_names, spans
            requested=plan_names(tree,q.get('changes')) if batch else q.get('tracks')
            graph = ArchiveGraph(a)
            if edit_parts:
                if q['op']=='edit_markers':
                    from native_markers import stage as stage_parts
                elif q['op']=='restore_midi_cc':
                    from native_restore import stage as stage_parts
                else:
                    from native_parts import edit_parts as stage_parts
                verify_cc=stage_parts(a,graph,tree,q)
                requested=[dict(id=t.id) for t in tree.roots if not t.protected]
            if add_cc:
                from native_cc import merge
                verify_cc=merge(a,graph,tree,q)
                requested=[dict(id=t.id) for t in tree.roots if not t.protected]
            versions = Seed().index['versions'] | VERSIONS
            for cls, version in versions.items():
                graph.versions.setdefault(cls, version)
            graph.versions.setdefault('MFolderTrack', 2)
            plan = Layout(a, graph, tree, duration)
            nodes, expected = plan.group(requested)
            missing = {t.id for t in tree.by_id.values() if not t.protected} - plan.used
            need(not missing, 'Existing tracks missing from the layout: '+', '.join(sorted(missing)))
            nodes = keep_system_slots(tree.roots, nodes, graph)
            lo, hi = listing_range(a, root, re_)
            graph.replace_range(lo, hi, [pack('I', len(nodes)), *nodes])
            registry = add_registration(graph, tree, plan.added)
            if not ((batch or add_cc or edit_parts) and source.parent==dest.parent):
                update_pool(a, graph, plan.score.media, dest, raw)
                fix_relative_audio_paths(a, graph, dest, raw)
            arrangement = graph.render(keep_offsets=registry is not None)
            with tempfile.NamedTemporaryFile(prefix='.qq-folders-', suffix=dest.suffix, dir=dest.parent, delete=False) as out:
                temp = Path(out.name)
                a.write_arrangement(out, arrangement)
                out.flush()
                os.fsync(out.fileno())
            with Arrangement(temp) as check:
                checked=ArchiveGraph(check)
                from native_processing import verify_saved
                media_check = verify_saved(graph, checked)
                readback = TrackTree(check)
                registry_check = verify_registration(graph, checked, readback, registry)
                mixer_check = verify_new_audio(check, readback, graph, plan)
                need(readback.visible(False) == expected, 'Saved hierarchy, order, names or channel mutes differ')
                def verify_names(group,targets):
                    visible=[t for t in group if not t.protected]
                    need(len(visible)==len(targets),'Unexpected track count')
                    for t,desc in zip(visible,targets):
                        if id(desc) in plan.renamed:
                            found={k:v[2] for k,v in spans(check,checked,t).items()}
                            need(found==plan.renamed[id(desc)],'Track label or linked mixer name differs after saving')
                        if t.kind=='folder':verify_names(t.children,desc['children'])
                if plan.renamed:verify_names(readback.roots,expected)
                cc_info=verify_cc(check,checked,readback) if add_cc or edit_parts else {}
                if graph.legacy_midi_sizes:cc_info['repaired_midi_lengths']=len(graph.legacy_midi_sizes)
                output_sha = hashlib.sha256(check.mapping).hexdigest()
            need(hashlib.sha256(a.mapping).hexdigest() == digest, 'Source changed during the operation')
        if os.name == 'nt':
            os.rename(temp, dest)
        else:
            os.link(temp, dest)
        if add_cc or edit_parts:return dict(destination=str(dest),sha256=output_sha,verified=True,**cc_info,**media_check)
        return dict(destination=str(dest), sha256=output_sha, tracks=readback.visible(), renamed=len(plan.renamed), verified=True, **cc_info, **media_check, **registry_check, **mixer_check)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
