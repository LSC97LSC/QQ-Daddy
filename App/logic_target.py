"""Compare saved Logic arrangements with already written CPR/NPR. No DAW or file edits.

The portable kit supplies pages from the installed, possibly older, CLI. The
desktop CLI uses one native index instead. Neither exposes the event tuples.
"""
from collections import Counter, defaultdict
import hashlib
import math
from pathlib import Path

from logic_audit import export_parts, confirmed_folders, review_rows
from logic_media import compare_pcm
import logic_project as lp

MIDI = ('note', 'cc', 'pitch_bend', 'program')
KINDS = ('track', *MIDI, 'audio', 'tempo', 'meter')
ROLES = {'MMidiTrackEvent':'midi', 'MAudioTrackEvent':'audio', 'MFolderTrack':'folder'}
AUDIO_TOLERANCE = .00005


def file_sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def target_path(name):
    ext=Path(name).suffix.lower()
    lp.need(ext in ('.cpr','.npr'),'请选择原迁徙输出的 CPR 或 NPR。')
    return lp.location(name,ext)


def finite(value):
    lp.need(type(value) in (int,float) and math.isfinite(value),'Invalid time field')
    return value


def midi_signature(kind,v,scale):
    # Work in Logic 960 PPQ, retaining non-integral native 480 PPQ positions.
    # A changed value or duplicate counts as a difference, even if totals agree.
    start=finite(v['start_tick'])
    key=(round(start*scale,6),v['channel'])
    if kind=='note':
        length=finite(v['duration_ticks']) if 'duration_ticks' in v else finite(v['end_tick'])-start
        return key+(round(length*scale,6),v['pitch'],v['velocity'])
    if kind=='cc':return key+(v['controller'],v['value'])
    return key+(v['bend' if kind=='pitch_bend' else 'program'],)


def times_match(first,second,tolerance):
    if len(first)!=len(second):return False
    return all(len(a)==len(b) and all(abs(finite(x)-finite(y))<tolerance for x,y in zip(a,b))
               for a,b in zip(sorted(first),sorted(second)))


def part_check(tracks,target_tracks,fetch,target_sha,detail):
    """The writer preserves order and one-to-one ownership, including empty/muted parts."""
    expected_count=sum(len(t['parts']) for t in tracks)
    result=dict(status='unavailable',source=expected_count,target=None,matched=0)
    if fetch is None:return result
    info=fetch()
    if info is None:return result
    lp.need(info.get('source_sha256')==target_sha and info.get('ppq')==480,'MIDI inventory does not match target')
    rows=info['tracks']
    by_id={x['track_id']:x for x in rows}
    ids={t['id'] for t in target_tracks if ROLES[t['values']['class_name']]=='midi'}
    if len(rows)!=len(by_id) or set(by_id)!=ids or any('parts' not in x for x in rows):
        return result
    result.update(target=0,status='match',channel_selector_unchecked_rows=[])
    for n,(src,row) in enumerate(zip(tracks,target_tracks),1):
        if ROLES[row['values']['class_name']]!='midi':continue
        tid=row['id']
        wanted=src['parts']
        lane=by_id[tid]
        actual=lane['parts']
        # The generated MIDI selector must not silently override the saved
        # event channels. This does not imply any external port is connected.
        channels={ev[2]+1 for part in wanted for ev in part['events']}
        if channels:
            if lane.get('output_mode') not in ('fixed','any'):
                result['channel_selector_unchecked_rows'].append(n)
            else:
                expected=next(iter(channels)) if len(channels)==1 else None
                if (lane['output_mode']!=('fixed' if expected is not None else 'any') or
                        lane.get('output_channel')!=expected):
                    detail(n)['midi_output_selector']=dict(changed=True)
        result['target']+=len(actual)
        changes=set()
        if len(wanted)!=len(actual):changes.add('count')
        for j,(a,b) in enumerate(zip(wanted,actual)):
            fields=[]
            if b['part_id']!=f'{tid}/e{j}':fields.append('identity')
            for key,x in (('start_tick',a['start']),('length_ticks',a['span']),('offset_ticks',0)):
                if abs(finite(b[key])-x)>1e-7:fields.append(key)
            if b['events']!=len(a['events']):fields.append('events')
            if type(b['flags']) is not int or b['flags']&~2:fields.append('flags')
            if bool(b['flags']&2)!=a['muted']:fields.append('muted')
            if fields:changes.update(fields)
            else:result['matched']+=1
        if changes:
            result['status']='differences'
            detail(n)['midi_parts']=dict(source=len(wanted),target=len(actual),different_fields=sorted(changes))
    return result


