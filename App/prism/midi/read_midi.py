"""Read notes and timing from a caller-supplied metrical Standard MIDI File (type 0/1)."""

import argparse
from bisect import bisect_right
from collections import defaultdict, deque
from hashlib import sha256
from itertools import groupby
import json
from math import isfinite
from pathlib import Path
import struct
import sys


DEFAULT_TEMPO = 500000  # microseconds per quarter note


class Cursor:
    def __init__(self, data):
        self.data = memoryview(data)
        self.pos = 0

    def take(self, size):
        end = self.pos + size
        if end > len(self.data):
            raise ValueError("Truncated SMF chunk or event.")
        block = self.data[self.pos:end]
        self.pos = end
        return block

    def vlq(self):
        value = 0
        for _ in range(4):
            byte = self.take(1)[0]
            value = (value << 7) | (byte & 0x7F)
            if byte < 0x80:
                return value
        raise ValueError("Invalid SMF variable-length quantity.")

    def chunk(self):
        kind, size = struct.unpack(">4sI", self.take(8))
        return kind, self.take(size)

    def at_end(self):
        return self.pos == len(self.data)


def track_events(data):
    cursor = Cursor(data)
    tick = 0
    running_status = None
    while not cursor.at_end():
        tick += cursor.vlq()
        if cursor.at_end():
            raise ValueError("Missing status after delta time.")
        status = cursor.data[cursor.pos]
        if status >= 0x80:
            cursor.take(1)
        elif running_status is not None:
            status = running_status
        else:
            raise ValueError("Data byte with no active running status.")

        if status < 0xF0:
            running_status = status
            size = 1 if status >> 4 in (0xC, 0xD) else 2
            fields = cursor.take(size)
            if any(byte >= 0x80 for byte in fields):
                raise ValueError("Status byte inside a channel event.")
            yield tick, status, None, fields
            continue

        running_status = None
        if status in (0xF0, 0xF7):
            cursor.take(cursor.vlq())
        elif status == 0xFF:
            meta_type = cursor.take(1)[0]
            fields = cursor.take(cursor.vlq())
            if meta_type == 0x2F:
                if len(fields) or not cursor.at_end():
                    raise ValueError("Malformed end-of-track event.")
                return
            yield tick, status, meta_type, fields
        else:
            raise ValueError(f"Unsupported status 0x{status:02x} in SMF track.")
    raise ValueError("Missing end-of-track event.")


def read_track(data, track, notes, tempos, meters, issues):
    pending = defaultdict(deque)
    port = None
    for tick, status, meta, fields in track_events(data):
        if meta is not None:
            if meta == 0x51:
                tempo = int.from_bytes(fields, "big") if len(fields) == 3 else 0
                if tempo == 0:
                    raise ValueError("Invalid Set Tempo event.")
                tempos.append({"tick": tick, "track_index": track, "us_per_quarter": tempo})
            elif meta == 0x58:
                if len(fields) != 4 or fields[0] == 0:
                    raise ValueError("Invalid Time Signature event.")
                num, power, clocks, units = fields
                meters.append({
                    "tick": tick, "track_index": track, "numerator": num,
                    "denominator": 1 << power, "clocks_per_click": clocks,
                    "notated_32nds_per_midi_quarter": units,
                })
            elif meta == 0x21:
                if len(fields) != 1:
                    raise ValueError("Invalid MIDI Port event.")
                port = fields[0]
            continue

        event_type = status >> 4
        if event_type not in (0x8, 0x9):
            continue
        channel = (status & 0x0F) + 1
        key, velocity = fields
        queue = pending[(port, channel, key)]
        if event_type == 0x9 and velocity:
            if queue:
                issues["overlapping_same_key_starts"] += 1
            note = {
                "track_index": track, "port": port, "channel": channel, "key": key,
                "on_velocity": velocity, "off_velocity": None, "off_encoding": None,
                "start_tick": tick, "end_tick": None,
            }
            queue.append(note)
            notes.append(note)
        elif queue:
            note = queue.popleft()
            note["end_tick"] = tick
            note["off_encoding"] = "note_off" if event_type == 0x8 else "note_on_zero"
            if event_type == 0x8:
                note["off_velocity"] = velocity
        else:
            issues["unpaired_note_offs"] += 1
    issues["unclosed_note_ons"] += sum(len(queue) for queue in pending.values())


