"""On-demand adapter for Qing Audio's own, explicitly shared native history.
No helper process at import, no DAW startup, audio processing, GUI or automatic replay.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from mcp_projects import tool
import mcp_display


def enum(*values):
    return dict(type='string', enum=list(values))


def integer(low, high):
    return dict(type='integer', minimum=low, maximum=high)


DIRECT = ('chainscope', 'super', 'db5035')
PROVIDERS = (*DIRECT, 'bridge', 'live')
ID = dict(type='string', pattern='^[0-9a-f]{32}$', description='Exact full instance ID from plugin_history_list.')
TEXT = dict(type='string', minLength=1, maxLength=512)
HANDLE = dict(type='string', minLength=1, maxLength=128, description='Exact handle from the same instance.')
ADDR = dict(provider=enum(*DIRECT), instance=ID)
BUS = dict(type='string', pattern='^[a-z][a-z0-9_]{0,31}$')
SPAN = dict(type='number', minimum=0, maximum=86400)
POINTS = integer(1, 2048)
GUIDE = {
    'chainscope': 'QQ ChainScope 插件护士：齿轮 → Agent MCP ON。核对轨道与 A/B/C/D。B/C/D 先读已保留的 display，A 请用 identify 或 meters。',
    'super': 'QQ Super Compression 单段版：点顶部 AGENT，核对六位编号，先查已有历史。旧版关窗或 ECO 可能暂停显示，缺数据时不要自动唤醒。',
    'db5035': 'DB-5035：Help → AGENT READ，核对八位编号。先 inspect。已有冻结记录用 capture 编号读取；新采集从请求后开始。',
    'bridge': 'QQ Host Bridge：在已使用的机架启用本机自动只读。用 bridge 编号查询 plugin_history_rack，再带回同一槽位的完整绑定。',
    'live': 'QQ Host Live：设置 → 本机只读。用已确认的 channel 查询 plugin_history_rack，再带回 rackId 及目标槽位绑定。',
}
START = ('For native Qing Audio graph/history data use plugin_history_list first, then plugin_history_read '
         'or plugin_history_rack. Use plugin_display intent=effect for independent saved audio only, or history for actual data. Never substitute a screenshot for missing measurements. ')
TOOLS = {x['name']:x for x in [
    tool('plugin_history_list', 'First step for QQ ChainScope (插件护士), QQ Super Compression (单段), DB-5035 and QQ Host. '
         'Find shared instances and setup hints. Omit provider for all. No launch, access change, playback or screenshot. '
         'Verify the full instance against the intended track or displayed ID. Never guess from a name.',
         dict(provider=enum(*PROVIDERS)), []),
    tool('plugin_history_read', 'Read existing native data. ChainScope B/C/D display: waveform and spectrum, optional points, bus, kind. '
         'Use section=identify or meters for A. Super: retained display or from_ago to to_ago in seconds (0 to 2 for last 2 s), '
         'metric=display or sparse loudness. DB: inspect when capture omitted, frozen history with capture, or one 32-block page with offset. '
         'Check origin, status and coverage. Missing data is unknown. Do not use this for a saved project.',
         dict(**ADDR, section=enum('identify','display','meters'), points=POINTS, bus=BUS, kind=enum('waveform','spectrum'),
              metric=enum('display','loudness'), from_ago=SPAN, to_ago=SPAN, capture=HANDLE, offset=integer(0,8191)), list(ADDR)),
    tool('plugin_history_rack', 'QQ Host read-only. Bridge: supply bridge to list a rack, then add rack, slot, binding, instance. '
         'Live: supply channel to measure, then add rackId and optionally the entire slot tuple. Preserve binding values exactly. '
         'Use display only when status=ready. Public meters and bridge output are separate from native history.',
         dict(provider=enum('bridge','live'),bridge=TEXT,channel=integer(0,25),rack=enum('main','sc'),
              rackId=TEXT,slot=integer(0,1000000),instance=TEXT,binding=TEXT),['provider']),
    tool('plugin_history_capture', 'Only on request. Create a temporary measurement from subsequent incoming audio. '
         'ChainScope: provide buses, 50–4000 ms, replaces prior window. DB: 1–10000 ms, arms capture. '
         'Does not start playback. Save the returned window or capture. Never retry automatically.',
         dict(provider=enum('chainscope','db5035'),instance=ID,duration_ms=integer(1,10000),
              buses=dict(type='array',items=BUS,minItems=1,maxItems=11,uniqueItems=True)),['provider','instance','duration_ms'],True),
    tool('plugin_history_window','Reanalyse an existing ChainScope window on its sample-frame clock. '
         'spectrum_history uses slices. Use a captured bus. No raw audio or playback. Window expires after 90 s.',
         dict(instance=ID,window=HANDLE,bus=BUS,kind=enum('levels','waveform','spectrum','spectrum_history','phase'),
              start=integer(0,1535999),count=integer(1,1536000),channel=enum('L','R','M','S'),
              reference=BUS,points=POINTS,slices=integer(1,64),fft_size=integer(64,32768)),
         ['instance','window','bus','kind']),
    tool('plugin_history_freeze','End your own DB-5035 capture, then plugin_history_read with its capture ID. '
         'Does not pause the DAW.',dict(instance=ID,capture=HANDLE),['instance','capture'],True),
    tool('plugin_history_pin','QQ Super Compression only. Save one reference on an already frozen display. '
         'Replaces prior reference for this instance. Expires after 120 s. Does not change audio.',
         dict(instance=ID),['instance'],True),
    tool('plugin_history_compare','QQ Super Compression only. Compare a pinned reference on the same frozen input after authorised edits. '
         'This is a recalculation. Replay separately to verify actual sound.',dict(instance=ID,reference=HANDLE),['instance','reference']),
    tool('plugin_history_release','Release only this session’s temporary measurement. Use the original provider, instance and '
         'window (ChainScope), reference (Super) or capture (DB). Does not revoke access.',
         dict(**ADDR,window=HANDLE,reference=HANDLE,capture=HANDLE),list(ADDR),True),
]}
for _key in ('plugin_history_capture','plugin_history_pin','plugin_history_freeze','plugin_history_release'):
    TOOLS[_key]['annotations']['destructiveHint'] = True


TOOLS['plugin_display']=mcp_display.schema(TOOLS)


class Unavailable(ValueError):
    def __init__(self,status,reason=None,discovered=None):
        self.availability=mcp_display.availability(status,reason,discovered=discovered)
        super().__init__(self.availability['status'])


def _path(provider):
    if sys.platform=='win32':
        root=Path('C:/Program Files/Common Files/VST3')
        if provider=='chainscope':
            return root/'QQ-A-Send-ChainScope.vst3/Contents/Resources/QQChainScopeAgent.exe'
        if provider=='super':
            return root/'QQ Super Compression.vst3/Contents/Resources/QQSCDisplayAgent.exe'
        if provider=='db5035':
            return root/'DB-5035 Qing Compressor.vst3/Contents/Resources/db5035_agent.py'
        return root/'QQ Host/QQ Host.exe'
    if sys.platform=='darwin':
        return _mac_path(provider,Path('/Library'),Path('/Applications'))
    raise Unavailable('platform_unverified')


def _mac_path(provider,library,apps):
    # Deliberately never invoke QQ Host.app/Contents/MacOS/QQ Host itself.
    # 1.5.22 only handles --agent-readonly on Windows; launching it would open a rack.
    if provider in ('bridge','live'):
        helper=apps/'QQ Host.app/Contents/Helpers/QQHostReadAgent'
        if helper.is_file() and not helper.is_symlink() and os.access(helper,os.X_OK):
            return helper
        raise Unavailable('host_readonly_helper_missing')
    if provider=='super':
        candidates=[library/'Application Support/Qing Audio/QQ Super Compression/QQSCDisplayAgent']
    elif provider in DIRECT:
        plug='QQ-A-Send-ChainScope' if provider=='chainscope' else 'DB-5035 Qing Compressor'
        helper='Helpers/QQChainScopeAgent' if provider=='chainscope' else 'Resources/db5035_agent.py'
        candidates=[library/'Audio/Plug-Ins'/fmt/(plug+'.'+bundle)/'Contents'/helper
                    for fmt,bundle in [('VST3','vst3'),('Components','component')]]
    else:
        raise Unavailable('unknown_provider')
    for p in candidates:
        if p.is_file() and not p.is_symlink() and (provider=='db5035' or os.access(p,os.X_OK)):
            return p
    raise Unavailable('helper_missing')


def _check(value, rule, field):
    kind=rule['type']
    if kind=='string':
        valid=(type(value) is str and rule.get('minLength',1)<=len(value)<=rule.get('maxLength',512)
               and not any(ord(c)<32 for c in value)
               and ('pattern' not in rule or re.fullmatch(rule['pattern'],value))
               and ('enum' not in rule or value in rule['enum']))
    elif kind=='array':
        valid=type(value) is list and rule['minItems']<=len(value)<=rule['maxItems']
        if valid:
            for item in value:
                _check(item,rule['items'],field)
            valid=len(set(value))==len(value)
    else:
        valid=(type(value) in ((int,) if kind=='integer' else (int,float))
               and rule['minimum']<=value<=rule['maximum'] and math.isfinite(value))
    if not valid:
        raise ValueError('Invalid '+field+'. Check plugin_history_list and tool schema.')


def _fields(args, required, allowed=()):
    missing=set(required)-args.keys()
    extra=args.keys()-set(required)-set(allowed)
    if missing or extra:
        raise ValueError('Missing fields '+str(sorted(missing))+', unexpected fields '+str(sorted(extra)))


def _clean(item):
    # Never return session secrets, connection details or unrelated guide blobs.
    if isinstance(item,dict):
        return {k:_clean(v) for k,v in item.items() if k.casefold() not in
                {'token','port','secret','credential','greeting','authorization','guide','read_guide'}}
    if isinstance(item,list):
        return [_clean(v) for v in item]
    return item


def _host_error(message):
    text=str(message).lower()
    if 'not running' in text:
        return 'not_running'
    if any(s in text for s in ('disabled','not enabled','permission','authoris','authoriz')):
        return 'access_disabled_or_unavailable'
    if any(s in text for s in ('changed','reloaded','slot','replaced','refresh','again')):
        return 'stale_binding_refresh_rack'
    return 'request_refused'


def _rpc(path, provider, operation, arguments):
    mode='--agent-readonly' if provider in ('bridge','live') else '--mcp'
    msgs=[dict(jsonrpc='2.0',id=1,method='initialize',params=dict(protocolVersion='2025-06-18',
               clientInfo=dict(name='QQ Daddy',version='1'),capabilities={})),
          dict(jsonrpc='2.0',method='notifications/initialized'),
          dict(jsonrpc='2.0',id=2,method='tools/call',params=dict(name=operation,arguments=arguments))]
    raw=''.join(json.dumps(r,allow_nan=False)+'\n' for r in msgs).encode('utf8')
    try:
        p=subprocess.run([str(path),mode],input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                         timeout=12,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired:
        raise Unavailable('helper_timeout') from None
    if p.returncode or len(p.stdout)>8*1024*1024:
        raise Unavailable('helper_failed')
    messages=[json.loads(line) for line in p.stdout.decode('utf-8-sig').splitlines() if line.strip()]
    answers=[x for x in messages if x.get('id')==2 and x.get('jsonrpc')=='2.0']
    if len(answers)!=1 or 'result' not in answers[0]:
        raise Unavailable('helper_protocol_mismatch')
    result=answers[0]['result']
    data=result.get('structuredContent')
    if not isinstance(data,dict):
        raw=result['content'][0]['text']
        try:
            data=json.loads(raw)
        except ValueError:
            if provider in ('bridge','live'):
                raise Unavailable(_host_error(raw)) from None
            raise Unavailable('request_refused') from None
    if not isinstance(data,dict):
        raise Unavailable('unexpected_reply')
    if data.get('authorized') is False:
        raise Unavailable('denied')
    if result.get('isError') or 'error' in data:
        status=data.get('status','')
        if not isinstance(status,str) or not re.fullmatch('[a-z_]{2,60}',status) or status=='ok':
            status=_host_error(data.get('error','')) if provider in ('bridge','live') else 'request_refused'
        # A helper can return an error for a recycled instance. Never replay on an identity mismatch.
        if 'instance' in arguments and 'instance' in data and arguments['instance']!=data['instance']:
            raise Unavailable('instance_changed')
        exc=Unavailable(status,data.get('reasonCode'),True if data.get('instance') else None)
        if (provider=='chainscope' and operation=='chainscope_inspect' and
                data.get('instance')==arguments.get('instance') and status in ('no_display','hidden','unsupported_role')):
            exc.availability=mcp_display.retained_window(exc.availability,data.get('display_v1'))
        raise exc
    return data


# The installed DB-5035 client is pure Python. Use exactly the reviewed upstream
# resource, including its discovery, authentication and paging implementation.
# Never import an arbitrary script from a user path or execute a changed file.
DB_CLIENT_SHA256='a84ca2176f79506149e8cf352d6a56eb5defb3ce0d07c468d9bf136011827a76'


def _db(path, command):
    with path.open('rb') as f:
        code=f.read(65536)
    if hashlib.sha256(code).hexdigest()!=DB_CLIENT_SHA256:
        raise Unavailable('db_client_version_unverified')
    namespace={'__file__':str(path),'__name__':'db5035_agent'}
    exec(compile(code,str(path),'exec'),namespace)
    return namespace['execute'](command)


def _query(provider, operation, args):
    path=_path(provider)
    if not path.is_file():
        raise Unavailable('helper_missing')
    if provider=='db5035':
        data=_db(path,[operation,*map(str,args)])
    else:
        data=_rpc(path,provider,operation,args)
    if not isinstance(data,dict):
        raise Unavailable('unexpected_reply')
    data=_clean(data)
    status=data.get('status')
    if provider in DIRECT and operation not in ('list','qqsc_list','chainscope_list'):
        instance=args[0] if provider=='db5035' else args['instance']
        if data.get('instance',instance)!=instance:
            raise Unavailable('instance_changed')
    if provider in DIRECT and data.get('authorized') is False:
        raise Unavailable('denied')
    if provider in DIRECT and operation not in ('list','qqsc_list','chainscope_list') and status=='no_instances':
        raise Unavailable('no_instances')
    if provider in DIRECT and status and status not in ('ok','armed','released','ready','no_instances'):
        raise Unavailable(mcp_display.status_id(status,'unexpected_reply'),data.get('reasonCode'),
                          True if data.get('instance') else None)
    return data


def _list(provider):
    op=dict(chainscope='chainscope_list',super='qqsc_list',db5035='list',
            bridge='list_bridges',live='live_get_status')[provider]
    try:
        data=_query(provider,op,[] if provider=='db5035' else {})
        key='bridges' if provider=='bridge' else 'instances'
        if provider!='live' and not isinstance(data.get(key),list):
            raise Unavailable('unexpected_reply')
        status='available' if provider=='live' or data[key] else 'no_instances'
        return dict(provider=provider,status=status,setup=GUIDE[provider],data=data,
                    availability=mcp_display.availability(status))
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,RecursionError) as e:
        status=str(e) if isinstance(e,Unavailable) else 'helper_failed'
        setup=GUIDE[provider]
        if status=='host_readonly_helper_missing':
            setup='当前 Mac 机架没有可用的只读助手。不会启动 QQ Host。请分别核对插件自身的共享实例，不能由同名推断插槽绑定。'
        return dict(provider=provider,status=status,setup=setup,
                    availability=e.availability if isinstance(e,Unavailable) else mcp_display.availability(status))


# Only this stdio session may freeze/release the references it created. Reads
# of an existing user-owned window remain possible. No background polling.
_owned={}
_REF=dict(chainscope='window',super='reference',db5035='capture')


def _rack(p,a):
    triplet=('slot','binding','instance')
    if p=='bridge':
        if set(a)=={'bridge'}:
            return 'bridge_rack'
        _fields(a,('bridge','rack',*triplet))
        return 'bridge_display'
    if set(a)=={'channel'}:
        return 'live_measure_channel'
    _fields(a,('channel','rackId',*(triplet if a.keys() & set(triplet) else ())))
    return 'live_display'


def _read(p,a):
    if p=='chainscope':
        _fields(a,['instance'],('section','points','bus','kind'))
        if a.setdefault('section','display')!='display':
            _fields(a,['instance','section'])
        return 'chainscope_inspect',a
    if p=='super':
        _fields(a,['instance'],('metric','from_ago','to_ago'))
        if 'to_ago' in a:
            start,end=a.pop('from_ago',0),a.pop('to_ago')
            if end<=start:
                raise ValueError('Use 0 <= from_ago < to_ago, in seconds.')
            return 'qqsc_history',dict(a,unit='secondsAgo',to=end,**{'from':start})
        _fields(a,['instance'],['metric'])
        if a.pop('metric','display')=='loudness':
            return 'qqsc_loudness',a
        return 'qqsc_display',dict(a,action='read')
    _fields(a,['instance'],('capture','offset'))
    if 'offset' in a:
        _fields(a,['instance','capture','offset'])
        return 'read',[a['instance'],a['capture'],a['offset']]
    if 'capture' in a:
        return 'history',[a['instance'],a['capture']]
    return 'inspect',[a['instance']]


def invoke(name,args):
    schema=TOOLS[name]['inputSchema']
    _fields(args,schema['required'],schema['properties'])
    for key,value in args.items():
        _check(value,schema['properties'][key],key)
    a=dict(args)
    action=name[len('plugin_history_'):]
    if action=='list':
        return dict(providers=[_list(p) for p in ([a['provider']] if a else PROVIDERS)],
                    next='Check status and exact full instance. No instances means none shared or available. Never guess a track, start playback or substitute a screen capture.')
    p=a.pop('provider',None) or {'pin':'super','compare':'super','freeze':'db5035','window':'chainscope'}[action]
    ref=_REF.get(p)
    target=(p,a.get('instance'))
    now=time.monotonic()
    for key,(_,expiry) in list(_owned.items()):
        if expiry<=now:
            del _owned[key]
    if action in ('pin','capture') and target not in _owned and len(_owned)>=32:
        raise ValueError('Release an earlier measurement before creating another.')
    if action in ('freeze','release'):
        _fields(a,['instance',ref])
        if _owned.get(target,(None,))[0]!=a[ref]:
            raise ValueError('Use only this session’s own current measurement handle and matching instance.')
    if action=='rack':
        op,q=_rack(p,a),a
    elif action=='read':
        op,q=_read(p,a)
    elif action=='capture':
        if p=='db5035':
            _fields(a,['instance','duration_ms'])
            op,q='capture',[a['instance'],a['duration_ms']]
        else:
            _fields(a,['instance','duration_ms','buses'])
            if not 50<=a['duration_ms']<=4000:
                raise ValueError('ChainScope capture duration must be 50..4000 ms.')
            op,q='chainscope_capture',a
    elif action=='window':
        if a['kind']=='phase' and 'reference' not in a:
            raise ValueError('Phase requires a captured reference bus.')
        op,q='chainscope_read_window',a
    elif action=='freeze':
        op,q='freeze',[a['instance'],a['capture']]
    elif p=='super':
        op,q='qqsc_display',dict(a,action=action)
    elif p=='db5035':
        op,q='release',[a['instance'],a['capture']]
    else:
        op,q='chainscope_release',a
    data=_query(p,op,q)
    if p=='db5035' and 'capture' in a and action!='release' and data.get('capture')!=a['capture']:
        raise Unavailable('capture_changed')
    if action in ('capture','pin'):
        handle=data.get(ref)
        if not isinstance(handle,str) or not 1<=len(handle)<=128:
            raise Unavailable('missing_handle')
        _owned[target]=(handle,time.monotonic()+(120 if p=='super' else 90))
    if action=='release':
        del _owned[target]
    if action=='freeze':
        _owned[target]=(a[ref],time.monotonic()+90)
    if action=='compare' and data.get('sameCapture') is not True:
        raise Unavailable('history_changed')
    current=data.get('current',{})
    if not isinstance(current,dict):
        current={}
    mode=data.get('state') or data.get('kind') or current.get('history')
    origin=data.get('origin') or current.get('source') or op
    if action=='compare':
        mode='recalculated'
    d=display_status=None
    if action=='rack' and op.endswith('_display'):
        # Live validates the binding in the host but only echoes slot and instance.
        keys=('bridge','instance','binding','rack','slot') if p=='bridge' else ('rackId','channel')
        if any(data.get(key)!=a[key] for key in keys):
            raise Unavailable('stale_binding_refresh_rack')
        if 'slot' in a:
            insert=data if p=='bridge' else data.get('insert',{})
            if (any(insert.get(key)!=a[key] for key in ('instance','slot'))
                    or insert.get('binding',a['binding'])!=a['binding']):
                raise Unavailable('stale_binding_refresh_rack')
            d=insert.get('display',{})
            if (d.get('authorized') is False or mcp_display.status_id(d.get('status')) in mcp_display.DENIED
                    or mcp_display.status_id(d.get('reasonCode')) in mcp_display.DENIED):
                raise Unavailable('denied',discovered=True)
            display_status=d.get('status','unavailable')
            mode=d.get('mode') if display_status=='ready' else None
            origin=d.get('source',op)
        else:
            display_status=data.get('meterStatus','unavailable')
            origin=data.get('source',op)
    out=dict(provider=p,operation=op,origin=origin,mode=mode,display_status=display_status,instance=a.get('instance'),
             verified_sound=False,data=data)
    if action in ('read','rack'):
        out['availability']=mcp_display.assess(p,op,data,d)
    return out


def response(request):
    params=request['params']
    args=params.get('arguments',{})
    try:
        if type(args) is not dict:
            raise ValueError('Expected object arguments.')
        media=[]
        if params['name']=='plugin_display':
            from contextlib import redirect_stdout
            with redirect_stdout(sys.stderr):
                out,media=mcp_display.execute(args)
        else:
            out=invoke(params['name'],args)
        content=json.dumps(out,ensure_ascii=False,allow_nan=False)
        result=dict(content=[dict(type='text',text=content)]+media,structuredContent=out)
    except Exception as exc:
        provider=args.get('provider') if isinstance(args,dict) else None
        detail=str(exc) if isinstance(exc,(Unavailable,ValueError)) and not isinstance(exc,json.JSONDecodeError) else 'helper_failed'
        msg=detail[:220]+' · '+GUIDE.get(provider if isinstance(provider,str) else '', 'Check plugin_history_list and measurement ID.')
        if isinstance(exc,Unavailable):
            state=exc.availability
            msg=detail+' · '+state['next']
            if 'retained_window' in state:
                msg+=' window='+state['retained_window']
            result=dict(isError=True,content=[dict(type='text',text=msg)],
                        structuredContent=dict(availability=state,verified_sound=False))
        else:
            result=dict(isError=True,content=[dict(type='text',text=msg)])
    return dict(jsonrpc='2.0',id=request['id'],result=result)
