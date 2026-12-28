"""Local Cubase / Nuendo MCP. No files, shell, network listener or implicit CLI fallback."""
import json
import math
import re
import sys
from contextlib import redirect_stdout

from product_edition import current
import instrument_live as midi

HOSTS = ('Cubase', 'Nuendo')
VERSIONS = ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25')
FIELDS = ('volume', 'pan', 'mute', 'solo', 'automation_read', 'automation_write')
TRANSPORT = ('play', 'stop', 'cycle')
NUMBER = {'type': 'number', 'minimum': 0, 'maximum': 1}
TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 256}
INDEX = {'type': 'integer', 'minimum': 0, 'maximum': 63}
OFFSET = {'type': 'integer', 'minimum': 0, 'maximum': 99999}
BEFORE = dict(target=TEXT, before=NUMBER, value=NUMBER)
REV = {'type': 'integer', 'minimum': 0}
TOOLS = {}


def tool(name, description, properties=None, optional=(), write=False):
    props = properties or {}
    TOOLS[name] = dict(name=name, description=description,
                       inputSchema=dict(type='object', properties=props,
                                        required=[x for x in props if x not in optional],
                                        additionalProperties=False),
                       annotations=dict(readOnlyHint=not write, destructiveHint=write, openWorldHint=False))


tool('host_status', 'Check the running DAW and bridge version. No project file is opened. Start here.')
tool('list_channels', 'List the mapped audio, instrument, sampler, group and FX channels (first 64). '
     'Duplicates have separate indices. Follow next_offset.', dict(offset=INDEX), ('offset',))
tool('read_channel', 'Read one mixer channel including fader dB, pan, mute, solo, automation R/W. '
     'Copy target, index, name, parameter revision and value before a change.', dict(index=INDEX))
tool('set_channel', 'Change one live parameter. Use freshly read target, exact channel name, revision and '
     'before = previous normalized value. Volume is normalized, never dB. Pan center 0.5. Switches 0/1. '
     'Only enable automation write on explicit request. Read again on any failure, never blindly retry.',
     dict(index=INDEX, name=TEXT, parameter={'type':'string', 'enum':list(FIELDS)},
          revision=REV, **BEFORE), write=True)
tool('read_transport', 'Get transport state before changing playback or cycle.')
tool('set_transport', 'Play or stop with value 1, cycle with 0/1. Use matching read_transport values.',
     dict(parameter={'type':'string','enum':list(TRANSPORT)}, revision=REV, **BEFORE), write=True)
tool('inspect_selected', 'Inspect DirectAccess parameters and child objects on the currently selected channel. '
     'Page in groups of five. Use child indices as path, e.g. [3,0]. Omit path for root. Read only.',
     dict(offset=OFFSET, path={'type':'array','maxItems':8,'items':{'type':'integer','minimum':0,'maximum':65535}}), ('offset','path'))
SLOT = {'type':'integer','minimum':0,'maximum':7}
PATH = {'type':'array','maxItems':8,'items':{'type':'integer','minimum':0,'maximum':65535}}
DURATION = {'type':'number','minimum':.05,'maximum':4}
tool('set_selected_volume_db', 'Set the selected audio mixer fader in dB, -90 to +6. Use read_channel '
     'and pass back normalized before, revision, channel index, exact name and target.',
     dict(index=INDEX,name=TEXT,target=TEXT,before=NUMBER,revision=REV,db={'type':'number','minimum':-90,'maximum':6}),write=True)
tool('list_inserts', 'List insert slots 0–7 on the selected channel.')
tool('select_channel', 'Select the mixer channel using fresh read_channel values.selected. The host may '
     'auto-arm on selection. Check recording state first. Re-read targets after selection.',
     dict(index=INDEX,name=TEXT,target=TEXT,before=NUMBER,revision=REV),write=True)
