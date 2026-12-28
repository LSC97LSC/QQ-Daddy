"""Drive the installed ARA protocol through an isolated host and a real independent CLI."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import wave
from array import array


def main():
    spec=argparse.ArgumentParser(description=__doc__)
    for name in ("host","bundle","cli","output"):
        spec.add_argument(name,type=Path)
    spec.add_argument("--frozen-agent",action="store_true")
    args=spec.parse_args()
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=False)
    bundle=args.bundle.resolve(strict=True)
    assert not any("prism" in p.name.casefold() for p in bundle.rglob("*"))
    wav=root/"pitched fixture.wav"
    rate=22050
    segments=((.45,1.2,48),(6.35,6.85,60),(7.15,7.75,64),(8.1,8.7,67),(10,10.6,69))
    buf=array("h",[0])*(rate*14)
    for start,end,key in segments:
        first,last=round(start*rate),round(end*rate)
        for pos in range(first,last):
            t=(pos-first)/rate
            theta=math.tau*440*2**((key-69)/12)*t
            env=min(1,t/.012,(last-pos)/(rate*.024))
            buf[pos]=round(9200*env*(math.sin(theta)+.3*math.sin(2*theta)))
    with wave.open(str(wav),"wb") as stream:
        stream.setparams((1,2,rate,0,"NONE","PCM"));stream.writeframes(buf.tobytes())
    env=dict(os.environ,QQ_DADDY_ANALYZER=str(args.cli.resolve(strict=True)),
             PRISM_AGENT_BRIDGE_DATA_DIR=str(root/"sessions"),PRISM_AGENT_BRIDGE_TEMP_DIR=str(root/"panels"))
    # The normal user/Agent entry point must accept the same command before and after freezing.
    entry=Path(__file__).resolve().parents[3]/"qq_ai_daddy.py"
    def agent(*argv):
        command=[str(args.cli.resolve())] if args.frozen_agent else [sys.executable,str(entry)]
        result=subprocess.run([*command,"--prism-live",*map(str,argv)],env=env,
                              capture_output=True,timeout=125,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:raise RuntimeError(result.stderr.decode("utf-8",errors="replace"))
        return [json.loads(x) for x in result.stdout.splitlines() if x.strip()]
    def read(path):
        return json.loads(path.read_bytes())
    run=root/"analyse";cold=root/"reopen"
    def host(out,extra):
        return [str(args.host.resolve(strict=True)),str(bundle),str(wav),str(out),
                "--temp",env["PRISM_AGENT_BRIDGE_TEMP_DIR"],"--data",env["PRISM_AGENT_BRIDGE_DATA_DIR"],
                "--grid","changing","--mode","offline",*map(str,extra)]
    def wait(path,proc):
        until=time.monotonic()+90
        while not path.exists():
            if proc.poll() is not None or time.monotonic()>until:raise RuntimeError("Host stopped or timed out: "+str(path))
            time.sleep(.1)
    with (root/"host.log").open("wb") as log:
        h=subprocess.Popen(host(run,["--hold",120]),env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            wait(run/"ready.json",h)
            session=agent("open","--timeout",90)[0]
            sid=session["session_id"]
            assert session["status"]=="ready"
            score=read(Path(session["score_file"]))
            assert score["pitch_native"]["format"]=="qq-f32le-tiles-1"
            assert score["waveform"] and score["notes"] and score["original"]==score["notes"]
            grid=score["project_grid"]
            assert grid["origin"]=="ara-musical-context" and grid["quarter_at_source_zero"]==11
            assert grid["source_start_s"]==6.5 and grid["project_start_s"]==12.
            assert [(x["seconds"],x["beat"]) for x in grid["tempo"]]==[(0,0),(10,20),(12.75,24.125),(15.25,29.125)]
            assert [(x["numerator"],x["denominator"],x["bar"]) for x in grid["signatures"]]==[(4,4,1),(3,4,6),(6,8,8)]
            snap=agent("snapshot",sid)[0];assert snap["project_grid"]==grid
            pitch=agent("pitch",sid,"--axis","project","--start",12.1,"--end",12.8,"--low",60,"--high",60)
            assert pitch[0]["frame_zero_source_s"]==score["pitch_native"].get("first_center_seconds",0)
            assert sum(len(row["values"]) for row in pitch[1:])>=20
            selection=next(n for n in snap["notes"] if 6.5<=n["start_s"]<8.4)
            ops=root/"edit.json"
            ops.write_text(json.dumps({"operations":[dict(op="update",index=selection["index"],
                       expected_event_sha256=selection["event_sha256"],start_s=12.4,end_s=12.65,pitch_midi=74)]}),encoding="utf-8")
            edited=agent("apply",sid,"--axis","project","--operations",ops,"--base",snap["base"])[0]
            assert edited["applied"] and edited["host_revision_confirmed"]
            (run/"audit").touch();wait(run/"audit.json",h)
            audit=read(run/"audit.json")
            assert audit["mismatched_channel_samples"]==0
            assert any(abs(t-12.4)<1e-7 and abs(d-.25)<1e-7 and k==74 for t,d,k in audit["project_notes"])
            (run/"stop").touch();assert h.wait(10)==0
        finally:
            if h.poll() is None:h.terminate();h.wait(8)
    state=run/"analysed-document.ara"
    data=state.read_bytes();idx=data.index(b"QQSCORE1")+8
    assert hashlib.sha256(data[idx+32:]).digest()==data[idx:idx+32]
    saved=json.loads(data[idx+32:])["regions"][0]["score"]
    assert saved["revision"]==edited["revision"]
    # An unavailable engine must be harmless when the host reopens saved musical content.
    env["QQ_DADDY_ANALYZER"]=str(root/"missing"/"engine.exe")
    # The cold host uses the same on-disk score if present, but never needs to rerun inference.
    result=subprocess.run(host(cold,["--restore",state,"--hold",0]),env=env,capture_output=True,timeout=40,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode==0,result.stderr
    reopened=read(cold/"result.json");assert reopened["restored"] and not reopened["original_prism_loaded_in_host"]
    assert reopened["mismatched_channel_samples"]==0 and reopened["expected_nonzero_channel_samples"]>0
    assert (cold/"document.ara").read_bytes()==data
    assert all(c["image"].casefold()=="conhost.exe" for c in reopened["child_processes_seen"])
    assert (run/"modification.ara").read_bytes()==data
    # Relocated projects keep their committed note edits even when both side files have disappeared.
    folder=root/"relocated"; missing=root/"relocated-input.ara"
    obj=json.loads(data[idx+32:])
    row=obj["regions"][0]["score"]
    row["file"]=str(root/"missing"/"Review.qqscore");row["audio"]=str(root/"missing"/"source.wav")
    payload=json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode()
    missing.write_bytes(data[:idx]+hashlib.sha256(payload).digest()+payload)
    with (root/"relocated-host.log").open("wb") as log:
        h=subprocess.Popen(host(folder,["--restore",missing,"--hold",75]),env=env,
                           stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            wait(folder/"ready.json",h)
            recovered=agent("open","--timeout",45)[0]
            restored_score=read(Path(recovered["score_file"]))
            assert Path(restored_score["audio"]).is_file()
            assert restored_score["notes"]==saved["notes"] and restored_score["original"]==saved["original"]
            (folder/"stop").touch();assert h.wait(10)==0
        finally:
            if h.poll() is None:h.terminate();h.wait(8)
    relocated=read(folder/"teardown.json")
    assert all(c["image"].casefold()=="conhost.exe" for c in relocated["child_processes_seen"])
    report={"version":reopened["version"],"engine":score.get("analysis",{}).get("engine"),"pitch_format":score["pitch_native"]["format"],
            "recognized_notes":len(score["notes"]),"public_ara_notes":audit["project_notes"],
            "tempo_points":grid["tempo"],"meters":grid["signatures"],"agent_edit_host_confirmed":True,
            "project_archive_sha256":hashlib.sha256(data).hexdigest(),"cold_archive_identical":True,"modification_only_archive_identical":True,"relocated_recovered_without_engine":True,
            "dry_channel_mismatches":reopened["mismatched_channel_samples"],"cold_children":reopened["child_processes_seen"]}
    (root/"verified.json").write_text(json.dumps(report,indent=2),encoding="utf-8");print(json.dumps(report))


if __name__=="__main__":main()
