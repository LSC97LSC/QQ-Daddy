"""Remove previously registered ACE-DAW packages through Windows Installer."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import os
import subprocess

UPGRADE = '{4C9D61DD-4687-5641-A04D-EC1751B461E6}'


def remove_registered():
    msi = ctypes.WinDLL('msi')
    enum = msi.MsiEnumRelatedProductsW
    enum.argtypes = (wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPWSTR)
    query = msi.MsiGetProductInfoW
    query.argtypes = (wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD))
    def prop(code,key):
        buf=ctypes.create_unicode_buffer(512)
        size=wintypes.DWORD(len(buf))
        if query(code,key,buf,ctypes.byref(size)) != 0:
            raise OSError('Cannot read installed ACE-DAW identity')
        return buf.value
    codes=[]
    while True:
        code=ctypes.create_unicode_buffer(39)
        status=enum(UPGRADE,0,len(codes),code)
        if status==259:break
        if status:raise OSError(status,'Windows Installer enumeration failed')
        codes.append(code.value)
    for code in codes:
        if prop(code,'InstalledProductName')!='ACE-DAW Transfer':
            raise ValueError('A related package has an unexpected product name.')
        version=tuple(int(v) for v in prop(code,'VersionString').split('.'))
        if version>(1,4,11):raise ValueError('Unknown newer ACE-DAW installation.')
    for code in codes:
        result=subprocess.run([str(Path(os.environ['SystemRoot'])/'System32/msiexec.exe'),
                               '/x',code,'/qn','/norestart'],check=False)
        if result.returncode not in (0,1605,3010):
            raise OSError(result.returncode,'ACE-DAW MSI uninstall failed')
    return 0
