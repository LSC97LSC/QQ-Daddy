"""Synthetic fixtures; no access to projects, active hosts, or user registries."""
import json
import unittest
from unittest.mock import patch
import mcp_history as h
import mcp_display as d
import mcp_render as r

SUPER=dict(provider="super",instance="a"*32)
PRE=dict(source="test.wav",source_sha256="b"*64,track_id="audio",chain="dry",slot=100,
         effects=[dict(cid="c"*32)],cid="c"*32,start=0,seconds=1.5)
LIVE=dict(provider="live",rackId="m1",channel=2,slot=0,binding="binding-1",instance="eff1")
BRIDGE=dict(provider="bridge",bridge="a1",rack="sc",slot=0,binding="binding-1",instance="eff1")


def ask(intent,**params):
    return h.response(dict(id=1,params=dict(name="plugin_display",arguments=dict(intent=intent,**params))))["result"]


def rack(a,status,**data):
    graph=dict(status=status,source="plugin_native",mode="frozen",sampleRateHz=48000,count=2,
        firstSample=960,stepSamples=48,generation="e7",revision="c2",clock="provider_samples",
        curves=[dict(channel=0,unit="dB",signal="gainReduction",values=[0,-2.25])])
    graph.update(data)
    insert=dict(slot=a["slot"],instance=a["instance"],binding=a["binding"],display=graph)
    if a["provider"]=="bridge":
        return dict(insert,bridge=a["bridge"],rack=a["rack"])
    return dict(channel=a["channel"],rackId=a["rackId"],insert=insert)


def preview(*args):
    return dict(handle="one",display=dict(status="captured",same_instance_audio=True)),[dict(type="image")]


