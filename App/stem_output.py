"""Publish completed stem folders without replacing an earlier separation."""
from concurrent.futures import CancelledError
import os
from pathlib import Path
import sys


def check_cancelled(event):
    if event is not None and event.is_set():
        raise CancelledError()


def _rename_new(source, target):
    if os.name == 'nt':
        os.rename(source, target)
        return
    # A POSIX rename can replace an existing empty directory. Request no-replace
    # from the kernel so concurrent exports and unrelated empty folders are safe.
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    src, dest = os.fsencode(source), os.fsencode(target)
    if sys.platform == 'darwin':
        result = libc.renamex_np(src, dest, 4)  # RENAME_EXCL
    elif hasattr(libc, 'renameat2'):
        result = libc.renameat2(-100, src, -100, dest, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError('Atomic directory publication is unavailable on this filesystem')
    if result:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))


def publish(staged, source, output_parent=None, cancel=None):
    source = Path(source)
    parent = Path(output_parent) if output_parent is not None else source.parent
    index = 1
    while True:
        check_cancelled(cancel)
        name = source.stem if index == 1 else f'{source.stem} ({index})'
        target = parent / name
        if not os.path.lexists(target):
            try:
                _rename_new(staged, target)
                return target
            except OSError:
                if not os.path.lexists(target):
                    raise
        index += 1
