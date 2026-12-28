"""Opt-in, same-user REAPER action. No server sockets, MIDI, configuration or DAW launch."""
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import time

import daw_mcp

SETUP = ("REAPER 7. Use reaper_live_setup action=prepare confirmed=true once on request. "
         "In REAPER Actions > Show action list > New action > Load ReaScript, load that file. "
         "Run the action once per session. Re-check host_status. No network, MIDI or auto-start. "
         "Use the intended session and keep this MCP process open. Saved .rpp: prefer offline project_query.")
GUARD = (" Only from the latest reaper_live_read in this MCP session (90 s). Check the active project, "
         "track and value. One use. No recording or automation write. A failure after sending is "
         "unverified. Read again, do not automatically resend.")
TOKEN = dict(type="string", pattern="^[a-f0-9]{32}$")
GUID = dict(type="string", pattern=r"^\{[A-Fa-f0-9]{8}-(?:[A-Fa-f0-9]{4}-){3}[A-Fa-f0-9]{12}\}$")
YES = dict(type="boolean", enum=[True])
NUMBER = dict(type="number", minimum=-1, maximum=16)


def choice(*args):
    return dict(type="string", enum=list(args))


def tool(name, text, props, optional=(), write=False):
    return dict(name=name, description=text,
                inputSchema=dict(type="object", properties=props, additionalProperties=False,
                                 required=[k for k in props if k not in optional]),
                annotations=dict(readOnlyHint=not write, destructiveHint=write,
                                 idempotentHint=False, openWorldHint=False))


WRITE = dict(session=TOKEN, target=TOKEN, confirmed=YES)
TOOLS = {spec["name"]:spec for spec in [
    daw_mcp.TOOLS["host_status"],
    tool("reaper_live_setup", "Prepare the bundled Lua action in a private QQ Daddy folder. Never changes "
         "REAPER preferences or loads the action. Remove only the identical inactive file after removing "
         "its action from REAPER. " + SETUP, dict(action=choice("prepare","remove"),confirmed=YES),write=True),
    tool("reaper_live_read", "Read active project (including unsaved edits) by session from host_status. "
         "Reserves this bridge until close, MCP exit or 15 min idle. Pages of 32, use next_offset. "
         "fx/catalog need a track GUID. parameters also needs an FX GUID. Catalog lists addable effect "
         "formats, optional literal filter. Every page invalidates previous write targets. "
         "Volume is linear (1 = 0 dB), pan -1..1, mute 0/1, solo 0/1/2.",
         dict(session=TOKEN,view=choice("tracks","fx","parameters","catalog","transport"),
              track=GUID,fx=GUID,filter=dict(type="string",minLength=1,maxLength=96),
              offset=dict(type="integer",minimum=0,maximum=99999)),("track","fx","filter","offset")),
    tool("reaper_live_set","Change one mixer field, one normalized public FX parameter (field=parameter, 0..1), "
         "or transport play_state (0 stop, 1 play). Linear volume 0..4, pan -1..1, mute 0/1, solo 0/1/2. "
         "Copy target and expected from the same row. Check verified, readback, and undo if returned."+GUARD,
         dict(**WRITE,field=choice("volume","pan","mute","solo","parameter","play_state"),
              expected=NUMBER,value=NUMBER),write=True),
    tool("reaper_live_add_fx","Stopped only. Append one trusted installed effect using the exact catalog row "
         "target and full name. Third-party plug-ins may show UI. No code, files or presets."+GUARD,
         dict(**WRITE,name=dict(type="string",minLength=1,maxLength=512)),write=True),
    tool("reaper_live_undo","Stopped only. Revert only our last verified field or appended FX with the undo token if still on top. No global history rewind. "
         "Never retry automatically. Read the affected field again.",
         dict(session=TOKEN,undo=TOKEN,confirmed=YES),write=True),
    tool("reaper_live_close","End the selected QQ Daddy Lua action. No save, no REAPER exit. "
         "Cannot close another MCP client's active connection.",
         dict(session=TOKEN,confirmed=YES),write=True)
]}

