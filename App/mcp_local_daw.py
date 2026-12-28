"""Local clients for maxdahl/bitwig-mcp 0.8.4 and ahujasid/ableton-mcp 1.5.0.
Only a bounded set of operations is available. No arbitrary command forwarding.
"""
import hashlib
import json
import math
import secrets
import socket
import time

import daw_mcp as core

BITWIG='Bitwig Studio'
LIVE='Ableton Live'
PORTS={BITWIG:8181,LIVE:9877}
TOOLS={k:core.TOOLS[k] for k in ('host_status','list_channels','read_channel','set_channel')}
TOOLS['read_device_controls']=dict(
    name='read_device_controls',description='Read the exposed controls on one device, by zero-based track '
    'and device indices. Bitwig returns the currently selected remote page only.',
    inputSchema=dict(type='object',properties=dict(index=core.INDEX,device=core.INDEX),
                     required=['index','device'],additionalProperties=False),
    annotations=dict(readOnlyHint=True,destructiveHint=False,openWorldHint=False))


class Client:
    def __init__(self,host):
        self.host=host
        self.bw=host==BITWIG
        self.socket=socket.create_connection(('127.0.0.1',PORTS[host]),timeout=1.25)
        self.socket.settimeout(5)

    def rpc(self,name,**params):
        rid=secrets.token_hex(10)
        request=(dict(jsonrpc='2.0',id=rid,method=name,params=params) if self.bw else dict(type=name,params=params))
        self.socket.sendall(json.dumps(request,allow_nan=False).encode()+b'\n')
        raw=bytearray()
        end=time.monotonic()+7
        while len(raw)<4*1024*1024 and time.monotonic()<end:
            part=self.socket.recv(65536)
            if not part:
                break
            raw.extend(part)
            if self.bw and b'\n' not in part:
                continue
            try:
                reply=json.loads(raw)
            except (ValueError,UnicodeError):
                continue
            if not isinstance(reply,dict) or (self.bw and reply.get('id')!=rid):
                raise ValueError('Unexpected controller reply')
            if reply.get('error') or (not self.bw and reply.get('status')!='success'):
                raise ValueError(str(reply.get('error','Host operation failed'))[:300])
            result=reply['result']
            if not isinstance(result,dict):
                raise ValueError('Unexpected host result')
            return result
        raise ValueError('Incomplete controller reply. Re-read before any new write.')

    def handshake(self):
        if self.bw:
            if self.rpc('ping.check').get('status')!='ok':
                raise ValueError('Bitwig extension did not acknowledge')
            self.project=self.rpc('project.getInfo')
            if not {'bpm','isPlaying','isRecording'}<=self.project.keys():
                raise ValueError('Unexpected Bitwig bridge')
            return dict(bridge='bitwig-mcp',tempo=self.project['bpm'],playing=self.project['isPlaying'],
                        recording=self.project['isRecording'])
        info=self.rpc('get_script_info')
        if info.get('name')!='AbletonMCP' or info.get('protocol_version')!=1:
            raise ValueError('Unsupported Ableton MCP Remote Script')
        self.project=self.rpc('get_session_info')
        return dict(bridge='AbletonMCP',script_version=info.get('script_version'),
                    tempo=self.project['tempo'],playing=self.project['is_playing'],
                    track_count=self.project['track_count'])

    def channels(self,off):
        if self.bw:
            rows=self.rpc('track.list')['tracks']
            items=[(r['trackIndex'],r) for r in rows if off<=r['trackIndex']<off+8]
            more=any(r['trackIndex']>=off+8 for r in rows)
        else:
            count=self.project['track_count']
            items=[(i,self.rpc('get_track_info',track_index=i)) for i in range(off,min(count,off+8))]
            more=count>off+8
        return dict(host=self.host,channels=[dict(index=i,name=r['name'],volume=r['volume']) for i,r in items],
                    next_offset=off+8 if off+8<64 and more else None)

    def strip(self,index):
        if self.bw:
            row=self.rpc('track.get',trackIndex=index)
            if row['trackIndex']!=index:
                raise ValueError('Channel index changed')
            # The project API exposes no persistent project UUID. Bind to the bank.
            tracks=self.rpc('track.list')['tracks']
            identity=[(r['trackIndex'],r['name'],r.get('type'),r.get('group')) for r in tracks]
            if sum(r['name']==row['name'] for r in tracks)!=1:
                raise ValueError('Ambiguous track name on this Bitwig bank')
            external=None
        else:
            row=self.rpc('get_track_info',track_index=index)
            identity=self.rpc('get_target_identity',track_index=index)
            external=identity['target_id']
            if not external or identity['name']!=row['name'] or identity['track_index']!=index:
                raise ValueError('Track changed')
        volume=row['volume']
        if not row['name'] or not isinstance(volume,(float,int)) or not 0<=volume<=1:
            raise ValueError('Missing name or invalid volume')
        target=hashlib.sha256(json.dumps([self.host,index,row['name'],identity],sort_keys=True).encode()).hexdigest()
        rev=int(hashlib.sha256(str(volume).encode()).hexdigest()[:10],16)
        summary=dict(host=self.host,index=index,name=row['name'],target=target,
            values=dict(volume=dict(value=volume,revision=rev),mute=dict(value=int(row['mute'])),
                        solo=dict(value=int(row['solo']))),writable=['volume'])
        if not self.bw:
            summary['devices']=row.get('devices',[])
        return summary,external

    def execute(self,name,args):
        state=self.handshake()
        if name=='host_status':
            return dict(host=self.host,app=self.host,active=True,experimental=True,
                        capabilities=dict(mixer_write=['volume'],devices='exposed_controls_read_only',
                                          slot_assignment='unavailable'),**state)
        if name=='list_channels':
            return self.channels(args.get('offset',0))
        index=args['index']
        row,identity=self.strip(index)
        if name=='read_channel':
            return row
        if name=='read_device_controls':
            if self.bw:
                data=self.rpc('device.listParams',trackIndex=index,deviceIndex=args['device'])
            else:
                data=self.rpc('get_device_parameters',track_index=index,device_index=args['device'])
            if self.strip(index)[0]['target']!=row['target']:
                raise ValueError('Channel changed while inspecting device')
            return dict(host=self.host,track=row['name'],device=args['device'],data=data)
        old=row['values']['volume']
        if (name!='set_channel' or args['parameter']!='volume' or args['name']!=row['name']
                or args['target']!=row['target'] or old['revision']!=args['revision']
                or abs(old['value']-args['before'])>1e-6):
            raise ValueError('Only a fresh volume change is supported on this host')
        if self.bw:
            if state['recording']:
                raise ValueError('Recording is active')
            self.rpc('track.setVolume',trackIndex=index,volume=args['value'])
        else:
            self.rpc('set_track_mixer',track_index=index,expected_track_name=row['name'],
                     target_id=identity,volume=args['value'])
        time.sleep(.24)
        check,_=self.strip(index)
        if check['target']!=row['target'] or abs(check['values']['volume']['value']-args['value'])>.0001:
            raise ValueError('Fader change unverified. Inspect current state before continuing.')
        return dict(host=self.host,verified=True,channel=check,before=old)


