"""Exercise a one-point project and a separately saved, reopened host reference.

Both inputs are copied into an isolated directory. Pass --cli to exercise a
packaged executable. Otherwise use the development CLI with this interpreter.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET

from check_native_folders import APP, request
from convert_project import sha
from native_events import Arrangement
from native_mixer import _Fields
from parameter_native import coordinates, read


def clock_tables(project):
    """Decode the active record arrays and cached seconds, independently of the writer."""
    with Arrangement(project) as arrangement:
        tempos, meters = coordinates(arrangement, list(arrangement.track_rows()))
        (tempo, tempo_end), = tempos.items()
        (meter, meter_end), = meters.items()

        def table(start, end, fmt):
            count = arrangement.archive.uint(start, 4, end)
            record = struct.Struct(fmt)
            stop = start + 4 + count * record.size
            assert count > 0 and stop <= end, 'Truncated active clock table'
            return tuple(record.iter_unpack(arrangement.view[start + 4:stop])), stop

        tempo_rows, end = table(tempo, tempo_end, '>fddH')
        meter_rows, _ = table(meter, meter_end, '>IHHII')
        _, mode = struct.unpack_from('>fH', arrangement.view, end)
        return tempo_rows, meter_rows, mode


def editable_tables(raw):
    tempos, meters, _ = raw
    assert all(flag == 0 for _, _, _, flag in tempos), 'This fixture requires step tempo events'
    return {
        'tempos': [dict(tick=int(tick) if tick.is_integer() else tick, bpm=60 / period)
                   for period, _, tick, _ in tempos],
        'meters': [dict(tick=tick, numerator=num, denominator=den)
                   for tick, num, den, _, _ in meters],
    }


def property_objects(archive, start, limit):
    """Read clock properties using the archive reader, separate from the writer's graph."""
    count = archive.archive.uint(start, 4, limit)
    pos = start + 4
    slots = {}
    for _ in range(count):
        key = bytes(archive.view[pos:pos + 4])
        kind = archive.archive.uint(pos + 4, 2, limit)
        pos += 6
        if kind & 0xff in (1, 4):
            pos += 8
        elif archive.archive.uint(pos, archive.width, limit):
            cls, begin, end, pos = archive.archive.obj(pos, limit)
            slots[key] = cls, begin, end
        else:
            pos += archive.width
    assert pos <= limit
    return slots, pos


class CachedSignatureFields(_Fields):
    def object(self, parent, depth, name=None):
        start = self.pos
        super().object(parent, depth, name)
        if parent.tag == 'list' and parent.get('name') == 'SignatureEvent':
            event = parent[-1]
            assert event.get('class') == 'MTimeSignatureEvent'
            # An object ID occupies eight bytes after the length-prefixed class name.
            name_bytes = int.from_bytes(self.data[start:start + 4], 'big')
            self.id_offsets[event] = start + 4 + name_bytes


def clock_metadata(path):
    """Check per-event tempo slots and identify only the active signature cache's IDs."""
    with Arrangement(path) as archive:
        tempos, meters = coordinates(archive, list(archive.track_rows()))
        (t, te), = tempos.items()
        count = archive.archive.uint(t, 4, te)
        _, tail = property_objects(archive, t + 4 + 22 * count + 6, te)
        assert te - tail == 4 * count and not any(archive.view[tail:te]), 'Invalid per-event tempo trailer'
        (m, me), = meters.items()
        count = archive.archive.uint(m, 4, me)
        props, _ = property_objects(archive, m + 4 + 16 * count, me)
        ids = {}
        rows = []
        positions = []
        if b'sklC' in props:
            cls, begin, end = props[b'sklC']
            assert cls == 'FAttributes'
            decoder = CachedSignatureFields(archive.view, begin, end)
            decoder.locations, decoder.id_offsets = {}, {}
            root = ET.Element('cache')
            decoder.fields(root)
            assert decoder.pos == end
            events, = root.findall("list[@name='SignatureEvent'][@type='obj']")
            assert len(events) == count
            for event in events:
                fields = {child.get('name'): child.get('value') for child in event}
                tick = int(fields['Position'])
                assert tick not in ids
                ids[tick] = int(event.get('ID'))
                positions.append(archive.offset + decoder.id_offsets[event])
                rows.append((tick, int(fields['Numerator']), int(fields['Denominator']),
                             int(fields['Bar']), float(fields['Start'])))
            assert len(set(ids.values())) == len(ids), 'Duplicate signature cache object ID'
        # This digest is only for comparing legitimately reallocated IDs. The
        # separate tempo-only replay below compares the full, untouched bytes.
        masked = hashlib.sha256()
        first = 0
        with memoryview(archive.mapping) as data:
            for pos in sorted(positions):
                masked.update(data[first:pos])
                masked.update(bytes(8))
                first = pos + 8
            masked.update(data[first:])
        return rows, ids, masked.hexdigest()


