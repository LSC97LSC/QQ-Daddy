"""Run QQ Daddy cold ARA store/restore tests in separate host processes."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import wave
import zlib


def write_bytes(path, data):
    with path.open("xb") as f:
        f.write(data)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_stereo(path):
    # Two nonzero, independent channel patterns continue outside the cropped region.
    rate = 32000
    with wave.open(str(path), "wb") as w:
        w.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        block = bytearray()
        for i in range(9 * rate):
            left = round(15000 * math.sin(2 * math.pi * 185 * i / rate + 0.37))
            right = round(9000 * math.sin(2 * math.pi * 331 * i / rate + 0.91))
            block.extend(struct.pack("<hh", left, right))
            if len(block) == 65536:
                w.writeframesraw(block)
                block.clear()
        w.writeframes(block)


def test(args):
    root = args.output.resolve()
    root.mkdir()
    inputs = root / "archives"
    inputs.mkdir()
    stereo = root / "known-stereo.wav"
    make_stereo(stereo)
    results = {}
    failures = []

    def run(kind, source=args.wav, restore=None, bundle=args.bundle, mode="offline", expected_id=None, new_id=False):
        out = root / kind
        cmd = [args.host, bundle, source, out, "--mode", mode]
        if restore:
            cmd.extend(["--restore", restore])
        with (root / (kind + ".log")).open("xb") as log:
            proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=30, check=False)
        if proc.returncode != 0:
            failures.append(f"{kind}: host exit {proc.returncode}")
            results[kind] = {"status": "failed", "exit_code": proc.returncode}
            return None
        data = json.loads((out / "result.json").read_text(encoding="utf-8"))
        teardown = json.loads((out / "teardown.json").read_text(encoding="utf-8"))
        panels = list((Path(data["temp_root"]) / "panels").glob("*/panel.json"))
        panel_region = None
        if len(panels) == 1:
            panel = json.loads(panels[0].read_text(encoding="utf-8-sig"))
            entries = panel["regions"]
            if len(entries) == 1 and panel["selected_index"] == 0:
                panel_region = entries[0]
        checks = {
            "archive_id": data["archive_id"] == "com.qingaudio.qqaidaddy.ara.document.1",
            "state_size": data["state_bytes"] == 32,
            "no_original_in_host": not data["original_prism_loaded_in_host"],
            "audio_exact": data["mismatched_channel_samples"] == 0 and data["expected_nonzero_channel_samples"] > 0,
            "full_clip_and_margins": data["checked_frames"] == 2 * data["sample_rate"] + 430,
            "no_automatic_children": not data["child_processes_seen"] and not teardown["child_processes_seen"],
            "no_remote_worker_state": not Path(data["data_root"]).exists(),
            "editor_registered": panel_region is not None and (panels[0].parent / "closed.json").is_file(),
            "editor_ara_binding": panel_region is not None and panel_region["document_id"] == data["document_uuid"]
                and panel_region["source_id"] == "bridge.fixture.source.1"
                and panel_region["modification_id"] == "bridge.fixture.modification.1"
                and panel_region["source_start_s"] == 6.5 and panel_region["playback_start_s"] == 12.0
                and panel_region["duration_s"] == 2.0,
            "public_restore_returned": data["restored"] == (restore is not None),
            "process_shutdown": teardown["completed"],
        }
        if expected_id:
            checks["document_identity"] = (data["document_uuid"] != expected_id) if new_id else (data["document_uuid"] == expected_id)
        for name, ok in checks.items():
            if not ok:
                failures.append(f"{kind}: {name}")
        results[kind] = {"pid": data["pid"], "state_sha256": sha(out / "document.ara"), "state_uuid": data["document_uuid"],
                         "mode": mode, "channels": data["source_channels"], "checked_frames": data["checked_frames"],
                         "mismatches": data["mismatched_channel_samples"], "maximum_error": data["max_absolute_error"],
                         "read_calls": data["sample_reads"], "worker_bundled": data["worker_bundled"], "checks": checks}
        return data

    first = run("new")
    if first is None:
        raise RuntimeError(f"Initial host failed. See {root / 'new.log'}")
    golden = root / "new" / "document.ara"
    ref = golden.read_bytes()
    ref_id = first["document_uuid"]
    run("restore-no-sidecar", restore=golden, expected_id=ref_id)
    future = bytearray(ref)
    future[8:10] = (2).to_bytes(2, "little")
    future[-4:] = (zlib.crc32(future[:-4]) & 0xffffffff).to_bytes(4, "little")
    flipped = bytearray(ref)
    flipped[18] ^= 0x01
    variations = {"empty": b"", "truncated": ref[:17], "corrupt": flipped,
                  "unknown-version": future, "trailing-bytes": ref + b"\x00"}
    for name, payload in variations.items():
        candidate = inputs / (name + ".ara")
        write_bytes(candidate, payload)
        run("restore-" + name, restore=candidate, expected_id=ref_id, new_id=True)
    # No changes to the built bundle. The separate fixture copy omits the optional external worker.
    bare = root / "without-worker" / args.bundle.name
    shutil.copytree(args.bundle, bare, ignore=shutil.ignore_patterns("PrismBridgeWorker.exe"))
    assert not (bare / "Contents/Resources/PrismBridgeWorker.exe").exists()
    binary = Path("Contents/x86_64-win/QQ Daddy.vst3")
    assert sha(bare / binary) == sha(args.bundle / binary)
    run("restore-no-worker-no-sidecar", restore=golden, bundle=bare, expected_id=ref_id)
    run("stereo-offline", source=stereo)
    run("mono-realtime", mode="realtime")
    run("stereo-realtime", source=stereo, mode="realtime")
    report = {"binary_sha256": sha(args.bundle / binary), "golden_archive_sha256": sha(golden),
              "test_host_sha256": sha(args.host), "source_sha256": sha(args.wav), "stereo_source_sha256": sha(stereo),
              "results": results, "failures": failures}
    write_bytes(root / "suite.json", (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(json.dumps({"suite": str(root / "suite.json"), "tests": len(results), "failures": failures}))
    return int(bool(failures))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("host", "bundle", "wav", "output"):
        p.add_argument(name, type=Path)
    raise SystemExit(test(p.parse_args()))
