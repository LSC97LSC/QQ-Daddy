"""Make one local Logic reader kit. A kit with a prior baseline is private to the reporter."""
import argparse
import io
import json
from pathlib import Path
import re
import zipfile

from logic_recheck import NAMES, projectdata_match, output_match

DOCS=Path(__file__).resolve().parents[1]/'Manuals'
PUBLIC=('QQ Daddy Logic.pyz','logic_recheck.py','19-Logic原生工程读取与复测.md','Logic-THIRD-PARTY.txt')


def unique(pairs):
    data=dict(pairs)
    if len(data)!=len(pairs):
        raise ValueError('duplicate field')
    return data


def baseline(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>2*1024*1024:
        raise ValueError('invalid prior report')
    with path.open('rb') as f:
        raw=f.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:
        raise ValueError('prior report too large')
    doc=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique)
    if (not isinstance(doc,dict) or doc.get('format') not in ('cpr','npr') or
            not isinstance(doc.get('version'),str) or not re.fullmatch(r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,4}',doc['version']) or
            not isinstance(doc.get('source_sha256'),str) or not re.fullmatch('[a-fA-F0-9]{64}',doc['source_sha256']) or
            not isinstance(doc.get('logic_arrangement'),dict) or not isinstance(doc.get('source_counts'),dict)):
        raise ValueError('expected a prior Logic to CPR/NPR report')
    old=doc['source_counts']
    counts={}
    for key in NAMES:
        if key=='midi_programs' and key not in old:
            continue
        val=doc.get(key) if key=='tracks' else old.get(key)
        if type(val) is not int or not 0<=val<=250000:
            raise ValueError('invalid prior count')
        counts[key]=val
    tracks=counts.pop('tracks')
    if tracks!=sum(counts[k] for k in ('midi_tracks','audio_tracks','empty_tracks')):
        raise ValueError('invalid prior track totals')
    extra={}
    if 'output_sha256' in doc:
        h=doc['output_sha256']
        if not isinstance(h,str) or not re.fullmatch('[a-fA-F0-9]{64}',h):raise ValueError('invalid output fingerprint')
        extra['output_match']=output_match(h)
    return dict(format=doc['format'],version=doc['version'],tracks=tracks,source_counts=counts,**extra,
                projectdata_match=projectdata_match(doc['source_sha256']))


def build(agent,output,previous=None):
    guide='Logic 原工程对照 - 给 Agent.md' if previous else 'Logic 原生工程复测 - 给 Agent.md'
    files={'00-给 Agent 读.md':(DOCS/guide).read_bytes()}
    with zipfile.ZipFile(agent) as src:
        version=json.loads(src.read('Agent接口索引.json'))['version']
        for member in PUBLIC:
            if src.namelist().count(member)!=1:
                raise ValueError('incomplete Agent ZIP')
            files[member]=src.read(member)
    with zipfile.ZipFile(io.BytesIO(files[PUBLIC[0]])) as reader:
        if (reader.testzip() or json.loads(reader.read('tools.json'))['version']!=version
                or version.encode('ascii') not in files['00-给 Agent 读.md']
                or files['logic_recheck.py']!=Path(__file__).with_name('logic_recheck.py').read_bytes()):
            raise ValueError('use matching editions and versions')
    if previous:
        files['上次计数.json']=json.dumps(baseline(previous),indent=2).encode('ascii')
        # Do not offer a second set of instructions that starts with the synthetic fixture.
        del files['19-Logic原生工程读取与复测.md']
        script=files['logic_recheck.py']
        if script.count(b'ORIGINAL_ONLY=False')!=1:
            raise ValueError('missing original-project mode')
        files['logic_recheck.py']=script.replace(b'ORIGINAL_ONLY=False',b'ORIGINAL_ONLY=True')
    with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED) as z:
        for key,content in files.items():
            z.writestr(key,content)
    with zipfile.ZipFile(output) as z:
        if z.namelist()!=list(files) or any(z.read(k)!=data for k,data in files.items()):
            raise RuntimeError('kit verification failed')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--agent',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--previous',type=Path,help='Private kit only. Do not distribute with the product.')
    args=parser.parse_args()
    build(args.agent,args.output,args.previous)
