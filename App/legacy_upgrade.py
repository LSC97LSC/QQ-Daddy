"""Retire known files from the former portable installation after MSI has committed."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile


def digest(file):
    h = hashlib.sha256()
    with file.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def redirected(path):
    return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0)
                                     & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def retire_known_files(root, manifest):
    if not root.exists():
        return 0
    if any(redirected(p) for p in (root, *root.parents)):
        raise OSError('Old installation path is redirected. No files were changed.')
    executable = root / 'ACE-DAW-Transfer.exe'
    if not executable.exists():
        return 0
    if redirected(executable) or digest(executable) not in manifest[executable.name]:
        raise OSError('Unknown portable ACE-DAW build. Its files were preserved.')
    matches = []
    for name, hashes in manifest.items():
        rel = Path(name)
        if rel.is_absolute() or rel.drive or '..' in rel.parts:
            raise ValueError('Invalid legacy manifest path')
        path = root / rel
        if not path.is_file():
            continue
        if any(redirected(p) for p in (path, *[d for d in path.parents if d.is_relative_to(root)])):
            continue
        if digest(path) in hashes:
            matches.append(path)
    # Stage confirmed files by same-volume rename. Restore them if a running app
    # or a locked dependency prevents retiring the complete set.
    stage = Path(tempfile.mkdtemp(prefix='.QQ-AI-Daddy-upgrade-',dir=root.parent))
    moved = []
    try:
        for old in matches:
            saved = stage / old.relative_to(root)
            saved.parent.mkdir(parents=True,exist_ok=True)
            old.rename(saved)
            moved.append((old,saved))
    except BaseException:
        for old,saved in reversed(moved):
            saved.rename(old)
        raise
    finally:
        if len(moved) == len(matches):
            for _,saved in moved:
                saved.unlink()
        for folder in sorted((p for p in stage.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):
            folder.rmdir()
        stage.rmdir()
    folders = {d for old in matches for d in old.parents if d.is_relative_to(root)}
    for folder in sorted(folders,key=lambda p:len(p.parts),reverse=True):
        try:
            folder.rmdir()
        except OSError:
            if not folder.is_dir() or not any(folder.iterdir()):
                raise
    return len(matches)


def finish_install():
    here = Path(sys.executable).resolve()
    if not (getattr(sys,'frozen',False) and os.name == 'nt' and
            here.name == 'QQ Daddy CLI.exe' and (here.parent/'QQ Daddy.exe').is_file()):
        raise RuntimeError('Run this action from the installed QQ Daddy package.')
    manifest = json.loads((Path(__file__).parent/'legacy-1.4.11-files.json').read_text(encoding='utf8'))
    retire_known_files(Path(r'D:\Program Files\ACE-DAW-Transfer'),manifest)
    return 0
