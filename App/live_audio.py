"""QQ Daddy local, on-demand insert listening. All audio stays in memory."""
import argparse
import array
import base64
import io
import json
import math
import os
from pathlib import Path
import socket
import sys
import wave


def discovery():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "QQ Daddy" / "Listening"
    return Path.home() / "Library/Application Support/QQ Daddy/Listening"


def request(record, command, seconds=2):
    with socket.create_connection(("127.0.0.1", record["port"]), timeout=.5) as sock:
        sock.settimeout(seconds + 4)
        with sock.makefile("rb") as incoming:
            if incoming.readline(80).rstrip() != record["greeting"].encode("ascii"):
                raise ValueError("Listening endpoint changed")
            sock.sendall((record["token"] + " " + command + "\n").encode("ascii"))
            line = incoming.readline(131072)
            if not line.endswith(b"\n"):
                raise ValueError("Invalid or inactive listening endpoint")
            if command == "LIST":
                return json.loads(line)
            fields = line.decode("ascii").strip().split()
            if len(fields) != 4 or fields[0] != "PCM":
                raise ValueError(line.decode("utf8", "replace").strip())
            rate, channels, frames = int(round(float(fields[1]))), int(fields[2]), int(fields[3])
            if not (8000 <= rate <= 384000 and channels in (1, 2) and 1 <= frames <= rate * 4):
                raise ValueError("Unsupported sample format")
            raw = incoming.read(frames * channels * 4)
            if len(raw) != frames * channels * 4:
                raise ValueError("Incomplete audio window")
            return rate, channels, raw


def hosts():
    for file in sorted(discovery().glob("*.json")):
        try:
            rec = json.loads(file.read_text(encoding="utf-8-sig"))
            if (len(rec["greeting"]) == 64 and len(rec["token"]) == 64 and set(rec["token"]) <= set("0123456789abcdefABCDEF")
                    and 0 < rec["port"] < 65536):
                yield file.stem, rec
        except (OSError, ValueError, TypeError, KeyError):
            continue


def list_taps(host_filter=None):
    result = []
    for host, rec in hosts():
        try:
            if host_filter is not None and not host_filter(rec.get('host','')):
                continue
            for tap in request(rec, "LIST"):
                result.append(dict(host=rec["host"], source=host + "/" + tap["id"],
                                   name=tap["name"], rate=tap["rate"], channels=tap["channels"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def read_tap(source, seconds):
    if not isinstance(source, str) or not isinstance(seconds, (int, float)) or not .05 <= seconds <= 4:
        raise ValueError("Choose a source and 0.05–4 seconds")
    host, sep, tap = source.partition("/")
    if not sep or len(tap) != 32 or any(c not in "0123456789abcdefABCDEF" for c in tap):
        raise ValueError("Invalid source ID")
    rec = dict(hosts()).get(host)
    if rec is None:
        raise ValueError("Listening source closed")
    return request(rec, f"LISTEN {tap} {round(seconds * 1000)}", seconds)


def audio_content(source, seconds, *, metrics_only=False):
    rate, channels, raw = read_tap(source, seconds)
    return encode_window(source,rate,channels,raw,metrics_only=metrics_only)


def encode_window(source, rate, channels, raw, *, metrics_only=False):
    samples = array.array("f")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    if any(not math.isfinite(s) for s in samples):
        raise ValueError("Channel contains non-finite audio")
    peak = max(abs(s) for s in samples)
    def db(v):
        return round(20*math.log10(v), 3) if v else None
    rms=math.sqrt(math.fsum(x*x for x in samples)/len(samples))
    info = dict(source=source,rate=rate,channels=channels,frames=len(samples)//channels,
                seconds=len(samples)/channels/rate,host_peak=peak,sample_peak_dbfs=db(peak),
                rms_dbfs=db(rms),silent=peak==0,near_silent=peak<1e-5,
                overs=sum(abs(x)>1 for x in samples))
    if metrics_only:
        return [{"type":"text","text":json.dumps(info)}]
    # Keep relative channel level and dynamics, including a known gain for floating-point overs.
    gain = 1 / max(1, peak)
    pcm = array.array("h", (round(s * gain * 32767) for s in samples))
    if sys.byteorder != "little":
        pcm.byteswap()
    memory = io.BytesIO()
    with wave.open(memory, "wb") as out:
        out.setparams((channels, 2, rate, 0, "NONE", ""))
        out.writeframes(pcm.tobytes())
    info.update(encoding_gain=gain)
    return [{"type":"text","text":json.dumps(info)},
            {"type":"audio","mimeType":"audio/wav","data":base64.b64encode(memory.getvalue()).decode("ascii")}]


TOOLS = [
    dict(name="list_audio_taps", description="List available live inserts in Cubase and other local hosts.",
         inputSchema={"type":"object","properties":{},"additionalProperties":False}),
    dict(name="listen_audio", description="Receive the next short mono/stereo window from one insert, in memory.",
         inputSchema={"type":"object","properties":{"source":{"type":"string"},
                      "seconds":{"type":"number","minimum":.05,"maximum":4,"default":1}},
                      "required":["source"],"additionalProperties":False})]


def serve():
    from product_edition import current
    for line in sys.stdin.buffer:
        req = {}
        try:
            req = json.loads(line)
            if "id" not in req:
                continue
            method = req.get("method")
            if method == "initialize":
                offered = req.get("params",{}).get("protocolVersion")
                version = offered if offered in ("2024-11-05","2025-03-26","2025-06-18","2025-11-25") else "2025-06-18"
                result = dict(protocolVersion=version,capabilities={"tools":{}},
                              serverInfo={"name":"QQ Daddy Live Audio","version":current.version})
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools":TOOLS}
            elif method == "tools/call":
                name = req["params"]["name"]
                args = req["params"].get("arguments", {})
                if name == "list_audio_taps":
                    content = [{"type":"text","text":json.dumps(list_taps(),ensure_ascii=False)}]
                elif name == "listen_audio":
                    content = audio_content(args["source"], args.get("seconds",1))
                else:
                    raise ValueError("Unknown tool")
                result = {"content":content}
            else:
                raise ValueError("Unsupported method")
            response = {"result":result}
        except (KeyError, TypeError, ValueError, OSError) as exc:
            if isinstance(req,dict) and req.get("method")=="tools/call":
                response = {"result":{"isError":True,"content":[{"type":"text","text":str(exc)}]}}
            else:
                response = {"error":{"code":-32600,"message":str(exc)}}
        response.update(jsonrpc="2.0",id=req.get("id") if isinstance(req,dict) else None)
        sys.stdout.buffer.write((json.dumps(response,ensure_ascii=True)+"\n").encode("ascii"))
        sys.stdout.buffer.flush()


def main(args):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("mcp")
    subs.add_parser("list")
    read = subs.add_parser("listen")
    read.add_argument("source")
    read.add_argument("--seconds", type=float, default=1)
    params = parser.parse_args(args)
    if params.action == "mcp":
        return serve()
    try:
        result = list_taps() if params.action == "list" else audio_content(params.source, params.seconds)
        print(json.dumps(result,ensure_ascii=True))
        return 0
    except (ValueError,OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

