"""Open a dedicated synthetic DB-5035 with its test instance's own opt-in.
There is no DAW, device, installed plug-in, or user registry involved.
"""
import os,time,sys
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import offline_audio as audio
import mcp_history as h

def run(work,root):
    db=root/'Library/Audio/Plug-Ins/VST3/DB-5035 Qing Compressor.vst3'
    spec=dict(slot=100,cid='ABCDEF019182FAEB4364784144623351',name='DB test',state=b'',plugin_path=str(db))
    rows=audio.execute_stage(spec,None,[],48000,1,0,120,[],inspect=True)
    access,=[r for r in rows if r['name']=='Agent Read']
    assert not access['read_only'] and access['value']==0
    # The fixture runs a realtime bus on a synthetic clock. Never change the offline
    # mode in the production renderer to satisfy a realtime-only history provider.
    pcm=np.column_stack([np.sin(np.arange(48000*6)*.06)*.75,np.cos(np.arange(48000*6)*.02)*.54])
    fixture=work/'fixture-build/QQDaddyDisplay'
    assert fixture.is_file()
    req=dict(at_frame=112000,stop_ms=180,preroll_frames=0,phases=['during'],region=None)
    def call(op,**args):return h.invoke('plugin_history_'+op,args)
    def ids():
        result=call('list',provider='db5035')['providers'][0]
        assert result['status'] in ('available','no_instances'), result['status']
        return [e['instance'] for e in result['data']['instances']]
    def render():
        return audio.execute_stage(spec,pcm,[],48000,len(pcm),0,120,[dict(access,value=1.)],observer=req)
    assert Path(os.environ['DB5035_AGENT_DIR']).resolve().is_relative_to(work) and not ids()
    with patch.dict(os.environ,QQ_DADDY_DISPLAY_HOST=str(fixture)), ThreadPoolExecutor(max_workers=1) as pool:
        job=pool.submit(render)
        deadline=time.monotonic()+10
        found=[]
        while not found and time.monotonic()<deadline and not job.done():
            time.sleep(.15)
            found=ids()
        if not found:
            job.result()
            raise AssertionError(('agent did not share',req.get('result',{}).get('reason','unknown')))
        target,=found
        def read(op,**args):return call(op,provider='db5035',instance=target,**args)
        read('read')
        ref=read('capture',duration_ms=3000)['data']['capture']
        time.sleep(1.25)
        call('freeze',instance=target,capture=ref)
        record=read('read',capture=ref)
        rows=record['data']['rows']
        assert record['mode']=='frozen' and len(rows)>5
        import mcp_display
        answer,images=mcp_display.execute(dict(intent='history',native=dict(provider='db5035',instance=target,capture=ref)))
        assert answer['route']=='native' and answer['availability']['history_available']
        assert not images and answer['data']['rows']==rows
        read('release',capture=ref)
        try: read('read',capture=ref)
        except ValueError:pass
        else:raise AssertionError('released history still accessible')
        print('PASS DB-5035 real VST3 capture, freeze, read, release',len(rows),'blocks',flush=True)
        job.result(timeout=22)
        assert not ids(), 'fixture did not close'

