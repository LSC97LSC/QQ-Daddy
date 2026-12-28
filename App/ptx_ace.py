"""Translate PTX audio edits to ACE. Keep the nominal cut and all control points in the report."""
import math
from collections import Counter, defaultdict
import numpy as np
import soundfile as sf
from migration_in import need


def curve(points, begin, end):
    # PT clip gain is indexed in source samples. Fader breakpoints use session samples.
    if not points:return [(0,0.)]
    xs,ys=zip(*points)
    result=[(0,float(np.interp(begin,xs,ys)))]
    if end>begin:
        result.extend((x-begin,v) for x,v in points if begin<x<end)
        result.append((end-begin,float(np.interp(end,xs,ys))))
    return result[:1] if all(v==result[0][1] for _,v in result) else result


def splice(entry,legs,props,rate,stats,edges,frames):
    at=entry['start_sample']
    stop=at+entry['length']
    start,end=at,stop
    for side in ('in','out'):
        f=props[0].get(side)
        if any(v.get(side)!=f for v in props):
            stats['different_channel_fades']+=1
            continue
        if not f:continue
        left,right,kind,shape=f
        if kind==1:
            # Each side has to supply the full overlap from its original WAV.
            # Do not shift the source material relative to the session.
            if side=='in':
                start=max(left,0,at-min(x[1] for x in legs))
            else:
                available=min(frames[path]-off for path,off,_ in legs)
                end=min(at+available,right)
            edges[(entry['track'],left,right)].append((side,entry))
        entry['fade_'+side]=dict(start=left,end=right,kind=kind,shape=shape)
    need(0<=start<=at<stop<=end and end-start<=rate*86400,'PTX 淡化边界无效。')
    entry.update(ace_start=start,ace_end=end)


def prepare(plan,info,editable=True):
    stats=Counter()
    rate=info['sample_rate']
    frames={}
    point_count=0
    edges=defaultdict(list)
    for e,legs,props in plan:
        if e.get('reason'):continue
        for path,_,_ in legs:
            if path not in frames:frames[path]=sf.info(str(path)).frames
        point_count+=sum(len(z['gain'] or []) for z in props)+len((info['mix'][e['track']] or {}).get('volume_db',[]))
        need(point_count<=4000000,'PTX 自动化数据过密，请分段导出。')
        splice(e,legs,props,rate,stats,edges,frames)
    for (_,left,right),rows in edges.items():
        pair=dict(rows)
        if len(rows)==2 and len(pair)==2:
            incoming,outgoing=pair['in'],pair['out']
            a,b=incoming['ace_start'],outgoing['ace_end']
            if a<b and b<=incoming['ace_end'] and a>=outgoing['ace_start'] and a<=outgoing['start_sample']+outgoing['length'] and b>=incoming['start_sample']:
                incoming['fade_in']['end']=b
                outgoing['fade_out']['start']=a
                stats['crossfades']+=1
                if (a,b)!=(left,right):stats['limited_crossfades']+=1
                continue
        # If a neighbouring clip is unavailable, keep the surviving original cut.
        stats['unpaired_crossfades']+=1
        for side,e in rows:
            if side=='in':e['ace_start']=e['start_sample']
            else:e['ace_end']=e['start_sample']+e['length']
    for i,track in enumerate(info['tracks']):
        mix=info['mix'][i] or {}
        pans=mix.get('pan',[])
        if pans==[-100,100]:pan=0.
        elif pans and min(pans)==max(pans):pan=pans[0]/10.
        else:
            pan=0.
            stats['unmapped_pan_tracks']+=1
        volume=mix.get('volume_db',[[0,0.]])
        gain=max(-70.,min(6.,volume[0][1]))
        if not mix:stats['unmapped_mix_tracks']+=1
        if mix.get('mute') is None:stats['unknown_mute_tracks']+=1
        if len(set(v for _,v in volume))>1:stats['volume_envelopes']+=1
        track.update(ace_gain=gain,ace_pan=pan,ace_mute=mix.get('mute') is True)
    total=0
    for e,legs,props in plan:
        if e.get('reason'):continue
        i=e['track']
        track=info['tracks'][i]
        start,end=e['ace_start'],e['ace_end']
        delta=start-e['start_sample']
        length=end-start
        for side in ('in','out'):
            edge=e.get('fade_'+side)
            n=0 if not edge else edge['end']-start if side=='in' else end-edge['start']
            n=min(max(n,0),length)
            if n:stats['fade_'+side]+=1
            e[side+'_frames']=n
        if e['in_frames']+e['out_frames']>length:
            stats['shortened_fades']+=1
            e['in_frames']=round(length*e['in_frames']/(e['in_frames']+e['out_frames']))
            e['out_frames']=length-e['in_frames']
        if any(z['gain_missing'] for z in props):stats['unread_clip_gains']+=1
        if any(z['flag'] for z in props):stats['clip_flags']+=1
        if any(z['gain'] for z in props):stats['gain_references']+=1
        for k,(path,off,side) in enumerate(legs):
            legs[k]=(path,off+delta,side)
            need(0<=off+delta<=frames[path]-length,'PTX 淡化超出媒体长度。')
        curves=[curve(z['gain'],off,off+length-1) for z,(_,off,_) in zip(props,legs)]
        gain=max(-70.,min(30.,round(curves[0][0][1],6)))
        e['gain_curves']=[q['gain'] for q in props]
        vol=curve((info['mix'][i] or {}).get('volume_db'),start,end-1)
        if gain:stats['nonzero_clip_gains']+=1
        if len(vol)>1:stats['automated_clips']+=1
        if any(len(c)>1 for c in curves):stats['gain_envelopes']+=1
        # Media contains only the residual relative to the editable ACE knobs.
        # A 32-bit float WAV avoids clipping when a residual exceeds unity.
        dynamic=any(len(c)>1 or abs(c[0][1]-gain)>1e-6 for c in curves) or len(vol)>1 or vol[0][1]!=track['ace_gain']
        if dynamic:stats['printed_clips']+=1
        if not editable:
            e['_print']=(track['ace_pan']/10.,track['ace_mute'],e['in_frames'],e['out_frames'],length,
                         e.get('fade_in',{}).get('shape'),e.get('fade_out',{}).get('shape'))
            dynamic=True
        total+=length*max(len(legs),2 if not editable and track['ace_pan'] else 1)*(4 if dynamic else 3)
        e.update(ace_gain=gain,printed=dynamic)
        if dynamic:e['_envelope']=(curves,vol,gain+track['ace_gain'] if editable else 0.)
    info['ace_edits' if editable else 'printed_edits']=dict(stats,markers=len(info['markers']))
    info['pcm_bytes']=total


