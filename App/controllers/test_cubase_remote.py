"""Exercise the real Python/JS SysEx protocol with no DAW, MIDI ports or user settings."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import instrument_live as live
import project_api, daw_mcp, mcp_hosts

class Remote(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.tmp=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.node=subprocess.Popen(['node',str(HERE/'test_cubase_remote.cjs')],stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE,encoding='utf8')
        self.addCleanup(self.finish)
        self.events=[]
        self.duplicate=False
        self.core=False
        self.probes=0
        self.fragmented=False
        def port(key):
            def ports():
                name=self.cfg[key]
                return [name] if self.core or os.name!='nt' else [name+' 0']
            return SimpleNamespace(ignore_types=lambda **kw:None,open_port=lambda i: self.assertEqual(i,0),
                                   get_ports=ports,close_port=lambda:None,send_message=self.send,
                                   get_message=lambda:(self.events.pop(0),0) if self.events else None)
        rt=SimpleNamespace(MidiIn=lambda **kw:port('rx'),MidiOut=lambda:port('tx'))
        stack.enter_context(patch.object(live,'backend',return_value=rt))
        stack.enter_context(patch.object(live,'settings_path',side_effect=lambda h:self.tmp/(h+'.json')))
        stack.enter_context(patch.object(live,'documents',return_value=self.tmp/'文档'))
        if os.name=='nt':
            stack.enter_context(patch('midi_login.running',return_value=False))
        self.start()

    def finish(self):
        self.node.stdin.close()
        try:
            self.assertEqual(self.node.wait(5),0)
        finally:
            self.node.stdout.close()

    def cmd(self,**q):
        self.node.stdin.write(json.dumps(q)+'\n')
        self.node.stdin.flush()
        return json.loads(self.node.stdout.readline())

    def start(self,host='Cubase',**opts):
        self.host=host
        self.setup=live.configure(host,{})
        self.cfg=json.loads(live.settings_path(host).read_bytes())
        self.cmd(init=dict(script=self.setup['script'],config=self.cfg,**opts))

    def send(self,data):
        action=json.loads(bytes(data[6:-1]))['action']
        self.probes+=action=='probe'
        packets=self.cmd(bytes=data)['packets']
        self.fragmented|=len(packets)>1
        self.events.extend(packets)
        if self.duplicate and action=='hello':
            self.events.extend(packets)

    def query(self,op='parameters',**params):
        return project_api.execute(dict(host=self.host,op='instrument.live.'+op,**params))

    def change(self,page,index=1,value=.30,**fields):
        row=next(r for r in page['parameters'] if r['index']==index)
        q=dict(index=index,target=page['target'],name=row['name'],before=row['value'],value=value)
        return self.query('set',**{**q,**fields})

    def test_configuration(self):
        script=Path(self.setup['script'])
        self.assertIn('文档',str(script))
        self.assertTrue(self.setup['script_updated'])
        script.write_bytes(b'custom-v12')
        cfg=live.configure(self.host,dict(layout='buses',a='IAC 发送',b='IAC 接收'))
        self.assertEqual(Path(cfg['previous_script']).read_bytes(),b'custom-v12')
        old=script.stat().st_mtime_ns
        self.start()
        self.assertFalse(self.setup['script_updated'])
        self.assertEqual(script.stat().st_mtime_ns,old)
        self.assertEqual(self.cfg['tx'],'IAC 发送')
        self.core=True
        self.assertTrue(self.query('status')['host_ack'])
        live.setup_defaults()
        self.assertEqual(script.stat().st_mtime_ns,old)
        self.assertEqual(len(list((self.tmp/'adapter-backups').iterdir())),1)
        self.assertEqual(self.query()['profile'],'cubase_mapped')

    def test_paging_and_restore(self):
        status=self.query('status')
        self.assertTrue(status['host_ack'] and status['mapping_active'])
        self.assertFalse(status['mcp_available'] or status['version_verified'])
        result=mcp_hosts.response(dict(method='tools/call',id=17,jsonrpc='2.0',
              params=dict(name='host_status',arguments=dict(host=self.host))))['result']['structuredContent']
        self.assertFalse(result['capabilities']['mixer'] or result['capabilities']['object_parameters'])
        self.assertRaisesRegex(ValueError,'instrument.live.parameters',daw_mcp.call,self.host,'list_channels',{})
        off=0
        slots=[]
        while off is not None:
            p=self.query(offset=off)
            self.assertEqual(p['capacity'],256)
            self.assertEqual(len(p['parameters']),8)
            slots.extend(p['parameters'])
            off=p['next_offset']
        self.assertTrue(self.fragmented)
        self.assertEqual([r['index'] for r in slots],list(range(256)))
        self.assertEqual([r['name'] for r in slots if not r['display_unconfirmed']][3],'#003')
        self.assertEqual(sum(not r['display_unconfirmed'] for r in slots),21)
        saved=slots[1]['value']
        a=self.change(self.query())
        self.assertTrue(a['verified'])
        self.assertEqual(a['verification_scope'],'mapped_value_only')
        self.assertFalse(a['disk_verified'] or a['parameter_identity_verified'])
        self.assertAlmostEqual(self.query()['parameters'][1]['value'],.3)
        self.assertTrue(self.change(self.query(),value=saved)['verified'])
        row=self.query()['parameters'][1]
        self.assertEqual(row['value'],saved)
        self.assertEqual(row['display'],'-7.3 dB')
        self.assertTrue(self.change(self.query(),value=saved)['verified'])
        self.assertEqual(self.cmd()['writes'],2)

    def test_no_phantom_success(self):
        self.assertRaisesRegex(ValueError,'unconfirmed',self.change,self.query(offset=96),100)
        old=self.query()
        self.cmd(select=True,title='Empty',empty=True)
        nxt=self.query()
        self.assertNotEqual(old['target'],nxt['target'])
        self.assertEqual(nxt['parameters'][1]['name'],old['parameters'][1]['name'])
        self.assertRaisesRegex(ValueError,'changed',self.change,old)
        self.assertRaisesRegex(ValueError,'unconfirmed',self.change,nxt)
        self.cmd(select=True,title='Empty',stale=True)
        self.assertFalse(self.query()['parameters'])
        self.cmd(select=True,title='First')
        prior=self.query()
        self.cmd(select=True,title='First')
        self.assertRaisesRegex(ValueError,'changed',self.change,prior)
        self.cmd(rename='Modern Valve')
        self.assertRaisesRegex(ValueError,'changed',self.change,prior)
        self.cmd(plugin='Replaced')
        self.assertFalse(self.query()['parameters'])
        self.assertEqual(self.cmd()['writes'],0)

    def test_fail_closed(self):
        p=self.query()
        for bad in (dict(before=.5),dict(target='bad'),dict(name='Other'),dict(value=True),
                    dict(value=1.01),dict(value=-1),dict(value=float('nan')),dict(before=None)):
            self.assertRaises(ValueError,self.change,p,**bad)
        for off in (True,-1,256,2.5):
            self.assertRaises(ValueError,self.query,offset=off)
        self.duplicate=True
        self.assertRaisesRegex(ValueError,'Multiple',self.change,p)
        self.duplicate=False
        self.cmd(w=1)
        self.assertRaisesRegex(ValueError,'Automation Write',self.change,p)
        self.cmd(off=True)
        self.assertRaisesRegex(ValueError,'session',self.change,p)
        self.cmd(on=True)
        self.assertRaisesRegex(ValueError,'changed',self.change,p)
        self.assertEqual(self.cmd()['writes'],0)
        for opts in (dict(unknown=True),dict(noAuto=True)):
            self.start(**opts)
            self.assertRaisesRegex(ValueError,'Automation Write',self.change,self.query())
            self.assertEqual(self.cmd()['writes'],0)
        for opts in (dict(app='Nuendo'),dict(app='Cubase',version='14.0.41')):
            self.start(**opts)
            self.assertRaisesRegex(ValueError,'Unexpected host',self.query)
            self.assertEqual(self.cmd()['writes'],0)

    def test_feedback_and_timeout(self):
        self.cmd(mode='snap')
        self.assertFalse(self.change(self.query())['verified'])
        self.cmd(mode='display')
        self.assertFalse(self.change(self.query())['verified'])
        self.assertEqual(self.probes,1)
        self.assertEqual(self.cmd()['writes'],2)
        self.cmd(mode='switch')
        self.assertRaisesRegex(ValueError,'Target changed',self.change,self.query())
        self.assertEqual(self.cmd()['writes'],3)

    def test_concurrent(self):
        self.cmd(mode='queued')
        p=self.query()
        def issue(i):
            q=dict(action='set',host='Cubase',target=p['target'],index=1,id=str(i)*24,
                   name='Modern Valve',before=p['parameters'][1]['value'],value=.3)
            return self.cmd(bytes=live.PREFIX+[1]+list(json.dumps(q).encode('ascii'))+[247])['packets']
        self.assertFalse(issue(1))
        self.assertIn('pending',json.loads(bytes(issue(2)[0][6:-1]))['result']['error'])
        packet=self.cmd(flush=True)['packets'][0]
        self.assertTrue(json.loads(bytes(packet[6:-1]))['result']['verified'])
        self.assertEqual(self.cmd()['writes'],1)

    def test_modern(self):
        for host,ver in [('Cubase','14.0.41'),('Nuendo','14.0.40'),('Cubase','15.0'),('Cubase','16.0')]:
            self.start(host,modern=True,app=host,version=ver)
            status=daw_mcp.call(host,'host_status',{})
            self.assertTrue(status['capabilities']['mixer'] and status['direct'])
            self.assertEqual(status['capacity'],64)
            self.assertEqual(daw_mcp.call(host,'read_channel',dict(index=0))['name'],'Test 1')
            p=self.query()
            self.assertTrue(p['target'].endswith('/10/99'))
            self.assertTrue(self.change(p)['verified'])
            self.cmd(w=1)
            self.assertRaisesRegex(ValueError,'automation write',self.change,self.query(),value=.6)
        self.start(modern=True,app='Cubase',version='12.0')
        self.assertRaisesRegex(ValueError,'version',self.change,self.query())

if __name__=='__main__':
    unittest.main(verbosity=2)

