"""Native folder events and channel mute fields shared by the offline project writers."""
import xml.etree.ElementTree as ET

from native_document import Node, pack, string
from native_events import need
from native_inventory import FOLDERS
from native_mixer import _Fields
from native_score import domain, geometry


def folder_track(name, children, duration, width=8):
    """Create an ordinary, expanded folder. Children are native track event objects."""
    need(width in (4, 8), 'Unsupported native archive width')
    children = list(children)
    listing = Node('MTrackList', string(name), domain(1, 1), pack('HI', 0, len(children)), *children)
    # Exposed as Expanded and Solo in the host. Eths is the host's height style.
    attributes = pack('I', 4) + b''.join(pack('4sHq', key, 1, value) for key, value in (
        (b'DILT', 0), (b'dpxE', 1), (b'oloS', 0), (b'shtE', -260498236)))
    device = Node('MTrack', pack('HQ', 2, 0))
    # Factory RIFF folders use an explicit lane height. RIF2 accepts the host default.
    height = 46 if width == 4 else 0
    return Node('MFolderTrack', geometry(0, 0, duration), listing, attributes, device,
                pack('I', height) + bytes(8 + width))


def is_system_folder(arrangement, row):
    """Steinberg marks its I/O, effect and group folders independently of their language."""
    if row[0] not in FOLDERS:
        return False
    keys, _ = arrangement.attributes(row[5], row[3], fourcc=True)
    return 'FveD' in keys or 'HxiF' in keys


def _mute_fields(arrangement, row):
    need(row[0] == 'MAudioTrackEvent', 'Track mute is supported on audio tracks')
    archive = arrangement.archive
    _, pos = arrangement.attributes(row[5], row[3], fourcc=True)
    kind, start, end, _ = archive.obj(pos, row[3])
    signature = pack('HI', 1, 15) + b'VST Multitrack\0'
    count_at = start + len(signature) + 8
    need(kind == 'MAudioTrack' and count_at + 6 <= end
         and bytes(arrangement.view[start:start + len(signature)]) == signature,
         'Unsupported native audio device')
    reader = _Fields(arrangement.view, count_at, end)
    reader.locations = {}
    root = ET.Element('DeviceAttributes')
    reader.fields(root)
    flags = reader.num(2)
    need(reader.pos == end, 'Unsupported native audio device flags')
    solo = root.findall("*[@name='SoloFlag']")
    need(len(solo) <= 1 and (not solo or solo[0].tag == 'int'), 'Ambiguous native SoloFlag')
    solo_at = reader.locations[solo[0]] if solo else None
    solo_value = int(solo[0].get('value')) if solo else 0
    state = {(0, 0): False, (2, 1): True}.get((flags & ~32, solo_value))
    return state, flags, end - 2, count_at, solo_at


def audio_mute_state(arrangement, row):
    """Return the saved channel mute, or None if the host has another solo/mute state."""
    return _mute_fields(arrangement, row)[0]


def audio_mute_edits(arrangement, row, muted):
    """Return (start, end, replacement) spans relative to the arrangement archive."""
    need(type(muted) is bool, 'muted must be a boolean')
    state, flags, flag_at, count_at, solo_at = _mute_fields(arrangement, row)
    need(state is not None, 'Cannot change an audio track with unrecognized solo/mute flags')
    if muted == state:
        return []
    flag_data = pack('H', flags | 2 if muted else flags & ~2)
    solo_data = pack('q', int(muted))
    if solo_at is not None:
        return [(solo_at, solo_at + 8, solo_data), (flag_at, flag_at + 2, flag_data)]
    # The normal unmuted device can omit SoloFlag entirely. Keep every other field.
    count = arrangement.archive.uint(count_at, 4, flag_at)
    entry = string('SoloFlag', False) + pack('H', 1) + solo_data
    return [(count_at, count_at + 4, pack('I', count + 1)), (flag_at, flag_at + 2, entry + flag_data)]
