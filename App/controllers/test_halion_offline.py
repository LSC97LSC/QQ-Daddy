"""Opt-in, local CPU-only smoke test. Arguments: QQ Daddy CLI, Cubase Artist
Symphonic Orchestra.cpr, NEW scratch directory. Requires licensed HALion Sonic
and its factory library. Does not start Cubase or change the template.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import wave

VOICES = (("Violins 1 (G2-D6)", 74), ("Violins 2 (G2-D6)", 69),
          ("Viola (C2-D5)", 60), ("Celli (C1-G4)", 48))
CID = "8070628D8A894713A7FF69E89507DAEA"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(cli, template, work):
    def request(op, **args):
        p = subprocess.run([str(cli), "--project-api", "-"], timeout=160, capture_output=True,
                           input=json.dumps(dict(op=op, **args)).encode())
        r = json.loads(p.stdout)
        assert not p.returncode and "error" not in r, (p.returncode, r, p.stderr[:512])
        return r

    original = digest(template)
    work.mkdir(parents=True, exist_ok=False)
    output = work / "String test.cpr"
    rows = [dict(type="instrument", name=f"Part {n}", template_project=str(template),
                 template_track=name, notes=[dict(pitch=pitch, velocity=82, start=.1, duration=1.8)])
            for n, (name, pitch) in enumerate(VOICES)]
    created = request("create_project", destination=str(output), bpm=90,
                      meter=[4, 4], tracks=rows)["result"]
    assert created["verified"] and created["sha256"] == digest(output)
    notes = request("query", source=str(output), kind="note", limit=100)["items"]
    assert sorted((x["track"], x["values"]["pitch"]) for x in notes) == [
        (s["name"], s["notes"][0]["pitch"]) for s in rows]
    inventory = request("instrument.list", source=str(output))
    assert inventory["source_sha256"] == created["sha256"] and len(inventory["instances"]) == 4
    for i, n in enumerate((0, 1, 2, 3, 0)):
        row, = (x for x in inventory["instances"] if x["track"] == rows[n]["name"])
        assert row["cid"] == CID
        clip = work / f"check-{i}.wav"
        result = request("instrument.audition", source=str(output), source_sha256=created["sha256"],
                         track_id=row["track_id"], cid=CID, notes=rows[n]["notes"], preroll=3,
                         seconds=3, bpm=90, destination=str(clip))
        assert result["source_sha256"] == created["sha256"] and result["cid"] == CID
        assert not result["live_host"] and not result["metrics"]["silent"]
        with wave.open(str(clip), "rb") as f:
            assert (f.getframerate(), f.getnchannels(), f.getnframes()) == (48000, 2, 144000)
            assert any(f.readframes(f.getnframes()))
        print(row["track"], result["metrics"], flush=True)
    assert digest(template) == original and digest(output) == created["sha256"]


if __name__ == "__main__":
    check(*(Path(a).resolve() for a in sys.argv[1:]))