PARAM = dict(index=OFFSET,tag={'type':'integer','minimum':-2147483648,'maximum':4294967295},
             name=TEXT,plugin=TEXT,track=TEXT,**BEFORE)
tool('live_instrument_discover','Inspect the currently selected instrument. Check CID, object identity, first parameter page and live capabilities. Does not load files.')
tool('load_live_instrument_program','Experimental. Select a uniquely exposed VST3 public bank program only. Copy a program preset_id from instrument_presets and the live selector identity, display and before from instrument_parameters. Not for file or private presets.',
     dict(**{k:v for k,v in PARAM.items() if k!='value'},display=TEXT,preset_id=dict(type='string',minLength=6,maxLength=8192)),write=True)
for prefix, props in [('insert',dict(slot=SLOT)),('instrument',{})]:
    tool(prefix+'_parameters', 'Read the selected '+prefix+' VST3 instance directly, including parameter tag, '
         'normalized value and display text. Five per page. These are exposed host parameters only. '
         'Ignore unnamed, unassigned or reserved slots. Never assume a mapping from another preset.',
         dict(**props,offset=OFFSET),('offset',))
    tool('set_'+prefix+'_parameter', 'Edit the selected '+prefix+' VST3. Copy the exact track, target, plugin, '
         'parameter index, tag, name and before value from the read tool. Value is normalized. '
         'Do not retry unverified changes. Re-read the parameter first.', dict(**props,**PARAM),write=True)
tool('list_slot_plugins', 'Only for hosts reporting plugin_manager. Supply the child index path from inspect_selected '
     'to an existing insert or instrument slot. Returns entries from the active collection.',
     dict(path=PATH,offset=OFFSET),('offset',))
tool('load_slot_plugin', 'Experimental. Load one exact UID into an existing empty slot from list_slot_plugins. '
     'Requires plugin_manager, a matching track, exact slot title and target. Does not create a track or open NKI files.',
     dict(path=PATH,target=TEXT,title={'type':'string','maxLength':256},uid=TEXT,track=TEXT),write=True)
tool('list_audio_taps', 'List QQ Daddy VST3 monitoring points in this host, independently of MIDI.')
tool('listen_audio', 'Capture 0.05–4 seconds from a specific QQ Daddy VST3 tap and return WAV plus levels. '
     'Play the intended passage. Silence or a different insert is not evidence of the instrument sound.',
     dict(source=TEXT, seconds=DURATION),('seconds',))
tool('measure_audio', 'Measure sample peak, RMS dBFS, silence and overs at a specified tap without returning audio. '
     'Use the same tap and passage for sound checks before and after a change.',
     dict(source=TEXT, seconds=DURATION),('seconds',))


def capture(host, name, args):
    import live_audio
    def accepts(process):
        if host in HOSTS:
            return re.fullmatch(host+r'(?:\s+(?:Pro|Artist|Elements))?\s*(?:14|15|16)?(?:\.exe)?',process,re.I)
        return process==host
    taps=live_audio.list_taps(host_filter=accepts)
    if name=='list_audio_taps':
        return dict(host=host,taps=taps), []
    found = [tap for tap in taps if tap['source']==args['source']]
    if len(found)!=1:
        raise ValueError('Tap missing or wrong host. List taps and verify routing before listening.')
    audio=live_audio.audio_content(args['source'],args.get('seconds',1),metrics_only=name=='measure_audio')
    meta=json.loads(audio[0]['text'])
    return dict(meta,host=found[0]['host'],tap=found[0]['name'],time_alignment='next_live_window'),audio[1:]

