"""Loss-aware native arrangement writer for decoded timelines. No device or plug-in state."""
from pathlib import Path
import math
import struct
from collections import Counter
from native_document import Seed, Node, Abstract, string, pack, assemble
from native_score import Score, geometry
from native_events import need, Arrangement
from native_review import (midi_properties, encode_note, pack_meter_table, pack_tempo_table,
                           rebuild_signature_cache, tempo_trailer)
from native_xml import event, track, val
from parameter_native import midi_part
from native_create import _audio, text

TYPES=('MMidiNote','MMidiPolyPressure','MMidiAfterTouch','MMidiProgramChange',
       'MMidiController','MMidiPitchBend','MMidiSysex')
TAGS={'cc':176,'pitch_bend':224,'program':192}

def track_midi(seed,title,parts,extent):
    musical=[pack('I',0),seed.nodes[611],seed.nodes[708]]
    nodes=[]
    channels=set()
    for item in parts:
        raw=bytearray()
        for tick,kind,ch,x,y,duration in item['events']:
            need(0<=ch<=15 and 0<=x<=127 and 0<=y<=127 and 0<=tick<item['span'],'Invalid MIDI event')
            channels.add(ch)
            if kind=='note':
                need(y>0 and 0<duration<=item['span']-tick+1e-6,'Invalid note extent')
                raw+=encode_note(tick,ch,x,y,duration)
            else:
                raw+=pack('BdBBBHI',TAGS[kind],tick,ch,x,y,0,0)
        part=Node('MMidiPart',string(text(item['name'] or title)),*musical,
                  pack('IB',len(item['events']),len(TYPES)),Abstract('MMidiEvent'),
                  *(Node(k) for k in TYPES),bytes(raw))
        nodes.append(Node('MMidiPartEvent',geometry(2 if item.get('muted') else 0,item['start'],item['span']),
                          Abstract('MPartNode'),part,pack('I4sHq',1,b'treV',1,0)+pack('iI',-1,0)))
    listing=Node('MListNode',string(title),*musical,pack('I',len(nodes)),*nodes)
    tr=Node('MMidiTrackEvent',geometry(0,0,extent),listing,*midi_properties(seed,title))
    device=next(p for p in tr.parts if isinstance(p,Node) and p.kind=='MMidiTrack')
    raw=device.parts[0]
    need(len(raw)==70 and raw[58:]==bytes(9)+b'\xff\xff\x00','Unknown MIDI output selector')
    channel=next(iter(channels)) if len(channels)==1 else -1
    device.parts[0]=raw[:58]+pack('i',channel)+raw[62:]
    return tr

def simple_parts(t,bpm):
    rows=[]
    for n in t['notes']:
        rows.append((n['start']*bpm*8,'note',n.get('channel',1)-1,n['pitch'],n['velocity'],n['duration']*bpm*8))
    for c in t.get('cc',()):
        rows.append((c['start']*bpm*8,'cc',c['channel']-1,c['controller'],c['value'],0))
    for b in t.get('bends',()):
        rows.append((b['start']*bpm*8,'pitch_bend',b['channel']-1,b['value']&127,b['value']>>7,0))
    for p in t.get('programs',()):
        rows.append((p['start']*bpm*8,'program',p['channel']-1,p['value'],0,0))
    rows.sort(key=lambda x:(x[0],x[1]=='note'))
    return [dict(name=t['name'],start=0.,span=max(x[0]+x[-1] for x in rows)+1,events=rows)] if rows else []

def sound_channel(t,duration,warn):
    events=[]
    for a in t['events']:
        e=_audio({k:v for k,v in a.items() if k in ('name','path','start','duration','offset','enabled','fade_in','fade_out')})
        x=event(e['path'],e['name'],e['start'],e['duration'],e['offset'],e['enabled'],e['fade_in'],e['fade_out'])
        gain=a.get('item_gain',1.)
        need(math.isfinite(gain) and 0<=gain<=32,'Audio clip gain out of range')
        val(x,'Volume',gain)
        events.append(x)
    vol=t.get('volume',1.)
    db=20*math.log10(vol) if vol>0 else -math.inf
    if not -20.0000001<=db<=1e-7:
        warn(t['name']+'：推子超出已校准的 -20 至 0 dB，原值另记，目标推子用 0 dB。')
        db=0
    fader=24517 if abs(db)<1e-7 else struct.unpack('f',struct.pack('f',685.1803826148858*db+24516.60714534251))[0]
    channel=track(text(t['name']),db,events,muted=t.get('muted',False) or vol==0,fader=fader)
    pan=t.get('pan',0.)
    if pan:
        from native_mixer import _standard_pan
        p=channel.find('obj[@name="Track Device"]/member[@name="DeviceAttributes"]/member[@name="Panner"]')
        _standard_pan(p)
        need(-1<=pan<=1,'Invalid balance')
        blob=p.find('bin[@name="audioComponent"]')
        blob.text=(pack_pan(pan)+bytes.fromhex(blob.text)[4:]).hex()
        need(abs(_standard_pan(p)/10-pan)<1e-6,'Pan encoding failed')
    val(channel,'Length',duration)
    return channel

