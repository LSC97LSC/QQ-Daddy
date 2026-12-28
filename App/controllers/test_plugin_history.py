"""Run: PYTHONPATH=App python App/controllers/test_plugin_history.py
No installed helpers, DAW, user registries, or socket access needed.
"""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
import mcp_history as h
import daw_mcp
import mcp_hosts


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.actor='4'*32
        self.ref='9'*32
        h._owned.clear()

    def call(self, action, **args):
        return h.invoke('plugin_history_'+action,args)

    def test_advertised_no_discovery(self):
        rq=dict(jsonrpc='2.0',id=1,method='tools/list')
        with patch.object(h,'_path',side_effect=AssertionError):
            for reply in (mcp_hosts.response(rq),daw_mcp.response('Cubase',rq),daw_mcp.response('Nuendo',rq)):
                names=[t['name'] for t in reply['result']['tools']]
                self.assertEqual(len(names),len(set(names)))
                self.assertTrue(set(h.TOOLS)<=set(names))
                self.assertIn('render_display',names)
        self.assertTrue(h.TOOLS['plugin_history_read']['annotations']['readOnlyHint'])
        self.assertFalse(h.TOOLS['plugin_history_capture']['annotations']['readOnlyHint'])

    def test_scope_and_argument_validation(self):
        with patch.object(h,'_query') as query:
            for kw in [dict(instance='aabbcc'),dict(instance=self.actor,bus='dry'),dict(instance=self.actor,host='Cubase'),
                       dict(instance=self.actor,to_ago=float('nan')),dict(instance=self.actor,to_ago=2,from_ago=3),
                       dict(instance=self.actor,to_ago=False),dict(instance=self.actor,operation='write')]:
                with self.assertRaises(ValueError):
                    self.call('read',provider='super',**kw)
            for buses in ([],['dry','dry'],['abc\n'],['dry','wet;']):
                with self.assertRaises(ValueError):
                    self.call('capture',provider='chainscope',instance=self.actor,duration_ms=90,buses=buses)
            with self.assertRaises(ValueError):
                self.call('capture',provider='chainscope',instance=self.actor,duration_ms=4001,buses=['dry'])
            with self.assertRaises(ValueError):
                self.call('rack',provider='live',channel=1,rackId='a',instance='b')
            with self.assertRaises(ValueError):
                self.call('rack',provider='bridge',bridge='b',slot=0,rack='main',instance='x')
            with self.assertRaises(ValueError):
                self.call('freeze',instance=self.actor,capture=self.ref)
            query.assert_not_called()

    def test_bridge_and_live(self):
        addr=dict(bridge='b.1',rack='main',slot=2,instance='main:123',binding='k')
        insert=dict(slot=2,instance='u',display=dict(source='hardware_return',mode='transport_held',
                    status='ready',count=2,beforeLinear=[[.1,.2]],afterLinear=[[.2,.4]]))
        with patch.object(h,'_query') as query:
            query.return_value=dict(plugins=[])
            self.call('rack',provider='bridge',bridge='b.1')
            query.assert_called_with('bridge','bridge_rack',{'bridge':'b.1'})
            query.return_value=dict(**addr,display=dict(source='plugin_native',status='unavailable'),publicMeters={'values':[]})
            out=self.call('rack',provider='bridge',**addr)
            self.assertEqual(out['display_status'],'unavailable')
            self.assertIsNone(out['mode'])
            query.assert_called_with('bridge','bridge_display',addr)
            with self.assertRaises(h.Unavailable):
                self.call('rack',provider='bridge',**dict(addr,binding='stale'))
            query.return_value=dict(channel=1,rackId='test')
            self.call('rack',provider='live',channel=1)
            query.assert_called_with('live','live_measure_channel',{'channel':1})
            live=dict(channel=1,rackId='test',slot=2,instance='u',binding='k')
            query.return_value=dict(channel=1,rackId='test',insert=insert)
            out=self.call('rack',provider='live',**live)
            query.assert_called_with('live','live_display',live)
            self.assertEqual((out['mode'],out['origin'],out['display_status']),('transport_held','hardware_return','ready'))
            self.assertFalse(out['verified_sound'])
            for change in ({'slot':1},{'channel':2},{'rackId':'other'},{'instance':'wrong'}):
                with self.assertRaises(h.Unavailable):
                    self.call('rack',provider='live',**dict(live,**change))

    def test_host_stdio_safety(self):
        def reply(*cmd,**opts):
            self.assertEqual(cmd[0][1],'--agent-readonly')
            self.assertNotIn('shell',opts)
            lines=[json.loads(s) for s in opts['input'].splitlines()]
            self.assertEqual(lines[-1]['params'],dict(name='list_bridges',arguments={}))
            data={'bridges':[dict(bridge='b',token='secret',port=23)]}
            return subprocess.CompletedProcess(cmd,0,json.dumps(dict(jsonrpc='2.0',id=2,result=dict(structuredContent=data))).encode())
        with patch.object(h,'_path',return_value=Path(__file__)),patch.object(subprocess,'run',side_effect=reply):
            row=self.call('list',provider='bridge')['providers'][0]
            self.assertEqual(row['data']['bridges'],[{'bridge':'b'}])
        with patch.object(h,'_path',return_value=Path(__file__)),patch.object(subprocess,'run',side_effect=subprocess.TimeoutExpired('',12)) as run:
            self.assertEqual(self.call('list',provider='bridge')['providers'][0]['status'],'helper_timeout')
            self.assertEqual(run.call_count,1)
        self.assertEqual(h._host_error('Local read-only access disabled.'),'access_disabled_or_unavailable')
        self.assertEqual(h._host_error('Live is not running.'),'not_running')

    def test_fail_closed_and_cleanup(self):
        with patch.object(h,'_path',side_effect=h.Unavailable('helper_missing')):
            self.assertEqual([x['status'] for x in self.call('list')['providers']],['helper_missing']*5)
        with self.assertRaisesRegex(h.Unavailable,'version_unverified'):
            h._db(Path(__file__),['list'])
        with patch.object(h,'_query',return_value={'reference':self.ref}) as query:
            self.call('pin',instance=self.actor)
            with self.assertRaises(h.Unavailable):
                self.call('compare',instance=self.actor,reference=self.ref)
            with self.assertRaises(ValueError):
                self.call('release',instance=self.actor,provider='super',reference='other')
            with patch.object(h.time,'monotonic',return_value=1e20):
                with self.assertRaises(ValueError):
                    self.call('release',instance=self.actor,provider='super',reference=self.ref)
            self.assertEqual(query.call_count,2)


if __name__=='__main__':
    unittest.main()