def validate(name, args):
    if not isinstance(name, str) or name not in TOOLS or not isinstance(args, dict):
        raise ValueError('Unknown tool or invalid arguments')
    schema = TOOLS[name]['inputSchema']
    if args.keys() - schema['properties'].keys() or set(schema['required']) - args.keys():
        raise ValueError('Missing or unknown arguments for ' + name)
    for key, value in args.items():
        rule = schema['properties'][key]
        if rule['type']=='array':
            ok=isinstance(value,list) and len(value)<=8 and all(type(i) is int and 0<=i<=65535 for i in value)
        elif rule['type'] == 'string':
            ok = isinstance(value,str) and rule.get('minLength',0) <= len(value) <= rule.get('maxLength',256) and value in rule.get('enum',[value])
        else:
            ok = (type(value) is int or (type(value) is float and rule['type'] == 'number')) and (
                rule['minimum'] <= value <= rule.get('maximum', 2**53-1))
        if not ok:
            raise ValueError('Invalid ' + key)


def connection(host):
    path = midi.settings_path(host)
    if not path.is_file():
        raise ValueError('Configure the MIDI Remote adapter first in Live MIDI connection. This is only for a live host. For a saved CPR/NPR use --project-api or project_track_tree / project_query offline. No screen access or MIDI Remote is required for file edits.')
    cfg = json.loads(path.read_bytes())
    if cfg.get('host') != host:
        raise ValueError('Unexpected DAW in port settings')
    return cfg


def handshake(cfg):
    try:
        reply = midi.exchange(cfg, dict(action='hello'))
    except ValueError as exc:
        if 'Unknown request' in str(exc):
            raise ValueError('Legacy adapter detected. Update the DAW MIDI Remote script, reload and check again.') from exc
        raise
    if reply.get('profile')=='cubase_mapped':
        # Limited legacy status is never an authorization for mixer or DirectAccess tools.
        if (cfg['host']!='Cubase' or not reply.get('session') or
            (reply.get('app') and not re.match(r'^Cubase(?:\s|$)',reply['app'],re.I)) or
            (reply.get('version') and not reply['version'].startswith('12.')) or
            reply.get('direct') is not False or reply.get('object_write') is not False):
            raise ValueError('Unexpected mapped host or capability; no control sent')
        return reply
    if (reply.get('bridge') != 2 or reply.get('app') != cfg['host'] or
            not re.match(r'^(14|15|16)\.', reply.get('version','')) or not reply.get('session')):
        raise ValueError('Unexpected host, version or bridge; no control sent')
    return reply


def add_db(channel):
    fader = channel.get('values',{}).get('volume')
    if fader is not None:
        text = re.sub(r'\s*dB$', '', fader['display'].strip(), flags=re.I).replace(',', '.').replace('−','-')
        try:
            db = float(text)
        except ValueError:
            db = None
        fader['db'] = db if db is not None and math.isfinite(db) else None
    return channel


