"""Real helper processes, simulated consenting listeners and synthetic curves only."""
from pathlib import Path
from contextlib import contextmanager
import os,secrets,json,socketserver,sys,threading
import mcp_history as hist


@contextmanager
def endpoint(provider,work):
    assert sys.platform=='darwin' and Path.home().resolve()==(work/'home').resolve()
    app='QQ Super Compression/DisplayAgent' if provider=='super' else 'QQ ChainScope/Agent'
    folder=Path.home()/'Library/Application Support/Qing Audio'/app
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    assert folder.resolve().is_relative_to(work.resolve())
    uid,greet,secret=secrets.token_hex(16),secrets.token_hex(32),secrets.token_hex(32)
    ref=secrets.token_hex(16)
    class Peer(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(3)
            self.wfile.write((greet+'\n').encode())
            tok,params=self.rfile.readline(4096).decode().strip().split(' ',1)
            assert tok==secret
            data=dict(protocol=1,instance=uid,status='ok')
            if provider=='super':
                op=params.split()[0]
                if op in ['read','pin','compare']:
                    data['current']=dict(history='frozen',source='qa',channels=[dict(rows=[[0,-1,-2],[1,-3,-4]])])
                    if op=='pin':data['reference']=ref
                    if op=='compare':data['sameCapture']=True
            else:
                op=json.loads(params)['op']
                data.update(role='B',track='test')
                if op=='display':
                    data.update(state='frozen',origin='editor_display',curves=[{'waveform':{'points':32},'spectrum':{'live_db':[-2]*16}}])
            self.wfile.write((json.dumps(data)+'\n').encode())
    with socketserver.TCPServer(('127.0.0.1',0),Peer) as server:
        f=folder/(uid+'.json')
        with f.open('x') as stream:
            json.dump(dict(protocol=1,id=uid,host='QA',port=server.server_address[1],greeting=greet,token=secret),stream)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:yield uid
        finally:
            f.unlink()
            server.shutdown()
            thread.join(2)


def run(w):
    for provider in ['chainscope','super']:
        with endpoint(provider,w) as uid:
            def invoke(action,**args):return hist.invoke('plugin_history_'+action,args)
            row=invoke('list',provider=provider)['providers'][0]
            assert row['status']=='available', (provider,row['status'])
            assert uid in [x['instance'] for x in row['data']['instances']]
            y=invoke('read',provider=provider,instance=uid)
            assert y['mode']=='frozen',y['mode']
            if provider=='chainscope':
                assert y['data']['curves'][0]['waveform']['points']==32
            else:
                assert len(y['data']['current']['channels'][0]['rows'])==2
                ref=invoke('pin',instance=uid)['data']['reference']
                assert invoke('compare',instance=uid,reference=ref)['mode']=='recalculated'
                invoke('release',provider=provider,instance=uid,reference=ref)
            print('PASS real macOS helper with synthetic history endpoint',provider,flush=True)

