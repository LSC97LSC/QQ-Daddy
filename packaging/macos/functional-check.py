"""Exercise the packaged CLI on generated audio, including filenames with CJK."""
import json, math, os, struct, subprocess, sys, wave
from pathlib import Path

cli=Path(sys.argv[1])
work=Path(sys.argv[2])/"中文路径 · 第03幕（修订）"
work.mkdir()
audio=work/"钢琴 和弦.wav"
with wave.open(str(audio),"wb") as f:
    f.setparams((1,2,44100,0,"NONE","not compressed"))
    frames=bytearray()
    for n in range(44100*4):
        t=n/44100
        freq=220 if t<2 else 329.6276
        env=min(1,(t%2)/.01,(2-t%2)/.04)
        x=sum(math.sin(2*math.pi*k*freq*t)/k for k in (1,2,3))
        frames.extend(struct.pack("<h",int(x*env*7000)))
    f.writeframes(frames)
score=work/"编辑谱面.qqscore"
subprocess.run([cli,"--analyze-standalone",audio,score],check=True)
if not score.is_file() or score.stat().st_size<100: raise ValueError("Missing independent score")
if os.environ.get("QQ_EDITION") == "lite":
    print("Lite audio transcription produced a score", score.stat().st_size, flush=True)
    sys.exit(0)
for model,expected in [("mdx5",5),("mdx6",6),("htdemucs_6s",6)]:
    request=work/(model+".json")
    request.write_text(json.dumps(dict(op="stems.split",source=str(audio),device="cpu",model=model,output_parent=str(work)),ensure_ascii=False))
    receipt=work/(model+"-result.json")
    proc=subprocess.run([cli,"--project-api",request,"--result-file",receipt])
    data=json.loads(receipt.read_text())
    if proc.returncode: raise RuntimeError(f"{model}: {data}")
    stems=data["result"]["stems"]
    if len(stems)!=expected or not all(Path(p).is_file() for p in stems.values()): raise ValueError(model)
    print("Verified",model,len(stems),"outputs",flush=True)

