"""Strict, opt-in rescue of lost MIDI controllers in otherwise matching saved Parts."""
from collections import Counter
import hashlib
import math
import os
from pathlib import Path
from native_archive_graph import ArchiveGraph
from native_cc import encode_cc, event_types
from native_create import keys, path_value, text
from native_document import pack
from native_events import Arrangement, need
from native_parts import Lane, _check_part, _original_bytes, output_info


def _file(value):
    from native_arrange import NATIVE
    p=Path(text(value))
    need(not str(p).replace('\\','/').startswith('//') and not p.is_symlink(),
         'Use a local saved project, not a link or network path')
    return path_value(value,NATIVE)


def _digest(a):
    return hashlib.sha256(a.mapping).hexdigest()


def _refs(g):
    return Counter(n for slots in g._entries.values() for _,_,n in slots)


def _lane(a,g,tree,refs,tid,name):
    t=tree.by_id.get(text(tid))
    need(t is not None and t.name==name, 'Track name or ID changed: '+tid)
    lane=Lane(a,t)
    lane.bind(g,refs)
    need(lane.parts,'No saved MIDI Part: '+tid)
    return lane


def _selection(lane,ids):
    """Reject overlapping material even when only one side of the overlap was selected."""
    parts=[]
    end=selected_end=-math.inf
    for p in lane.parts:
        need(math.isfinite(p.start) and math.isfinite(p.length) and p.length>0,
             'Invalid Part bounds: '+p.ident)
        selected=ids is None or p.ident in ids
        need(p.start >= (end if selected else selected_end),
             'Overlapping MIDI Parts. Isolate the intended material first: '+p.ident)
        end=max(end,p.start+p.length)
        if selected:
            selected_end=end
            parts.append(p)
    need(parts and (ids is None or len(parts)==len(ids)), 'Part ID missing on '+lane.track.id)
    return parts


def _read(a,g,refs,lane,p):
    rows,spans,at=_check_part(a,g,refs,lane,p)
    need(all(r.kind in ('note','cc') and math.isfinite(r.tick) and
             p.start<=r.tick<p.start+p.length for r in rows),'Unsupported or out-of-range event: '+p.ident)
    need(any(r.kind=='note' for r in rows),'No note anchor in '+p.ident)
    need('MMidiController' in event_types(g,p.inner),'Missing native controller declaration: '+p.ident)
    return rows,spans,at


def _signature(r):
    v=r.values
    need(0<=v['pitch']<=127 and 1<=v['velocity']<=127 and
         math.isfinite(v['end_tick']) and v['end_tick']>r.tick,'Invalid MIDI note')
    return round(r.tick,6),round(v['end_tick'],6),v['pitch'],v['velocity']


def _cc_key(r):
    v=r.values
    v7=v['value']
    hi=v.get('high_resolution',v7/127)
    need(0<=v7<=127 and 0<=v['controller']<=127 and math.isfinite(hi) and 0<=hi<=1,
         'Invalid CC data or precision')
    return round(r.tick,7),v['channel'],v['controller']


def _match_parts(lane,donor,spec,mode):
    if mode=='strict':
        need('parts' not in spec and len(lane.parts)==len(donor.parts)==1,
             'Strict mode requires one independent Part per track. Check missing_only for multiple Parts.')
    if 'parts' not in spec:
        return _selection(lane,None),_selection(donor,None),None
    pairs=spec['parts']
    need(isinstance(pairs,list) and 1<=len(pairs)<=4096,'List 1 to 4096 explicit Part pairs')
    ids={}
    for pair in pairs:
        keys(pair,'part_id reference_part_id')
        k=text(pair.get('part_id'))
        need(k not in ids,'Repeated target Part: '+k)
        ids[k]=text(pair.get('reference_part_id'))
    other_ids=set(ids.values())
    need(len(other_ids)==len(ids),'Repeated reference Part')
    return _selection(lane,ids),_selection(donor,other_ids),ids


