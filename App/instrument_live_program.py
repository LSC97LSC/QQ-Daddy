"""Live selection uses the host's instance, displayed program and bank, never offline ParamIDs."""
from pathlib import Path
import tempfile
from native_events import need
import instrument_catalog as cat
import instrument_lab as lab


def execute(name,args,status,invoke):
    page=invoke('instrument_parameters',{'offset':args.get('index',0)})
    identity=page['cid']
    if name=='live_instrument_discover':
        local=[r for r in cat.inventory() if r['cid']==identity]
        return dict(scope='live_selected',session=status['session'],host=status['host'],host_version=status.get('version'),instance=page,
                    installed_matches=local,format='VST3',capabilities=dict(
                        read_parameters='verified',write_parameters='unverified' if status.get('object_write') else 'unsupported',
                        public_program='unverified' if status.get('object_write') else 'unsupported',
                        file_preset='unsupported',private_state='unsupported'))
    need(status.get('object_write'),'Host cannot write a program')
    request=cat.decode(args['preset_id'])
    need(request[0]=='program' and request[1]==identity,'Only an exposed, matching VST3 public program can be selected live')
    need(all(args[k]==page[k] for k in ('track','target','plugin')),'Target changed')
    current=next((p for p in page['parameters'] if p['index']==args['index']),None)
    need(current and all(current[k]==args[k] for k in ('tag','name','display')) and
         current['value'] is not None and abs(current['value']-args['before'])<=1e-6,'Live readback changed')
    info=cat.select(cat.inventory(),identity)
    with tempfile.TemporaryDirectory(prefix='qd-live-bank-') as temp:
        data,_=lab.probe(Path(temp)/'bank',info)
        bank=lab.programs(info,data)
    targets=[p for p in bank if p['preset_id']==args['preset_id'] and p['selector_name']==current['name']]
    need(len(targets)==1,'No matching public program selector')
    choice=targets[0]
    # The live selector must describe the very same bank before writing.
    same=[p for p in bank if p['selector_name']==current['name']]
    need(len({p['list_id'] for p in same})==1,'Program bank is ambiguous')
    need(any(abs(p['normalized']-current['value'])<1e-6 and
             p['internal_name'].strip()==current['display'].strip() for p in same),'Current program identity unverified')
    fields={k:v for k,v in args.items() if k not in ('display','preset_id')}
    applied=invoke('set_instrument_parameter',dict(fields,value=choice['normalized']))
    result=invoke('instrument_parameters',dict(offset=args['index']))
    now=next((r for r in result['parameters'] if r['index']==args['index']),None)
    need(applied.get('verified') and applied['target']==result['target'] and
         result['target'].split('/')[:4]==page['target'].split('/')[:4] and
         all(result[k]==page[k] for k in ('cid','track','object_id','kind','plugin')) and now and
         now.get('value') is not None and
         now['tag']==current['tag'] and now['name']==current['name'] and
         abs(now['value']-choice['normalized'])<1e-5 and now['display'].strip()==choice['internal_name'].strip(),
         'Live program selection unverified. Re-read, do not retry automatically.')
    return dict(verified=True,scope='live_public_program',track=page['track'],cid=identity,program=choice['internal_name'],
                list_id=choice['list_id'],program_index=choice['program_index'],selector=now,next='instrument_parameters')