class TestDisplay(unittest.TestCase):
    def test_effect_never_touches_a_live_helper(self):
        with patch.object(h,"_path",side_effect=AssertionError),patch.object(r,"execute",side_effect=preview) as call:
            result=ask("effect",preview=PRE)
            call.assert_called_once_with("render_display",PRE)
            out=result["structuredContent"]
            self.assertFalse(out["live_host"])
            self.assertIsNone(out["native_availability"])
            self.assertFalse(out["history_substitute"])
            self.assertEqual(result["content"][1]["type"],"image")

    def test_list_is_not_authorization(self):
        for items in ([],[dict(instance=SUPER["instance"])]):
            with patch.object(h,"_query",return_value=dict(instances=items)):
                x=h.invoke("plugin_history_list",dict(provider="super"))["providers"][0]["availability"]
                self.assertEqual(x["discovered"],bool(items))
                self.assertIsNone(x["authorized"])
                self.assertIsNone(x["readable"])
                self.assertIsNone(x["history_available"])

    def test_direct_data_preserved(self):
        with patch.object(r,"execute",side_effect=AssertionError):
            for target,data in [
                (SUPER,dict(current=dict(source="input",history="frozen",channels=[dict(rows=[[0,0,0]])]))),
                (dict(SUPER,provider="chainscope"),dict(state="live",curves=[dict(spectrum=dict(live_db=[-72.]))])),
                (dict(SUPER,provider="db5035",capture="q"),dict(capture="q",kind="frozen",rows=[[1,2,3]]))]:
                with patch.object(h,"_query",return_value=data):
                    x=ask("prefer_history",native=target,preview=PRE)["structuredContent"]
                    self.assertEqual(x["route"],"native")
                    self.assertTrue(x["availability"]["history_available"])
                    self.assertEqual(x["data"],data)
                    self.assertFalse(x["verified_sound"])

    def test_hidden_and_empty_are_different(self):
        for code,history in (("hidden",None),("no_history",False),("no_display",None),("no_data",False)):
            with patch.object(h,"_query",side_effect=h.Unavailable(code)),patch.object(r,"execute",side_effect=preview) as go:
                out=ask("history",native=SUPER)
                self.assertTrue(out["isError"])
                self.assertIs(out["structuredContent"]["availability"]["history_available"],history)
                go.assert_not_called()
                out=ask("prefer_history",native=SUPER,preview=PRE)["structuredContent"]
                go.assert_called_once_with("render_display",PRE)
                self.assertEqual(out["native_availability"]["code"],code)
                self.assertEqual(out["route"],"isolated_preview")

    def test_access_and_identity_fail_closed(self):
        with patch.object(r,"execute",side_effect=AssertionError) as run:
            for code in ("denied","expired","stale","access_disabled_or_unavailable","instance_changed",
                         "helper_missing","helper_timeout","unavailable","busy","no_instances","range_unavailable"):
                with patch.object(h,"_query",side_effect=h.Unavailable(code)):
                    self.assertTrue(ask("prefer_history",native=SUPER,preview=PRE)["isError"])
            with patch.object(h,"_query",side_effect=h.Unavailable("hidden","denied")):
                self.assertTrue(ask("prefer_history",native=SUPER,preview=PRE)["isError"])
            run.assert_not_called()

    def test_both_racks_and_binding(self):
        for a in (LIVE,BRIDGE):
            f=rack(a,"ready")
            with patch.object(h,"_query",return_value=f):
                x=ask("history",native=a)["structuredContent"]
                self.assertEqual(x["mode"],"frozen")
                self.assertTrue(x["availability"]["history_available"])
                self.assertEqual(x["data"],f)
                f.get("insert",f)["binding"]="b2"
                x=ask("prefer_history",native=a,preview=PRE)
                self.assertTrue(x["isError"])
                self.assertIn("stale_binding",x["content"][0]["text"])

    def test_rack_only_retries_once_on_live_pending(self):
        for second in ("ready","pending"):
            with patch.object(h,"_query",side_effect=[rack(LIVE,"pending"),rack(LIVE,second)]) as q,patch.object(d.time,"sleep") as sleep:
                x=ask("history",native=LIVE)["structuredContent"]
                self.assertEqual(x["display_status"],second)
                self.assertEqual(q.call_count,2)
                self.assertEqual(q.call_args_list[0],q.call_args_list[1])
                sleep.assert_called_once_with(.06)
        for a,code in ((BRIDGE,"pending"),(LIVE,"busy"),(LIVE,"expired")):
            with patch.object(h,"_query",return_value=rack(a,code)) as q:
                self.assertEqual(ask("history",native=a)["structuredContent"]["display_status"],code)
                self.assertEqual(q.call_count,1)

    def test_missing_rack_graph_is_never_silence(self):
        for a in (LIVE,BRIDGE):
            for code in ("hidden","no_history","provider_missing","no_graph_history"):
                with patch.object(h,"_query",return_value=rack(a,"unavailable",reasonCode=code)),patch.object(r,"execute",side_effect=preview) as go:
                    x=ask("prefer_history",native=a,preview=PRE)["structuredContent"]
                    self.assertEqual(x["native_availability"]["code"],code)
                    go.assert_called_once()
            with patch.object(h,"_query",return_value=rack(a,"unavailable",reason="No provider or invalid data")):
                x=ask("prefer_history",native=a,preview=PRE)["structuredContent"]
                self.assertIsNone(x["availability"]["history_available"])
                self.assertEqual(x["route"],"native")

    def test_rack_hardware_and_missing_values(self):
        for data in (dict(curves=[]),dict(count=3),dict(curves=[dict(values=[1,None])])):
            with patch.object(h,"_query",return_value=rack(LIVE,"ready",**data)):
                x=ask("history",native=LIVE)["structuredContent"]
                self.assertEqual(x["availability"]["code"],"invalid_graph")
                self.assertIsNone(x["availability"]["history_available"])
        graph=rack(BRIDGE,"ready",source="hardware_return",mode="transport_held",beforeLinear=[[1.,.5]],afterLinear=[[1.,.4]])
        with patch.object(h,"_query",return_value=graph):
            x=ask("history",native=BRIDGE)["structuredContent"]
            self.assertTrue(x["availability"]["history_available"])

    def test_new_stale_or_denied_provider(self):
        for a in (LIVE,BRIDGE):
            with patch.object(h,"_query",return_value=rack(a,"unavailable",reasonCode="denied")):
                x=ask("prefer_history",native=a,preview=PRE)
                self.assertTrue(x["isError"])
                self.assertFalse(x["structuredContent"]["availability"]["authorized"])
        with patch.object(h,"_query",side_effect=h.Unavailable("hidden","secret token: 11")):
            self.assertNotIn("secret token",json.dumps(ask("history",native=SUPER)))

    def test_windows_retained_across_hide(self):
        for reason in ('visible_window_required','held_expired','hide_pending'):
            state=h.Unavailable('hidden',reason).availability
            self.assertEqual(d._can_preview(state),reason=='visible_window_required')
        self.assertTrue(d._can_preview(h.Unavailable('no_history','empty_display_generation').availability))
        ready=dict(current=dict(heldAtHide=True,history='frozen',channels=[dict(rows=[[0,-10,-13]])]))
        self.assertTrue(d.assess('super','qqsc_display',ready)['retained'])
        avail=d.assess('live','live_display',{},rack(LIVE,'ready',historyState='retained',reasonCode='hidden')['insert']['display'])
        self.assertTrue(avail['retained'] and avail['history_available'])
        empty=d.assess('live','live_display',{},dict(source='plugin_native',status='unavailable',
                        reasonCode='unknown',providerFound=True,readable=False,historyAvailable=None))
        self.assertIs(empty['provider_found'],True)
        self.assertIs(empty['readable'],False)
        self.assertIsNone(empty['authorized'])
        self.assertIsNone(empty['history_available'])
        self.assertFalse(d._can_preview(empty))

    def test_real_helper_shape_preserves_only_a_confirmed_window(self):
        import subprocess
        native=dict(SUPER,provider='chainscope')
        def run(*args,**kwargs):
            payload=dict(instance=SUPER['instance'],status='no_display',display_v1=dict(
                permission=True,retained=True,readable=True,reasonCode='retained_capture',
                window='d'*32,token='private-value'))
            packet=dict(id=2,jsonrpc='2.0',result=dict(content=[dict(text=json.dumps(payload))],isError=True))
            return subprocess.CompletedProcess([],0,stdout=json.dumps(packet).encode())
        with patch.object(h,'_path',return_value=h.Path(__file__)),patch.object(h.subprocess,'run',side_effect=run),patch.object(r,'execute') as render:
            result=ask('prefer_history',native=native,preview=PRE)
            info=result['structuredContent']['availability']
            self.assertIs(info['authorized'],True)
            self.assertEqual(info['retained_window'],'d'*32)
            self.assertNotIn('private-value',json.dumps(result))
            self.assertIsNone(info['history_available'])
            render.assert_not_called()

    def test_invalid_requests_do_nothing(self):
        with patch.object(h,"_query") as q,patch.object(r,"execute") as go:
            for a in (dict(intent="prefer_history",native=SUPER),dict(intent="history",native=SUPER,preview=PRE),
                      dict(intent="effect",native=SUPER,preview=PRE),dict(intent="history",native=dict(SUPER,action="pin")),
                      dict(intent="prefer_history",native=dict(SUPER,provider="db5035"),preview=PRE),
                      dict(intent="effect",preview={k:v for k,v in PRE.items() if k!="chain"}),
                      dict(intent="prefer_history",native=LIVE,preview=dict(PRE,cid="short")),
                      dict(intent="prefer_history",native=SUPER,preview=dict(PRE,seconds=20))):
                self.assertTrue(ask(**a)["isError"])
            q.assert_not_called()
            go.assert_not_called()


if __name__=="__main__":
    unittest.main()