def _rewrite(g,p,rows,spans,at,patches,controls):
    """Copy existing bytes verbatim, except for explicitly matched note channel bytes."""
    need(len(rows)+len(controls)<=1_000_000,'Too many events in '+p.ident)
    payload=bytearray()
    added={}
    j=0
    for i in range(len(rows)+1):
        limit=rows[i].tick if i<len(rows) else math.inf
        while j<len(controls) and controls[j][0]['start_tick']<=limit:
            c,precise=controls[j]
            added[i+j]=(c,precise)
            raw=encode_cc(c,c['start_tick']-p.start)
            payload.extend(raw[:-8]+pack('d',precise))
            j+=1
        if i<len(rows):
            lo,hi=spans[i]
            raw=g.data[lo:hi]
            if i in patches:
                need(raw[0]==144 and raw[9]==rows[i].values['channel']-1,'Unexpected native MIDI note bytes')
                raw=raw[:9]+bytes([patches[i]-1])+raw[10:]
            payload.extend(raw)
    n=len(rows)+j
    g.replace_range(at,at+4,[pack('I',n)])
    g.replace_range(spans[0][0],p.stop,[bytes(payload)])

    def verify(saved,ng,counts,lane,actual):
        after,loc,num=_read(saved,ng,counts,lane,actual)
        need(len(after)==n and actual.start==p.start and actual.length==p.length,'Saved Part differs: '+p.ident)
        orig=0
        for k,row in enumerate(after):
            if k in added:
                c,precise=added[k]
                need(row.kind=='cc' and all(row.values[key]==c[key] for key in ('channel','controller','value'))
                     and abs(row.tick-c['start_tick'])<1e-6 and row.values.get('high_resolution')==precise,
                     'Saved reference CC differs: '+p.ident)
            else:
                old=rows[orig]
                expected=dict(old.values,channel=patches[orig]) if orig in patches else old.values
                need(row.kind==old.kind and row.values==expected,'Existing event changed: '+p.ident)
                orig+=1
        need(orig==len(rows) and ng.data[loc[0][0]:actual.stop]==payload,'Saved event bytes differ: '+p.ident)
        ng.replace_range(num,num+4,[pack('I',len(rows))])
        ng.replace_range(loc[0][0],actual.stop,[g.data[spans[0][0]:p.stop]])
    return verify


