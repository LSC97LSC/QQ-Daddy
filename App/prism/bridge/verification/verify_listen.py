"""Cross-process verification against regular instances of the shipping VST3."""
import argparse
import base64
import io
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
import live_audio


def main():
    p=argparse.ArgumentParser()
    for name in ("host","bundle","cli","report"):
        p.add_argument(name,type=Path)
    args=p.parse_args()
    host=subprocess.Popen([str(args.host),"--audio-taps",str(args.bundle),"128","18"],
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        first=host.stdout.readline()
        if not first:
            raise RuntimeError(host.stderr.read().decode(errors="replace"))
        initial=json.loads(first)
        for _ in range(25):
            taps=[s for s in live_audio.list_taps() if s['host']==args.host.stem]
            if len(taps)==128:
                break
            time.sleep(.1)
        assert len(taps)==len({s['source'] for s in taps})==128, len(taps)
        for _ in range(3):
            host.stdout.readline()
        lines=[{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}},
               {"jsonrpc":"2.0","id":2,"method":"tools/list"},
               {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"listen_audio","arguments":{
                   "source":taps[0]["source"],"seconds":4}}}]
        replies=subprocess.run([str(args.cli),"--live-audio","mcp"],
                               input=b"".join(json.dumps(r).encode()+b"\n" for r in lines),
                               capture_output=True,timeout=15,check=True)
        init,tools,reply=[json.loads(line)["result"] for line in replies.stdout.splitlines()]
        assert {t["name"] for t in tools["tools"]}=={"listen_audio","list_audio_taps"},tools
        assert not reply.get("isError"),reply
        meta=json.loads(reply["content"][0]["text"])
        with wave.open(io.BytesIO(base64.b64decode(reply["content"][1]["data"]))) as reader:
            import array
            assert (reader.getnframes(),reader.getnchannels(),reader.getframerate())==(192000,2,48000)
            pcm=array.array("h",reader.readframes(reader.getnframes()))
        left=pcm[::2];right=pcm[1::2]
        verify=max(abs(a+2*b) for a,b in zip(left,right))
        rising=sum(a<0<=b for a,b in zip(left,left[1:]))
        assert verify<=2 and abs(rising/4-440)<1 and abs(meta["host_peak"]-.2)<.001
        rest,err=host.communicate(timeout=25)
        assert host.returncode==0,err
        measures=[json.loads(line) for line in rest.splitlines()]
        def median(lo,hi):
            return round(statistics.median(r["us_per_block"] for r in measures if lo<=r["second"]<=hi),3)
        info=dict(version=init["serverInfo"]["version"],instances=128,sample_rate=48000,block_frames=256,
                  private_increment_1_to_128_bytes=initial["private_after_all"]-initial["private_after_first"],
                  idle_128_us_per_block=median(10,16),one_listening_128_us_per_block=median(5,6),
                  captured_seconds=4,original_float_peak=meta["host_peak"],frequency_hz=rising/4,
                  stereo_relation_error_lsb=verify,block_timings=measures)
        args.report.write_text(json.dumps(info,indent=2),encoding="utf8")
        print({k:v for k,v in info.items() if k!="block_timings"})
    finally:
        if host.poll() is None:
            host.terminate()
            host.wait(5)

if __name__=="__main__":
    main()

