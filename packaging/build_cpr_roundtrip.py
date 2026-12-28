"""Build the independent Cubase import test from synthetic events only. Never package a CPR."""
import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
from compare_smf import parse,REFERENCE_SHA256

HERE=Path(__file__).resolve().parent

def validate(a,b):
    ppq,tracks=parse(a)
    if hashlib.sha256(a.read_bytes()).hexdigest()!=REFERENCE_SHA256 or len(tracks)!=21:
        raise ValueError('The standard MIDI reference changed. Check the events and reference hash first.')
    with ZipFile(b) as q:
        if sorted(q.namelist())!=['metadata.xml','project.xml']:raise ValueError('Expected a media-free exchange file')
        data=q.read('project.xml')
        meta=q.read('metadata.xml')
        if any(k in data+meta for k in (b':/',b':\\',b'/Users/',b'/Volumes/',b'file:',b'\\\\')):
            raise ValueError('Unexpected filesystem reference')
        root=ET.fromstring(data)
    def time(s):
        ticks=float(s)*ppq
        if abs(round(ticks)-ticks)>1e-5:raise ValueError('Grid mismatch')
        return Fraction(round(ticks),ppq)
    def normalized(s):
        return round(127*float(s))
    observed=[]
    for lane in root.findall('./Arrangement/Lanes/Lanes'):
        leaf=[]
        for clip in lane.findall('Clips/Clip'):
            for n in clip.findall('Notes/Note'):
                start=time(clip.attrib['time'])+time(n.attrib['time'])
                channel=1+int(n.attrib['channel'])
                key=int(n.attrib['key'])
                leaf.append(('on',start,channel,key,normalized(n.attrib['vel'])))
                leaf.append(('off',start+time(n.attrib['duration']),channel,key,0))
        for seq in lane.findall('Points'):
            target=seq.find('Target')
            if target is None or target.get('expression')!='channelController':
                raise ValueError('Unexpected controller representation')
            for point in seq.findall('RealPoint'):
                leaf.append(('cc',time(point.attrib['time']),1+int(target.attrib['channel']),
                             int(target.attrib['controller']),normalized(point.attrib['value'])))
        if leaf:observed.append(tuple(sorted(leaf)))
    if observed!=tracks:raise ValueError('Inputs differ by track, timing or event')

def bundle(a,b):
    validate(a,b)
    return {'00-复测说明.md':(HERE.parent/'Manuals/Cubase 跨机复测说明.md').read_bytes(),
            'A.mid':a.read_bytes(),'B.dawproject':b.read_bytes(),
            'project_check.py':(HERE/'project_check.py').read_bytes(),
            'compare_smf.py':(HERE/'compare_smf.py').read_bytes()}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cli',type=Path,required=True)
    p.add_argument('--work',type=Path,required=True,help='Existing test workspace')
    p.add_argument('--output',type=Path,required=True,help='New ZIP')
    args=p.parse_args()
    if args.output.suffix.lower()!='.zip' or args.output.exists():
        p.error('Choose a new ZIP')
    d=Path(tempfile.mkdtemp(dir=args.work.resolve(strict=True),prefix='synthetic-'))
    cli=args.cli.resolve(strict=True)
    subprocess.run([sys.executable,'-B',str(HERE/'check_cpr_scale.py'),'--cli',str(cli),'--output',str(d)],check=True,timeout=600)
    src,=d.glob('count-test-*/21.cpr')
    def convert(fmt):
        q=json.dumps(dict(op='transfer',source=str(src),format=fmt,output_dir=str(d))).encode()
        res=json.loads(subprocess.check_output([str(cli),'--project-api','-'],input=q,timeout=180))['result']
        f=Path(res['project']).resolve(strict=True)
        if not f.is_relative_to(d) or f.suffix.lower()!='.'+fmt:raise ValueError('Unexpected output path')
        return f
    files=bundle(convert('mid'),convert('dawproject'))
    with ZipFile(args.output,'x') as z:
        for name,data in files.items():
            slot=ZipInfo(name)
            slot.compress_type=ZIP_DEFLATED
            z.writestr(slot,data)
    with ZipFile(args.output) as z:
        if z.testzip() or z.namelist()!=list(files):raise ValueError('Reopen failed')
    print('PASS synthetic import package',hashlib.sha256(args.output.read_bytes()).hexdigest())

if __name__=='__main__':
    main()