def compare(source,source_sha,target,summary,items,parts=None,logic_stacks=None):
    """items(kind) supplies the same row representation as project-api query."""
    root=lp.location(str(source))
    target=target_path(str(target))
    target_sha=summary['source_sha256']
    lp.need(type(summary['gap_count']) is int and summary['gap_count']>=0,'Invalid target gap count')
    lp.need(summary.get('ppq')==480 and file_sha(target)==target_sha,'Target changed or unsupported PPQ')
    raw=lp.main_data(root)
    lp.need(lp.digest(raw)==source_sha,'Source changed')
    session=lp.Session(raw,root)
    del raw
    lp.need(session.arrangement is not None,'仅支持已识别的 Logic d109 编排。')
    tracks,tempos,meters,stats,media=session.arrangement
    from logic_reader import require_output
    require_output(stats)
    actual_counts=summary['counts']

    def rows(kind):
        seen=0
        for row in items(kind):
            lp.need(row['kind']==kind,'Unexpected row kind')
            seen+=1
            yield row
        lp.need(seen==actual_counts.get(kind,0),'Incomplete target read')

    # Only the standard generated I/O folder and device row are infrastructure.
    # Do not align arbitrary extra folders by name, or delete apparently empty rows.
    target_tracks=list(rows('track'))
    classes=[r['values']['class_name'] for r in target_tracks]
    if classes[:2]==['MFolderTrack','MDeviceTrackEvent']:
        target_tracks=target_tracks[2:]
    folders=confirmed_folders(tracks,stats,logic_stacks,source_sha)
    review=review_rows(tracks,folders)
    roles=['folder' if t['id'] in folders else 'audio' if t['audio'] else 'midi' for t in tracks]
    order=[ROLES.get(t['values']['class_name']) for t in target_tracks]
    target_ids={t['id']:idx for idx,t in enumerate(target_tracks,1)}
    lp.need(len(target_ids)==len(target_tracks),'Duplicate target track ID')
    result=dict(scope='recognized_saved_events',format=target.suffix[1:].lower(),
                source_rows=len(roles),target_rows=len(order),target_gaps=summary['gap_count'],
                host_open_verified=False,plugin_restore_verified=False,pcm_verified=False,
                midi_part_mute_verified=False,precision_ppq=960,
                subtick_fields=stats.get('subtick_fields',0),
                opaque_records=stats.get('skipped_ff',0)+stats.get('other_0x51',0),
                partial_source=bool(stats.get('cut_notes') or
                                    stats.get('zero_velocity') or stats.get('subtick_fields') or
                                    any(stats.get('outside_'+k) for k in MIDI)))
    result['host_review']=review
    result['folder_layout_verified']=False
    result['partial_source'] |= bool(review['placeholder_rows'])
    result['metadata']=stats.get('metadata',dict(status='absent'))
    result['partial_source'] |= result['metadata']['status']=='conflict' or bool(stats.get('unplaced_midi_hints'))
    result['partial_source'] |= bool(result['opaque_records'] or any(t['stack_header'] or t['coverage']['shared_channel'] for t in tracks))
    def checked(status):
        lp.need(file_sha(target)==target_sha and lp.digest(lp.main_data(root))==source_sha,
                'Source or target changed during comparison')
        return dict(result,status=status,source_unchanged=True,target_unchanged=True)
    if order!=roles:
        result['different_track_types']=[i for i,(a,b) in enumerate(zip(roles,order),1) if a!=b]
        return checked('layout_mismatch')
    # Track names need not be unique. Check depth and ancestry for every row in
    # saved order, including the first row after a nested folder closes.
    active=[]
    bad_layout=[]
    for n,row in enumerate(target_tracks,1):
        while active and n>active[-1][0]:
            active.pop()
        if row['values'].get('folders',None if folders else [])!=[name for end,name in active]:
            bad_layout.append(n)
        if n in folders:
            active.append((folders[n],row['track']))
    if bad_layout:
        result['different_folder_rows']=bad_layout
        return checked('layout_mismatch')
    result['folder_layout_verified']=bool(folders)
    expected=defaultdict(Counter)
    expected_audio=defaultdict(list)
    placements={}
    # Compare exactly what the writer was meant to emit, not a flattened bag of notes.
    # This includes the intentional split of zero-velocity notes into muted parts.
    tracks=[dict(t,parts=export_parts(t['parts'])) for t in tracks]
    for n,(tr,dst) in enumerate(zip(tracks,target_tracks),1):
        if tr['audio']:placements[n]=tr['audio']
        for ev in tr['audio']:
            expected_audio[n].append((int(not ev['enabled']),ev['start'],ev['offset'],ev['duration']))
        for j,part in enumerate(tr['parts']):
            identity=dst['id']+'/e'+str(j)
            for tick,kind,ch,a,b,duration in part['events']:
                val=dict(start_tick=part['start']+tick,channel=ch+1,duration_ticks=duration,
                         pitch=a,velocity=b,controller=a,value=b,program=a,bend=a+(b<<7)-8192)
                expected[n,kind][midi_signature(kind,val,2)+(identity,)]+=1
    del session
    def row_number(row):
        return target_ids[row['id'].split('/',1)[0]]
    details={}
    def detail(n):
        if n not in details:details[n]=dict(row=n,differences={})
        return details[n]['differences']
    for n,(t,dst) in enumerate(zip(tracks,target_tracks),1):
        if t['name']!=dst['track']:detail(n)['track_name']=dict(changed=True)
    result['track_names_match']=not details
    result['midi_parts']=part_check(tracks,target_tracks,parts,target_sha,detail)
    result['midi_part_mute_verified']=bool(result['midi_parts']['source'] and result['midi_parts']['status']=='match')
    totals={}
    for kind in MIDI:
        got=defaultdict(Counter)
        for row in rows(kind):
            got[row_number(row)][midi_signature(kind,row['values'],2)+(row['id'].rsplit('/',1)[0],)]+=1
        a=b=common=0
        for n in range(1,len(roles)+1):
            src=expected.pop((n,kind),Counter())
            dst=got.get(n,Counter())
            matched=(src & dst).total()
            a+=src.total()
            b+=dst.total()
            common+=matched
            if src!=dst:
                fields=['position','channel']+dict(note=['duration','pitch','velocity'],
                    cc=['controller','value'],program=['program'],pitch_bend=['bend'])[kind]+['part']
                left,right=src-dst,dst-src
                changed=[field for j,field in enumerate(fields)
                         if Counter(x[j] for x in left.elements())!=Counter(x[j] for x in right.elements())] if src.total()==dst.total() else ['count']
                detail(n)[kind]=dict(source_only=src.total()-matched,target_only=dst.total()-matched,
                                     different_fields=changed or ['event_pairing'])
        totals[kind]=dict(source=a,target=b,matched=common)
    actual_audio=defaultdict(list)
    media_rows=defaultdict(list)
    for row in rows('audio'):
        v=row['values']
        media_rows[row_number(row)].append(v)
        actual_audio[row_number(row)].append((int(v['muted']),v['start_seconds'],v.get('source_offset_seconds'),
                                              v['duration_seconds']))
    unknown_positions=sorted(n for n,evs in actual_audio.items() if any(ev[2] is None for ev in evs))
    for n in set(expected_audio)|set(actual_audio):
        # File order identifies the placement even for overlapping regions.
        # The loose historic 50 us ceiling must not hide a whole sample shift.
        if (len(expected_audio[n])!=len(actual_audio[n]) or any(
                any(abs(finite(a)-finite(b))>=min(AUDIO_TOLERANCE,.5/ev['sample_rate'])
                    for a,b in zip(x,y) if b is not None)
                for x,y,ev in zip(expected_audio[n],actual_audio[n],placements.get(n,[])))):
            detail(n)['audio']=dict(source=len(expected_audio[n]),target=len(actual_audio[n]))
    pcm=compare_pcm(target,media,placements,media_rows,detail)
    result['pcm']=pcm
    result['pcm_verified']=bool(pcm['placements'] and pcm['matched']==pcm['placements']==sum(map(len,actual_audio.values())))
    result['midi_part_events_verified']=bool(result['midi_part_mute_verified'] and
                                            all(x['source']==x['target']==x['matched'] for x in totals.values()))
    tempos_out=[(r['values']['tick'],r['values']['bpm']) for r in rows('tempo')]
    meters_out=[(r['values']['tick'],r['values']['numerator'],r['values']['denominator']) for r in rows('meter')]
    without=review['placeholder_rows']
    result.update(no_region_rows=len(without)+len(folders),
                  placeholder_rows_without_events=sum(
                      not (set(details.get(n,{}).get('differences',{})) & {*MIDI,'audio','midi_parts'}) for n in without),
                  placeholder_names_matched=sum('track_name' not in details.get(n,{}).get('differences',{}) for n in without),
                  midi=totals,audio_source=sum(map(len,expected_audio.values())),
                  audio_target=sum(map(len,actual_audio.values())),
                  audio_geometry_unchecked_rows=unknown_positions,
                  audio_geometry_match=(False if any('audio' in x['differences'] for x in details.values())
                                        else None if unknown_positions else True),
                  tempo_match=times_match(tempos,tempos_out,.001),meter_match=sorted(meters_out)==sorted(meters),
                  different_rows=[details[n] for n in sorted(details)])
    if details or not result['tempo_match'] or not result['meter_match']:return checked('differences')
    if (result['target_gaps'] or result['partial_source'] or pcm['unavailable'] or unknown_positions or
        result['midi_parts']['status']=='unavailable' or
        result['midi_parts'].get('channel_selector_unchecked_rows')):return checked('limited_match')
    return checked('events_match')


