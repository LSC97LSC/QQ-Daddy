"""Native compact clock tables and the matching Cubase/Nuendo signature cache."""
import struct
import xml.etree.ElementTree as ET

from native_document import Node, pack, string
from native_events import need
from native_mixer import _Fields


def requested_table(request, name):
    from native_create import keys
    from parameter_model import number
    if name not in request:
        return None
    rows = request[name]
    need(isinstance(rows, list) and 1 <= len(rows) <= 1_000_000,
         f'{name} must be a nonempty array with at most one million events')
    tempo = name == 'tempos'
    result = []
    previous_tick = None
    seconds = 0.
    for row in rows:
        keys(row, 'tick bpm source_tick' if tempo else 'tick numerator denominator source_tick')
        tick = number(row.get('tick'), 0, 1e12 if tempo else 0xffffffff, integral=not tempo)
        need(tick == 0 if previous_tick is None else tick > previous_tick,
             f'{name} must start at tick zero, then increase strictly')
        if tempo:
            bpm = number(row.get('bpm'), 1, 1000)
            period = struct.unpack('>f', struct.pack('>f', 60. / bpm))[0]
            if result:
                seconds += (tick - previous_tick) * result[-1][0] / 480.
            result.append((period, seconds, float(tick), 0))
        else:
            numerator = number(row.get('numerator'), 1, 32, integral=True)
            denominator = number(row.get('denominator'), 1, 64, integral=True)
            need(denominator & (denominator - 1) == 0, 'Meter denominators must be powers of two')
            result.append((tick, numerator, denominator))
        previous_tick = tick
    return result


def pack_tempo_table(tempos):
    need(1 <= len(tempos) <= 1_000_000, 'Expected a nonempty native tempo map')
    return pack('I', len(tempos)) + b''.join(pack('fddH', *row) for row in tempos)


def tempo_trailer(count):
    # In the v3 clock object, each standard tempo event has its own empty
    # four-byte attribute list after the track-level properties.
    return bytes(4 * count)


def pack_meter_table(signatures, prior=()):
    data = bytearray(pack('I', len(signatures)))
    for tick, numerator, denominator, _, extra in _meter_rows(signatures, prior):
        data.extend(pack('IHHII', tick, numerator, denominator, *extra))
    return bytes(data)


def _meter_rows(signatures, prior=()):
    """The host cache stores position in both 480-PPQ ticks and zero-based bars."""
    need(1 <= len(signatures) <= 1_000_000, 'Expected a nonempty native signature map')
    extras = {tick: tail for tick, _, _, *tail in prior}
    bar = 0
    previous = None
    for tick, num, den, *tail in signatures:
        need(type(tick) is int and 0 <= tick <= 0xffffffff, 'Expected an integer native signature tick')
        need(type(num) is int and type(den) is int and 0 < num <= 0xffff
             and 0 < den <= 0xffff and not den & (den - 1), 'Invalid native time signature')
        if previous is None:
            need(tick == 0, 'The first native time signature must start at tick zero')
        else:
            last, prev_num, prev_den = previous
            steps, partial = divmod((tick - last) * prev_den, 4 * 480 * prev_num)
            need(steps > 0 and partial == 0,
                 f'Native signature at tick {tick} must start at a whole bar of the preceding meter')
            bar += steps
        previous = tick, num, den
        extra = tail or extras.get(tick) or (0, 0)
        need(len(extra) == 2, 'Invalid trailing values in native signature record')
        yield tick, num, den, bar, extra


class _SignatureCache(_Fields):
    """Read the typed FAttributes grammar and remember original object spans."""
    def __init__(self, payload):
        super().__init__(payload, 0, len(payload))
        self.spans = {}
        self.locations = {}
        self.root = ET.Element('cache')
        self.fields(self.root)
        need(self.pos == self.end, 'Unrecognized data after the signature cache')

    def object(self, parent, depth, name=None):
        start = self.pos - 2  # The enclosing object list emitted type 20.
        super().object(parent, depth, name)
        self.spans[parent[-1]] = (start, self.pos)


_SIGNATURE_FIELDS = {
    'Start': ('float', 'd'), 'Bar': ('int', 'q'), 'Numerator': ('int', 'q'),
    'Denominator': ('int', 'q'), 'Position': ('int', 'q'),
}


def _new_cached_signature(identifier, tick, num, den, bar):
    fields = [('Start', 4, 'd', bar), ('Length', 4, 'd', 1.),
              ('Bar', 1, 'q', bar), ('Numerator', 1, 'q', num),
              ('Denominator', 1, 'q', den), ('TimeSignatureDisplayFlags', 1, 'q', 0),
              ('Position', 1, 'q', tick)]
    if tick == 0:
        fields.insert(0, ('Flags', 1, 'q', 8))
    result = bytearray(pack('H', 20) + string('MTimeSignatureEvent', False)
                       + pack('QI', identifier, len(fields)))
    for name, kind, fmt, value in fields:
        result.extend(string(name, False) + pack('H' + fmt, kind, value))
    return result


