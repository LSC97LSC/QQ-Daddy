"""Create the standalone Agent variant of the cross-computer diagnostic.
Reuse the same synthetic A and B. Nothing from a DAW or a user project is packed.
"""
import argparse
from hashlib import sha256
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from build_cpr_roundtrip import validate

HERE=Path(__file__).resolve().parent

def package(source,work,output):
    with ZipFile(source) as prev:
        contents={}
        for k in ('A.mid','B.dawproject'):
            if prev.namelist().count(k)!=1 or prev.getinfo(k).file_size>1024*1024:raise ValueError(k)
            contents[k]=prev.read(k)
    with tempfile.TemporaryDirectory(dir=work,prefix='test-pair-') as d:
        folder=Path(d)
        for name,b in contents.items():(folder/name).write_bytes(b)
        validate(folder/'A.mid',folder/'B.dawproject')
    main=(HERE/'agent_crosscheck.py').read_text('utf8').replace('##MID##',sha256(contents['A.mid']).hexdigest()).replace('##EXCHANGE##',sha256(contents['B.dawproject']).hexdigest())
    reader=(HERE/'compare_smf.py').read_text('utf8')
    find='def compare(path):\n    _,ref=parse(Path(__file__).resolve().with_name(REFERENCE),True)'
    use='def compare(path,reference=None):\n    _,ref=parse(reference or Path(__file__).resolve().with_name(REFERENCE),True)'
    if reader.count(find)!=1:raise ValueError('Review SMF helper API before building')
    reader=reader.replace(find,use)
    files={'00-先读我.md':(HERE.parent/'Manuals/Cubase 跨机复测 - 给 Agent.md').read_bytes(),
           '__main__.py':main.encode('utf8'),'compare_smf.py':reader.encode('utf8'),
           'project_check.py':(HERE/'project_check.py').read_bytes(),**contents}
    if output.suffix.lower()!='.zip':raise ValueError('Use a new ZIP name')
    for k,v in files.items():
        if k.endswith('.py'):compile(v,k,'exec')
    with ZipFile(output,'x') as z:
        for k,v in files.items():
            entry=ZipInfo(k)
            entry.compress_type=ZIP_DEFLATED
            z.writestr(entry,v)
    with ZipFile(output) as z:
        if z.namelist()!=list(files) or z.testzip() or any(z.read(k)!=v for k,v in files.items()):
            raise ValueError('Check output package')
    return sha256(output.read_bytes()).hexdigest()

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--input',required=True,type=Path,help='Trusted original synthetic diagnostic ZIP')
    p.add_argument('--work',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args()
    print(package(args.input,args.work,args.output))

