"""Agent client for a live QQ Daddy event in Cubase or Nuendo (Windows)."""

import argparse
import ctypes
from ctypes import wintypes
import csv
import hashlib
import json
import math
import os
from pathlib import Path
from copy import deepcopy
import re
import sys
import time
import uuid

from archive.prism_archive import read_archive
from edit.archive_notes import edit_archive_bytes, inspect_archive_bytes
from prism_read import RegionQuery, gaps, pitch


DATA = Path(os.environ.get("PRISM_AGENT_BRIDGE_DATA_DIR", r"D:\Codex\PluginData\PrismAgentBridge" if os.name=="nt" else Path.home()/"Library/Application Support/QQ Daddy/Scores"))
TEMP = Path(os.environ.get("PRISM_AGENT_BRIDGE_TEMP_DIR", r"D:\Codex\Temp\PrismAgentBridge" if os.name=="nt" else Path.home()/"Library/Caches/QQDaddy/IPC"))
HEX = re.compile(r"[0-9a-f]{32}\Z")
REQUEST = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


class BridgeError(ValueError):
    pass


def json_file(path, *, limit=8*1024*1024):
    if path.stat().st_size > limit:
        raise BridgeError(f"Oversized metadata: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def maybe_json(path):
    try:
        value = json_file(path)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def token(value, pattern=HEX):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise BridgeError("Invalid session, panel or request identifier.")
    return value


def process_alive(pid, stamp):
    """Match the PID and creation time published by this bridge."""
    if os.name != "nt" or not isinstance(pid, int) or pid <= 0 or not stamp:
        return False
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    proc = k.OpenProcess(0x100000 | 0x1000, False, pid)
    if not proc:
        return False
    try:
        c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(proc, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
            return False
        ft = c.dwLowDateTime | (c.dwHighDateTime << 32)
        return format(ft, "x") == str(stamp).lower() and k.WaitForSingleObject(proc, 0) == 258
    finally:
        k.CloseHandle(proc)


def panels():
    result = []
    for p in (TEMP / "panels").glob("*/panel.json"):
        if not HEX.fullmatch(p.parent.name) or (p.parent / "closed.json").exists():
            continue
        d = maybe_json(p)
        if d.get("panel_id") != p.parent.name:
            continue
        if os.name == "nt":
            if process_alive(d.get("owner_pid"), d.get("owner_created")):
                result.append(d)
        else:
            import fcntl
            try:
                with (p.parent/"owner.lock").open("rb") as owner:
                    try:
                        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:
                        result.append(d)
            except OSError:
                pass
    return result


def session_details(directory):
    b = maybe_json(directory / "binding.json")
    if b.get("session_id") != directory.name:
        return {}
    launch = maybe_json(directory / "launch.json")
    ready = maybe_json(directory / "ready.json")
    alive = process_alive(launch.get("pid"), launch.get("created"))
    return {"session_id": directory.name, "binding": b, "alive": alive, "pid": launch.get("pid"),
            "status": ready.get("status", "starting") if alive else "closed", "ready": ready}


def live_record(panel, region):
    return {"schema": "qq-daddy.live-score.v1", "session_id": region["binding_key"][:32],
            "panel_id": panel["panel_id"], "alive": True, "status": region["analysis_state"],
            "revision": region.get("score_revision"), "score_file": region.get("score_file", ""),
            "grid_file": region.get("grid_file", ""), "binding": region}


def live_scores():
    records = {}
    for panel in panels():
        for row in panel.get("regions", []):
            if "analysis_state" in row and row.get("binding_key"):
                record = live_record(panel, row)
                if record["session_id"] not in records or record["grid_file"]:
                    records[record["session_id"]] = record
    return list(records.values())


def sessions(include_closed=False):
    all_sessions = live_scores()
    for p in (DATA / "documents").glob("*/*/*/binding.json"):
        if HEX.fullmatch(p.parent.name):
            record = session_details(p.parent)
            if record and (include_closed or record["alive"]):
                all_sessions.append(record)
    return all_sessions


def get_session(sid, require_active=True):
    token(sid)
    for record in live_scores():
        if record["session_id"] == sid:
            if require_active and record["status"] != "ready":
                raise BridgeError(record["binding"].get("analysis_error", "The score is not ready."))
            return Path(record["score_file"]).parent, record
    choices = list((DATA / "documents").glob(f"*/*/{sid}/binding.json"))
    if len(choices) != 1:
        raise BridgeError(f"Could not identify session {sid}.")
    folder = choices[0].parent
    detail = session_details(folder)
    if require_active and (not detail.get("alive") or detail.get("status") != "ready"):
        raise BridgeError(f"Session {sid} is not ready for live commands.")
    return folder, detail


def publish(path, data):
    # A request appears only after it is complete. Windows rename never replaces an existing request.
    temp = path.parent / (".publish-" + uuid.uuid4().hex)
    with temp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.rename(temp, path)


def wait_for(path, seconds):
    deadline = time.monotonic() + seconds
    while True:
        if path.is_file():
            return json_file(path)
        if time.monotonic() >= deadline:
            raise BridgeError(f"No acknowledgement yet: {path}. Check this request before retrying.")
        time.sleep(.08)


def open_region(args):
    choices = [p for p in panels() if args.panel is None or p["panel_id"] == token(args.panel)]
    if len(choices) != 1:
        raise BridgeError(f"Found {len(choices)} matching open bridge panels. Select QQ Daddy in Cubase and use panels.")
    panel = choices[0]
    idx = panel["selected_index"] if args.region is None else args.region
    if not isinstance(idx, int) or not 0 <= idx < len(panel["regions"]):
        raise BridgeError("Select a region in the bridge, or specify its index with --region.")
    binding = panel["regions"][idx]
    key = binding["binding_key"]
    panel_dir = TEMP / "panels" / panel["panel_id"]
    request_id = uuid.uuid4().hex
    req = {"panel_id": panel["panel_id"], "index": idx, "binding_key": key}
    publish(panel_dir / "inbox" / (request_id + ".open"), json.dumps(req).encode())
    deadline = time.monotonic() + args.timeout
    ack = wait_for(panel_dir / "out" / (request_id + ".json"), args.timeout)
    if not ack.get("accepted"):
        raise BridgeError("The region selection changed. Read panels again.")
    if "analysis_state" in binding:
        while time.monotonic() < deadline:
            data = maybe_json(panel_dir / "panel.json")
            current = next((row for row in data.get("regions", []) if row.get("binding_key") == key), None)
            if (panel_dir / "closed.json").exists() or (data.get("panel_id")==panel["panel_id"] and not current):
                raise BridgeError("The DAW removed the selected event.")
            if not current:
                # Atomic file replacement can deny a reader a brief open on Windows.
                time.sleep(.1)
                continue
            if current.get("analysis_state") == "error":
                raise BridgeError(current.get("analysis_error", "Audio analysis failed."))
            if current.get("analysis_state") == "ready" and Path(current.get("score_file", "")).is_file():
                return live_record(data, current)
            time.sleep(.10)
        raise BridgeError("Timed out waiting for the independent QQ score.")
    binding_dir = DATA / "documents" / binding["document_id"].replace("-", "").lower() / key
    while time.monotonic() < deadline:
        for marker in binding_dir.glob("*/launch.json"):
            d = session_details(marker.parent)
            if (d.get("alive") and d["binding"].get("owner_pid") == panel["owner_pid"]
                    and d["binding"].get("owner_created") == panel["owner_created"]):
                if d["ready"].get("ok") is False:
                    raise BridgeError(d["ready"].get("error", "The Prism worker failed."))
                if d["status"] == "ready":
                    return d
            elif (d.get("ready", {}).get("ok") is False and
                  marker.stat().st_mtime >= (panel_dir / "out" / (request_id + ".json")).stat().st_mtime - 1):
                raise BridgeError(d["ready"].get("error", "The Prism worker failed."))
        time.sleep(.15)
    raise BridgeError(f"The bridge accepted open request {request_id} but the worker did not become ready within {args.timeout}s.")


def worker_command(folder, verb, timeout, *, proposed=None):
    rid = uuid.uuid4().hex
    if proposed is not None:
        publish(folder / "inbox" / (rid + ".ara"), proposed)
    publish(folder / "inbox" / (rid + ".req"), (verb + "\n").encode("ascii"))
    out = folder / "out" / rid
    reply = wait_for(out / "result.json", timeout)
    if not reply.get("ok"):
        raise BridgeError(f"Request {rid} declined: {reply.get('error', reply.get('status'))}")
    return rid, out, reply


def get_snapshot(folder, base, timeout):
    if base is None:
        rid, out, _ = worker_command(folder, "SNAPSHOT", timeout)
    else:
        rid = token(base, REQUEST)
        out = folder / "out" / rid
        receipt = json_file(out / "result.json")
        if not receipt.get("ok") or not (out / "document.ara").is_file():
            raise BridgeError("The selected base is not a confirmed snapshot.")
    return rid, out / "document.ara"


def note_view(path, binding):
    ident = inspect_archive_bytes(path.read_bytes())
    if len(ident["regions"]) != 1:
        raise BridgeError("A live worker must own exactly one region.")
    region = ident["regions"][0]
    for event in region["current_notes"]:
        for prefix in ("start", "end"):
            clip_s = event[prefix + "_s"] - binding["source_start_s"]
            event[prefix + "_clip_s"] = clip_s
            event[prefix + "_project_s"] = binding["playback_start_s"] + clip_s
    return ident


def operations_for(path, axis, b):
    spec = json_file(path)
    ops = spec.get("operations") if isinstance(spec, dict) else spec
    if not isinstance(ops, list) or not ops or len(ops) > 10000:
        raise BridgeError("Provide a nonempty operations array, up to 10000 changes per request.")
    to_source = lambda t: axis_to_source(t, axis, b)
    result = []
    for op in ops:
        if not isinstance(op, dict):
            raise BridgeError("Each operation must be an object.")
        record = dict(op)
        for field in ("start_s", "end_s"):
            if field in record:
                val = record[field]
                if type(val) not in (int, float) or not math.isfinite(val):
                    raise BridgeError(f"{field} must be a finite number.")
                record[field] = to_source(val)
        result.append(record)
    return result


def axis_to_source(t, axis, b):
    if axis == "source":
        return t
    if axis == "clip":
        return t + b["source_start_s"]
    return b["source_start_s"] + (t - b["playback_start_s"]) * b.get("source_duration_s", b["duration_s"]) / b["duration_s"]


def live_times(t, b):
    clip = t - b["source_start_s"]
    return {"source_s": t, "clip_s": clip,
            "project_s": b["playback_start_s"] + clip * b["duration_s"] / b.get("source_duration_s", b["duration_s"])}


def independent_commands(args, detail):
    # The script is also installed as an Agent command, one directory below the score API.
    if str(Path(__file__).resolve().parents[1]) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from score_document import execute, validate
    binding = detail["binding"]
    path = Path(detail["score_file"])
    doc = validate(json_file(path, limit=32*1024*1024))
    revision = doc["revision"]
    if getattr(args, "base", None) not in (None, revision):
        raise BridgeError("The QQ score changed. Read the new revision before editing.")
    if args.command == "close":
        yield {"session_id": detail["session_id"], "status": "analysis_finished", "score_file": str(path)}
        return
    if args.command == "result":
        yield {"request_id": args.request, "record": maybe_json(path.parent / ("agent-" + token(args.request, REQUEST) + ".json")) or None}
        return
    def digest(n):
        return hashlib.sha256(json.dumps(n, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if args.command == "snapshot":
        rows = []
        for i, n in enumerate(doc["notes"]):
            row = dict(n, index=i, event_sha256=digest(n))
            for prefix in ("start", "end"):
                times = live_times(n[prefix + "_s"], binding)
                row.update({prefix + "_clip_s": times["clip_s"], prefix + "_project_s": times["project_s"]})
            rows.append(row)
        grid = maybe_json(Path(detail["grid_file"])) if detail["grid_file"] else doc.get("project_grid", {})
        yield {"schema": "qq-daddy.live-notes.v1", "session_id": detail["session_id"], "base": revision,
               "binding": binding, "score_file": str(path), "project_grid": grid, "count": len(rows), "notes": rows}
    elif args.command == "apply":
        changes = operations_for(args.operations, args.axis, binding)
        rows = deepcopy(doc["notes"])
        removed = set()
        for change in changes:
            kind = change.get("op")
            if kind == "remove":
                kind = change["op"] = "delete"
            note_fields = {"start_s", "end_s", "pitch_midi", "volume"}
            fields = {k: v for k, v in change.items() if k in note_fields}
            if set(change)-note_fields-{"op","index","expected_event_sha256"}:
                raise BridgeError("The edit contains unknown score fields.")
            if kind == "add" and set(fields)==note_fields:
                rows.append(fields)
            elif kind in ("update", "delete"):
                i = change.get("index")
                if type(i) is not int or not 0<=i<len(doc["notes"]) or i in removed:
                    raise BridgeError("Invalid score note index.")
                expected = change.pop("expected_event_sha256", None)
                if expected is not None and expected!=digest(doc["notes"][i]):
                    raise BridgeError("The selected note no longer matches the snapshot.")
                if kind=="delete":
                    removed.add(i)
                elif fields:
                    rows[i].update(fields)
                else:
                    raise BridgeError("No note field to update.")
            else:
                raise BridgeError("Invalid score edit.")
        validate(dict(doc, notes=[n for i,n in enumerate(rows) if i not in removed]))
        if args.preview:
            yield {"base":revision,"applied":False,"changes":changes}
            return
        result = execute({"op":"score.edit","source":str(path),"revision":revision,"changes":changes})
        updated = result["revision"]
        until = time.monotonic() + args.timeout
        seen = False
        while time.monotonic() < until:
            if any(row["session_id"]==detail["session_id"] and row["revision"]==updated for row in live_scores()):
                seen = True
                break
            time.sleep(.1)
        reply = {"schema":"qq-daddy.live-edit.v1","applied":True,"session_id":detail["session_id"],
                 "base":revision,"request_id":updated,"revision":updated,"host_revision_confirmed":seen}
        publish(path.parent / ("agent-"+updated+".json"), json.dumps(reply).encode())
        yield reply
    else:
        yield from independent_pitch(args, doc, path, binding, revision)


def independent_pitch(args, doc, path, binding, revision):
    from pitch_capture import query
    data = doc.get("pitch_native") or {}
    step = data.get("frame_seconds", 0)
    first = data.get("first_center_seconds", 0)
    count = data.get("columns", 0)
    if not (step > 0 and count and 0 <= args.low <= args.high <= 127):
        raise BridgeError("Missing PITCH data or invalid pitch range.")
    lo = binding["source_start_s"]
    hi = lo + binding.get("source_duration_s", binding["duration_s"])
    left = lo if args.start is None else max(lo, axis_to_source(args.start,args.axis,binding))
    right = hi if args.end is None else min(hi, axis_to_source(args.end,args.axis,binding))
    if not all(math.isfinite(v) for v in (left,right)) or (args.start is not None and args.end is not None and args.end <= args.start):
        raise BridgeError("Invalid pitch query interval.")
    gaps = args.command=="gaps"
    if gaps and not 0 < args.min_activation <= 1:
        raise BridgeError("The activation threshold must be in (0,1].")
    frame = lambda t: max(0, min(count, math.ceil((t-first)/step-1.e-9)))
    yield {"record":"header","schema":"qq-daddy.live-"+args.command+".v1","base":revision,
           "frame_step_s":step,"frame_zero_source_s":first,"source_window_s":[left,right],"matrix_shape":[data["rows"],count]}
    if right<=left:
        return
    for pitch_number in range(max(args.low,data["first_midi"]),min(args.high,data["first_midi"]+data["rows"]-1)+1):
        first_frame,stop = (frame(lo),frame(hi)) if gaps else (frame(left),frame(right))
        rows = sorted((n["start_s"],n["end_s"]) for n in doc["notes"] if n["pitch_midi"]==pitch_number) if gaps else []
        note_index = 0
        run = None
        for block in range(first_frame,stop,2048):
            values=query(doc,path,{"row":pitch_number-data["first_midi"],"first_frame":block,"count":min(2048,stop-block)})["values"]
            if not gaps:
                yield {"record":"pitch_row","midi_pitch":pitch_number,"first_frame":block,"first":live_times(first+block*step,binding),"values":values}
                continue
            if block+len(values)==stop:
                values=values+[None]
            for i,value in enumerate(values,block):
                if value is not None and value>=args.min_activation:
                    if run is None:run=(i,i,value)
                    elif value>run[2]:run=(run[0],i,value)
                elif run is not None:
                    begin,end=first+step*run[0],min(hi,first+step*i)
                    while note_index<len(rows) and rows[note_index][1]<=begin:note_index+=1
                    if end>left and begin<right and (note_index==len(rows) or rows[note_index][0]>=end):
                        yield {"record":"gap","midi_pitch":pitch_number,"start":live_times(begin,binding),"end":live_times(end,binding),
                               "peak":run[2],"peak_frame":run[1]}
                    run=None


def confirmed_notes(proposed, saved, tsv):
    def fields(blob):
        r = inspect_archive_bytes(blob)["regions"][0]["current_notes"]
        return sorted((n["pitch_midi"], n["start_s"], n["end_s"], n["volume"], n["sensitivity_score"]) for n in r)
    expected = fields(proposed)
    if fields(saved.read_bytes()) != expected:
        raise BridgeError("The live re-saved current list differs from the requested notes.")
    with tsv.open(encoding="utf-8-sig", newline="") as f:
        actual = sorted((int(n["pitch_number"]), float(n["start_s"]),
                         float(n["start_s"]) + float(n["note_duration_s"]), float(n["volume"]))
                        for n in csv.DictReader(f, delimiter="\t") if n["scope"] == "playback_region")
    if len(actual) != len(expected):
        raise BridgeError("The public ARA reader returned a different number of notes.")
    for (p, start, end, volume), (q, t, u, v, _) in zip(actual, expected):
        if p != q or not all(math.isclose(a, b, rel_tol=1e-7, abs_tol=2e-6)
                             for a, b in ((start, t), (end, u), (volume, v))):
            raise BridgeError("The public ARA reader did not confirm the requested notes.")


def dispatch(args):
    if args.command == "panels":
        yield {"schema": "prism-bridge.panels.v1", "panels": panels()}
        return
    if args.command == "sessions":
        yield {"schema": "prism-bridge.sessions.v1", "sessions": sessions(args.all)}
        return
    if args.command == "open":
        yield open_region(args)
        return
    folder, detail = get_session(args.session, args.command != "result")
    if detail.get("schema") == "qq-daddy.live-score.v1":
        yield from independent_commands(args, detail)
        return
    if args.command == "result":
        path = folder / "out" / token(args.request, REQUEST) / "result.json"
        yield {"request_id": args.request, "record": maybe_json(path) or None}
        return
    if args.command == "close":
        rid, _, reply = worker_command(folder, "CLOSE", args.timeout)
        yield {"session_id": args.session, "request_id": rid, "worker": reply}
        return
    base, path = get_snapshot(folder, args.base, args.timeout)
    binding = detail["binding"]
    if args.command == "snapshot":
        yield {"schema": "prism-bridge.notes.v1", "session_id": args.session, "base": base,
               "binding": binding, "snapshot": note_view(path, binding)}
    elif args.command in ("pitch", "gaps"):
        args.archive, args.region = path, 0
        if not 0 <= args.low <= args.high <= 127:
            raise BridgeError("Invalid MIDI pitch bounds.")
        query = RegionQuery(args, read_archive(path))
        for item in (pitch(query, args) if args.command == "pitch" else gaps(query, args)):
            if item["record"] == "header":
                item.update(session_id=args.session, base=base, host_region=binding)
            yield item
    elif args.command == "apply":
        baseline = path.read_bytes()
        info = inspect_archive_bytes(baseline)
        if len(info["regions"]) != 1:
            raise BridgeError("Choose a single bridge region.")
        proposed, plan = edit_archive_bytes(baseline, expected_sha256=info["sha256"],
                                           target=info["regions"][0]["target"],
                                           operations=operations_for(args.operations, args.axis, binding))
        if args.preview:
            yield {"schema": "prism-bridge.edit.v1", "applied": False, "base": base, "plan": plan}
            return
        rid, out, ack = worker_command(folder, "APPLY\n" + base, args.timeout, proposed=proposed)
        confirmed_notes(proposed, out / "document.ara", out / "ara-notes.tsv")
        yield {"schema": "prism-bridge.edit.v1", "applied": True, "session_id": args.session, "base": base,
               "request_id": rid, "worker": ack, "edit": plan, "region_reader_confirmed": True}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("panels", help="List active bridge panels and Cubase region identities.")
    sub.add_parser("sessions").add_argument("--all", action="store_true")
    op = sub.add_parser("open", help="Analyse the selected DAW event and return its editable score.")
    op.add_argument("--panel")
    op.add_argument("--region", type=int)
    op.add_argument("--timeout", type=float, default=150)
    for name in ("snapshot", "pitch", "gaps", "apply", "close", "result"):
        cmd = sub.add_parser(name)
        cmd.add_argument("session")
        if name == "result":
            cmd.add_argument("request")
            continue
        cmd.add_argument("--timeout", type=float, default=30)
        if name != "close":
            cmd.add_argument("--base", required=(name == "apply"), help="Score revision or legacy snapshot request ID.")
        if name in ("pitch", "gaps", "apply"):
            cmd.add_argument("--axis", choices=["source", "clip", "project"], default="project")
        if name in ("pitch", "gaps"):
            cmd.add_argument("--start", type=float)
            cmd.add_argument("--end", type=float)
            cmd.add_argument("--low", type=int, default=0)
            cmd.add_argument("--high", type=int, default=127)
        if name == "gaps":
            cmd.add_argument("--min-activation", type=float, default=.25)
        if name == "apply":
            cmd.add_argument("--operations", type=Path, required=True)
            cmd.add_argument("--preview", action="store_true")
    a = p.parse_args()
    try:
        timeout = getattr(a, "timeout", 30)
        if not math.isfinite(timeout) or timeout <= 0:
            raise BridgeError("Timeout must be a positive number of seconds.")
        for item in dispatch(a):
            print(json.dumps(item, ensure_ascii=False, separators=(",", ":"), allow_nan=False), flush=True)
    except (OSError, ValueError, KeyError, OverflowError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
