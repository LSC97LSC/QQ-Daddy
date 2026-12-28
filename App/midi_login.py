"""Per-user loopMIDI startup, shared by Full and Lite."""
import csv
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess

RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
LOOP = r'Software\Tobias Erichsen\loopMIDI'


def local_dir():
    return Path(os.environ['LOCALAPPDATA']) / 'Qing Audio/QQ Daddy/MIDI Login'


def paths():
    from winreg import HKEY_CURRENT_USER, OpenKey, QueryValueEx
    candidates = []
    for name in ('ProgramFiles(x86)', 'ProgramFiles'):
        if os.environ.get(name):
            candidates.append(Path(os.environ[name]) / 'Tobias Erichsen/loopMIDI/loopMIDI.exe')
    try:
        with OpenKey(HKEY_CURRENT_USER, RUN) as key:
            value = QueryValueEx(key, 'loopMIDI')[0]
        import re
        candidates.extend(Path(p) for p in re.findall(r'"([^"]*\\loopMIDI\.exe)"', value, re.I))
        if value.lower().endswith('loopmidi.exe'):
            candidates.append(Path(value))
    except FileNotFoundError:
        pass
    return next((p for p in candidates if p.is_absolute() and p.is_file()), None)


def running():
    session = ctypes.c_ulong()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)):
        return None
    tool = Path(os.environ['SystemRoot']) / 'System32/tasklist.exe'
    rows = subprocess.run([str(tool), '/FO', 'CSV', '/NH', '/FI', 'IMAGENAME eq loopMIDI.exe',
                           '/FI', f'SESSION eq {session.value}'], capture_output=True, timeout=5,
                          creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    return any(row and row[0].lower() == 'loopmidi.exe'
               for row in csv.reader(rows.stdout.decode('mbcs','replace').splitlines()))


def login_status():
    import winreg as reg
    with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN) as key:
        value = read_value(key, 'loopMIDI')
    helper = local_dir() / 'LoginBackground.vbs'
    return dict(installed=paths() is not None, managed=bool(value and str(helper).lower() in value[0].lower()),
                backend_running=running())


def read_value(key, name):
    import winreg as reg
    try:
        return list(reg.QueryValueEx(key, name))
    except FileNotFoundError:
        return None


def write_value(key, name, value):
    import winreg as reg
    if value is not None:
        reg.SetValueEx(key, name, 0, value[1], value[0])
    elif read_value(key, name) is not None:
        reg.DeleteValue(key, name)


def configure_login(enable):
    import winreg as reg
    from instrument_live import atomic_text
    if type(enable) is not bool:
        raise ValueError('enabled must be a boolean')
    root = local_dir()
    helper = root/'LoginBackground.vbs'
    state = root/'previous.json'
    loop = paths()
    if enable and loop is None:
        raise ValueError('Install loopMIDI or use existing virtual MIDI endpoints.')
    import sys
    source = Path(getattr(sys,'_MEIPASS',Path(__file__).parent)) / 'instrument_host/LoginBackground.vbs'
    wscript = Path(os.environ['SystemRoot'])/'System32/wscript.exe'
    access = reg.KEY_QUERY_VALUE | reg.KEY_SET_VALUE
    if not enable and not state.exists():
        return login_status()
    with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN, 0, access) as run, reg.CreateKeyEx(reg.HKEY_CURRENT_USER, LOOP, 0, access) as settings:
        if enable:
            cmd = f'"{wscript}" //B //NoLogo "{helper}" "{loop}"'
            root.mkdir(parents=True, exist_ok=True)
            atomic_text(helper, source.read_text(encoding='ascii'))
            if not state.exists():
                original = dict(run=read_value(run,'loopMIDI'), minimized=read_value(settings,'StartMinimized'), command=cmd)
                atomic_text(state,json.dumps(original,ensure_ascii=True))
            else:
                original=json.loads(state.read_bytes())
                if read_value(run,'loopMIDI') not in (original['run'],[original['command'],reg.REG_SZ]):
                    raise ValueError('The login entry was changed externally. Restore or review it before re-enabling.')
                original['command']=cmd
                atomic_text(state,json.dumps(original))
            write_value(settings,'StartMinimized',[1,reg.REG_DWORD])
            write_value(run,'loopMIDI',[cmd,reg.REG_SZ])
        else:
            previous=json.loads(state.read_bytes())
            if read_value(run,'loopMIDI') == [previous['command'],reg.REG_SZ]:
                write_value(run,'loopMIDI',previous['run'])
            if read_value(settings,'StartMinimized') == [1,reg.REG_DWORD]:
                write_value(settings,'StartMinimized',previous['minimized'])
            state.unlink()
    return login_status()
