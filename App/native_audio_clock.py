"""Preserve absolute clip starts when writing a measured native step clock.

Coordinates refer to the ORIGINAL graph. Assemble all target starts together,
then independently reindex the staged file before publishing anything.
"""
from bisect import bisect_right
import math
import struct

from native_events import need


def project_rate(a):
    _, root, end, _ = a.archive.obj(0, len(a.view))
    _, _, _, at = a.archive.obj(root, end)
    kind, start, stop, _ = a.archive.obj(at, end)
    if kind != 'PArrangeSetup' or start + 52 > stop:
        return None
    rate, = struct.unpack_from('>f', a.view, start + 48)
    return rate if math.isfinite(rate) and 1000 <= rate <= 768000 else None


def plan_audio(a, graph, original, clock):
    """Edit only the 8-byte position of each supported beat-based audio event."""
    need(original.clock and clock, 'Audio protection needs a readable fixed or step clock. Check tempo curves first.')
    times = [p[1] for p in clock]
    need(all(x < y for x, y in zip(times, times[1:])), 'Tempo points have indistinguishable times')
    targets = {}
    seen = set()
    for i, (kind, name, s, e, attrs, end, _) in enumerate(a.track_rows()):
        if kind != 'MAudioTrackEvent':
            continue
        tid = f't{i}'
        label = f'{tid} ({name})'
        _, origin, extent, _ = a.geometry(s, e)
        need(origin == 0 and attrs is not None, label + ': unsupported track origin. Inspect a linear-time copy.')
        prev = -math.inf
        for j, (cls, b, z, mode, unit) in enumerate(a.events(attrs, end)):
            rid = f'{tid}/e{j}'
            where = f'{rid} ({name})'
            row = original.rows.get(rid)
            need(cls == 'MAudioEvent' and row and row.kind == 'audio' and mode in (0, 1),
                 f'{where}: cannot protect {cls}. Check gaps or use an ungrouped linear-time copy.')
            need(b not in seen, where + ': shared audio event. Make the events independent before changing tempo.')
            seen.add(b)
            need(row.second is not None and math.isfinite(row.second), where + ': missing original seconds')
            _, pos, _, _ = a.geometry(b, z)
            if mode == 1:
                targets[rid] = ('seconds', pos * unit)
                continue
            p, sec, tick, _ = clock[max(0, bisect_right(times, row.second)-1)]
            target = tick + (row.second - sec) * original.ppq / p
            need(math.isfinite(target) and 0 <= target <= extent and target >= prev,
                 f'{where}: target {target} ticks exceeds the ordered track range [{max(0,prev)}, {extent}]. '
                 'Check the project extent or switch this track to linear time on a copy.')
            prev = target
            targets[rid] = ('tick', target)
            if target != pos:
                graph.replace_range(b+2, b+10, [struct.pack('>d', target)])
    need(targets.keys() == {k for k,v in original.rows.items() if v.kind == 'audio'},
         'Audio inventory incomplete. Check the project gaps before changing tempo.')
    return targets


def audio_timing(before, after, rate, targets=None):
    protected = targets is not None
    tol = 1.0 / rate if rate else 1e-7
    musical = linear = changed = checked = 0
    worst, worst_id = 0., None
    moved, unknown = [], []
    audio_tracks = {r.id for r in before.rows.values()
                    if r.kind == 'track' and r.values.get('class_name') == 'MAudioTrackEvent'}
    for gap in before.gaps:
        if gap.split(' ',1)[0].split('/',1)[0] in audio_tracks and '/channel' not in gap and '/automation' not in gap:
            unknown.append(gap.split(' ',1)[0])
    for rid, row in before.rows.items():
        if row.kind != 'audio':
            continue
        new = after.rows[rid]
        if protected:
            domain, target = targets[rid]
            actual = new.tick if domain == 'tick' else new.second
            need(actual == target, f'{rid} ({row.track}): protected position readback failed')
            musical += domain == 'tick'
            linear += domain == 'seconds'
        elif 'start_tick' in row.values:
            musical += 1
        elif 'start_seconds' in row.values:
            linear += 1
        else:
            unknown.append(rid)
        if row.second is None or new.second is None:
            unknown.append(rid)
            continue
        changed += row.tick != new.tick and 'start_tick' in row.values
        checked += 1
        drift = abs(new.second - row.second)
        need(math.isfinite(drift), rid + ': non-finite audio position')
        if drift > worst:
            worst, worst_id = drift, rid
        if drift > tol:
            moved.append(rid)
    if protected:
        need(not unknown and not moved and checked == len(targets),
             f'Audio timing check failed at {(moved or unknown or [worst_id])[:8]}, max error {worst} seconds')
    return dict(preserve_audio_absolute_seconds=protected, sample_rate=rate, tolerance_seconds=tol,
                checked_events=checked, musical_events=musical, linear_events=linear,
                retimed_start_ticks=changed, max_error_seconds=worst, worst_event_id=worst_id,
                moved_count=len(moved), moved_ids=moved[:100], unchecked_ids=unknown[:100],
                positions_verified=not unknown and not moved and checked > 0,
                scope='saved_audio_starts_only', host_playback_verified=False, beat_grid_verified=False)
