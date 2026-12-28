"""Distinguish build process architecture from physical installer selection."""
import ctypes, os, platform
def translated():
    val=ctypes.c_int(0)
    size=ctypes.c_size_t(ctypes.sizeof(val))
    ret=ctypes.CDLL(None).sysctlbyname(b'sysctl.proc_translated',ctypes.byref(val),ctypes.byref(size),None,0)
    return ret == 0 and val.value == 1

def hardware():
    return 'arm64' if translated() else platform.machine()

def compatibility_cmd(exe):
    return ['/usr/bin/arch','-'+platform.machine(),str(exe),'--check-compatibility']

def check():
    mode=os.environ['QQ_MAC_MODE']
    arch=platform.machine()
    tr=translated()
    if arch!=os.environ['QQ_TARGET_ARCH'] or tr!=mode.startswith('rosetta-'):
        raise RuntimeError('Incorrect process architecture or translation mode')
    print('ROUTE',mode,'process='+arch,'host='+hardware(),'translated='+str(int(tr)),flush=True)
if __name__=='__main__':
    check()

