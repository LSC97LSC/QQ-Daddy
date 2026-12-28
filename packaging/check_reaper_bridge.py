"""Offline, same-user control bridge checks. No host launch, no user profile changes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'App'),str(root/'App/prism')]
import mcp_reaper as bridge
from product_edition import current


def reject(fn,*args):
    try:fn(*args)
    except (ValueError,FileNotFoundError):return
    raise AssertionError("Unsafe input was accepted")


def check(work,cli):
    home=work/'private'
    with patch.dict(os.environ,LOCALAPPDATA=str(home),QQ_DADDY_REAPER_BRIDGE_DIR=""):
        with patch.object(sys,'platform','win32'):
            assert bridge.directory()==home/'Qing Audio/QQ Daddy/ReaperLive'
        with patch.object(Path,'home',return_value=home),patch.object(sys,'platform','darwin'):
            assert bridge.directory()==home/'Library/Application Support/Qing Audio/QQ Daddy/ReaperLive'
    base=work/'bridge'
    os.environ['QQ_DADDY_REAPER_BRIDGE_DIR']=str(base)
    def request(op,args=None):
        return dict(id=14,jsonrpc="2.0",method="tools/call",params=dict(name=op,arguments=dict(host='REAPER',**(args or {}))))
    prep={"action":"prepare","confirmed":True}
    remove=dict(prep,action="remove")
    first=[dict(id=1,jsonrpc="2.0",method="initialize",params={}),
           dict(id=2,jsonrpc="2.0",method="tools/list",params={}),
           dict(id=3,jsonrpc="2.0",method="tools/call",params={"name":"list_hosts","arguments":{}}),
           request("host_status"),request("reaper_live_setup",{"action":"prepare","confirmed":False})]
    def send(seq):
        if cli:
            b=b''.join((json.dumps(msg)+'\n').encode() for msg in seq)
            out=subprocess.run([str(cli),"--daw-mcp"],input=b,check=True,capture_output=True,timeout=35)
            data=[json.loads(l) for l in out.stdout.splitlines()]
        else:
            import mcp_hosts
            data=[mcp_hosts.response(msg) for msg in seq]
        assert len(seq)==len(data)
        return [x["result"] for x in data]
    version,catalog,lst,status,denied=send(first)
    assert version['serverInfo']['version']==current.version
    assert not status['structuredContent']['connected'] and denied['isError'] and not base.exists()
    names=[x['name'] for x in catalog['tools']]
    assert len(names)==len(set(names)) and set(bridge.TOOLS)<=set(names)
    assert next(h for h in lst['structuredContent']['hosts'] if h['host']=="REAPER")['tools']==list(bridge.TOOLS)
    file,source,digest=bridge.files(base)
    base.mkdir()
    foreign=base/"Existing script.lua"
    foreign.write_bytes(b'-- pre-existing QA fixture')
    file.write_bytes(b'-- owner changed this')
    assert all(x["isError"] for x in send([request("reaper_live_setup",op) for op in (prep,remove)]))
    assert file.read_bytes()==b'-- owner changed this'
    # Only our disposable fixture.
    file.rename(base/'changed action.lua')
    candidates=send([request("reaper_live_setup",prep)]*2)
    assert [x['structuredContent']['created'] for x in candidates]==[True,False]
    assert file.read_bytes()==source and candidates[0]['structuredContent']['sha256']==digest
    assert foreign.read_bytes()==b'-- pre-existing QA fixture'
    sid='a'*32
    mark=base/(sid+'.live')
    mark.write_text(sid+'\n'+file.name,encoding='ascii',newline='')
    assert bridge.markers(base)==[sid]
    reject(bridge.setup,base,'remove')
    # A dormant marker never proves that REAPER has read or executed anything.
    reject(bridge.exchange,base,sid,'status',{},.08)
    assert not (base/(sid+'.in')).exists()
    msg=base/(sid+'.in')
    msg.write_bytes(b'other pending request')
    reject(bridge.exchange,base,sid,'status',{},.02)
    assert msg.read_bytes()==b'other pending request'
    msg.unlink()
    mark.unlink()
    assert send([request("reaper_live_setup",remove)])[0]['structuredContent']['removed']
    assert not file.exists() and foreign.read_bytes()==b'-- pre-existing QA fixture'
    valid=dict(session=sid,target='1'*32,field='volume',value=.5,expected=1,confirmed=True)
    bad=[dict(valid,confirmed=1),dict(valid,value=True),dict(valid,value=float('nan')),
         dict(valid,script="command"),dict(valid,field="execute"),dict(valid,session="../"),
         dict(valid,target=""),dict(valid,expected=None)]
    for b in bad:reject(bridge.validate,'reaper_live_set',b)
    for args in [dict(view="fx"),dict(view="parameters"),dict(view="tracks",filter="unused"),
                 dict(view="tracks",offset=-1),dict(view="transport",offset=0)]:
        reject(bridge.validate,"reaper_live_read",dict(args,session=sid))
    return dict(program=version['serverInfo'],tools=len(names),host_launched=False,profile_simulations=['win32','darwin'],
                safety_checks=['no_auto_install','prepare_idempotent','unknown_content_preserved','foreign_script_preserved',
                               'refuse_active_removal','stale_marker','no_inbox_overwrite','exact_removal'],invalid_inputs=len(bad)+5)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--cli',type=Path)
    args=p.parse_args()
    work=Path(tempfile.mkdtemp(dir=args.output,prefix='reaper-bridge-')).resolve()
    print(json.dumps(check(work,args.cli)))
