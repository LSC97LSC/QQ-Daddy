"""Listen to both original and edited MIDI through a real isolated QQ Daddy VST3/ARA host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import wave


def same_content(left,right):
    if isinstance(left,dict) and isinstance(right,dict):
        return left.keys()==right.keys() and all(same_content(v,right[k]) for k,v in left.items())
    if isinstance(left,list) and isinstance(right,list):
        return len(left)==len(right) and all(same_content(a,b) for a,b in zip(left,right))
    if isinstance(left,float) and isinstance(right,(int,float)):
        return abs(left-right)<1e-12  # JUCE JSON writes decimal doubles with 15 fractional places.
    return left==right


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("host","native_check","bundle","score","output"):
        parser.add_argument(key,type=Path)
    args=parser.parse_args()
    work=args.output.resolve()
    work.mkdir(parents=True,exist_ok=False)
    score=args.score.resolve(strict=True)
    wav=score.parent/"Source.wav"
    sheet=json.loads(score.read_bytes())
    assert hashlib.sha256(wav.read_bytes()).hexdigest()==sheet["audio_sha256"]==sheet["prism_reference"]["audio_sha256"]
    with wave.open(str(wav),"rb") as w:rate=w.getframerate()
    env=dict(os.environ, QQ_DADDY_ANALYZER=str(work/"missing"/"Analyzer.exe"),
             QQ_DADDY_SETTINGS_DIR=str(work/"prefs"))
    def cmd(out,*flags):
        return [str(args.host.resolve()),str(args.bundle.resolve()),str(wav),str(out),"--temp",str(work/"panels"),
                "--data",str(work/"sessions"),"--grid","changing",*map(str,flags)]
    hidden=subprocess.CREATE_NO_WINDOW
    birth=work/"birth"
    result=subprocess.run(cmd(birth,"--hold",0),env=env,capture_output=True,creationflags=hidden,timeout=25)
    assert result.returncode==0, result.stderr.decode(errors="replace")
    payload=dict(sheet,file=str(score),audio=str(wav))
    data=json.dumps({"format":"qq-project-scores-1","regions":[
        {"modification":"bridge.fixture.modification.1","score":payload}]},ensure_ascii=False,separators=(",",":")).encode()
    state=work/"reference.ara"
    state.write_bytes((birth/"document.ara").read_bytes()+b"QQSCORE1"+hashlib.sha256(data).digest()+data)
    live=work/"live"
    with (work/"host.log").open("wb") as log:
        host=subprocess.Popen(cmd(live,"--restore",state,"--mode","realtime","--hold",75),env=env,
                              stdout=log,stderr=log,creationflags=hidden)
        try:
            until=time.monotonic()+20
            while not (live/"ready.json").exists():
                if host.poll() is not None or time.monotonic()>until:
                    raise AssertionError("Real ARA host could not reopen the reference project")
                time.sleep(.03)
            runner=subprocess.run([str(args.native_check.resolve()),"--linked-ab",str(score),str(live),str(rate)],
                                  env=env,capture_output=True,creationflags=hidden,timeout=50)
            (work/"monitor.log").write_bytes(runner.stdout+runner.stderr)
            assert runner.returncode==0, (runner.stdout+runner.stderr).decode(errors="replace")
            (live/"stop").touch()
            assert host.wait(timeout=10)==0
        finally:
            if host.poll() is None:
                host.terminate();host.wait(8)
    restored=json.loads((live/"result.json").read_bytes())
    assert restored["restored"] and restored["editor_attached"] and not restored["original_prism_loaded_in_host"]
    assert all(c["image"].lower()=="conhost.exe" for c in restored["child_processes_seen"])
    sides={name:json.loads((live/(name+".json")).read_bytes()) for name in ("listen-B","listen-A","return-B")}
    assert sides["listen-A"]["output_hash"]!=sides["listen-B"]["output_hash"]==sides["return-B"]["output_hash"]
    archive=(live/"document.ara").read_bytes()
    ix=archive.index(b"QQSCORE1")+40
    saved=json.loads(archive[ix:])["regions"][0]["score"]
    assert same_content(saved["prism_reference"],sheet["prism_reference"]) and same_content(saved["notes"],sheet["notes"])
    report={"audio_sha256":sheet["audio_sha256"],"A_notes":len(saved["prism_reference"]["notes"]),"B_notes":len(saved["notes"]),
            "rendered_guide_hashes":{key:val["output_hash"] for key,val in sides.items()},
            "source_seek_s":7.25,"project_seek_s":sides["listen-A"]["host_seek_s"],"restored_reference":True,
            "matching_real_guide_pcm":True,"original_plugin_loaded":False,"B_archive_unchanged":True}
    (work/"verified.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report))


if __name__=="__main__":
    main()
