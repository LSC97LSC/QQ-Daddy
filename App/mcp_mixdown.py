"""Cubase native mixdown handoff. No DAW polling, synthetic mix or output writes."""
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import stat
import struct
import time

from mcp_projects import PATH, TEXT, tool

START = ('For Cubase Stereo Out or full mixdown use cubase_mixdown_preflight. '
         'Native export requires the foreground Cubase dialog. Never start a queue. '
         'A preview, an operator report and a verified file are distinct. ')
RATE = dict(type='integer', enum=[44100,48000,88200,96000,176400,192000])
SECS = dict(type='number',minimum=0,maximum=864000)
HASH = dict(type='string',pattern='^[0-9a-fA-F]{64}$')
JOB = dict(type='string',pattern='^[a-f0-9]{32}$')
ENC = dict(type='string',enum=['PCM_16','PCM_24','FLOAT','MP3_320'])
SPEC = dict(source=PATH,source_sha256=HASH,output=PATH,bus=TEXT,
            state=dict(type='string',enum=['saved','live']),sample_rate=RATE,encoding=ENC,
            left_seconds=SECS,right_seconds=SECS,realtime=dict(type='boolean'))
REQUIRED = ['source','source_sha256','output','bus','state','sample_rate','encoding','realtime']
CONFIRM = ('project_and_state','single_output','locator_seconds','format_and_path',
           'queue_collapsed','export_audio_only','no_after_action','unique_name','realtime_mode')
CHECKLIST = dict(type='object',properties={k:dict(type='boolean',enum=[True]) for k in CONFIRM},
                 required=list(CONFIRM),additionalProperties=False)
TOOLS = {s['name']:s for s in [
    tool('cubase_mixdown_preflight','Read saved CPR identity and cycle locators. Use absolute paths, '
         'a fresh .wav or .mp3 name and explicit output bus. Live requires both precise seconds. '
         'Optional inspect_dialog reads only the active Cubase 14 export dialog on Windows or macOS. No export.',
         dict(**SPEC,inspect_dialog=dict(type='boolean')),REQUIRED),
    tool('cubase_mixdown_submit','After foreground review echo the exact plan and confirm all checks. '
         'operator arms file tracking only. invoke_button requires explicit authorization, a fresh '
         'inspect_dialog receipt and an unchanged accessible single-export dialog. Never retry blindly.',
         dict(job=JOB,plan_sha256=HASH,checks=CHECKLIST,method=dict(type='string',enum=['operator','invoke_button'])),
         ['job','plan_sha256','checks','method'],True),
    tool('cubase_mixdown_status','Observe only this session’s requested file. Empty, changing and stable '
         'are separate states. Stable does not mean export completed.',dict(job=JOB),['job']),
    tool('cubase_mixdown_cancel','Cancel this session’s pending handoff or stop tracking. '
         'Does not stop a Cubase export or alter a file or queue.',dict(job=JOB),['job'],True),
    tool('cubase_mixdown_verify','After host completion, stream-decode a stable tracked file. '
         'Optional reference is a trusted same-range WAV for sample-aligned difference. '
         'File evidence alone cannot verify routing, listening or unsaved state.',
         dict(job=JOB,host_finished=dict(type='boolean',enum=[True]),reference=PATH),['job','host_finished'])
]}
JOBS = {}
# Session-local state, bounded without timers or workers. Standard stdio dispatch is serial.
TTL = 4*3600
SETTLE = 2.0


def need(ok,msg):
    if not ok:
        raise ValueError(msg)


def validate(schema,x):
    import re
    t=schema['type']
    if t=='object':
        need(type(x) is dict,'Expected an object')
        need(set(schema.get('required',()))<=x.keys()<=schema['properties'].keys(),
             'Missing or unknown fields. Check the tool schema.')
        for k,v in x.items():
            validate(schema['properties'][k],v)
    elif t=='string':
        need(type(x) is str and x.strip()==x and 0<len(x)<=schema.get('maxLength',4096)
             and not any(ord(c)<32 for c in x),'Invalid text or path')
        if 'pattern' in schema:
            need(re.fullmatch(schema['pattern'],x),'Invalid identifier or SHA-256')
    elif t=='boolean':
        need(type(x) is bool,'Expected boolean')
    elif t=='integer':
        need(type(x) is int,'Expected integer')
    else:
        need(type(x) in (int,float) and 0<=x<=864000 and math.isfinite(x),'Invalid seconds')
    if 'enum' in schema:
        need(x in schema['enum'],'Invalid choice or unconfirmed check')


def local(s,ext):
    p=Path(s)
    need(p.is_absolute() and not s.startswith(('\\\\','//')) and p.suffix.lower() in ext,
         'Choose an absolute local path with the expected extension')
    need(':' not in s[len(p.drive):] and not p.is_symlink() and not p.is_reserved(),
         'Use a normal local file, without aliases')
    parent=p.parent.resolve(strict=True)
    need(parent.is_dir(),'Parent must be an existing directory')
    return parent/p.name


def stamp(p):
    s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and not getattr(s,'st_file_attributes',0)&0x400,
         'Expected a regular local file')
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns


