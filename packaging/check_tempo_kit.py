"""Offline smoke test of a delivered QQ Daddy Agent kit, not the source tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test(kit, cli, wd, legacy=None):
    wd.mkdir(exist_ok=False)
    env={k:v for k,v in os.environ.items() if k!='PYTHONPATH' and not k.startswith('QQ_DADDY_')}
    env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1')
    with zipfile.ZipFile(kit) as z:
        names=z.namelist()
        assert len(set(names))==len(names) and not z.testzip()
        assert all(not Path(n).is_absolute() and '..' not in Path(n).parts for n in names)
        index=json.loads(z.read('Agent接口索引.json'))
        entry=index['tempo_alignment']
        guide=z.read(index['guide']).decode('utf8')
        assert entry['guide'] in guide and entry['guide'] in z.read('00-先读我.md').decode('utf8')
        assert index['cli']['edition_has_stems']==('stems.split' in guide)
        assert set(entry['mcp_offline'])<={item['name'] for item in index['mcp']['tools']}
        assert {'05-Cubase 14 Drum Machine.md','drum_machine14.py','Melody.cpr','create_and_verify.py'}<=set(names)
        z.extractall(wd)
    def run(args,ok=True,parse=True):
        p=subprocess.run([sys.executable,'-B','-X','utf8',*args],cwd=wd,capture_output=True,env=env,timeout=180)
        assert (p.returncode==0)==ok, (args,p.returncode,p.stdout[-500:],p.stderr[-500:])
        if parse:return json.loads(p.stdout)
    def tempo(*args,program=cli,ok=True):
        tail=[] if args[0]=='analyze' else ['--cli',str(program)]
        return run(['cpr_tempo.py',*args,*tail],ok=ok)
    src='TempoDemo.cpr'
    dest='TempoDemo-aligned.cpr'
    src_hash=digest(wd/src)
    info=tempo('inspect',src)
    assert info['version']==index['version'] and info['musical']==3 and info['linear']==1 and not info['gap_count']
    proposal=tempo('analyze','tempo-click.wav','--out','proposal.json')
    assert proposal['review_required'] and not proposal['downbeat_confirmed'] and proposal['pulses']==16
    speeds=[s['bpm'] for s in proposal['sections']]
    assert speeds==[120,96]
    rejected=tempo('align',src,'--map','proposal.json','--out',dest,ok=False)
    assert 'reviewed' in rejected['error'] and not (wd/dest).exists()
    args=['align',src,'--map','tempo-map.json','--out',dest]
    first=tempo(*args)
    assert first['tempo_readback'] and first['checked_anchors']==3 and first['max_anchor_error_seconds']<=.001
    assert not first['legacy_move_batches'] and first['positions_verified'] and first['checked_events']==4
    again=tempo('verify',src,dest)
    assert again['positions_verified'] and again['checked_events']==4 and not again['moved_count']
    assert not again['host_playback_verified'] and not again['beat_grid_verified']
    assert 'destination' in tempo(*args,ok=False)['error']
    assert first['output_sha256']==digest(wd/dest) and src_hash==digest(wd/src)
    proof=dict(product=index['product'],version=index['version'],zip_sha256=digest(kit),cli_sha256=digest(cli),
               entries=len(names),tempos=speeds,anchors=first['checked_anchors'],events=again['checked_events'],
               max_error_seconds=again['max_error_seconds'],proposal_rejected=True,overwrite_rejected=True)
    if legacy:
        old=tempo(*args[:-1],'legacy.cpr',program=legacy)
        assert old['legacy_move_batches']==[1,1,1] and old['positions_verified']
        assert old['output_sha256']==first['output_sha256']
        proof.update(legacy=old['cli_version'],legacy_batches=old['legacy_move_batches'],same_output=True)
    assert not list(wd.glob('qq-tempo-*'))
    run(['create_and_verify.py','score.json','New.cpr','--cli',str(cli)],parse=False)
    run(['drum_machine14.py','demo','--out','DrumDemo'],parse=False)
    run(['drum_machine14.py','verify','DrumDemo'],parse=False)
    return dict(proof,create_cpr=True,drum_machine_14=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kit',type=Path)
    parser.add_argument('cli',type=Path)
    parser.add_argument('--legacy',type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(test(args.kit.resolve(),args.cli.resolve(),Path(tmp)/'对拍 Demo',
                         args.legacy.resolve() if args.legacy else None)))
