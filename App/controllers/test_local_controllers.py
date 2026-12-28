"""Protocol-level checks against loopback simulators. Does not touch any DAW or MIDI device."""
import json
from pathlib import Path
import socketserver
import sys
import threading
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import mcp_hosts as gateway
import mcp_local_daw as local


class Simulator(socketserver.StreamRequestHandler):
    def handle(self):
        for line in self.rfile:
            msg=json.loads(line)
            state=self.server.state
            volume=state['volume']
            name=state['name']
            p=msg['params']
            strip=dict(name=name,trackIndex=0,volume=volume,mute=False,solo=False)
            if 'method' in msg:
                cmd=msg['method']
                if cmd=='track.setVolume':
                    state['volume']=p['volume']
                    state['writes']+=1
                data={'ping.check':{'status':'ok'},'project.getInfo':dict(bpm=118,isPlaying=False,isRecording=False),
                      'track.list':dict(tracks=[strip]),'track.get':strip,'track.setVolume':dict(success=True),
                      'device.listParams':dict(params=[{'name':'Tone'}])}[cmd]
                response=dict(id=msg['id'],jsonrpc='2.0',result=data)
            else:
                cmd=msg['type']
                if cmd=='set_track_mixer':
                    assert p['target_id']=='obj1' and p['expected_track_name']==name
                    state['volume']=p['volume']
                    state['writes']+=1
                data={'get_script_info':dict(name='AbletonMCP',protocol_version=1),
                      'get_session_info':dict(track_count=1,tempo=120,is_playing=False),
                      'get_track_info':strip,'get_target_identity':dict(name=name,track_index=0,target_id='obj1'),
                      'set_track_mixer':{},'get_device_parameters':dict(device={'name':'Keys'})}[cmd]
                response=dict(status='success',result=data)
            raw=json.dumps(response,ensure_ascii=False).encode()+ (b'\n' if 'method' in msg else b'')
            self.wfile.write(raw[:15])
            self.wfile.write(raw[15:])


def test(host):
    def call(tool,fail=False,**args):
        result=gateway.response(dict(jsonrpc='2.0',id=1,method='tools/call',
                         params=dict(name=tool,arguments=dict(host=host,**args))))['result']
        assert bool(result.get('isError'))==fail,result
        return result.get('structuredContent')
    with socketserver.TCPServer(('127.0.0.1',0),Simulator) as srv,patch.dict(local.PORTS,{host:srv.server_address[1]}):
        srv.state=dict(name='音源',volume=.4,writes=0)
        worker=threading.Thread(target=srv.serve_forever,daemon=True)
        worker.start()
        try:
            assert call('host_status')['app']==host
            assert call('list_channels')['channels'][0]['name']=='音源'
            assert call('read_device_controls',index=0,device=0)['data']
            row=call('read_channel',index=0)
            edit=dict(index=0,name='音源',target=row['target'],parameter='volume',
                      before=.4,value=.6,revision=row['values']['volume']['revision'])
            call('set_channel',True,**dict(edit,before=.2))
            assert call('set_channel',**edit)['verified']
            call('set_channel',True,**edit)
            srv.state['name']='other'
            call('set_channel',True,**edit)
            assert srv.state['writes']==1
            print(host,'simulated controller passed')
        finally:
            srv.shutdown()
            worker.join()
if __name__=='__main__':
    for host in local.PORTS:
        test(host)
