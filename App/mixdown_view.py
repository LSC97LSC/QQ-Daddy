"""Cubase 14 launch safeguards. No key injection, focus control or queue execution."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET

import cubase_instance as host

FIELDS=(('PAudioExport','uiShowExportQueue'),('UGuiValues','showExportQueue'))
MAX=32*1024*1024

def need(ok,why):
    if not ok:
        raise ValueError(why)

def _held():
    if sys.platform=='win32':
        get=ctypes.WinDLL('user32').GetAsyncKeyState
        get.restype=ctypes.c_short
        # Include both Alt keys, including AltGr, as well as the safe-start chord.
        return any(get(k)&0x8000 for k in (0x12,0xA4,0xA5,0x10,0x11))
    if sys.platform=='darwin':
        flags=ctypes.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics').CGEventSourceFlagsState
        flags.argtypes=[ctypes.c_int32]
        flags.restype=ctypes.c_uint64
        return bool(flags(0) & ((1<<17)|(1<<18)|(1<<19)|(1<<20)))
    raise ValueError('Cubase 14 launch supports Windows and macOS only.')

def wait_release():
    start=time.monotonic()
    quiet=start
    while time.monotonic()-start<15:
        if _held():
            quiet=time.monotonic()
        elif time.monotonic()-quiet>=1:
            return
        time.sleep(.05)
    raise ValueError('Release Alt/Option and other modifiers. Cubase was not launched. No input was sent.')

def _paths():
    if sys.platform=='win32':
        base=Path(os.environ.get('APPDATA',''))
        local=Path(os.environ.get('LOCALAPPDATA',''))
        need(base.is_absolute() and local.is_absolute(),'Missing local profile')
        roots=(base/'Steinberg/Cubase 14_64',)
    elif sys.platform=='darwin':
        base=Path.home()/'Library/Preferences'
        local=Path.home()/'Library/Application Support'
        roots=(base/'Cubase 14',base/'Cubase 14_64')
    else:
        raise ValueError('Unsupported settings platform')
    found=[p/'Defaults.xml' for p in roots if (p/'Defaults.xml').is_file()]
    need(len(found)==1,'No unique Cubase 14 preferences. Use the manual queue view.')
    return found[0],local/'Qing Audio/QQ Daddy/Cubase14-queue-view.json'

def _file(p,limit):
    s=p.lstat()
    need(p.is_absolute() and not str(p).startswith('\\\\') and p.resolve(strict=True)==p
         and stat.S_ISREG(s.st_mode) and not getattr(s,'st_file_attributes',0)&0x400
         and s.st_nlink==1 and 0<s.st_size<=limit,'Unexpected preference or recovery file')
    data=p.read_bytes()
    need(len(data)==s.st_size,'Preference size changed')
    return data

def layout(raw):
    # Edit only the two literal value bytes in the reviewed XML groups.
    need(b'<!DOCTYPE' not in raw.upper() and b'<!ENTITY' not in raw.upper(),'Unknown XML declaration')
    try:
        doc=ET.fromstring(raw)
    except ET.ParseError as e:
        raise ValueError('Invalid Cubase preference XML') from e
    positions=[]
    for group,key in FIELDS:
        entries=[e for e in doc.iter('item') if e.find('string[@name="Group"][@value="'+group+'"]') is not None]
        need(len(entries)==1,'Ambiguous queue settings group')
        elems=entries[0].findall('./member[@name="Values"]/int[@name="'+key+'"]')
        need(len(elems)==1 and elems[0].get('value') in ('0','1'),'Unrecognized export queue flag')
        value=elems[0].get('value')
        token=('<int name="'+key+'" value="'+value+'"/>').encode()
        need(raw.count(token)==1 and raw.count(('name="'+key+'"').encode())==1,
             'Ambiguous queue preference layout')
        positions.append(raw.index(token)+len(token)-4)
    need(raw[positions[0]]==raw[positions[1]] and raw[positions[0]] in (48,49),
         'Queue views disagree. Leave settings unchanged.')
    return raw[positions[0]]==49,positions

def _rewrite(raw,expanded):
    current,offsets=layout(raw)
    if current==expanded:return raw
    b=bytearray(raw)
    for i in offsets:b[i]=49 if expanded else 48
    assert layout(bytes(b))[0]==expanded
    return bytes(b)

def _swap(p,b,expected,profile=False):
    folder=p.parent
    need(folder.resolve(strict=True)==folder,'Unsafe preferences folder')
    fd,name=tempfile.mkstemp(prefix='.qqd-view-',dir=folder)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(b)
            f.flush()
            os.fsync(f.fileno())
        if profile:
            need(not host.instances(),'Host in use. Preferences left alone.')
            os.chmod(name,stat.S_IMODE(p.stat().st_mode))
        need(_file(p,MAX if profile else 2048)==expected,'Settings changed. No overwrite.')
        os.replace(name,p)
    finally:
        if os.path.exists(name):os.unlink(name)
    need(_file(p,MAX if profile else 2048)==b,'Settings verification failed.')

def _read_record(record):
    if not os.path.lexists(record):return None,None
    data=_file(record,2048)
    r=json.loads(data)
    need(isinstance(r,dict) and set(r)=={'token','state','profile'} and
         re.fullmatch('[0-9a-f]{32}',str(r.get('token'))) and
         r.get('state') in ('pending','restored'),'Unexpected queue recovery receipt')
    return r,data

def _hash(path):return hashlib.sha256(str(path).encode('utf8')).hexdigest()

def inspect():
    path,record=_paths()
    r,_=_read_record(record)
    state='pending' if r and r['state']=='pending' else 'none'
    if state=='pending':
        return dict(state=state,token=r['token'],host_busy=bool(host.instances()),queue_contents='unknown')
    expanded,_=layout(_file(path,MAX))
    return dict(state=state,expanded=expanded,queue_contents='unknown',host_busy=bool(host.instances()))

def _exclusive(fn):
    def wrapped(*args):
        _,record=_paths()
        record.parent.mkdir(exist_ok=True,parents=True)
        need(record.parent.resolve(strict=True)==record.parent,'Unsafe record folder')
        lock=record.with_suffix('.lock')
        if os.path.lexists(lock):
            need(lock.resolve(strict=True)==lock and lock.is_file() and lock.stat().st_nlink==1,
                 'Unexpected lock path')
        with lock.open('a+b') as stream:
            stream.seek(0)
            if sys.platform=='win32':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return fn(*args)
    return wrapped

@_exclusive
def begin():
    need(not host.instances(),'Host active. No queue changes.')
    path,record=_paths()
    old,encoded=_read_record(record)
    need(not old or old['state']=='restored','Pending queue view recovery. Check --mixdown-queue-status.')
    original=_file(path,MAX)
    prepared=_rewrite(original,False)
    if original==prepared:
        return dict(state='unchanged',previously_expanded=False,queue_contents='unknown')
    # The receipt contains no project names, control data or user preferences.
    token=secrets.token_hex(16)
    data=json.dumps(dict(token=token,state='pending',profile=_hash(path))).encode()
    record.parent.mkdir(parents=True,exist_ok=True)
    need(record.parent.resolve(strict=True)==record.parent,'Unexpected recovery path')
    if encoded is None:
        with record.open('xb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    else:
        _swap(record,data,encoded)
    need(_file(record,2048)==data,'Another launch is changing the queue view.')
    _swap(path,prepared,original,True)
    return dict(state='restore_after_exit',previously_expanded=True,token=token,queue_contents='unknown')

@_exclusive
def restore(token):
    path,record=_paths()
    r,data=_read_record(record)
    need(r and r['token']==token and r['profile']==_hash(path),'Different queue receipt or profile.')
    if r['state']=='restored':return dict(state='restored',changed=False)
    need(not host.instances(),'Cubase or Nuendo is still open. Leave the queue recovery pending.')
    # Cubase rewrites Preferences on exit. Merge the two view flags into the
    # latest file instead of rolling back unrelated settings from an old copy.
    current=_file(path,MAX)
    result=_rewrite(current,True)
    if result!=current:
        need(_file(record,2048)==data,'Queue receipt changed')
        _swap(path,result,current,True)
    r['state']='restored'
    _swap(record,json.dumps(r).encode(),data)
    return dict(state='restored',changed=result!=current)

def _wait(pid):
    if sys.platform=='win32':
        from ctypes import wintypes as w
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        op=k.OpenProcess
        op.argtypes=[w.DWORD,w.BOOL,w.DWORD]
        op.restype=w.HANDLE
        h=op(0x00100000,False,pid)
        if not h:
            need(pid not in host.instances(),'Unable to wait for isolated Cubase.')
            return
        try:
            need(k.WaitForSingleObject(w.HANDLE(h),w.DWORD(0xffffffff))==0,'Host wait failed')
        finally:
            k.CloseHandle(w.HANDLE(h))
    else:
        import select
        with select.kqueue() as q:
            event=select.kevent(pid,filter=select.KQ_FILTER_PROC,
                   flags=select.KQ_EV_ADD|select.KQ_EV_ONESHOT,fflags=select.KQ_NOTE_EXIT)
            try:
                completed=q.control([event],1,None)
            except ProcessLookupError:
                need(pid not in host.instances(),'Cubase still open')
                return
            need(len(completed)==1 and completed[0].ident==pid and
                 completed[0].fflags&select.KQ_NOTE_EXIT,'Host exit not observed')

def after_exit(pid,token):
    r=inspect()
    need(r.get('token')==token,'Wrong restore ticket')
    running=host.instances()
    if pid in running:_wait(pid)
    return restore(token)

def watch(child,view):
    if view.get('state')!='restore_after_exit':return
    token=view['token']
    # A one-shot wait survives a normal MCP client disconnect and does not
    # poll during playback. A failed/terminated helper leaves a recovery token.
    try:
        cmd=[sys.executable]
        if not getattr(sys,'frozen',False):cmd.append(str(Path(__file__).with_name('qq_ai_daddy.py')))
        args=['--mixdown-wait-view',str(child.pid),token]
        opts=dict(creationflags=subprocess.CREATE_NO_WINDOW) if sys.platform=='win32' else dict(start_new_session=True)
        subprocess.Popen(cmd+args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1'),
            close_fds=True,**opts)
        view['monitor']='exit_wait'
    except OSError:
        def fallback():
            child.wait()
            try:restore(token)
            except (ValueError,OSError):pass
        threading.Thread(target=fallback,daemon=True).start()
        view['monitor']='session_only'

def command(args):
    try:
        if args==['--mixdown-queue-status']:
            r=inspect()
        elif len(args)==2 and args[0]=='--mixdown-restore-queue':
            r=restore(args[1])
        elif len(args)==3 and args[0]=='--mixdown-wait-view' and int(args[1])>0:
            after_exit(int(args[1]),args[2])
            return 0
        else:raise ValueError('Unknown queue view request.')
        print(json.dumps(r))
        return 0
    except (OSError,ValueError,RuntimeError) as e:
        if args[0]!='--mixdown-wait-view':print(json.dumps(dict(error=str(e))))
        return 2

