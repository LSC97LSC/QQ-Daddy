"""Read the actual minimum OS from each shipped Mach-O slice, including Python extensions."""
import argparse
import struct
from pathlib import Path

TARGET=Path(__file__).with_name('minimum-macos.txt').read_text(encoding='ascii').strip()
CPUS={'arm64':0x0100000c,'x86_64':0x01000007}
MAGICS={b'\xcf\xfa\xed\xfe',b'\xca\xfe\xba\xbe',b'\xca\xfe\xba\xbf'}


def minimum(data, arch):
    if len(data)<32: return None
    magic=data[:4]
    if magic in (b'\xca\xfe\xba\xbe',b'\xca\xfe\xba\xbf'):
        count=struct.unpack_from('>I',data,4)[0]
        if not 0<count<=32: return None
        wide=magic[-1]==191
        for i in range(count):
            row=8+i*(32 if wide else 20)
            cpu,_,offset,size=struct.unpack_from('>II'+('QQ' if wide else 'II'),data,row)
            if cpu==CPUS[arch]: return minimum(memoryview(data)[offset:offset+size],arch)
        return None
    if magic!=b'\xcf\xfa\xed\xfe': return None
    cpu,_,kind,count=struct.unpack_from('<IIII',data,4)
    if cpu!=CPUS[arch] or kind not in (2,6,8): return None
    pos=32
    for _ in range(count):
        cmd,length=struct.unpack_from('<II',data,pos)
        if length<8 or pos+length>len(data): raise ValueError('Invalid Mach-O load command')
        if cmd==0x24: raw=struct.unpack_from('<I',data,pos+8)[0]
        elif cmd==0x32 and struct.unpack_from('<I',data,pos+8)[0]==1:
            raw=struct.unpack_from('<I',data,pos+12)[0]
        else:
            pos+=length
            continue
        return (raw>>16,(raw>>8)&255,raw&255)
    return None


def verify_launcher(data):
    expected=tuple(map(int,TARGET.split('.')))+(0,)
    for arch in CPUS:
        actual=minimum(data,arch)
        if actual!=expected:
            raise ValueError(f'Universal Setup {arch} requires {actual}, expected {expected}')


def inspect(root,arch):
    results={}
    for path in root.rglob('*'):
        if path.is_symlink() or not path.is_file():continue
        with path.open('rb') as handle:
            if handle.read(4) not in MAGICS:continue
            handle.seek(0)
            v=minimum(handle.read(),arch)
        if v: results[str(path.relative_to(root))]=v
    return results


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('arch',choices=CPUS)
    parser.add_argument('target')
    args=parser.parse_args()
    limit=tuple(int(i) for i in args.target.split('.'))
    limit=(*limit,0,0)[:3]
    if args.target!=TARGET: raise SystemExit('Unexpected deployment target')
    import plistlib
    app='Applications/QQ Daddy.app/Contents/'
    info=plistlib.loads((args.root/app/'Info.plist').read_bytes())
    if info.get('LSMinimumSystemVersion')!=TARGET: raise SystemExit('Application minimum mismatch')
    rows=inspect(args.root,args.arch)
    for name in ['QQ Daddy','QQ Daddy CLI']:
        if rows.get(app+'MacOS/'+name)!=limit: raise SystemExit('Launcher minimum mismatch: '+name)
    if not rows: raise SystemExit('No matching native binaries to verify')
    failures={k:v for k,v in rows.items() if v>limit}
    if failures:raise SystemExit(f'Binaries exceed requested macOS minimum {limit}: {failures}')
    print(f'{len(rows)} Mach-O binaries checked for {args.arch}; highest minimum {max(rows.values())}.')
