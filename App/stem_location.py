"""Resolve the full edition's resource root independently of the launcher."""
import json
import os
from pathlib import Path
import sys


def app_root():
    return Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent


def windows_value(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'Software\Qing Audio\QQ Daddy',
                            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            path, kind = winreg.QueryValueEx(key, name)
            if kind == winreg.REG_SZ and Path(path).is_absolute():
                return Path(path)
    except OSError:
        pass
    return None


def mac_settings():
    path = Path.home()/'Library/Application Support/Qing Audio/QQ Daddy/full-install.json'
    try:
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def root():
    base = app_root()
    if not getattr(sys, 'frozen', False):
        return base
    override = os.environ.get('QQ_DADDY_STEM_ROOT')
    if override and Path(override).is_absolute():
        return Path(override)
    if sys.platform == 'win32':
        # Deliberately keep an offline drive's path. Never download replacement
        # weights or silently run an older worker beside the app instead.
        configured = windows_value('StemResourcesDir')
        if configured:
            return configured
        if not (base/'Stem Engine/python.exe').is_file():
            legacy = windows_value('LastInstallDir')
            if legacy and (legacy/'Stem Engine/python.exe').is_file():
                return legacy
    elif sys.platform == 'darwin':
        res = base.parent/'Resources'
        if (res/'external-stems.list').is_file():
            saved = mac_settings().get('resourceFolder')
            if isinstance(saved,str) and Path(saved).is_absolute():
                return Path(saved)/'QQ Daddy Resources'
            return Path.home()/'Library/Application Support/Qing Audio/QQ Daddy/QQ Daddy Resources'
    return base


def optional_folder(filename):
    from song_stems import locations
    target = locations()[2]
    if (target/filename).is_file() or os.environ.get('QQ_DADDY_SONG_MODELS'):
        return target
    if getattr(sys, 'frozen', False):
        other = [app_root()/'Models/Song']
        if sys.platform == 'win32':
            prev = windows_value('PreviousStemResourcesDir')
            if prev:
                other.append(prev/'Models/Song')
        elif sys.platform == 'darwin':
            other.append(Path.home()/'Library/Application Support/QQ Daddy/Models/Song')
            prev = mac_settings().get('previousResourceFolder')
            if isinstance(prev,str) and Path(prev).is_absolute():
                other.append(Path(prev)/'QQ Daddy Resources/Models/Song')
        for folder in other:
            if (folder/filename).is_file():
                return folder
    return target
