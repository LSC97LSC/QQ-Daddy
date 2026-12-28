"""Windows integration test, with licensed local FM8, Synplant and factory sounds. Never connects to a DAW."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

def check(cli,folder):
    proc=subprocess.Popen([str(cli),'--daw-mcp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    seq=0
    def request(method,**params):
        nonlocal seq
        seq+=1
        proc.stdin.write((json.dumps(dict(jsonrpc='2.0',id=seq,method=method,params=params))+'\n').encode())
        proc.stdin.flush()
        reply=json.loads(proc.stdout.readline())
        assert reply['id']==seq and 'error' not in reply,str(reply)[:300]
        return reply['result']
    def call(tool,error=False,**args):
        reply=request('tools/call',name=tool,arguments=args)
        assert bool(reply.get('isError'))==error,(tool,str(reply)[:300])
        if not error:return reply['structuredContent']
    try:
        version=request('initialize',protocolVersion='2025-06-18')['serverInfo']['version']
        tools=[r['name'] for r in request('tools/list')['tools']]
        assert len(tools)==len(set(tools)) and {'instrument_probe','instrument_discover','instrument_presets',
                'instrument_load','saved_instrument_parameters','set_saved_instrument_parameters','instrument_audition',
                'live_instrument_discover','load_live_instrument_program'}<=set(tools)
        print(version,len(tools),'tools',flush=True)
        row,=call('instrument_discover',query='FM8',exact=True)['items']
        cid=row['cid']
        probe=call('instrument_probe',cid=cid)
        assert probe['parameters']>0 and probe['offline']['instantiate']=='verified'
        hits=call('instrument_presets',query=' Soft  Rhodes ',exact=True,cid=cid,origin='factory')
        result,=[r for r in hits['items'] if r['file_name']=='Soft Rhodes.nfm8']
        src=folder/'source.vstpreset'
        data=call('instrument_load',preset_id=result['preset_id'],destination=str(src))
        assert data['verified'] and data['internal_name'].strip()=='Soft Rhodes'
        call('instrument_load',preset_id=result['preset_id'],destination=str(src),error=True)
        keys={k:data[k] for k in ('source','track_id','source_sha256','cid')}
        params=call('saved_instrument_parameters',source=str(src),track_id='preset',name='Master Volume',exact=True)
        p,=params['parameters']
        assert p['writable'] and abs(p['value']-.8)<1e-5
        delta=dict(id=p['id'],before=p['value'],name=p['name'],unit=p['unit'],value=.7)
        dest=folder/'edit.vstpreset'
        changed=dict(**keys,destination=str(dest),changes=[delta])
        for change in [dict(source_sha256='0'*64),dict(changes=[dict(delta,before=.3)]),
                       dict(changes=[dict(delta,name='another knob')]),dict(changes=[dict(delta,unit='different')])]:
            call('set_saved_instrument_parameters',error=True,**dict(changed,**change))
            assert not dest.exists()
        edit=call('set_saved_instrument_parameters',**changed)
        assert edit['verified'] and abs(edit['changes'][0]['readback']-.7)<1e-5
        p2,=call('saved_instrument_parameters',source=str(dest),track_id='preset',id=p['id'])['parameters']
        assert p2['display'].strip()=='70' and abs(p2['value']-.7)<1e-5
        assert hashlib.sha256(src.read_bytes()).hexdigest()==keys['source_sha256']
        print('FM8',probe['parameters'],p['display'],p2['display'],'reopened',flush=True)
        music=dict(notes=[dict(pitch=60,velocity=95,start=.1,duration=.6)],seconds=1.2)
        a=call('instrument_audition',**keys,**music)
        b=call('instrument_audition',**dict(keys,source=str(dest),source_sha256=edit['destination_sha256']),**music)
        ab=call('compare_renders',before=a['handle'],after=b['handle'])
        assert not any(ab[k]['silent'] for k in ('before','after','difference'))
        assert call('listen_render',handle=a['handle'],seconds=.25,release=True)['released']
        assert call('release_render',handle=b['handle'])['released']
        assert call('render_status')['bytes']==0
        print('A/B',ab['rms_delta_db'],'dB, released',flush=True)
        syn,=call('instrument_discover',query='Synplant',exact=True)['items']
        bank=call('instrument_presets',cid=syn['cid'],origin='program',query='Elektriskt Piano [SC]',exact=True)
        patch,=bank['items']
        selected=call('instrument_load',preset_id=patch['preset_id'],destination=str(folder/'public.vstpreset'))
        assert selected['verified'] and selected['internal_name']==patch['internal_name']
        print('Public program retained:',selected['internal_name'],flush=True)
        return dict(version=version,tools=len(tools),FM8_parameters=probe['parameters'],edit=edit['changes'][0],
                    comparison=ab,remaining_bytes=0,public_program=selected['internal_name'],rejected_stale=4)
    finally:
        proc.stdin.close()
        proc.wait(timeout=20)
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='instrument-qa-') as work:
        result=check(Path(sys.argv[1]),Path(work))
    if len(sys.argv)>2:Path(sys.argv[2]).write_text(json.dumps(result,indent=2),encoding='utf8')
