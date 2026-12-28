"""Read Prism 1.0.1 pitch activations and MIDI-layer notes from a saved ARA document."""

import argparse
import hashlib
import json
import math
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from archive.prism_archive import ArchiveError, read_archive, read_matrix_row


HOP_MS = 24
FIRST_KEY = 21
KEY_COUNT = 88
BLOCK = 2048


def grid_s(frame):
    return frame * HOP_MS / 1000


def first_frame(t):
    # Restore exact grid boundaries after ordinary binary64 timeline arithmetic.
    x = t * 1000 / HOP_MS
    nearest = round(x)
    return nearest if abs(x - nearest) < 1e-9 else math.ceil(x)


def regions(doc):
    for modification in doc["modifications"]:
        for region in modification["regions"]:
            yield modification, region


def groups(doc):
    if not doc["document_xml"]:
        return []
    root = ET.fromstring(doc["document_xml"])
    if root.tag != "PitchViewer":
        raise ArchiveError("Unsupported document settings root.")
    return [dict(node.attrib) for node in root.findall("PitchGroup")]


def profile_for(region, settings):
    names = {g.get("PitchAlgoName") for g in settings
             if g.get("GroupName") == region["sequence_name"]}
    return next(iter(names)) if len(names) == 1 else None


def identity(mod, region, index):
    return dict(index=index, source_id=mod["source_id"],
                modification_id=mod["modification_id"], region_key=region["region_key"],
                name=region["name"], sequence=region["sequence_name"])


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def describe(doc, path):
    settings = groups(doc)
    summary = []
    for i, (mod, region) in enumerate(regions(doc)):
        summary.append(dict(**identity(mod, region, i),
                            algorithm=profile_for(region, settings),
                            model_present=region["model_present"], matrices=region["matrices"],
                            current_note_count=len(region["note_lists"][0]),
                            other_saved_note_count=len(region["note_lists"][1]),
                            analysis_fields=region["analysis_fields"]))
    return dict(schema="prism.archive.v1", archive=str(path.resolve()), sha256=file_sha256(path),
                archive_version=doc["version"], pitch_groups=settings, regions=summary)


def select_region(doc, index):
    available = list(regions(doc))
    if index is None and len(available) != 1:
        raise ArchiveError(f"Archive has {len(available)} regions. Use inspect, then --region INDEX.")
    index = 0 if index is None else index
    if not 0 <= index < len(available):
        raise ArchiveError(f"Region index {index} is outside this archive.")
    mod, region = available[index]
    return identity(mod, region, index), region


class RegionQuery:
    def __init__(self, args, doc):
        self.identity, self.region = select_region(doc, args.region)
        self.path = args.archive
        self.algorithm = profile_for(self.region, groups(doc))
        fields = self.region["analysis_fields"]
        if fields is None:
            raise ArchiveError("Selected region has no saved analysis model.")
        self.start = fields["modification_start_s"]
        self.end = fields["modification_end_s"]
        self.play = fields["playback_start_s"]
        play_end = fields["playback_end_s"]
        if not all(map(math.isfinite, (self.start, self.end, self.play, play_end))):
            raise ArchiveError("Region contains a non-finite time.")
        if self.end < self.start or not math.isclose(
                self.end - self.start, play_end - self.play, rel_tol=0, abs_tol=1e-6):
            raise ArchiveError("Time mapping requires matching unwarped modification and playback durations.")
        # ARA modification seconds coincide with source seconds in the tested untransformed host.
        axis_offset = {"source": 0, "clip": -self.start, "project": self.play - self.start}[args.axis]
        left = self.start if args.start is None else args.start - axis_offset
        right = self.end if args.end is None else args.end - axis_offset
        if not math.isfinite(left) or not math.isfinite(right):
            raise ValueError("Time bounds must be finite.")
        if args.start is not None and args.end is not None and right <= left:
            raise ValueError("--end must exceed --start.")
        self.left = min(self.end, max(self.start, left))
        self.right = max(self.left, min(self.end, right))

    def times(self, source):
        clip = source - self.start
        return {"source_s": source, "clip_s": clip, "project_s": self.play + clip}

    def header(self, schema):
        return dict(schema=schema, record="header", archive=str(self.path.resolve()),
                    archive_version=4, region=self.identity, algorithm=self.algorithm,
                    source_window_s=[self.left, self.right],
                    clip_start_in_source_s=self.start, clip_start_in_project_s=self.play,
                    clip_duration_s=self.end - self.start)

    def pitch_matrix(self):
        matrix = self.region["matrices"].get("note")
        if matrix is None or matrix["cols"] == 0:
            raise ArchiveError("Selected region has no populated 'note' matrix.")
        if matrix["rows"] != KEY_COUNT or self.algorithm != "general":
            raise ArchiveError("These axes have been calibrated for the 88-row 'general' profile. "
                               "Use the raw command for stored indices.")
        return matrix

    def grid_bounds(self, start, end, count):
        return (min(count, max(0, first_frame(start))), min(count, max(0, first_frame(end))))

    def note_record(self, event, list_name):
        start, end = event["start_s"], event["end_s"]
        left, right = max(start, self.start), min(end, self.end)
        visible = dict(start=self.times(left), end=self.times(right)) if left < right else None
        return dict(record="note", list=list_name, midi_pitch=event["pitch_midi"],
                    start=self.times(start), end=self.times(end),
                    visible_in_clip=visible,
                    volume=event["volume"], sensitivity_score=event["sensitivity_score"])


