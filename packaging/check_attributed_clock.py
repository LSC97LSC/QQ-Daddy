"""Run the attributed-tempo regression on disposable copies of a source and independent oracle."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from check_native_clock import (Arrangement, CachedSignatureFields, clock_tables, coordinates,
                               editable_tables, property_objects, request, set_map, sha)
import xml.etree.ElementTree as ET


def attributes(project):
    with Arrangement(project) as doc:
        tempos, meters = coordinates(doc, list(doc.track_rows()))
        (t, te), = tempos.items()
        (m, me), = meters.items()
        count = doc.archive.uint(t, 4, te)
        _, at = property_objects(doc, t + 4 + 22 * count + 6, te)
        ids = []
        for _ in range(count):
            props, at = property_objects(doc, at, te)
            uid = props.get(b'IUEX')
            if uid:
                kind, start, end = uid
                assert kind == 'CmString'
                ids.append(bytes(doc.view[start:end]))
            else:
                ids.append(None)
        assert at == te
        count = doc.archive.uint(m, 4, me)
        props, _ = property_objects(doc, m + 4 + 16 * count, me)
        kind, start, end = props[b'sklC']
        assert kind == 'FAttributes'
        decoder = CachedSignatureFields(doc.view, start, end)
        decoder.id_offsets, decoder.locations = {}, {}
        root = ET.Element('cache')
        decoder.fields(root)
        assert decoder.pos == end
        signatures = []
        for obj in root.findall("list[@name='SignatureEvent']/obj"):
            fields = {c.get('name'): c.get('value') for c in obj}
            signatures.append((int(obj.get('ID')), int(fields['Position']), int(fields['Numerator']),
                               int(fields['Denominator']), int(fields['Bar']), float(fields['Start'])))
        return ids, signatures


def run(cli, source, oracle, work):
    work.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=work, prefix='clock-point-'))
    seed = folder / ('input' + source.suffix)
    shutil.copyfile(source, seed)
    command = [str(cli.resolve(strict=True))]
    base_hash = sha(source)
    summary = request(command, dict(op='summary', source=str(seed)))
    native = clock_tables(seed)
    before = editable_tables(native)
    ids, cache = attributes(seed)
    assert None not in ids and len(set(ids)) == len(ids)
    assert summary['counts']['tempo'] == len(ids) and summary['counts']['meter'] == len(cache)
    def write(name, src, fields):
        dest = folder / (name + seed.suffix)
        set_map(command, src, dest, fields)
        return dest
    noop = write('unchanged', seed, before)
    assert sha(noop) == base_hash
    result = write('verified-retime', seed, editable_tables(clock_tables(oracle)))
    assert result.read_bytes() == oracle.read_bytes()
    target_ids, target_cache = attributes(result)
    assert ids == target_ids and [r[0] for r in cache] == [r[0] for r in target_cache]
    first, second = before['tempos'][:2]
    inserted_tick = (first['tick'] + second['tick']) / 2
    expanded = write('insert-point', seed, {'tempos': [first, dict(tick=inserted_tick, bpm=89), *before['tempos'][1:]]})
    shifted, preserved_cache = attributes(expanded)
    assert shifted == [ids[0], None, *ids[1:]] and preserved_cache == cache
    restored = write('remove-point', expanded, {'tempos': before['tempos']})
    assert sha(restored) == base_hash
    split = [dict(first), dict(tick=inserted_tick / 2, bpm=89, source_tick=None),
             dict(second, tick=inserted_tick, source_tick=second['tick']), *before['tempos'][2:]]
    moved = write('move-and-insert', seed, {'tempos': split})
    assert attributes(moved) == ([ids[0], None, *ids[1:]], cache)
    bad = folder / ('invalid' + seed.suffix)
    ambiguous = [*split[:1], dict(split[1], source_tick=second['tick']), *split[2:]]
    reply = request(command, dict(op='set_tempo_map', source=str(seed), source_sha256=base_hash,
                    destination=str(bad), tempos=ambiguous), success=False)
    assert 'same saved point' in reply['error'] and not bad.exists()
    last = before['meters'][-1]
    change = 3 if last['numerator'] != 3 else 4
    scalar = folder / ('meter-apply' + seed.suffix)
    request(command, dict(op='apply', source=str(seed), destination=str(scalar), source_sha256=base_hash,
                          changes=[dict(id=f'meter/0/{len(cache)-1}', parameter='numerator',
                                        expect=last['numerator'], value=change)]))
    after_ids, after_cache = attributes(scalar)
    assert after_ids == ids and after_cache[:-1] == cache[:-1]
    assert after_cache[-1] == (*cache[-1][:2], change, *cache[-1][3:])
    assert clock_tables(scalar)[1][-1][1] == change
    assert sha(seed) == sha(source) == base_hash
    return dict(version=summary['version'], records=summary['counts'], tempo_ids=len(ids),
                metronome_events=len(cache), output=str(result), sha256=sha(result),
                oracle_byte_identical=True, insert_remove_byte_identical=True, retained_ids_on_retime=True,
                scalar_meter_cache_updated=True, checked_invalid_source_tick=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('cli', 'source', 'oracle', 'work'):
        parser.add_argument('--' + name, type=Path, required=True)
    print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False, indent=2))
