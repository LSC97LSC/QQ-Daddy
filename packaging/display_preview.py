"""Save a short, offline VST3 audition and its editor frames in a NEW folder.
Requires Windows or macOS, QQ Daddy 1.5.12 CLI and a trusted installed stereo VST3.
Uses the Python standard library. Does not start or connect to a DAW.
"""
import argparse
import base64
import json
from pathlib import Path
import subprocess


def run(a):
    cli = a.cli.resolve(strict=True)
    source = str(a.source.resolve(strict=True))
    if a.output.exists():
        raise FileExistsError("Please choose a new output folder")
    proc = subprocess.Popen([str(cli), "--daw-mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    counter = 0
    def rpc(method, **params):
        nonlocal counter
        counter += 1
        payload = dict(jsonrpc="2.0", id=counter, method=method, params=params)
        proc.stdin.write((json.dumps(payload)+"\n").encode())
        proc.stdin.flush()
        reply = json.loads(proc.stdout.readline())
        if reply.get("id") != counter or "result" not in reply:
            raise RuntimeError(str(reply.get("error", "Unexpected MCP response")))
        return reply["result"]

    def tool(name, **kwargs):
        r = rpc("tools/call", name=name, arguments=kwargs)
        if r.get("isError"):
            raise RuntimeError(r["content"][0]["text"])
        return r["structuredContent"], r["content"]

    handle = None
    try:
        info = rpc("initialize", protocolVersion="2025-06-18", capabilities={},
                   clientInfo=dict(name="display-preview", version="1"))
        proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        if "plugin_display" not in [t["name"] for t in rpc("tools/list")["tools"]]:
            raise RuntimeError("Check CLI version. This example requires QQ Daddy 1.5.12 or later")
        src, _ = tool("render_sources", source=source)
        opts = dict(source=source, source_sha256=src["source_sha256"], track_id=a.track_id)
        if a.slot is None:
            if a.track_id != "audio":
                raise ValueError("Supply --slot for a saved project insert")
            opts.update(chain="dry", effects=[dict(cid=a.cid)])
        else:
            opts.update(chain="saved")
        rack, _ = tool("render_chain", **opts)
        slot = a.slot if a.slot is not None else 100
        if not any(c["slot"] == slot and c["cid"] == a.cid.upper() for c in rack["chain"]):
            raise ValueError("Slot or CID mismatch. Check render_chain")
        preview = dict(**opts, start=a.start, seconds=a.seconds,
                           cid=a.cid.upper(), slot=slot, at=a.seconds/2,
                           phases=["before","during","end","stopped"], stop_ms=500)
        data, parts = tool("plugin_display", intent="effect", preview=preview)
        handle = data["handle"]
        if data.get("route") != "isolated_preview" or data.get("live_host") is not False:
            raise ValueError("Expected a separate offline preview")
        display = data["display"]
        frames = [p for p in parts if p["type"] == "image"]
        _, sound = tool("listen_render", handle=handle, seconds=a.seconds)
        wav = base64.b64decode(next(p["data"] for p in sound if p["type"]=="audio"), validate=True)
        if wav[:4] != b"RIFF":
            raise ValueError("Unexpected audio format")
        a.output.mkdir(parents=True, exist_ok=False)
        (a.output/"audio.wav").write_bytes(wav)
        for item in display.get("samples",[]):
            if "image_index" in item and item["phase"] in ("before","during","end","stopped"):
                frame = frames[item["image_index"]]
                blob = base64.b64decode(frame["data"],validate=True)
                if blob.startswith(b"\x89PNG\r\n\x1a\n"):
                    (a.output/(item["phase"]+".png")).write_bytes(blob)
        data.pop("handle",None)
        data["server"]=info["serverInfo"]
        (a.output/"preview.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
        print(display["status"],display.get("during_to_end"),display.get("reason",""),a.output)
    finally:
        try:
            if handle:
                tool("release_render",handle=handle)
        finally:
            proc.stdin.close()
            proc.wait(timeout=20)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli",type=Path)
    parser.add_argument("source",type=Path)
    parser.add_argument("cid",help="32 hex digits from the installed plug-in")
    parser.add_argument("output",type=Path)
    parser.add_argument("--track-id",default="audio")
    parser.add_argument("--slot",type=int,help="insert slot in saved project")
    parser.add_argument("--start",type=float,default=0.)
    parser.add_argument("--seconds",type=float,default=3.)
    parsed=parser.parse_args()
    if not .1<=parsed.seconds<=4:
        parser.error("Choose 0.1 to 4 seconds")
    run(parsed)