def plugin_parameter(request, status, tool_name, args):
    import time
    # A mapped parameter bank can describe a different host page, notably in Kontakt.
    # Only accept a child that belongs to the actual VST3 slot on the same channel.
    instrument = 'instrument' in tool_name
    writing = tool_name.startswith('set_')
    position = args.get('index',args.get('offset',0))
    path = [9,0] if instrument else [3,args['slot'],0]
    def read():
        page = request('inspect',path=path,offset=position)
        if (page['track']!=status['selected'] or page['target'].split('/')[2]!=str(status['selected_id']) or
                not re.fullmatch(r'[0-9a-fA-F]{32}-[0-9]+',page['kind'])):
            raise ValueError('No verified VST3 instance on this channel. Inspect the slot and read again.')
        page['plugin']=page['title']
        page['cid']=page['kind'].split('-')[0].upper()
        for row in page['parameters']:
            row.update(identifier_type='live_index_and_tag',normalized_range=[0,1],steps=None,writable='unverified')
        page['path']=path
        if not instrument:
            page['slot']=args['slot']
        page['next_offset']=position+5 if position+5<page['parameter_count'] else None
        return page
    root = request('inspect',offset=path[0])
    expected = 'Slot' if instrument else 'Inserts'
    if not root['children'] or root['children'][0]['kind']!=expected:
        # A newer host can move a folder. Accept a single unambiguous match, never guess.
        positions=[]
        for off in range(0,min(root['child_count'],64),5):
            block=request('inspect',offset=off)
            if block['target']!=root['target']:
                raise ValueError('Selection changed during discovery')
            positions.extend(i['index'] for i in block['children'] if i['kind']==expected)
        if len(positions)==1:
            path[0]=positions[0]
        else:
            raise ValueError('Unexpected channel layout. Inspect the selected channel first.')
    page=read()
    if page['target'].split('/')[:5]!=root['target'].split('/')[:5]:
        raise ValueError('Selection changed during inspection. Read again.')
    if not writing:
        return page
    original=next((p for p in page['parameters'] if p['index']==position),None)
    if (any(page[k]!=args[k] for k in ('target','track','plugin')) or not original or
            any(original[k]!=args[k] for k in ('tag','name')) or original['value'] is None or
            abs(original['value']-args['before'])>1e-6):
        raise ValueError('Plugin, parameter or previous value changed. Read again')
    receipt=request('pluginvalue',path=path,**args)
    time.sleep(.22)
    after=read()
    row=next((p for p in after['parameters'] if p['index']==position),None)
    if (any(after[k]!=page[k] for k in ('track','plugin','kind','object_id')) or
            receipt['object_id']!=after['object_id'] or not row or
            any(row[k]!=original[k] for k in ('tag','name')) or row['value'] is None or
            abs(row['value']-args['value'])>1e-5):
        raise ValueError('Plugin edit unverified. Re-read the instance before proceeding. Actual: '+str(row))
    return dict(verified=True,host=status['host'],track=after['track'],plugin=after['plugin'],
                parameter=row,before=original,target=after['target'])


