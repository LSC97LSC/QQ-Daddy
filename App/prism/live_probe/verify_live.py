"""Headless integration test with the two missed notes in the 12-second short-notes.wav fixture."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archive.prism_archive import read_archive, read_matrix_row
from edit.archive_notes import edit_archive_bytes, inspect_archive_bytes


def sha(data):
    return hashlib.sha256(data).hexdigest()


def put(path, data):
    staged = path.with_suffix(path.suffix + ".pending")
    with staged.open("xb") as output:
        output.write(data)
    staged.rename(path)


class Session:
    def __init__(self, worker, wav, area, resume=None):
        area.mkdir()
        self.session = area / "session"
        self.session.mkdir()
        self.out = area / "initial"
        self.log = (area / "worker.log").open("wb")
        command = [str(worker), str(wav), str(self.out), "--source-start", "6.5",
                   "--duration", "2", "--playback-start", "12", "--hidden",
                   "--bridge-session", str(self.session), "--parent-pid", str(os.getpid())]
        if resume:
            command.extend(["--resume-notes", str(resume)])
        self.process = subprocess.Popen(command, stdout=self.log, stderr=subprocess.STDOUT,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
        self.ready = self.wait_json(self.session / "ready.json")
        assert self.ready["ok"], self.ready

    def wait_json(self, path, timeout=22):
        end = time.monotonic() + timeout
        while not path.is_file() and time.monotonic() < end and self.process.poll() is None:
            time.sleep(.025)
        if not path.is_file():
            raise RuntimeError(f"missing {path}, child exit {self.process.poll()}")
        return json.loads(path.read_text("utf-8"))

    def command(self, request_id, op, data=None, expect=True):
        queue = self.session / "inbox"
        if data is not None:
            put(queue / (request_id + ".ara"), data)
        put(queue / (request_id + ".req"), (op + "\n").encode("ascii"))
        result = self.wait_json(self.session / "out" / request_id / "result.json")
        assert result["ok"] is expect, result
        return result

    def close(self):
        if self.process.poll() is None:
            try:
                self.command("close", "CLOSE")
                self.process.wait(timeout=6)
            finally:
                if self.process.poll() is None:
                    self.process.terminate()
                    self.process.wait(timeout=6)
        self.log.close()


def official(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return [(int(r["pitch_number"]), float(r["start_s"]), float(r["note_duration_s"])) for r in csv.DictReader(stream, delimiter="\t")]


def values(arc):
    meta = read_archive(arc)["modifications"][0]["regions"][0]
    desc = meta["matrices"]["note"]
    raw = arc.read_bytes()
    a = desc["offset"]
    return {
        "matrix_sha256": sha(raw[a:a + desc["cols"] * desc["rows"] * 4]),
        "shape": [desc["rows"], desc["cols"]],
        "g4_frame290": read_matrix_row(arc, desc, 67 - 21, 290, 291)[0],
        "c5_frame324": read_matrix_row(arc, desc, 72 - 21, 324, 325)[0],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("worker", type=Path)
    ap.add_argument("wav", type=Path)
    ap.add_argument("new_test_root", type=Path)
    args = ap.parse_args()
    work = args.new_test_root.resolve()
    work.mkdir()
    results = {}
    s = Session(args.worker.resolve(), args.wav.resolve(), work / "first")
    try:
        before = s.command("before", "SNAPSHOT")
        first = s.session / "out" / "before"
        raw = (first / "document.ara").read_bytes()
        meta = inspect_archive_bytes(raw)
        assert not official(first / "ara-notes.tsv")
        result = values(first / "document.ara")
        assert result["g4_frame290"] > .8 and result["c5_frame324"] > .9
        edit, receipt = edit_archive_bytes(raw, expected_sha256=before["archive_sha256"], target=meta["regions"][0]["target"],
            operations=[{"op":"add", "pitch_midi":67,"start_s":6.96,"end_s":7.032,"volume":.75},
                        {"op":"add", "pitch_midi":72,"start_s":7.752,"end_s":7.896,"volume":.75}])
        (work / "agent-edits.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        applied = s.command("applied", "APPLY\nbefore", edit)
        after = s.command("after", "SNAPSHOT")
        assert before["identity"] == applied["identity"] == after["identity"]
        rows = official(s.session / "out" / "after" / "ara-notes.tsv")
        assert [r[0] for r in rows] == [67,72] and all(abs(x[1]-t)<1e-5 for x,t in zip(rows,[6.96,7.752]))
        assert official(s.session / "current-notes.tsv") == rows
        assert values(s.session / "out" / "after" / "document.ara") == result
        results.update(before=before, applied=applied, after=after, pitch=result, notes=rows)
        stale = s.command("stale", "APPLY\nbefore", edit, expect=False)
        assert "stale" in stale["error"].lower()
        # Change one element in our own duplicate matrix. This request must
        # be rejected before its candidate can reach Prism.
        current = (s.session / "out" / "after" / "document.ara").read_bytes()
        mutated = bytearray(current)
        d = read_archive(s.session / "out" / "after" / "document.ara")["modifications"][0]["regions"][0]["matrices"]["note"]
        mutated[d["offset"]] ^= 1
        bad = s.command("unrelated", "APPLY\nafter", mutated, expect=False)
        clean = s.command("after-rejections", "SNAPSHOT")
        assert clean["archive_sha256"] == after["archive_sha256"]
        results.update(stale=stale, unrelated=bad)
    finally:
        s.close()
    old = s.session / "checkpoint.ara"
    r = Session(args.worker.resolve(), args.wav.resolve(), work / "reopen", old)
    try:
        restored = r.command("resumed", "SNAPSHOT")
        assert r.ready["resume_status"] == "verified" and restored["identity"]["process_id"] != before["identity"]["process_id"]
        assert official(r.session / "current-notes.tsv") == rows
        assert values(r.session / "out" / "resumed" / "document.ara") == result
        results["reopened"] = r.ready
    finally:
        r.close()
    (work / "verified.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(work / "verified.json")


if __name__ == "__main__":
    main()
