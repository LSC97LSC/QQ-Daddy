"""Compare isolated baseline/current MCPs. Never queries a user registry or opens a device."""
import json
import os
import statistics
import subprocess
import sys
import time


def stats(pid):
    if sys.platform=='win32':
        import ctypes as c
        from ctypes import wintypes as wt
        lib=c.WinDLL('kernel32',use_last_error=True)
        lib.OpenProcess.restype=wt.HANDLE
        h=wt.HANDLE(lib.OpenProcess(0x410,False,pid))
        class Memory(c.Structure):
            _fields_=[('size',wt.DWORD),('faults',wt.DWORD)]+[(key,c.c_size_t) for key in
                       ('peak','rss','pp','p','np','n','page','peakpage')]
        try:
            m=Memory()
            m.size=c.sizeof(m)
            assert lib.K32GetProcessMemoryInfo(h,c.byref(m),m.size)
            times=[c.c_uint64() for _ in range(4)]
            assert lib.GetProcessTimes(h,*(c.byref(t) for t in times))
            return ((times[2].value+times[3].value)/10000000,m.rss/1024)
        finally:
            lib.CloseHandle(h)
    cpu,mem=subprocess.check_output(['ps','-p',str(pid),'-o','time=','-o','rss='],text=True).split()
    elapsed=0.
    for part in cpu.split(':'):
        elapsed=elapsed*60+float(part)
    return elapsed,int(mem)


def measure(path):
    workers=[]
    def call(p,method):
        packet=dict(jsonrpc='2.0',id=1,method=method)
        if method=='tools/call':
            packet['params']=dict(name='render_status',arguments={})
        p.stdin.write((json.dumps(packet)+'\n').encode())
        p.stdin.flush()
        row=json.loads(p.stdout.readline())['result']
        assert not row.get('isError')
        if method=='tools/call':
            assert row['structuredContent']['bytes']==0 and row['structuredContent']['count']==0
        return row
    try:
        for i in range(3):
            p=subprocess.Popen([str(path),'--daw-mcp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            workers.append(p)
            v=call(p,'initialize')['serverInfo']['version']
            call(p,'tools/call')
        time.sleep(.25)
        a=[stats(p.pid) for p in workers]
        time.sleep(2)
        b=[stats(p.pid) for p in workers]
        samples=[]
        for batch in range(5):
            start=time.perf_counter()
            for k in range(40):
                call(workers[k%3],'tools/call')
            samples.append(25000*(time.perf_counter()-start))
        print('PASS idle',v,json.dumps(dict(clients=3,seconds=2,cpu_ms=round(1000*sum(y[0]-x[0] for x,y in zip(a,b)),2),
            rss_kib=[int(x[1]) for x in b],rss_change_kib=[int(y[1]-x[1]) for x,y in zip(a,b)],
            status_median_us=round(statistics.median(samples),1))),flush=True)
    finally:
        for p in workers:
            p.stdin.close()
            assert p.wait(timeout=20)==0


if __name__=='__main__':
    for arg in sys.argv[1:]:
        measure(arg)