def call(host, tool_name, args):
    validate(tool_name, args)
    cfg = connection(host)
    status = handshake(cfg)
    if status.get('profile')=='cubase_mapped':
        hint=('Selected instrument only. Use --project-api with instrument.live.parameters '
              'and instrument.live.set. No mixer or DirectAccess. Use offline CLI for saved CPR files.')
        if tool_name!='host_status':
            raise ValueError(hint)
        return dict(status, version_verified=bool(status.get('version')), next=hint,
                    capabilities=dict(mixer=False, object_parameters=False, mapped_instrument_cli=bool(status['active']),
                                      slot_assignment='unavailable', native_note_editing='offline',
                                      private_instrument_panel=False, project_filename_available=False))
    if tool_name == 'host_status':
        return dict(status, capabilities=dict(
            mixer=bool(status['active']), object_parameters=bool(status.get('direct') and status.get('object_write')),
            slot_assignment='experimental' if status.get('plugin_manager') else 'unavailable',
            audio='requires_qq_daddy_vst3_tap', native_note_editing='offline',
            private_instrument_panel=False, project_filename_available=False))
    if not status.get('active'):
        raise ValueError('Open an active project and enable the MIDI Remote mapping')
    session = status['session']
    def request(action, **fields):
        result = midi.exchange(cfg, dict(action=action, **fields))
        if result.get('session',session) != session or (
            'target' in result and not result['target'].startswith(session+'/')):
            raise ValueError('Session changed. Read the current target again.')
        return result
    if tool_name == 'list_channels':
        return request('list',offset=args.get('offset',0))
    if tool_name == 'inspect_selected':
        if not status.get('direct') or not status.get('selected'):
            raise ValueError('Select one channel in the DAW and check DirectAccess availability')
        return request('inspect', **args)
    if tool_name=='set_selected_volume_db':
        import time
        s=request('read',index=args['index'])
        if (s['name']!=args['name'] or s['target']!=args['target'] or s['name']!=status['selected'] or
                not status.get('display_write') or s['values']['volume']['revision']!=args['revision'] or
                s['values']['volume']['value']!=args['before']):
            raise ValueError('Read the selected audio channel again')
        payload=dict(args)
        payload['rev']=payload.pop('revision')
        request('db',**payload)
        time.sleep(.2)
        back=add_db(request('read',index=args['index']))
        got=back['values']['volume']['db']
        if back['target']!=s['target'] or got is None or abs(got-args['db'])>.02:
            raise ValueError('Volume unverified; fresh dB reading: '+str(got))
        return dict(verified=True,channel=back,before=s['values']['volume'])
    if tool_name=='list_inserts':
        return request('fxlist')
    if tool_name=='select_channel':
        import time
        msg=dict(args)
        msg['rev']=msg.pop('revision')
        if not status.get('object_write'):
            raise ValueError('Update the QQ Daddy MIDI Remote script')
        rid=request('select',**msg)['requested']
        time.sleep(.25)
        selected=request('hello')
        channel=add_db(request('read',index=args['index']))
        if (selected.get('selected_id')!=rid or selected.get('selected')!=args['name'] or
                channel['name']!=args['name'] or channel['target'].split('/')[-1]!=str(rid) or
                channel['values']['selected']['value']!=1):
            raise ValueError('Selection unverified. Check the selected track before editing')
        return dict(verified=True,channel=channel)
    if tool_name in ('live_instrument_discover','load_live_instrument_program'):
        if not status.get('direct') or not status.get('selected'):
            raise ValueError('Select an instrument channel with DirectAccess')
        from instrument_live_program import execute
        return execute(tool_name,args,status,lambda n,a:plugin_parameter(request,status,n,a))
    if tool_name in ('insert_parameters','instrument_parameters','set_instrument_parameter','set_insert_parameter'):
        if not status.get('object_write') or not status.get('direct') or not status.get('selected'):
            raise ValueError('Update the adapter and select a mixer channel with DirectAccess')
        return plugin_parameter(request,status,tool_name,args)
    if tool_name in ('list_slot_plugins','load_slot_plugin'):
        if not status.get('plugin_manager'):
            raise ValueError('This host does not expose live slot assignment. No project file was changed.')
        if not args['path']:
            raise ValueError('Select a slot by its path')
        if tool_name=='list_slot_plugins':
            return request('plugins',**args)
        obj=request('inspect',path=args['path'])
        if (obj['track']!=args['track'] or obj['title']!=args['title'] or obj['child_count']!=0
                or not re.search('slot',obj['kind'],re.I)):
            raise ValueError('Expected an empty slot in the selected channel')
        receipt=request('loadplugin',**args)
        # An accepted UID does not establish a successful plugin or preset load.
        import time
        time.sleep(.3)
        check=request('inspect',path=args['path'])
        observed=check['children'][0]['kind'].split('-')[0] if check['children'] else ''
        verified=bool(receipt.get('accepted') and obj['object_id']==check['object_id'] and
                      obj['track']==check['track'] and obj['target'].split('/')[2]==check['target'].split('/')[2] and
                      re.fullmatch('[0-9a-fA-F]{32}',observed) and observed.lower()==args['uid'].lower())
        return dict(host=host,accepted=receipt.get('accepted',False),verified=verified,observed=check,
                    next='Confirm instrument library separately. Never repeat an unverified load automatically.')
    index = args.get('index',-1)
    snapshot = add_db(request('read', index=index))
    if tool_name.startswith('read_'):
        return snapshot
    field = args['parameter']
    value = args['value']
    prior = snapshot['values'].get(field)
    if (snapshot['target'] != args['target'] or snapshot['name']!=args.get('name','Transport') or
            not prior or prior['value'] is None or prior['revision']!=args['revision'] or
            abs(prior['value'] - args['before']) > 1e-6):
        raise ValueError('Stale target, channel name, revision or previous value. Read again.')
    if field not in ('volume','pan') and value not in (0,1):
        raise ValueError('Use 0 or 1 for switches')
    if field in ('play','stop') and value!=1:
        raise ValueError('Use value 1 to trigger play or stop')
    receipt = request('write', index=index, name=snapshot['name'], target=args['target'],
                      param=field, rev=args['revision'], before=args['before'], value=value)
    after = add_db(request('read', index=index))
    current_value = after['values'].get(field,{}).get('value')
    if not (receipt.get('verified') and after['target']==snapshot['target'] and
            after['name']==snapshot['name'] and current_value is not None and
            abs(current_value-value)<1e-5 and (receipt.get('feedback') or receipt.get('unchanged'))):
        raise ValueError('Change unverified. Re-read before any further change. Actual: '+str(current_value))
    return dict(host=host,verified=True,changed=not receipt.get('unchanged',False),
                parameter=field,before=prior,channel=after)


