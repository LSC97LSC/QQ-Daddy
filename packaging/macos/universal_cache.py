"""Validate the locally assembled macOS component cache."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, json, os, platform, runpy, shutil, subprocess, sys, tempfile, time

here=Path(__file__).resolve().parent
inputs=json.loads((here/'universal-inputs.json').read_bytes())
cache=Path.home()/'Library/Caches/Qing Audio/QQ Daddy/universal-v1'
if sys.platform=='darwin' and Path('/Volumes/Disk').is_mount():
    cache=Path('/Volumes/Disk')/('QQ-Daddy-universal-v1-'+str(os.getuid()))
def checkdir():
    cache.mkdir(mode=0o700,exist_ok=True,parents=True)
    if cache.is_symlink() or cache.stat().st_uid!=os.getuid() or (cache.stat().st_mode&0o022):raise ValueError('Insecure workspace')
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(2**20),b''):h.update(block)
    return h.hexdigest()
def transfer():
    raise RuntimeError("Only local components are accepted by the public build.")
def path(key):
    return cache/(inputs[key]['sha256']+'.pkg')
def main():
    checkdir()
    for key,meta in inputs.items():
        f=path(key)
        if not f.is_file() or f.is_symlink() or sha(f)!=meta["sha256"]:
            raise ValueError("Missing or different local macOS component: "+key)
if __name__=="__main__":
    main()