def rebuild_signature_cache(payload, signatures, origins=None):
    """Rewrite only SignatureEvent in its FAttributes. Preserve surviving events' IDs and extra fields."""
    source = _SignatureCache(payload)
    lists = source.root.findall("list[@name='SignatureEvent'][@type='obj']")
    need(len(lists) == 1 and len(lists[0]) > 0, 'Expected the existing signature event cache')
    existing = {}
    for obj in lists[0]:
        need(obj.get('class') == 'MTimeSignatureEvent', 'Unknown object in the signature cache')
        fields = {}
        for child in obj:
            key = child.get('name')
            if key in _SIGNATURE_FIELDS:
                need(key not in fields and child.tag == _SIGNATURE_FIELDS[key][0],
                     'Unexpected type or duplicate field in the signature cache: ' + key)
                fields[key] = child
        need(fields.keys() == _SIGNATURE_FIELDS.keys(), 'Missing field in the signature cache')
        tick = int(fields['Position'].get('value'))
        need(tick not in existing, 'Duplicate tick in the signature cache')
        existing[tick] = (*source.spans[obj], fields)

    ids = {int(obj.get('ID')) for obj in source.root.iter('obj') if obj.get('ID') is not None}
    next_id = max(ids, default=0)
    rows = bytearray(pack('I', len(signatures)))
    for tick, num, den, bar, _ in _meter_rows(signatures):
        previous = tick if origins is None else origins[tick]
        if previous is not None and origins is not None:
            need(previous in existing, 'A retained signature is missing from the metronome cache')
        if previous not in existing:
            next_id = 1 + next_id % 0xffffffff
            while next_id in ids:
                next_id = 1 + next_id % 0xffffffff
            ids.add(next_id)
            rows.extend(_new_cached_signature(next_id, tick, num, den, bar))
            continue
        start, end, fields = existing[previous]
        data = bytearray(payload[start:end])
        need(float(fields['Start'].get('value')) == int(fields['Bar'].get('value')),
             'Unmeasured signature cache timebase')
        for key, value in (('Start', bar), ('Bar', bar), ('Numerator', num),
                           ('Denominator', den), ('Position', tick)):
            at = source.locations[fields[key]] - start
            struct.pack_into('>' + _SIGNATURE_FIELDS[key][1], data, at, value)
        rows.extend(data)
    beginning = source.spans[lists[0][0]][0] - 4
    end = source.spans[lists[0][-1]][1]
    need(struct.unpack_from('>I', payload, beginning)[0] == len(lists[0]),
         'Invalid signature cache object list')
    return payload[:beginning] + rows + payload[end:]


def match_clock_points(previous, current, requested):
    """Map new events to saved event indices, including an ordered whole-map retime."""
    old = {tick: index for index, tick in enumerate(previous)}
    need(len(old) == len(previous), 'Duplicate ticks in the saved clock')
    if len(previous) == len(current) and all('source_tick' not in row for row in requested):
        return list(range(len(previous)))
    indices = []
    used = set()
    for tick, row in zip(current, requested):
        source = row.get('source_tick', tick)
        if source is not None and 'source_tick' in row:
            need(type(source) in (int, float) and source in old, 'Unknown source_tick in the saved clock')
        index = old.get(source)
        if index is not None:
            need(index not in used, 'Two clock events claim the same saved point')
            used.add(index)
        indices.append(index)
    return indices


def replace_clock_tables(graph, tempo_body, meter_body, tempos, meters, request):
    """Keep per-point object references and the metadata of surviving signatures."""
    data = graph.data
    if tempos is not None:
        layout = graph.clock_fields[tempo_body]
        version = graph.versions.get('MTempoTrackEvent')
        legacy = (version==2 and graph.width==4 and layout['trailer']==layout['end'])
        need(version==3 or legacy, 'Unmeasured native tempo event version')
        need(not layout.get('legacy_partial'), 'Cannot match partial tempo attributes to individual points')
        old_end = tempo_body + 4 + 22 * layout['count']
        old = struct.iter_unpack('>fddH', data[tempo_body + 4:old_end])
        indices = match_clock_points([row[2] for row in old], [row[2] for row in tempos], request['tempos'])
        replacement = pack_tempo_table(tempos) + data[old_end:old_end + 4] + pack('H', 0)
        graph.replace_range(tempo_body, old_end + 6, [replacement])
        points = layout.get('point_parts', {})
        if legacy:
            # Cubase 12 / RIFF v2 has no per-event property lists after the track fields.
            need(not points, 'Unexpected Cubase 12 tempo properties')
        elif not points:
            graph.replace_range(layout['trailer'], layout['end'],
                                [tempo_trailer(len(tempos)), layout.get('suffix', b'')])
        elif indices != list(range(layout['count'])):
            parts = [part for i in indices for part in points.get(i, (bytes(4),))]
            parts.append(layout.get('suffix', b''))
            graph.replace_range(layout['trailer'], layout['end'], parts)
    if meters is not None:
        layout = graph.clock_fields[meter_body]
        old_end = meter_body + 4 + 16 * layout['count']
        prior = list(struct.iter_unpack('>IHHII', data[meter_body + 4:old_end]))
        indices = match_clock_points([row[0] for row in prior], [row[0] for row in meters], request['meters'])
        origins = {row[0]: prior[i][0] if i is not None else None for row, i in zip(meters, indices)}
        mapped = [(*row, *(prior[i][3:] if i is not None else (0, 0))) for row, i in zip(meters, indices)]
        replacement = pack_meter_table(mapped)
        if layout.get('cache_slot') is not None:
            first, last = layout['cache_slot']
            kind, body, end, after = graph.archive.obj(first, layout['end'])
            need(kind == 'FAttributes' and after == last, 'Unexpected signature cache object')
            payload = data[body:end]
            renewed = rebuild_signature_cache(payload, meters, origins)
            if renewed != payload:
                # Give only the active clock the edited cache, retaining shared historical versions.
                graph.replace_range(first, last, [Node('FAttributes', renewed)])
        graph.replace_range(meter_body, old_end, [replacement])
