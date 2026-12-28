"""Read the raw Windows Prism 1.0.1 ARA v4 document stream.

Only bytes written by Prism are decoded. Matrix descriptors point at row-major
little-endian float32 data in the input file. A Cubase project, audio file,
component state or ARA host envelope is a different input format.
"""

from __future__ import annotations

import io
import mmap
import os
import struct
from pathlib import Path


class ArchiveError(ValueError):
    """The input cannot be decoded as a complete supported Prism document."""


_I32 = struct.Struct("<i")
_I64 = struct.Struct("<q")
_EVENT = struct.Struct("<ffBff")
_FIELDS = struct.Struct("<f4dfii")
_MAX_TEXT = 1024 * 1024
_MAX_METADATA = 64 * 1024 * 1024
_MAX_OBJECTS = 100_000
_MAX_EVENTS = 500_000


class _Reader:
    def __init__(self, data: mmap.mmap):
        self.data = data
        self.pos = 0
        self.metadata_left = _MAX_METADATA
        self.objects_left = _MAX_OBJECTS
        self.events_left = _MAX_EVENTS

    def need(self, size: int):
        if size < 0 or size > len(self.data) - self.pos:
            raise ArchiveError(f"archive truncated at offset {self.pos}, expected {size} bytes")

    def values(self, fmt: struct.Struct):
        self.need(fmt.size)
        result = fmt.unpack_from(self.data, self.pos)
        self.pos += fmt.size
        return result

    def text(self, *, xml=False):
        limit = min(self.metadata_left, 16 * _MAX_TEXT if xml else _MAX_TEXT)
        end = self.data.find(b"\0", self.pos, min(len(self.data), self.pos + limit + 1))
        if end < 0:
            raise ArchiveError(f"unterminated or oversized UTF-8 string at offset {self.pos}")
        try:
            value = self.data[self.pos:end].decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise ArchiveError(f"invalid UTF-8 at offset {self.pos + exc.start}") from exc
        self.metadata_left -= end - self.pos
        self.pos = end + 1
        return value

    def object_count(self, fmt):
        count, = self.values(fmt)
        if count < 0 or count > self.objects_left:
            raise ArchiveError(f"invalid or oversized object count {count} at {self.pos - fmt.size}")
        self.objects_left -= count
        return count

    def events(self):
        count, = self.values(_I64)
        if count < 0 or count > self.events_left:
            raise ArchiveError(f"invalid or oversized event count {count} at {self.pos - 8}")
        self.events_left -= count
        self.need(count * _EVENT.size)
        events = []
        for _ in range(count):
            start, end, pitch, volume, score = self.values(_EVENT)
            events.append(dict(start_s=start, end_s=end, pitch_midi=pitch,
                               volume=volume, sensitivity_score=score))
        return events

    def region(self, *, is_last):
        region = dict(name=self.text(), region_key=self.text(), sequence_name=self.text(),
                      model_present=False, matrices={}, note_lists=[[], []], analysis_fields=None)

        # The 1.0.1 writer emits no marker or payload when its model is absent.
        # At EOF this is indistinguishable from truncation at this exact boundary.
        if self.pos == len(self.data) and is_last:
            return region
        self.need(4)
        count, = _I32.unpack_from(self.data, self.pos)
        if count not in (0, 1):
            if is_last:
                raise ArchiveError(f"unsupported matrix count {count} at offset {self.pos}")
            # A following non-empty name/ID can immediately follow a missing
            # payload. All subsequent records and EOF are still checked.
            return region
        self.pos += _I32.size
        region["model_present"] = True
        if count:
            key = self.text()
            if key != "note":
                raise ArchiveError(f"unexpected Prism v4 matrix key {key!r}")
            rows, = self.values(_I32)
            cols, = self.values(_I32)
            if rows < 0 or cols < 0:
                raise ArchiveError(f"negative matrix dimensions {rows} x {cols}")
            size = rows * cols * 4
            self.need(size)
            region["matrices"][key] = dict(rows=rows, cols=cols, offset=self.pos, dtype="<f4")
            self.pos += size
        region["note_lists"] = [self.events(), self.events()]
        threshold, play_start, play_end, mod_start, mod_end, f58, i5c, colour = self.values(_FIELDS)
        region["analysis_fields"] = dict(
            note_start=threshold, playback_start_s=play_start, playback_end_s=play_end,
            modification_start_s=mod_start, modification_end_s=mod_end,
            model_58_f32=f58, model_5c_i32=i5c,
            colour_argb=f"0x{colour & 0xffffffff:08x}")
        return region

    def document(self):
        version, = self.values(_I32)
        if version != 4:
            raise ArchiveError(f"expected Prism ARA document version 4, found {version}")
        # The writer emits the XML string only when its settings tree exists.
        # The regular v4 stream starts with the JUCE XML prolog or root tag.
        xml = None
        if self.data[self.pos:self.pos+5] == b"<?xml" or self.data[self.pos:self.pos+12] == b"<PitchViewer":
            xml = self.text(xml=True)
        count = self.object_count(_I64)
        modifications = []
        for i in range(count):
            mod = dict(modification_id=self.text(), source_id=self.text(), regions=[])
            n_regions = self.object_count(_I32)
            for j in range(n_regions):
                mod["regions"].append(self.region(is_last=i == count - 1 and j == n_regions - 1))
            modifications.append(mod)
        if self.pos != len(self.data):
            raise ArchiveError(f"{len(self.data) - self.pos} unexpected bytes after offset {self.pos}")
        return dict(version=version, document_xml=xml, modifications=modifications)


def read_archive(path: str | os.PathLike) -> dict:
    """Validate one raw v4 document and return metadata, events and matrix offsets."""
    with Path(path).open("rb") as stream:
        if os.fstat(stream.fileno()).st_size < 4:
            raise ArchiveError("archive is too short for a version word")
        with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return _Reader(data).document()


def read_matrix_row(path: str | os.PathLike, matrix: dict, row: int,
                    first_col: int = 0, stop_col: int | None = None) -> tuple[float, ...]:
    """Return [first_col, stop_col) of a single row from a read_archive descriptor."""
    rows, cols, offset = matrix["rows"], matrix["cols"], matrix["offset"]
    if stop_col is None:
        stop_col = cols
    if matrix["dtype"] != "<f4" or offset < 0 or not 0 <= row < rows:
        raise ArchiveError("invalid matrix descriptor or row")
    if not (0 <= first_col <= stop_col <= cols):
        raise ArchiveError("matrix column range is out of bounds")
    length = (stop_col - first_col) * 4
    if length > _MAX_METADATA:
        raise ArchiveError("requested row window exceeds 64 MiB; select a smaller column range")
    with Path(path).open("rb") as stream:
        if offset + rows * cols * 4 > os.fstat(stream.fileno()).st_size:
            raise ArchiveError("matrix end exceeds archive size")
        stream.seek(offset + (row * cols + first_col) * 4, io.SEEK_SET)
        raw = stream.read(length)
        if len(raw) != length:
            raise ArchiveError("matrix row was truncated")
    return struct.unpack(f"<{stop_col - first_col}f", raw)
