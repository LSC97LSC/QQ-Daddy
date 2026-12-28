"""Edit notes in one immutable Prism 1.0.1 ARA v4 stream in memory.

All times in operations are seconds on the source/modification timeline.
The input is a raw ARA document snapshot. This module does not discover a DAW
or write a project file. The caller owns the live document and its lifecycle.
"""

from __future__ import annotations

import hashlib
import math
import re
import struct
from xml.parsers import expat

from archive.prism_archive import ArchiveError, _Reader


class EditError(ValueError):
    """The snapshot, selected region or requested note change is unsuitable."""


_EVENT = struct.Struct("<ffBff")
_I64 = struct.Struct("<q")
_F32 = struct.Struct("<f")
_IDENTITY = ("modification_id", "source_id", "region_key")
_OPTIONAL_IDENTITY = ("sequence_name", "name")
_ATTR = re.compile(rb"""[ \t\r\n]+([^\s=/>"'<]+)\s*=\s*(["'])(.*?)\2""", re.DOTALL)
_XML_SPACE = b" \t\r\n"
_EDITABLE = {"start_s", "end_s", "pitch_midi", "volume"}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class _LocatedReader(_Reader):
    """Keep event spans while the existing parser validates the whole document."""

    def events(self):
        start = self.pos
        result = super().events()
        self._spans.append((start, self.pos))
        return result

    def region(self, *, is_last):
        self._spans = []
        region = super().region(is_last=is_last)
        if region["model_present"]:
            region["_current"], region["_other"] = self._spans
        return region


def _document(data):
    if not isinstance(data, bytes):
        raise EditError("expected an immutable bytes snapshot")
    try:
        return _LocatedReader(data).document()
    except (ArchiveError, struct.error) as exc:
        raise EditError(f"invalid raw Prism v4 archive: {exc}") from exc


def _regions(document):
    for mod in document["modifications"]:
        for region in mod["regions"]:
            identity = {"modification_id": mod["modification_id"], "source_id": mod["source_id"],
                        "region_key": region["region_key"], "sequence_name": region["sequence_name"],
                        "name": region["name"]}
            yield identity, region


def _records(data, region):
    start, end = region["_current"]
    return [data[pos:pos + _EVENT.size] for pos in range(start + _I64.size, end, _EVENT.size)]


def inspect_archive_bytes(data: bytes) -> dict:
    """Return exact region selectors and optimistic concurrency tokens for current notes."""
    doc = _document(data)
    result = []
    for identity, region in _regions(doc):
        events = []
        if region["model_present"]:
            for i, (note, raw) in enumerate(zip(region["note_lists"][0], _records(data, region))):
                events.append({"index": i, "sha256": _sha(raw), **note})
        result.append({"target": identity, "model_present": region["model_present"],
                       "analysis_fields": region["analysis_fields"], "current_notes": events,
                       "other_note_count": len(region["note_lists"][1])})
    return {"version": doc["version"], "sha256": _sha(data), "regions": result}


def _select(doc, target):
    if not isinstance(target, dict) or set(target) - set(_IDENTITY + _OPTIONAL_IDENTITY):
        raise EditError("unexpected region selector fields")
    if any(not isinstance(target.get(key), str) or not target[key] for key in _IDENTITY):
        raise EditError("region requires modification_id, source_id and region_key")
    rows = list(_regions(doc))
    matches = [(ident, r) for ident, r in rows if all(ident[k] == v for k, v in target.items())]
    if len(matches) != 1:
        raise EditError(f"region selector matched {len(matches)} records")
    identity, region = matches[0]
    group = identity["sequence_name"]
    if not group or not region["model_present"]:
        raise EditError("selected region has no named sequence or analyzable model")
    in_group = [r for ident, r in rows if ident["sequence_name"] == group]
    # Prism restores its model with the sequence name and region key. Two such
    # rows cannot be made independent by choosing a different archive ordinal.
    if sum(r["region_key"] == identity["region_key"] for r in in_group) != 1:
        raise EditError("duplicate Prism sequence/region key in this document")
    return identity, region, len(in_group)