def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for part in iter(lambda:f.read(1<<20),b''):
            h.update(part)
    return h.hexdigest()


def read_cycle(b):
    """Only accept the measured seconds-domain FAttributes layout."""
    def unique(tag):
        start=b.find(tag)
        return start>=0 and b.find(tag,start+1)<0
    def key(s):
        return struct.pack('>I',len(s)+1)+s+b'\0'
    out={}
    for side in ('Left','Right'):
        tag=key(('Cycle '+side).encode())
        start=tag+bytes.fromhex('0002000600000002')+key(b'Time')+b'\0\4'
        domain=key(b'Domain')+bytes.fromhex('0002000600000002')+key(b'Type')+b'\0\1'
        sep=key(b'Period')+b'\0\4'
        if not unique(tag) or b.find(start)<0:
            return dict(status='missing_or_ambiguous')
        pos=b.find(start)+len(start)
        if b[pos+8:pos+8+len(domain)]!=domain:
            return dict(status='unknown_domain')
        at=pos+8+len(domain)
        if b[at+8:at+8+len(sep)]!=sep or len(b)<at+16+len(sep):
            return dict(status='unknown_domain')
        kind=struct.unpack_from('>q',b,at)[0]
        period=struct.unpack_from('>d',b,at+8+len(sep))[0]
        if kind!=1 or period!=1:
            return dict(status='unsupported_time_domain',domain_type=kind)
        value=struct.unpack_from('>d',b,pos)[0]
        if not 0<=value<=864000:
            return dict(status='invalid_seconds')
        out[side.lower()+'_seconds']=value
    link=key(b'PunchToCycleLink')+bytes.fromhex('0002000600000003')+key(b'Value')+b'\0\1'
    pos=b.find(link)+len(link)
    val=struct.unpack_from('>q',b,pos)[0] if unique(link) and len(b)>=pos+8 else None
    return dict(out,status='seconds' if out['right_seconds']>out['left_seconds'] else 'empty_or_inverted',
                punch_to_cycle_link=bool(val) if val in (0,1) else None)


