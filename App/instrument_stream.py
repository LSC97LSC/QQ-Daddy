"""Continuous instrument preview. Never restart the sampler at transport chunk boundaries."""
import os
import struct
import subprocess
import threading
from collections import deque
from native_events import need

# Conservative RIFF/WAVE PCM16 stereo ceiling at 48 kHz. No duration-sized CLI allocation.
MAX_SECONDS=(2**32-4096)//(48000*4)
MAX_CC=250000


def run_stream(binary,module,spec,data,frames,rate,cc_count,consume):
    """Read exactly one reply. A valid prefix or a WAV header is never success."""
    tail=deque(maxlen=8)
    expired=threading.Event()
    with subprocess.Popen([str(binary),'--render',str(module),spec['cid']],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                          env=dict(os.environ,QQ_DADDY_RENDER_TRACE='1')) as proc:
        def drain():
            for chunk in iter(lambda:proc.stderr.read(4096),b''):
                tail.append(chunk)
        def timeout():
            if proc.poll() is None:
                expired.set()
                proc.kill()
        reader=threading.Thread(target=drain,daemon=True)
        reader.start()
        guard=threading.Timer(120+frames/rate,timeout)
        guard.daemon=True
        guard.start()
        try:
            try:
                proc.stdin.write(data)
                proc.stdin.close()
            except BrokenPipeError:
                pass
            finally:
                data.clear()
            header=proc.stdout.read(12)
            good=len(header)==12 and header[:4]==b'QDS2'
            received=0
            if good:
                delay,n=struct.unpack_from('<II',header,4)
                need(n==cc_count,'Incomplete MIDI CC receipt')
                import numpy as np
                while received<frames:
                    count=min(frames-received,16384)
                    raw=proc.stdout.read(count*8)
                    if len(raw)!=count*8:break
                    consume(np.frombuffer(raw,dtype='<f4').reshape(count,2))
                    received+=count
                need(not proc.stdout.read(1),'Unexpected extra audio bytes')
            elif header:
                raise ValueError('Unexpected instrument stream header. Check the matching instrument worker.')
            code=proc.wait()
            reader.join()
            need(not expired.is_set(),'Isolated VST3 render timed out. No preview retained.')
            if code:
                log=b''.join(tail).decode('utf8','replace')
                stage=next((s[11:][:48] for s in reversed(log.splitlines()) if s.startswith('QD render: ')),'unknown')
                detail=log.rpartition('Render failed: ')[2].strip()[:240] if 'Render failed: ' in log else ''
                raise ValueError(f"{spec['name']} failed in the isolated host: {code} (0x{code & 0xffffffff:08X}), "
                                 f"last stage: {stage}. {detail} No preview delivered. See the offline instrument guide.")
            need(good and received==frames,'Incomplete instrument audio stream')
            return None,delay
        finally:
            guard.cancel()
            if proc.poll() is None:proc.kill()
            proc.wait()
            reader.join()


def saved_sequence(path,track_id,start,frames,pre,rate):
    from native_inventory import read_project_timing
    from native_events import read_native_events
    from ace_conductor import Conductor
    from bisect import bisect_right
    import re
    need(path.suffix.lower() in ('.cpr','.npr') and re.fullmatch(r'track-\d+',track_id),
         'from_track requires a saved CPR/NPR instrument track')
    idx=int(track_id[6:])
    clock=Conductor(read_project_timing(path,include_map=True))
    tracks,warnings=read_native_events(path,clock=clock,only_index=idx,preview=True,with_cc=True)
    track=next((t for t in tracks if t['_native_index']==idx and t['type']=='midi'),None)
    need(track and not track.get('patterns'),'Expected ordinary MIDI parts on the instrument track')
    rows=[]
    controls=[]
    for part in track['events']:
        if not part['enabled']:continue
        def sample(t):return round(clock.time(part['start_tick']+t)*rate)
        for n in part['notes']:
            rows.append((sample(n['pos']),sample(n['pos']+n['dur']),n))
        for pt in part['cc']:
            controls.append((sample(pt['pos']),pt))
    # Replay the actual attack of any note already held at the left edge.
    first=start-pre
    end=start+frames
    for on,off,n in rows:
        if on<first and off>start:first=on
    notes=[(on-first,min(end-1,off)-first,n) for on,off,n in rows if first<=on<end and off>first]
    need(any(on<end and off>start for on,off,n in rows),'No enabled notes overlap the requested track range')
    # Chase one value per controller, then apply the in-range events in source order.
    chase={}
    active=[]
    for at,pt in sorted(controls,key=lambda p:p[0]):
        if at>=end:break
        need(pt['controller']<120,'MIDI channel mode messages cannot be auditioned')
        if at<=first:chase[pt['channel'],pt['controller']]=(0,pt)
        else:active.append((at-first,pt))
    tempo=60/clock.rows[max(0,bisect_right(clock.seconds,start/rate)-1)][0]
    if len(clock.rows)>1:warnings.append('Saved tempo map used for event times. Plugin tempo sync uses the selection start tempo.')
    warnings.append('Instrument only. Check earlier keyswitches, track channel overrides, pitch bends, inserts and routing in the DAW.')
    return notes,list(chase.values())+active,start-first,tempo,warnings


def sequence(path,q,frames,rate):
    pre=round(q.get('preroll',1)*rate)
    if q.get('from_track'):
        need(not any(k in q for k in ('notes','cc','bpm')),'Use from_track alone or explicit notes with optional cc and bpm')
        notes,controls,pre,bpm,warnings=saved_sequence(path,q['track_id'],round(q.get('track_start',0)*rate),frames,pre,rate)
    else:
        need(q.get('notes') and 'track_start' not in q,'Provide notes or use from_track=true on a saved CPR/NPR')
        notes=[]
        controls=[]
        bpm=q.get('bpm',120)
        warnings=[]
        for n in q['notes']:
            on=round(n['start']*rate)
            off=round((n['start']+n['duration'])*rate)
            need(0<=on<off<=frames,'Note lies outside the preview')
            notes.append((on+pre,min(frames-1,off)+pre,n))
        for pt in q.get('cc',[]):
            at=round(pt['time']*rate)
            need(0<=at<frames,'CC lies outside the preview')
            controls.append((at+pre,pt))
    need(frames+pre<=0x7fffffff and len(notes)<=100000 and len(controls)<=MAX_CC,'Reduce event count or range')
    points=[]
    for i,(on,off,n) in enumerate(notes):
        ch=n.get('channel',1)-1
        need(0<=ch<16 and 0<=on<off<frames+pre and 0<n['velocity']<=127,'Invalid MIDI note or zero length at sample precision')
        points.extend([(on,n['pitch'],n['velocity'],i,ch),(off,n['pitch'],0,i,ch)])
    points.sort(key=lambda e:(e[0],e[2]!=0,e[3]))
    lanes={}
    for at,pt in controls:
        key=(at,pt['controller'],pt.get('channel',1)-1)
        need(0<=key[2]<16 and 0<=key[1]<120 and 0<=pt['value']<=127,'Invalid MIDI CC')
        need(key not in lanes or lanes[key]==pt['value'],'Conflicting CC values at one sample on the same MIDI channel')
        lanes[key]=pt['value']
    return points,[(at,cc,v,ch) for (at,cc,ch),v in sorted(lanes.items())],pre,bpm,warnings
