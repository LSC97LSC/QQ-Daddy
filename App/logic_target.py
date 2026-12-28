"""Compare saved Logic arrangements with already written CPR/NPR. No DAW or file edits.

The portable kit supplies pages from the installed, possibly older, CLI. The
desktop CLI uses one native index instead. Neither exposes the event tuples.
"""
from collections import Counter, defaultdict
import hashlib
import math
from pathlib import Path

import logic_project as lp

MIDI = ('note', 'cc', 'pitch_bend', 'program')
KINDS = ('track', *MIDI, 'audio', 'tempo', 'meter')
ROLES = {'MMidiTrackEvent':'midi', 'MAudioTrackEvent':'audio'}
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


def compare(source,source_sha,target,summary,items):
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
    tracks,tempos,meters,stats,_=session.arrangement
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
    roles=['audio' if t['audio'] else 'midi' for t in tracks]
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
    result['partial_source'] |= bool(result['opaque_records'] or any(t['stack_header'] or t['coverage']['shared_channel'] for t in tracks))
    def checked(status):
        lp.need(file_sha(target)==target_sha and lp.digest(lp.main_data(root))==source_sha,
                'Source or target changed during comparison')
        return dict(result,status=status,source_unchanged=True,target_unchanged=True)
    if order!=roles:
        result['different_track_types']=[i for i,(a,b) in enumerate(zip(roles,order),1) if a!=b]
        return checked('layout_mismatch')
    expected=defaultdict(Counter)
    expected_audio=defaultdict(list)
    source_ids={r['id']:r['values']['arrange_row'] for r in session.rows.values() if r['kind']=='track'}
    for row in session.rows.values():
        kind=row['kind']
        if kind not in MIDI and kind!='audio_region':continue
        n=source_ids[row['track_id']]
        v=row['values']
        if kind=='audio_region':
            expected_audio[n].append((int(v['muted']),v['start_seconds'],v['source_frame']/v['sample_rate'],
                                      v['frames']/v['sample_rate']))
        else:
            expected[n,kind][midi_signature(kind,v,1)]+=1
    del session
    def row_number(row):
        return target_ids[row['id'].split('/',1)[0]]
    details={}
    def detail(n):
        if n not in details:details[n]=dict(row=n,differences={})
        return details[n]['differences']
    totals={}
    for kind in MIDI:
        got=defaultdict(Counter)
        for row in rows(kind):
            got[row_number(row)][midi_signature(kind,row['values'],2)]+=1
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
                    cc=['controller','value'],program=['program'],pitch_bend=['bend'])[kind]
                left,right=src-dst,dst-src
                changed=[field for j,field in enumerate(fields)
                         if Counter(x[j] for x in left.elements())!=Counter(x[j] for x in right.elements())] if src.total()==dst.total() else ['count']
                detail(n)[kind]=dict(source_only=src.total()-matched,target_only=dst.total()-matched,
                                     different_fields=changed or ['event_pairing'])
        totals[kind]=dict(source=a,target=b,matched=common)
    actual_audio=defaultdict(list)
    for row in rows('audio'):
        v=row['values']
        actual_audio[row_number(row)].append((int(v['muted']),v['start_seconds'],v['source_offset_seconds'],
                                              v['duration_seconds']))
    for n in set(expected_audio)|set(actual_audio):
        if not times_match(expected_audio[n],actual_audio[n],AUDIO_TOLERANCE):
            detail(n)['audio']=dict(source=len(expected_audio[n]),target=len(actual_audio[n]))
    tempos_out=[(r['values']['tick'],r['values']['bpm']) for r in rows('tempo')]
    meters_out=[(r['values']['tick'],r['values']['numerator'],r['values']['denominator']) for r in rows('meter')]
    without=[t['id'] for t in tracks if not t['parts'] and not t['audio']]
    result.update(no_region_rows=len(without),
                  placeholder_rows_without_events=sum(n not in details for n in without),
                  midi=totals,audio_source=sum(map(len,expected_audio.values())),
                  audio_target=sum(map(len,actual_audio.values())),
                  audio_geometry_match=not any('audio' in x['differences'] for x in details.values()),
                  tempo_match=times_match(tempos,tempos_out,.001),meter_match=sorted(meters_out)==sorted(meters),
                  different_rows=[details[n] for n in sorted(details)])
    if details or not result['tempo_match'] or not result['meter_match']:return checked('differences')
    if result['target_gaps'] or result['partial_source']:return checked('limited_match')
    return checked('events_match')


def verify(q,index,records):
    lp.need(set(q)<={'op','source','target','source_sha256','target_sha256'},
            'Unexpected Logic verification option')
    lp.need(('source_sha256' in q)==('target_sha256' in q),'请同时提供源和目标的文件指纹。')
    source=lp.location(q['source'])
    target=target_path(q['target'])
    src_sha=lp.digest(lp.main_data(source))
    lp.need(q.get('source_sha256',src_sha)==src_sha,'源编排与指定版本不同。')
    idx=index(target)
    lp.need(q.get('target_sha256',idx.sha)==idx.sha,'目标文件与指定版本不同。')
    summary=dict(ppq=idx.ppq,source_sha256=idx.sha,counts=Counter(r.kind for r in idx.rows.values()),
                 gap_count=len(idx.gaps))
    result=compare(source,src_sha,target,summary,lambda k:records(idx,dict(kind=k)))
    result['both_hashes_supplied']='source_sha256' in q and 'target_sha256' in q
    return result