def project(a):
    import mmap
    from native_projects import read_header
    p=local(a['source'],('.cpr',))
    before=stamp(p)
    read_header(p)
    with p.open('rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as buf:
        h=hashlib.sha256(buf).hexdigest()
        need(h==a['source_sha256'].lower(),'Saved CPR changed. Repeat project_summary and preflight.')
        # mmap has no count(). Bound duplicate detection without copying the project.
        cycle=read_cycle(buf)
    need(before==stamp(p),'Project changed during preflight')
    return dict(source=str(p),source_sha256=h,mtime_ns=before[3],cycle=cycle)


def preflight(a):
    validate(TOOLS['cubase_mixdown_preflight']['inputSchema'],a)
    p=project(a)
    cyc=p['cycle']
    mp3=a['encoding']=='MP3_320'
    need(not mp3 or a['sample_rate'] in (44100,48000),'320 kbps MP3 requires 44100 or 48000 Hz')
    dest=local(a['output'],('.mp3',) if mp3 else ('.wav',))
    collision=os.path.lexists(dest)
    if collision:
        dest=dest.with_name(dest.stem+'-'+secrets.token_hex(5)+dest.suffix)
    need(not os.path.lexists(dest),'Name conflict. Choose another destination.')
    explicit='left_seconds' in a and 'right_seconds' in a
    need(('left_seconds' in a)==('right_seconds' in a),'Supply both endpoints')
    plan=dict(p,output=str(dest),bus=a['bus'],state=a['state'],sample_rate=a['sample_rate'],
              encoding=a['encoding'],realtime=a['realtime'],channels=2,selection='single_output',
              range_mode='locators',after_export='nothing',existing_name_changed=collision)
    if a['state']=='live':
        need(explicit,'Live changes require precise current locator seconds. Do not use rounded frames.')
        source=a
    else:
        if cyc['status']!='seconds':
            return dict(ready=False,reason='Review the saved locator range in Cubase',plan=plan)
        if explicit:
            need(all(abs(a[k]-cyc[k])<1e-9 for k in ('left_seconds','right_seconds')),
                 'Supplied range contradicts saved locators')
        source=cyc
    left,right=source['left_seconds'],source['right_seconds']
    need(0<right-left<=86400,'Empty, inverted or over 24 h locator interval')
    plan.update(left_seconds=left,right_seconds=right,seconds=right-left)
    return dict(ready=True,plan=plan,host_ready=False,source_of_range='operator_live' if a['state']=='live' else 'saved_CPR',
                live_project_verified=False,unsaved_changes='unknown',bus_verified=False,queue='unknown',
                checks_required=list(CONFIRM),background_host_export=False,
                next='Confirm active project, mix state and exact range in Cubase. Single output, Locators, collapse queue. No Start Queue Export.')


def dialog(plan,expected=None):
    from cubase_dialog import inspect_or_invoke
    return inspect_or_invoke(plan,expected)


def check_plan(plan,require_empty=True):
    src=Path(plan['source'])
    before=stamp(src)
    need(before[3]==plan['mtime_ns'] and digest(src)==plan['source_sha256'] and before==stamp(src),
         'Saved project changed. Repeat preflight.')
    p=local(plan['output'],('.wav','.mp3'))
    need(str(p)==plan['output'],'Output directory changed')
    if require_empty:
        need(not os.path.lexists(p),'Output appeared since preflight. Never overwrite or resubmit.')


def status(j):
    s=j['state']
    if s in ('awaiting_review','cancelled','verified_file','expired'):
        return dict(state=s,**j.get('result',{}))
    p=local(j['plan']['output'],('.wav','.mp3'))
    need(str(p)==j['plan']['output'],'Output directory changed')
    if not os.path.lexists(p):
        j.pop('last',None)
        return dict(state='waiting_for_file')
    now=time.monotonic()
    current=stamp(p)
    if j.get('last')!=current:
        j.update(last=current,since=now)
    return dict(state='empty' if not current[2] else 'writing' if now-j['since']<SETTLE else 'stable',
                bytes=current[2],file_verified=False)


def invoke(name,a):
    validate(TOOLS[name]['inputSchema'],a)
    now=time.monotonic()
    for k,j in list(JOBS.items()):
        if now-j['created']>TTL:
            del JOBS[k]
    if name=='cubase_mixdown_preflight':
        r=preflight(a)
        if not r['ready']:
            return r
        if len(JOBS)>=32:
            done=next((k for k,j in JOBS.items() if j['state'] in ('verified_file','cancelled')),None)
            if done:
                del JOBS[done]
        need(len(JOBS)<32,'Too many recent mixdowns. Start a fresh session.')
        plan=r['plan']
        key=secrets.token_hex(16)
        d=dialog(plan) if a.get('inspect_dialog') else dict(available=False,reason='not_requested')
        fingerprint=hashlib.sha256(json.dumps([key,plan,d],sort_keys=True).encode()).hexdigest()
        JOBS[key]=dict(plan=plan,created=now,state='awaiting_review',fingerprint=fingerprint,dialog=d)
        return dict(r,job=key,plan_sha256=fingerprint,dialog=d)
    j=JOBS.get(a['job'])
    need(j is not None,'Unknown, expired or different-session job')
    if name=='cubase_mixdown_cancel':
        need(j['state'] not in ('verified_file','cancelled'),'Already finished')
        j.update(state='cancelled',result=dict(host_cancelled=False,file_modified=False,
                 next='If Cubase is exporting, check the project and cancel the single export in Cubase.'))
        return status(j)
    if name=='cubase_mixdown_status':
        return status(j)
    plan=j['plan']
    if name=='cubase_mixdown_submit':
        need(j['state']=='awaiting_review' and a['plan_sha256']==j['fingerprint'],'Stale or already submitted')
        need(now-j['created']<=600,'Review expired. Repeat preflight.')
        check_plan(plan)
        need(not any(x is not j and x['plan']['output']==plan['output'] and x['state']=='tracking' for x in JOBS.values()),
             'Output already tracked')
        button=a['method']=='invoke_button'
        if button:
            need(j['dialog'].get('available') and now-j['created']<=60,'No fresh verified foreground dialog')
        j.update(state='tracking',method=a['method'])
        receipt=dict(job=a['job'],state='tracking',file_verified=False,host_export_confirmed=False,
                     operator_reviewed=True,method=a['method'],output=plan['output'])
        if button:
            try:
                result=dialog(plan,j['dialog'])
            except Exception:
                result=dict(invocation='unknown')
            receipt['invocation']=result.get('invocation','unknown')
            if result.get('reason'):
                receipt['reason']=result['reason']
            receipt['next']='Check Cubase progress. Never retry an uncertain invocation.'
        else:
            receipt.update(invocation='none',next='Operator must click Export Audio once in the reviewed Cubase dialog.')
        return receipt
    need(j['state']=='tracking','Expected a submitted job')
    need(status(j)['state']=='stable','File is missing, empty or changing. Check status again later.')
    check_plan(plan,False)
    from mixdown_audio import verify
    result=verify(plan,a.get('reference'),j['last'])
    check_plan(plan,False)
    j.update(state='verified_file',result=result)
    return status(j)


def offline(q):
    args={k:v for k,v in q.items() if k!='op'}
    if q['op']=='mixdown.preflight':
        need('inspect_dialog' not in args,'CLI preflight never contacts the host')
        return preflight(args)
    from mixdown_audio import verify
    props={k:SPEC[k] for k in ('output','encoding','sample_rate','left_seconds','right_seconds')}
    validate(dict(type='object',properties=dict(**props,reference=PATH),required=list(props)),args)
    return verify(args,args.get('reference'))


def response(request):
    params=request['params']
    try:
        body=invoke(params['name'],params.get('arguments',{}))
        result=dict(structuredContent=body,content=[dict(type='text',text=json.dumps(body,ensure_ascii=False,allow_nan=False))])
    except Exception as e:
        result=dict(isError=True,content=[dict(type='text',text=str(e)[:420])])
    return dict(jsonrpc='2.0',id=request['id'],result=result)

