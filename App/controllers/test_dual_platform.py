"""Shared input and failure contracts. Safe to run with a DAW open."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import cubase_dialog as dialog
import mcp_history as history
import instrument_catalog as catalog


class DesktopTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()

    def test_module_info_allows_only_trailing_commas(self):
        p=self.root/'moduleinfo.json'
        name='Quoted ",} and ,] inside a name'
        p.write_text('{"Name":'+json.dumps(name)+',"Classes":[{"X":1,},],}',encoding='utf-8-sig')
        self.assertEqual(catalog._module_info(p),dict(Name=name,Classes=[dict(X=1)]))
        for invalid in ['{"id":"no end,}', '{"a":2,,"b":3,}', '[,,]', 'not JSON']:
            p.write_text(invalid,encoding='utf-8')
            with self.assertRaises(ValueError):
                catalog._module_info(p)

    def test_bundle_paths(self):
        lib=self.root/'Library'
        apps=self.root/'Applications'
        host=apps/'QQ Host.app/Contents/MacOS/QQ Host'
        host.parent.mkdir(parents=True)
        host.touch(mode=0o700)
        for key in ['live','bridge']:
            with self.assertRaisesRegex(history.Unavailable,'host_readonly_helper_missing'):
                history._mac_path(key,lib,apps)
        for provider,suffix in [
            ('super','Application Support/Qing Audio/QQ Super Compression/QQSCDisplayAgent'),
            ('chainscope','Audio/Plug-Ins/VST3/QQ-A-Send-ChainScope.vst3/Contents/Helpers/QQChainScopeAgent'),
            ('db5035','Audio/Plug-Ins/Components/DB-5035 Qing Compressor.component/Contents/Resources/db5035_agent.py')]:
            p=lib/suffix
            p.parent.mkdir(parents=True)
            p.touch(mode=0o700)
            self.assertEqual(p,history._mac_path(provider,lib,apps))
        with self.assertRaisesRegex(history.Unavailable,'db_client_version_unverified'):
            history._db(p,['list'])

    def test_mac_permissions_and_no_retries(self):
        for code,reason in [(10,'accessibility_not_authorized'),(11,'cubase14_not_frontmost'),(12,'export_controls_unconfirmed')]:
            with patch.object(sys,'platform','darwin'),patch.object(Path,'is_file',return_value=True),patch.object(dialog.subprocess,'Popen') as proc:
                p=proc.return_value
                p.stdout=io.BytesIO()
                p.wait.return_value=p.poll.return_value=code
                self.assertEqual(dialog.inspect_or_invoke({})['reason'],reason)
                p.stdin.write.assert_not_called()
                self.assertEqual(proc.call_count,1)

    def test_mac_reject_reused_title(self):
        with patch.object(sys,'platform','darwin'),patch.object(Path,'is_file',return_value=True),patch.object(dialog.subprocess,'Popen') as proc:
            p=proc.return_value
            doc=(self.root/'elsewhere'/'Same name.cpr').as_uri()
            p.stdout=io.BytesIO(base64.b64encode(json.dumps(dict(document=doc)).encode())+b'\n')
            self.assertEqual(dialog.inspect_or_invoke({'source':str(self.root/'Same name.cpr')})['reason'],'project_path_changed')
            p.stdin.write.assert_not_called()


if __name__=='__main__':
    unittest.main()

