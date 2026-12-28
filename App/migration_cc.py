"""Conservative MIDI controller interchange. No parameter automation inference."""
from collections import Counter, defaultdict
from math import isfinite
import xml.etree.ElementTree as ET

from native_events import need


def report(tracks):
    counts=Counter(c['controller'] for t in tracks for c in t.get('cc',()))
    return {str(k):counts[k] for k in sorted(counts)}


def exchange_lanes(session,project,sec):
    # Only use project.xml validated and extracted by logic_import.unpack.
    doc=ET.parse(project.extract_dir/'project.xml').getroot()
    ids=defaultdict(list)
    for i,t in enumerate(project.tracks):
        ids[t.id].append((i,t.name))
    root=doc.find('Arrangement')
    parents={c:p for p in root.iter() for c in p}
    skipped=0
    pending=defaultdict(list)
    for points in root.iter('Points'):
        target=points.find('Target')
        if target is None or target.get('expression')!='channelController':continue
        pts=[x for x in points if x.tag.endswith('Point')]
        try:
            need(len(points.findall('Target'))==1 and target.get('parameter') is None and
                 target.get('key') is None,'Other expression')
            channel=int(target.get('channel','0'))
            controller=int(target.attrib['controller'])
            need(0<=channel<16 and 0<=controller<128,'Invalid MIDI range')
            node=points
            tracks=set()
            clip=None
            while node is not root:
                need(node.tag in ('Points','Lanes','Clips','Clip') and node.get('timeUnit','beats')=='beats',
                     'Flatten non-beat and per-note timelines first')
                if node.get('track'):tracks.add(node.get('track'))
                if node.tag=='Clip':
                    need(clip is None and node.get('contentTimeUnit','beats')=='beats' and
                         all(k not in node.attrib for k in ('loopStart','loopEnd','playStop')) and
                         node.get('enabled','true')=='true','Unsupported nested or looped clip')
                    clip=node
                node=parents[node]
            need(len(tracks)==1,'No unique track')
            matches=ids.get(next(iter(tracks)),[])
            need(len(matches)==1 and root.get('timeUnit','beats')=='beats','Missing track or unsupported timeline')
            key,name=matches[0]
            start,duration,play=0.,float('inf'),0.
            if clip is not None:
                start,duration,play=float(clip.get('time',0)),float(clip.attrib['duration']),float(clip.get('playStart',0))
                need(all(isfinite(v) and v>=0 for v in (start,duration,play)),'Invalid clip')
            rows=[]
            for pt in pts:
                t=float(pt.attrib['time'])-play
                value=float(pt.attrib['value'])
                need(isfinite(t) and isfinite(value),'Non-finite point')
                if not 0<=t<duration:continue
                if pt.tag=='RealPoint' and points.get('unit','normalized')=='normalized' and 0<=value<=1:
                    value=round(value*127)
                elif pt.tag=='IntegerPoint' and points.get('unit') in (None,'midi') and value.is_integer() and 0<=value<=127:
                    value=int(value)
                else:raise ValueError('Unknown CC unit')
                rows.append((sec(start+t),value))
        except (KeyError,ValueError,OverflowError):
            skipped+=len(pts)
            continue
        pending[key].extend((when,controller,value,channel+1) for when,value in rows)
    if skipped:
        session.warn(f'有 {skipped} 个 DAWproject 控制器点的轨道、单位、循环或时间范围无法确认，未写入。请保留源工程。')
        session.skipped_cc=skipped
    return pending


def emit(lane,track,beat):
    by_target=defaultdict(list)
    for c in track.get('cc',()):by_target[c['channel'],c['controller']].append(c)
    for (channel,ctrl),rows in by_target.items():
        points=ET.SubElement(lane,'Points',unit='normalized',timeUnit='beats')
        ET.SubElement(points,'Target',expression='channelController',channel=str(channel-1),controller=str(ctrl))
        for c in rows:
            ET.SubElement(points,'RealPoint',time=beat(c['start']),value=str(c['value']/127),interpolation='hold')


def verify(tracks,actual,tolerance):
    def groups(items):
        result=[]
        for t in items:
            if t['type']!='midi':continue
            controls=defaultdict(list)
            for c in t.get('cc',()):
                controls[c['channel'],c['controller']].append((c['value'],c['start']))
            result.append(controls)
        return result
    a,b=groups(tracks),groups(actual)
    need(len(a)==len(b),'MIDI track count differs after CC transfer')
    for expected,got in zip(a,b):
        need(expected.keys()==got.keys(),'CC channel or controller mismatch')
        for key,values in expected.items():
            need(len(values)==len(got[key]) and all(v==v2 and abs(s-s2)<=tolerance for
                 (v,s),(v2,s2) in zip(values,got[key])),'CC value, count or timing mismatch')

