"""Experimental native controller scripts. Separate MIDI pairs, no GUI or keyboard injection."""
import math
import time
import json

import instrument_live as midi
import daw_mcp as core

PAIRS = {'Bitwig Studio':'BW', 'FL Studio':'FL', 'Ableton Live':'AL'}
TOOLS = {k:core.TOOLS[k] for k in ('host_status','list_channels','read_channel','set_channel')}


def call(host, name, args):
    core.validate(name,args)
    key='QQ Daddy '+PAIRS[host]
    cfg=dict(host=host,tx=key+' To DAW',rx=key+' From DAW')
    hello=midi.exchange(cfg,dict(action='hello'))
    session=hello.get('session')
    if hello.get('app')!=host or hello.get('bridge')!='mixer1' or not session or not hello.get('active'):
        raise ValueError('Controller script not ready or wrong application')
    if name=='host_status':
        return dict(hello,experimental=True,capabilities={'mixer':['volume'],'slot_assignment':'unavailable',
                    'audio':'requires_qq_daddy_vst3_tap','object_parameters':False})
    def request(action,**values):
        result=midi.exchange(cfg,dict(action=action,session=session,**values))
        if result.get('session')!=session:
            raise ValueError('DAW or project changed. Inspect again')
        return result
    def read(index):
        item=request('strip',index=index)
        if not item.get('exists'):
            raise ValueError('Mixer channel is unavailable')
        raw=item['volume']
        if not (isinstance(raw,(float,int)) and math.isfinite(raw) and 0<=raw<=1):
            raise ValueError('Host volume is outside this adapter range')
        volume=dict(value=raw,revision=item['revision'],display=item.get('display',''))
        return dict(index=index,name=item['name'],target=item['target'],values=dict(volume=volume),host=host)
    if name=='list_channels':
        offset=args.get('offset',0)
        return request('list',offset=offset)
    item=read(args['index'])
    if name=='read_channel':
        return item
    old=item['values']['volume']
    if (args['parameter']!='volume' or args['name']!=item['name'] or args['target']!=item['target']
            or old['revision']!=args['revision'] or abs(old['value']-args['before'])>1e-6):
        raise ValueError('Experimental adapter accepts only volume on a freshly read channel')
    request('fader',**args)
    time.sleep(.25)
    fresh=read(args['index'])
    if (fresh['name']!=item['name'] or fresh['target']!=item['target'] or
            abs(fresh['values']['volume']['value']-args['value'])>.0001):
        raise ValueError('Fader change unverified. Re-read before proceeding')
    return dict(host=host,verified=True,channel=fresh,before=old)


def response(host,request):
    try:
        data=call(host,request['params']['name'],request['params']['arguments'])
        result=dict(structuredContent=data,content=[dict(type='text',text=json.dumps(data,allow_nan=False))])
    except Exception as exc:
        result=dict(isError=True,content=[dict(type='text',text=str(exc))])
    return dict(jsonrpc='2.0',id=request['id'],result=result)
