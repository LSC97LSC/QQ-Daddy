"""Use a throwaway REAPER 7 profile and two empty same-name tracks only."""
from pathlib import Path
import os, sys, json, tempfile, time, subprocess, argparse

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/"App"), str(HERE.parent/"App/prism")]
import mcp_reaper as bridge
import reaper_render

P=argparse.ArgumentParser()
P.add_argument('--exe',required=True,type=Path)
P.add_argument('--out',required=True,type=Path)
P.add_argument('--cli',type=Path)
a=P.parse_args()
a.exe=a.exe.resolve(strict=True)
assert a.exe.name.lower() in ("reaper","reaper.exe")
if a.cli:a.cli=a.cli.resolve(strict=True)
root=Path(tempfile.mkdtemp(prefix="reaper-live-",dir=a.out)).resolve()
print(root,flush=True)
mail=root/'只测当前会话'
os.environ["QQ_DADDY_REAPER_BRIDGE_DIR"]=str(mail)
ini=reaper_render.prepare_profile(root/'profile',a.exe,False,48000)
guard=root/"qa.lua"
guard.write_bytes((HERE/'reaper_live_qa.lua').read_bytes())
if sys.platform=="win32":
    # Copy only the known bundled FX cache, never load a user's startup preferences.
    cache=a.exe.parent/'reaper-vstplugins64.ini'
    if cache.exists():
        entries=[s for s in cache.read_text('utf8').splitlines() if s.lower().startswith(('reaeq.dll=','reacomp.dll='))]
        (ini.parent/cache.name).write_text('[vstcache]\n'+'\n'.join(entries)+'\n','utf8')
    with ini.open('a',encoding='utf8') as f:f.write('vstpath64='+str(a.exe.parent/'Plugins'/'FX')+'\n')
else:
    with ini.open('a',encoding='utf8') as f:f.write('vstpath='+str(a.exe.parent.parent/'Plugins'/'FX')+'\n')
env=dict(os.environ,TMPDIR=str(root),TMP=str(root),TEMP=str(root),QQ_DADDY_SETTINGS_DIR=str(root/'settings'))
for k in ('PYTHONHOME','DYLD_LIBRARY_PATH','DYLD_INSERT_LIBRARIES'):env.pop(k,None)
if sys.platform=='win32':env.update(LOCALAPPDATA=str(root),APPDATA=str(root))
else:env["HOME"]=str(root)
def wait(fn,timeout=7):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        if fn():return
        if (root/'failed').exists():raise ValueError((root/'failed').read_text())
        time.sleep(.04)
    raise TimeoutError(str(fn))
def supervise(cmd):
    (root/'handled').unlink(missing_ok=True)
    (root/'supervise.tmp').write_text(cmd,'ascii')
    (root/'supervise.tmp').replace(root/'supervise.in')
    if cmd!="quit":
        wait(lambda:(root/'handled').exists() and (root/'handled').read_text()==cmd)
