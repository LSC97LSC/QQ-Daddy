"""Read a saved Cubase output without instantiating plug-ins or rendering tracks."""
from pathlib import Path
import struct

from mcp_mixdown import stamp


def _flag(v):
    return {'1':True, '0':False}.get(v)


def _bus_fields(node):
    from native_mixer import value
    own=node.find('member[@name="OwnInputBus"]')
    layout=[v.get('value') for v in node.findall(
        'member[@name="OwnInputBus"]/member[@name="Output Arrangement"]/list[@name="Type"]/item')]
    name=value(node.find('member[@name="Name"]'),'String','')
    folder=node.find('member[@name="InsertFolder"]')
    result=dict(name=name,layout=layout,stereo=layout==['1','2'],slots=[],known_chain=False,
                last_active_insert=None,folder_bypassed=None,plugin_internal_bypass='unknown')
    if own is None or folder is None:
        return result
    result['folder_bypassed']=_flag(value(folder,'Bypass',None))
    boundary=value(folder,'SeparationPosition','')
    split=int(boundary) if boundary.isdigit() else None
    slots=folder.find('list[@name="Slot"]')
    if slots is None:
        return result
    known=(value(folder,'SummingMode','1')=='1' and result['folder_bypassed'] is not None)
    for i,item in enumerate(slots):
        plugin=item.find('member[@name="Plugin"]')
        if plugin is None:
            if value(item,'State','0')!='0':
                known=False
            continue
        label=value(plugin,'Plugin Name','')
        enabled=_flag(value(plugin,'Active',None))
        if not label or enabled is None or value(item,'State',None)!='1':
            known=False
        result['slots'].append(dict(slot=i,name=label,active=enabled,
            post_fader=i>=split if split is not None else None,
            external_sidechain=_flag(value(plugin,'SideChain enable','0'))))
    result['known_chain']=known
    if known and not result['folder_bypassed']:
        result['last_active_insert']=next((s for s in reversed(result['slots']) if s['active']),None)
    return result


def _working_mixdown(a):
    from native_pool import objects
    data=bytes(a.view)
    starts=[start for start,_,_ in objects(a,data,'PPool')]
    if len(starts)!=1:return None
    refs=[(b,e) for _,b,e in objects(a,data,'FNPath') if e==starts[0]]
    if len(refs)!=1:return None
    name,parent=a.fnpath(*refs[0])
    folder=Path(parent)
    if (not name or name in ('.','..') or '/' in name or '\\' in name or ':' in name or
        not folder.is_absolute() or str(folder).startswith(('\\\\','//')) or '..' in folder.parts):
        return None
    return str(folder/name/'Mixdown')


def inspect_saved(plan):
    from native_events import Arrangement
    from native_mixer import _device_tree, MixerFormatError
    from native_audio_clock import project_rate
    from native_pool import saved_project_folder
    from native_inventory import NativeInventoryError
    path=Path(plan['source'])
    info=dict(status='unreadable',scope='saved_CPR_only',host_verified=False,
              last_insert_verified_live=False)
    try:
        before=stamp(path)
        with Arrangement(path) as a:
            rate=project_rate(a)
            # A relocated pool stops Cubase at an unsolicited New/Old folder prompt.
            # Read only. Never choose a folder or rewrite a user project here.
            folder=saved_project_folder(a)
            info['working_folder']='unknown' if folder is None else (
                'matched' if folder==path.parent else 'moved')
            try:
                info['mixdown_directory']=_working_mixdown(a)
            except (ValueError,IndexError,struct.error,OverflowError):
                info['mixdown_directory']=None
            tree=_device_tree(a)
            rows=[_bus_fields(o) for o in tree.findall(
                'member[@name="VST Mixer"]/list[@name="Output Channels"]/item')]
        if stamp(path)!=before or before[3]!=plan['mtime_ns']:
            raise ValueError('Source changed while inspecting the output')
    except (NativeInventoryError,MixerFormatError,ValueError,TypeError,AttributeError,KeyError,
            OSError,struct.error,IndexError,OverflowError):
        return info
    matches=[o for o in rows if o['name']==plan['bus']]
    info.update(project_rate=rate,available=[o['name'] for o in rows],
                status='ambiguous' if matches else 'missing')
    if len(matches)==1:
        info.update(status='matched',**matches[0])
    return info


def blockers(plan,saved):
    issues=[]
    if plan['state']!='saved':issues.append('requires_saved_CPR')
    if plan['realtime']:issues.append('external_hardware_or_realtime_needs_operator')
    if plan['existing_name_changed']:issues.append('choose_unused_filename')
    if saved['status']!='matched':issues.append('saved_bus_'+saved['status'])
    elif not saved['stereo']:issues.append('output_not_confirmed_LR')
    required=plan.get('required_last_insert')
    if required and (saved.get('last_active_insert') or {}).get('name')!=required:
        issues.append('last_active_insert_unconfirmed')
    if saved.get('working_folder')!='matched':
        issues.append('working_folder_'+saved.get('working_folder','unknown'))
    if not saved.get('project_rate'):issues.append('unknown_project_rate')
    if plan['encoding']!='MP3_320' and plan['seconds']*plan['sample_rate']*(
            {'FLOAT':8,'PCM_24':6,'PCM_16':4}[plan['encoding']])>=4294967295-16777216:
        issues.append('outside_RIFF_verification_limit')
    return issues