class TempoMap:
    def __init__(self, ppq, events):
        self.ppq = ppq
        self.ticks = [0]
        self.elapsed = [0]  # accumulated tick * microseconds-per-quarter
        self.tempos = [DEFAULT_TEMPO]
        for tick, simultaneous in groupby(events, key=lambda item: item["tick"]):
            last_by_track = {e["track_index"]: e["us_per_quarter"] for e in simultaneous}
            if len(set(last_by_track.values())) != 1:
                raise ValueError(f"Conflicting tempo events on different tracks at tick {tick}.")
            tempo = next(iter(last_by_track.values()))
            if tick == 0:
                self.tempos[0] = tempo
            else:
                self.elapsed.append(self.elapsed[-1] + (tick - self.ticks[-1]) * self.tempos[-1])
                self.ticks.append(tick)
                self.tempos.append(tempo)

    def seconds(self, tick):
        segment = bisect_right(self.ticks, tick) - 1
        elapsed = self.elapsed[segment] + (tick - self.ticks[segment]) * self.tempos[segment]
        return elapsed / (self.ppq * 1000000)


def read_midi(path, project_at_file_zero=None, clip_start_project=None):
    """Use an optional explicit seconds offset between file zero and project playback time."""
    if clip_start_project is not None and project_at_file_zero is None:
        raise ValueError("Clip alignment needs a project time for file tick zero.")
    if any(not isfinite(x) for x in (project_at_file_zero, clip_start_project) if x is not None):
        raise ValueError("Time anchors must be finite seconds.")
    path = Path(path)
    raw = path.read_bytes()
    cursor = Cursor(raw)
    kind, header = cursor.chunk()
    if kind != b"MThd" or len(header) < 6:
        raise ValueError("Missing SMF header.")
    fmt, track_count, ppq = struct.unpack_from(">HHH", header)
    if fmt not in (0, 1) or not track_count or (fmt == 0 and track_count != 1):
        raise ValueError("Expected type 0 (one track) or type 1 (synchronous tracks).")
    if not ppq or ppq & 0x8000:
        raise ValueError("Only PPQ division is supported. SMPTE division has a different time base.")

    notes, tempos, meters = [], [], []
    issues = {"overlapping_same_key_starts": 0, "unpaired_note_offs": 0, "unclosed_note_ons": 0}
    index = 0
    while not cursor.at_end():
        kind, chunk = cursor.chunk()
        if kind == b"MTrk":
            read_track(chunk, index, notes, tempos, meters, issues)
            index += 1
    if index != track_count:
        raise ValueError(f"Header declares {track_count} tracks but file has {index}.")

    tempos.sort(key=lambda event: event["tick"])
    meters.sort(key=lambda event: event["tick"])
    clock = TempoMap(ppq, tempos)
    for event in tempos + meters:
        event["file_sec"] = clock.seconds(event["tick"])
    notes.sort(key=lambda note: (note["start_tick"], note["track_index"]))
    for note in notes:
        for edge in ("start", "end"):
            tick = note[edge + "_tick"]
            sec = clock.seconds(tick) if tick is not None else None
            note[edge + "_file_sec"] = sec
            if project_at_file_zero is not None:
                project = sec + project_at_file_zero if sec is not None else None
                note[edge + "_project_sec"] = project
                if clip_start_project is not None:
                    note[edge + "_clip_sec"] = project - clip_start_project if project is not None else None

    return {
        "schema": "smf.notes.v1", "source_kind": "standard_midi_file", "producer_verified": False,
        "source_file": str(path.resolve()), "sha256": sha256(raw).hexdigest(),
        "format": fmt, "track_count": track_count, "ppq": ppq,
        "default_us_per_quarter": DEFAULT_TEMPO, "tempo_events": tempos, "meter_events": meters,
        "project_sec_at_file_zero": project_at_file_zero, "clip_start_project_sec": clip_start_project,
        "note_pairing": "fifo_within_track_port_channel_key", "pairing_counts": issues, "notes": notes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--project-at-file-zero", type=float,
                        help="Known project playback time (seconds) corresponding to MIDI tick 0.")
    parser.add_argument("--clip-start-project", type=float,
                        help="Known clip start in project seconds, to also report clip-relative times.")
    args = parser.parse_args()
    try:
        result = read_midi(args.file, args.project_at_file_zero, args.clip_start_project)
    except (ValueError, OSError) as exc:
        print(f"Cannot read MIDI: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