_client = secrets.token_hex(16)
_attached = set()


def need(ok, message):
    if not ok:
        raise ValueError(message)


def validate(name, args):
    schema = TOOLS[name]["inputSchema"]
    props = schema["properties"]
    need(not args.keys()-props.keys() and set(schema["required"])<=args.keys(),"Missing or unexpected arguments")
    for key,v in args.items():
        rule=props[key]
        kind=rule["type"]
        if kind=="boolean":
            ok=v is True
        elif kind=="string":
            ok=(isinstance(v,str) and rule.get("minLength",1)<=len(v)<=rule.get("maxLength",512)
                and not re.search(r"[\x00-\x1f\x7f]",v) and v in rule.get("enum",[v])
                and ("pattern" not in rule or re.fullmatch(rule["pattern"],v)))
        else:
            ok=(type(v) is int or kind=="number" and type(v) is float) and rule["minimum"]<=v<=rule["maximum"] and math.isfinite(v)
        need(ok,"Invalid "+key)
    if name=="reaper_live_read":
        view=args["view"]
        need(("track" in args)==(view in ("fx","parameters","catalog")) and
             ("fx" in args)==(view=="parameters") and ("filter" not in args or view=="catalog")
             and ("offset" not in args or view!="transport"),"Unexpected or missing field for "+view)


def directory():
    custom=os.getenv("QQ_DADDY_REAPER_BRIDGE_DIR")
    if custom:
        root=Path(custom)
    elif sys.platform=="win32":
        root=Path(os.environ["LOCALAPPDATA"])/"Qing Audio"/"QQ Daddy"/"ReaperLive"
    elif sys.platform=="darwin":
        root=Path.home()/"Library"/"Application Support"/"Qing Audio"/"QQ Daddy"/"ReaperLive"
    else:
        raise ValueError("REAPER Live requires Windows or macOS")
    need(root.is_absolute() and not str(root).replace("\\","/").startswith("//"),"Expected private local bridge folder")
    for parent in (root,*root.parents):
        if parent.exists() or parent.is_symlink():
            check_path(parent,folder=True)
    return root


