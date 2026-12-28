"""Explicit, isolated Cubase single-export experiment. No general-purpose commands.

The export window can appear. File identity, bus metadata, host observations, file
decoding and artistic approval are different evidence. No command runs on status.
"""
from pathlib import Path
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time

import cubase_instance as host
import cubase_dialog
import daw_mcp
import instrument_live as bridge
from mcp_mixdown import need, stamp, digest, local, check_plan, SETTLE

PENDING=('launched','opening','dialog_only','single_open','single_reviewed','submitted','invocation_unknown')


def _config(dedicated=False):
    if dedicated:
        from mixdown_adapter import checked
        return checked()
    cfg=daw_mcp.connection('Cubase')
    source=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host/QQ_Daddy_Remote.js'
    template=source.read_text('utf8').replace('__QQ_DADDY_CONFIG__',json.dumps(cfg,ensure_ascii=True))
    script=bridge.documents()/'Steinberg/Cubase/MIDI Remote/Driver Scripts/Local/Qing Audio/QQ Daddy Cubase/Qing Audio_QQ Daddy Cubase.js'
    need(script.is_file() and script.read_text('utf8')==template,
         'Review and update the QQ Daddy MIDI Remote adapter with Cubase closed first.')
    return cfg


def _match_range(clocks,plan,rate):
    # The value is a formatted string. A bar, timecode or rounded seconds
    # reading never identifies the sample. Require an actual sample ruler.
    measured=None
    for suffix in ('','2'):
        pair=[]
        for side in ('left','right'):
            item=clocks.get(side+suffix)
            if not (isinstance(item,list) and len(item)==2 and isinstance(item[0],str)
                    and isinstance(item[1],str) and item[1].strip().casefold() in
                    ('sample','samples','采样','采样点','样本','采样数')
                    and re.fullmatch(r'[0-9]{1,15}',item[0].strip())):
                break
            n=int(item[0])
            need(abs(n-plan[side+'_seconds']*rate)<=.501,'Host locator differs from saved CPR')
            pair.append(n)
        if len(pair)==2:
            need(pair[1]>pair[0],'Empty sample range')
            need(measured is None or measured==pair,'Conflicting sample ruler readbacks')
            measured=pair
    if measured is not None:return measured
    raise ValueError('Use Samples in one Cubase transport ruler. No accurate host locator readback.')


def _launcher_config(exe,dedicated=False):
    if dedicated:
        from mixdown_adapter import checked
        return checked(Path(exe))
    cfg=daw_mcp.connection('Cubase')
    # Some installations also contain an older QQ Daddy controller under
    # Steinberg's factory tree. Cubase can restore it over Local on every boot.
    # Report that conflict without updating either script or changing permissions.
    if isinstance(exe,Path):
        roots=[exe.parent] if sys.platform=='win32' else [exe.parent.parent/'Resources',exe.parent]
        template=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host/QQ_Daddy_Remote.js'
        expected=template.read_text('utf8').replace('__QQ_DADDY_CONFIG__',json.dumps(cfg,ensure_ascii=True))
        for folder in roots:
            f=folder/'midiremote_factory_scripts/Local/Qing Audio/QQ Daddy Cubase/Qing Audio_QQ Daddy Cubase.js'
            if f.is_file():
                need(f.read_text('utf8')==expected,
                    'factory_adapter_conflict: Cubase can restore a different QQ Daddy script at startup. '
                    'Stop before launch. Use operator export. Do not change protected files.')
    need(_config()==cfg,'Settings changed during launch review')
    return cfg


