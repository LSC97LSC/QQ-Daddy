"""File-only Prism v4 archive API. The independent archive format needs no plug-in runtime."""
import hashlib
import math
import os
from pathlib import Path
import struct
import sys
import tempfile

from convert_project import VERSION


def publish_copy(destination, data):
    if destination.suffix.lower() != ".ara" or destination.exists():
        raise ValueError("Choose a new .ara destination")
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        if hashlib.sha256(temporary.read_bytes()).digest() != hashlib.sha256(data).digest():
            raise OSError("Archive readback mismatch")
        if os.name == "nt":
            os.rename(temporary, destination)
        else:
            os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer between {low} and {high}")
    return value


def execute(request):
    from archive.prism_archive import _Reader
    from edit.archive_notes import edit_archive_bytes, inspect_archive_bytes
    from prism_read import FIRST_KEY, KEY_COUNT, groups, profile_for, select_region

    op = request["op"]
    path = Path(request["source"])
    if path.suffix.lower() != ".ara":
        raise ValueError("Expected a saved Prism .ara archive")
    data = path.read_bytes()
    doc = _Reader(data).document()
    digest = hashlib.sha256(data).hexdigest()
    reply = {"version": VERSION, "source_sha256": digest}
    if op in ("prism.summary", "prism.notes"):
        info = inspect_archive_bytes(data)
        if op == "prism.summary":
            reply["regions"] = [{**{k:v for k,v in r.items() if k != "current_notes"},
                                "current_note_count":len(r["current_notes"])} for r in info["regions"]]
            return reply
        index = integer(request.get("region",0),0,len(info["regions"])-1,"region")
        if len(info["regions"]) > 1 and "region" not in request:
            raise ValueError("Choose a region from prism.summary")
        notes = info["regions"][index]["current_notes"]
        offset = integer(request.get("offset",0),0,len(notes),"offset")
        limit = integer(request.get("limit",32),1,256,"limit")
        return {**reply, "items": notes[offset:offset+limit], "total":len(notes),
                "next_offset":offset+limit if offset+limit < len(notes) else None}

    if op == "prism.edit_notes":
        changed, receipt = edit_archive_bytes(data, expected_sha256=request["source_sha256"],
                                              target=request["target"], operations=request["operations"])
        destination = Path(request["destination"]).absolute()
        publish_copy(destination, changed)
        return {**reply, "destination":str(destination), "result":receipt}

    if op not in ("prism.pitch", "prism.edit_pitch"):
        raise ValueError("Unknown Prism operation")
    region_id = request.get("region")
    if region_id is not None:
        integer(region_id,0,sys.maxsize,"region")
    identity, region = select_region(doc, region_id)
    matrix = region["matrices"].get("note")
    if not matrix or matrix["dtype"] != "<f4" or matrix["rows"] != KEY_COUNT or profile_for(region,groups(doc)) != "general":
        raise ValueError("Pitch coordinates require a saved 88-key general matrix")
    def position(cell):
        key = integer(cell["key"],FIRST_KEY,FIRST_KEY+KEY_COUNT-1,"key")
        frame = integer(cell["frame"],0,matrix["cols"]-1,"frame")
        return matrix["offset"]+4*((key-FIRST_KEY)*matrix["cols"]+frame)

    if op == "prism.pitch":
        start = position(request)
        count = integer(request.get("count",1),1,min(1024,matrix["cols"]-request["frame"]),"count")
        return {**reply, "target":identity, "key":request["key"], "frame":request["frame"],
                "frame_interval_seconds":0.024, "values":struct.unpack_from(f"<{count}f",data,start)}
    if request["source_sha256"] != digest:
        raise ValueError("Source fingerprint changed")
    edits = request["changes"]
    if not isinstance(edits,list) or not 1 <= len(edits) <= 4096:
        raise ValueError("Supply 1 to 4096 pitch cell changes")
    changed = bytearray(data)
    receipt = []
    seen = set()
    for cell in edits:
        pos = position(cell)
        before, = struct.unpack_from("<f",data,pos)
        value = cell["value"]
        if pos in seen or before != cell["expect"]:
            raise ValueError("Repeated cell or original pitch cell differs")
        if type(value) not in (int,float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Activation must be a finite number between 0 and 1")
        struct.pack_into("<f", changed,pos,value)
        after, = struct.unpack_from("<f",changed,pos)
        receipt.append({"key":cell["key"],"frame":cell["frame"],"before":before,"after":after})
        seen.add(pos)
    dest = Path(request["destination"]).absolute()
    checked = _Reader(changed).document()
    _, after_region = select_region(checked,region_id)
    if after_region["note_lists"] != region["note_lists"] or after_region["matrices"] != region["matrices"]:
        raise ValueError("Pitch edit failed archive validation")
    publish_copy(dest, changed)
    return {**reply,"destination":str(dest),"target":identity,"changes":receipt,
            "output_sha256":hashlib.sha256(changed).hexdigest()}
