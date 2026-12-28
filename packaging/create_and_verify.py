"""Create a new 4/4 MIDI project and read it back. No DAW, GUI or MIDI port required."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
INDEX = json.loads((HERE / 'Agent接口索引.json').read_bytes())


def require(test, message):
    if not test:
        raise ValueError(message)


def backend(cli, logic):
    if cli:
        p = Path(cli).expanduser().resolve(strict=True)
        require(p.is_file(), 'Pass the path to QQ Daddy CLI, not a folder.')
        return [str(p)]
    if logic:
        return [sys.executable, str(HERE / 'QQ Daddy Logic.pyz')]
    candidates = []
    if os.environ.get('QQ_DADDY_CLI'):
        candidates.append(Path(os.environ['QQ_DADDY_CLI']))
    if sys.platform == 'darwin':
        candidates.append(Path.home() / 'Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI')
        candidates.append(Path('/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI'))
    if os.name == 'nt':
        import winreg
        app = INDEX['product']
        uid = '00482BD6-5A84-41EB-9E51-BA5A42770837' if app.endswith('Lite') else '82903194-D52C-4127-ACA4-CC925EC33C11'
        key = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{' + uid + '}_is1'
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as h:
                        folder = winreg.QueryValueEx(h, 'InstallLocation')[0]
                    if folder:
                        candidates.append(Path(folder) / 'QQ Daddy CLI.exe')
                except OSError:
                    pass
        for base in ('D:/Program Files', os.environ.get('ProgramFiles', 'C:/Program Files')):
            candidates.append(Path(base) / app / 'QQ Daddy CLI.exe')
    for path in candidates:
        if path.is_absolute() and path.is_file():
            return [str(path)]
    raise ValueError('CPR/NPR requires QQ Daddy. Locate the installed QQ Daddy CLI and supply --cli with its absolute path.')


def require_version(version):
    require(version == INDEX['version'],
            'Use the matching CLI and Agent ZIP. Detected CLI ' + str(version or 'unknown') +
            '. This ZIP requires ' + INDEX['product'] + ' ' + INDEX['version'] +
            '. Pass --cli with the matching executable path. No MIDI Remote setup is needed.')


def call(command, **request):
    proc = subprocess.run([*command, '--project-api', '-'], input=json.dumps(request).encode(),
                          capture_output=True, timeout=(180 + request["seconds"] + request.get("track_start",0)
                          if request.get("op")=="instrument.audition" else 120))
    if proc.returncode or (len(proc.stdout) < 4096 and b'Unknown operation' in proc.stdout):
        # Old CLIs may reject a new operation without identifying themselves.
        # On that specific error only, query version via a project-free, read-only request.
        try:
            rejected = json.loads(proc.stdout)
        except (ValueError, UnicodeError):
            rejected = None
        if (isinstance(rejected, dict) and rejected.get('error') == 'Unknown operation'
                and request.get('op') != 'instrument.help' and len(command) == 1):
            try:
                probe = subprocess.run([*command, '--project-api', '-'],
                                       input=b'{"op":"instrument.help"}',
                                       capture_output=True, timeout=10)
                details = json.loads(probe.stdout) if not probe.returncode else None
            except (OSError, ValueError, subprocess.TimeoutExpired):
                details = None
            if isinstance(details, dict) and details.get('version'):
                require_version(details['version'])
        if proc.returncode:
            raise RuntimeError((proc.stdout or proc.stderr).decode('utf-8', 'replace')[:1200])
    result = json.loads(proc.stdout)
    require(not result.get('error'), str(result.get('error')))
    require_version(result.get('version'))
    return result


def number(n):
    return type(n) in (int, float) and math.isfinite(n)


def create(score, destination, cli):
    path = Path(destination).expanduser().absolute()
    ext = path.suffix.lower()
    require(ext in ('.logicx', '.cpr', '.npr', '.flp'), 'Output must end in .cpr, .npr, .flp or .logicx')
    require(not os.path.lexists(path), 'Output already exists. Choose a new name.')
    require(path.parent.is_dir(), 'Create the destination directory first.')
    fl = ext == '.flp'
    logic = ext == '.logicx'
    ticks = fl or logic
    command = backend(cli, logic)
    doc = json.loads(Path(score).read_bytes())
    require(set(doc) == {'bpm', 'tracks'}, 'Use score.json with bpm and tracks only.')
    bpm = doc['bpm']
    require(number(bpm) and bpm > 0 and type(doc['tracks']) is list and doc['tracks'], 'Check bpm and tracks.')
    ppq = 960 if ticks else 480
    seen, tracks, expected = set(), [], []
    for row in doc['tracks']:
        require(set(row) == {'name', 'notes'}, 'Each track needs name and notes.')
        name = row['name']
        require(isinstance(name, str) and name.strip() and name.strip() == name and name not in seen,
                'Use unique nonempty names without leading or trailing spaces.')
        require(not logic or (name.isascii() and name.isprintable() and len(name) <= 31),
                'Use short ASCII track names for Logic, for example Keys or Bass.')
        seen.add(name)
        require(type(row['notes']) is list and row['notes'], 'Each track needs at least one note.')
        notes = []
        for n in row['notes']:
            require(set(n) == {'beat', 'length', 'pitch', 'velocity'}, 'Check the four note keys against score.json.')
            beat, length, p, v = (n[k] for k in ('beat', 'length', 'pitch', 'velocity'))
            require(number(beat) and beat >= 0 and number(length) and length > 0 and type(p) is int and 0 <= p <= 127
                    and type(v) is int and 1 <= v <= 127, 'Invalid beat, length, pitch or velocity.')
            tick, span = round(beat*ppq), round(length*ppq)
            require(span > 0 and abs(beat*ppq-tick) < 1e-5 and abs(length*ppq-span) < 1e-5,
                    f'Use positions and lengths representable at {ppq} ticks per quarter note.')
            timing = dict(start_tick=tick, duration_ticks=span) if ticks else dict(start=beat*60/bpm, duration=length*60/bpm)
            notes.append(dict(pitch=p, velocity=v, **timing))
            expected.append((name, p, v, tick, span))
        tracks.append(dict(name=name, notes=notes) if ticks else dict(type='midi', name=name, notes=notes))
    if not ticks:
        call(command, op='instrument.help')
    made = call(command, op='fl.create' if fl else 'logic.create' if ticks else 'create_project',
                destination=str(path), bpm=bpm, tracks=tracks, **({} if ticks else {'meter': [4, 4]}))
    result = made['result']
    fingerprint = result['source_sha256' if ticks else 'sha256']

    def query(kind):
        offset = 0
        while True:
            data = call(command, op='query', source=str(path), kind=kind, limit=100, offset=offset)
            require(data['source_sha256'] == fingerprint and data['ppq'] == ppq, 'Unexpected fingerprint or timebase.')
            yield from data['items']
            more = data.get('next_offset')
            if more is None:
                break
            require(type(more) is int and more > offset, 'Invalid page offset.')
            offset = more

    actual = []
    for item in query('note'):
        v = item['values']
        start = v['position_ticks' if fl else 'start_tick']
        duration = v['duration_ticks'] if ticks else v['end_tick'] - start
        actual.append((item['track'], v['key' if fl else 'pitch'], v['velocity'], round(start), round(duration)))
    tempo = next(query('tempo'))['values']
    saved = tempo['fixed_bpm'] if tempo.get('mode') == 1 else tempo['bpm']
    require(sorted(actual) == sorted(expected) and math.isclose(saved, bpm, rel_tol=1e-6),
            'Readback mismatch. Keep this file for diagnosis and use a new name on retry.')
    print(json.dumps(dict(verified=True, destination=str(path), bpm=bpm, tracks_with_notes=len(seen),
                          notes=len(actual), ppq=ppq, source_sha256=fingerprint,
                          hash_scope=result.get('hash_scope', 'file'), host_open_tested=False,
                          backend=command[-1]), ensure_ascii=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('score', help='Input in the supplied score.json format')
    parser.add_argument('destination', help='New .cpr, .npr, .flp or .logicx path')
    parser.add_argument('--cli', help='Path to the installed QQ Daddy CLI')
    args = parser.parse_args()
    try:
        create(args.score, args.destination, args.cli)
    except Exception as exc:
        print(json.dumps({'verified': False, 'error': str(exc) or type(exc).__name__}), file=sys.stderr)
        sys.exit(1)