def check(j,dedicated=False,confirmed_directory=None,temporary=False):
    issues=list(j['blockers'])
    view=dict(state='not_requested')
    if temporary:
        from mixdown_view import inspect
        try:
            view=inspect()
            if view['state']=='pending':
                issues.append('Pending queue view recovery. Run --mixdown-queue-status after Cubase exits.')
        except (OSError,ValueError) as e:
            issues.append('Cannot confirm queue view: '+str(e))
    try:
        check_plan(j['plan'])
        if host.instances():
            issues.append('host_in_use')
        _launcher_config(host.executable(),dedicated)
    except (ValueError,OSError,UnicodeError) as e:
        issues.append(str(e))
    folder=Path(j['plan']['source']).parent/'Mixdown'
    if confirmed_directory is not None:
        from mixdown_single import folder as real_folder
        try:
            folder=real_folder(j)
            need(str(folder)==confirmed_directory,'Incorrect Mixdown directory')
        except (ValueError,OSError) as e:
            issues.append(str(e))
    if not folder.is_dir() or folder.resolve()!=folder:
        issues.append('local_Mixdown_directory_missing')
    return dict(state=j['state'],can_attempt_launch=not issues,blockers=issues,
                host_started=False,session_verified=False,headless=False,adapter='dedicated' if dedicated else 'standard',
                queue_view=view,single_directory=j['saved_bus'].get('mixdown_directory'),
                next='Review the native preset and get user approval before launch.' if not issues
                     else 'Do not launch. Use a manual single export if needed.')


def launch(j,confirmed_directory=None,dedicated=False,temporary=False):
    plan=j['plan']
    need(not j['blockers'],'Native preflight blocked: '+', '.join(j['blockers']))
    need(not host.instances(),'Cubase or Nuendo is in use. No launch or MIDI command.')
    exe=host.executable()
    cfg=_launcher_config(exe,dedicated)
    check_plan(plan)
    src=Path(plan['source'])
    dest=Path(plan['output'])
    folder=src.parent/'Mixdown'
    if confirmed_directory is not None:
        from mixdown_single import folder as checked_folder
        folder=checked_folder(j)
        need(str(folder)==confirmed_directory,'Confirm only the project Mixdown path returned by preflight.')
    need(folder.is_dir() and folder.resolve()==folder,
         'Prepare a local Mixdown folder next to the saved CPR for isolated export')
    if temporary:
        need(plan['bus']=='Stereo Out' and plan['state']=='saved' and not plan['realtime']
             and j['saved_bus']['available']==['Stereo Out'] and plan['encoding']=='PCM_24'
             and plan['sample_rate']==48000 and plan['channels']==2,
             'Temporary queue view is only for the single Stereo Out workflow.')
    stem='QQD-'+secrets.token_hex(10)
    clone=src.with_name(stem+'.cpr')
    stage=folder/(stem+dest.suffix.lower())
    need(not os.path.lexists(stage) and not os.path.lexists(clone),'Choose a fresh workspace')
    # Never patch the project, rewrite a queue, or move its media. The clone is
    # a separate inode next to the source. Preserve it for diagnosis and recovery.
    j.update(method='native',dedicated=dedicated,state='launch_incomplete',clone=clone,stage=stage,cfg=cfg)
    with src.open('rb') as inp,clone.open('xb') as target:
        shutil.copyfileobj(inp,target,1024*1024)
    j['clone_stamp']=stamp(clone)
    need(digest(clone)==plan['source_sha256'],'Clone mismatch. No launch')
    check_plan(plan)
    import mixdown_view as view
    if temporary:
        j['queue_view']=view.begin()
    try:
        child=host.start(exe,clone)
    except Exception:
        if j.get('queue_view',{}).get('token'):
            view.restore(j['queue_view']['token'])
        raise
    if temporary:
        view.watch(child,j['queue_view'])
    j.update(state='launched',child=child,launched=time.monotonic())
    return dict(status(j),next='Wait for the isolated project. For manual confirmation use open_dialog. Never send both open_dialog and export.')


def _check_files(j,empty=True):
    check_plan(j['plan'])
    clone=j['clone']
    need(stamp(clone)==j['clone_stamp'] and digest(clone)==j['plan']['source_sha256'] and
         stamp(clone)==j['clone_stamp'],'Changed isolated CPR. Do not submit again.')
    stage=j['stage']
    need(local(str(stage),('.wav','.mp3'))==stage,'Staging folder changed')
    if empty:
        need(not os.path.lexists(stage),'Staged output already exists. No export.')


