"""Read saved instruments. Only an explicit --pitch, --from-track or --parameters loads a local plug-in."""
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
    p.add_argument("--from-track", action="store_true", help="Play the saved CPR/NPR notes and MIDI CC in one pass")
    p.add_argument("--track-start", type=float, help="Start in project seconds, requires --from-track")
    p.add_argument("--seconds", type=float, help="Duration including the release tail. Choose it for the phrase.")
    p.add_argument("--duration", type=float, help="Held note length in seconds, requires --pitch")
    p.add_argument("--preroll", type=float, default=3, help="Seconds before the selection, 0..10")
    p.add_argument("--cc-json", type=Path, help="UTF-8 JSON array of time/controller/value points for --pitch")
    p.add_argument("--wav", type=Path, help="Optional NEW file, requires --pitch or --from-track")
    args = p.parse_args()
    report = dict(product=INDEX["product"], version=INDEX["version"], live_host=False,
                  host_open_tested=False, stage="source", ok=False)
    try:
        path = args.source.expanduser().resolve(strict=True)
        require(path.suffix.lower() in (".cpr", ".npr", ".vstpreset"), "Expected CPR, NPR or vstpreset")
        explicit = args.pitch is not None
        require(not (args.from_track and explicit), "Use --pitch or --from-track separately")
        require(not args.from_track or args.seconds is not None, "Choose --seconds for the full phrase")
        require(args.from_track or args.track_start is None, "--track-start requires --from-track")
        require(explicit or (args.duration is None and args.cc_json is None), "--duration and --cc-json require --pitch")
        require(explicit or args.from_track or (args.wav is None and args.seconds is None),
                "--wav and --seconds require --pitch or --from-track")
        if args.wav:
            require(not args.wav.is_symlink() and not args.wav.exists() and args.wav.parent.is_dir()
                    and args.wav.suffix.lower() == ".wav", "Choose a new WAV in an existing folder")
        command = backend(args.cli, False)
        report["stage"] = "instrument.list"
        listing = call(command, op="instrument.list", source=str(path))
        sha = listing["source_sha256"]
        rows = listing["instances"]
        report.update(source_sha256=sha, instances=rows)
        if args.track_id or args.parameters or explicit or args.from_track:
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
            if explicit or args.from_track:
                report["stage"] = "instrument.audition"
                if explicit:
                    held = args.duration if args.duration is not None else 1.8
                    note = dict(pitch=args.pitch, velocity=82, start=0.1, duration=held, channel=args.channel)
                    report.update(note=note)
                    midi = dict(notes=[note], bpm=90)
                    if args.cc_json:
                        midi["cc"] = json.loads(args.cc_json.read_text(encoding="utf-8-sig"))
                        require(isinstance(midi["cc"], list), "Provide a JSON array of CC points")
                        for pt in midi["cc"]:
                            require(isinstance(pt, dict), "Expected a CC point")
                            pt.setdefault("channel",args.channel)
                    seconds = args.seconds if args.seconds is not None else max(3.,held+1.2)
                else:
                    midi = dict(from_track=True, track_start=args.track_start or 0.)
                    seconds = args.seconds
                require(.05 <= seconds <= 22369 and 0 <= args.preroll <= 10, "Check --seconds and --preroll")
                os.environ["QQ_DADDY_RENDER_TRACE"] = "1"
                r = call(command, op=report["stage"], **key, source_sha256=sha, cid=row["cid"],
                         **midi, seconds=seconds, preroll=args.preroll,
                         **(dict(destination=str(args.wav.resolve())) if args.wav else {}))
                require(r["source_sha256"] == sha and r["cid"] == row["cid"] and
                        not r["live_host"] and r["frames"] == round(r["rate"] * seconds)
                        and r.get("continuous_instance"), "Preview identity, continuity or length mismatch")
                report.update(metrics=r["metrics"], warnings=r["warnings"], wav=r.get("wav"),
                              frames=r["frames"], seconds=r["seconds"], preroll=r["preroll"],
                              continuous_instance=True, cc_points=r["cc_points"], notes_sent=r["notes_sent"],
                              cc_by_controller=r["cc_by_controller"], midi_source=r["midi_source"])
                require(not r["metrics"]["silent"], "No signal. Check range, channel, library and preroll.")
        report.update(ok=True)
    except Exception as exc:
        report.update(error=str(exc)[:1200], see="03-Cubase 离线音源与效果器.md")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