def _edited_attribute(xml_text, group_name):
    if xml_text is None:
        raise EditError("the document has no PitchViewer settings tree")
    raw = xml_text.encode("utf-8")
    parser = expat.ParserCreate("utf-8")
    stack = []
    matches = []

    def start(name, attrs):
        if stack == ["PitchViewer"] and name == "PitchGroup" and attrs.get("GroupName") == group_name:
            matches.append((parser.CurrentByteIndex, attrs.get("NotesEdited")))
        stack.append(name)

    def reject_doctype(*_args):
        raise EditError("unsupported DOCTYPE in Prism settings")

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _name: stack.pop()
    parser.StartDoctypeDeclHandler = reject_doctype
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise EditError(f"invalid PitchViewer XML: {exc}") from exc
    if len(matches) != 1:
        raise EditError(f"expected one PitchGroup with GroupName {group_name!r}, found {len(matches)}")
    offset, old_value = matches[0]
    # Prism's fresh store and post-restore store use both integer and
    # decimal spellings. Preserve the spelling when marking the group.
    if old_value not in (None, "0", "1", "0.0", "1.0"):
        raise EditError(f"unrecognised NotesEdited value {old_value!r}")
    if old_value in ("1", "1.0"):
        return None, old_value
    # Expat identifies the exact element even for escaped/non-ASCII names.
    # Locate the lexical value without normalising other XML bytes.
    pos = offset + len(b"<PitchGroup")
    while (match := _ATTR.match(raw, pos)) is not None:
        if match[1] == b"NotesEdited":
            if match[3] in (b"0", b"0.0"):
                at = 4 + match.start(3)
                return (at, at + 1, b"1"), old_value
            marked = b"1.0" if old_value == "0.0" else b"1"
            return (4 + match.start(3), 4 + match.end(3), marked), old_value
        pos = match.end()
    close = pos
    while close < len(raw) and raw[close] in _XML_SPACE:
        close += 1
    if old_value is None and raw[close:close+1] in (b"/", b">"):
        return (4 + pos, 4 + pos, b' NotesEdited="1"'), old_value
    raise EditError("cannot locate NotesEdited attribute boundaries")


def _f32(value, label):
    if type(value) not in (int, float):
        raise EditError(f"{label} must be a finite number")
    try:
        result = _F32.unpack(_F32.pack(value))[0]
    except (OverflowError, struct.error) as exc:
        raise EditError(f"{label} cannot be represented as float32") from exc
    if not math.isfinite(result):
        raise EditError(f"{label} must be finite")
    return result


def _changed_record(original, op, fields):
    if original is None:
        if not {"start_s", "end_s", "pitch_midi"} <= op.keys():
            raise EditError("add requires start_s, end_s and pitch_midi")
        start = end = pitch = None
        volume, score = 0.75, 1.0
    else:
        start, end, pitch, volume, score = _EVENT.unpack(original)
    start = _f32(op.get("start_s", start), "start_s")
    end = _f32(op.get("end_s", end), "end_s")
    pitch = op.get("pitch_midi", pitch)
    volume = _f32(op.get("volume", volume), "volume")
    if type(pitch) is not int or not 0 <= pitch <= 127:
        raise EditError("pitch_midi must be an integer in 0..127")
    if start < 0 or end <= start or not 0 <= volume <= 1:
        raise EditError("a note needs 0 <= start < end and volume in [0, 1]")
    lo, hi = fields["modification_start_s"], fields["modification_end_s"]
    if not (math.isfinite(lo) and math.isfinite(hi) and hi > lo and end > lo and start < hi):
        raise EditError("identifiable note overlap with the selected modification interval is required")
    # During changes, copy the score bytes verbatim, including their bit pattern.
    result = _EVENT.pack(start, end, pitch, volume, score)
    return result if original is None else result[:-4] + original[-4:]


