"""Build an update from verified public program packages. No stem data is fetched."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess as sp
import sys
import tempfile
import zipfile
import time

import body_update as body
from check_minimum import TARGET, verify_launcher
from universal_zip import filenames, roles

ROOT = body.ROOT
HERE = Path(__file__).resolve().parent
VER = body.VER
BASE = '1.5.44'
LOCK = {'lite':'10b7e6bb7f2b86ba63517ea732774e59189d2abaad5a6d4bafcec8399e456416',
        'full':'c825196a574cb959ff3195c054b7689c865aa4f9e768343c8a5c55bb6f5d8156'}
ARCHES = ['arm64', 'x86_64']


def run(*cmd, **kw):
    sp.run([str(x) for x in cmd], check=True, **kw)


def signature(path):
    run('codesign', '--verify', '--deep', '--strict', '--all-architectures', path)


def fetch(parent, edition):
    name = filenames[edition].replace(VER, BASE)
    old = parent / name
    run('curl', '-fsSL', '--retry', '4', '-o', old,
        f'https://github.com/Qing-Audio/QQ-Daddy/releases/download/v{BASE}/{name}')
    assert body.sha(old) == LOCK[edition]
    run('ditto', '-x', '-k', old, parent)
    bundle = parent / (roles[edition]+'.app')
    signature(bundle)
    return bundle


def install_test(bundle, cpu, edition, inspector, previous):
    with tempfile.TemporaryDirectory(prefix='qq-install-test-') as d:
        base = Path(d)
        home = base / 'home'
        home.mkdir()
        (base / 'system').mkdir()
        pyenv = dict(os.environ, HOME=str(home), TMPDIR=str(base), PYTHONDONTWRITEBYTECODE='1')
        swift = HERE / 'UniversalInstaller.swift'
        old = base / 'previous.swift'
        old.write_bytes(swift.read_bytes().replace(VER.encode(), BASE.encode()))
        assert body.sha(old) == 'f12716185389ee29aa69697e5e7e216b6ad9be5ee1d200b7af6861c011643781'
        for source, shell in [(old, previous), (swift, bundle)]:
            test = base / source.stem
            run('xcrun', 'swiftc', '-swift-version', '5', '-target', cpu+'-apple-macosx'+TARGET,
                '-D', 'INSTALL_TEST', source, '-o', test)
            run('arch', '-'+cpu, test, base, shell, 'Audio', env=pyenv)
        app = base / 'Audio/QQ Daddy.app'
        plug = home / 'Library/Audio/Plug-Ins'
        vst, au = plug/'VST3/QQ Daddy.vst3', plug/'Components/QQ Daddy.component'
        for item in (app, vst, au):
            signature(item)
            props = plistlib.loads((item/'Contents/Info.plist').read_bytes())
            assert props['CFBundleShortVersionString'] == VER
        kit = '请把这个喂给agent.zip'
        assert body.sha(app/'Contents/Resources/Manuals'/kit) == body.sha(ROOT/'packaging/agent-kits'/edition/kit)
        cli = app/'Contents/MacOS/QQ Daddy CLI'
        py = app / 'Contents/Resources' / ('Runtime' if edition == 'lite' else 'Stem Engine') / 'bin/python3'
        info = json.loads(sp.check_output([cli, '--project-api', '-'], input=b'{"op":"instrument.help"}', env=pyenv))
        assert info['version'] == VER
        run('arch', '-'+cpu, inspector, vst, env=pyenv)
        run(py, '-B', ROOT/'packaging/check_logic_rate.py', '--cli', cli, env=pyenv)
        print('APP_AND_VST3_OK', cpu, edition, body.sha(vst/'Contents/MacOS/QQ Daddy'), flush=True)
        return body.sha(au/'Contents/MacOS/QQ Daddy')


def package(tmp, native, inspector, edition, result, validated):
    old = fetch(tmp, edition)
    shell = tmp/'built'/old.name
    run('ditto', old, shell)
    contents = shell/'Contents'
    resources = contents/'Resources'
    manifest = resources/'payload.json'
    entries = json.loads(manifest.read_bytes())
    plist = contents/'Info.plist'
    props = plistlib.loads(plist.read_bytes())
    assert props['CFBundleShortVersionString'] == BASE
    props.update(CFBundleShortVersionString=VER, CFBundleVersion=VER)
    plist.write_bytes(plistlib.dumps(props))
    for cpu in ARCHES:
        key = edition+'-'+cpu
        print('BUILD', key, flush=True)
        pkg = resources/'Data'/(key+'.qqdata')
        body.require(pkg, entries[key])
        with tempfile.TemporaryDirectory(dir=tmp) as scratch:
            dest = Path(scratch)
            body.stage(pkg, dest, edition, cpu)
            helpers = dest/'baseline/Payload'/body.RES/'product/instrument_host'
            env = dict(os.environ, QQ_BODY_ONLY='1', QQ_EDITION=edition,
                       QQ_BODY_HELPERS=str(helpers), RUNNER_TEMP=str(dest))
            run('arch', '-'+cpu, '/bin/bash', HERE/'personal-package.sh', cpu,
                dest, native, dest/'inputs', env=env)
            built, = (dest/'out').glob('*.pkg')
            entries[key] = dict(bytes=built.stat().st_size, sha256=body.sha(built))
            os.replace(built, pkg)
            body.require(pkg, entries[key])
        run('xcrun', 'swiftc', '-swift-version', '5', '-target', cpu+'-apple-macosx'+TARGET, '-O',
            HERE/'UniversalInstaller.swift', '-o', tmp/cpu)
    manifest.write_text(json.dumps(entries, sort_keys=True))
    launcher = contents/'MacOS/Setup'
    run('lipo', '-create', *(tmp/cpu for cpu in ARCHES), '-output', launcher)
    verify_launcher(launcher.read_bytes())
    run('codesign', '--force', '--sign', '-', shell)
    signature(shell)
    archive = result / filenames[edition]
    with zipfile.ZipFile(archive, 'x') as z:
        for f in sorted(shell.rglob('*')):
            if f.is_file():
                z.write(f, f.relative_to(shell.parent).as_posix(),
                        zipfile.ZIP_STORED if f.suffix == '.qqdata' else zipfile.ZIP_DEFLATED)
    run('ditto', '-x', '-k', archive, tmp/'final')
    final = tmp/'final'/old.name
    signature(final)
    for cpu in ARCHES:
        report = sp.check_output(['arch', '-'+cpu, final/'Contents/MacOS/Setup',
                                  '--check-compatibility'], text=True).strip()
        print(report, flush=True)
        assert report == f'QQ Daddy {VER} {edition} arm64 {TARGET}'
        au = install_test(final, cpu, edition, inspector, old)
        if au not in validated:
            # This check is allowed only on a fresh GitHub-hosted runner.
            dest = Path.home()/'Library/Audio/Plug-Ins/Components/QQ Daddy.component'
            assert not dest.exists() and not dest.is_symlink()
            dest.parent.mkdir(parents=True, exist_ok=True)
            run('ditto', native/'universal/QQ Daddy.component', dest)
            signature(dest)
            assert body.sha(dest/'Contents/MacOS/QQ Daddy') == au
            component = plistlib.loads((dest/'Contents/Info.plist').read_bytes())['AudioComponents'][0]
            codes = [component[x] for x in ('type','subtype','manufacturer')]
            for arch in ARCHES:
                for attempt in range(3):
                    try:
                        run('arch', '-'+arch, '/usr/bin/auval', '-v', *codes, timeout=150)
                        break
                    except sp.CalledProcessError:
                        if attempt == 2:
                            raise
                        time.sleep(5)
            validated.add(au)
    print('SEALED', archive.name, body.sha(archive), flush=True)


if __name__ == '__main__':
    if not __debug__ or os.getenv('RUNNER_ENVIRONMENT') != 'github-hosted' or sys.platform != 'darwin':
        raise SystemExit('Use a disposable GitHub-hosted Mac')
    for role, expected in [('lite','92c2951b73178b5e879d37457f3fe524ccdf980ed467997c1e2dd08e076e3818'),
                           ('full','aac44f81d9b4a8b7186f2ab19ec7e725a7e7708575ecadad94cf022605f90811')]:
        kit = ROOT/'packaging/agent-kits'/role/'请把这个喂给agent.zip'
        assert body.sha(kit) == expected
    result = Path(sys.argv[3])
    result.mkdir()
    checked = set()
    for name in ('lite', 'full'):
        with tempfile.TemporaryDirectory() as d:
            package(Path(d), Path(sys.argv[1]), Path(sys.argv[2]), name, result, checked)
    assert len(checked) == 1
    print('BOTH_EDITIONS_OK', VER)