def response(host, request):
    import mcp_render,mcp_instruments,mcp_history,mcp_mixdown
    if not isinstance(request,dict) or request.get('jsonrpc')!='2.0' or not isinstance(request.get('method'),str):
        return {'jsonrpc':'2.0','id':None,'error':dict(code=-32600,message='Invalid Request')}
    if 'id' not in request:
        return None
    result = dict(jsonrpc='2.0', id=request['id'])
    method,params=request['method'],request.get('params',{})
    if not isinstance(params,dict):
        result['error']=dict(code=-32602,message='Invalid params')
    elif method=='initialize':
        v=params.get('protocolVersion')
        result['result']=dict(protocolVersion=v if v in VERSIONS else '2025-06-18',capabilities={'tools':{}},
                              serverInfo=dict(name=host.lower(),version=current.version),
                              instructions=mcp_history.START+(mcp_mixdown.START if host=='Cubase' else '')+'Live '+host+' control. For independent audio previews start with render_sources. Read before write. Never retry a timed out write automatically.')
    elif method=='ping':
        result['result']={}
    elif method=='tools/list':
        result['result']=dict(tools=list(TOOLS.values())+list(mcp_render.TOOLS.values())+list(mcp_instruments.TOOLS.values())+list(mcp_history.TOOLS.values())+(list(mcp_mixdown.TOOLS.values()) if host=='Cubase' else []))
    elif method=='tools/call':
        if host=='Cubase' and isinstance(params.get('name'),str) and params['name'] in mcp_mixdown.TOOLS:
            return mcp_mixdown.response(request)
        if isinstance(params.get('name'),str) and params['name'] in mcp_history.TOOLS:
            return mcp_history.response(request)
        if isinstance(params.get('name'),str) and params['name'] in mcp_render.TOOLS:
            return mcp_render.response(request)
        try:
            with redirect_stdout(sys.stderr):
                name, args = params.get('name'), params.get('arguments',{})
                if name in mcp_instruments.TOOLS:
                    data,media=mcp_instruments.invoke(name,args),[]
                elif name in ('listen_audio','measure_audio','list_audio_taps'):
                    validate(name,args)
                    data,media=capture(host,name,args)
                else:
                    data,media=call(host,name,args),[]
            text=json.dumps(data,ensure_ascii=False,allow_nan=False)
            result['result']=dict(content=[dict(type='text',text=text)]+media,structuredContent=data)
        except Exception as exc:
            result['result']=dict(isError=True,content=[dict(type='text',text=str(exc))])
    else:
        result['error']=dict(code=-32601,message='Method not found')
    return result


def serve(host):
    if host not in HOSTS:
        raise ValueError('Expected Cubase or Nuendo')
    return run_stdio(lambda request: response(host,request))


def run_stdio(handler):
    for line in sys.stdin.buffer:
        try:
            request=json.loads(line)
            result=handler(request)
        except (ValueError,RecursionError):
            result=dict(jsonrpc='2.0',id=None,error=dict(code=-32700,message='Parse error'))
        if result is not None:
            sys.stdout.buffer.write((json.dumps(result,ensure_ascii=True,allow_nan=False)+'\n').encode('ascii'))
            sys.stdout.buffer.flush()
    return 0