def _probe(j,*,dialog_only=False):
    need(_config(j.get('dedicated',False))==j['cfg'],'MIDI Remote adapter or port settings changed. No command sent.')
    meta=daw_mcp.handshake(j['cfg'])
    need(meta.get('mixdown_dialog_v1') is True and meta.get('active') and
         meta.get('app')=='Cubase' and str(meta.get('version')).startswith('14.'),
         'Updated Cubase 14 MIDI Remote mapping required')
    identity=dict(session=meta['session'],generation=meta['generation'])
    if 'binding' in j:
        need(identity==j['binding'],'Host session or project changed')
    q=bridge.exchange(j['cfg'],dict(action='mixdownProbe',**identity))
    need(q.get('stopped') is True and all(q.get(k)==v for k,v in identity.items()),
         'Stationary host not confirmed')
    clocks=q.get('clock')
    need(isinstance(clocks,dict),'Missing locator readback')
    if dialog_only:
        # A timecode label can be rounded to an entire frame. Display it to the
        # operator, but never turn it into a sample index or an automatic ticket.
        def visible(k):
            return (isinstance(clocks.get(k),list) and len(clocks[k])==2 and
                    all(isinstance(t,str) and 0<len(t.strip())<=96 for t in clocks[k]))
        need(any(visible('left'+s) and visible('right'+s) for s in ('','2')),
             'Missing locator labels')
        j.update(binding=identity,transport_display=clocks)
    else:
        pair=_match_range(clocks,j['plan'],j['saved_bus']['project_rate'])
        j.update(binding=identity,range_samples=pair)
    return dict(identity,nonce=q['nonce'],guard=q['guard'])


def _stage_plan(j):
    return dict(j['plan'],source=str(j['clone']),output=str(j['stage']),
                mtime_ns=j['clone_stamp'][3],isolated_pid=j['child'].pid,
                output_names=j['saved_bus']['available'])


def export(j,*,dialog_only=False):
    need(time.monotonic()-j['launched']<=600,'Launch review expired. Check the isolated project.')
    need(host.front_project(j),'Wait for the dedicated project window. No MIDI command sent.')
    _check_files(j)
    ticket=_probe(j,dialog_only=dialog_only)
    need(host.front_project(j),'Isolated project focus changed')
    # Consume before I/O. Even a timeout opening the dialog must not toggle it again.
    j.update(state='opening',opened=time.monotonic(),export_guard=ticket['guard'])
    try:
        r=bridge.exchange(j['cfg'],dict(action='mixdownDialog',**ticket))
        need(r.get('session')==ticket['session'] and r.get('requested')=='export_dialog',
             'Dialog command not acknowledged')
    except Exception as exc:
        j.update(state='dialog_unknown')
        raise ValueError('Dialog request uncertain. No export requested. Do not resend.') from exc
    if dialog_only:
        # Terminal for commands. Status/cancel remain available, never review,
        # export or collect. Manually exported files use offline verification.
        j.update(state='dialog_only')
        return status(j)
    # Modal dialog activation can lag the bridge receipt. Retrying a read is safe.
    return review(j)


def review(j):
    need(time.monotonic()-j['opened']<120,'Dialog review expired. No export.')
    host.isolated(j)
    plan=_stage_plan(j)
    snap=cubase_dialog.inspect_or_invoke(plan)
    if not snap.get('available'):
        return dict(status(j),reason=snap.get('reason','dialog_not_ready'),
                    next='No export. Check the isolated single-export preset and call review. Never run a queue.')
    need(snap.get('pid')==j['child'].pid,'Wrong Cubase instance')
    _check_files(j)
    receipt=_probe(j)
    need(receipt['guard']==j['export_guard'],'Selection, transport or locator revision changed')
    host.isolated(j)
    need(time.monotonic()-j['opened']<120,'Dialog review expired')
    # The native adapter re-reads the complete snapshot and invokes only that
    # same Export Audio button. Mark consumed before any possible actuation.
    j.update(state='invocation_unknown',submitted=time.monotonic(),dialog_hash=snap['fingerprint'])
    try:
        result=cubase_dialog.inspect_or_invoke(plan,snap)
    except Exception:
        result=dict(invocation='unknown')
    invocation=result.get('invocation','unknown')
    if invocation=='requested':
        j['state']='submitted'
    elif invocation=='none':
        j['state']='not_invoked'
    return dict(status(j),invocation=invocation,reason=result.get('reason'),
                next='Never resubmit. Use status and collect for this job only.')


