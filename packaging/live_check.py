"""Read-only Ableton Live preflight for QQ Daddy and an optional Producer Pal service."""
import argparse
import hashlib
import http.client
import json
from pathlib import Path
import subprocess
import sys


def message(method, number=None, **params):
    obj = dict(jsonrpc="2.0", method=method, params=params)
    if number is not None:
        obj["id"] = number
    return obj


HELLO = message("initialize", 1, protocolVersion="2025-06-18", capabilities={},
                clientInfo={"name": "qq-daddy-live-check", "version": "1.5.19"})
READY = message("notifications/initialized")
TOOLS = message("tools/list", 2)


def qq(cli, library):
    cli = cli.expanduser().resolve(strict=True)
    base = cli.parent.parent/"Resources" if cli.parent.name == "MacOS" else cli.parent
    source = base/"宿主扩展/Ableton Live/AbletonMCP/__init__.py"
    report = dict(bundled=str(source), source_present=source.is_file(), active=False)
    if library:
        installed = library.expanduser()/"Remote Scripts/AbletonMCP/__init__.py"
        report.update(script=str(installed), present=installed.is_file())
        if installed.is_file() and source.is_file():
            report["matches_bundle"] = hashlib.sha256(source.read_bytes()).digest() == hashlib.sha256(installed.read_bytes()).digest()
    ops = [HELLO, READY, TOOLS, message("tools/call",3,name="list_hosts",arguments={})]
    for i, name in enumerate(("host_status","list_channels"),4):
        ops.append(message("tools/call",i,name=name,arguments={"host":"Ableton Live"}))
    raw = "".join(json.dumps(item)+"\n" for item in ops).encode()
    try:
        job = subprocess.run([str(cli),"--daw-mcp"],input=raw,capture_output=True,timeout=35,check=True)
        data = {row["id"]:row for row in map(json.loads,job.stdout.splitlines())}
        report["adapter"] = next(h for h in data[3]["result"]["structuredContent"]["hosts"] if h["host"]=="Ableton Live")
        for i, key in ((4,"status"),(5,"tracks")):
            row = data[i]
            if "error" in row or row["result"].get("isError"):
                report["error"] = row.get("error") or row["result"]["content"][0]["text"]
                break
            report[key] = row["result"]["structuredContent"]
        report["active"] = bool(report.get("status",{}).get("active") and "tracks" in report)
    except Exception as exc:
        report["error"] = str(exc) or "Adapter not listed or response incomplete"
    if not report["active"]:
        report["next"] = "Check local TCP permission, Live, actual User Library, AbletonMCP Control Surface and 9877. See 01-Ableton Live 首次连接.md."
    return report


def producer_pal(port=3350):
    headers = {"Accept":"application/json, text/event-stream","Content-Type":"application/json"}
    for msg in (HELLO,READY,TOOLS):
        conn = http.client.HTTPConnection("127.0.0.1",port,timeout=5)
        try:
            conn.request("POST","/mcp",json.dumps(msg).encode(),headers)
            response = conn.getresponse()
            if response.status not in (200,202,204):
                raise ValueError("HTTP " + str(response.status))
            if "id" not in msg:
                continue
            if response.getheader("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = response.getheader("Mcp-Session-Id")
            if response.getheader("Content-Type","").startswith("text/event-stream"):
                for _ in range(100):
                    line = response.readline(2097152)
                    if not line:
                        raise ValueError("SSE disconnected")
                    if line.startswith(b"data:"):
                        row = json.loads(line[5:])
                        if row.get("id")==msg["id"]:
                            break
                else:
                    raise ValueError("No matching SSE reply")
            else:
                row = json.loads(response.read(2097152))
            if row.get("id")!=msg["id"] or "result" not in row:
                raise ValueError("MCP response not verified")
            result = row["result"]
            if msg is HELLO:
                info = result["serverInfo"]
                headers["MCP-Protocol-Version"] = result["protocolVersion"]
            else:
                names = [t["name"] for t in result["tools"] if t["name"].startswith("ppal-")]
                if "ppal-connect" not in names:
                    raise ValueError("Producer Pal tools unverified")
                return dict(server=info, tools=names, verified="tools only", next="ppal-connect and ppal-read-live-set")
        finally:
            conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli",type=Path)
    parser.add_argument("--library",type=Path)
    parser.add_argument("--producer-pal",action="store_true")
    args = parser.parse_args()
    if not args.cli and not args.producer_pal:
        parser.error("Specify --cli or --producer-pal")
    out = {}
    for key,enabled,call in (("QQ Daddy",args.cli,lambda:qq(args.cli,args.library)),("Producer Pal",args.producer_pal,producer_pal)):
        if enabled:
            try:
                out[key] = call()
            except Exception as exc:
                out[key] = dict(error=str(exc),next="See 01-Ableton Live 首次连接.md")
    print(json.dumps(out,ensure_ascii=True,indent=2))
    sys.exit(int(any("error" in r or r.get("active") is False for r in out.values())))
