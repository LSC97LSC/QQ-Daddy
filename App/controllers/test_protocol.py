"""Exercise the mixer controller callback contract on a fake transport only."""
import sys, json, types, runpy
from pathlib import Path
from unittest.mock import patch

base=Path(__file__).parent
sys.path.insert(0,str(base.parent))

import mcp_mix


def test(host,file):
    value=[.4]
    def update(i,v):value[0]=v
    class LiveParameter:
        min=0
        max=1
        is_enabled=True
        automation_state=0
        @property
        def value(self):return value[0]
        @value.setter
        def value(self,v):value[0]=v
    track=types.SimpleNamespace(name='鼓',mixer_device=types.SimpleNamespace(volume=LiveParameter()))
    output=[]
    class Surface:
        def __init__(self,inst):pass
        def song(self):return types.SimpleNamespace(tracks=[track],record_mode=False,session_record=False)
        def _send_midi(self,data):output.append(bytes(data))
    modules=dict(device=types.SimpleNamespace(midiOutSysex=output.append),
                 transport=types.SimpleNamespace(isRecording=lambda:False),
                 mixer=types.SimpleNamespace(getTrackName=lambda i:'鼓',trackCount=lambda:3,
                 getTrackVolume=lambda i,*a:value[0],setTrackVolume=update))
    modules['_Framework.ControlSurface']=types.SimpleNamespace(ControlSurface=Surface)
    with patch.dict(sys.modules,modules):
        api=runpy.run_path(str(base/file))
    live=api['create_instance'](None) if 'create_instance' in api else None
    def exchange(cfg,q):
        payload=json.dumps(dict(q,host=host,id='f'*24)).encode('ascii')
        raw=bytes([240,125,81,68,1,1])+payload+bytes([247])
        if live:live.receive_midi(tuple(raw))
        else:api['OnSysEx'](types.SimpleNamespace(sysex=raw))
        msg=json.loads(output.pop()[6:-1])
        assert msg['host']==host
        if 'error' in msg['result']:raise ValueError(msg)
        return msg['result']
    def request(name,/,fail=False,**kwargs):
        q=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=dict(host=host,**kwargs)))
        q['params']['arguments'].pop('host')
        result=mcp_mix.response(host,q)['result']
        assert bool(result.get('isError'))==fail,result
        return result.get('structuredContent')
    with patch.object(mcp_mix.midi,'exchange',exchange):
        assert request('host_status')['experimental']
        assert request('list_channels')['channels'][0]['name']=='鼓'
        row=request('read_channel',index=0)
        write=dict(index=0,name='鼓',parameter='volume',target=row['target'],revision=row['values']['volume']['revision'],before=.4,value=.6)
        request('set_channel',True,**dict(write,name='test'))
        request('set_channel',True,**dict(write,parameter='mute'))
        assert request('set_channel',**write)['verified']
        request('set_channel',True,**write)
        assert value[0]==.6
        print(host,'mock read/write/stale guard passed')
if __name__=='__main__':
    test('FL Studio','device_QQDaddyMCP.py')
    test('Ableton Live','QQDaddyMCP/__init__.py')