def project_content(project):
    """Preserve outer chunks, hierarchy, mixer state, event values and native placement."""
    index = read(project)
    values = {}
    for key, row in index.rows.items():
        if row.kind in ('tempo', 'meter'):
            continue
        # Native audio and marker rows keep their stored start_tick or
        # start_seconds in values. The coordinate in the other unit may move.
        values[key] = (row.kind, row.track, row.values, row.tick, row.second)
    with Arrangement(project) as arrangement, memoryview(arrangement.mapping) as data:
        width = arrangement.width
        prefix = hashlib.sha256(data[4 + width:arrangement.offset - width]).hexdigest()
        suffix = hashlib.sha256(data[arrangement.offset + len(arrangement.view):]).hexdigest()
        envelope = (bytes(data[:4]), prefix, suffix)
    return envelope, values, tuple(index.gaps)


def same_records(path, original_records, records):
    assert records.keys() == original_records.keys(), f'Non-clock record inventory changed in {path}'
    for key, old in original_records.items():
        new = records[key]
        assert new[:3] == old[:3], f'Unrequested change in {path.name}: {key}'
        positions = [(a, b) for a, b in zip(old[3:], new[3:]) if a is not None]
        if positions:
            assert any(a == b for a, b in positions), f'Native position moved in {path.name}: {key}'


def same_content(path, before):
    envelope, records, gaps = project_content(path)
    original_envelope, original_records, original_gaps = before
    assert envelope == original_envelope, f'Project data outside PArrangement changed in {path}'
    assert gaps == original_gaps, f'Unsupported records changed in {path}'
    same_records(path, original_records, records)


def media_events(records):
    events = []
    for key, (kind, track, values, _, _) in records.items():
        if kind not in ('audio', 'video'):
            continue
        path = values.get('source_path') if kind == 'audio' else values['path']
        timing = {key: values[key] for key in ('start_tick', 'start_seconds', 'duration_seconds',
                                              'source_offset_seconds', 'pool_offset_seconds')
                  if key in values}
        if kind == 'video':
            timing = dict(start_seconds=values['start'], duration_seconds=values['duration'],
                          source_offset_seconds=values['offset'])
        events.append(dict(id=key, kind=kind, track=track, name=values['name'], path=path,
                           resolved=bool(path and Path(path).is_file()), **timing))
    return events


def compare_host_save(source, reference, saved, reference_hash, expected_counts):
    """Read the externally reopened Save As copy. A caller witnesses the actual host reopen."""
    if reference_hash and sha(reference) != reference_hash.lower():
        raise ValueError('Unexpected host reference SHA-256')
    tempos, meters, mode = clock_tables(saved)
    gold_tempos, gold_meters, gold_mode = clock_tables(reference)
    assert len(tempos) == len(gold_tempos) and meters == gold_meters and mode == gold_mode
    saved_cache, _, _ = clock_metadata(saved)
    gold_cache, _, _ = clock_metadata(reference)
    assert saved_cache == gold_cache, 'The returned signature cache differs from the host reference'
    if expected_counts:
        assert [len(tempos), len(meters)] == expected_counts
    max_seconds = 0.
    for (period, sec, tick, flag), (gold_period, gold_sec, gold_tick, gold_flag) in zip(tempos, gold_tempos):
        assert (tick, flag) == (gold_tick, gold_flag) and math.isclose(period, gold_period, rel_tol=2e-7)
        max_seconds = max(max_seconds, abs(sec - gold_sec))
    assert max_seconds <= 1 / 48000, 'Host clock deviated by more than one 48 kHz sample'

    def musical_rows(path):
        rows = project_content(path)[1]
        return {key: value for key, value in rows.items() if value[0] in ('track', 'audio', 'video', 'marker')}

    original = musical_rows(source)
    same_records(saved, original, musical_rows(saved))
    return dict(supplied_host_save=str(saved), sha256=sha(saved), tempos=len(tempos), meters=len(meters),
                max_seconds_error=max_seconds, preserved=dict(Counter(row[0] for row in original.values())))