def notes(query, args):
    yield dict(**query.header("prism.notes.v1"), note_list=args.list, all_saved=args.all_saved)
    for i, name in enumerate(("current", "other")):
        if args.list not in (name, "both"):
            continue
        for event in query.region["note_lists"][i]:
            if not args.low <= event["pitch_midi"] <= args.high:
                continue
            if args.all_saved or (query.left < query.right and event["start_s"] < query.right
                                  and query.left < event["end_s"]):
                yield query.note_record(event, name)


def pitch_header(query, matrix, schema):
    return dict(**query.header(schema), matrix_key="note", value_type="float32",
                matrix_shape=[matrix["rows"], matrix["cols"]], row_zero_midi=FIRST_KEY,
                hop_samples=384, analysis_sample_rate_hz=16000, frame_step_s=.024,
                frame_zero_source_s=0)


def pitch(query, args):
    matrix = query.pitch_matrix()
    first, stop = query.grid_bounds(query.left, query.right, matrix["cols"])
    yield pitch_header(query, matrix, "prism.pitch.v1")
    for key in range(max(FIRST_KEY, args.low), min(FIRST_KEY + KEY_COUNT - 1, args.high) + 1):
        for i in range(first, stop, BLOCK):
            values = read_matrix_row(query.path, matrix, key - FIRST_KEY, i, min(stop, i + BLOCK))
            yield dict(record="pitch_row", midi_pitch=key, first_frame=i,
                       first=query.times(grid_s(i)), values=values)


def raw_rows(doc, args):
    ident, region = select_region(doc, args.region)
    m = region["matrices"].get("note")
    if m is None:
        raise ArchiveError("Selected region has no saved 'note' matrix.")
    stop = m["cols"] if args.stop_col is None else args.stop_col
    if not 0 <= args.row < m["rows"] or not 0 <= args.first_col <= stop <= m["cols"]:
        raise ValueError("Row or column range outside the saved matrix.")
    yield dict(schema="prism.raw.v1", record="header", archive=str(args.archive.resolve()),
               archive_version=4, region=ident, matrix_key="note", dtype="<f4",
               matrix_shape=[m["rows"], m["cols"]], row=args.row)
    for i in range(args.first_col, stop, BLOCK):
        yield dict(record="raw_row", row=args.row, first_col=i, values=read_matrix_row(
            args.archive, m, args.row, i, min(stop, i + BLOCK)))


def above_threshold(query, matrix, key, first, stop, threshold):
    start = peak_frame = None
    peak = 0.0
    for offset in range(first, stop, BLOCK):
        values = read_matrix_row(query.path, matrix, key-FIRST_KEY, offset, min(stop, offset + BLOCK))
        for i, value in enumerate(values, offset):
            if not math.isfinite(value):
                raise ArchiveError("Non-finite activation in 'note' matrix.")
            if value >= threshold:
                if start is None:
                    start, peak_frame, peak = i, i, value
                elif value > peak:
                    peak_frame, peak = i, value
            elif start is not None:
                yield start, i, peak_frame, peak
                start = None
    if start is not None:
        yield start, stop, peak_frame, peak


