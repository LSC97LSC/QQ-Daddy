"""Offline REAPER quick start. Pass the QQ Daddy CLI executable and either a new demo folder or a saved RPP.
No DAW launch, rendering, plug-in loading or edits to a supplied project.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cli',type=Path,required=True)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--demo',type=Path,help='New, empty demonstration folder to create')
    group.add_argument('--source',type=Path,help='Read only. Inspect counts and the first page of tracks.')
    a=p.parse_args()
    def cli(op,**args):
        proc=subprocess.run([str(a.cli.resolve(strict=True)),'--project-api','-'],
            input=json.dumps(dict(op=op,**args),ensure_ascii=False).encode('utf8'),
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90)
        if not proc.stdout:raise RuntimeError('Check the executable. Use QQ Daddy CLI, version 1.5.37 or later.')
        result=json.loads(proc.stdout.decode('utf-8-sig'))
        if proc.returncode:raise RuntimeError(result.get('error','CLI error'))
        if tuple(int(x) for x in result['version'].split('.')[:3])<(1,5,37):
            raise RuntimeError('Use QQ Daddy CLI 1.5.37 or later')
        return result
    if a.source:
        source=a.source.resolve(strict=True)
        if source.suffix.lower()!='.rpp':raise ValueError('Use a saved .rpp')
        info=cli('summary',source=str(source))
        tracks=cli('query',source=str(source),kind='track')
        if tracks['source_sha256']!=info['source_sha256']:raise ValueError('Source changed. Repeat.')
        print(json.dumps(dict(summary=info,tracks=tracks,read_only=True),ensure_ascii=False,indent=2))
        return
    d=a.demo.absolute()
    d.mkdir(parents=True,exist_ok=False)
    seed=str(d/'Start.rpp')
    dest=str(d/'Edited.rpp')
    event=dict(kind='note',pitch=60,channel=1,velocity=72,start_tick=0,duration_ticks=240)
    item=dict(type='midi',ppq=960,length_ticks=3840,events=[event])
    cli('reaper.create',destination=seed,tracks=[dict(name='Test',items=[item])])
    info=cli('summary',source=seed)
    n=cli('query',source=seed,kind='note')['items'][0]
    if 'velocity' not in n['writable']:raise ValueError('Expected an editable note')
    result=cli('reaper.events',source=seed,source_sha256=info['source_sha256'],destination=dest,
        changes=[dict(id=n['id'],parameter='velocity',expect=n['values']['velocity'],value=96)],
        insert=[dict(kind='cc',clip_id=n['values']['clip_id'],channel=1,start_tick=0,controller=11,value=80),
                dict(kind='automation',track=n['track'],lane='volume',seconds=0,value=1),
                dict(kind='automation',track=n['track'],lane='volume',seconds=1,value=.5)])
    rows=cli('query',source=dest)
    bykind={k:[i['values'] for i in rows['items'] if i['kind']==k] for k in ('note','cc','automation')}
    if not (rows['source_sha256']==result['result']['destination_sha256'] and
            hashlib.sha256(Path(seed).read_bytes()).hexdigest()==info['source_sha256'] and
            bykind['note'][0]['velocity']==96 and bykind['cc'][0]['value']==80 and
            [pt['value'] for pt in bykind['automation']]==[1,.5]):
        raise ValueError('File readback mismatch')
    print(json.dumps(dict(version=info['version'],verified=True,changes=4,original_unchanged=True,
                          host_launched=False,plugin_loaded=False,output=dest),ensure_ascii=False))


if __name__=='__main__':
    main()