def envelope(samples,pos,controls):
    if not controls:return samples
    curves,volume,base=controls
    frames=np.arange(pos,pos+len(samples),dtype=np.float64)
    level=np.interp(frames,*zip(*volume))-base
    for side,c in enumerate(curves):
        db=level+np.interp(frames,*zip(*c))
        samples[:,side]*=np.power(10.,db/20.)
    need(np.isfinite(samples).all(),'音频包络出现非有限值。')
    return samples


def print_mix(samples,pos,settings):
    if not settings:return samples
    pan,mute,fi,fo,length,si,so=settings
    if pan:
        if samples.shape[1]==1:
            samples=np.repeat(samples,2,axis=1)
            samples*=np.array([math.cos((pan+1)*math.pi/4),math.sin((pan+1)*math.pi/4)])
        else:
            # Dual pans placed on the same side feed that side with the sum.
            mono=samples.sum(axis=1)
            samples[:,0]=mono*math.cos((pan+1)*math.pi/4)
            samples[:,1]=mono*math.sin((pan+1)*math.pi/4)
    if mute:return np.zeros_like(samples)
    time=np.arange(pos,pos+len(samples),dtype=np.float64)
    for n,x,shape in [(fi,time,si),(fo,length-1-time,so)]:
        if n:
            k=np.clip(x/max(1,n-1),0.,1.)
            if shape==2:k=np.sin(k*math.pi*.5)
            samples*=k[:,None]
    return samples


def add_markers(project,info,bpm):
    from ace_writer import new_track,create_clip
    if not info.get('markers'):return
    rate=info['sample_rate']
    lane=new_track('marker','Pro Tools')
    for marker in info['markers']:
        start=marker['start_sample']/rate
        length=(marker['end_sample']-marker['start_sample'])/rate
        ev=dict(name=marker['name'],enabled=True,start=start,duration=max(.02,length))
        c=create_clip(ev,'marker',None,None,bpm,None)
        lane['patterns'].append(c)
        project['duration']=max(project['duration'],math.ceil(c['pos']+c['clipDur'])+1920)
    project['markerTracks'].append(lane)


def verify(path,tracks,info,bpm):
    from ace_file import load_project
    d,_=load_project(path)
    need(len(tracks)==len(d['tracks']) and d['tempos'][0]['bpm']==bpm,'PTX → ACE 轨道或速度回读失败。')
    for src,tr in zip(tracks,d['tracks']):
        need((tr['name'],tr['pan'],tr['gain'],tr['mute'])==(src['name'],src['pan'],src['gain'],src['mute']),
             'PTX → ACE 推子、静音或声像回读失败。')
        need(len(src['events'])==len(tr['patterns']),'PTX → ACE 剪辑计数错误。')
        for a,c in zip(src['events'],tr['patterns']):
            need(c['name']==a['name'] and c['gain']==a['gain'] and c['fadeIn']['length']==a['fade_in']
                 and c['fadeOut']['length']==a['fade_out'] and abs(c['pos']+c['clipPos']-a['start'])<1e-7
                 and abs(c['clipDur']-a['duration'])<1e-7,'PTX → ACE 剪辑参数回读失败。')
    m=[(c['name'],c['pos']) for t in d['markerTracks'] for c in t['patterns']]
    need(m==[(r['name'],round(r['start_sample']/info['sample_rate']*bpm*8)) for r in info['markers']],
         'PTX → ACE 标记回读失败。')

