"""Tie Prism capture helpers to the lifetime of their dedicated Windows CLI worker."""
import ctypes
from ctypes import wintypes
import os

_job = None


def bind_worker():
    global _job
    if os.name != 'nt' or _job:
        return
    k = ctypes.WinDLL('kernel32',use_last_error=True)
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION as specified by the Windows SDK.
    class Basic(ctypes.Structure):
        _fields_ = [('per_process',ctypes.c_int64),('per_job',ctypes.c_int64),
                    ('flags',wintypes.DWORD),('min_working',ctypes.c_size_t),('max_working',ctypes.c_size_t),
                    ('active',wintypes.DWORD),('affinity',ctypes.c_size_t),
                    ('priority',wintypes.DWORD),('schedule',wintypes.DWORD)]
    class Extended(ctypes.Structure):
        _fields_ = [('basic',Basic),('io',ctypes.c_uint64*6),('limits',ctypes.c_size_t*4)]
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p,wintypes.LPCWSTR]
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE,wintypes.HANDLE]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    handle=k.CreateJobObjectW(None,None)
    if not handle: raise ctypes.WinError(ctypes.get_last_error())
    limits=Extended()
    limits.basic.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (k.SetInformationJobObject(handle,9,ctypes.byref(limits),ctypes.sizeof(limits)) and
            k.AssignProcessToJobObject(handle,k.GetCurrentProcess())):
        error=ctypes.get_last_error()
        k.CloseHandle(handle)
        raise ctypes.WinError(error)
    # Non-inheritable. Windows closes this on worker exit, including TerminateProcess.
    _job=handle
