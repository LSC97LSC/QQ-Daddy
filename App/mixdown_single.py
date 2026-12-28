"""Bound, opt-in single export. Transport and bus discovery do not prove dialog settings."""
import hashlib
import os
from pathlib import Path
import time

import cubase_instance as host
import mixdown_window
import mixdown_native as native
from mcp_mixdown import need, stamp, SINGLE_CONFIRM as CHECKS

STATES=('single_open','single_reviewed')



def folder(j):
    # Do not guess the working folder from the copied CPR. Cubase follows the
    # directory object immediately before PPool, not the file inside the pool.
    raw=j['saved_bus'].get('mixdown_directory')
    need(raw,'Missing native working directory. Use a manual single export.')
    p=Path(raw)
    need(p.is_absolute() and not str(p).startswith(('\\\\','//')) and
         p.name=='Mixdown' and p.is_dir() and p.resolve(strict=True)==p,
         'Check the real project Mixdown folder before launch.')
    return p


def _snapshot(j):
    directory=folder(j)
    need(j['stage'].parent==directory and j['stage'].name==j['clone'].stem+'.wav',
         'Incorrect staging name or working directory')
    s=directory.stat()
    # No reading existing audio. Detect extra names and replaced, modified or removed files.
    with os.scandir(directory) as it:
        rows={}
        for e in it:
            if e.name==j['stage'].name:continue
            need(len(rows)<4096,'Too many directory entries for an isolated export')
            t=e.stat(follow_symlinks=False)
            rows[e.name]=(t.st_dev,t.st_ino,t.st_size,t.st_mtime_ns,t.st_ctime_ns)
    return hashlib.sha256(repr((s.st_dev,s.st_ino,sorted(rows.items()))).encode()).hexdigest()


def _probe(j,after=False):
    need(native._config(j.get('dedicated',False))==j['cfg'],'The MIDI adapter or ports changed.')
    meta=native.daw_mcp.handshake(j['cfg'])
    need(meta.get('active') is True and meta.get('mixdown_single_v1') is True and
         meta.get('app')=='Cubase' and str(meta.get('version')).startswith('14.'),
         'This controller does not offer the dedicated Cubase 14 single command.')
    ident={key:meta[key] for key in ('session','generation')}
    if 'binding' in j:
        need(j['binding']['session']==ident['session'] and (after or j['binding']==ident),
             'Host or generation changed. Do not submit again.')
    q=native.bridge.exchange(j['cfg'],dict(action='mixdownProbe',**ident))
    need(all(q.get(k)==v for k,v in ident.items()) and q.get('stopped') is True and
         q.get('single') is True,'Stopped single-export session not confirmed')
    need(q.get('outputs')==[dict(name='Stereo Out',slot=0)],'Unverified or multiple output channels')
    clocks=q.get('clock')
    need(isinstance(clocks,dict) and any(all(isinstance(clocks.get(k),list) and len(clocks[k])==2
        and all(type(x) is str and 0<len(x.strip())<=96 for x in clocks[k]) for k in ('left'+suffix,'right'+suffix)) for suffix in ('','2')),
        'Incomplete locator labels')
    if 'binding' not in j:
        if any(isinstance(v,list) and len(v)==2 and str(v[1]).strip().casefold() in
               ('sample','samples','采样','采样点','样本','采样数') for v in clocks.values()):
            j['range_samples']=native._match_range(clocks,j['plan'],j['saved_bus']['project_rate'])
        j.update(binding=ident,transport_display=clocks,export_guard=q['guard'])
    else:
        need(clocks==j['transport_display'],'The visible locator values changed.')
        if not after:
            need(j['export_guard']==q['guard'],'The selection, transport or locators changed.')
        else:
            j['after_binding']=ident
            j['after_guard']=q['guard']
    return dict(ident,nonce=q['nonce'],guard=q['guard'])


def prepare(j):
    need(j['state']=='launched' and 0<=time.monotonic()-j['launched']<=600,
         'Expected a fresh dedicated launch. No repeat.')
    p=j['plan']
    need(not j['blockers'] and p['bus']=='Stereo Out' and p['state']=='saved' and
         j['saved_bus']['available']==['Stereo Out'] and not p['realtime'] and
         p['encoding']=='PCM_24' and p['sample_rate']==48000 and p['channels']==2,
         'Single command requires a sole Stereo Out and offline 48 kHz/24-bit stereo WAV.')
    need(host.front_project(j),'Wait for the dedicated project in front.')
    native._check_files(j)
    before=_snapshot(j)
    ticket=_probe(j)
    need(host.front_project(j),'Project focus changed')
    j.update(state='dialog_unknown',single=True,opened=time.monotonic(),directory_before=before)
    cmd=dict(action='mixdownDialog',single=True,plan=j['fingerprint'],bus=p['bus'],**ticket)
    try:
        r=native.bridge.exchange(j['cfg'],cmd)
        need(r.get('session')==ticket['session'] and r.get('requested')=='export_dialog' and
             cmd.get('id') and r.get('single_dialog')==cmd['id'],'Wrong dialog response')
    except Exception as exc:
        raise ValueError('Dialog opening uncertain. No export requested. Do not resend.') from exc
    j.update(state='single_open',single_id=cmd['id'])
    return native.status(j)