def start_cli():
    p=subprocess.Popen([a.cli,"--daw-mcp"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
    def rpc(method,**params):
        p.stdin.write((json.dumps(dict(id=5,method=method,params=params,jsonrpc="2.0"))+"\n").encode())
        p.stdin.flush()
        line=p.stdout.readline()
        if not line:raise ValueError(p.stderr.read(600))
        return json.loads(line)['result']
    from product_edition import current
    assert rpc('initialize')['serverInfo']['version']==current.version
    tools=rpc('tools/list')['tools']
    assert len({t['name'] for t in tools})==len(tools) and set(bridge.TOOLS)<={t['name'] for t in tools}
    assert any(h['host']=='REAPER' for h in rpc('tools/call',name='list_hosts',arguments={})['structuredContent']['hosts'])
    return p,rpc
def call(tool_name,**args):
    if a.cli:
        result=rpc('tools/call',name=tool_name,arguments=dict(host='REAPER',**args))
        if 'structuredContent' not in result:raise ValueError(result['content'][0]['text'])
        return result['structuredContent']
    return bridge.invoke(tool_name,args)
def job(op,**args):
    if op not in ('read',):args['confirmed']=True
    return call('reaper_live_'+op,session=sid,**args)
def rows(view='tracks',**kw):
    x=job('read',view=view,**kw)
    assert not x.get('error'),x
    return x['rows']
def close_cli():
    if a.cli and server.poll() is None:
        server.stdin.close()
        assert server.wait(timeout=10)==0
    elif not a.cli:bridge.shutdown()
if a.cli:server,rpc=start_cli()
assert not call('host_status')['connected'] and not mail.exists()
action=call('reaper_live_setup',action='prepare',confirmed=True)
assert action["created"] and not call('reaper_live_setup',action='prepare',confirmed=True)['created']
file=Path(action['path'])
assert file.read_bytes()==bridge.files(mail)[1]
(root/"path").write_bytes(str(file).encode())
kw={}
if sys.platform=="win32":
    si=subprocess.STARTUPINFO()
    si.dwFlags|=subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow=0
    kw.update(startupinfo=si,creationflags=subprocess.CREATE_NO_WINDOW)
cmd=[str(a.exe),'-newinst','-cfgfile',str(ini),'-nosplash','-noactivate',str(guard),str(file)]
process=subprocess.Popen(cmd,cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**kw)
report={}
try:
    wait(lambda: (root/'ok').exists() and bridge.markers(mail),15)
    status=call('host_status')
    print(status['sessions'],flush=True)
    assert status['connected'] and len(status['sessions'])==1
    sid=status['sessions'][0]['session']
    tracks=rows()
    assert status["sessions"][0]["info"]["unsaved_path"]
    assert len(tracks)==2 and tracks[0]['name']==tracks[1]['name']=='试音' and tracks[0]['track']!=tracks[1]['track']
    tr=tracks[0]['track']
    report.update(version=status['sessions'][0]['info']['version'],duplicate_names=True)
    def adjust(r,k,v):
        return job('set',target=r['target'],field=k,expected=r['value' if k=='parameter' else k],value=v)
    def checked_undo(x):
        assert x.get('verified') and x.get('undo'),x
        u=job('undo',undo=x['undo'])
        assert u.get('verified') and u['info']['tracks']==2,u
        return u
    supervise('duplicate')
    assert bridge.markers(mail)==[sid]
    other='abcdefff'*4
    assert bridge.exchange(mail,sid,'status',{},timeout=1)['connected']
    if a.cli:
        result=bridge.invoke('reaper_live_read',dict(session=sid,view='tracks'))
        assert result['error']=='owned_by_another_client',result
        assert bridge.invoke('reaper_live_close',dict(session=sid,confirmed=True))['error']=='owned_by_another_client'
    else:
        me=bridge._client
        try:
            bridge._client=other
            assert job('read',view='tracks')['error']=='owned_by_another_client'
            assert job('close')['error']=='owned_by_another_client'
        finally:bridge._client=me
    report.update(single_session=True,second_client_blocked=True)
    assert rows('tracks',offset=2)==[]
    for field,value in [('volume',.5),('pan',-.4),('mute',1),('solo',2)]:
        r=rows()[0]
        x=adjust(r,field,value)
        assert x.get('verified') and x['readback']['track']==tr,x
        assert adjust(r,field,value).get('error')=='expired_or_unknown_target'
        current=rows()
        assert current[0][field]==value and current[1][field]==tracks[1][field],current
        supervise('info')
        host=list(map(float,(root/'result.txt').read_text().split()))
        assert abs(host[['volume','pan','mute','solo'].index(field)]-value)<.00001
        checked_undo(x)
        back=rows()
        assert all({k:v for k,v in sr.items() if k!='target'}=={k:v for k,v in old.items() if k!='target'}
                   for sr,old in zip(back,tracks,strict=True)),back
        report[field]='host readback and undo'
    print('mixer passed',flush=True)
    mutation=adjust(rows()[0],'mute',1)
    supervise("silent")
    observed=rows()[1]
    assert abs(observed['volume']-.33)<.000001,observed
    rejected=job('undo',undo=mutation['undo'])
    print('other deferred writer',rejected,rows()[1]['volume'],flush=True)
    assert abs(rows()[1]['volume']-.33)<.000001,'Unannounced edit lost during undo'
    assert rows()[0]["mute"]==0
    assert rejected.get('verified') and rejected.get('scope')=='only_our_last_change'
    assert rows()[0]['mute']==0
    report['other_script_edit_preserved']=True
    new=adjust(rows()[0],'pan',-.5)
    supervise("target")
    guard=job('undo',undo=new['undo'])
    assert guard.get('error') in ('undo_no_longer_on_top','undo_value_changed'),guard
    assert abs(rows()[0]['pan']-.31)<.000001
    assert adjust(rows()[0],'pan',0)['verified']
    report['external_pan_edit_preserved']=True
    r=rows()[0]
    supervise('edit')
    assert adjust(r,'mute',1).get('error')=='project_changed'
    assert rows()[1]['volume']==.71
    r=rows()[0]
    assert job('set',target=r['target'],field='pan',expected=.2,value=.5)['error']=='value_changed'
    supervise('auto')
    x=adjust(rows()[0],'mute',1)
    assert x.get('error')=='automation_write',x
    supervise('reset')
    x=adjust(rows()[0],'mute',1)
    assert x.get('verified'),x
    supervise('edit')
    assert job('undo',undo=x['undo'])['error']=='undo_no_longer_on_top'
    assert rows()[0]['mute']==1
    assert adjust(rows()[0],'mute',0)['verified']
    report.update(automation_blocked=True,stale_value_blocked=True,stale_revision_blocked=True,foreign_undo_blocked=True)
    for state in (1,0):
        transport=rows('transport')[0]
        x=adjust(transport,'play_state',state)
        assert x.get('verified') and rows('transport')[0]['play_state']==state,x
        if state==1:
            item=next(z for z in rows('catalog',track=tr,filter='ReaEQ') if z['name']=='VST: ReaEQ (Cockos)')
            assert job('add_fx',target=item['target'],name=item['name'])['error']=='stop_playback_first'
            report['insert_while_playing_blocked']=True
    report['transport']='play_stop'
    print('transport and conflicts passed',flush=True)
    assert rows('fx',track=tr)==[]
    entries=rows('catalog',track=tr,filter='reaeq')
    item=next(x for x in entries if x['name']=='VST: ReaEQ (Cockos)')
    assert job('add_fx',target=item['target'],name='some other FX')['error']=='wrong_fx_target'
    item=next(x for x in rows('catalog',track=tr,filter='reaeq') if x['name']=='VST: ReaEQ (Cockos)')
    x=job('add_fx',target=item['target'],name=item['name'])
    print('insert',x,flush=True)
    assert x.get('verified') and x.get('undo'),x
    added=rows('fx',track=tr)
    assert len(added)==1 and added[0]['name']==item['name'],added
    checked_undo(x)
    assert rows('fx',track=tr)==[]
    item=next(x for x in rows('catalog',track=tr,filter='reaeq') if x['name']=='VST: ReaEQ (Cockos)')
    x=job('add_fx',target=item['target'],name=item['name'])
    assert x.get('verified'),x
    fx=x['readback']['fx']
    def first():return rows('parameters',track=tr,fx=fx)[0]
    param=first()
    print("testing FX parameter",param,flush=True)
    x=adjust(param,'parameter',.4)
    print('FX param',x,flush=True)
    assert x.get('verified') and abs(first()['value']-.4)<1e-6,x
    checked_undo(x)
    assert abs(first()['value']-param['value'])<.000001
    assert rows()[1]['fx_count']==0 and rows()[1]['volume']==.71
    assert rows()[0]['fx_count']==1
    item=next(x for x in rows('catalog',track=tr,filter='reaeq') if x['name']=='VST: ReaEQ (Cockos)')
    extra=job('add_fx',target=item['target'],name=item['name'])
    assert extra['verified']
    supervise('fxedit')
    assert job('undo',undo=extra['undo']).get('error') in ('undo_no_longer_on_top','undo_insert_changed')
    assert rows()[0]['fx_count']==2
    report['external_fx_edit_preserved']=True
    report.update(parameter_original=param["display"],parameter_updated=x["readback"]["display"])
    report.update(insert_and_undo=item['name'],param_and_undo=param['name'])
    if not a.cli or "Lite" not in str(a.cli):
        assert job("close")['closed']
        report['exit']='explicit'
    else:report['exit']='MCP EOF'
finally:
    close_cli()
    stopped=False
    if process.poll() is None:
        for _ in range(35):
            if not bridge.markers(mail):stopped=True;break
            time.sleep(.04)
        supervise("quit")
        try:process.wait(timeout=7)
        except subprocess.TimeoutExpired:
            # Only the subprocess this harness launched with its own isolated -cfgfile.
            process.terminate()
            process.wait(timeout=8)
            raise RuntimeError("QA host required forced exit")
    print("host exit",process.returncode,flush=True)
assert process.returncode==0 and (root/'end.txt').read_text()=='true'
assert stopped and not list(mail.glob('*.live'))
assert bridge.setup(mail,'remove')['removed'] and not file.exists()
assert not any(x.suffix in ('.in','.out','.claimed','.tmp') for x in mail.iterdir())
report.update(action_stopped_before_host_exit=True,owned_action_removed=True)
report.update(host_exit=process.returncode,other_extstate_unchanged=True)
(root/'results.json').write_text(json.dumps(report,indent=2),'utf8')
print(report)
