"""Exercise both onboarding paths without opening Live or editing a project."""
import json
from pathlib import Path
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root/'App'))
sys.path.insert(0, str(root/'packaging'))
import live_check
import mcp_hosts
import mcp_local_daw as local


def qq_call(name, args):
    return mcp_hosts.response(dict(jsonrpc="2.0", id=1, method="tools/call",
                              params=dict(name=name,arguments=args)))["result"]


def failures():
    hosts = qq_call("list_hosts",{})["structuredContent"]["hosts"]
    host = next(h for h in hosts if h['host']==local.LIVE)
    assert len(host['tools'])==5 and host["first_run"]["endpoint"]=="127.0.0.1:9877"
    for exc, expected in [(PermissionError(13,'denied'),'permission'),
                          (TimeoutError(),'Remote Scripts'),(ConnectionRefusedError(),'3350')]:
        with patch.object(local.socket,'create_connection',side_effect=exc):
            reply = qq_call('host_status',dict(host=local.LIVE))
            assert reply['isError'] and expected in reply['content'][0]['text']
    print("Live onboarding metadata, refusal, permission and timeout verified")


class SimulatedHTTP(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        assert self.path=='/mcp'
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(req["method"])
        if req["method"]=="initialize":
            result = dict(protocolVersion="2025-06-18",serverInfo={"name":"Producer Pal (simulated)"})
        else:
            assert self.headers.get("Mcp-Session-Id")=="fixture"
            if req["method"]=="notifications/initialized":
                self.send_response(202)
                self.end_headers()
                return
            assert req["method"]=="tools/list"
            result=dict(tools=[dict(name=n) for n in self.server.names])
        response=json.dumps(dict(jsonrpc="2.0",id=req["id"],result=result)).encode()
        ct="application/json"
        if self.server.sse:
            response=b'event: message\ndata: '+response+b'\n\n'
            ct="text/event-stream"
        self.send_response(200)
        self.send_header("Content-Type",ct)
        self.send_header("Mcp-Session-Id","fixture")
        self.end_headers()
        self.wfile.write(response)


def check_http():
    with HTTPServer(('127.0.0.1',0),SimulatedHTTP) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            for sse,valid in [(True,True),(False,True),(False,False)]:
                server.names=['ppal-connect','ppal-create-clip'] if valid else ['host_status']
                server.calls=[]
                server.sse=sse
                try:
                    result=live_check.producer_pal(server.server_port)
                    assert valid and result['tools']==server.names
                except ValueError as exc:
                    assert not valid and 'unverified' in str(exc)
                assert server.calls==['initialize','notifications/initialized','tools/list']
            print("Simulated Producer Pal JSON and SSE, wrong service rejection, zero writes verified")
        finally:
            server.shutdown()
            thread.join()


if __name__=='__main__':
    failures()
    check_http()
