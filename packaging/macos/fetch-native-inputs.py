"""Restore commit-pinned SDK snapshots when Git smart HTTP is unavailable on a runner."""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import runpy
import shutil
import stat
import subprocess
import sys
import zipfile

here = Path(__file__).parent
# Private build store for the four public upstream snapshots. Their hashes are in Git.
source = 479970015
inputs = json.loads((here / 'native-inputs.json').read_bytes())


def unpack(target, key, raw):
    name, digest, size = inputs[key]
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('Wrong SDK digest: ' + name)
    dest = target / key if key in ('JUCE', 'ARA_SDK') else target / 'ARA_SDK' / key
    dest.mkdir(exist_ok=True)
    if any(dest.iterdir()):
        raise ValueError('Use an empty staging folder')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.comment.decode() != name[:-4].split('-')[-1]:
            raise ValueError('Wrong SDK revision')
        for item in z.infolist():
            path = PurePosixPath(item.filename)
            if path.is_absolute() or '..' in path.parts or path.parts[0] != name[:-4]:
                raise ValueError('Invalid SDK path')
            if item.is_dir():
                continue
            output = dest.joinpath(*path.parts[1:])
            output.parent.mkdir(parents=True, exist_ok=True)
            perm = item.external_attr >> 16
            if stat.S_ISLNK(perm):
                raise ValueError('Unexpected link in SDK snapshot')
            with z.open(item) as src, output.open('xb') as dst:
                shutil.copyfileobj(src, dst)
            if perm & 0o111:
                output.chmod(0o755)
    print('Verified SDK', name, flush=True)


def main(target):
    lib = runpy.run_path(str(here / 'return-package.py'))
    api = lib['api']
    if not json.loads(api.request(api.BASE))['private']:
        raise ValueError('Private repository required')
    api.RELEASE = source
    assets = lib['known_assets']()
    for key in ('JUCE', 'ARA_SDK', 'ARA_API', 'ARA_Library'):
        name, digest, size = inputs[key]
        entry = assets[name]
        lib['verified'](entry, digest, size)
        raw = api.download_asset(entry['url'], size, os.environ['GITHUB_TOKEN'])
        unpack(target, key, raw)
    # The existing native build expects a JUCE working directory.
    subprocess.run(['git', 'init', '-q', str(target / 'JUCE')], check=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
