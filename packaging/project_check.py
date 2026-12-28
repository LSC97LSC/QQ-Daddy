"""QQ Daddy saved-project check. Standard library only. No host, writes or uploads except a requested NEW report."""
import argparse
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

FORMATS={'.cpr':'cpr','.npr':'npr','.mid':'mid','.midi':'mid','.dawproject':'dawproject'}
ISSUES=set('pattern_steps warp_layout text_encoding midi_layout sampler_layout timebase permission audio_layout channel_layout automation_layout unsupported_layout changed_during_read file_access unrecognized_layout unmapped_controller_points escaped_text'.split())

def find_cli(cli):
    if cli:
        p=Path(cli).expanduser().resolve(strict=True)
        if not p.is_file(): raise ValueError()
        return p
    paths=[]
    if os.environ.get('QQ_DADDY_CLI'):
        paths.append(Path(os.environ['QQ_DADDY_CLI']))
    if sys.platform=='darwin':
        for p in (Path.home()/'Applications',Path('/Applications')):
            for app in ('QQ Daddy','QQ Daddy Lite'):
                paths.append(p/(app+'.app')/'Contents/MacOS/QQ Daddy CLI')
    if os.name=='nt':
        import winreg
        for uid in ('82903194-D52C-4127-ACA4-CC925EC33C11','00482BD6-5A84-41EB-9E51-BA5A42770837'):
            key=r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{'+uid+'}_is1'
            for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
                for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
                    try:
                        with winreg.OpenKey(hive,key,0,winreg.KEY_READ|view) as k:
                            path=winreg.QueryValueEx(k,'InstallLocation')[0]
                        if path: paths.append(Path(path)/'QQ Daddy CLI.exe')
                    except OSError:
                        continue
        for base in ('D:/Program Files',os.environ.get('ProgramFiles','C:/Program Files')):
            for app in ('QQ Daddy','QQ Daddy Lite'):
                paths.append(Path(base)/app/'QQ Daddy CLI.exe')
    for p in paths:
        if p.is_absolute() and p.is_file():
            return p
    raise FileNotFoundError()

def invoke(cli, **q):
    p=subprocess.run([str(cli),'--project-api','-'],input=json.dumps(q).encode(),capture_output=True,timeout=150)
    try:
        result=json.loads(p.stdout)
    except ValueError:
        return {}
    return result if p.returncode==0 and isinstance(result,dict) and 'error' not in result else {}

def count(i):
    return i if type(i) is int and i>=0 else None

def choice(x,options,default='unknown'):
    return x if isinstance(x,str) and x in options.split() else default

def clean(stats,fmt):
    # Only the fields below may leave the CLI response. Never include exceptions, names or identifiers.
    cc=stats.get('cc_by_controller')
    result=dict(format=fmt,status=choice(stats.get('status'),'read partial unavailable','unavailable'),
                notes=count(stats.get('notes')),cc=count(stats.get('cc')),gap_count=count(stats.get('gap_count')),
                layout=choice(stats.get('layout'),'round_trip unconfirmed legacy_midi_lengths not_applicable'),
                issues={k:count(v) for k,v in stats.get('issues',{}).items() if k in ISSUES},
                cc_by_controller={str(n):count(cc[str(n)]) for n in range(128) if str(n) in cc} if isinstance(cc,dict) else None)
    if 'patterns' in stats: result['patterns']=count(stats['patterns'])
    if 'reader_warnings' in stats: result['reader_warnings']=count(stats['reader_warnings'])
    return result

def check(cli,paths):
    formats=[FORMATS[p.suffix.lower()] for p in paths]
    system=choice(platform.system(),'Windows Darwin Linux')
    arch=choice(platform.machine().lower(),'arm64 x86_64 amd64 aarch64')
    result=dict(schema=1,scope='aggregate_counts_only',platform=system,architecture=arch,
                host_playback_verified=False,live_host=False)
    pair=len(paths)==2
    ans=invoke(cli,op='diagnose_project',source=str(paths[0]),**({'compare_to':str(paths[1])} if pair else {}))
    if ans.get('scope')=='aggregate_counts_only':
        ver=ans.get('version')
        result.update(mode='diagnose_project',edition=choice(ans.get('edition'),'lite full'))
        rows=[clean(ans[k],fmt) for k,fmt in zip(('source_stats','comparison_stats'),formats)]
    else:
        # The older summary interface has no verified DAWproject or controller breakdown.
        ver=None
        rows=[]
        result.update(mode='summary_only',edition='unknown')
        for p,fmt in zip(paths,formats):
            data=invoke(cli,op='summary',source=str(p)) if fmt!='dawproject' else {}
            good=isinstance(data.get('counts'),dict) and count(data.get('gap_count')) is not None
            if good: ver=data.get('version')
            row=clean({},fmt)
            if good:
                row.update(status='partial' if data['gap_count'] or data.get('escaped_channel_text') else 'read',
                           notes=count(data['counts'].get('note',0)),cc=count(data['counts'].get('cc',0)),
                           gap_count=data['gap_count'])
            rows.append(row)
    result['version']=ver if isinstance(ver,str) and re.fullmatch(r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}',ver) else 'unknown'
    result['source_stats']=rows[0]
    if pair:
        a,b=rows
        result.update(comparison_stats=b,comparison='unknown')
        if all(r['status']!='unavailable' and r['notes'] is not None and r['cc'] is not None for r in rows):
            diff={k:b[k]-a[k] for k in ('notes','cc')}
            different=bool(diff['notes'] or diff['cc'])
            ac,bc=a['cc_by_controller'],b['cc_by_controller']
            if ac is not None and bc is not None:
                delta={k:bc.get(k,0)-ac.get(k,0) for k in sorted(set(ac)|set(bc),key=int) if bc.get(k,0)!=ac.get(k,0)}
                diff['cc_by_controller']=delta
                different|=bool(delta)
            result.update(observed_delta=diff,comparison=('counts_differ' if different else 'counts_match_only')
                          if a['status']==b['status']=='read' else 'incomplete')
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli',help='Path to QQ Daddy CLI. Specify it when multiple editions are installed.')
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--compare-to',type=Path)
    parser.add_argument('--report',type=Path,help='Optional new .json file. Never overwrites.')
    args=parser.parse_args()
    try:
        cli=find_cli(args.cli)
    except (FileNotFoundError,OSError,ValueError):
        parser.error('QQ Daddy CLI unavailable. Pass --cli with the path of the installed program.')
    paths=[p.expanduser().absolute() for p in (args.source,args.compare_to) if p is not None]
    for p in paths:
        if p.suffix.lower() not in FORMATS or str(p).replace(chr(92),'/').startswith('//') or p.is_symlink():
            parser.error('Choose a local CPR, NPR, MIDI or DAWproject file.')
    if args.report and args.report.suffix.lower()!='.json': parser.error('Choose a new .json file.')
    payload=json.dumps(check(cli,paths),indent=2,sort_keys=True)
    if args.report:
        with args.report.expanduser().open('x',encoding='utf8') as f: f.write(payload+'\n')
    print(payload)

if __name__=='__main__':
    try:
        main()
    except FileExistsError:
        sys.exit('Report exists. Choose a new name.')
    except subprocess.TimeoutExpired:
        sys.exit('CLI timeout. No diagnostic result.')
    except Exception:
        sys.exit('Cannot complete this check. Verify the CLI and local file permissions.')