def pack_pan(v):
    return struct.pack('<f',(v+1)/2)

def _group_tracks(tracks,nodes,ends,duration):
    """Replace only verified, region-free headers. Preserve preorder in the ID registry."""
    from native_folder_shape import folder_track
    expected=[]
    def group(first,last,parents):
        result=[]
        i=first
        while i<=last:
            tr=tracks[i-1]
            name=text(tr['name'])
            if i in ends:
                stop=ends[i]
                need(i<stop<=last and not tr.get('parts') and not tr.get('events') and len(parents)<32,
                     'Invalid native folder boundary')
                expected.append(('MFolderTrack',name,parents))
                children=group(i+1,stop,parents+(name,))
                nodes[i-1]=folder_track(name,children,duration)
                result.append(nodes[i-1])
                i=stop+1
            else:
                expected.append((nodes[i-1].kind,name,parents))
                result.append(nodes[i-1])
                i+=1
        return result
    roots=group(1,len(tracks),())
    need(sum(k=='MFolderTrack' for k,_,_ in expected)==len(ends),'Unbound folder')
    return roots,expected


def write(dest,tracks,bpm,warn,tempos=None,meters=None,*,folder_ends=None):
    """Absolute project ticks and local ticks are both in 480 PPQ."""
    from native_clock import requested_table
    from native_archive_graph import ArchiveGraph
    from native_inventory import read_project_timing
    from native_events import read_native_events
    from native_mixer import read_native_mixer
    seed=Seed()
    seed.index['versions'].update(MMidiTrackEvent=4,MMidiPartEvent=2,MMidiPart=2,MPartNode=0,
                                  MMidiEvent=2,MMidiNote=1,MInstrumentTrackEvent=4,MInstrumentTrack=10)
    seed.index['versions'].update({k:0 for k in TYPES[1:]})
    tempos=tempos or [(0,bpm)]
    meters=meters or [(0,4,4)]
    need(len(tracks)<=4096 and tempos[0]==(0,bpm) and meters[0][0]==0,'Invalid timeline')
    tempo=requested_table(dict(tempos=[dict(tick=t,bpm=b) for t,b in tempos]),'tempos')
    seed.edits[619]=(651,[pack_tempo_table(tempo)+pack('fH',bpm,0)])
    seed.edits[669]=(673,[tempo_trailer(len(tempo))])
    seed.edits[716]=(736,[pack_meter_table(meters)])
    seed.edits[794]=(1055,[rebuild_signature_cache(seed.data[794:1055],meters)])
    end=0.
    for t in tracks:
        if t['type']=='midi':
            if 'parts' not in t:t['parts']=simple_parts(t,bpm)
            end=max([end]+[a['start']+a['span'] for a in t['parts']])
    now=sum((x2-x)/(b*8) for (x,b),(x2,_) in zip(tempos,tempos[1:]))
    last,b=tempos[-1]
    dur=max(30,math.ceil(now+max(0,end-last)/(8*b)+5),
            math.ceil(max((x['start']+x['duration'] for t in tracks for x in t.get('events',[])),default=0)+5))
    extent=math.ceil(last+(dur-now)*b*8)
    need(dur<=86410 and extent>=end,'Timeline too long')
    score=Score.for_tracks(dur,seed)
    nodes=[track_midi(seed,text(t['name']),t['parts'],extent) if t['type']=='midi'
           else score.track(sound_channel(t,dur,warn)) for t in tracks]
    if folder_ends:
        roots,expected=_group_tracks(tracks,nodes,folder_ends,dur)
        raw=assemble(dest,roots,score.media,dur,bpm,[],seed,track_table=nodes)
    else:
        raw=assemble(dest,nodes,score.media,dur,bpm,[],seed)
    with dest.open('xb') as f:f.write(raw)
    history=Counter()
    with Arrangement(dest) as a:
        need(ArchiveGraph(a).render()==bytes(a.view),'Native structure mismatch')
        wanted=tracks
        if folder_ends:
            from native_arrange import TrackTree
            checked=[(tr.row[0],tr.name,tr.row[6]) for tr in TrackTree(a).by_id.values() if not tr.protected]
            need(checked==expected,'Native folder ancestry or order mismatch')
            wanted=[t for i,t in enumerate(tracks,1) if i not in folder_ends]
        rows=[r for r in a.track_rows() if r[0] in ('MAudioTrackEvent','MMidiTrackEvent')]
        need(len(rows)==len(wanted),'Native track count mismatch')
        for t,(kind,_,s,e,*_) in zip(wanted,rows):
            _,name,attrs,limit=a.archive.node(s,e)
            need(name==text(t['name']),'Native track name mismatch')
            if t['type']!='midi':continue
            ev=list(a.events(attrs,limit))
            need(len(ev)==len(t['parts']),'Native part count mismatch')
            for part,(_,start,stop,_,_) in zip(t['parts'],ev):
                flags,origin,length,offset=a.geometry(start,stop)
                need(origin==part['start'] and length==part['span'] and not offset and
                     bool(flags&2)==bool(part.get('muted')),'Native part bounds mismatch')
                items=midi_part(a,'check',name,start,stop,0)
                need(len(items)==len(part['events']),'Native event count mismatch')
                for row,(tick,k,ch,x,y,l) in zip(items,part['events']):
                    v=row.values
                    need(row.kind==k and v['channel']==ch+1 and abs(row.tick-origin-tick)<1e-6,
                         'MIDI channel or position mismatch')
                    if k=='note':need((v['pitch'],v['velocity'])==(x,y) and abs(v['end_tick']-row.tick-l)<1e-6,'Note mismatch')
                    elif k=='cc':need((v['controller'],v['value'])==(x,y),'CC mismatch')
                    elif k=='program':need(v['program']==x,'Program mismatch')
                    else:need(v['bend']==x+(y<<7)-8192,'Pitch bend mismatch')
                    history[k]+=1
    clock=read_project_timing(dest,include_map=True)
    got=clock['tempo_rows']
    need(list(clock['meter_rows'])==meters,'Meter map mismatch')
    need(len(got)==len(tempos) and all(abs(r[2]-t)<.01 and abs(60/r[0]-v)<.001 for r,(t,v) in zip(got,tempos)),'Tempo map changed')
    if any(t['type']=='audio' for t in tracks):
        audio=[t for t in tracks if t['type']=='audio']
        from ace_conductor import Conductor
        reloaded,_=read_native_events(dest,clock=Conductor(clock))
        saved=[t for t in reloaded if t['type']=='audio']
        mix=read_native_mixer(dest,static_only=True)[0]
        need(len(audio)==len(saved)==len(mix),'Audio channel count mismatch')
        for t,st,m in zip(audio,saved,mix):
            vol=t.get('volume',1.)
            if .1<=vol<=1:need(abs(vol-10**(m['gain']/20))<1e-5,'Volume mismatch')
            need(abs(t.get('pan',0)-m['pan']/10)<1e-5 and bool(t.get('muted',False) or vol==0)==m['mute'],'Mixer mismatch')
            need(len(t['events'])==len(st['events']),'Audio event count mismatch')
            for x,y in zip(t['events'],st['events']):
                need(Path(x['path']).resolve()==Path(y['path']).resolve() and
                     all(abs(x[v]-y[v])<x.get('_verification_seconds',.00005) for v in ('start','offset','duration')) and
                     all(abs(x.get(v,0)-y[v]['length'])<.00005 for v in ('fade_in','fade_out')) and
                     (x.get('enabled',True) and x.get('item_gain',1)>0)==y['enabled'] and
                     abs(x.get('item_gain',1)-10**(y['gain']/20))<.0004,'Audio event, gain or fade mismatch')
                history['audio']+=1
    return dict(verified_counts=dict(history),tempo_points=len(got),meter_points=len(meters),tracks=len(tracks))
