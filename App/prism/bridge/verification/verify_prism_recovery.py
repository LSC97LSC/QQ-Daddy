"""Test real worker files, kill a private licensed worker and cold-open QQ ARA without Prism."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
from uuid import uuid4

import numpy as np
import psutil
import soundfile as sf

app=Path(__file__).resolve().parents[3]
sys.path[0:0]=[str(app),str(app/'prism')]
from native_review import reference_state
from pitch_capture import query
from verify_pitch_fidelity import matrix

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def wait_file(p,proc,timeout=60):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        if p.is_file():return
        if proc.poll() is not None:raise RuntimeError(f'Child exited {proc.returncode} before producing {p}')
        time.sleep(.04)
    raise TimeoutError(p)

def run(args):
    root=args.output.resolve();root.mkdir();bundle=args.bundle.resolve();host=args.host.resolve()
    reference=args.archives.resolve();notescore=json.loads(args.score.read_bytes())
    worker=bundle/'Contents/Resources/PrismBridgeWorker.exe'
    plugin=Path(os.environ['CommonProgramFiles'])/'VST3/Prism.vst3'
    bare=root/'bare'/bundle.name
    shutil.copytree(bundle,bare,ignore=shutil.ignore_patterns('PrismBridgeWorker.exe'))
    assert not (bare/'Contents/Resources/PrismBridgeWorker.exe').exists()
    vendor_binary=plugin/'Contents/x86_64-win/Prism.vst3'
    report={'plugin_sha256':sha((bare/'Contents/x86_64-win/QQ Daddy.vst3').read_bytes()),
            'original_plugin_sha256':sha(vendor_binary.read_bytes()),'worker_sha256':sha(worker.read_bytes()),'direct':{}}
    for key in ('single-melody','digital-silence'):
        capture=root/(key+'-worker');capture.mkdir()
        wav=reference/(key+'.wav');initial=root/(key+'-initial')
        with (root/(key+'.log')).open('wb') as log:
            cmd=[str(worker),str(wav),str(initial),'--bridge-session',str(capture),'--hidden','--plugin',str(plugin),
                 '--wait','45','--parent-pid',str(os.getpid())]
            p=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                wait_file(capture/'pitch-native.json',p);wait_file(capture/'current-notes.tsv',p)
                doc=json.loads((capture/'pitch-native.json').read_bytes());meta,ref=matrix((reference/('prism-'+key)/'document.ara').read_bytes())
                assert doc['pitch_native']['sha256']==sha(ref.tobytes())
                for row in range(88):
                    checked=query(doc,capture/'Review.qqscore',{'row':row,'count':4096})
                    assert bytes.fromhex(''.join(checked['float32_le_hex']))==ref[row].tobytes()
                with (capture/'current-notes.tsv').open(encoding='utf8') as f: events=list(csv.DictReader(f,delimiter='\t'))
                assert len(events)==(3 if key=='single-melody' else 0)
                assert len(doc.get('prism_unplayable_notes',[]))==(0 if key=='single-melody' else 88)
                report['direct'][key]={'native_float_words':int(ref.size),'playable_notes':len(events),
                           'unplayable_exact_records':len(doc.get('prism_unplayable_notes',[])),'sha256':sha(ref.tobytes())}
                if key=='single-melody':
                    notescore.update(doc)
            finally:
                if p.poll() is None:p.kill()
                p.wait(15)
    # A separate original-inference child is interrupted while another process holds a restored QQ project.
    wav=root/'outer.wav';audio,sr=sf.read(reference/'single-melody.wav');sf.write(wav,np.tile(audio,4),sr)
    notescore['audio']=str(root/'unavailable-source.wav');notescore['file']=str(root/'unavailable-score.qqscore')
    identifier=uuid4()
    payload=json.dumps({'format':'qq-project-scores-1','regions':[{'modification':'bridge.fixture.modification.1',
                       'score':notescore}]},separators=(',',':')).encode()
    saved=root/'input.ara';saved.write_bytes(reference_state(identifier)+b'QQSCORE1'+hashlib.sha256(payload).digest()+payload)
    no_engine={**os.environ,'CommonProgramFiles':str(root/'missing-engine'),'PRISM_AGENT_BRIDGE_HEADLESS':'1'}
    def inspect_run(out):
        info=json.loads((out/'result.json').read_bytes());closed=json.loads((out/'teardown.json').read_bytes())
        children=info['child_processes_seen']+closed['child_processes_seen']
        assert info['restored'] and not info['worker_bundled']
        assert all(child['image'].casefold()=='conhost.exe' for child in children)
        assert info['mismatched_channel_samples']==0 and info['expected_nonzero_channel_samples']>0 and closed['completed']
        b=(out/'document.ara').read_bytes();i=b.index(b'QQSCORE1')+8
        assert hashlib.sha256(b[i+32:]).digest()==b[i:i+32]
        doc=json.loads(b[i+32:])['regions'][0]['score']
        assert doc['pitch_native']==notescore['pitch_native']
        for key,value in notescore['prism_defaults'].items():
            actual=doc['prism_defaults'][key]
            if type(value) is float:assert struct.pack('<f',value)==struct.pack('<f',actual)
            else:assert value==actual
        def records(rows):return [struct.pack('<ffBf',n['start_s'],n['end_s'],n['pitch_midi'],n['volume']) for n in rows]
        assert records(doc['notes'])==records(notescore['notes']) and records(doc['original'])==records(notescore['original'])
        return {'restored':True,'note_count':len(doc['notes']),'pitch_sha256':doc['pitch_native']['sha256'],
            'dry_mismatches':info['mismatched_channel_samples'],'system_console_children':sorted({c['image'] for c in children}),
            'recognition_children':[],'worker_bundled':False}
    run1=root/'first-open'
    cmd=[str(host),str(bare),str(wav),str(run1),'--restore',str(saved),'--mode','offline','--hold','35']
    with (root/'host1.log').open('wb') as log:
        h=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,env=no_engine,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            wait_file(run1/'ready.json',h)
            killed=root/'interrupted-worker';killed.mkdir()
            proc=subprocess.Popen([str(worker),str(wav),str(root/'interrupted-out'),'--bridge-session',str(killed),'--hidden',
                    '--plugin',str(plugin),'--wait','45','--parent-pid',str(os.getpid())],stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                local=psutil.Process(proc.pid);until=time.monotonic()+16;loaded=False
                while time.monotonic()<until and proc.poll() is None:
                    loaded=any(m.path.casefold()==str(vendor_binary).casefold() for m in local.memory_maps(grouped=True))
                    if loaded:break
                    time.sleep(.03)
                assert loaded and proc.poll() is None
                completed=(killed/'pitch-native.json').exists()
                proc.kill();proc.wait(10)
                report['interruption']={'vendor_module_loaded':True,'worker_exit':proc.returncode,'analysis_had_completed':completed}
            finally:
                if proc.poll() is None:proc.kill();proc.wait(10)
            assert h.poll() is None
            (run1/'audit').touch();wait_file(run1/'audit.json',h)
            audit=json.loads((run1/'audit.json').read_bytes())
            assert audit['state_byte_identical'] and audit['mismatched_channel_samples']==0
            (run1/'stop').touch();assert h.wait(10)==0
        finally:
            if h.poll() is None:h.kill();h.wait(10)
    report['held-project-after-worker-death']=inspect_run(run1)
    run2=root/'cold-reopen'
    with (root/'host2.log').open('wb') as log:
        subprocess.run([str(host),str(bare),str(wav),str(run2),'--restore',str(run1/'document.ara'),'--mode','offline'],
             stdout=log,stderr=subprocess.STDOUT,timeout=30,check=True,env=no_engine,creationflags=subprocess.CREATE_NO_WINDOW)
    report['cold-reopened-without-worker-scorefile-or-vendor']=inspect_run(run2)
    (root/'verified.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(root/'verified.json')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('bundle','host','archives','score','output'):p.add_argument(name,type=Path)
    run(p.parse_args())
