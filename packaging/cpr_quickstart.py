"""Safe CPR/NPR quick start. A supplied project is read-only. --demo uses new files only."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from create_and_verify import INDEX, backend, call, require


def digest(path):
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def inspect(command, path):
    path = path.expanduser().resolve(strict=True)
    require(path.suffix.lower() in ('.cpr', '.npr') and path.is_file(), 'Choose a saved CPR or NPR.')
    summary = call(command, op='summary', source=str(path))
    tree = call(command, op='track_tree', source=str(path))
    require(summary['source_sha256'] == tree['source_sha256'] == digest(path), 'Project changed. Read it again.')
    return dict(path=str(path), summary=summary, tracks=tree['tracks'], read_only=True)


def demo(command, directory):
    directory = directory.expanduser().resolve()
    directory.mkdir(exist_ok=False)
    original, renamed, edited = (directory / n for n in ('01.cpr', '02.cpr', '03.cpr'))
    def step(number, **q):
        # Save only requests for this synthetic demo. Never log personal projects.
        (directory / ('request-%02d.json' % number)).write_text(
            json.dumps(q, ensure_ascii=False, indent=2), encoding='utf-8')
        return call(command, **q)
    sample = [dict(start=i/8, channel=3, controller=n, value=70+i)
              for i,n in enumerate((1,11,58,64))]
    step(1, op='create_project', destination=str(original), bpm=120, tracks=[
        dict(type='audio', name='Demo'),
        dict(type='midi', name='Demo', notes=[dict(start=.1, duration=1., pitch=60, channel=3)], cc=sample)])
    tree = step(2, op='track_tree', source=str(original))
    require([r['name'] for r in tree['tracks']] == ['Demo', 'Demo'], 'Check starting tracks.')
    target, = [r for r in tree['tracks'] if r['type'] == 'midi']
    rename = step(3, op='rename_tracks', source=str(original), source_sha256=tree['source_sha256'],
                  destination=str(renamed), changes=[dict(id=target['id'], expect=target['name'], name='控制示例')])['result']
    require(rename['verified'] and rename['renamed'] == 1, 'Rename failed.')
    notes = step(4, op='query', source=str(renamed), kind='note')
    require(len(notes['items']) == 1 and notes['items'][0]['track'] == '控制示例', 'Unexpected note location.')
    part = notes['items'][0]['id'].rsplit('/', 1)[0]
    insert = step(5, op='add_cc', source=str(renamed), source_sha256=notes['source_sha256'],
                  destination=str(edited), part_id=part,
                  cc=[dict(start_tick=480, controller=11, channel=3, value=96)])['result']
    require(insert['added_cc'] == 1, 'Expected one inserted event.')
    read = step(6, op='query', source=str(edited), kind='cc')
    check = inspect(command, edited)
    require([r['name'] for r in check['tracks']] == ['Demo', '控制示例'], 'Wrong track was renamed.')
    require(check['summary']['counts']['note'] == 1 and check['summary']['counts']['cc'] == 5, 'Wrong event count.')
    expected = [(i*120, 3, n, 70+i) for i,n in enumerate((1,11,58,64))] + [(480,3,11,96)]
    observed = [tuple(r['values'][k] for k in ('start_tick','channel','controller','value')) for r in read['items']]
    require(expected == observed and all(r['track']=='控制示例' for r in read['items']), 'CC data changed.')
    require(digest(original) == tree['source_sha256'] and digest(renamed) == rename['sha256'] == notes['source_sha256']
            and digest(edited) == insert['sha256'] == read['source_sha256'], 'Unexpected file change.')
    return dict(verified=True, version=INDEX['version'], host_playback_verified=False, source_unchanged=True,
                renamed=1, notes=1, cc=5, path=str(edited), sha256=insert['sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument('--source', type=Path, help='Read only. Show summary, fingerprint and track hierarchy.')
    task.add_argument('--demo', type=Path, help='New folder. Creates synthetic fixtures and six reproducible requests.')
    parser.add_argument('--cli', help='Full path to the matching QQ Daddy CLI.')
    args = parser.parse_args()
    try:
        command = backend(args.cli, False)
        result = inspect(command, args.source) if args.source else demo(command, args.demo)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as exc:
        print('Offline check stopped: ' + str(exc), file=sys.stderr)
        sys.exit(1)

