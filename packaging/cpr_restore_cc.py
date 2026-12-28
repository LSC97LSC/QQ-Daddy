"""Check or restore CC on explicit saved MIDI Parts. No host, network or live MIDI."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from create_and_verify import backend, call, require


def saved(path):
    path = path.expanduser().absolute()
    require(path.is_file() and not path.is_symlink() and not str(path).startswith(('//', '\\\\')),
            'Use regular local saved projects.')
    return path.resolve(strict=True)


def make_pairs(left, right, named, all_tracks):
    a = {r['track_id']: r for r in left}
    b = {r['track_id']: r for r in right}
    if all_tracks:
        other = {r['name']: r['track_id'] for r in right}
        require(len(other) == len(a) == len(b) and {r['name'] for r in left} == set(other),
                'Track names are ambiguous or do not match. Use explicit --pair TARGET_ID=REFERENCE_ID.')
        named = [t + '=' + other[row['name']] for t, row in a.items()]
    pairs = []
    for name in named:
        t, sep, r = name.partition('=')
        require(sep and t in a and r in b and a[t]['name'] == b[r]['name'],
                'Use --pair TARGET_ID=REFERENCE_ID with the same name on both sides.')
        pairs.append(dict(track_id=t, reference_track_id=r, expect_name=a[t]['name']))
    return pairs


def run(cmd, target, reference, pairs, all_tracks, channels, destination=None, expected=None,
        missing_only=False, part_pairs=None):
    a, b = saved(target), saved(reference)
    left, right = [call(cmd, op='midi_parts', source=str(p)) for p in [a, b]]
    req = dict(op='restore_midi_cc', source=str(a), reference=str(b),
               source_sha256=left['source_sha256'], reference_sha256=right['source_sha256'],
               restore_channels=channels, targets=choose_pairs(left['tracks'], right['tracks'], pairs, all_tracks, part_pairs))
    if missing_only:
        req['mode'] = 'missing_only'
    token = hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest()
    if expected is not None:
        require(expected == token, 'Sources, track IDs or options changed. Run the read-only check again.')
    check = call(cmd, action='check', **req)['result']
    require(not check['written'], 'Unexpected preflight output.')
    if not check['can_apply']:
        require(destination is None, 'Stop. Inspect the read-only report. ' + check['reason'])
        return check
    if destination is None:
        return dict(check, check_id=token)
    dest = destination.expanduser().absolute()
    require(expected == token and dest.parent.resolve() == a.parent and not dest.exists() and not dest.is_symlink(),
            'Use the previous check_id and an unused sibling path.')
    result = call(cmd, action='save', destination=str(dest), **req)['result']
    require(result['verified'] and result['written'] and result['inverse_arrangement_verified']
            and not result['track_output_changed'] and result['tracks'] == check['tracks'],
            'Saved event verification failed.')
    again = call(cmd, op='midi_parts', source=str(dest))
    require(again['source_sha256'] == result['sha256'], 'Output changed after verification.')
    for path, before in [(a, left), (b, right)]:
        require(call(cmd, op='midi_parts', source=str(path))['source_sha256'] == before['source_sha256'],
                'An input changed after the check. Do not deliver this copy.')
    return dict(result, destination=str(dest), inputs_unchanged=True)


def demo(cmd, d):
    call(cmd, op='midi_parts', source=str(Path(__file__).resolve().with_name('Melody.cpr')))
    d = d.expanduser().resolve()
    d.mkdir(exist_ok=False)
    a, b, dest = (d / n for n in ('Missing.cpr', 'Reference.cpr', 'Restored.cpr'))
    for path, ch in ((a, 1), (b, 16)):
        row = dict(type='midi', name='Test', notes=[dict(pitch=60, start=0, duration=.25,
                                                          channel=ch, velocity=65)])
        if path == b:
            row['cc'] = [dict(start=.125, channel=ch, value=63, controller=11)]
        call(cmd, op='create_project', destination=str(path), tracks=[row], bpm=120)
    check = run(cmd, a, b, [], True, True)
    r = run(cmd, a, b, [], True, True, dest, check['check_id'])
    ev, = call(cmd, op='query', source=str(dest), kind='cc')['items']
    require(r['added_cc'] == r['note_channels_changed'] == 1 and ev['values']['channel'] == 16
            and ev['values']['value'] == 63 and ev['tick'] == 120
            and r['tracks'][0]['output_check'] == 'fixed_override', 'Unexpected diagnostic result.')
    return r


def choose_pairs(left, right, named, all_tracks, part_pairs):
    if not part_pairs:
        return make_pairs(left, right, named, all_tracks)
    grouped = {}
    for token in part_pairs:
        a, sep, b = token.partition('=')
        ta, _, _ = a.partition('/')
        tb, _, _ = b.partition('/')
        require(sep and '/' in a and '/' in b, 'Use --part TARGET_ID/eN=REFERENCE_ID/eM.')
        key = ta + '=' + tb
        if key not in grouped:
            pair, = make_pairs(left, right, [key], False)
            grouped[key] = dict(pair, parts=[])
        grouped[key]['parts'].append(dict(part_id=a, reference_part_id=b))
    return list(grouped.values())


def demo_merge(cmd, d):
    """Split target vs. joined donor. Keep a local CC and an existing match."""
    call(cmd, op='midi_parts', source=str(Path(__file__).resolve().with_name('Melody.cpr')))
    d = d.expanduser().resolve()
    d.mkdir(exist_ok=False)
    def create(name):
        p = d / name
        call(cmd, op='create_project', destination=str(p), tracks=[dict(name='Test', type='midi')], bpm=120)
        return p

    def add(src, label, start, length, ticks, points):
        dest = d / label
        listing = call(cmd, op='midi_parts', source=str(src))
        tr, = listing['tracks']
        call(cmd, op='edit_midi_parts', action='create', source=str(src),
             source_sha256=listing['source_sha256'], destination=str(dest),
             track_id=tr['track_id'], expect_name=tr['name'], name='Test',
             start_tick=start, length_ticks=length,
             notes=[dict(start_tick=t, duration_ticks=60, pitch=60, velocity=65, channel=1) for t in ticks],
             cc=[dict(start_tick=t, controller=c, value=v, channel=1) for t,c,v in points])
        return dest
    local = (0, 7, 90)
    common = (120, 11, 67)
    missing = [(60, 1, 15), (1920, 11, 88), (2160, 64, 0)]
    first = add(create('Empty.cpr'), 'First.cpr', 0, 1920, [60], [local, common])
    a = add(first, 'Target.cpr', 1920, 1920, [2000], [])
    b = add(create('EmptyRef.cpr'), 'Reference.cpr', 0, 3840, [60, 2000], [common] + missing)
    dest = d / 'Merged.cpr'
    check = run(cmd, a, b, [], True, False, missing_only=True)
    result = run(cmd, a, b, [], True, False, dest, check['check_id'], missing_only=True)
    repeat = run(cmd, dest, b, [], True, False, missing_only=True)
    points = call(cmd, op='query', source=str(dest), kind='cc')['items']
    actual = sorted((x['tick'], x['values']['controller'], x['values']['value']) for x in points)
    require(result['added_cc'] == 3 and result['existing_cc'] == 2 and result['changed_parts'] == 2
            and actual == sorted([local, common] + missing) and not repeat['can_apply']
            and repeat['reason'] == 'nothing_missing' and not repeat['written'],
            'Unexpected merge or repeat-check result.')
    return dict(result, repeat_check=repeat['reason'], total_cc=len(points))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli')
    demos = parser.add_mutually_exclusive_group()
    demos.add_argument('--demo', type=Path, help='Strict recovery on a synthetic single Part')
    demos.add_argument('--demo-merge', type=Path, help='Recover missing CC in two synthetic Parts')
    parser.add_argument('--target', type=Path, help='Saved CPR/NPR missing CC')
    parser.add_argument('--reference', type=Path, help='Separate CPR/NPR with known-good notes and CC')
    g = parser.add_mutually_exclusive_group()
    g.add_argument('--pair', action='append', help='Target ID=reference ID. Repeat for each exact pair.')
    g.add_argument('--all-matching', action='store_true', help='Require an exact unique name match on every track')
    g.add_argument('--part', action='append', help='Limit to a Part pair, e.g. t2/e1=t4/e0. Repeat to add pairs.')
    parser.add_argument('--missing-only', action='store_true', help='Merge absent points only, including multiple Parts.')
    parser.add_argument('--restore-channels', action='store_true', help='Also restore individual note channels')
    parser.add_argument('--save-as', type=Path, help='New sibling file. Omit for read-only checks.')
    parser.add_argument('--check-id', help='Copy this from a previous check of the same inputs')
    args = parser.parse_args()
    if args.demo or args.demo_merge:
        require(not any([args.target, args.reference, args.pair, args.all_matching, args.part, args.missing_only,
                         args.restore_channels, args.save_as, args.check_id]), 'Keep --demo separate.')
        if args.demo_merge:
            return demo_merge(backend(args.cli, False), args.demo_merge)
        return demo(backend(args.cli, False), args.demo)
    require(not args.part or args.missing_only, '--part needs --missing-only.')
    require(args.target and args.reference and (args.pair or args.all_matching or args.part),
            'Specify --target, --reference and --pair, --all-matching or --part.')
    require((args.save_as is None) == (args.check_id is None), 'Use --save-as and --check-id together.')
    return run(backend(args.cli, False), args.target, args.reference, args.pair, args.all_matching,
               args.restore_channels, args.save_as, args.check_id, args.missing_only, args.part)


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=True, indent=2))
    except Exception as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
