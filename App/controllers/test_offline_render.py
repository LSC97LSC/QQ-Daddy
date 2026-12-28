"""Exercise stdio previews with the private, synthetic MCP-Sound fixture only.

Usage: python test_offline_render.py path/to/cli path/to/MCP-Sound.cpr [--sampler]
Requires the QA rig's local effect, optional Kontakt license and Claire samples.
No playback, active host, monitor or virtual MIDI port is used.
"""
import base64
import io
import json
import subprocess
import hashlib
import sys
import wave
from pathlib import Path


def check(cli,project,sampler=False):
    assert project.stem=='MCP-Sound' and project.suffix in {'.cpr','.npr'}
    original=hashlib.sha256(project.read_bytes()).hexdigest()
    proc=subprocess.Popen([str(cli),'--daw-mcp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    counter=0
    def request(method,**params):
        nonlocal counter
        counter+=1
        proc.stdin.write((json.dumps(dict(jsonrpc='2.0',method=method,id=counter,params=params))+'\n').encode())
        proc.stdin.flush()
        reply=json.loads(proc.stdout.readline())
        assert reply['id']==counter
        return reply['result']

    def call(name,error=False,**args):
        result=request('tools/call',name=name,arguments=args)
        assert bool(result.get('isError'))==error,(name,str(result)[:300])
        if error:return
        if name=='listen_render':
            wav=result['content'][1]
            assert wav['type']=='audio' and wav['mimeType']=='audio/wav'
            with wave.open(io.BytesIO(base64.b64decode(wav['data']))) as f:
                assert (f.getframerate(),f.getnchannels(),f.getnframes())==(48000,2,12000)
                assert any(f.readframes(12000))
        return result['structuredContent']

    try:
        print(request('initialize',protocolVersion='2025-06-18')['serverInfo'],flush=True)
        names=[t['name'] for t in request('tools/list')['tools']]
        assert len(names)==len(set(names)) and {'render_sources','listen_audio','read_channel'}<=set(names)
        x=call('render_sources',source=str(project))
        assert original==x['source_sha256']
        tracks={t['name']:t['track_id'] for t in x['items']}
        a=dict(source=str(project),source_sha256=original,track_id=tracks['MCP FX'],chain='saved')
        call('render_chain',error=True,**dict(a,source_sha256='0'*64))
        rack=call('render_chain',**a)['chain']
        assert len(rack)==1 and rack[0]['name']=='QQ Super Compression'
        plugin=rack[0]
        rows=call('render_parameters',**a,slot=plugin['slot'],query='Output Gain')['items']
        param=next(row for row in rows if row['name']=='Output Gain')
        edit=dict(cid=plugin['cid'],slot=plugin['slot'],name=param['name'],id=param['id'],value=.6)
        segment=dict(a,start=1,seconds=2)
        call('render_segment',**segment,changes=[dict(edit,name='incorrect')],error=True)
        call('render_segment',**segment,changes=[dict(edit,cid='0'*32)],error=True)
        call('render_segment',error=True,**dict(segment,seconds=31))
        assert call('render_status')['count']==0
        x=call('render_segment',**segment)
        y=call('render_segment',**segment,changes=[edit])
        assert not x['live_host'] and not x['metrics']['silent']
        assert call('render_status')['bytes']==2*2*48000*8
        ab=call('compare_renders',before=x['handle'],after=y['handle'])
        assert abs(ab['rms_delta_db']-4.8)<.02,ab
        print('effect',ab,flush=True)
        assert call('listen_render',handle=x['handle'],seconds=.25,release=True)['released']
        call('listen_render',handle=x['handle'],error=True)
        assert call('release_render',handle=y['handle'])['released']
        assert not call('release_render',handle=y['handle'])['released']
        wav=str(project.with_name('MCP-LowLevel.wav'))
        info=call('render_sources',source=wav)
        standalone=dict(source=wav,source_sha256=info['source_sha256'],track_id='audio',start=1,seconds=.5)
        raw=call('render_segment',**standalone)
        wet=call('render_segment',**standalone,effects=[dict(cid=plugin['cid'])],changes=[dict(edit,slot=100)])
        assert not wet['metrics']['silent'] and wet['chain'][0]['slot']==100
        for r in (raw,wet):call('release_render',handle=r['handle'])
        if sampler:
            k=dict(a,track_id=tracks['MCP Claire'])
            slot=call('render_chain',**k)['chain'][0]
            row=call('render_parameters',**k,slot=-1,query='Color')['items'][0]
            assert row['name']=='Color' and row['value']==.25
            edited=dict(slot=-1,cid=slot['cid'],id=row['id'],name=row['name'],value=.8)
            plain=call('render_segment',**k,start=.85,seconds=2)
            trial=call('render_segment',**k,start=.85,seconds=2,changes=[edited])
            ab=call('compare_renders',before=plain['handle'],after=trial['handle'])
            print('sampler',ab,flush=True)
            assert not any(ab[key]['silent'] for key in ('before','after','difference'))
            for r in (plain,trial):
                call('listen_render',handle=r['handle'],offset=.25,seconds=.25,release=True)
        assert call('render_status')['bytes']==0
        assert hashlib.sha256(project.read_bytes()).hexdigest()==original
        print('OK',project.suffix,len(names),'tools, source unchanged, 0 cached bytes',flush=True)
    finally:
        proc.stdin.close()
        assert proc.wait(timeout=12)==0


if __name__=='__main__':
    check(Path(sys.argv[1]),Path(sys.argv[2]),'--sampler' in sys.argv)