def set_map(command, source, destination, fields, *, success=True, fingerprint=None):
    source_hash = sha(source)
    reply = request(command, dict(op='set_tempo_map', source=str(source),
                                  source_sha256=fingerprint or source_hash,
                                  destination=str(destination), **fields), success=success)
    assert sha(source) == source_hash, f'The source was edited: {source}'
    if success:
        assert destination.is_file(), f'Missing output: {destination}'
        if 'output_sha256' in reply.get('result', {}):
            assert reply['result']['output_sha256'] == sha(destination)
    return reply


def reject_bad_requests(command, source, work, target):
    rejected = {
        'no-tables': {},
        'empty-tempos': {'tempos': []},
        'empty-meters': {'meters': []},
        'duplicate-tempo-tick': {'tempos': [target['tempos'][0]] * 2},
        'reverse-tempo-order': {'tempos': list(reversed(target['tempos']))},
        'zero-bpm': {'tempos': [dict(tick=0, bpm=0)]},
        'bad-denominator': {'meters': [dict(tick=0, numerator=4, denominator=3)]},
    }
    for name, fields in rejected.items():
        destination = work / (name + source.suffix)
        set_map(command, source, destination, fields, success=False)
        assert not destination.exists(), f'Failed request published {destination}'
    destination = work / ('wrong-hash' + source.suffix)
    set_map(command, source, destination, target, success=False, fingerprint='0' * 64)
    assert not destination.exists()
    occupied = work / ('existing' + source.suffix)
    sentinel = b'already in use'
    occupied.write_bytes(sentinel)
    set_map(command, source, occupied, target, success=False)
    assert occupied.read_bytes() == sentinel, 'An existing destination was overwritten'
    return [*rejected, 'wrong-hash', 'existing-target']


