"""One-shot, local evidence for an isolated Cubase 14 mixdown dialog.
No focus changes, input simulation, desktop capture, image files or polling.
A digest is change detection only. It never substitutes for checking the preset.
"""
from pathlib import Path
import ctypes as c
import sys

import cubase_instance as host
from mcp_mixdown import need

TITLES=('Export Audio Mixdown','导出音频缩混','音频缩混','导出音频混缩')

def windows_dialog(plan):
    from ctypes import wintypes as w
    u=c.WinDLL('user32',use_last_error=True)
    u.GetForegroundWindow.restype=w.HWND
    u.GetWindow.restype=w.HWND
    u.GetAncestor.restype=w.HWND
    front=u.GetForegroundWindow()
    pid=plan['isolated_pid']
    def owner(hwnd):
        actual=w.DWORD()
        return actual.value if u.GetWindowThreadProcessId(w.HWND(hwnd),c.byref(actual)) else -1
    def text(hwnd,kind=False):
        buf=c.create_unicode_buffer(2048)
        if kind:u.GetClassNameW(w.HWND(hwnd),buf,len(buf))
        else:u.GetWindowTextW(w.HWND(hwnd),buf,len(buf))
        return buf.value
    need(front and owner(front)==pid,'Dedicated Cubase must own the focused window')
    cb=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    rows=[]
    @cb
    def visit(h,_):
        if owner(h)==pid and u.IsWindowVisible(w.HWND(h)):
            rows.append((h,text(h),text(h,True),u.GetWindow(w.HWND(h),4)))
        return len(rows)<64
    need(u.EnumWindows(visit,0),'Unconfirmed window list')
    windows=[h for h,t,_,_ in rows if t in TITLES]
    need(windows==[front],'Expected the focused single Audio Mixdown dialog')
    rest=[t for h,t,_,_ in rows if h!=front and t]
    project=Path(plan['source'])
    need(host.only_project(rest,project),'Isolated project missing or extra windows')
    hwnd=w.HWND(front)
    parent=u.GetWindow(hwnd,4)
    # Cubase 14.0.41 also uses a top-level dialog without an owner HWND.
    # In that case require its own Steinberg class on the sole project UI thread.
    independent=not parent and any(host.project_title(t,project) and
        k.startswith('SteinbergWindowClass') and k==text(front,True) and
        u.GetWindowThreadProcessId(w.HWND(h),None)==u.GetWindowThreadProcessId(hwnd,None)
        for h,t,k,_ in rows)
    need(independent or parent and owner(parent)==pid and (host.project_title(text(parent),project) or
        (text(parent)=='Cubase Pro' and text(parent,True)=='SmtgMain Cubase14')),
        'Dialog owner not verified')
    need(u.IsWindowEnabled(hwnd) and not u.IsIconic(hwnd),'Dialog inactive')
    children=[]
    edits=[]
    @cb
    def child(h,_):
        if u.IsWindowVisible(w.HWND(h)):
            name=text(h,True)
            children.append(name)
            if 'edit' in name.lower():edits.append(h)
        return len(children)<256
    u.EnumChildWindows(hwnd,child,0)
    need(len(edits)<=1 and len(children)<256,'Ambiguous edit control')
    # Opening a Steinberg dialog may put a temporary Windows Edit on top
    # of the filename. Never set text, inject keys, or change focus.
    def current_name():
        field=w.HWND(edits[0])
        need(owner(field.value)==pid and text(field.value,True)=='Edit'
             and u.IsChild(hwnd,field) and u.IsWindowVisible(field)
             and not (u.GetWindowLongW(field,-16) & 0x20),'Unverified filename field')
        buf=c.create_unicode_buffer(512)
        length=c.c_size_t()
        need(u.SendMessageTimeoutW(field,13,len(buf),c.byref(buf),2,200,c.byref(length))
             and length.value==len(project.stem) and buf.value==project.stem,
             'Active edit is not the exact dedicated project name. End editing and check preview.')
        return buf.value
    if edits:current_name()
    rect=w.RECT()
    need(u.GetClientRect(hwnd,c.byref(rect)),'Missing dialog bounds')
    width,height=rect.right,rect.bottom
    need(480<=width<=4000 and 360<=height<=2700 and width*height<=6500000,'Unknown export dialog size')
    # PrintWindow in a disposable worker rather than BitBlt on the composited
    # window. GetDC can keep returning a stale, plausible frame indefinitely.
    import subprocess
    import re
    base=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))
    worker=base/'instrument_host/QQDaddyMixdownGuard.exe'
    need(worker.is_file(),'No local Cubase single-export window verifier.')
    try:
        r=subprocess.run([str(worker),str(pid),str(front)],capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW,timeout=2)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Dialog read timed out. No automatic command.') from exc
    values=r.stdout.decode('ascii','replace').lower().split()
    need(r.returncode==0 and len(values)==11 and all(re.fullmatch('[a-f0-9]{64}',s) for s in values[2:]),
         'Unable to confirm the Cubase export dialog. No automatic command.')
    if edits:current_name()
    need(u.GetForegroundWindow()==front and owner(front)==pid and u.GetWindow(hwnd,4)==parent
         and u.IsWindowEnabled(hwnd) and text(front) in TITLES,'Window changed')
    parts=dict(zip(PROFILE,values[3:]))
    check_layout((width,height),values[:2],parts)
    return dict(pid=pid,window=front,width=width,height=height,active_name_checked=bool(edits),
                scope='foreground_local_change_check',fingerprint=values[2],
                preset='Cubase_14_zh_single_stereo_pcm24_48k',queue_collapsed=True)


# SHA256 over the exact, static control regions, never the name or destination.
# These observations do not reveal whether a collapsed queue has any jobs.
PROFILE={'queue': 'f84e6245c4fbb386c753536381874c9640126e1874edfa30dbcb147169cb1599',
 'button': '3449e7f3d9298966f38fe66f3d5c3fdd98ccfbaf9511976794cf2c62137f2542',
 'stereo': '7283451640729b3562a33873b509229f9990aba273a17b8e5dc3ff23cc1b8733',
 'range': '2d37dee60fe3761545ed6fe41d973a7def551a74a6b671a986d0a3affd26d381',
 'encoding': 'b66c2c17442f59d84f408b74f2cf9dd230c6ef029381529b23ed53c86db3aeae',
 'after': 'd8c6a2a1bdb84b0eec1b71e6da75e0f784ff0d789f8dc38e76d7716718239db8',
 'realtime': 'b0226aa22ac868eb0331cb1049bef62edc98983f33769cb51a293f4080ad29d2',
 'conflict': '6bad0591adde8de38867a1dd574fb3d97eb64b7eb5ad6d2cd54f48baad7cf495'}

def check_layout(client,bounds,parts):
    need(client==(969,817) and bounds==['985','856'],'Window scale or size unverified. Use manual export.')
    mismatch=[k for k,v in PROFILE.items() if parts.get(k)!=v]
    need(not mismatch,'Unverified single export settings or queue visible. Check '+', '.join(mismatch))

def inspect(plan):
    if sys.platform=='win32':
        return windows_dialog(plan)
    if sys.platform=='darwin':
        from cubase_dialog import inspect_or_invoke
        r=inspect_or_invoke(plan)
        need(r.get('available') is True and r.get('pid')==plan['isolated_pid'],
             'Confirm single export via macOS accessibility: '+str(r.get('reason')))
        return r
    raise ValueError('Windows or macOS required')
