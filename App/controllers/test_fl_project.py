"""Black-box tests of a packaged CLI. Never load a DAW or modify an existing song."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


def check(cli, bundle, work, samples=None):
    with zipfile.ZipFile(bundle) as z:
        assert not z.testzip()
        z.extractall(work)
    index=json.loads((work/'Agent接口索引.json').read_bytes())
    target=work/'和弦.flp'
    subprocess.run([sys.executable,str(work/'create_and_verify.py'),str(work/'score.json'),str(target),
                    '--cli',str(cli)],check=True,timeout=90)
    wav=work/'试听示例.wav'
    mix=work/'Mix.flp'
    request=dict(op='create_project',destination=str(mix),bpm=100,tracks=[
        dict(name='钢琴',type='midi',notes=[dict(start=t,duration=.45,pitch=k,velocity=93)
            for t,k in [(0,60),(0,64),(0,67),(1.2,69),(2.4,62)]]),
        dict(name='Bass',type='midi',notes=[dict(start=0,duration=1.2,pitch=36,velocity=88)]),
        dict(name='WAV',type='audio',events=[dict(path=str(wav),start=t,duration=.5,offset=.1) for t in (.6,1.8)])])
    result=json.loads(subprocess.check_output([str(cli),'--project-api','-'],input=json.dumps(request).encode(),timeout=60))
    assert result['result']['notes']==6 and len(result['result']['media'])==3
    for name in result['result']['media']:assert mix.with_name(name).is_file()
    proc=subprocess.Popen([str(cli),'--daw-mcp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    seq=0
    def rpc(method,**params):
        nonlocal seq
        seq+=1
        proc.stdin.write((json.dumps(dict(jsonrpc='2.0',method=method,id=seq,params=params))+'\n').encode())
        proc.stdin.flush()
        reply=json.loads(proc.stdout.readline())
        assert reply.get('id')==seq and 'result' in reply,reply
        return reply['result']
    def call(name,error=False,**args):
        result=rpc('tools/call',name=name,arguments=args)
        assert bool(result.get('isError'))==error,(name,str(result)[:600])
        if not error:return result['structuredContent']
    def transfer(path,fmt):
        before=call('transfer_inspect',source=str(path))
        info=call('transfer_project',source=str(path),source_sha256=before['source_sha256'],
                  format=fmt,output_dir=str(work))['result']
        assert info['readback_verified'] and not info['host_open_verified']
        print(path.suffix,'->',fmt,info['midi_notes'],info['audio_events'],flush=True)
        return Path(info['project'])
    try:
        hello=rpc('initialize',protocolVersion='2025-06-18')['serverInfo']
        assert hello['version']==index['version']
        assert rpc('tools/list')['tools']==index['mcp']['tools']
        routes=call('transfer_formats')['routes']
        assert len(routes)==19 and len(routes['.flp'])==11 and 'ptx' in routes['.flp'] and all('flp' in v for k,v in routes.items() if k!='.flp')
        data=json.loads((work/'新建FL工程.json').read_bytes())
        del data['op']
        f=work/'Piano.flp'
        data['destination']=str(f)
        made=call('fl_create',**data)['result']
        assert made['notes']==5 and made['ppq']==960 and made['fl_version'].startswith('20.8.')
        call('fl_create',error=True,**data)
        call('fl_create',error=True,**dict(data,bpm=999,destination=str(work/'fail.flp')))
        assert not (work/'fail.flp').exists()
        clips=call('project_query',source=str(f),kind='playlist_item')
        assert len(clips['items'])==2 and all(c['values']['arrangement']==clips['selected_arrangement']==0 for c in clips['items'])
        sha=hashlib.sha256(f.read_bytes()).hexdigest()
        original=call('project_query',source=str(f),kind='note')
        assert sha==original['source_sha256']==made['source_sha256']
        note=original['items'][0]
        change=dict(id=note['id'],parameter='key',expect=note['values']['key'],value=70)
        dest=work/'Edited.flp'
        edit=dict(source=str(f),destination=str(dest),changes=[change])
        call('project_apply_copy',source_sha256='0'*64,error=True,**edit)
        call('project_apply_copy',source_sha256=sha,**edit)
        assert hashlib.sha256(f.read_bytes()).hexdigest()==sha
        assert call('project_query',source=str(dest),id=note['id'])['items'][0]['values']['key']==70
        assert sum(x!=y for x,y in zip(f.read_bytes(),dest.read_bytes()))==1
        meta=call('transfer_inspect',source=str(mix))
        assert (meta['midi_notes'],meta['audio_events'],meta['bpm'])==(6,2,100)
        for fmt in routes['.flp']:
            path=transfer(mix,fmt)
            out=transfer(path,'flp')
            if fmt=='mid':
                second=path.with_suffix('.midi')
                second.write_bytes(path.read_bytes())
                transfer(second,'flp')
            assert call('project_summary',source=str(out))['counts']['playlist_item']>0
        transfer(wav,'flp')
        for sample in samples or []:transfer(sample,'flp')
        print(index['product'],hello['version'],'FL readback, editing, safeguards and transfers OK')
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='qd-flp-') as temp:
        check(Path(sys.argv[1]),Path(sys.argv[2]),Path(temp),[Path(x) for x in sys.argv[3:]])
