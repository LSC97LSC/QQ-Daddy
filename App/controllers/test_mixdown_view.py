"""No real DAW or real user preferences. Deterministic launch and recovery cases."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,MagicMock
from contextlib import ExitStack

import mixdown_view as v

def xml(n=1):
    return ('<?xml version="1.0" encoding="utf-8"?><root>'+
        ''.join('<item><string name="Group" value="'+g+'"/><member name="Values"><int name="'+k+'" value="'+str(n)+'"/></member></item>' for g,k in v.FIELDS)
        +'<job name="old job"/><other value="untouched"/></root>').encode()

class View(unittest.TestCase):
    def setUp(self):
        s=ExitStack()
        self.addCleanup(s.close)
        root=Path(s.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.xml=root/'Defaults.xml'
        self.receipt=root/'settings/q.json'
        self.xml.write_bytes(xml())
        self.host=s.enter_context(patch.object(v.host,'instances',return_value=set()))
        s.enter_context(patch.object(v,'_paths',return_value=(self.xml,self.receipt)))
    def test_merge_latest_on_exit(self):
        self.assertTrue(v.inspect()['expanded'])
        self.assertFalse(self.receipt.exists())
        t=v.begin()['token']
        self.assertEqual(self.xml.read_bytes(),xml(0))
        self.assertEqual(v.inspect()['state'],'pending')
        self.xml.write_bytes(xml(0).replace(b'untouched',b'edited'))
        v.restore(t)
        self.assertEqual(self.xml.read_bytes(),xml().replace(b'untouched',b'edited'))
        self.assertFalse(v.restore(t)['changed'])
        self.assertEqual(v.inspect()['state'],'none')
        t2=v.begin()['token']
        self.assertNotEqual(t,t2)
        with self.assertRaises(ValueError):v.restore(t)
        v.restore(t2)
    def test_collapsed_no_change_or_monitor(self):
        self.xml.write_bytes(xml(0))
        before=self.xml.stat().st_mtime_ns
        s=v.begin()
        with patch.object(v.subprocess,'Popen') as spawn:v.watch(None,s)
        spawn.assert_not_called()
        self.assertFalse(self.receipt.exists())
        self.assertEqual(self.xml.stat().st_mtime_ns,before)
    def test_interrupted(self):
        t=v.begin()['token']
        with self.assertRaises(ValueError):v.begin()
        self.host.return_value={33}
        with self.assertRaises(ValueError):v.restore(t)
        self.assertEqual(self.xml.read_bytes(),xml(0))
        self.host.return_value=set()
        v.after_exit(33,t)
        self.assertEqual(self.xml.read_bytes(),xml())
    def test_unknown_flag_and_corrupt_xml(self):
        for d in (b'',xml(2),xml().replace(b'1"/>',b'0"/>',1),xml().replace(b'UGuiValues',b'Other'),xml()+xml(),b'<!DOCTYPE x>'+xml(),xml().replace(b'</root>',b'<int name="showExportQueue" value="1"/></root>')):
            self.xml.write_bytes(d)
            with self.assertRaises(ValueError):v.begin()
            self.assertEqual(d,self.xml.read_bytes())
    def test_other_host_or_moved_receipt(self):
        self.host.return_value={22}
        with self.assertRaises(ValueError):v.begin()
        self.assertEqual(self.xml.read_bytes(),xml())
        self.host.return_value=set()
        t=v.begin()['token']
        self.xml.write_bytes(b'<new/>')
        with self.assertRaises(ValueError):v.restore(t)
        self.assertEqual(self.xml.read_bytes(),b'<new/>')
        self.assertEqual(v.inspect()['token'],t)
    def test_keys(self):
        for code in (0xa5,0xa4,0x12,0x11,0x10,None):
            lib=MagicMock()
            lib.GetAsyncKeyState.side_effect=lambda key:0x8000 if key==code else 0
            with patch.object(v.sys,'platform','win32'),patch.object(v.ctypes,'WinDLL',return_value=lib,create=True):
                self.assertEqual(v._held(),code is not None)
        for mask in (1<<19,1<<20,1<<18,1<<17,0):
            lib=MagicMock()
            lib.CGEventSourceFlagsState.return_value=mask
            with patch.object(v.sys,'platform','darwin'),patch.object(v.ctypes,'CDLL',return_value=lib):
                self.assertEqual(v._held(),bool(mask))
    def test_release_and_timeout(self):
        for stuck in (False,True):
            t=[0]
            def sleep(n):t[0]+=n
            with patch.object(v.time,'monotonic',side_effect=lambda:t[0]),patch.object(v.time,'sleep',side_effect=sleep),patch.object(v,'_held',side_effect=lambda:stuck or .35<t[0]<.89):
                if stuck:
                    with self.assertRaises(ValueError):v.wait_release()
                    self.assertGreaterEqual(t[0],15)
                else:
                    v.wait_release()
                    self.assertGreater(t[0],1.75)
    def test_worker_reference(self):
        t=v.begin()
        self.host.return_value={777}
        with patch.object(v,'_wait',side_effect=lambda pid:setattr(self.host,'return_value',set())) as wait:
            v.after_exit(777,t['token'])
            wait.assert_called_once_with(777)
        self.assertEqual(self.xml.read_bytes(),xml())
    def test_nonempty_file_unchanged(self):
        self.xml.write_bytes(xml().replace(b'old job',b'job 1 and job 2'))
        expected=self.xml.read_bytes()
        t=v.begin()['token']
        self.assertIn(b'job 1 and job 2',self.xml.read_bytes())
        self.xml.write_bytes(expected)
        self.assertFalse(v.restore(t)['changed'])
        self.assertEqual(self.xml.read_bytes(),expected)

