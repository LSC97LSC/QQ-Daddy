"""Isolated CLI example for QQ Daddy 1.4.66+. Requires a trusted local VST3 instrument and preset."""
import argparse
import json
from pathlib import Path
import subprocess


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('cli',type=Path)
    ap.add_argument('instrument',help='exact plugin name returned by instrument.discover')
    ap.add_argument('preset',help='exact file stem or internal program name')
    ap.add_argument('folder',type=Path,help='new, empty output directory to create')
    ap.add_argument('--program',action='store_true',help='look up a public program instead of files')
    ap.add_argument('--directory',type=Path,help='search this local directory only')
    ap.add_argument('--parameter',help='exact offline parameter name, no default edits')
    ap.add_argument('--value',type=float,help='requested normalized value 0..1')
    args=ap.parse_args()
    if bool(args.parameter)!=(args.value is not None) or (args.value is not None and not 0<=args.value<=1):
        ap.error('Specify both --parameter and --value in [0,1], or neither')
    if args.program and args.directory:ap.error('Use either --program or --directory')
    cli=args.cli.resolve(strict=True)
    def call(op,**q):
        data=json.dumps(dict(op='instrument.'+op,**q),ensure_ascii=False).encode('utf8')
        p=subprocess.run([str(cli),'--project-api','-'],input=data,capture_output=True)
        r=json.loads(p.stdout.decode('utf8'))
        if p.returncode or 'error' in r:raise RuntimeError(r.get('error','CLI failed'))
        return r
    def one(result,field='items'):
        if result['total']!=1:
            print(json.dumps(result[field][:6],ensure_ascii=False,indent=2))
            raise ValueError('Expected one result. Narrow the search before loading or editing.')
        return result[field][0]
    info=one(call('discover',query=args.instrument,exact=True))
    cid=info['cid']
    probe=call('probe',cid=cid)
    filters={'origin':'program'} if args.program else {}
    if args.directory:filters['directory']=str(args.directory.resolve(strict=True))
    item=one(call('presets',query=args.preset,exact=True,cid=cid,**filters))
    dst=args.folder.resolve()
    dst.mkdir(exist_ok=False)
    first=call('load',preset_id=item['preset_id'],destination=str(dst/'A.vstpreset'))
    if not first['verified']:raise RuntimeError('Preset identity unverified')
    notes=[dict(pitch=60,start=.1,duration=.6,velocity=95,channel=1)]
    results=dict(plugin=info['plugin'],vendor=info['vendor'],version=probe['version'],cid=cid,
                 file=item['file_name'],catalog_name=item['internal_name'],verified_name=first['internal_name'],
                 identity=first['identity_check'],notes=notes)
    def listen(file,label):
        q=dict(source=file,track_id='preset')
        rows=call('parameters',**q,all=True,limit=10)
        key=dict(**q,cid=cid,source_sha256=rows['source_sha256'])
        audio=call('audition',**key,notes=notes,seconds=1.2,destination=str(dst/(label+'.wav')))
        results[label]=dict(sha256=key['source_sha256'],parameter_count=rows['total'],metrics=audio['metrics'],
                            warnings=audio['warnings'])
        return key
    a=listen(first['source'],'A')
    if args.parameter:
        row=one(call('parameters',source=a['source'],track_id='preset',name=args.parameter,exact=True,all=True),'parameters')
        if not row['writable'] or row['program_change']:raise ValueError('Not an editable knob')
        change=dict(id=row['id'],name=row['name'],unit=row['unit'],before=row['value'],value=args.value)
        edit=call('set',**a,changes=[change],destination=str(dst/'B.vstpreset'))
        if not edit['verified']:raise RuntimeError('Edit unverified')
        b=listen(edit['destination'],'B')
        check=one(call('parameters',source=b['source'],track_id='preset',id=row['id'],all=True),'parameters')
        if b['source_sha256']!=edit['destination_sha256'] or abs(check['value']-edit['changes'][0]['readback'])>1e-5:
            raise RuntimeError('Saved copy readback mismatch')
        results['changes']=edit['changes']
        levels=[results[k]['metrics']['rms_dbfs'] for k in ('A','B')]
        if None not in levels:results['rms_delta_db']=round(levels[1]-levels[0],4)
    text=json.dumps(results,ensure_ascii=False,indent=2)
    (dst/'receipt.json').write_text(text,encoding='utf8')
    print(text)

if __name__=='__main__':main()