LIVE_SETUP = dict(guide='01-Ableton Live 首次连接.md', extension='AbletonMCP',
    endpoint='127.0.0.1:9877', destination='User Library/Remote Scripts/AbletonMCP/__init__.py',
    source='宿主扩展/Ableton Live/AbletonMCP', control_surface='AbletonMCP',
    verify=['host_status','list_channels'],
    optional='Producer Pal is a separate MCP for VST3 and MIDI editing. See https://producer-pal.org/installation/codex-cli')


def response(host,request):
    args=request['params']['arguments']
    name=request['params']['name']
    try:
        if name=='read_device_controls':
            if set(args)!={'index','device'} or any(type(v)!=int or not 0<=v<64 for v in args.values()):
                raise ValueError('Expected track and device indices in 0..63')
        else:
            core.validate(name,args)
        client=Client(host)
        try:
            data=client.execute(name,args)
        finally:
            client.socket.close()
        result=dict(structuredContent=data,content=[dict(type='text',text=json.dumps(data,allow_nan=False))])
    except Exception as exc:
        hint = ' Check the local host extension.'
        if host == LIVE:
            if isinstance(exc,PermissionError) or getattr(exc,'winerror',None)==10013:
                hint = ' Check client permission for local TCP 127.0.0.1:9877 before changing Live settings.'
            elif isinstance(exc,OSError) or 'Remote Script' in str(exc) or 'controller reply' in str(exc):
                hint = (' Live connection unverified. Check Live is open. Install the bundled 宿主扩展/Ableton Live/'
                        'AbletonMCP folder in the actual User Library/Remote Scripts, select AbletonMCP as a '
                        'Control Surface, then verify host_status and list_channels on 127.0.0.1:9877. '
                        '3350 is separate (Producer Pal). See 01-Ableton Live 首次连接.md.')
            else:
                hint = ''
        result=dict(isError=True,content=[dict(type='text',text=host+': '+str(exc)+hint+
                      ' Do not retry writes automatically.')])
    return dict(jsonrpc='2.0',id=request['id'],result=result)
