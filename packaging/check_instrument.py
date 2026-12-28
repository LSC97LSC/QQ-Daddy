"""Read saved instruments. Only an explicit --pitch or --parameters loads a local plug-in."""
import argparse
import json
import os
from pathlib import Path
import sys
from create_and_verify import INDEX, backend, call, require


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--cli")
    p.add_argument("--track-id", help="Use instrument.list's track_id, e.g. track-2")
    p.add_argument("--parameters", action="store_true", help="Read first 10 parameter rows")
    p.add_argument("--pitch", type=int, choices=range(128), metavar="0..127")
    p.add_argument("--channel", type=int, choices=range(1, 17), default=1)
    p.add_argument("--wav", type=Path, help="Optional NEW file, requires --pitch")
    args = p.parse_args()
    report = dict(product=INDEX["product"], version=INDEX["version"], live_host=False,
                  host_open_tested=False, stage="source", ok=False)
    try:
        path = args.source.expanduser().resolve(strict=True)
        require(path.suffix.lower() in (".cpr", ".npr", ".vstpreset"), "Expected CPR, NPR or vstpreset")
        require(args.pitch is not None or args.wav is None, "--wav requires --pitch")
        if args.wav:
            require(not args.wav.is_symlink() and not args.wav.exists() and args.wav.parent.is_dir()
                    and args.wav.suffix.lower() == ".wav", "Choose a new WAV in an existing folder")
        command = backend(args.cli, False)
        report["stage"] = "instrument.list"
        listing = call(command, op="instrument.list", source=str(path))
        sha = listing["source_sha256"]
        rows = listing["instances"]
        report.update(source_sha256=sha, instances=rows)
        if args.track_id or args.parameters or args.pitch is not None:
            report["stage"] = "select"
            matched = [row for row in rows if row["track_id"] == args.track_id]
            require(len(matched) == 1, "Copy one --track-id from instances. No automatic substitution.")
            row = matched[0]
            require(row.get("cid"), row.get("unavailable", "Missing instrument CID"))
            key = dict(source=str(path), track_id=row["track_id"])
            report.update(selected=row)
            if args.parameters:
                report["stage"] = "instrument.parameters"
                r = call(command, op=report["stage"], **key, all=True, limit=10)
                require(r["source_sha256"] == sha and r["instance"]["cid"] == row["cid"], "Source changed")
                report.update(parameter_count=r["total"], parameters=r["parameters"], next_offset=r["next_offset"])
            if args.pitch is not None:
                report["stage"] = "instrument.audition"
                note = dict(pitch=args.pitch, velocity=82, start=0.1, duration=1.8, channel=args.channel)
                report.update(note=note)
                os.environ["QQ_DADDY_RENDER_TRACE"] = "1"
                r = call(command, op=report["stage"], **key, source_sha256=sha, cid=row["cid"],
                         notes=[note], seconds=3, preroll=3, bpm=90,
                         **(dict(destination=str(args.wav.resolve())) if args.wav else {}))
                require(r["source_sha256"] == sha and r["cid"] == row["cid"] and
                        not r["live_host"] and r["frames"] == r["rate"] * 3, "Preview identity or length mismatch")
                report.update(metrics=r["metrics"], warnings=r["warnings"], wav=r.get("wav"))
                require(not r["metrics"]["silent"], "No signal. Check range, channel, library and preroll.")
        report.update(ok=True)
    except Exception as exc:
        report.update(error=str(exc)[:1200], see="03-Cubase 离线音源与效果器.md")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
