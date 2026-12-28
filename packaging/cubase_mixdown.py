"""Offline plan and file verification for a single Cubase Audio Mixdown export."""
import argparse
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import wave


def cli(exe, op, **args):
    request=json.dumps(dict(op=op,**args),ensure_ascii=False).encode()
    r=subprocess.run([str(exe),'--project-api','-'],input=request,capture_output=True,timeout=900)
    if r.returncode:
        raise ValueError((r.stderr or r.stdout).decode('utf8','replace')[:600])
    result=json.loads(r.stdout)
    if result.get('version')!='1.5.15':
        raise ValueError('Use the matching QQ Daddy 1.5.15 CLI')
    return result


def prepare(exe,source,output,bus,rate,encoding,realtime,live,required_last_insert=None):
    src=str(source.resolve(strict=True))
    summary=cli(exe,'summary',source=src)
    kw=dict(state='saved')
    if required_last_insert:
        kw['required_last_insert']=required_last_insert
    if live is not None:
        kw=dict(state='live',left_seconds=live[0],right_seconds=live[1])
    r=cli(exe,'mixdown.preflight',source=src,source_sha256=summary['source_sha256'],
          output=str(output.absolute()),bus=bus,sample_rate=rate,encoding=encoding,realtime=realtime,**kw)
    r['gap_count']=summary.get('gap_count')
    if not r.get('ready'):
        raise ValueError(json.dumps(r,ensure_ascii=False))
    return r


def check(exe,r,reference=None):
    plan=r['plan']
    if cli(exe,'summary',source=plan['source'])['source_sha256']!=plan['source_sha256']:
        raise ValueError('Saved CPR changed since preflight. Recheck the source and export.')
    file=Path(plan['output'])
    def stamp():
        s=file.stat()
        return s.st_size,s.st_mtime_ns,s.st_ino
    before=stamp()
    if not before[0]:
        raise ValueError('Empty placeholder. Wait for Cubase.')
    time.sleep(2)
    if stamp()!=before:
        raise ValueError('Output is still changing.')
    opts={k:plan[k] for k in ('output','sample_rate','encoding','left_seconds','right_seconds')}
    if reference is not None:
        opts['reference']=str(reference.resolve(strict=True))
    result=cli(exe,'mixdown.verify',**opts)
    if stamp()!=before or cli(exe,'summary',source=plan['source'])['source_sha256']!=plan['source_sha256']:
        raise ValueError('Source or output changed. Do not deliver yet.')
    return result


def demo(exe):
    with tempfile.TemporaryDirectory(prefix='QQD-Mixdown-') as temp:
        wav=Path(temp)/'Demo.wav'
        result=prepare(exe,Path(__file__).with_name('Melody.cpr'),wav,'Stereo Out',48000,'PCM_16',False,(0,1))
        with wave.open(str(wav),'wb') as f:
            f.setparams((2,2,48000,48000,'NONE','not compressed'))
            f.writeframes(b''.join(struct.pack('<hh',v,-v) for i in range(48000)
                                   for v in [int(10000*math.sin(i*2*math.pi*440/48000))]))
        verified=check(exe,result)
        return dict(example='synthetic_tone_only',cubase_opened=False,host_export_tested=False,
                    file_verified=verified['file_verified'],frames=verified['frames'],channels=verified['channels'])


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cli',required=True,type=Path,help='Trusted, installed QQ Daddy CLI executable')
    sub=ap.add_subparsers(dest='command',required=True)
    sub.add_parser('demo')
    p=sub.add_parser('plan')
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('receipt',type=Path,help='New JSON file for verification')
    p.add_argument('--bus',required=True)
    p.add_argument('--rate',type=int,required=True)
    p.add_argument('--required-last-insert',help='Exact name of the last active insert saved on the output bus')
    p.add_argument('--encoding',choices=['PCM_16','PCM_24','FLOAT','MP3_320'],required=True)
    p.add_argument('--live-seconds',nargs=2,type=float,metavar=('LEFT','RIGHT'))
    p.add_argument('--realtime',action='store_true')
    c=sub.add_parser('check')
    c.add_argument('receipt',type=Path)
    c.add_argument('--finished',required=True,action='store_true',help='Cubase has finished exporting')
    c.add_argument('--reference',type=Path,help='Independent aligned WAV export from Cubase')
    a=ap.parse_args()
    exe=a.cli.resolve(strict=True)
    if a.command=='plan':
        if a.receipt.suffix.lower()!='.json':
            raise ValueError('Choose a fresh .json receipt path')
        result=prepare(exe,a.source,a.output,a.bus,a.rate,a.encoding,a.realtime,a.live_seconds,a.required_last_insert)
        with a.receipt.open('x',encoding='utf8') as f:
            json.dump(result,f,ensure_ascii=False,indent=2)
    elif a.command=='check':
        result=check(exe,json.loads(a.receipt.read_bytes()),a.reference)
    else:
        result=demo(exe)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main()
    except Exception as e:
        print(json.dumps(dict(error=str(e)),ensure_ascii=False),file=sys.stderr)
        sys.exit(1)