def _apply_operations(old, operations, fields):
    if not isinstance(operations, (list, tuple)) or not operations:
        raise EditError("a nonempty list of note operations is required")
    edits, insertions, log = {}, [], []
    for ordinal, op in enumerate(operations):
        if not isinstance(op, dict):
            raise EditError(f"operation {ordinal} must be an object")
        kind = op.get("op")
        allowed = {"op"} | (_EDITABLE if kind != "remove" else set())
        if kind in ("update", "remove"):
            allowed |= {"index", "expected_event_sha256"}
        if kind not in ("add", "update", "remove") or set(op) - allowed:
            raise EditError(f"invalid operation or fields at operation {ordinal}")
        if kind == "add":
            value = _changed_record(None, op, fields)
            insertions.append((ordinal, value))
            log.append({"op": kind, "new_event_sha256": _sha(value)})
            continue
        index = op.get("index")
        if type(index) is not int or not 0 <= index < len(old) or index in edits:
            raise EditError(f"invalid or reused original note index at operation {ordinal}")
        expected = op.get("expected_event_sha256")
        if not isinstance(expected, str) or expected.lower() != _sha(old[index]):
            raise EditError(f"current note hash mismatch at original index {index}")
        if kind == "remove":
            edits[index] = None
            log.append({"op": kind, "index": index, "old_event_sha256": _sha(old[index])})
            continue
        if not op.keys() & _EDITABLE:
            raise EditError("update requires at least one note field")
        value = _changed_record(old[index], op, fields)
        if old[index][:4] == value[:4]:
            edits[index] = value
        else:
            edits[index] = None
            insertions.append((ordinal, value))
        log.append({"op": kind, "index": index, "old_event_sha256": _sha(old[index]),
                    "new_event_sha256": _sha(value)})
    kept = [edits.get(i, note) for i, note in enumerate(old) if edits.get(i, note) is not None]
    insertions.sort(key=lambda item: (_F32.unpack_from(item[1])[0], item[0]))
    # Keep all existing records in their original order, including simultaneous
    # notes. Merge new positions stably into the observed chronological order.
    result = []
    j = 0
    for note in kept:
        start, = _F32.unpack_from(note)
        while j < len(insertions) and _F32.unpack_from(insertions[j][1])[0] < start:
            result.append(insertions[j][1])
            j += 1
        result.append(note)
    result.extend(note for _, note in insertions[j:])
    return result, log


def edit_archive_bytes(data: bytes, *, expected_sha256: str, target: dict,
                       operations: list[dict]) -> tuple[bytes, dict]:
    """Return a patched snapshot and a receipt. Never modifies the input bytes.

    The source hash and exact region identity are mandatory. Updates/removals
    also need the original index and 17-byte event hash from inspect_archive_bytes.
    New notes default to volume 0.75 and manual score 1.0. A changed score is
    never inferred from the PITCH matrix.
    """
    if not isinstance(data, bytes):
        raise EditError("expected an immutable bytes snapshot")
    before = _sha(data)
    if not isinstance(expected_sha256, str) or expected_sha256.lower() != before:
        raise EditError("input archive SHA-256 mismatch")
    doc = _document(data)
    identity, region, group_size = _select(doc, target)
    old = _records(data, region)
    changed, log = _apply_operations(old, operations, region["analysis_fields"])
    did_change = old != changed
    xml_patch, old_flag = _edited_attribute(doc["document_xml"], identity["sequence_name"])
    start, end = region["_current"]
    patches = []
    if did_change:
        if xml_patch is not None:
            patches.append(xml_patch)
        patches.append((start, end, _I64.pack(len(changed)) + b"".join(changed)))
    blocks = []
    pos = 0
    for left, right, value in patches:
        if not (pos <= left <= right <= len(data)):
            raise EditError("conflicting edit spans")
        blocks.extend((memoryview(data)[pos:left], value))
        pos = right
    new_data = b"".join([*blocks, memoryview(data)[pos:]]) if patches else data
    checked = _document(new_data)
    _, new_region, _ = _select(checked, identity)
    if _records(new_data, new_region) != changed:
        raise EditError("edited list failed byte-for-byte verification")
    old_other = region["_other"]
    new_other = new_region["_other"]
    if data[slice(*old_other)] != new_data[slice(*new_other)]:
        raise EditError("second note list changed")
    checked_flag = _edited_attribute(checked["document_xml"], identity["sequence_name"])[1]
    if did_change and checked_flag not in ("1", "1.0"):
        raise EditError("edited group flag failed verification")
    receipt = {"changed": did_change, "target": identity, "input_sha256": before,
               "output_sha256": _sha(new_data), "current_count_before": len(old),
               "current_count_after": len(changed), "other_count": len(region["note_lists"][1]),
               "notes_edited_before": old_flag, "notes_edited_after": checked_flag,
               "regions_sharing_group": group_size, "operations": log,
               "patches": [{"old_offset": l, "old_length": r-l, "new_length": len(v)}
                           for l, r, v in patches]}
    return new_data, receipt
