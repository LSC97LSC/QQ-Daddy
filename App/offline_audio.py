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


def plan(path,track,chain):
    from plugin_xml import read_inserts, value
    if path.suffix.lower() in AUDIO:
        return []
    index=int(track['track_id'].split('-')[1])
    result=[]
    if track['type']=='instrument':
        _,(info,state)=source_state(path,track['track_id'])
        result.append(dict(slot=-1,cid=info['cid'],name=info['plugin'],state=state))
    if chain=='saved':
        root=get_saved_channel(path,index,track['type'])
        folder=root.find('member[@name="InsertFolder"]')
        need(folder is not None,'Missing saved insert rack')
        # Ignore the monitor even when installed post-fader. Keep slot indexes intact.
        if value(folder,'Bypass','0')=='1':
            return result
        for slot in folder.findall('list[@name="Slot"]/item'):
            plugin=slot.find('member[@name="Plugin"]')
            if plugin is not None and (value(plugin,'Active','1')=='0' or
                    value(plugin.find('member[@name="Plugin UID"]'),'GUID','').upper()==MONITOR):
                slot.clear()
        for item in read_inserts(folder):
            if not item['enabled'] or item['bypassed'] or item['cid']==MONITOR:
                continue
            need(item.get('source_main_layout')!='mono','Mono insert arrangement is unsupported')
            preset=from_envelope(item['preset'])
            _,chunks=parse_preset(preset)
            # Empty Comp and Cont are the factory-default marker created by native_create.
            state=preset if chunks.get(b'Comp') or chunks.get(b'Cont') else b''
            result.append(dict(slot=item['slot'],cid=item['cid'],name=item['name'],state=state))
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


def execute_stage(spec,pcm,notes,rate,frames,start,bpm,edits,inspect=False,*,observer=None):
    import numpy as np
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
    data=bytearray(struct.pack('<4s6I2d',b'QDP1' if inspect else b'QDR1',rate,frames,int(synth),
                               len(state),len(points),len(edits),bpm,start))
    data.extend(state)
    for event in points:
        data.extend(struct.pack('<5I',*event))
    for edit in edits:
        label=edit['name'].encode('utf8')
        data.extend(struct.pack('<IdI',edit['id'],edit['value'],len(label)))
        data.extend(label)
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
            return rendered,delay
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
        raise ValueError(f"{spec['name']} failed in the isolated host: {code}, last stage: {stage}. "
                         + (desc+' ' if desc else '') + 'No preview delivered. See the offline instrument guide.')
    if inspect:
        need(proc.stdout.startswith(b'QDP1'),'Invalid plugin parameter reply')
        return json.loads(proc.stdout[4:])
    need(len(proc.stdout)==8+8*frames and proc.stdout[:4]==b'QDR1','Incomplete offline render')
    return np.frombuffer(proc.stdout,dtype='<f4',offset=8).reshape(-1,2),struct.unpack_from('<I',proc.stdout,4)[0]


def read_slice(path,first,count,rate):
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
        if buf.shape[1]==1:
            buf=np.repeat(buf,2,axis=1)
        return buf[:count]


def material(path,track,first,count,rate,notes_limit=100000):
    import numpy as np
    from native_events import read_native_events
    from ace_conductor import Conductor
    from native_inventory import read_project_timing
    audio=np.zeros((count,2),dtype=np.float32)
    warnings=[]
    points=[]
    end=first+count
    if path.suffix.lower() in AUDIO:
        piece=read_slice(path,first,count,rate)
        audio[:len(piece)]=piece
        if len(piece)<count:warnings.append('Source ended during the segment. Remainder padded with silence.')
        return audio,points,120.,warnings
    clock=Conductor(read_project_timing(path,include_map=True))
    idx=int(track['track_id'].split('-')[1])
    tracks,_=read_native_events(path,clock=clock,only_index=idx)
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
    for e in sorted(src['events'],key=lambda x:x['start']):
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
        need(not e.get('_native_segments'),'Compound edit media requires a consolidated audio file')
        need(not e.get('_native_volume_envelope'),'Unsupported clip envelope. Supply consolidated audio.')
        if e.get('losses'):
            warnings.append('Clip contains unrepresented metadata or processing.')
        lo,hi=max(first,begin),min(end,stop)
        if lo<prev_end:warnings.append('Overlapping audio events were summed. Host lane priority may differ.')
        prev_end=max(prev_end,hi)
        piece=read_slice(local(str(e['path']),AUDIO|{'.wave'}),round(e['offset']*rate)+lo-begin,hi-lo,rate)
        need(len(piece)>=hi-lo-1,'Incomplete media for saved event')
        piece*=(-1 if e.get('_native_inverted') else 1)*10**(e.get('gain',0)/20)
        for key in ('fade_in','fade_out'):
            f=e.get(key) or {}
            length=round(f.get('length',0)*rate)
            if not length:continue
            if f.get('points'): warnings.append('Clip fade curve approximated linearly.')
            x=np.arange(lo,lo+len(piece))
            amount=(x-begin if key=='fade_in' else stop-x)/length
            piece*=np.clip(amount,0,1)[:,None]
        audio[lo-first:lo-first+len(piece)]+=piece
    points.sort(key=lambda entry:(entry[0],entry[2]!=0))
    from bisect import bisect_right
    row=max(0,bisect_right(clock.seconds,first/rate)-1)
    return audio,points,60/clock.rows[row][0],list(dict.fromkeys(warnings))
