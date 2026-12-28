"""Fill a user-selected host-saved arrangement skeleton, without a bundled Ableton Set."""
import json, tempfile
from pathlib import Path
from live_set import load, value, num, flag, publish, need, tempo_param, automation
from live_events import make_note,lane_xml,state,snapshot
from live_transfer import relink
from convert_project import sha,VERSION
from migration_in import Session,outputs
from migration import counts

def audio(track,media):
    import soundfile as sf,numpy as np
    events=track['events']
    files=[sf.info(e['path']) for e in events]
    rate=files[0].samplerate
    channels=files[0].channels
    need(all((f.samplerate,f.channels)==(rate,channels) for f in files),'One sample rate and channel layout per audio track')
    first=events[0]['start']
    cursor=0
    with sf.SoundFile(str(media),'x',rate,channels,subtype='FLOAT',format='WAV') as dst:
        for e in events:
            at=round((e['start']-first)*rate)
            size=round(e['duration']*rate)
            need(size>0 and at>=cursor-1 and (at+size)*channels<=300000000,'Split overlapping or oversized Live audio')
            gap=at-cursor
            while gap>0:
                n=min(gap,65536)
                dst.write(np.zeros((n,channels),'float32'))
                gap-=n
            with sf.SoundFile(e['path']) as src:
                src.seek(round(e['offset']*rate))
                for base in range(0,size,65536):
                    n=min(65536,size-base)
                    chunk=src.read(n,dtype='float32',always_2d=True)
                    need(len(chunk)==n and np.isfinite(chunk).all(),'Source range exceeds valid audio')
                    t=np.arange(base,base+n)
                    for d,k in ((t,'fade_in'),(size-1-t,'fade_out')):
                        length=e.get(k,0)*rate
                        if length:chunk*=np.clip(d[:,None]/length,0,1)
                    dst.write(chunk*e.get('item_gain',1))
            cursor=max(at,cursor)+size
    need(sf.info(str(media)).frames==cursor,'Bad Live audio length')
    return first,cursor,rate,channels