def verify(q,index,records):
    lp.need(set(q)<={'op','source','target','source_sha256','target_sha256','logic_stacks'},
            'Unexpected Logic verification option')
    lp.need(('source_sha256' in q)==('target_sha256' in q),'请同时提供源和目标的文件指纹。')
    if 'logic_stacks' in q:
        lp.need(type(q['logic_stacks']) is dict,'Expected confirmed Logic stack ranges')
    source=lp.location(q['source'])
    target=target_path(q['target'])
    src_sha=lp.digest(lp.main_data(source))
    lp.need(q.get('source_sha256',src_sha)==src_sha,'源编排与指定版本不同。')
    idx=index(target)
    lp.need(q.get('target_sha256',idx.sha)==idx.sha,'目标文件与指定版本不同。')
    summary=dict(ppq=idx.ppq,source_sha256=idx.sha,counts=Counter(r.kind for r in idx.rows.values()),
                 gap_count=len(idx.gaps))
    def fetch_parts():
        from native_parts import inventory
        try:return inventory(dict(op='midi_parts',source=str(target)))
        except (ValueError,OSError):return None
    result=compare(source,src_sha,target,summary,lambda k:records(idx,dict(kind=k)),fetch_parts,q.get('logic_stacks'))
    result['both_hashes_supplied']='source_sha256' in q and 'target_sha256' in q
    return result
