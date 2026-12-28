"""QQ Daddy live instrument control over a dedicated Cubase or Nuendo MIDI Remote port."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

from native_events import need

PREFIX = [0xf0, 0x7d, 81, 68, 1]
HOSTS = ('Cubase', 'Nuendo')


def backend():
    import rtmidi
    return rtmidi


def port_names(ports):
    names = ports.get_ports()
    if os.name == 'nt':
        # RtMidi's WinMM backend appends its enumeration index to each display name.
        return [re.sub(r' '+str(i)+r'$', '', name) for i, name in enumerate(names)]
    return names


def settings_path(host):
    folder = (Path(os.environ['LOCALAPPDATA']) if os.name == 'nt'
              else Path.home()/'Library/Application Support')
    return folder/'Qing Audio'/'QQ Daddy'/('remote-'+host+'.json')


def documents():
    if os.name != 'nt':
        return Path.home()/'Documents'
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
        return Path(os.path.expandvars(winreg.QueryValueEx(key, 'Personal')[0]))


def atomic_text(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(value)
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def configure(host, q):
    # Windows MIDI Services pairs are crossed: the Agent uses endpoint A in both
    # directions, and the DAW uses B. IAC/basic loopbacks use two separate buses.
    previous = settings_path(host)
    if previous.is_file() and not any(k in q for k in ('a','b','layout')):
        saved = json.loads(previous.read_bytes())
        q = dict(q, layout=saved['layout'], a=saved['tx'], b=saved['output'])
    pair = q.get('layout', 'buses')
    need(pair in ('buses','paired'), 'Use buses (IAC/basic) or paired (Windows MIDI Services)')
    prefix = 'QQ Daddy '+('CB' if host=='Cubase' else 'NU')
    default_a,default_b = (prefix+' To DAW',prefix+' From DAW') if pair=='buses' else (prefix+' Agent',prefix+' DAW')
    a,b = q.get('a',default_a),q.get('b',default_b)
    need(all(isinstance(n,str) and 0<len(n)<=128 and n.isprintable() for n in (a,b)) and a!=b,
         'Two distinct dedicated endpoint names are required')
    if q.get('create_system_pair',False):
        need(os.name=='nt' and pair=='paired' and (a,b)==(default_a,default_b),
             'System pair provisioning uses the default Windows MIDI Services pair names')
        midi = shutil.which('midi.exe')
        need(midi, 'Windows MIDI Services console is unavailable. Configure existing virtual buses instead.')
        rtmidi=backend()
        endpoints=set(port_names(rtmidi.MidiIn())) & set(port_names(rtmidi.MidiOut()))
        if a not in endpoints or b not in endpoints:
            need(not ({a,b}&endpoints),'An incomplete pair exists. Check Windows MIDI Loopback Setup.')
            subprocess.run([midi,'loopback','create','--name-a',a,'--name-b',b,'--save-to-config'],
                           check=True,timeout=30,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            endpoints=set(port_names(rtmidi.MidiIn())) & set(port_names(rtmidi.MidiOut()))
            need({a,b}<=endpoints,'System pair was requested but legacy DAW ports are not both available yet')
    cfg = dict(host=host, input=a if pair=='buses' else b, output=b,
               tx=a, rx=b if pair=='buses' else a, layout=pair)
    template = Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host/QQ_Daddy_Remote.js'
    script = template.read_text('utf8').replace('__QQ_DADDY_CONFIG__',json.dumps(cfg,ensure_ascii=True))
    model='QQ Daddy '+host
    path=documents()/'Steinberg'/host/'MIDI Remote/Driver Scripts/Local/Qing Audio'/model/('Qing Audio_'+model+'.js')
    # Manual adapters may have been customised for older Cubase versions.
    # Keep the previous bytes outside all DAW script search paths.
    old = path.read_bytes() if path.is_file() else None
    backup = None
    changed = old is None or old.replace(b'\r\n', b'\n') != script.encode('utf8')
    if changed:
        if old is not None:
            backup = previous.parent/'adapter-backups'/(host+'-'+sha256(old).hexdigest()+'.js.bak')
            backup.parent.mkdir(parents=True,exist_ok=True)
            if not backup.exists():
                with backup.open('xb') as f:
                    f.write(old)
            need(backup.read_bytes()==old, 'Cannot verify previous MIDI Remote script backup')
        atomic_text(path,script)
    config_text=json.dumps(cfg,ensure_ascii=True)
    if not previous.is_file() or previous.read_text('utf8') != config_text:
        atomic_text(previous,config_text)
    return dict(script=str(path), **cfg, script_updated=changed, previous_script=str(backup) if backup else None,
                next='Restart the DAW for new ports. For an updated script, reload it in MIDI Remote Manager.')


def setup_defaults():
    for host in HOSTS:
        path = settings_path(host)
        if path.exists():
            cfg = json.loads(path.read_bytes())
            a = cfg['tx']
            b = cfg['output']
            configure(host, dict(layout=cfg['layout'], a=a, b=b))
        elif (documents()/'Steinberg'/host).is_dir():
            configure(host, {})


def exchange(cfg, request):
    rtmidi=backend()
    reader,writer=rtmidi.MidiIn(queue_size_limit=128),rtmidi.MidiOut()
    rx,tx=port_names(reader),port_names(writer)
    need(rx.count(cfg['rx'])==1 and tx.count(cfg['tx'])==1,
         'Configured MIDI endpoints are missing or ambiguous. Use instrument.live.ports and configure dedicated buses.')
    request.update(id=secrets.token_hex(12),host=cfg['host'])
    encoded=json.dumps(request,ensure_ascii=True,separators=(',',':')).encode('ascii')
    need(len(encoded)<1800,'Request too large')
    try:
        reader.ignore_types(sysex=False, timing=True, active_sense=True)
        reader.open_port(rx.index(cfg['rx']))
        writer.open_port(tx.index(cfg['tx']))
        writer.send_message(PREFIX+[1]+list(encoded)+[247])
        # API v1.0 has no idle callback. Wake the pending check once if no
        # parameter event arrives. Never send the original write a second time.
        mapped_set=request['action']=='set' and '/bank/' in request.get('target','')
        probe_at=time.monotonic()+1.65 if mapped_set else None
        until=time.monotonic()+4.0
        first = None
        fragments = []
        while time.monotonic()<until:
            if probe_at is not None and time.monotonic()>=probe_at:
                probe_at=None
                probe=dict(action='probe',id=secrets.token_hex(12),host=cfg['host'])
                writer.send_message(PREFIX+[1]+list(json.dumps(probe).encode('ascii'))+[247])
            event=reader.get_message()
            if not event:
                time.sleep(.01)
                continue
            data=event[0]
            if data[-1:]!=[247]:
                continue
            if data[:6]==PREFIX+[3] and len(data)>32 and bytes(data[8:32])==request['id'].encode('ascii'):
                index,total=data[6:8]
                need(1<=total<=64 and index==len(fragments) and len(data)<=593, 'Bad MIDI fragment')
                fragments.append(bytes(data[32:-1]))
                if len(fragments)<total:
                    continue
                payload=b''.join(fragments)
                fragments=[]
            elif data[:6]==PREFIX+[2]:
                payload=bytes(data[6:-1])
            else:
                continue
            try:
                response=json.loads(payload.decode('ascii'))
            except (ValueError,UnicodeError):
                continue
            if not isinstance(response,dict) or not isinstance(response.get('result'),dict):
                continue
            if response.get('id')!=request['id'] or response.get('host')!=cfg['host']:
                continue
            result=response['result']
            need('error' not in result,result.get('error',''))
            reply = dict(scope='running_host',host=cfg['host'],**result)
            if request.get('action') != 'hello':
                return reply
            # Parallel versions can share the same buses. Never choose the quickest responder.
            need(first is None,'Multiple DAWs answered. Leave one version on these ports.')
            first = reply
            until = time.monotonic()+.10
        if first is not None:
            return first
        raise ValueError('No matching MIDI Remote reply. Check host, adapter and port directions. After a write timeout, read again before retrying.')
    finally:
        writer.close_port()
        reader.close_port()


def live_status(host):
    result = dict(host=host, backend='Windows MIDI' if os.name=='nt' else 'CoreMIDI',
                  loopmidi_running=None, tx_visible=False, rx_visible=False, host_ack=False)
    if os.name=='nt':
        from midi_login import running
        try:
            result['loopmidi_running'] = running()
        except (OSError,subprocess.SubprocessError) as exc:
            result['backend_error']=str(exc)
    path=settings_path(host)
    if not path.is_file():
        return dict(result, configured=False)
    cfg=json.loads(path.read_bytes())
    if cfg.get('host')!=host:
        return dict(result, configured=False, detail='Unexpected DAW in port settings')
    result.update(configured=True, tx=cfg['tx'], rx=cfg['rx'], layout=cfg['layout'])
    try:
        midi=backend()
        result['tx_visible']=port_names(midi.MidiOut()).count(cfg['tx'])==1
        result['rx_visible']=port_names(midi.MidiIn()).count(cfg['rx'])==1
        if result['tx_visible'] and result['rx_visible']:
            response=exchange(cfg,dict(action='get',offset=0))
            result.update(host_ack=True,track=response.get('track'),plugin=response.get('plugin'))
            from daw_mcp import handshake
            info=handshake(cfg)
            limited=info.get('profile')=='cubase_mapped'
            result.update(mcp_available=not limited, app=info['app'], app_version=info['version'],
                          mapping_active=info.get('active',False))
            if limited:
                result.update(profile='cubase_mapped', automation_write=info.get('automation_write'),
                              parameter_identity_verified=False, version_verified=bool(info['version']))
    except (OSError,RuntimeError,ValueError,ImportError) as exc:
        result['detail']=str(exc)
    return result


def execute(q):
    op=q['op'].removeprefix('instrument.live.')
    if op == 'login':
        need(os.name == 'nt', 'On macOS, enable IAC buses in Audio MIDI Setup.')
        from midi_login import configure_login, login_status
        return configure_login(q['enabled']) if 'enabled' in q else login_status()
    if op == 'ports':
        rtmidi=backend()
        return dict(inputs=port_names(rtmidi.MidiIn()),outputs=port_names(rtmidi.MidiOut()),
                    windows_midi_console=shutil.which('midi.exe') if os.name=='nt' else None)
    host=q.get('host')
    need(host in HOSTS,'Choose host: Cubase or Nuendo')
    if op == 'status':
        return live_status(host)
    if op in ('discover','load_program'):
        import daw_mcp
        name='live_instrument_discover' if op=='discover' else 'load_live_instrument_program'
        return daw_mcp.call(host,name,{k:v for k,v in q.items() if k not in ('op','host')})
    if op=='configure':
        return configure(host,q)
    need(op in ('parameters','set'),'Unknown live operation')
    path=settings_path(host)
    need(path.is_file(),'Run instrument.live.configure for this host')
    cfg=json.loads(path.read_bytes())
    need(cfg.get('host')==host,'Unexpected DAW in port settings')
    if op=='parameters':
        offset=q.get('offset',0)
        need(type(offset) is int and 0<=offset<256,'offset must be 0..255')
        page=exchange(cfg,dict(action='get',offset=offset))
        page.update(parameter_source='mapped_bank',
                    warning='Mapped labels may differ from the actual VST3 instance. For Kontakt use MCP instrument_parameters.')
        if page.get('profile')=='cubase_mapped':
            page.update(parameter_identity_verified=False,
                        warning='Selected instrument mapping only. Labels can be unrelated to this preset. '
                                'Never infer a ParamID or MCP tag from index. Skip empty and n/a displays. '
                                'Check normalized value, not display. Read a fresh page after every change.')
        return page
    need(type(q.get('index')) is int and 0<=q['index']<256,'Invalid remote bank index')
    need(all(type(q.get(k)) in (int,float) and 0<=q[k]<=1 for k in ('before','value')),
         'before and value must be normalized to 0..1')
    need(all(isinstance(q.get(k),str) and q[k] for k in ('target','name')),'Query the live target and parameter name first')
    limited='/bank/' in q['target']
    if limited:
        # A second DAW version on these buses must not race the intended responder.
        from daw_mcp import handshake
        info=handshake(cfg)
        need(info.get('profile')=='cubase_mapped' and info.get('active') and
             q['target'].startswith(info['session']+'/bank/'), 'Mapping or session changed; query again')
    reply=exchange(cfg,dict(action='set',**{k:q[k] for k in ('target','index','name','before','value')}))
    if limited:
        reply.update(verification_scope='mapped_value_only',parameter_identity_verified=False,
                     disk_verified=False,requery_required=True,
                     next='Do not retry a write automatically. Let changes settle and read a fresh page. '
                          'Cubase must save before a disk check.')
    return reply

