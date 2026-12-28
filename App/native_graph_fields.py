"""Measured field boundaries for the big-endian Steinberg arrangement stream.

Archive object references are context sensitive. For instance mixer attributes
contain independent component IDs, even when the IDs equal archive offsets.
"""
from functools import lru_cache
import math
import struct
from native_events import need
from native_inventory import property_list_end


def _list(g, pos, end, *, expected=None, count_bytes=4):
    count=g.uint(pos,count_bytes,end)
    pos+=count_bytes
    need(count<=min(1_000_000,(end-pos)//g.width),'Invalid archive list count')
    for _ in range(count):
        pos=g.object(pos,end,expected=expected)
    return pos


def _domain(g,pos,end):
    mode=g.uint(pos,4,end)
    if mode==0:
        pos=g.object(pos+4,end,expected=('MTempoTrackEvent',))
        return g.object(pos,end,expected=('MSignatureTrackEvent',))
    need(mode in (1,10) and pos+12<=end,'Unknown native time base')
    return pos+12


def _properties(g,pos,end,clock=None):
    """FourCC typed MEvent attributes, unlike the mixer's string-keyed fields."""
    def slot(key, at, limit):
        stop = g.object(at, limit, nullable=True)
        if clock is not None and key == b'sklC':
            need('cache_slot' not in clock, 'Duplicate native signature cache')
            clock['cache_slot'] = (at, stop) if g.uint(at, g.width, limit) else None
        return stop
    return property_list_end(g.data, g.uint, pos, end, slot)


def _plain(g,kind,body,end):
    """Types with an independent, length-bounded payload containing no ARCH slots."""
    if kind in _OPAQUE:
        return True
    # Third-party and host version-specific property stores frequently use
    # FAttributes' own typed values (including sized binary/VST chunks). Accept
    # unfamiliar store types only if this separate grammar consumes all bytes.
    if end-body>=4:
        from native_create import _DeviceFields
        import xml.etree.ElementTree as ET
        parser=_DeviceFields(g.data,body,end)
        parser.locations={}
        parser.strings=[]
        try:
            parser.fields(ET.Element('attributes'))
            if parser.pos==end:
                return True
        except (ValueError,IndexError,OverflowError):
            pass
    return False


_OPAQUE = frozenset((
    'FAttributes','FMemoryStream','FNPath','CmString','PArrangeSetup','MTrack','MAudioTrack',
    'MInstrumentTrack','MVideoTrack','MAutomationTrack','PDrumMapEntry','MGridQuantize',
    'MCubicInterpolator','MLinearInterpolator','PMarkerAttributeSettings','PTrackIconData',
    'UTextEditorBuffer','UColorSet','MAutomationSnapshotSet','VisibilityConfigurations',
    'VisibilitySyncGroupSettings','ChordPadsModelCubaseWrapper','ChordPadsViewSettingsCubaseWrapper',
    'PersistentSoundProfiles','PInstrumentPool','PControllerAutomationSetup','PSnaMidiSetup',
    'AXtModificationId','AXtProjectAudioEvent','AXtProjectTrackEvent','DynamicsParam',
    'PSNAParamSelectionEntry','PChordTrackParam','TControllerLaneDef','MHitPointEvent','NoteData',
))


def _root(g,p,end):
    p=g.object(p+26,end,expected=('MTrackList',))
    p=_properties(g,p,end)+6
    for typ in ('FNPath','PPool','MMarkerTrackEvent','MTempoTrackEvent','MSignatureTrackEvent','MAutoFadeSetting'):
        start=p
        p=g.object(p,end,expected=(typ,),nullable=typ=='MMarkerTrackEvent')
        if typ=='MMarkerTrackEvent' and g.uint(start,g.width,end):
            g.registry_marker=g._entries[g._owner][-1][2]
    registry_start=p
    count=g.uint(p,2,end)
    p+=2
    need(count<=(end-p)//(2+g.width),'Invalid track ID count')
    for _ in range(count):
        p=g.object(p+2,end)
    g.track_registry=(registry_start,p)
    if p<end:
        p=g.object(p,end,expected=('MLoudnessTrackEvent',),nullable=True)
    need(p==end,'Unknown root tail')


def _track(g,kind,p,end):
    p=g.object(p+26,end,expected=('MListNode','MTrackList','MAutoListNode','MDataNode'))
    p=_properties(g,p,end)
    p=g.object(p,end)
    p=g.object(p+12,end,nullable=True)
    if kind=='MPlayRangeTrackEvent':
        p=_list(g,p+2,end,expected=('MPlayOrderList',))
        if p<end:
            p=g.object(p,end,expected=('MPlayOrderList',),nullable=True)
    elif kind in ('MMidiTrackEvent','MInstrumentTrackEvent','MDrumTrackEvent','MSamplerTrackEvent'):
        p+=13
        if p<end:
            p=g.object(p,end,nullable=True)
    elif kind=='MLoudnessTrackEvent' or kind=='MAutomationTrackEvent':
        # Scalar/control tail, including the channel index of an automation lane.
        return
    elif p<end:
        p=g.object(p,end,nullable=True)
    if kind=='MSamplerTrackEvent' and p<end:
        # Pro 14: in addition to the MIDI settings, follow the wrapper clip
        # into the media pool. Its absolute object references must relocate.
        p=g.object(p,end,expected=('SamplerTrackListNode',))
        need(p+4==end and g.uint(p,4,end)==0,'Unknown sampler track trailer')
        p+=4
    need(p==end,'Unrecognized native track trailer')


def _node_list(g,kind,p,end):
    p=_domain(g,g.text_end(p,end),end)
    if kind in ('MTrackList','MAutomationNode'):
        p+=2
    if kind=='MAutomationNode':
        first=len(g._entries[g._owner])
    p=_list(g,p,end)
    if kind=='MAutomationNode':
        # Keep the typed list separate from the optional trailer reference.
        g.automation_ranges[g._owner]=(first,len(g._entries[g._owner]))
        p=g.object(p,end,nullable=True)
        p+=2
    need(p==end,'Unrecognized list node trailer')


def _pool(g,p,end):
    p=g.object(p,end,expected=('GTree',))
    p=g.object(p,end,nullable=True)
    p=g.object(p,end,expected=('FNPath',),nullable=True)
    # Cubase 12 RIFF, PPool v3. Only accept the measured all-zero tail.
    if g.width==4 and g.versions.get('PPool')==3 and end-p==12 and not any(g.data[p:end]):
        return
    # Legacy/modern pool settings end in a saved sound-profile table. Remaining
    # leading fields here are scalar values, not archive offsets.
    p=g.object(p+26+2*g.width,end,expected=('PersistentSoundProfiles',),nullable=True)
    need(p==end,'Unknown media pool trailer')


def _clock(g,kind,p,end):
    body=p
    n=g.uint(p,4,end)
    need(0<n<=1_000_000,'Invalid native clock event count')
    layout={'count':n,'end':end}
    if kind=='MTempoTrackEvent':
        p+=4+22*n+6
    else:
        p+=4+16*n
    p=_properties(g,p,end,layout)
    layout['trailer']=p
    if kind=='MTempoTrackEvent':
        # Each ordinary event has an empty 32-bit attribute count. Existing
        # review documents from the legacy writer may have only the first one.
        plain=end>p and (end-p==4*n or end-p in (4,8)) and not any(g.data[p:end])
        layout['plain_trailer']=plain
        if not plain:
            points = {}
            entries = g._entries[g._owner]
            read_count = 0
            while p < end and read_count < n:
                start, first_child = p, len(entries)
                p = _properties(g, p, end)
                if p > start + 4:
                    parts = []
                    cursor = start
                    for at, stop, child in entries[first_child:]:
                        parts.extend((g.data[cursor:at], child))
                        cursor = stop
                    parts.append(g.data[cursor:p])
                    points[read_count] = parts
                read_count += 1
            # Some old writers stored just one empty list. An incomplete
            # attributed list cannot be matched safely to individual points.
            suffix = g.data[p:end]
            need(len(suffix) in (0, 4, 8) and not any(suffix),
                 'Unexpected data after per-event tempo attribute lists')
            layout['point_count'] = read_count
            layout['suffix'] = suffix
            if points and read_count != n:
                need(set(points) == {0} and read_count <= 3, 'Incomplete per-event tempo attributes')
                layout['legacy_partial'] = True
            layout['point_parts'] = points
    else:
        need(end-p in (0,4,8) and not any(g.data[p:end]),'Unknown signature trailer')
    if not hasattr(g,'clock_fields'):
        g.clock_fields={}
    g.clock_fields[body]=layout


def _clock_version_node(g,kind,p,end):
    p=g.text_end(p,end)
    tempo=kind=='MTempoTrackNode'
    need(g.uint(p,4,end)==(0 if tempo else 17),'Unknown saved clock version timebase')
    p+=4
    for expected in ('MTempoTrackEvent','MSignatureTrackEvent'):
        p=g.object(p,end,expected=(expected,),allow_active=True)
    event='MTempoEvent' if tempo else 'MTimeSignatureEvent'
    need(_list(g,p,end,expected=(event,))==end,'Unknown saved clock version content')


def _named_properties(g,p,end):
    count=g.uint(p,4,end)
    p+=4
    need(count<=(end-p)//6,'Invalid media property count')
    for _ in range(count):
        p=g.text_end(p,end)
        tag=g.uint(p,2,end)
        p+=2
        if tag in (1,4):
            p+=8
        elif tag==8:
            p=g.text_end(p,end)
        elif tag in (0x12,0x22,0x82,0x92,0xa2):
            p=g.object(p,end,nullable=True)
        elif tag==2:
            storage=g.uint(p,2,end)
            p+=2
            if storage==6:
                p=_named_properties(g,p,end)
            elif storage==7:
                p=g.text_end(p,end)
            else:
                raise ValueError(f'Unmeasured media property storage {storage}')
        else:
            raise ValueError(f'Unmeasured media property type {tag}')
    need(p<=end,'Truncated media property')
    return p


def _media_clip(g,kind,p,end):
    p=_domain(g,g.text_end(p,end),end)
    p=_list(g,p,end)
    p=g.object(p,end,expected=('FNPath',))
    p=g.text_end(p,end)
    p=_named_properties(g,p+14,end)
    if kind=='PAudioClip':
        p=g.object(p,end,expected=('AudioCluster',))
        from native_processing import read_clip_tail
        read_clip_tail(g,p,end)
    else:
        need(g.object(p,end,expected=('VideoFile',))==end,'Unknown video clip trailer')


def _midi_part(g,p,end):
    p=_domain(g,g.text_end(p,end),end)
    count=g.uint(p,4,end)
    p+=4
    if count==0 and p==end:
        return
    p=_list(g,p,end,count_bytes=1)
    need(count<=(end-p)//14,'Invalid inline MIDI count')
    for _ in range(count):
        code=g.uint(p,1,end)
        need(code in (144,176,192,224,208,160,112),'Unrecognized inline MIDI event')
        p=_properties(g,p+14,end)
        if code in (144,112):
            p+=26 if code==112 else 25
    if p<end:
        p=_properties(g,p,end)
    need(p==end,'Unknown inline MIDI trailer')


@lru_cache(maxsize=1)
def _midi_device_shapes():
    """Known MIDI routing objects from the bundled host-saved MIDI device."""
    import json
    from collections import defaultdict
    from native_document import BASE
    data=json.loads((BASE/'review-midi-device.json').read_text(encoding='utf8'))
    shapes=defaultdict(list)

    def collect(value):
        if not isinstance(value,list) or len(value)!=2:
            return
        kind,parts=value
        shape=tuple(bytes.fromhex(part) if isinstance(part,str) else part[0]
                    for part in parts if isinstance(part,str) or len(part)==2)
        if shape not in shapes[kind]:
            shapes[kind].append(shape)
        for part in parts:
            collect(part)

    for part in data['parts']:
        collect(part)
    return shapes


def _legacy_midi(g,kind,body,end):
    # The selected shape must account for the full device. Scalar spans and
    # plug-in data are left unchanged. Different device layouts fail closed.
    match=None
    for shape in _midi_device_shapes().get(kind,()):
        p=body
        slots=[]
        fixture=True
        try:
            for i,part in enumerate(shape):
                if isinstance(part,bytes):
                    if i==0 and kind in ('PMidiChannel','PMidiEffectBase','TrackParaEffect','PEventReader',
                                          'PDuplicator','PExtendedDuplicator'):
                        # Import uses narrow names, Save As may append a UTF-8
                        # marker. Advance by the stored byte count, not characters.
                        stop=g.text_end(p,end)
                        if kind!='PMidiChannel':
                            need(stop>p+4 and (g.data[stop-1]==0 or
                                 g.data[stop-4:stop]==b'\x00\xef\xbb\xbf'), 'Invalid MIDI effect label')
                        p=stop
                        part=part[4+int.from_bytes(part[:4],'big'):]
                    if i==0 and kind=='MMidiTrack' and len(part)==70 and g.data[p:p+2]==part[:2]:
                        # Cubase 14 can assign a rack output to an imported SMF.
                        # Two length-prefixed fields surround the port selector.
                        q=g.text_end(p+2,end)
                        r=g.text_end(q+4,end)
                        if r>p+14:
                            need(g.data[q:q+4]==bytes(4) and g.data[q-1]==0 and g.data[r-1]==0
                                 and g.data[r:r+44]==part[14:58], 'Unmeasured MIDI output or input port')
                            p=r
                            part=part[14:]
                    if kind=='PMidiChannel' and i==15 and len(part)==492:
                        # Native resaves name additional nodes MidiChannel 2, 3, ...
                        # Their lengths move FAttributes. Never search for a tag in opaque state.
                        name_at=p+336
                        name_end=g.text_end(name_at,end)
                        if name_end!=p+352:
                            import re
                            need(p+352<name_end<=p+360 and
                                 re.fullmatch(rb'MidiChannel [1-9][0-9]{0,6}\x00',g.data[name_at+4:name_end]),
                                 'Unsupported MIDI mixer identifier')
                            fixture=False
                            p=name_end
                            part=part[352:]
                    if p+len(part)>end:
                        break
                    if kind=='PMidiChannel' and g.data[p:p+len(part)]!=part:fixture=False
                    p+=len(part)
                else:
                    child,_,_,after=g.archive.obj(p,end)
                    if child!=part:
                        break
                    slots.append((p,part))
                    p=after
            else:
                # The GM drum track created by native Type-1 import stores
                # an optional map name in place of the empty four-byte tail.
                gm=(kind=='MMidiTrack' and g.data[p-4:end]==bytes.fromhex('00010000000a474d204d617000efbbbf0000'))
                if p==end or gm:
                    match=slots
                    break
        except ValueError:
            continue
    need(match is not None,'Unmeasured MIDI routing shape: '+kind)
    if kind=='PMidiChannel':
        at=g.text_end(body,end)+6
        # Prior multi-track QQ Daddy files retained the first 4427-byte
        # channel extent for the measured 4182-byte follow-up form. Only
        # accept the pinned fixture's scalar spans and exact signed sizes.
        if fixture and g.width==8 and g.uint(at,4,end)==4427 and end-at-4==4182:
            g.legacy_midi_sizes[at]=end-at-4
        g.size_to_end(at,end)
    for start,child in match:
        g.object(start,end,expected=(child,))


def read_children(g,kind,p,end):
    """Parse the object's own slots, leaving scalar ranges as original bytes."""
    if p==end or kind in _OPAQUE:
        return
    if kind=='PArrangement':
        p=g.object(p,end,expected=('MRoot',))
        p=g.object(p,end,expected=('PArrangeSetup',))
        if end-p in (0,12,28) and not any(g.data[p:end]):
            return
        # RIFF v3 can store a counted UTF-8 label followed by two empty fields.
        need(g.width==4 and g.versions.get(kind)==3 and end-p>=16 and
             g.text_end(p,end)==end-8 and g.data[end-12:end]==b'\0\xef\xbb\xbf'+bytes(8),
             'Unknown project trailer')
        label=g.data[p+4:end-12]
        need(b'\0' not in label and bool(label.decode('utf8')),'Invalid project label')
    elif kind=='MRoot':
        _root(g,p,end)
    elif kind in ('MListNode','MDataNode','MTrackList','MAutoListNode','MAutomationNode','VolumeCurveDataNode'):
        _node_list(g,kind,p,end)
    elif kind in ('MTempoTrackEvent','MSignatureTrackEvent'):
        _clock(g,kind,p,end)
    elif kind in ('MTempoTrackNode','MSignatureTrackNode'):
        _clock_version_node(g,kind,p,end)
    elif kind in ('MTempoEvent','MTimeSignatureEvent') and end-p==24:
        # Old clock versions retain individual scalar event records.
        return
    elif kind=='SamplerTrackListNode':
        p=_domain(g,g.text_end(p,end),end)
        need(_list(g,p,end,expected=('MSamplerTrackWrapperEvent',))==end,'Unknown sampler clip list')
    elif kind=='MSamplerTrackWrapperEvent' and g.versions[kind]==6:
        p=g.object(p+26,end,expected=('PSamplerTrackAudioClip',))
        p=_properties(g,p,end)
        need(g.data[p:p+20]==b'\xff'*4+bytes(16),'Unknown sampler clip fields')
        p=g.text_end(p+20,end)
        need(g.data[p:p+14]==bytes(4)+b'\x3f\x80'+bytes(8),'Unknown sampler envelope settings')
        need(g.object(p+14,end,expected=('VolumeCurveDataNode',))==end,'Unknown sampler envelope')
    elif kind=='PSamplerTrackAudioClip':
        _media_clip(g,'PAudioClip',p,end)
    elif kind.endswith('TrackEvent') or kind=='MFolderTrack':
        _track(g,kind,p,end)
    elif kind.startswith('MidiRemoteSavedDeviceInstancesInProject_'):
        need(g.object(p,end,expected=('FAttributes',))==end,'Unknown MIDI remote settings wrapper')
    elif kind=='SNADynamicDefinition':
        p=_list(g,p+6,end,expected=('DynamicsParam',))
        need(end-p==12,'Unknown dynamics mapping tail')
    elif kind=='PSNAParamSelection':
        p=_list(g,p,end,expected=('PSNAParamSelectionEntry',))
        need(end-p==4,'Unknown articulation parameter tail')
    elif kind=='LastAppliedFileInfo':
        p=g.object(p,end,expected=('FNPath',),nullable=True)
        need(g.text_end(p,end)==end,'Unknown preset file info')
    elif kind=='PControllerLaneSetup':
        need(_list(g,p+2,end,expected=('TControllerLaneDef',))==end,'Unknown controller lane setup')
    elif kind=='StaffDrumAttrib' and end-p==8 or kind=='MParamEvent' and end-p==18:
        return
    elif kind=='StaffInstrumentAttrib' and end-p==18 or kind=='PGridDefinition' and end-p==32:
        return
    elif kind=='StaffKeyClefAttrib' and end-p==10:
        return
    elif kind=='PAudioWarpScale':
        n=g.uint(p,4,end)
        # The historical form has a fixed 48-byte trailer. Other measured
        # scales have four identity doubles and a zero-filled float64 array.
        # Never infer a layout solely from the object size or discard its tail.
        stop=p+4+16*n
        tail=end-stop
        if tail!=48:
            identity=b'\x3f\xf0'+bytes(6)
            need(32<=tail<=8_000_032 and tail%8==0 and g.data[stop:stop+32]==identity*4
                 and not any(g.data[stop+32:end]),
                 f'Unknown warp scale fields (points={n}, tail_bytes={tail}). Preserve the original clip. No copy written.')
    elif kind in ('ScMeasureTrack','GlobalScoreSymbolsTrack'):
        p=g.object(p+26,end,expected=('ScGlobalPart','MPartNode'))
        need(not any(g.data[p:end]),'Unknown notation measure-track trailer')
    elif kind=='MPartNode':
        p=_domain(g,g.text_end(p,end),end)
        need(p+4==end and g.uint(p,4,end)==0,'Unmeasured notation part')
    elif kind=='ScGlobalPart':
        p=_domain(g,g.text_end(p,end),end)
        need(_list(g,p,end)==end,'Unknown global notation part')
    elif kind=='ScoreEventAttributeContainer':
        need(_list(g,p+6,end,expected=('NoteData',))==end,'Unknown score-event attributes')
    elif kind=='PLayoutTrack' and end-p==6:
        return
    elif kind=='MTrackVariationCollection':
        need(_list(g,p+6,end,expected=('MTrackVariation',))==end,'Unknown variation collection')
    elif kind=='MTrackVariation':
        p=g.text_end(p,end)
        if end-p in (4,8,12) and not any(g.data[p:end]):
            return
        if g.versions[kind] == 0 and g.uint(p,g.width,end) and g.archive.obj(p,end)[0] == 'MListNode':
            p=g.object(p,end,expected=('MListNode',))
            need(end-p==4 and g.uint(p,4,end)==1,'Unknown audio track variation trailer')
        else:
            p=g.object(p,end,expected=('MTempoTrackNode','MSignatureTrackNode'),nullable=True)
            need(end-p==4,'Unknown saved clock variation trailer')
    elif kind=='CmArray':
        need(g.uint(p,4,end)==10 and g.uint(p+4,2,end) in (1,2),
             'Unknown CmArray element layout')
        need(_list(g,p+6,end)==end,'Unknown CmArray trailer')
    elif kind=='CmBitSet':
        count=g.uint(p,4,end)
        need(end-p==4+4*((count+31)//32),'Unknown CmBitSet word layout')
    elif kind in ('MMidiTrack','PMidiChannel','PMidiEffectBase','TrackParaEffect','PEventReader','PDuplicator','PExtendedDuplicator'):
        _legacy_midi(g,kind,p,end)
    elif kind=='GTree':
        p=g.object(p,end,expected=('GTreeEntry',))
        need(p+4==end,'Unknown tree trailer')
    elif kind=='GTreeEntry':
        p=g.object(p,end,nullable=True)
        p=_list(g,p+2,end,expected=('GTreeEntry',))
        need(g.text_end(p,end)+4==end,'Unknown media tree entry trailer')
    elif kind=='PPool':
        _pool(g,p,end)
    elif kind=='PDrumMapPool':
        need(_list(g,p,end,expected=('PDrumMap',))==end,'Unknown drum map pool trailer')
    elif kind=='PDrumMap':
        p=_list(g,g.text_end(p,end),end)
        _list(g,p,end,expected=('PDrumMapEntry',))
    elif kind=='MAutoFadeSetting':
        p+=10
        while p<end:
            p=g.object(p,end,expected=('MLinearInterpolator','MCubicInterpolator','MFramedSpline'))
    elif kind in ('MFadeIn','MFadeOut'):
        p=g.object(p,end,expected=('MLinearInterpolator','MCubicInterpolator','MFramedSpline'))
        need(p+8==end,'Unknown fade trailer')
    elif kind=='LiquidAudio::NoteSegmentEvent' and g.versions[kind] == 6:
        p = _properties(g, g.object(p + 26, end, nullable=True), end)
        need(end - p == 36, 'Unknown VariAudio note-segment tail')
    elif kind=='MDefaultInterpolator' and g.versions[kind] == 1:
        need(end - p == 44 and g.uint(p, 4, end) == 0, 'Unknown default interpolator layout')
    elif kind=='PPitchMarkList' and g.versions[kind] == 3:
        # Counted sample-position/period records, then one float per mark.
        count = g.uint(p, 4, end)
        need(count <= (end - p - 4) // 16, 'Invalid pitch mark count')
        need(_named_properties(g, p + 4 + 16 * count, end) == end, 'Unknown pitch mark fields')
    elif kind=='MFramedSpline':
        # A list of double-precision X/Y pairs, followed by XMin, XMax, YMin and YMax.
        count=g.uint(p,4,end)
        need(end-p==4+16*count+32,'Unknown framed spline point layout')
    elif kind=='MAudioEvent':
        p=g.object(p+26,end,expected=('PAudioClip',))
        p=_properties(g,p,end)+4
        p=g.object(p,end,expected=('MFadeIn',),nullable=True)
        p=g.object(p,end,expected=('MFadeOut',),nullable=True)
        p=g.text_end(p+8,end)
        p=g.object(p+14,end,expected=('VolumeCurveDataNode',),nullable=True)
        need(p==end,'Unknown audio event trailer')
    elif kind=='MVideoEvent':
        p=g.object(p+26,end,expected=('PVideoClip',))
        need(_properties(g,p,end)==end,'Unknown video event trailer')
    elif kind=='VolumeCurveEvent' and g.versions[kind] == 0:
        need(end-p >= 18, 'Truncated clip envelope point')
        frame, gain, shape = struct.unpack_from('>ddH', g.data, p)
        need(math.isfinite(frame) and math.isfinite(gain) and gain >= 0 and shape in (0,1),
             'Unknown clip envelope point')
        p += 18
        if shape:
            p = g.object(p, end, expected=('MParamEventCurveRationalBezier',))
        need(p == end, 'Unknown clip envelope point trailer')
    elif kind=='MParamEventCurveRationalBezier' and g.versions[kind] == 0:
        need(end-p == 12, 'Unknown rational Bezier layout')
        x, y, weight = struct.unpack_from('>fff', g.data, p)
        need(0 <= x <= 1 and 0 <= y <= 1 and math.isfinite(weight) and weight > 0,
             'Invalid rational Bezier control point')
    elif kind=='MRegionMarker' and g.versions[kind] == 2:
        # Measured scalar region form only. No label, property or pointer slots.
        need(end-p == 40 and not any(g.data[p:p+12]) and not any(g.data[p+28:end]),
             'Unknown region marker fields')
        position, limit = struct.unpack_from('>dd', g.data, p+12)
        need(math.isfinite(position) and position >= 0 and limit == -1, 'Unknown region marker values')
    elif kind in ('PAudioEditData','PAudioProcessCommand'):
        from native_processing import read_edit
        read_edit(g,kind,p,end)
    elif kind in ('PAudioClip','PVideoClip'):
        _media_clip(g,kind,p,end)
    elif kind=='AudioFile':
        p=g.object(p+18,end,expected=('FNPath',))
        need(p+g.width==end,'Unknown audio file trailer')
    elif kind=='VideoFile':
        p=g.object(p,end,expected=('FNPath',))
        need(end-p==24,'Unknown video frame metadata')
    elif kind=='AudioCluster':
        p=g.object(p,end,expected=('FNPath',))
        p=_list(g,p+2,end)
        p=_list(g,p+2,end)
        need(p==end,'Unknown audio cluster trailer')
    elif kind=='AClusterSegment':
        p=g.object(p,end,expected=('AudioFile',))
        need(p+24==end,'Unknown audio segment trailer')
    elif kind=='MPlayRangeEvent':
        p=g.object(p+26,end,nullable=True)
        p=_properties(g,p,end)
        need(g.text_end(p,end)==end,'Unknown arranger section trailer')
    elif kind=='MPlayOrderList':
        need(g.uint(p+2,4,end)==0,'Nonempty arranger chains are read-only until their entry links are known')
        p=g.text_end(p+6,end)
        if p<end:p=g.text_end(p,end)
        need(p==end,'Unknown empty arranger chain trailer')
    elif kind in ('MMarkerEvent','MRangeMarkerEvent'):
        p=g.object(g.text_end(p,end)+4+26,end,nullable=True)
        need(_properties(g,p,end)==end,'Unknown marker trailer')
    elif kind=='MMidiPartEvent':
        p=g.object(p+26,end,expected=('MMidiPart',))
        _properties(g,p,end)
    elif kind=='MMidiPart':
        _midi_part(g,p,end)
    elif not _plain(g,kind,p,end):
        raise ValueError('Unknown saved field layout for '+kind)