def _pair(a,g,tree,refs,d,h,other,foreign,spec,channels,mode,writing):
    from bisect import bisect_right
    name=text(spec.get('expect_name'))
    tid=text(spec.get('track_id'))
    rid=text(spec.get('reference_track_id'))
    lane=_lane(a,g,tree,refs,tid,name)
    donor=_lane(d,h,other,foreign,rid,name)
    parts,donors,ids=_match_parts(lane,donor,spec,mode)
    need(max(len(parts),len(donors))<=4096,'Select at most 4096 Parts per track')
    notes={}
    controls={}
    for p in donors:
        events,_,_=_read(d,h,foreign,donor,p)
        for r in events:
            if r.kind=='note':
                sig=_signature(r)
                need(sig not in notes,'Ambiguous reference notes: '+p.ident)
                notes[sig]=p.ident,r.values['channel']
            else:
                key=_cc_key(r)
                need(key not in controls,'Duplicate reference CC: '+p.ident)
                controls[key]=(p.ident,r)
        need(len(controls)<=100000,'Too many reference control points: '+rid)
    need(controls,'No reference CC: '+rid)
    note_total=len(notes)
    present={}
    target=[]
    event_channels=set()
    anchors=set()
    for p in parts:
        rows,spans,at=_read(a,g,refs,lane,p)
        patches={}
        for i,r in enumerate(rows):
            if r.kind=='cc':
                need(mode!='strict','Target already has CC. Check missing_only before merging: '+p.ident)
                key=_cc_key(r)
                need(key not in present,'Duplicate target CC: '+p.ident)
                present[key]=(p.ident,r)
                event_channels.add(r.values['channel'])
            else:
                match=notes.pop(_signature(r),None)
                need(match is not None,'Note timing, pitch, duration or velocity differs: '+p.ident)
                src,ch=match
                need(ids is None or ids[p.ident]==src,'Note belongs to another reference Part: '+p.ident)
                anchors.add((p.ident,src))
                if ch!=r.values['channel']:
                    need(channels,'Note channels differ. Review before opting into restore_channels: '+p.ident)
                    patches[i]=ch
                event_channels.add(ch)
        target.append((p,rows,spans,at,patches,[]))
    need(not notes,'Missing target notes: '+tid)
    starts=[p.start for p in parts]
    conflicts=Counter()
    examples=[]
    same=precision=0
    extra=present.keys()-controls.keys()
    other_channels={(t,c) for t,ch,c in extra}
    other_times={(ch,c) for t,ch,c in extra}
    # Never duplicate a user-edited point under another channel, or silently
    # replace a moved point. Other lanes can contain arbitrary local edits.
    for key,(src,r) in controls.items():
        tick,ch,cc=key
        ix=bisect_right(starts,r.tick)-1
        need(ix>=0 and r.tick<parts[ix].start+parts[ix].length,
             f'Reference CC at {r.tick} falls outside target Parts: {tid}')
        dest=parts[ix].ident
        need((dest,src) in anchors,'No shared note anchor for this control: '+dest+' / '+src)
        reason=None
        v=r.values
        fine=v.get('high_resolution',v['value']/127)
        if key in present:
            old=present[key][1].values
            if v['value']!=old['value']:
                reason='different_value'
            else:
                same+=1
                precision+=int(fine!=old.get('high_resolution',old['value']/127))
        elif (tick,cc) in other_channels:
            reason='possible_channel_change'
        elif (ch,cc) in other_times:
            reason='possible_moved_point'
        else:
            c={k:v[k] for k in ('start_tick','channel','controller','value')}
            target[ix][-1].append((c,fine))
            event_channels.add(ch)
        if reason:
            conflicts[reason]+=1
            if len(examples)<4:
                examples.append(dict(reason=reason,part_id=dest,reference_part_id=src,
                                     tick=r.tick,controller=cc,channel=ch))
    changes={}
    detail=[]
    added=changed=changed_parts=0
    for p,rows,spans,at,patches,incoming in target:
        added+=len(incoming)
        changed+=len(patches)
        if not incoming and not patches:
            continue
        changed_parts+=1
        need(len(rows)+len(incoming)<=1_000_000,'Too many events in '+p.ident)
        if len(detail)<16:
            detail.append(dict(part_id=p.ident,missing_cc=len(incoming),note_channels_changed=len(patches)))
        if writing and not conflicts:
            changes[p.ident]=_rewrite(g,p,rows,spans,at,patches,incoming)

    def verify(saved,ng,readback,counts):
        if not changes:return
        saved_lane=_lane(saved,ng,readback,counts,tid,name)
        saved_parts={p.ident:p for p in saved_lane.parts}
        for ident,fn in changes.items():
            need(ident in saved_parts,'Missing saved Part: '+ident)
            fn(saved,ng,counts,saved_lane,saved_parts[ident])
    route=output_info(a,tree.by_id[tid])
    event_channels=sorted(event_channels)
    status=('unknown' if route['output_mode']=='unknown' else
            'fixed_override' if route['output_mode']=='fixed' and event_channels!=[route['output_channel']]
            else 'consistent')
    return dict(track_id=tid,reference_track_id=rid,notes=note_total,cc=added,
                parts=len(parts),reference_parts=len(donors),changed_parts=changed_parts,
                changes=detail,changes_truncated=changed_parts>len(detail),
                reference_cc=len(controls),existing_cc=len(present),matching_cc=same,
                target_only_cc=len(extra),local_precision_kept=precision,conflicts=dict(conflicts),
                conflict_examples=examples,note_channels_changed=changed,**route,
                event_channels=event_channels,output_check=status),verify