def run(output, source, reference, cli, reference_sha256, expected_counts):
    source, reference = source.resolve(strict=True), reference.resolve(strict=True)
    if any(path.suffix.lower() not in ('.cpr', '.npr') for path in (source, reference)):
        raise ValueError('Use native CPR or NPR fixtures')
    source_hash, gold_hash = sha(source), sha(reference)
    if reference_sha256 and gold_hash != reference_sha256.lower():
        raise ValueError('The host reference fingerprint differs from the recorded one')
    output.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='native-clock-', dir=output.resolve()))
    print(work, file=sys.stderr, flush=True)
    seed = work / ('one-point' + source.suffix)
    gold = work / ('host-reference' + reference.suffix)
    shutil.copyfile(source, seed)
    shutil.copyfile(reference, gold)
    assert sha(seed) == source_hash and sha(gold) == gold_hash

    command = [str(cli.resolve(strict=True))] if cli else [sys.executable, str(APP / 'qq_ai_daddy.py')]
    initial, expected = clock_tables(seed), clock_tables(gold)
    assert (len(initial[0]), len(initial[1])) == (1, 1), 'Source must contain one tempo and one meter'
    counts = [len(expected[0]), len(expected[1])]
    assert min(counts) > 1 and expected[2] == 0, 'Reference needs an active multi-event tempo and meter track'
    if expected_counts:
        assert counts == expected_counts, 'Unexpected host reference table sizes'
    target = editable_tables(expected)
    before = project_content(source)
    # Moving a project into an isolated fixture directory must not hide an event
    # or silently resolve a same-named audio file to a different location.
    same_content(seed, before)
    expanded = work / ('expanded' + seed.suffix)
    set_map(command, seed, expanded, target)
    assert clock_tables(expanded) == expected, 'Expanded active tables or cached seconds differ from host'
    same_content(expanded, before)
    gold_cache, gold_ids, gold_masked_hash = clock_metadata(gold)
    seed_cache, seed_ids, _ = clock_metadata(seed)
    expanded_cache, expanded_ids, _ = clock_metadata(expanded)
    if seed_cache and gold_cache:
        assert expanded_cache == gold_cache, 'Expanded signature cache differs from the host positions/bars'
        for tick in expanded_ids.keys() & seed_ids.keys():
            assert expanded_ids[tick] == seed_ids[tick], 'An existing signature cache object lost its ID'

    # An already active one-point project should regain its exact bytes after
    # withdrawing both maps. The API can activate a fixed-tempo seed, but cannot
    # restore fixed-tempo mode through a tempo/meter map.
    rollback = None
    if initial[2] == 0:
        rollback = work / ('source-restored' + seed.suffix)
        set_map(command, expanded, rollback, editable_tables(initial))
        assert sha(rollback) == source_hash, 'Two-table rollback did not reproduce the original project'

    for field, changed in [('tempos', 0), ('meters', 1)]:
        single = work / (field + '-only' + seed.suffix)
        set_map(command, seed, single, {field: target[field]})
        tables = clock_tables(single)
        assert tables[changed] == expected[changed] and tables[1 - changed] == initial[1 - changed]
        same_content(single, before)
    rejected = reject_bad_requests(command, seed, work, target)

    # Removing signatures discards their IDs. Independently check that only those
    # freshly allocated IDs can differ after the two tables have been restored.
    small = work / ('contracted-reference' + gold.suffix)
    restored = work / ('restored-reference' + gold.suffix)
    set_map(command, gold, small, editable_tables(initial))
    compact = clock_tables(small)
    assert compact[:2] == initial[:2], 'Reference contraction did not produce one event in each table'
    set_map(command, small, restored, target)
    assert clock_tables(restored) == expected
    restored_cache, restored_ids, restored_masked_hash = clock_metadata(restored)
    assert restored_cache == gold_cache and restored_masked_hash == gold_masked_hash
    changed_ids = [tick for tick in gold_ids if gold_ids[tick] != restored_ids[tick]]
    assert not (set(changed_ids) & {row[0] for row in initial[1]}), 'A retained ID was changed'

    # Retain all signature IDs in this independent oracle. The multi-event
    # tempo table must reproduce the actual host file byte-for-byte.
    small_tempo = work / ('one-tempo-reference' + gold.suffix)
    replay = work / ('host-byte-replay' + gold.suffix)
    set_map(command, gold, small_tempo, {'tempos': editable_tables(initial)['tempos']})
    assert clock_tables(small_tempo)[:2] == (initial[0], expected[1])
    set_map(command, small_tempo, replay, {'tempos': target['tempos']})
    assert sha(replay) == gold_hash, 'Tempo regrowth did not reproduce the host-saved file'
    assert sha(source) == source_hash and sha(reference) == gold_hash, 'An input fixture changed'
    return dict(expanded=str(expanded), expanded_sha256=sha(expanded), source_sha256=source_hash,
                source_rollback=str(rollback) if rollback else None,
                source_rollback_sha256=sha(rollback) if rollback else None, reference_sha256=gold_hash,
                tempo_replay_identical=str(replay), dual_replay_sha256=sha(restored),
                reallocated_signature_ids_at_ticks=changed_ids,
                signature_cache_entries=len(expanded_cache), tempos=counts[0], meters=counts[1],
                preserved=dict(Counter(value[0] for value in before[1].values())),
                original_media_preserved=media_events(before[1]),
                rejected=rejected)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, nargs='?', help='Parent directory for distinct test runs')
    parser.add_argument('--source', required=True, type=Path, help='Original single-point CPR or NPR')
    parser.add_argument('--host-reference', required=True, type=Path, help='Reference saved and reopened in the DAW')
    parser.add_argument('--cli', type=Path, help='Packaged QQ Daddy CLI executable')
    parser.add_argument('--reference-sha256', help='Previously recorded SHA-256 of the host reference')
    parser.add_argument('--expect-counts', type=int, nargs=2, metavar=('TEMPOS', 'METERS'))
    parser.add_argument('--reopened-copy', type=Path, help='Only read back an externally saved and reopened copy')
    args = parser.parse_args()
    if args.reopened_copy:
        result = compare_host_save(args.source, args.host_reference, args.reopened_copy,
                                   args.reference_sha256, args.expect_counts)
    elif args.output:
        result = run(args.output, args.source, args.host_reference, args.cli,
                     args.reference_sha256, args.expect_counts)
    else:
        parser.error('Specify an output directory or --reopened-copy')
    print(json.dumps(result, ensure_ascii=False, indent=2))
