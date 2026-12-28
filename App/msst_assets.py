"""Pinned MSST assets. Download the selected checkpoint once, alongside song models."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
import urllib.request
from concurrent.futures import CancelledError
from contextlib import contextmanager

CONFIGS = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'Models' / 'MSST'
ASSETS = json.loads((CONFIGS / 'catalog.json').read_text(encoding='utf-8'))


def check(event):
    if event is not None and event.is_set():
        raise CancelledError()


@contextmanager
def file_lock(path, cancel):
    with path.open('a+b') as lock:
        if lock.tell() == 0:
            lock.write(b'0')
            lock.flush()
        if os.name == 'nt':
            import msvcrt
        else:
            import fcntl
        while True:
            check(cancel)
            try:
                lock.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):
                time.sleep(.15)
        yield


def prepare(key, directory, cancel, progress):
    asset = ASSETS[key]
    if getattr(sys, 'frozen', False):
        from stem_location import root
        base = root()
        if directory == base/'Models'/'Song' and not (base/'Stem Engine/qq_stem_worker.py').is_file():
            raise FileNotFoundError(f'请连接分轨资源盘或运行 Resources 安装程序 / Connect the resource drive or install Resources: {base}')
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / asset['file']
    size = asset['bytes']
    if target.is_file():
        # The worker also checks the full digest before loading the checkpoint.
        if target.stat().st_size != size:
            raise ValueError('模型大小错误 / Incorrect model size: ' + str(target))
        return
    with file_lock(target.with_suffix(target.suffix+'.lock'), cancel):
        if target.is_file():
            return
        partial = target.with_suffix(target.suffix+'.part')
        for attempt in range(3):
            check(cancel)
            offset = partial.stat().st_size if partial.exists() else 0
            if offset > size:
                raise ValueError('模型临时文件大小错误 / Invalid partial model: ' + str(partial))
            if shutil.disk_usage(directory).free < size-offset:
                raise OSError('模型目录磁盘空间不足 / Not enough disk space: ' + str(directory))
            try:
                if offset < size:
                    headers = {'User-Agent': 'QQ-Daddy/1.4.37', 'Accept-Encoding': 'identity'}
                    if offset:
                        headers['Range'] = f'bytes={offset}-'
                    # Unique signed redirect also permits recovery after an expired cached URL.
                    req = urllib.request.Request(asset['url']+'?download=true&request='+str(time.time_ns()), headers=headers)
                    with urllib.request.urlopen(req, timeout=25) as response:
                        if response.status == 206:
                            if not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
                                raise OSError('Unexpected model download range')
                        elif response.status == 200:
                            offset = 0
                        else:
                            raise OSError('Model server returned ' + str(response.status))
                        with partial.open('ab' if offset else 'wb') as f:
                            while chunk := response.read(1024*1024):
                                check(cancel)
                                if offset+len(chunk)>size:
                                    raise ValueError('Model download exceeds expected size')
                                f.write(chunk)
                                offset += len(chunk)
                                progress(offset / size)
                if offset != size:
                    raise OSError('Incomplete model download')
                digest = hashlib.sha256()
                with partial.open('rb') as f:
                    while chunk := f.read(4*1024*1024):
                        check(cancel)
                        digest.update(chunk)
                if digest.hexdigest() != asset['sha256']:
                    partial.unlink()  # Only our unfinished download is removed.
                    raise OSError('模型 SHA-256 不匹配 / Model checksum mismatch')
                os.replace(partial, target)
                return
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(.5)