def check_path(p,folder=False):
    s=p.lstat()
    need(not (getattr(s,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT) and
         (stat.S_ISDIR(s.st_mode) if folder else stat.S_ISREG(s.st_mode) and s.st_nlink==1),
         "Unexpected redirected bridge path")


def files(root):
    from reaper_live_script import LUA
    data=LUA.encode("utf-8")
    digest=hashlib.sha256(data).hexdigest()
    return root/("QQ Daddy REAPER Live "+digest[:12]+".lua"),data,digest


def matches(p,data):
    check_path(p)
    return p.stat().st_size==len(data) and p.read_bytes()==data


def markers(root, *, any_version=False):
    if not root.exists():
        return []
    names=[]
    for p in root.glob("*.live"):
        if re.fullmatch("[a-f0-9]{32}",p.stem):
            try:
                if any_version or matches(p,(p.stem+"\n"+files(root)[0].name).encode("ascii")):
                    names.append(p.stem)
            except FileNotFoundError:
                continue
    return sorted(names)


def setup(root,action):
    p,data,digest=files(root)
    if action=="prepare":
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        check_path(root,folder=True)
        created=False
        if not p.exists():
            with p.open("xb") as f:
                f.write(data)
            created=True
        need(matches(p,data),"Existing script differs. Kept untouched. Check its source before loading.")
        return dict(path=str(p),sha256=digest,created=created,setup=SETUP,auto_started=False)
    need(not markers(root,any_version=True),"Close active actions first. Check stale markers after abnormal exits.")
    need(matches(p,data),"Script changed. Kept untouched.")
    p.unlink()
    return dict(removed=True,path=str(p),reaper_settings_changed=False)


@contextlib.contextmanager
def exclusive(root):
    # One request at a time, including clients running as separate CLI processes.
    path=root/"mailbox.lock"
    if path.exists() or path.is_symlink():
        check_path(path)
    with path.open("a+b") as f:
        try:
            if sys.platform=="win32":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise ValueError("REAPER bridge busy. Nothing sent.") from None
        yield


def exchange(root,session,op,args,timeout=2.5):
    need(session in markers(root),"Session missing, stale or incompatible. Check host_status.")
    need(matches(root/(session+".live"),(session+"\n"+files(root)[0].name).encode("ascii")),"No matching active REAPER session")
    nonce=secrets.token_hex(16)
    fields=dict(client=_client,session=session,nonce=nonce,op=op,expires=int(time.time()+2),
                **{k:v for k,v in args.items() if k not in ("session","confirmed")})
    payload="".join(k+"="+str(v).encode("utf-8").hex()+"\n" for k,v in fields.items()).encode("ascii")
    need(len(payload)<=8192,"Request too large")
    temp=root/(nonce+".tmp")
    inbox=root/(session+".in")
    out=root/(nonce+".out")
    with exclusive(root):
        need(not inbox.exists() and not inbox.is_symlink(),"Pending request. Nothing sent, do not retry writes.")
        try:
            with temp.open("xb") as f:
                f.write(payload)
            os.replace(temp,inbox)
            limit=time.monotonic()+timeout
            while time.monotonic()<limit:
                if out.exists():
                    check_path(out)
                    need(out.stat().st_size<=1048576,"Oversized REAPER response")
                    reply=json.loads(out.read_bytes())
                    need(reply.pop("nonce",None)==nonce and reply.get("session")==session,"Unverified response")
                    return reply
                time.sleep(.025)
            raise ValueError("REAPER did not answer in time. Result unknown. Check the host and read again. Never resend automatically.")
        finally:
            temp.unlink(missing_ok=True)
            out.unlink(missing_ok=True)
            if inbox.exists():
                try:
                    if matches(inbox,payload):
                        inbox.unlink()
                except FileNotFoundError:
                    pass

def invoke(name,args):
    validate(name,args)
    root=directory()
    if name=="reaper_live_setup":
        return setup(root,args["action"])
    if name=="host_status":
        path,data,_=files(root)
        sessions=[]
        candidates=markers(root)
        for key in candidates[:8]:
            try:
                reply=exchange(root,key,"status",{},timeout=.65)
            except (OSError,ValueError) as exc:
                reply=dict(session=key,connected=False,error=str(exc))
            sessions.append(reply)
        return dict(host="REAPER",connected=any(s.get("connected") for s in sessions),
                    sessions=sessions,partial=len(candidates)>8,setup=SETUP,
                    other_or_stale_actions=len(markers(root,any_version=True))-len(candidates),
                    prepared=path.exists() and matches(path,data),action_path=str(path))
    session=args["session"]
    op=name.removeprefix("reaper_live_")
    if op=="read":
        _attached.add(session)
    reply=exchange(root,session,op,args,timeout=15 if op=="add_fx" else 3)
    if reply.get("closed") or reply.get("error")=="owned_by_another_client":
        _attached.discard(session)
    return reply


def shutdown():
    for sid in list(_attached):
        try:
            exchange(directory(),sid,"detach",{},timeout=.65)
        except (ValueError,OSError):
            pass  # Never re-send or terminate REAPER. An abandoned action expires on its own.
        finally:
            _attached.discard(sid)


def response(host,request):
    try:
        data=invoke(request["params"]["name"],request["params"]["arguments"])
        result=dict(content=[dict(type="text",text=json.dumps(data,allow_nan=False))],structuredContent=data)
        if "error" in data or data.get("verified") is False:
            result["isError"]=True
    except Exception as exc:
        result=dict(isError=True,content=[dict(type="text",text=str(exc))])
    return dict(jsonrpc="2.0",id=request["id"],result=result)
