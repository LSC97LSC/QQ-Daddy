"""QQ Daddy offline CPR/NPR tempo alignment. Never writes the original or opens a DAW."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

from create_and_verify import INDEX, backend, require
from tempo_analysis import analyze, anchor_tempos, real

LEGACY = {'1.5.4', '1.5.5'}
SUPPORTED = LEGACY | {INDEX['version']}


def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as source:
        for block in iter(lambda:source.read(1<<20), b''):
            h.update(block)
    return h.hexdigest()


class Client:
    def __init__(self, cli):
        self.cmd = backend(cli, False)
        self.version = None

    def call(self, op, path, **opts):
        req = dict(op=op, source=str(path), **opts)
        proc = subprocess.run([*self.cmd,'--project-api','-'], input=json.dumps(req).encode(),
                              capture_output=True, timeout=180)
        try:
            data = json.loads(proc.stdout.decode('utf-8-sig'))
        except ValueError:
            raise ValueError('No CLI reply. Check --cli and folder access. '+proc.stderr.decode('utf8','replace')[:240])
        require(not proc.returncode and not data.get('error'), str(data.get('error','CLI failed'))[:500])
        ver = data['version']
        require(ver in SUPPORTED and self.version in (None, ver), 'Use the matching QQ Daddy CLI and kit.')
        self.version = ver
        return data

    def rows(self, path, sha, kind):
        offset=0
        while True:
            if kind is None:
                reply=self.call('gaps',path,limit=100,offset=offset)
            else:
                reply=self.call('query',path,kind=kind,limit=100,offset=offset)
            require(reply['source_sha256']==sha,'Source changed. Start from a stable saved copy.')
            yield from reply['items']
            nxt=reply['next_offset']
            if nxt is None:return
            require(nxt>offset,'Invalid cursor')
            offset=nxt

    def inventory(self, path):
        require(path.suffix.lower() in ('.cpr','.npr') and path.is_file(),'Choose a saved CPR or NPR')
        h=digest(path)
        info=self.call('summary',path)
        require(info['source_sha256']==h and info['ppq']==480,'Source changed or unsupported timing')
        by_id={}
        for row in self.rows(path,h,'audio'):
            rid=row['id']
            require(rid not in by_id and row['kind']=='audio','Duplicate audio ID')
            by_id[rid]=row
        require(info['counts'].get('audio',0)==len(by_id)>0,'Expected audio events. Recheck summary and gaps.')
        gaps=list(self.rows(path,h,None)) if info['gap_count'] else []
        require(len(gaps)==info['gap_count'],'Incomplete gap inventory')
        # An unreadable mixer section cannot obscure a direct clip. Unknown scope always blocks.
        info['blocking_gaps']=[g for g in gaps if not re.match(r'^t[0-9]+/(?:channel|automation|harmony) ',g)]
        info['other_gaps']=[g for g in gaps if re.match(r'^t[0-9]+/(?:channel|automation|harmony) ',g)]
        require(digest(path)==h,'File changed during inventory')
        return h,info,by_id


def key(row):
    starts={'start_tick','start_seconds'}.intersection(row['values'])
    return next(iter(starts)) if len(starts)==1 else None


def counts(info, rows):
    music=sum(key(r)=='start_tick' for r in rows.values())
    linear=sum(key(r)=='start_seconds' for r in rows.values())
    unknown=[k for k,r in rows.items() if not key(r) or not real(r.get('seconds'))]
    return dict(version=info['version'], source_sha256=info['source_sha256'],events=len(rows),
                musical=music,linear=linear,unknown_ids=unknown,gap_count=info['gap_count'],
                blocking_gaps=info['blocking_gaps'][:10],other_gaps=info['other_gaps'][:10])


def ensure_complete(info, rows):
    report=counts(info,rows)
    require(not report['unknown_ids'], 'No reliable timebase for '+str(report['unknown_ids'][:10]))
    require(not info['blocking_gaps'],'Check op=gaps before writing. Unverified audio or timing: '+
            str(info['blocking_gaps'][:5]))


def compare(old, new, tolerance):
    require(old.keys()==new.keys(),'Event IDs differ. Inspect manually.')
    delta={}
    for rid,row in old.items():
        dst=new[rid]
        field=key(row)
        require(field and field==key(dst) and row['track']==dst['track'],rid+': track or timebase changed')
        def preserved(r):
            return {k:v for k,v in r['values'].items() if k!=field}
        require(preserved(row)==preserved(dst),rid+': audio metadata changed')
        delta[rid]=dst['seconds']-row['seconds']
    worst=max(delta,key=lambda rid:abs(delta[rid]))
    moved=[k for k,v in delta.items() if abs(v)>tolerance]
    return dict(checked_events=len(old),max_error_seconds=abs(delta[worst]),worst_id=worst if delta[worst] else None,
                moved_count=len(moved),moved_ids=moved[:100],positions_verified=not moved,
                beat_grid_verified=False, host_playback_verified=False)


def read_map(path):
    job=json.loads(path.read_text(encoding='utf-8-sig'))
    require(isinstance(job,dict) and set(job) in ({'anchors'},{'tempos'}),
            'Supply a reviewed map with anchors OR tempos. Raw analysis is not approved beat timing.')
    points=anchor_tempos(job['anchors']) if 'anchors' in job else job['tempos']
    require(isinstance(points,list) and 1<=len(points)<=100000,'Check the step map')
    last=-1.
    for i,p in enumerate(points):
        require(type(p) is dict and set(p)=={'tick','bpm'} and real(p['tick']) and real(p['bpm'])
                and (p['tick']==0 if i==0 else p['tick']>last) and 1<=p['bpm']<=1000,
                'Invalid tempo point '+str(i))
        last=p['tick']
    return job,points


def readback_clock(client,path,h,points):
    table=list(client.rows(path,h,'tempo'))
    require(len(table)==len(points),'Unexpected tempo count')
    for saved,point in zip(table,points):
        v=saved['values']
        require(v['mode']==0 and not v['curve_flag'] and v['tick']==point['tick'] and real(saved.get('seconds'))
                and math.isclose(v['bpm'],point['bpm'],rel_tol=1e-6),'Unexpected clock readback')
    return table


def restore(client,stage,source,baseline,table,scratch,tolerance):
    """Old CLIs check against the previous neighbor positions. Recover in verified rounds."""
    before=baseline[2]
    by_track=defaultdict(list)
    for rid,row in before.items():
        by_track[rid.split('/')[0]].append(rid)
    for ids in by_track.values():
        ids.sort(key=lambda rid:int(rid.split('/e')[-1]))
    times=[r['seconds'] for r in table]
    todo={}
    for rid,r in before.items():
        if key(r)!='start_tick':continue
        s=r['seconds']
        at=table[max(0,bisect_right(times,s)-1)]
        todo[rid]=at['tick']+(s-at['seconds'])*480*at['values']['bpm']/60
    batches=[]
    while True:
        h,info,now=client.inventory(stage)
        ensure_complete(info,now)
        compare(before,now,tolerance)
        todo={rid:t for rid,t in todo.items() if abs(now[rid]['seconds']-before[rid]['seconds'])>tolerance}
        if not todo:return stage,batches
        moves=[]
        for ids in by_track.values():
            for i,rid in enumerate(ids):
                if rid not in todo:continue
                row=now[rid]
                require('start_tick' in row['writable'],rid+' has no writable start_tick')
                lo=now[ids[i-1]]['tick'] if i else 0
                hi=now[ids[i+1]]['tick'] if i+1<len(ids) else math.inf
                if lo<=todo[rid]<=hi:
                    moves.append(dict(id=rid,parameter='start_tick',expect=row['values']['start_tick'],value=todo[rid]))
        require(moves and len(batches)<256,'No safe progress within the original track boundaries. Use a linear-time copy.')
        moves=moves[:2048]
        dest=scratch()
        require(digest(source)==baseline[0],'Original changed. Read it again.')
        result=client.call('apply',stage,source_sha256=h,destination=str(dest),changes=moves)['result']
        require(digest(dest)==result['output_sha256'],'Staged copy changed')
        batches.append(len(moves))
        stage=dest



def align(client, source, dest, mapfile):
    require(dest.parent.resolve(strict=True)==source.parent and dest.suffix.lower()==source.suffix.lower(),
            'Write a new sibling with the same extension to keep relative media paths.')
    require(not os.path.lexists(dest),'Choose a new destination. Existing files are protected.')
    job,points=read_map(mapfile)
    base=client.inventory(source)
    h,info,rows=base
    ensure_complete(info,rows)
    legacy=client.version in LEGACY
    args=dict(tempos=points) if legacy else dict(job,preserve_audio_absolute_seconds=True)
    created=[]
    def scratch():
        name=source.with_name('qq-tempo-'+uuid4().hex+source.suffix)
        require(not os.path.lexists(name),'Staging collision')
        created.append(name)
        return name
    try:
        # Prove the directory is writable before invoking older CLI versions.
        with scratch().open('xb'):
            pass
        stage=scratch()
        receipt=client.call('set_tempo_map',source,source_sha256=h,destination=str(stage),**args)['result']
        saved=receipt['output_sha256']
        require(digest(stage)==saved,'Tempo copy changed')
        table=readback_clock(client,stage,saved,points)
        batches=[]
        if legacy:
            stage,batches=restore(client,stage,source,base,table,scratch,1.e-7)
        else:
            require(receipt['audio_timing']['positions_verified'],'Built-in audio checks failed')
        sha,summary,after=client.inventory(stage)
        ensure_complete(summary,after)
        require(readback_clock(client,stage,sha,points)==table,'Unexpected tempo changes during restore')
        require(info['other_gaps']==summary['other_gaps'],'Project inspection gaps changed')
        report=compare(rows,after,1.e-7)
        report.update(other_gap_count=len(info['other_gaps']),other_gaps=info['other_gaps'][:10])
        require(report['positions_verified'],'Audio moved. No output. '+str(report['moved_ids'][:8]))
        if 'anchors' in job:
            # Include the end anchor, which is implied by the last segment rather than a separate tempo event.
            errors=[]
            for i,mark in enumerate(job['anchors']):
                point=table[min(i,len(table)-1)]
                actual=point['seconds']+(mark['beat']*480-point['tick'])/480*60/point['values']['bpm']
                errors.append(abs(actual-mark['seconds']))
            report.update(checked_anchors=len(errors),max_anchor_error_seconds=max(errors))
            require(max(errors)<=.001,'Saved clock misses an approved anchor by over 1 ms. Review timing.')
        require(digest(source)==h and digest(stage)==sha,'Project changed. Read it again.')
        require(not os.path.lexists(dest),'Output already exists')
        if os.name=='nt':
            os.rename(stage,dest)
        else:
            os.link(stage,dest)
        require(digest(dest)==sha,'Final copy changed')
        return dict(report,cli_version=client.version, legacy_move_batches=batches,points=len(table),
                    source_sha256=h,output_sha256=sha,output=str(dest),tempo_readback=True)
    finally:
        for name in created:
            try:name.unlink(missing_ok=True)
            except OSError:print('Staging file retained: '+str(name),file=sys.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    for name in ('inspect','align','verify','analyze'):
        cmd=commands.add_parser(name)
        cmd.add_argument('source',type=Path)
        if name!='analyze':cmd.add_argument('--cli')
        if name=='analyze':
            cmd.add_argument('--bpm-hint',type=float)
            cmd.add_argument('--project-start-seconds',type=float,default=0.)
            cmd.add_argument('--out',type=Path)
        elif name=='align':
            cmd.add_argument('--map',required=True,type=Path)
            cmd.add_argument('--out',required=True,type=Path)
        elif name=='verify':
            cmd.add_argument('copy',type=Path)
    a=parser.parse_args()
    source=a.source.expanduser().resolve(strict=True)
    if a.command=='analyze':
        report=analyze(dict(source=str(source),bpm_hint=a.bpm_hint,project_start_seconds=a.project_start_seconds))
        if a.out:
            with a.out.open('x',encoding='utf-8') as out:
                json.dump(report,out,ensure_ascii=False,indent=2)
            report=dict(output=str(a.out),pulses=len(report['pulses_seconds']),sections=report['sections'],
                        review_required=True,downbeat_confirmed=False)
        return report
    client=Client(a.cli)
    if a.command=='align':
        return align(client,source,a.out.expanduser().absolute(),a.map)
    sha,info,rows=client.inventory(source)
    if a.command=='inspect':return counts(info,rows)
    other=a.copy.expanduser().resolve(strict=True)
    require(not source.samefile(other),'Compare the original to a separate copy')
    saved,summary,after=client.inventory(other)
    ensure_complete(info,rows)
    ensure_complete(summary,after)
    require(digest(source)==sha,'Original changed')
    require(info['other_gaps']==summary['other_gaps'],'Project inspection gaps changed')
    return dict(compare(rows,after,1.e-7),source_sha256=sha,output_sha256=saved,
                other_gap_count=len(info['other_gaps']),other_gaps=info['other_gaps'][:10])


if __name__=='__main__':
    try:
        reply=main()
        print(json.dumps(reply,ensure_ascii=True,allow_nan=False))
        if reply.get('positions_verified') is False:sys.exit(2)
    except (ValueError,TypeError,KeyError,OSError,subprocess.SubprocessError,ArithmeticError) as exc:
        print(json.dumps(dict(error=str(exc),action='Stop. Keep the original. Check map, CLI and folder.')))
        sys.exit(1)