def inspect(j):
    need(j['state'] in STATES and 0<=time.monotonic()-j['opened']<120,
         'No pending single dialog or review expired.')
    host.isolated(j)
    snap=mixdown_window.inspect(native._stage_plan(j))
    need(snap['pid']==j['child'].pid,'Wrong process')
    return snap


def review(j):
    # Read-only. A new review supersedes any previous challenge.
    need(j['state'] in STATES,'No pending single dialog.')
    j['state']='single_open'
    j.pop('review_token',None)
    native._check_files(j)
    need(_snapshot(j)==j['directory_before'],'Mixdown folder changed')
    snap=inspect(j)
    _probe(j)
    need(snap==inspect(j),'Dialog changing. Inspect the settings again.')
    token=hashlib.sha256((j['fingerprint']+j['single_id']+snap['fingerprint']+
                          str(time.monotonic_ns())).encode()).hexdigest()
    j.update(state='single_reviewed',reviewed_at=time.monotonic(),review_token=token,snapshot=snap)
    return dict(native.status(j),review_sha256=token,checks_required=list(CHECKS),
                check_scope=snap['scope'],automatic_settings_readback=snap.get('available') is True,
                matched_controls=snap.get('preset'),name_field_verified=snap.get('active_name_checked',False),
                queue_collapsed_observed=snap.get('queue_collapsed'),queue_verified_by_host=False,
                review_valid_seconds=max(0,min(45,int(120-(time.monotonic()-j['opened'])))))


def submit(j,q):
    need(j['state']=='single_reviewed' and j.get('review_token')==q.get('review_sha256') and
         q.get('checks')==dict.fromkeys(CHECKS,True),'Missing exact single review and all confirmations.')
    # Do not re-use a challenge after disarming, a changed window or any failed probe.
    token=j.pop('review_token')
    j['state']='single_open'
    need(0<=time.monotonic()-j['reviewed_at']<45,'Review expired.')
    native._check_files(j)
    need(inspect(j)==j['snapshot'],'Dialog changed after review.')
    need(j['directory_before']==_snapshot(j),'Mixdown directory changed.')
    ticket=_probe(j)
    need(not os.path.lexists(j['stage']) and not os.path.lexists(j['plan']['output'])
         and stamp(j['clone'])==j['clone_stamp'] and
         stamp(Path(j['plan']['source']))[3]==j['plan']['mtime_ns'],'Files changed immediately before the command.')
    need(inspect(j)==j['snapshot'] and time.monotonic()-j['reviewed_at']<45 and
         not os.path.lexists(j['stage']) and not os.path.lexists(j['plan']['output']),
         'Window changed or confirmation expired.')
    cmd=dict(action='mixdownSingle',**ticket,dialog=j['single_id'],plan=j['fingerprint'],
             bus=j['plan']['bus'],review=token)
    j.update(state='invocation_unknown',submitted=time.monotonic())
    try:
        r=native.bridge.exchange(j['cfg'],cmd)
        if (r.get('session')==ticket['session'] and r.get('dialog')==j['single_id'] and
            r.get('requested')=='single_export'):
            j.update(state='submitted',command_ack=True)
    except Exception:
        pass  # A blocking host can finish after the MIDI timeout. Never retry.
    return dict(native.status(j),next='Check status and collect this job only. Never resend.')


def idle(j):
    if host.front_project(j):return True
    try:
        # Cubase repaints the buttons and list when it returns from rendering.
        # Never relax the pre-command comparison. For completion check only
        # the original, enabled foreground dialog and its owner, then verify
        # the unique file, session, clock and closed writer independently.
        actual=mixdown_window.inspect(native._stage_plan(j))
        before=j['snapshot']
        if actual.get('scope')!='foreground_local_change_check':
            return actual==before
        return all(actual[k]==before[k] for k in ('pid','window','width','height','scope'))
    except (ValueError,OSError):
        return False


def completed(j):
    need(_snapshot(j)==j['directory_before'],'Mixdown directory changed. Inspect files manually.')
    need(j['stage'].stat().st_nlink==1,'Staged name is a link. Do not publish.')
    _probe(j,after=True)
    need(idle(j),'Wait for the original project or the reviewed dialog.')
