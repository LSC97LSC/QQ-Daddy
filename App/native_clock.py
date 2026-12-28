"""Replace the effective tempo and signature maps in a saved CPR or NPR."""
import hashlib
import os
from pathlib import Path
import struct
from project_stage import open_stage

from convert_project import sha
from native_archive_graph import ArchiveGraph
from native_audio_clock import audio_timing, plan_audio, project_rate
from native_arrange import NATIVE, fix_relative_audio_paths
from native_clock_fields import rebuild_signature_cache, replace_clock_tables
from native_create import keys, path_value
from native_events import Arrangement, need
from parameter_model import number
from parameter_native import coordinates, read


def requested_table(request, name):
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


def active_clock(archive):
    tempo, meter = coordinates(archive, list(archive.track_rows()))
    need(len(tempo) == 1 and len(meter) == 1, 'Cannot identify a unique effective project clock')
    return next(iter(tempo.items())), next(iter(meter.items()))


def stored_table(archive, bounds, fmt):
    start, end = bounds
    count = archive.archive.uint(start, 4, end)
    stop = start + 4 + count * struct.calcsize(fmt)
    need(0 < count <= 1_000_000 and stop <= end, 'Invalid saved project clock table')
    records = list(struct.iter_unpack(fmt, archive.view[start+4:stop]))
    return records, stop


def verify_other_events(before, after, targets=None):
    def content(index):
        return {k: row for k, row in index.rows.items() if row.kind not in ('tempo', 'meter')}

    original, saved = content(before), content(after)
    need(original.keys() == saved.keys(), 'Tracks or events changed during the clock edit')
    for key, row in original.items():
        check = saved[key]
        if targets is not None and row.kind == 'audio':
            domain, pos = targets[key]
            expected = dict(row.values)
            if domain == 'tick' and 'start_tick' in expected:
                expected['start_tick'] = pos
            need((row.track, row.kind, expected) == (check.track, check.kind, check.values),
                 f'{key} ({row.track}): unexpected clip data or time base change')
            continue
        need((row.track, row.kind, row.values) == (check.track, check.kind, check.values),
             'Non-clock data changed: ' + key)
        # Musical tracks retain ticks. Linear tracks retain physical time.
        need(row.tick == check.tick or row.second == check.second,
             'Both musical time and absolute time changed: ' + key)
    return len(original)


def write_clock(request):
    keys(request, 'op source destination source_sha256 tempos meters preserve_audio_absolute_seconds anchors')
    preserve = request.get('preserve_audio_absolute_seconds', False)
    need(type(preserve) is bool, 'preserve_audio_absolute_seconds must be true or false')
    if 'anchors' in request:
        from tempo_analysis import anchor_tempos
        need('tempos' not in request, 'Supply anchors or tempos, not both')
        request = dict(request, tempos=anchor_tempos(request['anchors']))
    source = path_value(request.get('source'), NATIVE)
    dest = path_value(request.get('destination'), NATIVE)
    need(source.suffix.lower() == dest.suffix.lower(), 'Keep the original CPR or NPR extension')
    if dest.exists():
        raise FileExistsError('Choose a new destination: ' + str(dest))
    tempos = requested_table(request, 'tempos')
    meters = requested_table(request, 'meters')
    need(tempos is not None or meters is not None, 'Supply tempos, meters, or both')
    original = read(source)
    need(request.get('source_sha256') == original.sha, 'Source SHA-256 mismatch. Read the current project again.')
    temp = None
    try:
        with Arrangement(source) as archive:
            need(hashlib.sha256(archive.mapping).hexdigest() == original.sha, 'Source changed during inspection')
            before_tempo, before_meter = active_clock(archive)
            old_tempos, footer = stored_table(archive, before_tempo, '>fddH')
            old_meters, _ = stored_table(archive, before_meter, '>IHHII')
            fixed_bpm, old_mode = struct.unpack_from('>fH', archive.view, footer)
            graph = ArchiveGraph(archive)
            rate = project_rate(archive)
            if preserve:
                need(rate, 'Cannot determine project sample rate for absolute time protection')
            targets = plan_audio(archive, graph, original, tempos or original.clock) if preserve else None
            replace_clock_tables(graph, before_tempo[0], before_meter[0], tempos, meters, request)
            if source.parent != dest.parent:
                fix_relative_audio_paths(archive, graph, dest, graph.data)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open_stage(dest, '.qq-clock-') as staged:
                temp = Path(staged.name)
                archive.write_arrangement(staged, graph.render())
                staged.flush()
                os.fsync(staged.fileno())
        with Arrangement(temp) as check:
            written_graph = ArchiveGraph(check)
            from native_processing import verify_saved
            verify_saved(graph, written_graph)
            after_tempo, after_meter = active_clock(check)
            new_tempos, footer = stored_table(check, after_tempo, '>fddH')
            new_meters, _ = stored_table(check, after_meter, '>IHHII')
            mode = 0 if tempos is not None else old_mode
            need(struct.unpack_from('>fH', check.view, footer) == (fixed_bpm, mode), 'Tempo mode readback differs')
            need(new_tempos == (old_tempos if tempos is None else tempos), 'Tempo map readback differs')
            if tempos is not None:
                layout = written_graph.clock_fields[after_tempo[0]]
                if graph.versions['MTempoTrackEvent']==2:
                    need(written_graph.width==4 and written_graph.versions['MTempoTrackEvent']==2
                         and layout['trailer']==layout['end'] and layout['count']==len(tempos),
                         'Cubase 12 tempo table or footer changed unexpectedly')
                else:
                    need(layout.get('point_count', (layout['end'] - layout['trailer']) // 4) == len(tempos),
                         'Per-event tempo data does not match the new event count')
            if meters is None:
                need(new_meters == old_meters, 'Untouched signature map changed')
            else:
                need([row[:3] for row in new_meters] == meters, 'Signature map readback differs')
                slot = written_graph.clock_fields[after_meter[0]].get('cache_slot')
                if slot is not None:
                    kind, begin, end, past = check.archive.obj(slot[0], after_meter[1])
                    need(kind == 'FAttributes' and past == slot[1], 'Invalid signature cache')
                    cache = written_graph.data[begin:end]
                    need(rebuild_signature_cache(cache, meters) == cache, 'Metronome signature data differs')
        saved = read(temp)
        checked = verify_other_events(original, saved, targets)
        timing = audio_timing(original, saved, rate, targets)
        warnings = []
        if timing['moved_count'] or timing['unchecked_ids']:
            warnings.append('Audio positions changed or were not verified. To keep seconds, restart from the original '
                            'with preserve_audio_absolute_seconds=true. Check audio_timing before delivery.')
        need(sha(source) == original.sha, 'Source changed before publishing the clock edit')
        if os.name == 'nt':
            os.rename(temp, dest)  # Never replaces an existing file on Windows.
        else:
            os.link(temp, dest)
        return dict(write_mode='set_tempo_map', source_sha256=original.sha, output_sha256=saved.sha,
                    destination=str(dest), ppq=480, tempo_points=len(new_tempos), meter_points=len(new_meters),
                    checked_nonclock_records=checked, audio_timing=timing, warnings=warnings)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