def gaps(query, args):
    matrix = query.pitch_matrix()
    if not math.isfinite(args.min_activation) or not 0 < args.min_activation <= 1:
        raise ValueError("--min-activation must be in (0, 1].")
    yield dict(**pitch_header(query, matrix, "prism.gaps.v1"),
               min_activation=args.min_activation, compared_with="current_midi_layer")
    if query.left >= query.right:
        return
    current = defaultdict(list)
    for event in query.region["note_lists"][0]:
        current[event["pitch_midi"]].append((event["start_s"], event["end_s"]))
    # Use full visible runs so a window slicing the tail of a matching note does
    # not turn that tail into a supposed missing note.
    lo, hi = query.grid_bounds(query.start, query.end, matrix["cols"])
    for key in range(max(FIRST_KEY, args.low), min(FIRST_KEY + KEY_COUNT - 1, args.high) + 1):
        intervals = sorted(current[key])
        j = 0
        for first, stop, peak_frame, peak in above_threshold(
                query, matrix, key, lo, hi, args.min_activation):
            left, right = grid_s(first), min(grid_s(stop), query.end)
            while j < len(intervals) and intervals[j][1] <= left:
                j += 1
            if j < len(intervals) and intervals[j][0] < right:
                continue
            if left < query.right and query.left < right:
                yield dict(record="unmatched_pitch_run", midi_pitch=key,
                           first_frame=first, stop_frame_exclusive=stop,
                           start=query.times(left), end=query.times(right),
                           peak_frame=peak_frame, peak=query.times(grid_s(peak_frame)),
                           peak_activation=peak)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "pitch", "notes", "gaps", "raw"):
        sub = commands.add_parser(name)
        sub.add_argument("archive", type=Path)
        sub.add_argument("--out", type=Path, help="Create a new UTF-8 result file. Default: stdout.")
        if name == "inspect":
            continue
        sub.add_argument("--region", type=int, help="Zero-based region index from inspect.")
        if name == "raw":
            sub.add_argument("--row", type=int, required=True, help="Zero-based stored matrix row.")
            sub.add_argument("--first-col", type=int, default=0)
            sub.add_argument("--stop-col", type=int, help="Exclusive last column.")
            continue
        sub.add_argument("--axis", choices=("source", "clip", "project"), default="clip")
        sub.add_argument("--start", type=float, help="Inclusive time in seconds on --axis.")
        sub.add_argument("--end", type=float, help="Exclusive time in seconds on --axis.")
        sub.add_argument("--low", type=int, default=0, help="Inclusive lower MIDI pitch.")
        sub.add_argument("--high", type=int, default=127, help="Inclusive upper MIDI pitch.")
        if name == "notes":
            sub.add_argument("--list", choices=("current", "other", "both"), default="current")
            sub.add_argument("--all-saved", action="store_true",
                             help="Include archived notes outside the visible clip.")
        if name == "gaps":
            sub.add_argument("--min-activation", type=float, default=.25,
                             help="Raw activation threshold for suggesting unmatched runs (default 0.25).")
    args = parser.parse_args()
    stream = None
    try:
        doc = read_archive(args.archive)
        if args.command == "inspect":
            records = iter([describe(doc, args.archive)])
        elif args.command == "raw":
            records = raw_rows(doc, args)
        else:
            if not 0 <= args.low <= args.high <= 127:
                raise ValueError("Pitch range must satisfy 0 <= low <= high <= 127.")
            if getattr(args, "all_saved", False) and (args.start is not None or args.end is not None):
                raise ValueError("--all-saved and explicit time bounds are mutually exclusive.")
            query = RegionQuery(args, doc)
            records = {"pitch": pitch, "gaps": gaps, "notes": notes}[args.command](query, args)
        first = next(records)
        if args.out:
            stream = args.out.open("x", encoding="utf-8", newline="\n")
        dest = stream or sys.stdout
        def write(record):
            dest.write(json.dumps(record, ensure_ascii=False, allow_nan=False,
                                  separators=(",", ":")) + "\n")
        write(first)
        for record in records:
            write(record)
        dest.flush()
    except (OSError, ValueError, OverflowError, ET.ParseError) as exc:
        if stream:
            stream.close()
            args.out.unlink(missing_ok=True)
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if stream and not stream.closed:
            stream.close()
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
