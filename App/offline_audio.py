"""Offline track preview. Does not activate the DAW, audio interface or a monitor insert."""
import hashlib
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import json

from native_events import Arrangement, need
from instrument_api import resolve_module, source_state
from plugin_state import cid, parse_preset, from_envelope

MONITOR = 'ABCDEF019182FAEB516E676151646164'
SOURCES = {'.cpr','.npr','.wav','.aif','.aiff','.flac'}
AUDIO = SOURCES-{'.cpr','.npr'}


def local(value,suffixes):
    need(isinstance(value,str) and not value.replace(chr(92),'/').startswith('//'),'Use a local path')
    p=Path(value)
    need(p.is_absolute() and ':' not in value[len(p.anchor):] and p.suffix.lower() in suffixes
         and p.is_file() and not p.is_symlink() and not p.resolve().as_posix().startswith('//'),
         'Choose an absolute path to a local, saved source of a supported type')
    return p


def fingerprint(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()


def track_index(path):
    if path.suffix.lower() in AUDIO:
        return [dict(track_id='audio',name=path.name,type='audio')]
    tracks=[]
    with Arrangement(path) as a:
        for index,row in enumerate(a.track_rows()):
            kind={'MAudioTrackEvent':'audio','MInstrumentTrackEvent':'instrument'}.get(row[0])
            if kind:
                tracks.append(dict(track_id='track-'+str(index),name=a.archive.node(row[2],row[3])[1],type=kind))
    return tracks


def get_saved_channel(path,index,kind):
    from native_mixer import _trackinfo
    from native_create import _DeviceFields
    from xml.etree.ElementTree import Element
    with Arrangement(path) as a:
        row=list(a.track_rows())[index]
        if kind=='audio':
            return _trackinfo(a.archive,*row[2:4])[1]
        _,_,_,end=a.archive.node(row[2],row[3])
        _,device=a.attributes(end,row[3],True)
        tag,start,stop,_=a.archive.obj(device,row[3])
        need(tag=='MInstrumentTrack','Expected an instrument track')
        f=_DeviceFields(a.view,start,stop)
        f.locations,f.strings={},[]
        need(f.num(2)==1 and f.text()[0]=='VST Multitrack' and f.num(4)==8,'Unexpected instrument format')
        f.num(4)
        root=Element('device')
        f.fields(root)
        return root


def saved_mix(root):
    from native_mixer import _standard_pan
    from plugin_xml import value
    def field(key, child):
        return value(root.find(f'member[@name="{key}"]'),child)
    panner=root.find('member[@name="Panner"]')
    try: pan=_standard_pan(panner)
    except (ValueError,TypeError): pan=None
    layout=() if panner is None else tuple(e.get('value') for e in panner.findall(
        'list[@name="Audio Input Arrangement"]/item/list[@name="Type"]/item'))
    try: fader=float(field('Volume','AnchorValue'))
    except (TypeError,ValueError): fader=None
    if fader is not None and not math.isfinite(fader): fader=None
    return dict(fader_db=fader, pan=pan, pan_range=[-10,10], pan_law=None,
                panner=value(panner,'Plugin Name'), panner_input_channels={('0',):1,('1','2'):2}.get(layout),
                output_bus_id=field('OutputBusValue','Value'), automation_read=None,
                scope='saved_static_only', output_routing_rendered=False)


def plan(path,track,chain,*,channel_info=None,inspect_slot=None):
    from plugin_xml import read_inserts, value
    if path.suffix.lower() in AUDIO:
        return []
    index=int(track['track_id'].split('-')[1])
    result=[]
    if track['type']=='instrument':
        _,(info,state)=source_state(path,track['track_id'])
        result.append(dict(slot=-1,cid=info['cid'],name=info['plugin'],state=state))
    if chain=='saved' or channel_info is not None:
        root=get_saved_channel(path,index,track['type'])
        if channel_info is not None: channel_info.update(saved_mix(root))
    if chain=='saved':
        folder=root.find('member[@name="InsertFolder"]')
        need(folder is not None,'Missing saved insert rack')
        # Ignore the monitor even when installed post-fader. Keep slot indexes intact.
        if value(folder,'Bypass','0')=='1':
            return result
        slots=folder.findall('list[@name="Slot"]/item')
        if inspect_slot is not None:
            # Only invoked for a read-only QDP1 request. No audio, routing or
            # output-channel assumptions are needed to inspect this state.
            from plugin_xml import component_state
            need(0<=inspect_slot<len(slots),'No such saved insert slot')
            node=slots[inspect_slot].find('member[@name="Plugin"]')
            need(node is not None and value(node,'Active','1')=='1','Missing or inactive insert')
            uid=cid(value(node.find('member[@name="Plugin UID"]'),'GUID',''))
            comp=node.find('bin[@name="audioComponent"]')
            need(uid!=MONITOR and comp is not None,'Not an inspectable VST3 insert')
            preset=component_state(node,uid,comp)
            _,chunks=parse_preset(preset)
            result.append(dict(slot=inspect_slot,cid=uid,name=value(node,'Plugin Name','Unknown plugin'),
                               state=preset if any(chunks.values()) else b'',inspection_only=True))
            return result
        for slot in slots:
            plugin=slot.find('member[@name="Plugin"]')
            if plugin is not None and (value(plugin,'Active','1')=='0' or
                    value(plugin.find('member[@name="Plugin UID"]'),'GUID','').upper()==MONITOR):
                slot.clear()
        for item in read_inserts(folder,allow_mono_main=True,preview=True):
            if not item['enabled'] or item['bypassed'] or item['cid']==MONITOR:
                continue
            preset=from_envelope(item['preset'])
            _,chunks=parse_preset(preset)
            # Empty Comp and Cont are the factory-default marker created by native_create.
            state=preset if chunks.get(b'Comp') or chunks.get(b'Cont') else b''
            result.append(dict(slot=item['slot'],cid=item['cid'],name=item['name'],state=state,
                               input_channels=item['input_channels'],output_channels=item['output_channels']))
    return result


def effects(extra):
    need(isinstance(extra,list) and len(extra)<=4,'Choose 0 to 4 preview inserts')
    result=[]
    for i,item in enumerate(extra):
        need(type(item)==dict and set(item)<= {'cid','preset'} and 'cid' in item,'Expected cid and optional preset')
        uid=cid(item['cid'])
        need(uid!=MONITOR,'Listening VST3 is unnecessary in an offline chain')
        state=b''
        if 'preset' in item:
            p=local(item['preset'],{'.vstpreset'})
            need(p.stat().st_size<=256*1024*1024,'Preset too large')
            state=p.read_bytes()
            need(parse_preset(state)[0]==uid,'Preset belongs to a different plugin')
        result.append(dict(slot=100+i,cid=uid,name='preview '+str(i),state=state))
    return result


def execute_stage(spec,pcm,notes,rate,frames,start,bpm,edits,inspect=False,*,observer=None,controls=(),consume=None):
    import numpy as np
    need(inspect or not spec.get('inspection_only'),'This plugin state was loaded for inspection only')
    name='QQDaddyInstrument.exe' if os.name=='nt' else 'QQDaddyInstrument'
    binary=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host'/name
    if not getattr(sys,'frozen',False) and os.environ.get('QQ_DADDY_INSTRUMENT_HOST'):
        binary=Path(os.environ['QQ_DADDY_INSTRUMENT_HOST'])
    try:
        module=resolve_module(spec['cid'],spec.get('plugin_path'))
    except ValueError as exc:
        raise ValueError('No unique installed VST3 for '+spec['cid']+'. Check the local Steinberg plugin cache.') from exc
    need(module.is_absolute() and not module.as_posix().startswith('//'),'Requires a local VST3')
    need(binary.is_file(),'Missing isolated VST3 worker')
    synth=spec['slot']==-1
    state=spec['state']
    points=notes if synth else ()
    need(len(points)<=200000 and len(edits)<=128,'Too many events or changes')
    layout=(spec.get('input_channels',2),spec.get('output_channels',2))
    magic={(1,1):b'QDM1',(1,2):b'QDX1',(2,2):b'QDR1'}.get(layout)
    need(magic is not None and (not synth or layout==(2,2)), 'Unsupported insert arrangement')
    if not inspect and not synth:
        need(pcm.shape==(frames,layout[0]), f"Slot {spec['slot']} needs {layout[0]} input channel(s)")
    if consume is not None:
        need(synth and not inspect and observer is None,'Streaming requires an instrument')
        magic=b'QDS2'
    else:
        need(not controls,'Use continuous preview for MIDI CC')
    data=bytearray(struct.pack('<4s6I2d',b'QDP1' if inspect else magic,rate,frames,int(synth),
                               len(state),len(points),len(edits),bpm,start))
    data.extend(state)
    for event in points:
        data.extend(struct.pack('<5I',*event))
    if consume is not None:
        data.extend(struct.pack('<I',len(controls)))
        for point in controls:
            data.extend(struct.pack('<4I',*point))
    for edit in edits:
        label=edit['name'].encode('utf8')
        data.extend(struct.pack('<IdI',edit['id'],edit['value'],len(label)))
        data.extend(label)
    if consume is not None:
        from instrument_stream import run_stream
        return run_stream(binary,module,spec,data,frames,rate,len(controls),consume)
    if not inspect and not synth:
        data.extend(memoryview(np.ascontiguousarray(pcm,dtype='<f4')).cast('B'))
    if observer is not None:
        need(not synth and not inspect,'Display requires an audio insert')
        try:
            from offline_display import observe
            rendered,delay,details,pictures=observe(module,spec['cid'],data,rate,frames,observer)
        except (ValueError,OSError,subprocess.SubprocessError,struct.error) as exc:
            # A missing/broken editor must never block a normal dry-run of the effect.
            observer.update(result=dict(status='unsupported',reason=str(exc)[:240],
                            audio_fallback=True),images=[])
        else:
            data.clear()
            observer.update(result=dict(details,audio_fallback=False),images=pictures)
            return rendered[:,:layout[1]],delay
    try:
        proc=subprocess.run([str(binary),'--render',str(module),spec['cid']],input=data,
                            env=dict(os.environ, QQ_DADDY_RENDER_TRACE='1'),
                            capture_output=True,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as e:
        raise ValueError('Isolated VST3 render timed out. No preview retained.') from e
    finally:
        data.clear()
    if proc.returncode:
        log=proc.stderr.decode('utf8','replace')
        stage=next((s[11:][:48] for s in reversed(log.splitlines()) if s.startswith('QD render: ')), 'unknown')
        desc=log.rpartition('Render failed: ')[2].strip()[:240] if 'Render failed: ' in log else ''
        code=f'{proc.returncode} (0x{proc.returncode & 0xffffffff:08X})'
        request='parameter inspection' if inspect else f'requested {layout[0]}->{layout[1]}'
        raise ValueError(f"{spec['name']} failed in the isolated host: {code}, slot {spec['slot']}, "
                         f"{request}, last stage: {stage}. "
                         + (desc+' ' if desc else '') + 'No preview delivered. See the offline instrument guide.')
    if inspect:
        need(proc.stdout.startswith(b'QDP1'),'Invalid plugin parameter reply')
        return json.loads(proc.stdout[4:])
    need(len(proc.stdout)==8+8*frames and proc.stdout[:4]==b'QDR1','Incomplete offline render')
    return np.frombuffer(proc.stdout,dtype='<f4',offset=8).reshape(-1,2)[:,:layout[1]],struct.unpack_from('<I',proc.stdout,4)[0]


def read_slice(path,first,count,rate,*,channels=2):
    import soundfile as sf
    import numpy as np
    with sf.SoundFile(str(path)) as src:
        need(1<=src.channels<=2 and 8000<=src.samplerate<=192000,'Requires mono or stereo audio')
        lo=round(first*src.samplerate/rate)
        need(0<=lo<len(src),'Requested start is outside the audio file')
        src.seek(lo)
        buf=src.read(math.ceil(count*src.samplerate/rate),dtype='float32',always_2d=True)
        if src.samplerate!=rate:
            import soxr
            buf=soxr.resample(buf,src.samplerate,rate,quality='HQ')
        if channels==1:
            need(buf.shape[1]==1,'Cannot silently downmix stereo media into a mono insert')
        elif buf.shape[1]==1:
            buf=np.repeat(buf,2,axis=1)
        return buf[:count]


def material(path,track,first,count,rate,notes_limit=100000,*,channels=2,report=None):
    import numpy as np
    from native_events import read_native_events
    from ace_conductor import Conductor
    from native_inventory import read_project_timing
    need(channels in (1,2),'Expected one or two input channels')
    audio=np.zeros((count,channels),dtype=np.float32)
    warnings=[]
    points=[]
    end=first+count
    if path.suffix.lower() in AUDIO:
        piece=read_slice(path,first,count,rate,channels=channels)
        audio[:len(piece)]=piece
        if len(piece)<count:warnings.append('Source ended during the segment. Remainder padded with silence.')
        return audio,points,120.,warnings
    clock=Conductor(read_project_timing(path,include_map=True))
    idx=int(track['track_id'].split('-')[1])
    tracks,_=read_native_events(path,clock=clock,only_index=idx,preview=True)
    src=next((t for t in tracks if t['_native_index']==idx),None)
    need(src,'Saved track could not be decoded')
    need(src['name']==track['name'],'Track selection changed')
    warnings.append('Isolated track before channel fader. No other tracks, sends, master processing, automation or external routing.')
    if len(clock.rows)>1:
        warnings.append('Note times use saved tempo map. Tempo-synced inserts receive only the initial fixed tempo.')
    if track['type']=='instrument':
        warnings.append('Stereo instrument output, notes on MIDI channel 1. CC, expression, keyswitch maps and non-note events are not reconstructed.')
    prev_end=-1
    next_id=0
    for event_index,e in sorted(enumerate(src['events'],1),key=lambda pair:pair[1]['start']):
        if not e.get('enabled',True):continue
        begin=round(e['start']*rate)
        stop=round((e['start']+e['duration'])*rate)
        if stop<=first or begin>=end:continue
        if track['type']=='instrument':
            for n in e['notes']:
                left=e['start_tick']+n['pos']
                on=round(clock.time(left)*rate)-first
                off=round(clock.time(left+n['dur'])*rate)-first
                if off<=0 or on>=count or off<=on:continue
                if on<0:
                    warnings.append('Sustained note started before preroll and was retriggered.')
                need(next_id<notes_limit,'Too many notes')
                points.append((max(0,on),n['pitch'],n['velocity'],next_id,0))
                if off<count:points.append((off,n['pitch'],0,next_id,0))
                next_id+=1
            continue
        label=f"{track['track_id']} event {event_index} ({e.get('name','')})"
        need(not e.get('_native_segments'),label+': multiple media segments need an independent rendered copy')
        need(not e.get('_preview_unsupported'),label+': unsupported clip processing '+str(e.get('_preview_unsupported')))
        codes={item['code'] for item in e.get('losses',[])}
        need('processing_flags' not in codes,label+': unresolved native processing flags')
        if codes-{'volume_envelope_linear','volume_envelope_curve','polarity','gain_range'}:
            warnings.append(label+': unrepresented metadata or processing. Verify in the DAW.')
        env=e.get('_native_volume_envelope',[])
        if env:
            need('volume_envelope_curve' not in codes and all(not p.get('shape') and 'curve_data_hex' not in p
                 and math.isfinite(p['frame']) and math.isfinite(p['amplitude']) and p['amplitude']>=0 for p in env)
                 and all(a['frame']<b['frame'] for a,b in zip(env,env[1:])),
                 label+': curved or unordered clip envelope cannot be reproduced. Use a separate bounce.')
        if report is not None:
            report['events']+=1
            report['linear_envelope_points']+=len(env)
            if e.get('channels')==1 and channels==2: report['mono_on_stereo']=True
            if e.get('channels')==2: report['stereo_media']=True
        lo,hi=max(first,begin),min(end,stop)
        if lo<prev_end:warnings.append('Overlapping audio events were summed. Host lane priority may differ.')
        prev_end=max(prev_end,hi)
        media_start=round(e['offset']*rate)+lo-begin
        piece=read_slice(local(str(e['path']),AUDIO|{'.wave'}),media_start,hi-lo,rate,channels=channels)
        need(len(piece)>=hi-lo-1,label+': incomplete media for saved event')
        gain=e.get('_preview_linear_gain')
        if gain is None: gain=10**(e.get('gain',0)/20)
        piece*=(-1 if e.get('_native_inverted') else 1)*gain
        if env:
            # Both knots and the origin are in native source frames. Neither
            # preroll nor starting the preview inside an event resets the ramp.
            source_rate=e['sample_rate']
            positions=(np.arange(len(piece),dtype=np.float64)*source_rate/rate +
                       round(media_start*source_rate/rate)-e.get('_native_envelope_origin',0))
            piece*=np.interp(positions,[p['frame'] for p in env],[p['amplitude'] for p in env])[:,None]
        for key in ('fade_in','fade_out'):
            f=e.get(key) or {}
            length=round(f.get('length',0)*rate)
            if not length:continue
            x=np.arange(lo,lo+len(piece))
            t=(x-begin if key=='fade_in' else x-(stop-length))/length
            if f.get('points'):
                coords,levels=zip(*f['points'])
                amount=np.interp(t,coords,levels)
            else:
                amount=np.clip(t if key=='fade_in' else 1-t,0,1)
            piece*=amount[:,None]
        audio[lo-first:lo-first+len(piece)]+=piece
    points.sort(key=lambda entry:(entry[0],entry[2]!=0))
    from bisect import bisect_right
    row=max(0,bisect_right(clock.seconds,first/rate)-1)
    return audio,points,60/clock.rows[row][0],list(dict.fromkeys(warnings))
