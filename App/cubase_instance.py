"""Isolated Cubase 14 session. Do not attach to, focus, save or terminate any running DAW."""
import ctypes
import os
from pathlib import Path
import re
import subprocess
import sys

from mcp_mixdown import need


def _windows_processes():
    from ctypes import wintypes as w
    class Entry(ctypes.Structure):
        _fields_=[('size',w.DWORD),('uses',w.DWORD),('pid',w.DWORD),('heap',ctypes.c_size_t),
                 ('module',w.DWORD),('threads',w.DWORD),('parent',w.DWORD),('priority',w.LONG),
                 ('flags',w.DWORD),('exe',w.WCHAR*260)]
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.CreateToolhelp32Snapshot.restype=w.HANDLE
    h=k.CreateToolhelp32Snapshot(2,0)
    need(h and h!=ctypes.c_void_p(-1).value,'Cannot inspect running hosts')
    handle=w.HANDLE(h)
    try:
        e=Entry()
        e.size=ctypes.sizeof(e)
        need(k.Process32FirstW(handle,ctypes.byref(e)),'Cannot enumerate processes')
        while True:
            yield e.pid,e.exe
            if not k.Process32NextW(handle,ctypes.byref(e)):
                need(ctypes.get_last_error()==18,'Incomplete host list')
                break
    finally:
        k.CloseHandle(handle)


def _mac_processes():
    output=subprocess.run(['/bin/ps','-axo','pid=,comm='],capture_output=True,check=True,
                          timeout=4).stdout.decode('utf8','replace')
    for row in output.splitlines():
        fields=row.strip().split(None,1)
        if len(fields)==2 and fields[0].isdigit():
            yield int(fields[0]),Path(fields[1]).name


def instances():
    need(sys.platform in ('win32','darwin'),'Cubase 14 on Windows or macOS required')
    procs=_windows_processes() if sys.platform=='win32' else _mac_processes()
    return {pid for pid,exe in procs if re.fullmatch(
        r'(?:cubase|nuendo)(?:\s*(?:pro|artist|elements|le|ai|trial))?\s*[\d.]*(?:\.exe)?',exe,re.I)}


def executable():
    if sys.platform=='win32':
        root=Path(os.environ.get('ProgramW6432',r'C:\Program Files'))
        exe=root/'Steinberg/Cubase 14/Cubase14.exe'
    elif sys.platform=='darwin':
        root=Path('/Applications/Cubase 14.app/Contents')
        exe=root/'MacOS/Cubase 14'
        import plistlib
        plist=plistlib.loads((root/'Info.plist').read_bytes())
        need(plist['CFBundleIdentifier'].lower()=='com.steinberg.cubase14' and
             plist['CFBundleExecutable']==exe.name and plist['CFBundleShortVersionString'].startswith('14.'),
             'Unexpected Cubase bundle')
        need(ax().is_file(),'QQDaddyCubaseAX helper missing')
    else:
        raise ValueError('Unsupported OS')
    need(exe.is_absolute() and exe.is_file() and exe.resolve()==exe,'Expected the standard Cubase 14 installation')
    return exe


def ax():
    return Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host/QQDaddyCubaseAX'


def start(exe,clone):
    need(not instances(),'Cubase or Nuendo is in use. No host command sent.')
    import mixdown_view
    mixdown_view.wait_release()
    need(not instances(),'Another DAW started while waiting. No host command sent.')
    need(not mixdown_view._held(),'Release Alt or Option and retry with a fresh plan. No launch.')
    # Visible, dedicated DAW only after an explicit launch request. Do not reuse a user session.
    return subprocess.Popen([str(exe),str(clone)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,close_fds=True)


def isolated(j):
    child=j['child']
    need(child.poll() is None and instances()=={child.pid},'Host gone or another DAW detected. No further commands.')
    return child.pid


def front_project(j):
    pid=isolated(j)
    clone=j['clone']
    if sys.platform=='darwin':
        r=subprocess.run([str(ax()),'--project',str(pid),str(clone)],capture_output=True,timeout=5)
        return r.returncode==0
    from ctypes import wintypes as w
    u=ctypes.WinDLL('user32')
    u.GetForegroundWindow.restype=w.HWND
    hwnd=w.HWND(u.GetForegroundWindow())
    owner=w.DWORD()
    if not hwnd or not u.GetWindowThreadProcessId(hwnd,ctypes.byref(owner)) or owner.value!=pid:
        return False
    title=ctypes.create_unicode_buffer(2048)
    u.GetWindowTextW(hwnd,title,len(title))
    if not u.IsWindowEnabled(hwnd) or u.IsIconic(hwnd):
        return False
    # Cubase Pro 14.0.41 on Windows can keep the app frame in front of the
    # project and its MixConsole. Do not activate anything to work around it.
    if not (project_title(title.value,clone) or title.value=='Cubase Pro'):
        return False
    kind=ctypes.create_unicode_buffer(256)
    u.GetClassNameW(hwnd,kind,len(kind))
    if title.value=='Cubase Pro' and kind.value!='SmtgMain Cubase14':
        return False
    titles=[]
    cb=ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    @cb
    def observe(handle,_):
        h=w.HWND(handle)
        actual=w.DWORD()
        if u.GetWindowThreadProcessId(h,ctypes.byref(actual)) and actual.value==pid and u.IsWindowVisible(h):
            size=u.GetWindowTextLengthW(h)
            if size>2047:return False
            if size:
                text=ctypes.create_unicode_buffer(2048)
                if u.GetWindowTextW(h,text,len(text))!=size:return False
                if project_title(text.value,clone) and (not u.IsWindowEnabled(h) or u.IsIconic(h)):return False
                titles.append(text.value)
        return True
    return bool(u.EnumWindows(observe,0) and u.GetForegroundWindow()==hwnd.value
                and only_project(titles,clone))


def only_project(titles,clone):
    # Reject extra documents, missing media prompts, other dialogs and ambiguities.
    panels={'Cubase Pro','MixConsole - '+clone.stem,'MixConsole - '+clone.name}
    return sum(project_title(t,clone) for t in titles)==1 and all(
        t in panels or project_title(t,clone) for t in titles)


def project_title(title,clone):
    return re.fullmatch(r'Cubase(?: Pro| Artist| Elements)?(?: 14)?(?: 工程| Project)? - '+
                        re.escape(clone.stem)+r'(?:\.cpr)?',title,re.I) is not None