def status(j):
    state=j['state']
    result=dict(state=state,method='native',isolated_project=str(j['clone']),staging_file=str(j['stage']),
                output=j['plan']['output'],file_verified=False,host_export_confirmed=False,
                headless=False,background_host_export=False,live_project_verified=False,
                queue_command_sent=False,transport_samples=j.get('range_samples'),
                host_pid=j['child'].pid if 'child' in j else None)
    if 'queue_view' in j:
        result['queue_view']=j['queue_view']
    if j.get('single'):
        result.update(command='Perform Audio Export',transport_display=j['transport_display'],
                      locator_samples_verified='range_samples' in j,host_output_present=True,
                      settings_source='operator_checks_with_window_change_detection',
                      host_command_acknowledged=state=='submitted' or j.get('command_ack',False))
        if state in ('single_open','single_reviewed'):
            return dict(result,export_requested=False,
                        review_deadline_seconds=max(0,120-(time.monotonic()-j['opened'])),
                        next='Confirm exact preview and directory, single Stereo Out, Locators, 48 kHz 24-bit interleaved WAV, no realtime, no post action, empty collapsed queue. Verify the exact filename and preview. Then review_single or cancel.' if state=='single_open' else 'Only after actual confirmation submit_single once with this review and all checks.')
    if state=='dialog_only':
        return dict(result,dialog_requested=True,invocation='none',export_requested=False,
                    locator_samples_verified=False,transport_display=j['transport_display'],
                    next='Check that the window appeared. Confirm project, range, single bus, queue and final path in Cubase. Export manually once and use mixdown.verify. Do not call review or export.')
    if state in ('verified_file','cancelled'):
        return dict(result,**j['result'])
    if state not in ('submitted','invocation_unknown'):
        return result
    path=j['stage']
    need(local(str(path),('.wav','.mp3'))==path,'Staging path changed')
    if not os.path.lexists(path):
        j.pop('last',None)
        return dict(result,file_state='waiting_for_file')
    current=stamp(path)
    now=time.monotonic()
    if j.get('last')!=current:
        j.update(last=current,since=now)
    return dict(result,file_state='empty' if not current[2] else 'writing' if now-j['since']<SETTLE
                else 'stable',bytes=current[2])


def _closed(path):
    # No process control. A valid length alone can occur before the writer closes.
    if sys.platform=='win32':
        import ctypes as c
        from ctypes import wintypes as w
        kernel=c.WinDLL('kernel32',use_last_error=True)
        op=kernel.CreateFileW
        op.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
        op.restype=w.HANDLE
        handle=op(str(path),0x80000000,0,None,3,0,None)
        if handle in (None,c.c_void_p(-1).value):return False
        kernel.CloseHandle(w.HANDLE(handle))
        return True
    if sys.platform=='darwin':
        import subprocess
        r=subprocess.run(['/usr/sbin/lsof','-t','--',str(path)],timeout=5,capture_output=True)
        return r.returncode==1 and not r.stdout and not r.stderr
    return False


def _idle(j):
    host.isolated(j)
    if j.get('single'):
        from mixdown_single import idle
        return idle(j)
    if host.front_project(j):
        return True
    ready=cubase_dialog.inspect_or_invoke(_stage_plan(j))
    return ready.get('available') is True and ready.get('pid')==j['child'].pid