def transfer(source,parent,template,log,seed=None,original=None):
    p=Path(source).resolve(strict=True)
    need('als' in outputs(p.suffix.lower()),'Unsupported Live source')
    need(template and Path(template).suffix.lower()=='.als','请选择 Live 保存的 .als 模板，每条 MIDI 或音频轨各一个编排占位片段。')
    tpl=Path(template).resolve(strict=True)
    idx,h=load(tpl)
    d=sha(p)
    need((seed is None or h==seed) and (original is None or d==original),'Source or template changed')
    need(idx.main is not None and not idx.excluded.get('AudioClip'),'Use a clean template with no Session or take-lane audio')
    tempo=tempo_param(idx.main)
    need(tempo is not None and not automation(idx.main,tempo) and num(idx.main,'DeviceChain/Mixer/TimeSignature/Manual',201)==201,'Use a fixed 4/4 template without tempo automation')
    log('正在匹配 Live 编排模板…')
    with tempfile.TemporaryDirectory(prefix='qd-live-') as work:
        s=Session(p,Path(work))
        s.target='als'
        s.read()
        tracks=list(s.rows.values())
        found=counts(tracks)
        edits=[]
        idx.setval(edits,tempo,'Manual',s.bpm)
        scale=s.bpm/60
        slots=[]
        for kind,tag in [('midi','MidiTrack'),('audio','AudioTrack')]:
            sources=[t for t in tracks if t['type']==kind and (t.get('notes') or t.get('events'))]
            dst=[(tid,t) for tid,t in idx.tracks.items() if t.tag==tag]
            need(len(dst)==len(sources),f'Live {tag} 需要 {len(sources)} 轨，模板有 {len(dst)} 轨。')
            for tr,(tid,t) in zip(sources,dst):
                clips=[idx.byrow[k] for k,r in idx.clips.items() if r.track==tid]
                need(len(clips)==1 and not flag(clips[0],'Disabled') and not flag(clips[0],'Loop/LoopOn'),'Each track needs ONE enabled, unlooped Arrangement clip')
                c=clips[0]
                need(not c.findall('Envelopes/Envelopes/*') and not t.findall('AutomationEnvelopes/Envelopes/*'),'Use a template without automation')
                slots.append((kind,tr,tid,t,c))
        need(slots,'No tracks to export')
        folder=Path(tempfile.mkdtemp(dir=parent,prefix='QQ Daddy - ALS - '))
        dest=folder/'Project.als'
        exp={}
        for n,(kind,tr,tid,t,c) in enumerate(slots):
            for key in ('Name/UserName','Name/EffectiveName'):idx.setval(edits,t,key,tr['name'])
            idx.setval(edits,c,'Name',tr['name'],True)
            if kind=='midi':
                need(c.tag=='MidiClip' and not c.findall('Notes/PerNoteEventStore/EventLists/*'),'MIDI placeholder with note expression')
                grid={}
                new={}
                start=min(v['start'] for v in tr['notes'])*scale
                length=0.
                for i,v in enumerate(tr['notes'],1):
                    x=v['start']*scale-start
                    raw,note=make_note(i,x,v['duration']*scale,v['pitch'],v['velocity'])
                    grid.setdefault(v['pitch'],[]).append(raw)
                    length=max(length,x+note['Duration'])
                    new[i]=note
                target=c.find('Notes/KeyTracks')
                need(target is not None and not target.attrib,'Expected MIDI key tracks')
                idx.replace(edits,target,b'<KeyTracks>'+b''.join(lane_xml(i,k,grid[k]) for i,k in enumerate(sorted(grid)))+b'</KeyTracks>')
                idx.setval(edits,c,'Notes/NoteIdGenerator/NextId',len(new)+1)
                expected=state(new)
                extent=length
            else:
                need(c.tag=='AudioClip' and not flag(c,'IsWarped') and num(c,'PitchCoarse')==num(c,'PitchFine')==0,'Use unwarped, unpitched audio placeholders')
                media=folder/'Samples'/'Imported'/f'Track-{n+1:03d}.wav'
                media.parent.mkdir(parents=True,exist_ok=True)
                first,size,rate,channels=audio(tr,media)
                start=first*scale
                extent=size/rate
                length=extent*scale
                relink(idx,edits,c,str(media),dest,True)
                for key,val in [('SampleRef/DefaultDuration',size),('SampleRef/DefaultSampleRate',rate),
                                ('SampleVolume',1),('Fades/FadeInLength',0),('Fades/FadeOutLength',0)]:
                    idx.setval(edits,c,key,val,key.startswith('Fades/'))
                expected=sha(media)
            idx.timing(edits,c,start,length)
            for key,v in [('LoopStart',0),('StartRelative',0),('LoopEnd',extent),('OutMarker',extent),('HiddenLoopStart',0),('HiddenLoopEnd',extent)]:
                idx.setval(edits,c,'Loop/'+key,v,True)
            exp[tid]=kind,tr['name'],start,length,expected
        def verify(back):
            need(sha(p)==d and num(back.main,'DeviceChain/Mixer/Tempo/Manual')==s.bpm,'Bad source or tempo')
            need(len(back.clips)==len(slots),'Unexpected clip count')
            for rid,row in back.clips.items():
                kind,name,a,b,expected=exp[row.track]
                need(value(back.tracks[row.track],'Name/EffectiveName')==name and abs(row.values['start_beats']-a)<1e-7 and abs(row.values['length_beats']-b)<1e-7,'Live timing mismatch')
                if kind=='midi':need(state(snapshot(back,rid))==expected,'Live notes mismatch')
                else:need(sha(folder/row.values['relative_path'])==expected,'Live media mismatch')
        digest=publish(tpl,h,dest,idx,edits,verify)
        s.warn('实验性 ALS。固定速度，逐轨合并为一个编排片段，音频间隙补静音。保留模板设备与混音，未迁徙源设备、CC、自动化与路由。完整交付目录，需在 Live 打开检查。')
        result=dict(version=VERSION,format='als',destination=str(dest),project=str(dest),output_directory=str(folder),experimental=True,source=str(p),source_sha256=d,
             als_template_sha256=h,output_sha256=digest,source_counts=found,midi_notes=found['midi_notes'],
             audio_events=sum(v[0]=='audio' for v in slots),midi_cc=0,bpm=s.bpm,warnings=s.warnings,partial=True,
             status='partial',readback_verified=True,host_open_verified=False)
        (folder/'转换结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
        (folder/'迁徙说明.txt').write_text('\n'.join(s.warnings),'utf8')
        log('已回读 · '+str(dest))
        return result
