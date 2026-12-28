"""Read a saved conductor and express its project quarters on an explicitly placed source clip."""
from collections import defaultdict
from bisect import bisect_right
from hashlib import sha256
import math
from pathlib import Path

from beat_grid import BeatGrid
from parameter_model import Index

CONDUCTOR_HELP = ('请从宿主导出含速度和拍号的 MIDI，再用作 tempo_source。'
                  ' / Export a conductor MIDI with tempo and time signatures and use it as tempo_source.')


def _native_conductor(path):
    from native_events import Arrangement
    from parameter_native import clocks

    index = Index()
    with Arrangement(path) as arrangement:
        # Read the clock objects directly. Plug-in state and offline audio are irrelevant here.
        clocks(arrangement, index, list(arrangement.track_rows()))
        index.sha = sha256(arrangement.mapping).hexdigest()
    if not index.clock:
        raise ValueError('当前原生速度曲线或多个速度域无法可靠换算。'
                         ' / Native tempo curve or multiple clocks cannot be mapped reliably. ' + CONDUCTOR_HELP)
    return index


def _time(req, name, default):
    value = req.get(name, default)
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError(f'Expected finite seconds for {name}')
    return float(value)


def _signatures(index, native):
    by_tick = defaultdict(dict)
    for r in index.rows.values():
        if r.kind != 'meter':
            continue
        domain = r.id.split('/')[1 if native else 0]
        by_tick[r.tick][domain] = (r.values['numerator'], r.values['denominator'])
    if native and not by_tick:
        raise ValueError('Native time signatures could not be read. ' + CONDUCTOR_HELP)
    changes = {0.: (4, 4)}  # SMF's defined initial time signature
    for tick in sorted(by_tick):
        meters = set(by_tick[tick].values())
        if len(meters) != 1:
            raise ValueError('Conflicting time signatures at the same tick. ' + CONDUCTOR_HELP)
        num, den = meters.pop()
        if not 1 <= num <= 255 or den not in (1, 2, 4, 8, 16, 32):
            raise ValueError(f'Unsupported time signature in this score: {num}/{den}')
        changes[tick / index.ppq] = (num, den)
    result = []
    bar = 1
    for beat, (num, den) in sorted(changes.items()):
        if result:
            prior = result[-1]
            bars = (beat - prior['beat']) * prior['denominator'] / (4 * prior['numerator'])
            # Match the ARA editor's displayed bar indexing; timing still uses the exact quarter.
            bar += math.floor(bars + .5)
        result.append(dict(beat=beat, numerator=num, denominator=den, bar=bar))
    return result


def _project_grid(index, native):
    if not native:
        # Same-track tempo events at a single tick have file order. Two conductors
        # giving different final tempos at that tick do not define one timeline.
        by_tick = defaultdict(dict)
        for r in index.rows.values():
            if r.kind == 'tempo':
                by_tick[r.tick][r.id.split('/')[0]] = r.values['bpm']
        if any(len(set(sources.values())) != 1 for sources in by_tick.values()):
            raise ValueError('Conflicting conductor tempos at the same MIDI tick.')
    points = {}
    for period, sec, tick, flag in index.clock:
        if flag or not all(map(math.isfinite, (period, sec, tick))) or period <= 0:
            raise ValueError('Unsupported tempo curve. ' + CONDUCTOR_HELP)
        points[tick] = (sec, period)
    if points.get(0, (None,))[0] != 0:
        raise ValueError('Missing project tempo at zero. ' + CONDUCTOR_HELP)
    anchors = []
    previous_period = None
    for tick, (second, period) in sorted(points.items()):
        if period != previous_period:
            anchors.append((tick / index.ppq, second))
        previous_period = period
    beat, second = anchors[-1]
    # The additional quarter defines the post-change slope even if the clip extends well past the table.
    anchors.append((beat + 1., second + previous_period))
    return BeatGrid(anchors)


def load_project_grid(req, duration):
    source = Path(req['tempo_source']).expanduser().resolve(strict=True)
    ext = source.suffix.lower()
    native = ext in ('.cpr', '.npr')
    if native:
        index = _native_conductor(source)
    elif ext in ('.mid', '.midi'):
        from parameter_midi import read
        index = read(source)
    else:
        raise ValueError('tempo_source must be a conductor MID, MIDI, CPR or NPR file.')
    grid = _project_grid(index, native)
    meters = _signatures(index, native)
    start = _time(req, 'source_offset_seconds', 0.)
    length = _time(req, 'region_duration_seconds', duration - start)
    placement = _time(req, 'project_start_seconds', 0.)
    project_length = _time(req, 'project_duration_seconds', length)
    if (not math.isfinite(duration) or duration <= 0 or start < 0 or length <= 0 or project_length <= 0
            or start + length > duration + 1.e-8):
        raise ValueError('Source region must be within the audio and source/project durations must be positive.')
    scale = project_length / length
    zero = placement - start * scale
    end = zero + duration * scale
    phase = grid.beat(zero)
    local = [(0., 0.)]
    for beat, second in zip(grid.beats[:-1], grid.seconds[:-1]):
        if zero < second < end:
            local.append((beat - phase, (second - zero) / scale))
    local.append((grid.beat(end) - phase, duration))
    local_grid = BeatGrid(local)
    active_meter = next((m for m in reversed(meters) if m['beat'] <= phase), meters[0])
    metadata = dict(origin='saved_project_conductor', tempo_source=str(source), source_sha256=index.sha,
                    source_start_s=start, source_duration_s=length, project_start_s=placement,
                    project_duration_s=project_length, quarter_at_source_zero=phase,
                    source_anchors=[{'beat': b, 'seconds': s} for b, s in local],
                    source_meter=[active_meter['numerator'], active_meter['denominator']],
                    tempo=[{'beat': b, 'seconds': s} for b, s in zip(grid.beats, grid.seconds)], signatures=meters)
    return dict(grid=grid, local_grid=local_grid, signatures=meters, metadata=metadata)


def grid_for_export(metadata):
    """ARA may describe its first known tempo well after zero or in pre-roll. A project MIDI starts at zero."""
    rows = metadata['tempo']
    seconds = [float(row['seconds']) for row in rows]
    beats = [float(row['beat']) for row in rows]
    if len(rows) < 2 or not all(map(math.isfinite, seconds + beats)):
        raise ValueError('Invalid ARA tempo anchors')
    if any(t <= s or b <= a for s, t, a, b in zip(seconds, seconds[1:], beats, beats[1:])):
        raise ValueError('Tempo anchors must increase in time and quarter notes')
    at = max(0, min(len(rows) - 2, bisect_right(seconds, 0.) - 1))
    slope = (beats[at + 1] - beats[at]) / (seconds[at + 1] - seconds[at])
    zero = beats[at] - seconds[at] * slope
    anchors = [(0., 0.)]
    for b, s in zip(beats[at + 1:], seconds[at + 1:]):
        if s > 0.:
            anchors.append((b - zero, s))
    if len(anchors) == 1:
        anchors.append((1., 1. / slope))
    grid = BeatGrid(anchors)
    meters = metadata['signatures']
    if not meters:
        raise ValueError('Missing project time signatures')
    active = max(0, bisect_right([m['beat'] for m in meters], zero) - 1)
    signatures = [dict(meters[active], beat=0.)]
    signatures.extend(dict(m, beat=m['beat'] - zero) for m in meters[active + 1:])
    adjusted = dict(metadata, quarter_at_source_zero=metadata['quarter_at_source_zero'] - zero,
                    tempo=[{'beat': b, 'seconds': s} for b, s in anchors], signatures=signatures)
    return grid, adjusted