def stage(a,g,tree,q):
    from native_arrange import TrackTree
    keys(q,'op action source source_sha256 reference reference_sha256 targets restore_channels destination mode')
    mode=q.get('mode','strict')
    need(mode in ('strict','missing_only'),'Use strict or missing_only mode')
    action=q.get('action')
    need(action in ('check','save') and (action=='save')==('destination' in q),
         'Use check without destination, or save with a new sibling destination')
    source=_file(q.get('source'))
    ref=_file(q.get('reference'))
    need(not os.path.samefile(source,ref),'The reference must be a separate saved project')
    if action=='save':
        dest=_file(q['destination'])
        need(not dest.exists() and dest.parent==source.parent and dest.suffix.lower()==source.suffix.lower(),
             'Choose a new sibling of the same file type')
    targets=q.get('targets')
    channels=q.get('restore_channels',False)
    need(isinstance(targets,list) and 1<=len(targets)<=256 and type(channels) is bool,
         'List 1 to 256 explicit target pairs and use a boolean restore_channels flag')
    need(_digest(a)==q.get('source_sha256'),'Target SHA-256 changed. Read midi_parts again.')
    rows=[]
    checks=[]
    used=set()
    donors=set()
    total=0
    with Arrangement(ref) as d:
        need(_digest(d)==q.get('reference_sha256'),'Reference SHA-256 changed. Read midi_parts again.')
        h=ArchiveGraph(d)
        other=TrackTree(d)
        refs,foreign=_refs(g),_refs(h)
        for pair in targets:
            keys(pair,'track_id reference_track_id expect_name parts')
            tid,rid=text(pair.get('track_id')),text(pair.get('reference_track_id'))
            need(tid not in used and rid not in donors,'Repeated target or reference ID')
            used.add(tid)
            donors.add(rid)
            row,check=_pair(a,g,tree,refs,d,h,other,foreign,pair,channels,mode,action=='save')
            total+=row['reference_cc']
            need(total<=100000,'Split requests larger than 100,000 CC points')
            rows.append(row)
            checks.append(check)
        need(_digest(d)==q['reference_sha256'],'Reference changed while reading')
    candidate=sum(r['cc'] for r in rows)
    problems=sum(sum(r['conflicts'].values()) for r in rows)
    reason='conflict' if problems else 'ready' if candidate or any(
        r['note_channels_changed'] for r in rows) else 'nothing_missing'
    info=dict(action=action,mode=mode,reason=reason,tracks=rows,reference_cc=total,
              added_cc=candidate if not problems else 0,candidate_cc=candidate,
              existing_cc=sum(r['existing_cc'] for r in rows),matching_cc=sum(r['matching_cc'] for r in rows),
              target_only_cc=sum(r['target_only_cc'] for r in rows),conflicting_cc=problems,
              parts=sum(r['parts'] for r in rows),changed_parts=sum(r['changed_parts'] for r in rows),
              notes=sum(r['notes'] for r in rows),
              note_channels_changed=sum(r['note_channels_changed'] for r in rows),
              track_output_changed=False,host_playback_verified=False,ppq=480,
              scope='part_events_only',cc_resolution_bits=7,copy_native_cc_precision_when_present=True,
              output_review_tracks=[r['track_id'] for r in rows if r['output_check']!='consistent'])
    if info['output_review_tracks']:
        info['output_warning']='Track outputs can override event channels on playback and MIDI export. Check the listed tracks in the host. Outputs were not changed.'
    if action=='check':
        need(_digest(a)==q['source_sha256'],'Source changed while reading')
        return dict(info,can_apply=reason=='ready',written=False,verified=False)
    need(reason=='ready','No copy saved: '+reason+'. Run check and review track details.')
    def verify(saved,ng,readback):
        counts=_refs(ng)
        for check in checks:
            check(saved,ng,readback,counts)
        need(ng.render()==_original_bytes(g),'Unrelated arrangement bytes changed. No file delivered.')
        with Arrangement(ref) as again:
            need(_digest(again)==q['reference_sha256'],'Reference changed before verification')
        return dict(info,written=True,inverse_arrangement_verified=True,refresh_ids=True)
    return verify


def check(q):
    from native_arrange import TrackTree
    with Arrangement(_file(q.get('source'))) as a:
        return stage(a,ArchiveGraph(a),TrackTree(a),q)