def collect(j,wait,reference=None):
    from mixdown_audio import verify
    until=time.monotonic()+wait
    while True:
        state=status(j)
        if state.get('file_state')=='stable' and _closed(j['stage']) and _idle(j):
            break
        if time.monotonic()>=until:
            return dict(state,next='Still pending. Call collect later. Do not resubmit.')
        time.sleep(min(.5,max(0.,until-time.monotonic())))
    _check_files(j,False)
    last=j['last']
    if j.get('single'):
        from mixdown_single import completed
        completed(j)
    else:
        final_ticket=_probe(j)
        need(final_ticket['guard']==j['export_guard'],'Transport, selection or locators changed after submission')
    audio=verify(_stage_plan(j),reference,last)
    need(not audio['silent'],'Decoded stereo is silent. Staged file retained for review.')
    if reference:
        need(audio['comparison']['identical'],'PCM differs from the reference. Check the staged file.')
    if j.get('single'):
        from mixdown_single import _snapshot
        need(j['directory_before']==_snapshot(j),'Additional directory changes during decoding')
    dest=Path(j['plan']['output'])
    # Publish only complete, verified bytes. Link our private temporary file, not
    # Cubase's working file. Atomic no-replace also protects a late collision.
    with tempfile.TemporaryDirectory(prefix='.qqd-',dir=dest.parent) as temp:
        staged=Path(temp)/dest.name
        with j['stage'].open('rb') as inp,staged.open('xb') as target:
            shutil.copyfileobj(inp,target,1<<20)
        need(stamp(j['stage'])==last and digest(staged)==audio['sha256'] and _closed(j['stage']),
             'Writer or staged bytes changed. No delivery.')
        _check_files(j,False)
        host.isolated(j)
        need(stamp(j['stage'])==last and _closed(j['stage']),'Writer reopened. No delivery.')
        os.link(staged,dest)
        j['state']='publication_unconfirmed'
    need(digest(dest)==audio['sha256'],'Delivered file changed')
    audio.update(output=str(dest),host_export_confirmed=False,host_completion_evidence=[
        'isolated_single_button_requested','host_returned','writer_closed','decoded_expected_span'],
        export_origin='isolated_Cubase_14_window',saved_bus=j['saved_bus'],
        host_state_verified=False,live_limiter_verified=False)
    if j.get('single'):
        audio['host_completion_evidence'][0]=('single_midi_acknowledged' if j.get('command_ack')
                                              else 'single_midi_receipt_uncertain')
        audio.update(generation_changed_after_submission=j['binding']!=j['after_binding'],
                     guard_changed_after_submission=j['export_guard']!=j['after_guard'])
    j.update(state='verified_file',result=audio)
    return status(j)


def execute(j,q):
    act=q['action']
    need(q['plan_sha256']==j['fingerprint'],'Wrong preflight fingerprint')
    need(act=='submit_single' or not {'checks','review_sha256'}.intersection(q),'Unexpected review fields')
    need(act in ('check','launch') or not {'mixdown_directory','adapter'}.intersection(q),
         'Only check and launch accept an adapter or verified staging folder')
    temporary=q.get('temporary_queue_view',False)
    need(act in ('check','launch') or 'temporary_queue_view' not in q,
         'Queue view is only available before launch.')
    need('empty_queue_confirmed' not in q or (act=='launch' and temporary),
         'Only confirm a known empty queue during explicit launch.')
    need(not (act=='launch' and temporary) or q.get('empty_queue_confirmed') is True,
         'Confirm the queue is empty independently before requesting a temporary view.')
    if 'queue_view' in j:
        need(act in ('prepare_single','review_single','submit_single','collect'),
             'Temporary queue view requires the reviewed single export workflow.')
    dedicated=q.get('adapter')=='dedicated'
    if act!='collect':
        need('reference' not in q and 'wait_seconds' not in q,'Only collect accepts a wait or reference')
    if act=='check':
        need(j['state']=='awaiting_review' and time.monotonic()-j['created']<600 and
             'allow_isolated_launch' not in q,'Use a fresh preflight without launch permission')
        return check(j,dedicated,q.get('mixdown_directory'),temporary)
    if act=='launch':
        need(q.get('allow_isolated_launch') is True,'Explicit isolated launch required')
        need(j['state']=='awaiting_review' and time.monotonic()-j['created']<600,'Stale or submitted plan')
        return launch(j,q.get('mixdown_directory'),dedicated,temporary)
    need(j.get('method')=='native' and 'allow_isolated_launch' not in q,'Expected an isolated job')
    if act in ('prepare_single','review_single','submit_single'):
        import mixdown_single as single
        if act=='prepare_single':return single.prepare(j)
        if act=='review_single':return single.review(j)
        return single.submit(j,q)
    if act in ('open_dialog','export'):
        need(j['state']=='launched','Not ready, or already requested. Do not repeat.')
        return export(j,dialog_only=act=='open_dialog')
    if act=='review':
        need(j['state']=='opening','Review is allowed only before the first button request')
        return review(j)
    need(act=='collect' and (j['state']=='submitted' or
         (j.get('single') and j['state']=='invocation_unknown')),'No pending single command to collect')
    return collect(j,q.get('wait_seconds',0),q.get('reference'))
