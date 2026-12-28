"""Private Mac synthetic QA exercise, using both CLI source entry points. No local DAW needed."""
from pathlib import Path
import sys,os,json,zipfile,shlex,shutil,subprocess,hashlib,platform
root=Path(os.environ['QQ_SOURCE'])
wd=Path(sys.argv[1]).resolve()
def run(*cmd):
    p=subprocess.run([sys.executable,'-B',*map(str,cmd)],capture_output=True,timeout=300)
    if p.returncode:raise RuntimeError(p.returncode,p.stderr[-600:],p.stdout[-250:])
    return p.stdout
for tag in ('full','lite'):
    work=wd/tag
    work.mkdir()
    with zipfile.ZipFile(root/'packaging/agent-kits'/tag/'请把这个喂给agent.zip') as kit:
        (work/'Melody.cpr').write_bytes(kit.read('Melody.cpr'))
    for helper in ('create_and_verify.py','cpr_parts.py','project_check.py','cpr_restore_cc.py'):
        shutil.copyfile(root/'packaging'/helper,work/helper)
    (work/'Agent接口索引.json').write_text(json.dumps(dict(product='QQ Daddy' if tag=='full' else 'QQ Daddy Lite',version='1.5.19')),'utf8')
    cli=wd/(tag+'.app')/'Contents/MacOS/QQ Daddy CLI'
    assert cli.is_file()
    demo=work/'练习 14'
    result=json.loads(run(work/'cpr_parts.py','--demo',demo,'--cli',cli))
    assert result['verified'] and result['requests']==11 and result['notes']==result['cc']==4
    report=work/'对照 01.json'
    chk=json.loads(run(work/'project_check.py','--source',demo/'01.cpr','--compare-to',demo/'04.cpr','--report',report,'--cli',cli))
    assert chk==json.loads(report.read_bytes()) and chk['edition']==tag and chk['observed_delta']['notes']==chk['observed_delta']['cc']==3
    assert 'Demo' not in str(chk) and 'sha256' not in str(chk)
    fix=json.loads(run(work/'cpr_restore_cc.py','--demo',work/'CC 练习','--cli',cli))
    assert fix['verified'] and fix['inputs_unchanged'] and fix['added_cc']==fix['note_channels_changed']==1
    assert fix['tracks'][0]['output_check']=='fixed_override' and not fix['track_output_changed']
    print('PASS Agent exercises, local report, controller restore and route check',tag,platform.machine(),flush=True)

    m=json.loads(run(work/'cpr_restore_cc.py','--demo-merge',work/'分段合并','--cli',cli))
    assert m['verified'] and m['added_cc']==3 and m['total_cc']==5 and m['repeat_check']=='nothing_missing'
    print('PASS Agent merge exercise',tag,platform.machine(),flush=True)

    # Local compatibility stub. The old CLI rejected the new operation before identifying itself.
    stub=work/'old-cli'
    stub.write_text('#!/bin/bash\nexec '+shlex.quote(sys.executable)+' -B '+shlex.quote(str(work/'stub.py'))+' "$@"\n',encoding='utf8')
    stub.chmod(0o700)
    (work/'stub.py').write_text('import json,sys\nq=json.load(sys.stdin)\nif q["op"]=="instrument.help": print(json.dumps({"version":"1.5.15"}))\nelse: print(json.dumps({"error":"Unknown operation","type":"ValueError"}));sys.exit(1)\n',encoding='utf8')
    blocked=work/'should-not-be-created'
    old=subprocess.run([sys.executable,'-B',str(work/'cpr_restore_cc.py'),'--cli',str(stub),'--demo-merge',str(blocked)],capture_output=True,timeout=30)
    assert old.returncode and not blocked.exists() and all(v in old.stderr for v in [b'1.5.15',b'1.5.19',b'--cli'])
    print('PASS simulated CLI version mismatch',tag,platform.machine(),flush=True)
