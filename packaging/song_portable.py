"""Portable native .song subset. Existing CLI optional for CPR/NPR via a temporary SMF."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from migration import VERSION
from native_session_read import execute
from studio_write import require, digest
from studio_transfer import transfer


def seed(count, demo=False):
    """A synthetic pair of equal-pitch trigger events per track, no musical material."""
    require(1<=count<=64,'Use 1..64 tracks')
    header=b'MThd'+struct.pack('>IHHH',6,int(count>1),count,480)
    def track(i):
        label=('QD Probe '+str(i+1)).encode('ascii')
        events=b'\0\xff\x03'+bytes([len(label)])+label
        if not i:
            events+=bytes.fromhex('00ff510307a12000ff580404021808')
        if demo:
            events+=bytes.fromhex('0090416078804100845890414881708041008740ff2f00')
        else:
            events+=bytes.fromhex('00903c508170803c008550903c508170803c008550ff2f00')
        return b'MTrk'+struct.pack('>I',len(events))+events
    return header+b''.join(track(i) for i in range(count))


def create_seed(path,count):
    p=Path(path).absolute()
    require(p.suffix.lower() in ('.mid','.midi'),'Choose a new MIDI path')
    b=seed(count)
    with p.open('xb') as f:
        f.write(b)
    return dict(version=VERSION,tracks=count,seed=str(p),next='Open this MIDI in the DAW, Save As a new .song, then close it.')


def run(q,cli):
    require(isinstance(q,dict),'Expected a JSON object')
    source=Path(q['source']).absolute()
    ext=source.suffix.lower()
    if ext=='.song':
        require(q['op'] in ('summary','query','gaps','apply','song.replace_notes'),'Unsupported SONG operation')
        return execute(source,q,VERSION)
    require(q.get('op')=='transfer' and q.get('format')=='song','Choose a native SONG destination')
    require(not set(q)-{'op','source','format','output_dir','song_template','song_template_sha256','song_source_sha256'},
            'Unsupported portable transfer option')
    parent=Path(q.get('output_dir',source.parent)).absolute()
    def convert(p,sha):
        return transfer(p,parent,q.get('song_template'),lambda _:None,q.get('song_template_sha256'),sha)
    if ext in ('.mid','.midi'):
        result=convert(source,q.get('song_source_sha256'))
    else:
        require(ext in ('.cpr','.npr') and cli,
                'For CPR/NPR use the installed QQ Daddy 1.5.54 CLI directly or pass --cli pointing to your installed QQ Daddy CLI.')
        h=digest(source)
        require(q.get('song_source_sha256',h)==h,'Source changed')
        parent.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(prefix='qd-midi-',dir=parent) as tmp:
            cmd=dict(op='transfer',source=str(source),format='mid',output_dir=tmp,presets_only=True)
            proc=subprocess.run([str(Path(cli).resolve(strict=True)),'--project-api','-'],
                input=json.dumps(cmd).encode(),capture_output=True,timeout=300)
            reply=json.loads(proc.stdout.decode('utf-8-sig'))
            require(proc.returncode==0,reply.get('error','Installed CLI failed to read source'))
            old=reply['result']
            mid=Path(old['project']).resolve(strict=True)
            require(mid.suffix.lower()=='.mid' and Path(tmp).resolve() in mid.parents and old.get('readback_verified')
                    and old.get('source_sha256')==h==digest(source),'Check the source and the CLI MIDI export')
            result=convert(mid,old['output_sha256'])
            result.update(source=str(source),source_sha256=h,via='temporary MIDI',reader_version=reply['version'],
                          midi_intermediate_sha256=old['output_sha256'],original_counts=old.get('source_counts'))
            if old.get('partial') or old.get('source_counts',{}).get('audio_events'):
                result.update(status='partial',partial=True)
            result['warnings']+=['使用已安装的 QQ Daddy CLI 提取临时 MIDI，精度由 MIDI 时间分辨率决定。']+old.get('warnings',[])
            p=Path(result['output_directory'])
            (p/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
            with (p/'迁徙说明.txt').open('a',encoding='utf8') as g:
                g.write('\n经临时 MIDI 提取。原工程音频、音源和混音不迁徙。详见转换结果.json。\n')
    return dict(version=VERSION,result=result)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--project-api',metavar='REQUEST.json or -')
    actions.add_argument('--make-seed',metavar='NEW.mid')
    actions.add_argument('--version',action='store_true')
    parser.add_argument('--tracks',type=int,default=1)
    parser.add_argument('--cli',help='Installed QQ Daddy CLI executable, only needed here for CPR/NPR input')
    args=parser.parse_args()
    if args.version:return dict(version=VERSION,scope='offline_song')
    if args.make_seed:return create_seed(args.make_seed,args.tracks)
    raw=sys.stdin.buffer.read() if args.project_api=='-' else Path(args.project_api).read_bytes()
    return run(json.loads(raw.decode('utf-8-sig')),args.cli)


if __name__=='__main__':
    try:
        print(json.dumps(main(),allow_nan=False))
    except Exception as e:
        print(json.dumps(dict(error=str(e),type=type(e).__name__,version=VERSION)))
        sys.exit(1)
