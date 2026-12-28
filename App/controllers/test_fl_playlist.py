"""Generated cases for FL playlist geometry. They do not certify any FL build."""
from pathlib import Path
import struct
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fl_project import NOTE, event, playlist, BASE
from portable_flp import index_flp
from migration_in import Session


def fixture(major, stride):
    fields=[(199,f'{major}.0.1.1234\0'.encode()),(156,97500)]
    if major in (24,25,26):fields.append((169,15 if major==26 else 7))
    data=b''.join(event(k,v) for k,v in fields)
    if major==26:data+=b'\xac\1\1\0\xac\0\1\0\0\0'
    first=playlist(3,BASE+1,192,144)+bytes(stride-32)
    trimmed=bytearray(playlist(3,BASE+1,480,48)+bytes(stride-32))
    struct.pack_into('<ii',trimmed,24,48,96)
    muted=bytearray(first)
    struct.pack_into('<H',muted,18,0x2040)
    notes=b''.join(NOTE.pack(t,0x4008,0,96,key,0,120,0,64,0,64,85,128,128)
                   for t,key in [(0,60),(96,62)])
    for k,v in [(65,1),(224,notes),(64,0),(21,0),(203,'Keys'),(99,0),(233,first+trimmed+muted),
                (99,1),(233,first),(100,0)]:
        data+=event(k,v)
    return struct.pack('<4sIHHH4sI',b'FLhd',6,0,1,96,b'FLdt',len(data))+data


def check():
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/'input.flp'
        for major,stride in [(20,32),(21,60),(24,80),(25,80),(26,88)]:
            data=fixture(major,stride)
            f.write_bytes(data)
            idx=index_flp(data)
            assert idx.bpm==97.5 and idx.ppq==96 and len(idx.arrangements)==2
            s=Session(f,Path(tmp)).read()
            notes=next(iter(s.rows.values()))['notes']
            assert [(round(n['start']*156),round(n['duration']*156),n['pitch']) for n in notes]==[
                    (192,96,60),(288,48,62),(480,48,60)]
            assert f.read_bytes()==data
            print('Synthetic',major,'clipping, selection, mute and repeated placement OK')
        for broken in [data[:-1],data.replace(b'\xac\1\1\0',b'\xac\3\1\0'),fixture(25,79),
                       fixture(26,87),fixture(30,88)]:
            try:index_flp(broken)
            except ValueError:continue
            raise AssertionError('Unsupported layout accepted')
        print('Malformed and unrecognized records rejected')


if __name__=='__main__':check()
