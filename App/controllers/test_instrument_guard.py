"""Test the MCP/DirectAccess boundary with no MIDI devices and no running DAW."""
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import daw_mcp
import instrument_catalog as cat
import mcp_hosts
import instrument_lab as lab


class InstrumentGuard(unittest.TestCase):
    def setUp(self):
        self.cid='2A'*16
        self.info=dict(plugin='Test Synth',cid=self.cid,plugin_version='1',plugin_path='mock')
        self.row=dict(index=3,name='Program',value=0.,display='Bank A',tag=456,unit='')
        self.session='host1'
        self.kind=self.cid+'-0'
        self.target='host1/1/42/82/5/34/'+self.kind+'/7'
        self.writes=[]
        self.bad_display=False
        self.bad_session=False
        self.bank=dict(plugin='Test Synth',vendor='QA',rows=[dict(id=9,name='Program',writable=True)],
                       programs=[dict(selector=9,name=n,bank='User',count=2,list_id=10,index=i)
                                 for i,n in enumerate(['Bank A','Bank B'])])
        pid=cat.program_key(self.info,self.bank['programs'][1])
        self.q=dict(host='Cubase',track='Example',target=self.target,plugin='Test Synth',preset_id=pid,
                    index=3,name='Program',tag=456,before=0.,display='Bank A')
        for p in (patch.object(daw_mcp,'connection',lambda host:dict(host=host)),
                  patch.object(daw_mcp.midi,'exchange',self.bridge),
                  patch.object(lab,'probe',lambda *a:(self.bank,b'')),
                  patch.object(cat,'inventory',lambda:[self.info])):
            p.start()
            self.addCleanup(p.stop)

    def bridge(self,cfg,q):
        if q['action']=='hello':
            return dict(host=cfg['host'],app=cfg['host'],session=self.session,bridge=2,version='14.0.41',
                        selected_id=42,selected='Example',active=True,object_write=True,direct=True)
        if q['action']=='pluginvalue':
            self.writes.append(q)
            self.row.update(value=q['value'],display='Stale' if self.bad_display else 'Bank B')
            return dict(object_id=34,tag=456,requested=q['value'])
        assert q['action']=='inspect'
        if 'path' not in q:
            return dict(target=self.target,children=[dict(kind='Slot',index=9)])
        return dict(track='Example',target=self.target,object_id=34,kind=self.kind,title='Test Synth',
                    session='another' if self.bad_session else self.session,parameter_count=4,
                    parameters=[dict(self.row)])
    def call(self,tool,**q):
        return mcp_hosts.response(dict(jsonrpc='2.0',id=1,method='tools/call',
                                       params=dict(name=tool,arguments=q)))['result']

    def test_discover_and_confirm(self):
        for host in ('Cubase','Nuendo'):
            page=self.call('live_instrument_discover',host=host)['structuredContent']
            self.assertEqual(page['instance']['cid'],self.cid)
            self.assertEqual(page['capabilities']['file_preset'],'unsupported')
        result=self.call('load_live_instrument_program',**self.q)
        self.assertEqual(result['structuredContent']['program'],'Bank B')
        self.assertEqual(len(self.writes),1)
        self.assertEqual(self.writes[0]['tag'],456)
        self.assertEqual(self.writes[0]['value'],1.)
        self.assertTrue(self.call('load_live_instrument_program',**self.q)['isError'])
        self.assertEqual(len(self.writes),1)

    def test_reject_stale_or_private(self):
        for changes in (dict(target='other'),dict(display='not this'),dict(tag=9),dict(before=.4),
                        dict(preset_id=cat.locator(['.nfm8',self.cid,'fake','0'*64])),
                        dict(name='Volume'),dict(plugin='Other'),dict(index=4)):
            self.assertTrue(self.call('load_live_instrument_program',**dict(self.q,**changes))['isError'])
        self.bad_session=True
        self.assertTrue(self.call('load_live_instrument_program',**self.q)['isError'])
        self.assertFalse(self.writes)

    def test_wrong_program_no_retry(self):
        self.bad_display=True
        self.assertTrue(self.call('load_live_instrument_program',**self.q)['isError'])
        self.assertEqual(len(self.writes),1)

    def test_bank_ambiguity(self):
        self.bank['programs'].append(dict(self.bank['programs'][0],list_id=11))
        self.assertTrue(self.call('load_live_instrument_program',**self.q)['isError'])
        self.assertFalse(self.writes)

    def test_matching_and_duplicate_names(self):
        a=cat.locator(['.vstpreset',self.cid,'A/Lead Synth.vstpreset','0'*64])
        b=cat.locator(['.vstpreset',self.cid,'B/Lead Synth.vstpreset','0'*64])
        self.assertNotEqual(a,b)
        self.assertTrue(cat.matches(dict(plugin='Test Synth',file_name='Lead  Synth.vstpreset',
                        category='Key',library='Studio Set'),dict(query=' Lead synth ',exact=True,category='key',library='Studio')))
        self.assertRaises(ValueError,cat.select,[self.info,self.info],self.cid)
        self.assertFalse(lab.available(dict(programs=[dict(count=4,selector=2,name=n)
                                   for n in ('Prog 1','MIDI channel 0 program 2','<disabled>')])))

if __name__=='__main__':unittest.main()
